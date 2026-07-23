# Pinned deliberately (see README.md "Maintenance"): an unpinned provider is a drift source,
# and this design's maintainability argument (§8 of ../architecture.md) rests on Terraform being
# a reproducible sole writer of infrastructure.
terraform {
  required_version = ">= 1.9.8, < 2.0.0"

  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "7.41.0"
    }
    google-beta = {
      source  = "hashicorp/google-beta"
      version = "7.41.0"
    }
  }
}

provider "google" {
  project = var.project_id
  region  = var.region
}

provider "google-beta" {
  project = var.project_id
  region  = var.region
}
