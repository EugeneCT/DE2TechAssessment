# Not in the task's minimum file list, but added because it is genuinely load-bearing: it is the
# mechanism that connects storage.tf (object-finalize notification), iam.tf (the push
# subscription's OIDC identity and roles/run.invoker), and run.tf (the processor it invokes).
# Encoding IAM and Cloud Run for the processor without the thing that triggers it would leave the
# most security-relevant edge in the design (architecture.md §4, step 8: "the processor can
# require roles/run.invoker and reject anything that is not Pub/Sub") undemonstrated.
#
# The managed Kafka Connect sink in kafka.tf is the second producer. Both ingestion paths
# converge on the image_events topic below.

resource "google_pubsub_topic" "image_events" {
  project = var.project_id
  name    = "image-events"

  # architecture.md §5: Kafka retention 24h "it only holds pointers"; the equivalent bound on this
  # topic. Not the 7-day purge itself — this is message durability, not the metadata/image purge.
  message_retention_duration = "86400s"

  kms_key_name = google_kms_crypto_key.storage.id

  labels = var.labels
}

resource "google_pubsub_topic" "image_events_dlq" {
  project = var.project_id
  name    = "image-events-dlq"

  message_retention_duration = "604800s" # 7 days — architecture.md §5: "the replay window is bounded by the 7-day purge"

  kms_key_name = google_kms_crypto_key.storage.id

  labels = var.labels
}

# GCS publishes object-finalize notifications as the resource's own service agent, not as any
# principal this config controls directly — it needs an explicit publish grant on the topic.
resource "google_project_service_identity" "gcs" {
  provider = google-beta
  project  = var.project_id
  service  = "storage.googleapis.com"
}

resource "google_pubsub_topic_iam_member" "gcs_publishes_image_events" {
  project = var.project_id
  topic   = google_pubsub_topic.image_events.name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${google_project_service_identity.gcs.email}"
}

resource "google_storage_notification" "images_landing_finalize" {
  bucket         = google_storage_bucket.images_landing.name
  topic          = google_pubsub_topic.image_events.id
  payload_format = "JSON_API_V1"
  event_types    = ["OBJECT_FINALIZE"]

  depends_on = [google_pubsub_topic_iam_member.gcs_publishes_image_events]
}

# architecture.md §4/§5: push delivery with an OIDC token, exponential backoff 10s-600s, up to 5
# attempts, then dead-lettered.
resource "google_pubsub_subscription" "image_events_push" {
  project = var.project_id
  name    = "image-events-push"
  topic   = google_pubsub_topic.image_events.name

  ack_deadline_seconds       = 60
  message_retention_duration = "86400s"

  push_config {
    push_endpoint = google_cloud_run_v2_service.image_processor.uri

    oidc_token {
      service_account_email = google_service_account.pubsub_push.email
      audience              = google_cloud_run_v2_service.image_processor.uri
    }
  }

  retry_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }

  dead_letter_policy {
    dead_letter_topic     = google_pubsub_topic.image_events_dlq.id
    max_delivery_attempts = 5
  }

  expiration_policy {
    ttl = "" # never expires the subscription itself (distinct from message retention above)
  }
}

# Pub/Sub's own service agent needs explicit grants to move messages to the dead-letter topic and
# to pull from the subscription being dead-lettered (this is how the managed dead-letter feature
# works — not automatic).
resource "google_project_service_identity" "pubsub" {
  provider = google-beta
  project  = var.project_id
  service  = "pubsub.googleapis.com"
}

resource "google_pubsub_topic_iam_member" "pubsub_sa_publishes_dlq" {
  project = var.project_id
  topic   = google_pubsub_topic.image_events_dlq.name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:${google_project_service_identity.pubsub.email}"
}

resource "google_pubsub_subscription_iam_member" "pubsub_sa_subscribes_source" {
  project      = var.project_id
  subscription = google_pubsub_subscription.image_events_push.name
  role         = "roles/pubsub.subscriber"
  member       = "serviceAccount:${google_project_service_identity.pubsub.email}"
}

# architecture.md §7: "The dead-letter topic writes straight to BigQuery through a Pub/Sub
# BigQuery subscription — no code at all." The code-free half of the two-writer split.
resource "google_pubsub_subscription" "image_events_dlq_to_bq" {
  project = var.project_id
  name    = "image-events-dlq-to-bq"
  topic   = google_pubsub_topic.image_events_dlq.name

  bigquery_config {
    table            = "${var.project_id}.${google_bigquery_dataset.image_metadata.dataset_id}.${google_bigquery_table.image_events_dlq.table_id}"
    use_table_schema = true
    write_metadata   = true
  }

  depends_on = [google_bigquery_dataset_iam_member.pubsub_sa_writes_dlq_metadata]
}

resource "google_bigquery_dataset_iam_member" "pubsub_sa_writes_dlq_metadata" {
  dataset_id = google_bigquery_dataset.image_metadata.dataset_id
  project    = var.project_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_project_service_identity.pubsub.email}"
}

# The push subscription must be allowed to invoke the (internal-only) processor — the other half
# of "reject anything that is not Pub/Sub" (architecture.md §4): the processor's ingress alone
# doesn't restrict callers, this binding is what does.
resource "google_cloud_run_v2_service_iam_member" "pubsub_invokes_processor" {
  project  = var.project_id
  location = var.region
  name     = google_cloud_run_v2_service.image_processor.name
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.pubsub_push.email}"
}

# Pub/Sub's service agent signs the OIDC token as the dedicated push identity.
resource "google_service_account_iam_member" "pubsub_mints_push_token" {
  service_account_id = google_service_account.pubsub_push.name
  role               = "roles/iam.serviceAccountTokenCreator"
  member             = "serviceAccount:${google_project_service_identity.pubsub.email}"
}
