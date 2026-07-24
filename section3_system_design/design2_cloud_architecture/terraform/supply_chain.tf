resource "google_container_analysis_note" "image_platform" {
  project = var.project_id
  name    = "${var.name_prefix}-attestation-note"

  attestation_authority {
    hint {
      human_readable_name = "${var.name_prefix} CI image attestor"
    }
  }
}

resource "google_binary_authorization_attestor" "image_platform" {
  project = var.project_id
  name    = "${var.name_prefix}-ci-attestor"

  attestation_authority_note {
    note_reference = google_container_analysis_note.image_platform.name
  }
}

resource "google_binary_authorization_policy" "image_platform" {
  project                       = var.project_id
  global_policy_evaluation_mode = "ENABLE"
  description                   = "Require CI attestation for workloads admitted to the regional GKE cluster."

  default_admission_rule {
    evaluation_mode         = "ALWAYS_ALLOW"
    enforcement_mode        = "ENFORCED_BLOCK_AND_AUDIT_LOG"
    require_attestations_by = []
  }

  cluster_admission_rules {
    cluster                 = "${var.region}.${google_container_cluster.kafka_streams.name}"
    evaluation_mode         = "REQUIRE_ATTESTATION"
    enforcement_mode        = "ENFORCED_BLOCK_AND_AUDIT_LOG"
    require_attestations_by = [google_binary_authorization_attestor.image_platform.name]
  }
}
