resource "google_managed_kafka_cluster" "images" {
  project    = var.project_id
  location   = var.region
  cluster_id = "${var.name_prefix}-kafka"

  capacity_config {
    vcpu_count   = "3"
    memory_bytes = "12Gi"
  }

  gcp_config {
    access_config {
      network_configs {
        subnet = google_compute_subnetwork.private.id
      }
    }
    kms_key = google_kms_crypto_key.storage.id
  }

  rebalance_config {
    mode = "AUTO_REBALANCE_ON_SCALE_UP"
  }

  labels     = var.labels
  depends_on = [google_project_service.required]
}

resource "google_managed_kafka_topic" "raw_images" {
  project            = var.project_id
  location           = var.region
  cluster            = google_managed_kafka_cluster.images.cluster_id
  topic_id           = "raw-images"
  partition_count    = 6
  replication_factor = 3
  configs = {
    "retention.ms" = "86400000"
  }
}

resource "google_managed_kafka_topic" "image_landed" {
  project            = var.project_id
  location           = var.region
  cluster            = google_managed_kafka_cluster.images.cluster_id
  topic_id           = "image-landed"
  partition_count    = 6
  replication_factor = 3
  configs = {
    "retention.ms" = "86400000"
  }
}

resource "google_managed_kafka_topic" "raw_images_dlt" {
  project            = var.project_id
  location           = var.region
  cluster            = google_managed_kafka_cluster.images.cluster_id
  topic_id           = "raw-images-dlt"
  partition_count    = 3
  replication_factor = 3
  configs = {
    "retention.ms" = "604800000"
  }
}

resource "google_managed_kafka_connect_cluster" "images" {
  project            = var.project_id
  location           = var.region
  connect_cluster_id = "${var.name_prefix}-connect"
  kafka_cluster      = google_managed_kafka_cluster.images.id

  capacity_config {
    vcpu_count   = "3"
    memory_bytes = "12Gi"
  }

  gcp_config {
    access_config {
      network_configs {
        primary_subnet = google_compute_subnetwork.private.id
      }
    }
  }

  labels = var.labels
}

# Managed Kafka Connect converts the canonical landed-image topic into Pub/Sub.
resource "google_managed_kafka_connector" "pubsub_sink" {
  project         = var.project_id
  location        = var.region
  connect_cluster = google_managed_kafka_connect_cluster.images.connect_cluster_id
  connector_id    = "image-events-pubsub-sink"
  configs = {
    "connector.class"                               = "com.google.pubsub.kafka.sink.CloudPubSubSinkConnector"
    "topics"                                        = google_managed_kafka_topic.image_landed.topic_id
    "cps.project"                                   = var.project_id
    "cps.topic"                                     = google_pubsub_topic.image_events.name
    "tasks.max"                                     = "3"
    "key.converter"                                 = "org.apache.kafka.connect.storage.StringConverter"
    "value.converter"                               = "org.apache.kafka.connect.converters.ByteArrayConverter"
    "errors.tolerance"                              = "all"
    "errors.deadletterqueue.topic.name"             = google_managed_kafka_topic.raw_images_dlt.topic_id
    "errors.deadletterqueue.context.headers.enable" = "true"
  }

  task_restart_policy {
    minimum_backoff = "10s"
    maximum_backoff = "600s"
  }
}

resource "google_project_iam_member" "kafka_streams_client" {
  project = var.project_id
  role    = "roles/managedkafka.client"
  member  = "serviceAccount:${google_service_account.kafka_streams.email}"
}

resource "google_pubsub_topic_iam_member" "managed_kafka_publishes" {
  project = var.project_id
  topic   = google_pubsub_topic.image_events.name
  role    = "roles/pubsub.publisher"
  member  = "serviceAccount:service-${data.google_project.current.number}@gcp-sa-managedkafka.iam.gserviceaccount.com"
}
