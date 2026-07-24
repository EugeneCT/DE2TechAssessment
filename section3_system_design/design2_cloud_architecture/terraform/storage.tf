# The API landing, Kafka landing, and derived buckets from architecture.md §6. Bucket names are globally unique across all of
# GCS, so they are derived from project_id rather than left to chance collisions with name_prefix
# alone.

resource "google_storage_bucket" "images_landing" {
  name     = "${var.project_id}-${var.name_prefix}-api-images-landing"
  location = var.region
  project  = var.project_id

  # Governance constraints named in README.md §5's org-policy table (storage.uniformBucketLevelAccess,
  # storage.publicAccessPrevention) — expressed per-bucket here because this configuration does not
  # set org policies (see iam.tf header note); enforcing them at the bucket is the fallback that
  # does not depend on an org policy existing.
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  # architecture.md §6: "Object versioning must stay off, or the lifecycle rule needs a matching
  # daysSinceNoncurrentTime condition. A Delete action on a versioned bucket archives the object
  # rather than removing it; the bytes survive the purge as a noncurrent version." Versioning is
  # therefore a deliberate off, not an omission.
  versioning {
    enabled = false
  }

  soft_delete_policy {
    retention_duration_seconds = 0
  }

  encryption {
    default_kms_key_name = google_kms_crypto_key.storage.id
  }

  # The other half of the purge requirement's "images" side (architecture.md §6). Age is measured
  # in whole days since object creation; the rule fires on the next lifecycle scan after an object
  # turns 7 days old, which GCS runs roughly once per day.
  lifecycle_rule {
    condition {
      age = var.purge_retention_days
    }
    action {
      type = "Delete"
    }
  }

  force_destroy = false

  labels = var.labels

  depends_on = [google_kms_crypto_key_iam_member.storage_sa_encrypter]
}

resource "google_storage_bucket" "images_derived" {
  name     = "${var.project_id}-${var.name_prefix}-images-derived"
  location = var.region
  project  = var.project_id

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = false
  }

  soft_delete_policy {
    retention_duration_seconds = 0
  }

  encryption {
    default_kms_key_name = google_kms_crypto_key.storage.id
  }

  lifecycle_rule {
    condition {
      age = var.purge_retention_days
    }
    action {
      type = "Delete"
    }
  }

  force_destroy = false

  labels = var.labels

  depends_on = [google_kms_crypto_key_iam_member.storage_sa_encrypter]
}

resource "google_storage_bucket" "kafka_images_landing" {
  name     = "${var.project_id}-${var.name_prefix}-kafka-images-landing"
  location = var.region
  project  = var.project_id

  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = false
  }

  # Cloud Storage otherwise retains deleted objects for seven additional days by default.
  soft_delete_policy {
    retention_duration_seconds = 0
  }

  encryption {
    default_kms_key_name = google_kms_crypto_key.storage.id
  }

  lifecycle_rule {
    condition {
      age = var.purge_retention_days
    }
    action {
      type = "Delete"
    }
  }

  force_destroy = false
  labels        = var.labels

  depends_on = [google_kms_crypto_key_iam_member.storage_sa_encrypter]
}
