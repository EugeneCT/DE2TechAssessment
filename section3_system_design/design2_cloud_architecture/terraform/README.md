# Terraform — Section 3, Design 2 (GCP image-processing platform)

**Validated, never applied.** There is no GCP project or credential in this environment
(assumptions.md S3.13). Every command below was actually run against the real HashiCorp
`google`/`google-beta` provider schema, and `terraform validate` genuinely checks resource
attributes against that schema — but nothing has been planned, applied, or deployed. No GCP
resource named in this directory exists anywhere. Treat every claim below as "the HCL is
internally consistent and schema-correct," not as "this infrastructure works" or "this was
tested against real GCP."

This Terraform is the code encoding of the design in [`../README.md`](../README.md) and
[`../architecture.md`](../architecture.md). Read those first — this file explains how the `.tf`
files map onto that design and what running them offline actually proved.

## What this does and does not do

**Does:**
- Encodes the load-bearing resources named in the architecture: CMEK (KMS), the two 7-day-purge
  mechanisms (GCS lifecycle + BigQuery partition expiration), the two Cloud Run services, the
  private VPC/subnet, least-privilege IAM on groups and per-workload service accounts, and
  Workload Identity Federation for CI.
- Additionally encodes Pub/Sub (topics, DLQ, the push subscription with OIDC, the code-free
  BigQuery subscription) and the BigQuery authorized view for analysts. These weren't on the
  task's minimum file list, but they're the concrete mechanism behind two claims the design
  makes by name — "the processor can require `roles/run.invoker` and reject anything that is not
  Pub/Sub" and "analysts read authorized views, never the base table" — so leaving them out would
  have left those claims unverified against a schema.
- Passes `terraform fmt -check -recursive`, `terraform init -backend=false`, and
  `terraform validate`, all offline, all pasted below.

