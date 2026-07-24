# README.md §5 is the source for everything in this file: IAM bindings go on Google Groups, not
# individuals; one service account per component with a custom role granted at the resource; and
# Workload Identity Federation so no service-account key ever exists.
#
# NOT covered here: the org-policy constraints table in README.md §5
# (iam.allowedPolicyMemberDomains, storage.uniformBucketLevelAccess, storage.publicAccessPrevention,
# iam.disableServiceAccountKeyCreation, gcp.restrictNonCmekServices, compute.vmExternalIpAccess).
# Those are `google_org_policy_policy` resources that attach to an organization or folder node,
# not this project — encoding them here would mean either fabricating an org ID this environment
# does not have, or silently scoping them to the project in a way that misrepresents the design
# (the design states them as org-wide guarantees). Called out rather than guessed at.

# ---------------------------------------------------------------------------
# Service accounts — one per workload, per README.md §5.
# ---------------------------------------------------------------------------

resource "google_service_account" "upload_api" {
  project      = var.project_id
  account_id   = "${var.name_prefix}-upload-api"
  display_name = "upload-api Cloud Run service (mints signed URLs)"
}

resource "google_service_account" "image_processor" {
  project      = var.project_id
  account_id   = "${var.name_prefix}-image-processor"
  display_name = "image-processor Cloud Run service"
}

resource "google_service_account" "pubsub_push" {
  project      = var.project_id
  account_id   = "${var.name_prefix}-pubsub-push"
  display_name = "Pub/Sub authenticated push identity"
}

resource "google_service_account" "kafka_streams" {
  project      = var.project_id
  account_id   = "${var.name_prefix}-kafka-streams"
  display_name = "Kafka Streams workload on GKE"
}

# The identity CI federates into via Workload Identity Federation below — not a human, and it
# never holds a downloadable key.
resource "google_service_account" "ci_deployer" {
  project      = var.project_id
  account_id   = "${var.name_prefix}-ci-deployer"
  display_name = "GitHub Actions CI/CD — federated via Workload Identity, no keys"
}

# ---------------------------------------------------------------------------
# Custom roles — least privilege, narrower than the closest predefined role.
# README.md §5: "storage.objects.get on the landing bucket and storage.objects.create on the
# derived bucket — not roles/storage.objectAdmin, which would also grant delete."
# ---------------------------------------------------------------------------

resource "google_project_iam_custom_role" "image_reader" {
  project     = var.project_id
  role_id     = "imagePlatform.imageReader"
  title       = "Image Platform - Image Reader"
  description = "Read-only access to objects in a single bucket. Granted at the bucket, not the project (see the storage.tf bucket IAM bindings below)."
  permissions = [
    "storage.objects.get",
    "storage.objects.list",
  ]
}

resource "google_project_iam_custom_role" "image_writer" {
  project     = var.project_id
  role_id     = "imagePlatform.imageWriter"
  title       = "Image Platform - Image Writer"
  description = "Create (and overwrite by generation) objects in a single bucket. Deliberately excludes storage.objects.delete."
  permissions = [
    "storage.objects.create",
    "storage.objects.get",
  ]
}

resource "google_project_iam_custom_role" "metadata_writer" {
  project     = var.project_id
  role_id     = "imagePlatform.metadataWriter"
  title       = "Image Platform - Metadata Writer"
  description = "Write enriched rows via the BigQuery Storage Write API. Narrower than roles/bigquery.dataEditor, which also grants table and dataset deletion."
  permissions = [
    "bigquery.tables.get",
    "bigquery.tables.updateData",
  ]
}

# ---------------------------------------------------------------------------
# Resource-scoped bindings — "granted at the resource" (README.md §5), i.e. bucket/dataset IAM,
# not project IAM. The processor gets read on landing and write on derived; nothing more.
# ---------------------------------------------------------------------------

resource "google_storage_bucket_iam_member" "processor_reads_landing" {
  bucket = google_storage_bucket.images_landing.name
  role   = google_project_iam_custom_role.image_reader.id
  member = "serviceAccount:${google_service_account.image_processor.email}"
}

resource "google_storage_bucket_iam_member" "processor_reads_kafka_landing" {
  bucket = google_storage_bucket.kafka_images_landing.name
  role   = google_project_iam_custom_role.image_reader.id
  member = "serviceAccount:${google_service_account.image_processor.email}"
}

resource "google_storage_bucket_iam_member" "processor_writes_derived" {
  bucket = google_storage_bucket.images_derived.name
  role   = google_project_iam_custom_role.image_writer.id
  member = "serviceAccount:${google_service_account.image_processor.email}"
}

# upload-api never touches bytes directly (S3.12 — it mints a signed URL for the client to PUT
# with), so it needs enough permission to *sign* a URL for the landing bucket but not to read or
# write objects itself. Signing a V4 URL requires iam.serviceAccountTokenCreator on its own
# service account (to self-sign), which is a project/self grant, not a bucket grant.
resource "google_service_account_iam_member" "upload_api_self_sign" {
  service_account_id = google_service_account.upload_api.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:${google_service_account.upload_api.email}"
}

