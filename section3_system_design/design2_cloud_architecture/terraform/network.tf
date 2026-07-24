# architecture.md §6, "GKE → GCS / Pub/Sub / BigQuery: Private Google Access / Private Service
# Connect — traffic to Google APIs stays on Google's network instead of egressing to the public
# internet." This file covers the VPC, the private subnet, and Private Google Access. The GKE
# node pools that would attach to this subnet are out of scope (see kms.tf header note) — the
# subnet and PGA are still real, load-bearing prerequisites for the Cloud Run VPC egress wired up
# in run.tf.

resource "google_compute_network" "vpc" {
  name                    = "${var.name_prefix}-${var.environment}"
  project                 = var.project_id
  auto_create_subnetworks = false
  routing_mode            = "REGIONAL"
}

resource "google_compute_subnetwork" "private" {
  name          = "${var.name_prefix}-${var.environment}-${var.region}"
  project       = var.project_id
  region        = var.region
  network       = google_compute_network.vpc.id
  ip_cidr_range = var.vpc_cidr

  # The mechanism named in README.md §6: lets resources in this subnet reach Google APIs by
  # private IP instead of the public internet, without needing a separate PSC endpoint for basic
  # API reachability.
  private_ip_google_access = true

  secondary_ip_range {
    range_name    = "gke-pods"
    ip_cidr_range = "10.24.0.0/14"
  }

  secondary_ip_range {
    range_name    = "gke-services"
    ip_cidr_range = "10.28.0.0/20"
  }

  log_config {
    aggregation_interval = "INTERVAL_5_SEC"
    flow_sampling        = 0.5
    metadata             = "INCLUDE_ALL_METADATA"
  }
}

# No public IP for anything in this design (README.md §6: "Nodes are private, with no external
# IPs"; architecture.md: brokers "reachable only through an internal load balancer with no public
# IP"). This project-wide constraint is normally an org policy
# (constraints/compute.vmExternalIpAccess, README.md §5's table) rather than a per-resource
# setting; org policies are out of scope here for the same reason noted in iam.tf, so it is
# enforced resource-by-resource instead (Cloud Run has no external IP concept of its own — see
# run.tf's ingress settings).

# --- Private Service Connect endpoint for Google APIs ---
# An alternative/complement to Private Google Access: a PSC endpoint puts a specific internal IP
# address in the VPC that resolves Google API traffic, rather than relying on the subnet-level
# PGA flag alone. Included because architecture.md explicitly names PSC, not just PGA. Schema
# confirmed against `terraform validate` against provider 7.41.0; the "all Google APIs" bundle is
# targeted via the google_compute_global_forwarding_rule target = "all-apis" convention.
resource "google_compute_global_address" "psc_googleapis" {
  name          = "${var.name_prefix}-${var.environment}-psc-googleapis"
  project       = var.project_id
  purpose       = "PRIVATE_SERVICE_CONNECT"
  address_type  = "INTERNAL"
  network       = google_compute_network.vpc.id
  address       = cidrhost(var.vpc_cidr, -5)
  prefix_length = 32
}

resource "google_compute_global_forwarding_rule" "psc_googleapis" {
  name                  = "${var.name_prefix}-${var.environment}-psc-googleapis"
  project               = var.project_id
  network               = google_compute_network.vpc.id
  ip_address            = google_compute_global_address.psc_googleapis.id
  target                = "all-apis"
  load_balancing_scheme = ""
}

# --- VPC Service Controls perimeter (README.md §5) ---
# "A perimeter means that even a valid stolen credential cannot copy the landing bucket into a
# project outside the perimeter, or run a BigQuery export to an external destination."
#
# A service perimeter attaches to an Access Context Manager *access policy*, which is an
# org-level singleton created once outside any single project's Terraform (it is not itself
# something this project's service account would typically have permission to create). Rather
# than fabricate that org-level resource, this perimeter is guarded by enable_vpc_service_controls
# (default false) and expects an existing policy ID. It still validates with the flag off, and
# genuinely applies once a real policy ID is supplied.
resource "google_access_context_manager_service_perimeter" "image_platform" {
  count = var.enable_vpc_service_controls ? 1 : 0

  provider = google-beta
  parent   = "accessPolicies/${var.access_context_manager_policy_id}"
  name     = "accessPolicies/${var.access_context_manager_policy_id}/servicePerimeters/${replace(var.name_prefix, "-", "_")}_${var.environment}"
  title    = "${var.name_prefix}-${var.environment}"

  status {
    resources = ["projects/${data.google_project.current.number}"]
    restricted_services = [
      "storage.googleapis.com",
      "bigquery.googleapis.com",
      "pubsub.googleapis.com",
      "managedkafka.googleapis.com",
      "container.googleapis.com",
      "run.googleapis.com",
    ]

    vpc_accessible_services {
      enable_restriction = true
      allowed_services = [
        "storage.googleapis.com",
        "bigquery.googleapis.com",
        "pubsub.googleapis.com",
        "managedkafka.googleapis.com",
        "container.googleapis.com",
        "run.googleapis.com",
      ]
    }
  }
}
