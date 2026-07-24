# CMEK on the landing bucket, the derived bucket, and the BigQuery dataset.
# README.md §6: "The key lifecycle belongs to the company. The key can be rotated, disabled or
# destroyed independently of Google ... it gives the 7-day purge a hard backstop."
#
# NOT covered here: CMEK on Kafka Streams state volumes or supported managed Kafka storage.
# The Kafka Streams/GKE/managed Kafka path is out of scope for this Terraform subset — see
# terraform/README.md "What this does and does not do".

data "google_project" "current" {
  project_id = var.project_id
}

resource "google_kms_key_ring" "image_platform" {
  name     = "${var.name_prefix}-${var.environment}"
  location = var.region
  project  = var.project_id
}

# One key per data surface, not one key for everything: README.md §6's separation-of-duties
# mitigation ("separate the key-admin role from the data-admin role") is meaningless if a single
# key covers unrelated data, and per-surface keys let one key be rotated/destroyed without
# touching the others.
resource "google_kms_crypto_key" "storage" {
  name            = "storage-cmek"
  key_ring        = google_kms_key_ring.image_platform.id
  rotation_period = "${var.kms_rotation_period_seconds}s"
  purpose         = "ENCRYPT_DECRYPT"

  # 90-day rotation retires key *versions*; the key itself must survive for as long as any
  # object encrypted under an old version can still be read. Destroying it is the documented
  # "emergency purge backstop" (README.md §6) and must be a deliberate act, not a `terraform
  # destroy` accident.
  lifecycle {
    prevent_destroy = true
  }
}

resource "google_kms_crypto_key" "bigquery" {
  name            = "bigquery-cmek"
  key_ring        = google_kms_key_ring.image_platform.id
  rotation_period = "${var.kms_rotation_period_seconds}s"
  purpose         = "ENCRYPT_DECRYPT"

  lifecycle {
    prevent_destroy = true
  }
}

# GCS and BigQuery act as the resources' own service agents when reading/writing under CMEK, not
# as any principal this configuration controls directly, so each agent needs an explicit grant on
# the key it will use before the encrypted resource can be created.
resource "google_kms_crypto_key_iam_member" "storage_sa_encrypter" {
  crypto_key_id = google_kms_crypto_key.storage.id
  role          = "roles/cloudkms.cryptoKeyEncrypterDecrypter"
  member        = "serviceAccount:service-${data.google_project.current.number}@gs-project-accounts.iam.gserviceaccount.com"
}

resource "google_kms_crypto_key_iam_member" "bigquery_sa_encrypter" {
  crypto_key_id = google_kms_crypto_key.bigquery.id
  role          = "roles/cloudkms.cryptoKeyEncrypterDecrypter"
  member        = "serviceAccount:bq-${data.google_project.current.number}@bigquery-encryption.iam.gserviceaccount.com"
}

# Key admin is a distinct principal from every data-plane service account below (iam.tf) — this
# is the "separate the key-admin role from the data-admin role" mitigation from README.md §6,
# stated as code rather than as a paragraph. Nobody who can read the data can also destroy its key.
resource "google_kms_key_ring_iam_member" "platform_engineers_key_admin" {
  key_ring_id = google_kms_key_ring.image_platform.id
  role        = "roles/cloudkms.admin"
  member      = "group:${var.platform_engineers_group_email}"
}
