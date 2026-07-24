# Section 3, Design 2 — Cloud Architecture for an Image-Processing Platform

A GCP architecture for a company whose business is processing images: two ingest paths (an
upload API and a company-managed Java Kafka Streams application), hosted processing code, a 7-day archive that purges
itself, and a BI resource for analysts.

This is a design document. Nothing here has been deployed — there is no GCP project or
credential in this environment, and the accompanying Terraform (`terraform/`) has been
validated offline and never applied (assumptions.md S3.13). Every claim below is a
design claim, not an observation of a running system, and the document says so wherever it
matters.

## Files

| File | What it is |
|---|---|
| [`mcp_generated_architecture/`](mcp_generated_architecture/README.md) | **Recommended diagram set for assessment:** one high-level diagram and two detailed supporting diagrams, each supplied as editable draw.io and rendered PNG |
| [`architecture.drawio`](architecture.drawio) | Original editable, hand-authored architecture diagram; retained as an alternative representation |
| [`architecture.md`](architecture.md) | The same architecture in Mermaid (renders inline on GitHub) plus the component-by-component walkthrough of the flow |
| [`architecture-dataplane.png`](architecture-dataplane.png) | Rendered data-flow diagram |
| [`architecture-controlplane.png`](architecture-controlplane.png) | Rendered control-plane diagram |
| [`terraform/`](terraform/) | A validated, never-applied Terraform subset; see `terraform/README.md` for the implemented resources and deliberate omissions |
| `README.md` | This file — the stakeholder concerns, the service trade-offs, the best-practice matrix, the assumptions |

### Recommended diagram reading order

| Order | Diagram | Purpose |
|---|---|---|
| 1 | [High-level architecture (PNG)](mcp_generated_architecture/generated-diagrams/gcp_image_platform_mcp_v4.png) · [editable draw.io](mcp_generated_architecture/generated-diagrams/gcp_image_platform_mcp_v4.drawio) | Start here. Shows the two ingestion routes, the Google-managed Kafka boundary, the company-managed Kafka Streams application inside GKE, and the shared processing/analytics path |
| 2 | [Detailed data flow (PNG)](mcp_generated_architecture/generated-diagrams/gcp_image_platform_detailed_data_flow.png) · [editable draw.io](mcp_generated_architecture/generated-diagrams/gcp_image_platform_detailed_data_flow.drawio) | Adds event contracts, acknowledgement boundaries, idempotency, retry/DLQ handling and seven-day retention |
| 3 | [Security, operations and resilience (PNG)](mcp_generated_architecture/generated-diagrams/gcp_image_platform_detailed_security_operations_v2.png) · [editable draw.io](mcp_generated_architecture/generated-diagrams/gcp_image_platform_detailed_security_operations_v2.drawio) | Adds identity, private networking, encryption, software supply-chain controls, observability, multi-zone availability and regional recovery |

All three diagrams describe the **same flow** at different levels of detail. Full GCP service
names are printed beside the icons so the diagrams do not assume that the assessor recognises
provider symbols. Their generation notes and Graphviz sources are in
[`mcp_generated_architecture/README.md`](mcp_generated_architecture/README.md).

The older data-plane and control-plane PNGs are rendered from the Mermaid source in
`architecture.md`; they are not exports of the original `architecture.drawio`.

## 1. The brief, and what actually constrains the design

From `README.md`, Section 3 / Design 2:

| Requirement | Where it is answered |
|---|---|
| Web app uploads images via an API | §3, ingest path A — signed URLs |
| A separate web app hosts a Kafka stream, **managed by the company's engineers** | §3, ingest path B — the Java Kafka Streams application runs on GKE and remains company-operated; the brokers are managed infrastructure |
| Existing processing code, hosted on the cloud | §3 — Cloud Run, container built from the engineers' code |
| Images **and their metadata** stored 7 days, then purged | §4 — two mechanisms, GCS lifecycle *and* BigQuery partition expiration |
| A BI resource for analysts | §3 — BigQuery + BI Engine + Looker Studio |
| Securing access as the company expands | §5 |
| Security at rest and in transit | §6 |
| Scaling to demand at low cost | §7 |
| Maintaining the environment and the processing scripts | §8 |
| The nine best-practice criteria | §9 |
| State your assumptions | §10 |

