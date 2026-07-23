# architecture.md §2 and §4. Two services, deliberately asymmetric per README.md §7's cost
# argument: upload-api keeps one warm instance because a cold start is user-visible; the
# processor scales to zero because nothing is waiting on it synchronously.
#
# NOT covered here: the global external Application Load Balancer + Cloud Armor policy in front
# of upload-api (README.md §3's chosen ingest path). A load balancer, backend service, URL map,
# managed SSL certificate and Cloud Armor security policy are a substantial additional surface in
# their own right; omitting them here is a scope decision, not an oversight — noted in
# terraform/README.md. upload-api's ingress is therefore left at INGRESS_TRAFFIC_ALL below, since
# there is no LB resource in this configuration to restrict it to.

resource "google_cloud_run_v2_service" "upload_api" {
  name     = "${var.name_prefix}-upload-api"
  project  = var.project_id
  location = var.region

  # Public-facing: reachable directly (and, in a full deployment, via the external LB noted
  # above). Distinct from image-processor's internal-only ingress below.
  ingress = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.upload_api.email

    scaling {
      min_instance_count = var.upload_api_min_instances
      max_instance_count = var.upload_api_max_instances
    }

    vpc_access {
      network_interfaces {
        network    = google_compute_network.vpc.id
        subnetwork = google_compute_subnetwork.private.id
      }
      # Only route Google-internal / RFC1918 traffic over the VPC connector; general internet
      # egress (e.g. to Identity Platform for JWT verification, if it's external) still goes out
      # normally rather than being forced through this project's NAT, which this configuration
      # does not provision.
      egress = "PRIVATE_RANGES_ONLY"
    }

    containers {
      image = coalesce(var.upload_api_image, "us-docker.pkg.dev/cloudrun/container/hello")

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "512Mi"
        }
      }

      env {
        name  = "IMAGES_LANDING_BUCKET"
        value = google_storage_bucket.images_landing.name
      }

      env {
        name  = "SIGNED_URL_EXPIRY_SECONDS"
        value = "900" # 15 minutes, architecture.md §2
      }
    }
  }

  labels = var.labels
}

resource "google_cloud_run_v2_service" "image_processor" {
  name     = "${var.name_prefix}-image-processor"
  project  = var.project_id
  location = var.region

  # architecture.md §6: "Ingress to the processor is not public at all ... the only thing that
  # can reach it is the push subscription." INGRESS_TRAFFIC_INTERNAL_ONLY restricts callers to
  # traffic from within the VPC/project (which includes Pub/Sub push over the private path);
  # roles/run.invoker (pubsub.tf) restricts *who*, this restricts *from where*.
  ingress = "INGRESS_TRAFFIC_INTERNAL_ONLY"

  template {
    service_account = google_service_account.image_processor.email

    scaling {
      min_instance_count = var.image_processor_min_instances
      max_instance_count = var.image_processor_max_instances
    }

    vpc_access {
      network_interfaces {
        network    = google_compute_network.vpc.id
        subnetwork = google_compute_subnetwork.private.id
      }
      egress = "PRIVATE_RANGES_ONLY"
    }

    containers {
      image = coalesce(var.image_processor_image, "us-docker.pkg.dev/cloudrun/container/hello")

      resources {
        limits = {
          cpu    = "2"
          memory = "2Gi"
        }
      }

      env {
        name  = "IMAGES_LANDING_BUCKET"
        value = google_storage_bucket.images_landing.name
      }

      env {
        name  = "IMAGES_DERIVED_BUCKET"
        value = google_storage_bucket.images_derived.name
      }

      env {
        name  = "BQ_DATASET"
        value = google_bigquery_dataset.image_metadata.dataset_id
      }

      env {
        name  = "BQ_TABLE"
        value = google_bigquery_table.image_events.table_id
      }
    }

    # architecture.md §4: "Cloud Run recommends implementing retries for anything beyond 15
    # minutes" and the max configurable is 3600s — verified in README.md §11. Left well under the
    # ceiling; Pub/Sub's own retry/backoff (pubsub.tf) is the resilience mechanism for anything
    # that doesn't finish in time.
    timeout = "300s"
  }

  labels = var.labels
}