**Does not:**
- **Apply, plan, or deploy anything.** No `terraform plan` was run (it needs real provider
  credentials and a real project this environment doesn't have) and no state file exists.
- **Encode the Kafka/GKE/Strimzi stack.** Ingest path B (architecture.md §3) — the GKE cluster,
  the Strimzi operator, the Kafka brokers, Kafka Connect, and the Pub/Sub sink connector bridging
  Kafka into `image-events` — is not in this Terraform. It is a genuinely large additional
  surface (a GKE cluster, node pools, and Strimzi's own custom resources, which aren't standard
  Terraform provider resources at all — Strimzi is applied as Kubernetes manifests, typically via
  the `kubernetes`/`helm` providers or `kubectl`, once a cluster exists). Encoding it credibly
  would roughly double this deliverable's scope for a task that named KMS, Storage, BigQuery,
  IAM, Cloud Run and Network as the "cover at minimum" list. Both ingest paths converge on the
  same `image-events` Pub/Sub topic (`pubsub.tf`), which *is* encoded — only the Kafka side of
  the bridge is missing.
- **Encode the external Application Load Balancer + Cloud Armor in front of `upload-api`**
  (README.md §3's chosen ingest path). A global HTTPS LB, backend service, URL map, managed SSL
  certificate and Cloud Armor security policy are a meaningful chunk of config in their own
  right. `upload-api`'s Cloud Run ingress is left at `INGRESS_TRAFFIC_ALL` because there is no LB
  resource here to restrict it to — see the comment in `run.tf`.
- **Encode org-level policies.** README.md §5's org-policy table
  (`iam.allowedPolicyMemberDomains`, `storage.uniformBucketLevelAccess`,
  `storage.publicAccessPrevention`, `iam.disableServiceAccountKeyCreation`,
  `gcp.restrictNonCmekServices`, `compute.vmExternalIpAccess`) is `google_org_policy_policy`,
  which attaches to an organization or folder node, not a project. This environment has no
  organization to attach to, and fabricating one would misrepresent the design's own claim that
  these are org-wide guarantees. Where a project-level equivalent exists (UBLA and PAP as bucket
  attributes, for instance), it's set directly on the resource instead — see `storage.tf`.
- **Create the Access Context Manager access policy** VPC Service Controls perimeters attach to.
  That policy is an org-level singleton created once, outside any single project's Terraform.
  `network.tf`'s perimeter resource is real and guarded by `enable_vpc_service_controls`
  (default `false`) with a `access_context_manager_policy_id` variable for an existing policy.
- **Encode CMEK on GKE broker Persistent Disks** — named in README.md §6, but GKE itself is out
  of scope (above), so there is no disk to attach a key to.

## Commands run, verbatim

```
$ export PATH="$HOME/.local/bin:$PATH"   # terraform 1.9.8, not on PATH by default in this environment
$ cd section3_system_design/design2_cloud_architecture/terraform

$ terraform fmt -check -recursive
(no output — exit 0, nothing to reformat)

$ rm -rf .terraform .terraform.lock.hcl && terraform init -backend=false
Initializing provider plugins...
- Finding hashicorp/google versions matching "7.41.0"...
- Finding hashicorp/google-beta versions matching "7.41.0"...
- Installing hashicorp/google-beta v7.41.0...
- Installed hashicorp/google-beta v7.41.0 (signed by HashiCorp)
- Installing hashicorp/google v7.41.0...
- Installed hashicorp/google v7.41.0 (signed by HashiCorp)
Terraform has created a lock file .terraform.lock.hcl to record the provider
selections it made above. Include this file in your version control repository
so that Terraform can guarantee to make the same selections by default when
you run "terraform init" in the future.

Terraform has been successfully initialized!

$ terraform validate
Success! The configuration is valid.
```

`init -backend=false` reaches the public Terraform Registry to download the real provider
plugins — that is real network access to `registry.terraform.io`, confirmed working in this
environment, not a mock. It is not a connection to GCP; no GCP credential was presented or used
anywhere in this process.

## Resource count by file

| File | Resources (+ data sources) | Concern |
|---|---|---|
| `kms.tf` | 6 + 1 data | Key ring, two CMEK keys (storage, BigQuery), service-agent grants, key-admin/data-admin separation |
| `storage.tf` | 2 | `images-landing`, `images-derived` — UBLA, PAP, CMEK, versioning off, 7-day lifecycle delete |
| `bigquery.tf` | 5 | Metadata dataset + partitioned table (7-day partition expiration), views dataset, authorized view, authorized-view registration |
| `iam.tf` | 21 | 3 service accounts, 3 custom roles, resource-scoped bindings, group bindings, Workload Identity Federation pool + provider |
| `pubsub.tf` | 12 | Topic, DLQ topic, GCS notification, push subscription (OIDC), BigQuery subscription, service-agent grants, invoker binding |
| `run.tf` | 2 | `upload-api` (public, `min=1`) and `image-processor` (internal-only, `min=0`) Cloud Run v2 services |
| `network.tf` | 5 | VPC, private subnet (Private Google Access), PSC endpoint for Google APIs, VPC-SC perimeter (flag-guarded) |
| `variables.tf` | 0 | 19 variables, no hardcoded project ID |
| `versions.tf` | 0 | Pinned `required_version` and exact provider versions |
| `outputs.tf` | 0 | 18 outputs |
| **Total** | **53 resources + 1 data source** | |

Counted with `grep -cE '^(resource|data) "' *.tf` per file, `grep -hcE ... | awk` for the total.

## What a real deployment would additionally need

None of this has been attempted here — no project exists to attempt it against — but for the
record, in order:

1. **A real GCP project** with billing enabled, and the caller running Terraform holding (at
   minimum) `roles/owner` or an equivalent custom role during first apply.
2. **API enablement** for every service used: Cloud KMS, Cloud Storage, BigQuery, Cloud Run,
   Pub/Sub, Compute Engine (for the VPC/PSC resources), IAM, Access Context Manager (if VPC-SC is
   turned on), and IAM Credentials (for Workload Identity Federation token exchange). Each is a
   `google_project_service` resource or a one-time `gcloud services enable` — not included here,
   since enabling APIs into a project that doesn't exist has nothing to validate against.
3. **A Terraform state backend** — a versioned GCS bucket with the backend's native state
   locking, per README.md §8 ("remote state in a versioned GCS bucket"). This configuration has
   no `backend` block at all (`init -backend=false` is exactly the flag that skips needing one);
   a real deployment adds a `backend "gcs"` block pointing at that bucket.
4. **Real values for every placeholder variable** — `project_id`, the three group emails, the
   GitHub repo, and container image digests that don't yet exist because no image has been built.
   See `terraform.tfvars.example`.
5. **The Access Context Manager access policy**, if `enable_vpc_service_controls` is turned on —
   created once at the org level, outside this configuration (see above).
6. **The GKE/Strimzi Kafka stack and the external LB + Cloud Armor**, both explicitly out of
   scope here (see above) — a real deployment needs both; this repository does not provide them.
7. **`terraform plan`, reviewed by a human, then `apply`** — genuinely never run against this
   configuration. The moment a real `project_id` exists, everything above this line stops being
   hypothetical and plan/apply becomes possible; nothing about that step happened in this
   environment.

## How the files map to the architecture diagram

Referencing [`../architecture.md`](../architecture.md)'s data-plane and control-plane Mermaid
diagrams:

| Diagram node(s) | File |
|---|---|
| `LAND` (`images-landing`), `DERV` (`images-derived`) | `storage.tf` |
| `TOPIC` (`image-events`), `SUB` (push subscription), `DLQ` (`image-events-dlq`) | `pubsub.tf` |
| `API` (`upload-api`), `PROC` (`image-processor`) | `run.tf` |
| `BQ` (`image_metadata.image_events`), `VIEWS` (authorized views) | `bigquery.tf` |
| `KMS` (control-plane diagram) | `kms.tf` |
| `IAM` (control-plane diagram): groups, custom roles, per-component service accounts | `iam.tf` |
| `WIF` (control-plane diagram) | `iam.tf` (the `google_iam_workload_identity_pool*` resources) |
| The VPC-SC perimeter, private subnet, PSC endpoint (`"...inside a VPC-SC perimeter"` in the
  data-plane diagram's region subgraph label) | `network.tf` |
| `BRK`, `CON` (Kafka brokers, Kafka Connect) | **Not encoded** — see "What this does and does
  not do" |
| `TF`, `AR` (Terraform itself, Artifact Registry) | Not GCP resources this configuration
  creates — `TF` is this directory; `AR` (Artifact Registry repository) is a small omission not
  called out above and could reasonably be added, but wasn't, to keep the deliverable to the
  named scope |
| `LOOK`, `BIE` (Looker Studio, BI Engine) | Not Terraform-managed resources in the sense the
  rest of this list is — Looker Studio reports are created in the Looker Studio UI against the
  `bigquery.tf` view, and BI Engine is a BigQuery reservation
  (`google_bigquery_reservation`/`google_bigquery_bi_reservation`) not included here |

## Known gaps and honest uncertainty

- **PSC endpoint and VPC-SC perimeter schemas** validate against provider 7.41.0, but neither
  has been exercised against a real project — see the comments in `network.tf` for the specific
  reasoning behind each attribute choice (e.g. why `ip_address` references the address
  resource's `.id`, matching Google's own documented Terraform example for this pattern).
- **The Pub/Sub → BigQuery dead-letter subscription** (`pubsub.tf`) writes directly into
  `image_events`' schema with no code. Whether the JSON envelope Pub/Sub's own dead-lettering
  produces lines up field-for-field with that schema in practice is an operational question this
  offline validation cannot answer — flagged rather than asserted as correct.
- Nothing here was checked against `terraform plan` because no credentials exist to run one.
  `validate` catches schema errors (unknown attributes, wrong types, missing required fields) but
  not authorization errors, quota errors, or resource-level API constraints Google enforces only
  at apply time.