Three sentences in the brief do most of the design work: *"managed by the company's engineers"*
(the Java Kafka Streams application remains company-operated), *"images **and their metadata**"*
(separate purge mechanisms), and *"a Kafka stream that **uploads images**"* (bounded image
records enter Kafka, then the Streams application persists them to GCS).

### Stakeholder coverage at a glance

| Stakeholder concern | How the architecture addresses it | Detail |
|---|---|---|
| Secure access as the company expands | Google Groups instead of individual grants; separate workload service accounts; GKE Workload Identity and CI Workload Identity Federation; authorized BigQuery views; separate dev/staging/prod projects | §5 |
| Data security at rest and in transit | CMEK for supported storage services; TLS on every hop; IAM/SASL for Kafka; private GKE nodes and private Google API access; OIDC-authenticated Pub/Sub push; VPC Service Controls | §6 |
| Scale while keeping costs low | Pub/Sub buffers bursts; Cloud Run autoscales and can scale to zero; Kafka Streams and GKE scale on consumer lag; managed Kafka capacity follows sustained throughput; BigQuery is on-demand; seven-day retention bounds storage | §7 |
| Maintain the environment and processing scripts | Terraform and drift checks; CI tests; Artifact Registry scanning; digest-pinned images and Binary Authorization; controlled Cloud Run/GKE rollouts; monitoring tied to failure modes | §8 |

### End-to-end flow

1. **Upload route:** Web App A calls the upload API through the global load balancer and Cloud
   Armor. Cloud Run returns a short-lived signed URL, and the client uploads directly to
   `api-images-landing`. A GCS finalise notification publishes the canonical processing event.
2. **Kafka route:** the external service publishes a bounded image record to the `raw-images`
   topic in Google Cloud Managed Service for Apache Kafka. The company-owned Java Kafka Streams
   application on regional GKE validates it and writes it to `kafka-images-landing`. Only after
   GCS acknowledges the write does the application publish a small `image-landed` record.
   Google-managed Kafka Connect sinks that record to the canonical Pub/Sub topic.
3. **Shared processing route:** Pub/Sub invokes the private Cloud Run image processor using
   OIDC. The processor reads the correct landing object, performs idempotent image processing,
   writes the derivative to GCS and writes metadata to BigQuery. Analysts query authorized views
   through Looker Studio.

The two landing buckets deliberately have different event sources. Only the API bucket emits a
GCS notification; the Kafka bucket reaches Pub/Sub through the post-write Kafka event. This
avoids processing the Kafka route twice.

## 2. Kafka payload boundary

The external producer is outside scope and sends bounded image records to Managed Kafka. The
company-owned Java Kafka Streams application consumes each record, validates it and writes one
image object to `kafka-images-landing`. Only after the object write succeeds does it publish a
small `image-landed` event. Managed Kafka Connect sinks that event—not the image bytes—to Pub/Sub.

Because Kafka defaults are near 1 MiB, the producer, topic, broker and consumer limits must be
configured consistently and the application must enforce a maximum image size. Oversized media
goes to a Kafka dead-letter topic. The scalable evolution for much larger files is GCS-first
claim-check, but that is not the selected contract here.

## 3. Component choices, and the alternative each one beat

A list of services is not a design. For each component: what was chosen, what the obvious
alternative was, and what decided it.