# The signer must also possess the permission represented by the signed request.
resource "google_storage_bucket_iam_member" "upload_api_creates_landing_objects" {
  bucket = google_storage_bucket.images_landing.name
  role   = google_project_iam_custom_role.image_writer.id
  member = "serviceAccount:${google_service_account.upload_api.email}"
}

resource "google_storage_bucket_iam_member" "kafka_streams_writes_landing" {
  bucket = google_storage_bucket.kafka_images_landing.name
  role   = google_project_iam_custom_role.image_writer.id
  member = "serviceAccount:${google_service_account.kafka_streams.email}"
}

resource "google_bigquery_dataset_iam_member" "processor_writes_metadata" {
  dataset_id = google_bigquery_dataset.image_metadata.dataset_id
  project    = var.project_id
  role       = google_project_iam_custom_role.metadata_writer.id
  member     = "serviceAccount:${google_service_account.image_processor.email}"
}

# ---------------------------------------------------------------------------
# Group bindings — README.md §5: "IAM bindings go on Google Groups, never on individuals."
# ---------------------------------------------------------------------------

# Analysts read the authorized view (bigquery.tf), never the base dataset — same reasoning as
# Design 1's Analytics team reading a view instead of a base table.
resource "google_bigquery_dataset_iam_member" "analysts_read_views" {
  dataset_id = google_bigquery_dataset.image_metadata_views.dataset_id
  project    = var.project_id
  role       = "roles/bigquery.dataViewer"
  member     = "group:${var.analysts_group_email}"
}

# BI Engine reservations and query execution both require this at the project level; it is not
# resource-scopable the way dataViewer is.
resource "google_project_iam_member" "analysts_job_user" {
  project = var.project_id
  role    = "roles/bigquery.jobUser"
  member  = "group:${var.analysts_group_email}"
}

# On-call: observability only, no write access to anything.
resource "google_project_iam_member" "on_call_logging_viewer" {
  project = var.project_id
  role    = "roles/logging.viewer"
  member  = "group:${var.on_call_group_email}"
}

resource "google_project_iam_member" "on_call_monitoring_viewer" {
  project = var.project_id
  role    = "roles/monitoring.viewer"
  member  = "group:${var.on_call_group_email}"
}

# Platform engineers deploy through CI (Workload Identity Federation below), not by hand, but
# still need read access to reason about the running system and to run `terraform plan` locally.
resource "google_project_iam_member" "platform_engineers_viewer" {
  project = var.project_id
  role    = "roles/viewer"
  member  = "group:${var.platform_engineers_group_email}"
}

# ---------------------------------------------------------------------------
# Workload Identity Federation — README.md §5: "CI (GitHub Actions) exchanges its OIDC token for
# a short-lived GCP access token. There is no JSON key to commit to a repo."
# ---------------------------------------------------------------------------

resource "google_iam_workload_identity_pool" "github_actions" {
  project                   = var.project_id
  workload_identity_pool_id = "${var.name_prefix}-github"
  display_name              = "GitHub Actions"
  description               = "Federates GitHub Actions OIDC tokens; backs the CI/CD deploy identity so no service-account key is ever created."
}

resource "google_iam_workload_identity_pool_provider" "github_actions" {
  project                            = var.project_id
  workload_identity_pool_id          = google_iam_workload_identity_pool.github_actions.workload_identity_pool_id
  workload_identity_pool_provider_id = "github"
  display_name                       = "GitHub"

  attribute_mapping = {
    "google.subject"       = "assertion.sub"
    "attribute.repository" = "assertion.repository"
    "attribute.ref"        = "assertion.ref"
  }

  # Restricts the federation to one named repository, not "any GitHub Actions run anywhere" —
  # the WIF pool alone does not do this; the condition does.
  attribute_condition = "assertion.repository == \"${var.github_actions_repo}\""

  oidc {
    issuer_uri = "https://token.actions.githubusercontent.com"
  }
}

# Lets the federated identity (scoped to the named repo, via the pool provider's principalSet)
# impersonate the CI deployer service account — the only place a short-lived token, rather than a
# long-lived key, grants access to GCP.
resource "google_service_account_iam_member" "ci_deployer_wif_binding" {
  service_account_id = google_service_account.ci_deployer.name
  role               = "roles/iam.workloadIdentityUser"
  member             = "principalSet://iam.googleapis.com/${google_iam_workload_identity_pool.github_actions.name}/attribute.repository/${var.github_actions_repo}"
}

# CI needs to deploy new Cloud Run revisions and write Terraform-managed state (backend
# permissions are the concern of the not-yet-created state bucket — see terraform/README.md).
resource "google_project_iam_member" "ci_deployer_run_admin" {
  project = var.project_id
  role    = "roles/run.admin"
  member  = "serviceAccount:${google_service_account.ci_deployer.email}"
}

# Cloud Run deploys as the service's own runtime SA (upload_api / image_processor); CI must be
# allowed to *act as* those service accounts to deploy revisions that run under them.
resource "google_service_account_iam_member" "ci_deployer_actas_upload_api" {
  service_account_id = google_service_account.upload_api.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.ci_deployer.email}"
}

resource "google_service_account_iam_member" "ci_deployer_actas_image_processor" {
  service_account_id = google_service_account.image_processor.name
  role               = "roles/iam.serviceAccountUser"
  member             = "serviceAccount:${google_service_account.ci_deployer.email}"
}
