resource "google_compute_region_network_endpoint_group" "upload_api" {
  project               = var.project_id
  name                  = "${var.name_prefix}-upload-api-neg"
  region                = var.region
  network_endpoint_type = "SERVERLESS"

  cloud_run {
    service = google_cloud_run_v2_service.upload_api.name
  }
}

resource "google_compute_security_policy" "upload_api" {
  project     = var.project_id
  name        = "${var.name_prefix}-upload-api-waf"
  description = "Baseline edge protection for the public upload endpoint."

  rule {
    action   = "allow"
    priority = 2147483647
    match {
      versioned_expr = "SRC_IPS_V1"
      config {
        src_ip_ranges = ["*"]
      }
    }
    description = "Default allow after higher-priority rules."
  }

  rule {
    action   = "throttle"
    priority = 1000
    match {
      versioned_expr = "SRC_IPS_V1"
      config {
        src_ip_ranges = ["*"]
      }
    }
    rate_limit_options {
      conform_action = "allow"
      exceed_action  = "deny(429)"
      enforce_on_key = "IP"
      rate_limit_threshold {
        count        = 120
        interval_sec = 60
      }
    }
    description = "Protect the signed-URL endpoint from a single-source request flood."
  }
}

resource "google_compute_backend_service" "upload_api" {
  project               = var.project_id
  name                  = "${var.name_prefix}-upload-api-backend"
  protocol              = "HTTPS"
  load_balancing_scheme = "EXTERNAL_MANAGED"
  security_policy       = google_compute_security_policy.upload_api.id

  backend {
    group = google_compute_region_network_endpoint_group.upload_api.id
  }
}

resource "google_compute_url_map" "upload_api" {
  project         = var.project_id
  name            = "${var.name_prefix}-upload-api-url-map"
  default_service = google_compute_backend_service.upload_api.id
}

resource "google_compute_managed_ssl_certificate" "upload_api" {
  project = var.project_id
  name    = "${var.name_prefix}-upload-api-cert"
  managed {
    domains = [var.upload_api_domain]
  }
}

resource "google_compute_target_https_proxy" "upload_api" {
  project          = var.project_id
  name             = "${var.name_prefix}-upload-api-https-proxy"
  url_map          = google_compute_url_map.upload_api.id
  ssl_certificates = [google_compute_managed_ssl_certificate.upload_api.id]
}

resource "google_compute_global_address" "upload_api" {
  project = var.project_id
  name    = "${var.name_prefix}-upload-api-ip"
}

resource "google_compute_global_forwarding_rule" "upload_api" {
  project               = var.project_id
  name                  = "${var.name_prefix}-upload-api-https"
  target                = google_compute_target_https_proxy.upload_api.id
  ip_address            = google_compute_global_address.upload_api.id
  port_range            = "443"
  load_balancing_scheme = "EXTERNAL_MANAGED"
}