| Need | Chosen | Obvious alternative | What decided it |
|---|---|---|---|
| Upload endpoint | **Cloud Run** `upload-api` behind a global external Application Load Balancer with Cloud Armor | GKE Ingress; App Engine; API Gateway + Cloud Functions | The endpoint does almost nothing — verify a JWT, mint a signed URL — so it should cost nothing when idle and need no cluster. Cloud Run scales to zero, deploys as a revision, and rolls back by shifting traffic. Cloud Armor gives WAF and rate limiting at Google's edge, before a container is ever woken |
| Image transfer | **V4 signed URL, client PUTs straight to GCS** | Bytes proxied through the API | S3.12. Proxying binds every upload to a container's memory and request timeout, and pays for the same bytes twice. See `architecture.md` §2, including what a signed URL costs you |
| Kafka Streams application | **Company-managed Java application on regional GKE Standard** | Cloud Run service; GCE managed instance group | Kafka Streams is an always-on consumer with partition assignment, rebalances and potentially local RocksDB state. GKE provides stable replicas, graceful rolling deployment, persistent volumes for state stores and autoscaling on consumer lag while the company retains operational ownership |
| Kafka brokers | **Google Cloud Managed Service for Apache Kafka**, private access across three zones | Strimzi on GKE; Kafka on GCE | S3.9 interprets “Kafka stream” as the application. Managed brokers remove patching, storage administration and partition rebalancing from the company without changing its ownership of the stream-processing code. Strimzi is the documented fallback if the stricter interpretation is required |
| Kafka → processing | **Managed Kafka Connect Pub/Sub Sink** consumes the `image-landed` output topic | Java application publishes directly | Keeps the cloud integration outside the business topology and gives both routes the same canonical Pub/Sub contract |
| Event trigger | **API bucket GCS notification + Kafka Connect**, converging on one Pub/Sub topic | Eventarc | Two landing buckets remove ambiguity: only `api-images-landing` emits processing notifications; `kafka-images-landing` is represented by the post-write Kafka event. No duplicate trigger filter is required |
| Processing | **Cloud Run** `image-processor` | Reuse the Kafka Streams GKE cluster; Cloud Run Jobs; Batch | The image processor is independent, stateless and bursty, so Cloud Run scales it separately and to zero. Sharing GKE would couple releases and capacity contention to the always-on Streams application. GKE wins only for sustained GPU-heavy work, specialist runtimes or processing beyond a request lifecycle |
| Image storage | **GCS Standard, regional, in the same region as the compute** | Nearline / Coldline for "archival"; Filestore; persistent disks | The word "archival" in the brief is a trap here. Nearline and Coldline have minimum storage durations (30 and 90 days) — objects deleted at day 7 are still billed for the full minimum. Standard is both cheaper and correct for a 7-day life |
| Metadata | **BigQuery**, partitioned by day, `partition_expiration_days = 7` | Cloud SQL (Postgres); Firestore; Bigtable | Two reasons, one decisive. The workload is analytical scans by analysts, not transactional point reads. And **partition expiration is a declarative table property** — it *is* the metadata purge mechanism. Cloud SQL would need a scheduled `DELETE`, which is code, a scheduler, and a failure mode where the job stops and the compliance requirement quietly stops being met without anyone noticing. Cloud SQL wins if you need single-row updates, sub-10 ms point lookups, or joins against operational tables; the brief describes none of those |
| Metadata write path | **Storage Write API from the processor**, plus a **Pub/Sub BigQuery subscription** for dead letters | One mechanism for both | Enriched rows (dimensions, EXIF, derived URI, processing duration) only exist after processing, so they need the coded path. Failure records need no enrichment, so they take the code-free path. Using the zero-code mechanism where enrichment is unnecessary is the efficient split |
| BI resource | **Looker Studio** over BigQuery, accelerated by **BI Engine** | Looker (Google Cloud core); self-hosted Superset or Metabase | Looker Studio is native to BigQuery, costs nothing per seat, and needs no infrastructure — right for a small analyst team. Looker (Google Cloud core) becomes right when a governed, version-controlled semantic layer matters more than setup cost. Self-hosting a BI tool means running and patching another service to solve a problem the platform already solves |
| Analyst access | **Authorized views + column policy tags** | `roles/bigquery.dataViewer` on the base table | Same reasoning as Design 1's Analytics team reading `v_member_profile` rather than `members`: least privilege applies to columns, not just verbs |
| Secrets | **Secret Manager**, mounted at runtime | Environment variables in the service definition; Kubernetes Secrets alone | Values in a service definition are visible to anyone with read access on the resource and end up in Terraform state; Kubernetes Secrets are base64, not encrypted, without application-layer encryption enabled |

## 4. The 7-day purge — two mechanisms, not one (S3.11)

The requirement most likely to be half-answered, so it gets its own section.

The brief says the images **and their metadata** must be purged after 7 days. They live in
different products with different deletion machinery:

| Surface | Mechanism |
|---|---|
| `api-images-landing`, `kafka-images-landing`, `images-derived` | GCS **Object Lifecycle Management**: `{ action: Delete, condition: { age: 7 } }` |
| `image_metadata.image_events` | BigQuery **partition expiration** of 7 days, on a table partitioned by `DATE(ingested_at)` |

A design that sets only the bucket rule ships an environment where the images are gone and every
piece of metadata about them is retained indefinitely. That is a compliance miss that is easy to
ship and hard to notice, because the bucket looks right.

