output "images_landing_bucket" {
  description = "Name of the raw-upload GCS bucket."
  value       = google_storage_bucket.images_landing.name
}

output "images_derived_bucket" {
  description = "Name of the processed-output GCS bucket."
  value       = google_storage_bucket.images_derived.name
}

output "bigquery_dataset_metadata" {
  description = "Base metadata dataset (not directly analyst-readable)."
  value       = google_bigquery_dataset.image_metadata.dataset_id
}

output "bigquery_table_image_events" {
  description = "Fully qualified partitioned metadata table."
  value       = "${var.project_id}.${google_bigquery_dataset.image_metadata.dataset_id}.${google_bigquery_table.image_events.table_id}"
}

output "bigquery_analyst_view" {
  description = "Fully qualified authorized view analysts actually query."
  value       = "${var.project_id}.${google_bigquery_dataset.image_metadata_views.dataset_id}.${google_bigquery_table.v_image_events_analyst.table_id}"
}

output "upload_api_url" {
  description = "Cloud Run URL for upload-api (a real deployment fronts this with the external LB + Cloud Armor named in README.md §3, not provisioned here)."
  value       = google_cloud_run_v2_service.upload_api.uri
}

output "image_processor_url" {
  description = "Cloud Run URL for image-processor (internal-only ingress; reachable from the push subscription, not the public internet)."
  value       = google_cloud_run_v2_service.image_processor.uri
}

output "upload_api_service_account" {
  value = google_service_account.upload_api.email
}

output "image_processor_service_account" {
  value = google_service_account.image_processor.email
}

output "ci_deployer_service_account" {
  value = google_service_account.ci_deployer.email
}

output "workload_identity_pool_provider" {
  description = "Full resource name for GitHub Actions' google-github-actions/auth workload_identity_provider input."
  value       = google_iam_workload_identity_pool_provider.github_actions.name
}

output "kms_storage_key" {
  value = google_kms_crypto_key.storage.id
}

output "kms_bigquery_key" {
  value = google_kms_crypto_key.bigquery.id
}

output "vpc_network" {
  value = google_compute_network.vpc.id
}

output "vpc_subnetwork" {
  value = google_compute_subnetwork.private.id
}

output "pubsub_topic_image_events" {
  value = google_pubsub_topic.image_events.id
}

output "pubsub_topic_image_events_dlq" {
  value = google_pubsub_topic.image_events_dlq.id
}

output "gke_cluster" {
  description = "Regional private GKE cluster hosting the company-managed Kafka Streams application."
  value       = google_container_cluster.kafka_streams.name
}

output "managed_kafka_cluster" {
  description = "Google-managed Kafka cluster used by the company-managed Streams application."
  value       = google_managed_kafka_cluster.images.id
}

output "managed_kafka_connect_cluster" {
  description = "Google-managed Kafka Connect cluster bridging image-landed to Pub/Sub."
  value       = google_managed_kafka_connect_cluster.images.id
}

output "upload_api_load_balancer_ip" {
  description = "Global IPv4 address to publish in DNS for the upload API certificate."
  value       = google_compute_global_address.upload_api.address
}
