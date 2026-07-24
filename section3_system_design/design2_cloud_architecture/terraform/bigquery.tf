# The metadata half of the purge requirement (architecture.md §6, §7; assumption S3.11).
# A design that only sets the bucket lifecycle rule leaves metadata behind indefinitely — this
# file is what closes that gap.

resource "google_bigquery_dataset" "image_metadata" {
  dataset_id  = "image_metadata"
  project     = var.project_id
  location    = var.region
  description = "Per-image metadata rows written by image-processor plus dead-letter records; base dataset, not directly readable by analysts (see v_image_events_analyst below)."

  default_encryption_configuration {
    kms_key_name = google_kms_crypto_key.bigquery.id
  }

  labels = var.labels

  depends_on = [google_kms_crypto_key_iam_member.bigquery_sa_encrypter]
}

# architecture.md §7: "partitioned by DATE(ingested_at), clustered by (source, content_type),
# with partition_expiration_days = 7." Partition expiration is the load-bearing property here —
# it is a declarative table attribute, not a scheduled DELETE job that can silently stop running.
resource "google_bigquery_table" "image_events" {
  dataset_id          = google_bigquery_dataset.image_metadata.dataset_id
  table_id            = "image_events"
  project             = var.project_id
  deletion_protection = false

  time_partitioning {
    type          = "DAY"
    field         = "ingested_at"
    expiration_ms = var.purge_retention_days * 24 * 60 * 60 * 1000
  }

  clustering = ["source", "content_type"]

  # Mirrors the canonical post-landing event (architecture.md §3.1) plus the fields the processor
  # adds after enrichment (dimensions, EXIF, derived URI, processing duration).
  schema = jsonencode([
    { name = "event_id", type = "STRING", mode = "REQUIRED", description = "Stable UUID from either ingestion route." },
    { name = "ingested_at", type = "TIMESTAMP", mode = "REQUIRED", description = "Partitioning column: when the row was written." },
    { name = "captured_at", type = "TIMESTAMP", mode = "NULLABLE", description = "When the source client captured the image." },
    { name = "source", type = "STRING", mode = "REQUIRED", description = "'upload-api' or 'kafka-web-app'. Clustering column." },
    { name = "tenant_id", type = "STRING", mode = "NULLABLE", description = "Policy-tagged in a real deployment: identifies the uploading tenant. See views.tf note." },
    { name = "gcs_uri_landing", type = "STRING", mode = "REQUIRED", description = "Source object in the API or Kafka landing bucket." },
    { name = "gcs_uri_derived", type = "STRING", mode = "NULLABLE", description = "Output object in images-derived; null until processing completes." },
    { name = "generation", type = "INT64", mode = "REQUIRED", description = "GCS object generation; half of the idempotency key with sha256." },
    { name = "sha256", type = "STRING", mode = "REQUIRED", description = "Content hash; the other half of the idempotency key." },
    { name = "content_type", type = "STRING", mode = "REQUIRED", description = "Clustering column." },
    { name = "size_bytes", type = "INT64", mode = "REQUIRED" },
    { name = "width_px", type = "INT64", mode = "NULLABLE" },
    { name = "height_px", type = "INT64", mode = "NULLABLE" },
    { name = "processing_duration_ms", type = "INT64", mode = "NULLABLE" },
    { name = "status", type = "STRING", mode = "REQUIRED", description = "'processed' or 'dead_lettered'." },
    { name = "error_message", type = "STRING", mode = "NULLABLE", description = "Populated only for status = 'dead_lettered'." },
  ])

  labels = var.labels
}

# A Pub/Sub BigQuery subscription writes the original message as BYTES plus delivery metadata.
# Keeping this envelope separate avoids forcing dead letters into the business table's schema.
resource "google_bigquery_table" "image_events_dlq" {
  dataset_id          = google_bigquery_dataset.image_metadata.dataset_id
  table_id            = "image_events_dlq"
  project             = var.project_id
  deletion_protection = false

  time_partitioning {
    type          = "DAY"
    field         = "publish_time"
    expiration_ms = var.purge_retention_days * 24 * 60 * 60 * 1000
  }

  schema = jsonencode([
    { name = "data", type = "BYTES", mode = "NULLABLE" },
    { name = "subscription_name", type = "STRING", mode = "NULLABLE" },
    { name = "message_id", type = "STRING", mode = "NULLABLE" },
    { name = "publish_time", type = "TIMESTAMP", mode = "REQUIRED" },
    { name = "attributes", type = "JSON", mode = "NULLABLE" },
    { name = "ordering_key", type = "STRING", mode = "NULLABLE" },
  ])

  labels = var.labels
}

# README.md §3 ("Analyst access") and §7: analysts read authorized views with column policy tags,
# never the base table. A real deployment would additionally define a BigQuery Data Catalog
# taxonomy and policy tag for tenant_id/uploader-identifying columns and attach it to the base
# table's schema; that taxonomy is org/catalog-level setup out of scope for this project-level
# configuration, so it is called out here rather than encoded, per the instruction not to invent
# schema. The view itself — the mechanism analysts actually depend on — is real.
resource "google_bigquery_dataset" "image_metadata_views" {
  dataset_id  = "image_metadata_views"
  project     = var.project_id
  location    = var.region
  description = "Authorized views over image_metadata.image_events. Analysts are granted access here, never on the base dataset (see iam.tf)."

  labels = var.labels
}

resource "google_bigquery_table" "v_image_events_analyst" {
  dataset_id          = google_bigquery_dataset.image_metadata_views.dataset_id
  table_id            = "v_image_events_analyst"
  project             = var.project_id
  deletion_protection = false

  view {
    use_legacy_sql = false
    query          = <<-SQL
      SELECT
        event_id,
        ingested_at,
        captured_at,
        source,
        content_type,
        size_bytes,
        width_px,
        height_px,
        processing_duration_ms,
        status
      FROM `${var.project_id}.${google_bigquery_dataset.image_metadata.dataset_id}.${google_bigquery_table.image_events.table_id}`
    SQL
  }

  labels = var.labels
}

# Registers the view as an authorized view of the base dataset, so it can read image_events
# without analysts (or anyone else) needing SELECT on the base table directly.
resource "google_bigquery_dataset_access" "analyst_view_authorized" {
  dataset_id = google_bigquery_dataset.image_metadata.dataset_id
  project    = var.project_id

  view {
    project_id = var.project_id
    dataset_id = google_bigquery_dataset.image_metadata_views.dataset_id
    table_id   = google_bigquery_table.v_image_events_analyst.table_id
  }
}
