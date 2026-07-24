# No project ID is hardcoded anywhere in this configuration — it must be supplied via
# terraform.tfvars (see terraform.tfvars.example) or -var on every invocation.

variable "project_id" {
  description = "GCP project ID hosting the image-processing platform. No default: never accept an implicit project."
  type        = string
}

variable "region" {
  description = "Single region for all data-plane resources (README.md S3 assumption: asia-southeast1, treated as Singapore-based). Nothing in the design depends on the specific region, but everything must share one for latency and egress."
  type        = string
  default     = "asia-southeast1"
}

variable "environment" {
  description = "Environment label (dev/staging/prod). README.md §5 calls for environment separation by project under a folder hierarchy — this variable labels resources within whichever project this configuration is applied to."
  type        = string
  default     = "prod"
}

variable "name_prefix" {
  description = "Prefix applied to resource names, e.g. bucket names must be globally unique across all of GCS."
  type        = string
  default     = "image-platform"
}

variable "purge_retention_days" {
  description = "The 7-day purge window (README.md §6, assumption S3.11). Drives both the GCS lifecycle-delete age and the BigQuery partition expiration."
  type        = number
  default     = 7

  validation {
    condition     = var.purge_retention_days > 0 && var.purge_retention_days <= 30
    error_message = "purge_retention_days must be a small positive number of days; this design's cost and compliance argument depends on it staying near 7."
  }
}

variable "kms_rotation_period_seconds" {
  description = "CMEK rotation period in seconds. README.md §6: \"Keys are regional, co-located with the data, on a 90-day rotation.\" 90 days = 7776000 seconds."
  type        = number
  default     = 7776000
}

variable "vpc_cidr" {
  description = "Primary IPv4 CIDR range for the single private subnet."
  type        = string
  default     = "10.20.0.0/20"
}

variable "upload_api_image" {
  description = "Container image (by digest, per README.md §8 — never a mutable tag) for the upload-api Cloud Run service. No default: this must be supplied at apply time, once an image actually exists in Artifact Registry."
  type        = string
  default     = null
}

variable "image_processor_image" {
  description = "Container image (by digest) for the image-processor Cloud Run service. No default, for the same reason as upload_api_image."
  type        = string
  default     = null
}

variable "upload_api_min_instances" {
  description = "architecture.md §7: min-instances = 1 only on upload-api, where a cold start is visible to a waiting user."
  type        = number
  default     = 1
}

variable "upload_api_max_instances" {
  description = "Cost ceiling and safety valve (architecture.md §7)."
  type        = number
  default     = 20
}

variable "image_processor_min_instances" {
  description = "The processor runs asynchronously and can afford to start cold (architecture.md §7)."
  type        = number
  default     = 0
}

variable "image_processor_max_instances" {
  description = "Bounds the worst-case bill and stops the processor from stampeding BigQuery and GCS (architecture.md §7)."
  type        = number
  default     = 50
}

variable "upload_api_domain" {
  description = "DNS name mapped to the HTTPS load balancer for upload-api. The certificate remains pending until DNS points at the allocated address."
  type        = string
  default     = "upload-api.example.com"
}

variable "analysts_group_email" {
  description = "Google Group for read-only analysts (README.md §5: IAM bindings go on Google Groups, never individuals). Placeholder domain — replace with the real identity-provider group before applying."
  type        = string
  default     = "image-platform-analysts@example.com"
}

variable "platform_engineers_group_email" {
  description = "Google Group for the engineers who own this Terraform and the KMS key admin role."
  type        = string
  default     = "image-platform-engineers@example.com"
}

variable "on_call_group_email" {
  description = "Google Group for on-call, granted read-only observability access (Cloud Monitoring/Logging viewer)."
  type        = string
  default     = "image-platform-oncall@example.com"
}

variable "github_actions_repo" {
  description = "GitHub \"owner/repo\" allowed to federate through Workload Identity (README.md §5: WIF, no service-account keys). Placeholder — replace with the real repository before applying."
  type        = string
  default     = "example-org/example-repo"
}

variable "enable_vpc_service_controls" {
  description = "VPC Service Controls perimeters attach to an org-level Access Context Manager policy that must already exist and is normally a org-wide singleton outside this project's Terraform. Defaults to false so this configuration validates and could apply cleanly against a project with no such policy; flip to true and supply access_context_manager_policy_id once one exists."
  type        = bool
  default     = false
}

variable "access_context_manager_policy_id" {
  description = "Numeric ID of an existing Access Context Manager access policy (org-level, created once outside this configuration). Required only when enable_vpc_service_controls = true."
  type        = string
  default     = null
}

variable "labels" {
  description = "Common labels applied to labelable resources."
  type        = map(string)
  default = {
    system = "image-platform"
  }
}
