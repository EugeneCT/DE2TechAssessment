# Reproducible GCP infrastructure

This directory is the Terraform implementation of the architecture in
[`../README.md`](../README.md). It is schema-validated against pinned
`hashicorp/google` and `hashicorp/google-beta` 7.41.0 providers. It has not been applied because
this assessment workspace has no GCP project or credentials.

## What Terraform creates

- required project APIs and an Artifact Registry Docker repository;
- regional CMEK keys and service-agent permissions;
- a custom-mode VPC, private subnet, secondary GKE ranges, Private Google Access and a Private
  Service Connect endpoint;
- an optional VPC Service Controls perimeter that attaches to an existing organization access
  policy;
- three private, CMEK-encrypted GCS buckets: API landing, Kafka landing and derived images;
- lifecycle deletion after seven days, with object versioning and GCS soft delete disabled so
  deleted generations are not silently retained for another seven days;
- Google Managed Service for Apache Kafka, replicated topics, managed Kafka Connect and the
  Kafka-to-Pub/Sub sink connector;
- a private-node regional GKE cluster and autoscaling node pool for the company-managed Kafka
  Streams workload, plus Workload Identity and its least-privilege storage/Kafka grants;
- upload and image-processing Cloud Run services;
- a global HTTPS load balancer, managed certificate, serverless NEG and Cloud Armor rate-limit
  policy in front of the upload API;
- Binary Authorization attestor/note/policy requiring CI attestations for the GKE cluster;
- Pub/Sub event, retry and dead-letter routing with authenticated push;
- separate BigQuery business and raw-DLQ tables, seven-day partition expiry, and an authorized
  analyst view;
- per-workload service accounts, custom resource-scoped roles, group-based access, and GitHub
  Actions Workload Identity Federation.

The infrastructure is reproducible; the application binaries are deliberately inputs.
`upload_api_image`, `image_processor_image`, and the Kafka Streams image used by the Kubernetes
deployment must be immutable Artifact Registry digests produced by CI. Terraform should not
build application source.

## Prerequisites

1. A billed GCP project and a bootstrap principal able to enable APIs and create IAM resources.
2. Real group emails, GitHub `owner/repo`, and immutable container-image digests.
3. An organization Access Context Manager policy ID only when VPC Service Controls is enabled.
4. A separately bootstrapped GCS Terraform-state bucket. A backend cannot safely create the
   bucket that stores its own state.
5. DNS control for `upload_api_domain`; Google-managed certificate provisioning waits until the
   hostname resolves to the Terraform-created global load-balancer IP.
6. A CI attestation signer with permission to sign the Binary Authorization attestor before the
   first GKE workload rollout.
7. Sufficient regional quota for Managed Kafka, Kafka Connect, GKE and Cloud Run.

Copy `terraform.tfvars.example`, replace every placeholder, then run:

```bash
terraform init
terraform fmt -check -recursive
terraform validate
terraform plan -out=tfplan
terraform apply tfplan
```

## What validation proves

`terraform fmt -check -recursive` and `terraform validate` pass locally. Validation proves the
HCL is internally consistent with the pinned provider schemas. It does not prove quota,
organization-policy compatibility, DNS ownership, application health, or runtime permissions;
those require a reviewed plan and an apply in the target project.

## Deliberate boundaries

- Organization/folder policies and the Access Context Manager access policy are organization
  bootstrap resources, not owned by an individual application project.
- Terraform provisions GKE and Workload Identity, while the versioned Kafka Streams Kubernetes
  Deployment is released by CI after the cluster exists.
- Looker Studio reports are report assets, not cloud infrastructure. They consume the authorized
  BigQuery view.
- The design is single-region. Terraform can recreate it in another supported region, but this
  is not active-active disaster recovery and does not preserve data through a regional loss.
- BigQuery partition expiration makes rows unavailable at the retention boundary, but Google
  retains deleted data temporarily for time travel and fail-safe recovery. A requirement for
  immediate physical erasure is incompatible with BigQuery and needs a different store.