Three details that decide whether it actually works, spelled out in
[`architecture.md` §6](architecture.md#6-storage-and-the-7-day-purge): object versioning must
stay off or `Delete` merely archives; partition expiry drops whole partitions, so set 6 days if
7 is a hard ceiling rather than a target; and the other surfaces that hold image identifiers
(the Kafka topic, Pub/Sub retention, Cloud Logging buckets) need bounding too, or "purged from
the environment" is not true.

**The control that protects the control.** The lifecycle rule is one API call away from being
deleted, silently. Terraform is the only writer of infrastructure, humans do not hold
`storage.buckets.update` in prod, a Cloud Asset Inventory check asserts the rule still exists,
and an alert fires on any `storage.buckets.update` audit-log entry against those buckets.

## 5. Securing access to the environment as the company expands

The failure this section designs against is specific: at ten people you grant access to
individuals and it works; at two hundred, nobody can answer "who can read the images bucket",
and offboarding misses grants. Everything below exists so that the answer to that question stays
computable.

**IAM bindings go on Google Groups, never on individuals.** `group:image-platform-analysts@…`,
not `user:alice@…`. Changing someone's access becomes a group-membership change in the identity
provider, inside the joiner/mover/leaver process the company already runs — not an IAM edit that
requires re-reasoning about the privilege model. This is the same reasoning as Design 1's group
roles, one layer up: the grant matrix stays the unit of review, and membership is what changes.

**One service account per component, with a custom role, granted at the resource.** The processor
gets `storage.objects.get` on the landing bucket and `storage.objects.create` on the derived
bucket — not `roles/storage.objectAdmin`, which would also grant delete, and not at project
scope, which would grant it on every bucket. Predefined roles are a starting point; where they
over-grant, a custom role replaces them.

**Workload Identity Federation, so no service-account keys exist.** CI (GitHub Actions) exchanges
its OIDC token for a short-lived GCP access token. There is no JSON key to commit to a repo,
paste into a wiki, or leave on a laptop. This is enforced rather than encouraged:
`constraints/iam.disableServiceAccountKeyCreation` at the org level means nobody in a hurry can
undo it. GKE workloads use Workload Identity for the same reason — brokers and Connect get
identity from the cluster, not from a mounted key.

**VPC Service Controls around the project.** IAM answers "may this principal do this?"; it does
not answer "may this data leave?". A perimeter means that even a valid stolen credential cannot
copy the landing bucket into a project outside the perimeter, or run a BigQuery export to an
external destination. This is the control that covers credential compromise, which IAM by itself
does not.

**Org policies that make whole classes of mistake impossible:**

| Constraint | Prevents |
|---|---|
| `iam.allowedPolicyMemberDomains` | Granting access to a principal outside the company's domain |
| `storage.publicAccessPrevention` | A bucket ever becoming public, including by accident |
| `storage.uniformBucketLevelAccess` | Per-object ACLs quietly reintroducing a hole the IAM policy closed |
| `iam.disableServiceAccountKeyCreation` | Long-lived keys existing at all |
| `gcp.restrictNonCmekServices` | A new resource being created without CMEK because someone forgot |
| `compute.vmExternalIpAccess` | A GKE node or VM acquiring a public IP |

**Environment separation by project, under a folder hierarchy.** dev, staging and prod are
separate projects. A grant made in dev cannot reach prod data, and the blast radius of a
misconfiguration is one environment.

**Reviewability.** Cloud Asset Inventory answers "who has access to X" as a query rather than an
investigation. IAM Recommender surfaces roles granted but not used, which is where over-grant
accumulates. Data Access audit logs are enabled on GCS and BigQuery — worth calling out
explicitly, because data-read audit logs are **off by default** and they cost money, so
"we have audit logs" is usually false for exactly the reads you care about.

## 6. Security of data at rest and in transit

### At rest

Everything in GCP is encrypted at rest by default with Google-managed keys. This design uses
**customer-managed encryption keys (CMEK)** in Cloud KMS on the landing bucket, the derived
bucket, the BigQuery dataset, and supported managed Kafka storage. GKE application state
volumes use CMEK-backed Persistent Disk, plus application-layer secrets encryption for etcd.

**Why CMEK rather than the default.** The key lifecycle belongs to the company. The key can be
rotated, disabled or destroyed independently of Google — which is what an auditor asking "prove
this data is unrecoverable" actually wants, and it gives the 7-day purge a hard backstop:
destroying the key renders the ciphertext inert regardless of whether a lifecycle rule fired.
Keys are regional, co-located with the data, on a 90-day rotation.

**What CMEK costs, stated plainly.** A KMS key plus per-operation charges, and a real
self-inflicted-outage risk — disable or destroy the key and the data is unreadable, including by
the people who need it. Mitigations: rotate rather than destroy; separate the key-admin role
from the data-admin role so no single principal can both read the data and destroy its key; and
`constraints/gcp.restrictNonCmekServices` so CMEK is mandatory rather than remembered.

### In transit

| Hop | Protection |
|---|---|
| Client → load balancer | TLS 1.2+, Google-managed certificate, HSTS |
| Client → GCS via signed URL | HTTPS to the GCS endpoint; the URL is signed, scoped to one object path and one method, and expires in 15 minutes |
| GKE Kafka Streams app → managed brokers | TLS plus IAM/SASL authentication over private networking; brokers have no public endpoint |
| GKE → GCS / Pub/Sub / BigQuery | **Private Google Access / Private Service Connect** — traffic to Google APIs stays on Google's network instead of egressing to the public internet. Nodes are private, with no external IPs |
| Pub/Sub → Cloud Run | HTTPS with an **OIDC token**, so the processor requires `roles/run.invoker` and rejects anything that is not the subscription |
| Analyst → Looker Studio → BigQuery | TLS; authentication through the same Google identity, so there is no second credential store |

Ingress to the processor is not public at all: `image-processor` is deployed with internal-only
ingress, so the only thing that can reach it is the push subscription.

## 7. Scaling to meet demand while keeping costs low

**The shape of the workload is bursty and event-driven**, so the design pays for work done
rather than capacity provisioned.

- **Pub/Sub is the shock absorber.** A burst lands in a topic, not on a service. You pay per
  message published and delivered, with no provisioned capacity to size in advance and no
  throughput ceiling to plan for.
- **Cloud Run scales to zero** between bursts. Billing is per request plus CPU and memory during
  request processing. `min-instances = 1` is set only on `upload-api`, where a cold start is
  visible to a waiting user; the processor runs asynchronously and can afford to start cold.
- **`max-instances` is both a cost ceiling and a safety valve.** It bounds the worst-case bill
  during a traffic spike and stops the processor from stampeding BigQuery and GCS. Past the cap,
  Pub/Sub retries rather than drops (§5 of `architecture.md`), so the effect is added latency,
  not lost images.
- **Storage cost is capped by construction, not by discipline.** This is the unusual property of
  this platform. Because the lifecycle rule deletes at 7 days, the storage bill is a function of
  seven days of traffic, not of how long the company has been operating. At an illustrative
  100,000 images/day of 3 MB, steady state is ~2.1 TB — order of tens of dollars a month at
  Standard regional list pricing — and it does not grow next year. Most platforms' storage bill
  is a ratchet; here the compliance requirement turns it into a constant.
- **Storage class matters more than it looks.** Nearline and Coldline are the reflex choice for
  "archival" and are wrong here: their 30- and 90-day minimum storage durations mean an object
  deleted on day 7 is still billed as though it lived the minimum. Standard is both correct and
  cheaper for a 7-day life.
- **BigQuery on-demand pricing suits spiky analyst use** — you pay per TB scanned and nothing
  when nobody is querying. Partitioning by day plus clustering means a dashboard filtered to
  yesterday scans one partition rather than the table, and the 7-day expiry means the table never
  holds more than seven partitions, so even a careless full scan is bounded. Moving to capacity
  pricing (slot commitments) is the right call only once query spend is predictable and above
  the commitment — a decision to make at the crossover, not a default.
- **The GKE Kafka Streams application is the one genuinely always-on application cost.** Start
  with three replicas spread across zones and autoscale on Kafka consumer lag, bounded by the
  topic partition count. Use regular nodes for replicas holding RocksDB state; Spot nodes are
  suitable only for stateless replicas that can rebuild from changelog topics.
- **Managed Kafka is capacity-sized, not scale-to-zero.** Monitor broker CPU, storage and
  throughput and adjust cluster capacity ahead of sustained demand; Google handles broker
  provisioning and partition rebalancing. This trades some idle cost for a smaller operational
  surface and predictable stream availability.

## 8. Maintenance of the environment and its assets

**Infrastructure is Terraform, and Terraform is the only writer.** Modules per concern, remote
state in a versioned GCS bucket with the backend's native state locking, `terraform plan` on
every pull request and `apply` on merge, authenticating through Workload Identity Federation so
no key exists. Humans do not hold write roles in prod, which prevents most drift rather than
detecting it; a scheduled `terraform plan` in CI reports whatever drift remains.

*The Terraform in this directory (`terraform/`) is a representative subset, not a complete
deployment of every diagrammed service.* The GKE cluster, Managed Kafka cluster/topics,
Managed Kafka Connect route, Kafka landing bucket, and load-balancer/Cloud Armor edge remain
design-only. The full CI/CD flow — remote state, `plan` on every pull request, `apply` on merge
and Workload Identity Federation for CI — is also the intended production setup, not something
built here. Per S3.13, the supplied subset is `init -backend=false`/`validate`/`fmt -check`
clean and **never applied** because no GCP project or credential exists in this environment.

**The processing scripts — the asset the brief names specifically.** The engineers' existing code
is containerised and treated as a versioned artefact, not as files on a server:

1. CI builds the image and runs the test suite.
2. The image is pushed to **Artifact Registry** and scanned for vulnerabilities.
3. CI produces a **Binary Authorization** attestation.
4. Deployment references the image by **digest** (`@sha256:…`), never by tag. A mutable tag can
   silently change what is running between a test and a deploy; a digest cannot.
5. Binary Authorization refuses to run any image without the attestation, so an image built on
   someone's laptop cannot reach production even with valid credentials.

**Releases and rollbacks.** Cloud Run revisions with traffic splitting: deploy the new revision
at 0%, shift 5% → 50% → 100% while watching error rate and latency, and roll back by shifting
traffic back to the previous revision — seconds, no rebuild, no image pull.

**Kafka Streams application upgrades.** CI tests and scans the Java image, deploys it by digest,
and GKE performs a rolling update with a PodDisruptionBudget, readiness probes and a termination
grace period long enough for consumer-group hand-off. Managed Service for Apache Kafka handles
broker upgrades, storage and rebalancing; the platform team still owns topic configuration,
capacity decisions, ACLs and SLOs.

**Observability, with alerts that correspond to the failure modes in `architecture.md` §5:**

| Signal | Alert |
|---|---|
| `subscription/num_undelivered_messages` on the DLQ | `> 0` — every dead letter is a real failure, and the replay window is only 7 days |
| `subscription/oldest_unacked_message_age` | Rising — the processor is not keeping up with the burst |
| Cloud Run 5xx rate and p95 latency | Threshold per service |
| Kafka Streams consumer lag, rebalance rate and uncaught exceptions | Managed Service for Prometheus; lag drives application autoscaling |
| Managed Kafka CPU, storage and broker health | Cloud Monitoring; capacity and availability alerts |
| Any `storage.buckets.update` on the image buckets | Audit-log alert — someone touched the purge configuration |

Cloud Logging carries the request logs (with retention bounded, §4), Error Reporting groups
processor exceptions by stack trace, and Cloud Trace gives the per-hop latency breakdown when
"it's slow" needs a cause rather than a hypothesis.

### Failure handling and recovery

| Failure | Detection and recovery |
|---|---|
| Invalid or oversized Kafka image | The Streams application rejects it to `raw-images.DLT`; an alert creates an investigation path without blocking valid partitions |
| Kafka Streams pod or node failure | GKE reschedules the pod; the consumer group rebalances and resumes from the committed Kafka offset; changelog topics restore state |
| GCS write succeeds but `image-landed` publish fails | The deterministic object key makes the GCS retry safe; the Kafka input remains uncommitted until the landed event succeeds, and reconciliation detects stranded objects |
| Managed Kafka Connect interruption | Connect resumes from its stored Kafka offset; duplicate delivery is safe because downstream processing is idempotent |
| Cloud Run processing failure | Pub/Sub retries with backoff, then moves the message to a DLQ for alerting and replay |
| Duplicate notification or replay | The processor uses object generation plus SHA-256 as its idempotency key and writes deterministic output paths |
| Sudden traffic spike | Pub/Sub absorbs the backlog while Cloud Run scales up to its configured maximum; the maximum is a cost and downstream-capacity guardrail |
| Zonal outage | Regional GKE replicas, multi-zone managed Kafka and regional managed services continue in the surviving zones |
| Regional outage | This design accepts an hours-level, partial RTO: Terraform recreates the platform in the recovery region. Cross-region data continuity requires the priced dual-region/warm-standby upgrade |
| Lifecycle or IAM drift | Scheduled Terraform plans, Cloud Asset Inventory checks and audit-log alerts detect changes; production humans do not receive routine infrastructure write permissions |

## 9. The nine best-practice criteria

The brief lists nine. Each row names the specific mechanism. Where a criterion is only partly
met, the row says so rather than padding.

| Criterion | Mechanism |
|---|---|
| **Manageability** | Terraform is the sole infrastructure writer; managed brokers remove patching and storage runbooks; GKE declaratively manages the company-owned Java application; Cloud Run revisions support traffic splitting; images are pinned by digest; alerts are defined beside resources |
| **Scalability** | Pub/Sub decouples ingest from image-processing capacity; Cloud Run autoscales to `max-instances`; the Java application scales on consumer lag up to the partition count; managed Kafka capacity follows observed throughput; BigQuery separates storage from compute |
| **Secure** | CMEK at rest; TLS everywhere and IAM/SASL to private Kafka endpoints; VPC Service Controls; short-lived, single-object signed URLs; Cloud Armor; Binary Authorization; org policies prevent public buckets and long-lived keys |
| **High Availability** | The Java application has at least three replicas across zones and a PodDisruptionBudget; managed Kafka is multi-zone; Cloud Run and regional GCS are multi-zone; a global anycast load balancer fronts both web paths. **Within one region** — cross-region is addressed under DR |
| **Elastic** | Cloud Run scales to zero between bursts; `min-instances` is used only where cold starts are user-visible; GKE nodes and Kafka Streams replicas scale on lag; BigQuery uses on-demand compute |
| **Fault Tolerant and DR** | *Fault tolerance:* Kafka replay and changelog topics, Pub/Sub retry plus a DLQ, and idempotency on `(generation, sha256)`. *DR:* **partial by choice.** Terraform can recreate the single-region hot path elsewhere in hours; the priced upgrade is dual-region GCS plus warm GKE and Cloud Run capacity in a second region. This is a stated gap, not active-active DR |
| **Efficient** | Signed URLs remove the API payload hop; separate landing buckets prevent duplicate Kafka-path triggers; Kafka retains raw image records only briefly; BigQuery partition pruning and clustering; Standard storage avoids Nearline minimum-duration charges on day-7 deletion |
| **Low Latency** | Clients write directly to GCS rather than through a proxy; bucket, compute and dataset are colocated in one region; the global load balancer terminates TLS at the nearest Google edge; BI Engine keeps hot partitions in memory so dashboards answer sub-second. **Caveat:** Cloud Run cold starts add roughly a second on the first request after idle. `min-instances = 1` removes it on `upload-api` at the cost of one always-warm instance; the processor accepts it, because an asynchronous pipeline does not care |
| **Least Privilege** | One identity per component: signed clients can create only their assigned API object; the Streams account can create only in the Kafka landing bucket; Connect can only publish to the common topic; the processor can read both landing buckets and create only in derived; analysts read authorized views; key and data administration are separated |

**Every criterion has a named mechanism.** Two carry honest qualifications: *Fault Tolerant and
DR* is met for component and zone failure but only partially for regional failure, and *Low
Latency* has a cold-start caveat with a stated price for removing it. Those are written into the
table rather than smoothed over.

## 10. Assumptions

The brief requires these to be stated. The settled ones are recorded in
[`../../assumptions.md`](../../assumptions.md), Section 3 — Design 2 (S3.8 – S3.14). Restated
here, because a design document should be readable without a second file open:

| # | Assumption |
|---|---|
| S3.8 | **GCP**, chosen from the three the brief offers. Object Lifecycle Management expresses the 7-day purge as a rule rather than a job, and BigQuery + Looker is the cleanest answer to "a Business Intelligence resource" |
| S3.9 | **“Kafka stream” is the company-owned Java Kafka Streams application.** It runs on GKE and the engineers own its lifecycle; the brokers are Google-managed infrastructure. Strimzi on GKE is the fallback if the assessor intended company-operated brokers |
| S3.10 | **The external service sends bounded image records through Kafka.** The Streams application persists them to the Kafka landing bucket, then emits a small landed event; oversized payloads are rejected and GCS-first claim-check is the future large-file option |
| S3.11 | **The 7-day purge is two mechanisms** — GCS lifecycle for the images, BigQuery partition expiration for the metadata |
| S3.12 | **Uploads use signed URLs**; bytes never transit the API |
| S3.13 | **Terraform is validated, never applied.** No GCP project or credential exists here. Nothing in this document has been deployed |
| S3.14 | **The architecture ships as editable draw.io, rendered PNG and Mermaid.** The recommended submission view is a three-diagram set: high-level, detailed data flow, and detailed security/operations/resilience |

Additional assumptions specific to this document, none of which are in `assumptions.md` because
they are illustrative rather than settled:

| Assumption | Why it is here |
|---|---|
| **Region: `asia-southeast1` (Singapore)** | The company is treated as Singapore-based. Nothing in the design depends on the specific region; it depends on all data-plane resources sharing one, for latency and egress |
| **Volume: ~100,000 images/day, ~3 MB average** | Used only to make the Kafka arithmetic in `architecture.md` §3.1 and the storage estimate in §7 concrete. Both conclusions hold across two orders of magnitude either way |
| **Processing is CPU-bound, not GPU-bound, and completes in seconds per image** | This is what makes Cloud Run the right host. If it were sustained GPU inference, or minutes per image, GKE with a GPU node pool or Cloud Run Jobs would displace it. Stated because it is the assumption that would most change the design if wrong |
| **Analysts are internal employees with Google identities** | Lets Looker Studio and BigQuery share one identity plane with no second credential store. External analysts would need a different access model |
| **Images are not served publicly** | There is no CDN in the design. If processed images were served to end users, Cloud CDN in front of the derived bucket would be the addition |
| **The 7 days is a compliance ceiling on retention, not a guaranteed availability window** | Decides the partition-expiration edge case in §4: if it is a hard ceiling, set 6 days |
| **The initial deployment is single-region with partial DR** | Multi-zone services tolerate a zone failure; a regional failure has an hours-level recovery objective through infrastructure recreation, not active-active failover |

## 11. Things stated with less than full confidence

An architecture document with a fabricated service name is worse than one with an acknowledged
gap. These are the points where the design names a capability I have not verified against
current documentation. Each should be checked before anything is built; none of them changes the
shape of the architecture.

- **Cloud Run worker pools.** Cloud Run has a non-request-driven resource aimed at pull
  workloads such as Kafka consumers. This design does not depend on it because the company-owned
  Java Kafka Streams application runs on GKE, where partition placement and local state are
  explicit.
- **Signed URL size limits.** Capping upload size is done by signing a `Content-Length` header on
  a V4 signed URL, or by issuing a signed POST policy document with a `content-length-range`
  condition. These two forms differ in what they can constrain; confirm the exact syntax against
  current Cloud Storage documentation.
- **GCS configurable dual-regions.** Dual-region buckets pair two regions on the same continent
  from a predefined list. Confirm which pairs are currently offered before assuming a specific
  one for the DR upgrade in §9.
- ~~**Policy tags and the catalog product name.**~~ **Verified against current documentation.**
  BigQuery policy tags for column-level access control are **not** deprecated, and their
  management remains within BigQuery. The surrounding catalog was renamed Data Catalog →
  Dataplex Universal Catalog → **Knowledge Catalog** (10 April 2026), with API, client library,
  CLI and IAM names unchanged. The mechanism this design depends on is stable.
- ~~**Cloud Run maximum request timeout.**~~ **Verified:** default 5 minutes, configurable up to
  **60 minutes (3600 s)**, after which the connection closes with a 504. Google recommends
  implementing retries for anything beyond 15 minutes — relevant to §3's long-running processing
  profile, and an argument for Cloud Run Jobs rather than a Service if any image genuinely
  approaches that bound.
- **Cloud Run GPU region availability** is still quoted from memory in §3. Not load-bearing, but
  confirm it if the processing profile turns out to need GPUs.
- **Pub/Sub subscription message retention maximum** has changed over time. Set it explicitly in
  Terraform rather than relying on the default, and do not assume the number in
  `architecture.md` §5 without checking.

## 12. Related

- [Design 1 — database access strategy](../design1_database_access/README.md). The two designs
  share a principle worth noticing: in both, the analytics consumer reads a view rather than a
  base table, and permissions attach to groups rather than to people.
- [`../../assumptions.md`](../../assumptions.md) — the project-wide assumptions register.
