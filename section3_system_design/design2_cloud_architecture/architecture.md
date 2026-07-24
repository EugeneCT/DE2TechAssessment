# Section 3, Design 2 — Architecture Diagram and End-to-End Flow

The same diagram as [`architecture.drawio`](architecture.drawio), redrawn in Mermaid so it
renders inline when this repository is browsed on GitHub. The `.drawio` file is the richer
version — it carries the legend, the purge callout and the governance strip. This file carries
the walkthrough.

The reasoning behind each service choice, the stakeholder concerns and the best-practice
matrix live in [`README.md`](README.md). This file answers one question only: **what happens,
in order, to one image.**

## 1. The diagram

Two Mermaid views, because one is unreadable. Mermaid's layout engine ranks nodes by path depth
and stretches any container spanning many ranks; the governance services touch resources at
every depth of the data flow, so putting them in the same graph drags their box across the whole
canvas. `architecture.drawio` has fixed coordinates and shows both planes on one page. Here they
are split: **the data plane** (what happens to an image) and **the control plane** (who is
allowed to change or read anything).

### 1.1 Data plane — the path of one image

```mermaid
flowchart TB
  subgraph EXT["External clients"]
    WEBA["Web app A<br/>browser / mobile<br/>uploads via the API"]
    WEBB["External image service<br/>outside this design's scope<br/>Kafka producer"]
  end

  subgraph REG["Google Cloud - region asia-southeast1, private subnets, inside a VPC-SC perimeter"]

    subgraph INGA["Ingest path A - API upload"]
      LB["Cloud Load Balancing<br/>global HTTPS + Cloud Armor"]
      API["Cloud Run upload-api<br/>mints a V4 signed URL"]
    end

    subgraph INGB["Ingest path B - company-managed Java Kafka Streams"]
      KAPP["GKE regional - Java Kafka Streams app<br/>3 replicas across zones, PDB<br/>company-owned release and operations"]
      BRK["Managed Service for Apache Kafka<br/>private, multi-zone brokers<br/>TLS + IAM/SASL, retention 24h"]
      CON["Managed Kafka Connect<br/>Pub/Sub Sink connector"]
    end

    APILAND[("GCS api-images-landing<br/>signed uploads only<br/>lifecycle: delete at 7 days")]
    KAFLAND[("GCS kafka-images-landing<br/>Kafka Streams writes only<br/>lifecycle: delete at 7 days")]
    TOPIC{{"Pub/Sub topic image-events"}}
    SUB{{"Filtered push subscription<br/>API GCS events OR Kafka output events<br/>backoff 10s to 600s, max 5 attempts"}}
    DLQ{{"Dead-letter topic image-events-dlq"}}
    PROC["Cloud Run image-processor<br/>the engineers' code, digest-pinned<br/>idempotent on generation + sha256"]
    DERV[("GCS images-derived<br/>lifecycle: delete at 7 days")]
    BQ[("BigQuery image_metadata.image_events<br/>partitioned by day<br/>partition expiration: 7 days")]
    VIEWS["Authorized views<br/>+ column policy tags"]
    BIE["BigQuery BI Engine"]
    LOOK["Looker Studio<br/>the BI resource"]
  end

  ANA["Analysts<br/>Google Group, read-only"]

  WEBA -->|"1 - HTTPS + JWT, ask for an upload URL"| LB
  LB --> API
  API -.->|"2 - signed URL, PUT-only, 15 min"| WEBA
  WEBB -->|"4 - publish image record"| BRK
  BRK -->|"5 - consume input topic"| KAPP
  KAPP ==>|"6 - write one image object"| KAFLAND
  KAPP -->|"7 - publish image-landed event<br/>after GCS write succeeds"| BRK
  BRK --> CON
  CON -->|"8 - Pub/Sub Sink"| TOPIC
  WEBA ==>|"3 - PUT image bytes straight to GCS"| APILAND
  APILAND -->|"4A - object-finalize notification"| TOPIC
  TOPIC --> SUB
  SUB -->|"9 - push, OIDC-signed"| PROC
  SUB -.->|"after 5 failed attempts"| DLQ
  PROC ==>|"10A - read API image"| APILAND
  PROC ==>|"10B - read Kafka image"| KAFLAND
  PROC ==>|"11 - write derived objects"| DERV
  PROC -->|"12 - enriched metadata, Storage Write API"| BQ
  DLQ -.->|"BigQuery subscription, no code"| BQ
  BQ --> VIEWS --> BIE --> LOOK
  LOOK -->|"13 - dashboards and ad-hoc SQL"| ANA

  classDef compute fill:#dae8fc,stroke:#6c8ebf,color:#000
  classDef storage fill:#d5e8d4,stroke:#82b366,color:#000
  classDef msg fill:#ffe6cc,stroke:#d79b00,color:#000
  classDef bi fill:#fff2cc,stroke:#d6b656,color:#000
  classDef ext fill:#f8cecc,stroke:#b85450,color:#000
  classDef fail fill:#ffd9cc,stroke:#b85450,color:#000

  class LB,API,KAPP,BRK,CON,PROC compute
  class APILAND,KAFLAND,DERV storage
  class TOPIC,SUB msg
  class DLQ fail
  class BQ,VIEWS,BIE,LOOK bi
  class WEBA,WEBB,ANA ext
```

Thick arrows carry image bytes. Thin arrows carry control and metadata. Dotted arrows are the
failure path and the signed-URL response.

Rendered copy, for anyone not viewing this on GitHub:
[`architecture-dataplane.png`](architecture-dataplane.png).

### 1.2 Control plane — identity, keys and artefacts

```mermaid
flowchart LR
  ENG["Platform engineers<br/>+ CI/CD, GitHub Actions"]
  WIF["Workload Identity Federation<br/>short-lived tokens<br/>no service-account keys exist"]
  TF["Terraform<br/>sole writer of infrastructure<br/>state in a versioned GCS bucket"]
  AR["Artifact Registry<br/>immutable digests, vulnerability scanning<br/>Binary Authorization attestations"]
  IAM["Cloud IAM<br/>bindings on Google Groups, never people<br/>custom role per component"]
  KMS["Cloud KMS - CMEK<br/>90-day rotation<br/>key admin separated from data admin"]

  INFRA["Buckets, Pub/Sub, BigQuery,<br/>GKE, Cloud Run, IAM bindings,<br/>lifecycle and expiration rules"]
  RUNTIME["Cloud Run services<br/>and GKE workloads"]
  DATA["API landing, Kafka landing, derived images,<br/>BigQuery dataset, managed Kafka storage"]
  PEOPLE["Analysts, engineers, on-call<br/>- as Google Groups"]

  ENG --> WIF
  WIF -->|"terraform plan / apply"| TF
  WIF -->|"build, scan, attest, push"| AR
  TF --> INFRA
  AR -->|"deploy by digest"| RUNTIME
  IAM --> PEOPLE
  IAM -->|"one service account per component"| RUNTIME
  KMS -->|"CMEK"| DATA
  INFRA -.->|"declares"| DATA
  INFRA -.->|"declares"| RUNTIME

  classDef gov fill:#e1d5e7,stroke:#9673a6,color:#000
  classDef ext fill:#f8cecc,stroke:#b85450,color:#000
  classDef res fill:#f5f5f5,stroke:#999999,color:#000
  class WIF,TF,AR,IAM,KMS gov
  class ENG ext
  class INFRA,RUNTIME,DATA,PEOPLE res
```

Rendered copy: [`architecture-controlplane.png`](architecture-controlplane.png).

Both PNGs were produced with `mermaid-cli` from the two blocks above — they are renders of the
Mermaid source, **not** exports of `architecture.drawio`. No draw.io renderer is installed here.
To get the `.drawio` layout as an image: open it at <https://app.diagrams.net>,
**File → Export as → PNG**.

## 2. Ingest path A — the API upload

The brief: *"a web application which allows users to upload images to the cloud using an API."*

**Steps 1–3 on the diagram.**

1. The client calls `POST /uploads` on the public endpoint. That endpoint is a **global external
   Application Load Balancer** with **Cloud Armor** in front of it — Cloud Armor is where rate
   limiting and WAF rules live, so abusive traffic is dropped at Google's edge rather than after
   it has already woken up a container. The request carries an end-user JWT minted by **Identity
   Platform**; the API verifies it and decides whether this user may upload at all.
2. The API does **not** accept the image. It returns a **V4 signed URL** scoped to a single
   object path that the *server* chooses (`gs://…-api-images-landing/{yyyy}/{mm}/{dd}/{hh}/{uuid}.jpg`),
   valid for `PUT` only, expiring in 15 minutes.
3. The client `PUT`s the bytes directly to Cloud Storage over TLS.

**Why signed URLs (S3.12).** If the bytes went through Cloud Run, every upload would be bounded
by the container's request timeout and memory, the platform would pay ingress-plus-egress for
the same bytes, and a 50 MB image would occupy a container instance for the duration of a slow
mobile connection. With signed URLs the compute tier handles a few hundred bytes of JSON per
upload and the transfer scales independently of it.

**What a signed URL costs you.** It is a bearer token: anyone holding it can write to that one
object path until it expires. The blast radius is deliberately shaped — one path, one method,
short expiry, and a server-chosen key so a caller cannot overwrite somebody else's object. Size
is capped by signing the `Content-Length` header, or by issuing a **signed POST policy document**,
which supports an explicit `content-length-range` condition. Those two forms differ in what
they can constrain; confirm the exact condition syntax against current Cloud Storage
documentation before implementing rather than trusting this sentence.

## 3. Ingest path B — the Kafka stream

The brief: *"a separate web application which hosts a Kafka stream that uploads images to the
same cloud environment. This Kafka stream has to be managed by the company's engineers."*

**Steps 4–8 on the diagram.**

S3.9 resolves the ambiguous noun deliberately: **“Kafka stream” means the company-owned Java
Kafka Streams application; it does not mean the broker control plane.** The external producing
service is outside this design's scope. It publishes image records to a private input topic in
Google Managed Kafka. The company's engineers own the stream application's repository, topology,
configuration, container, deployment, scaling, observability and incident response.

The Java application runs on a **regional GKE Standard cluster** with at least three replicas
distributed across zones, a PodDisruptionBudget, readiness and liveness probes, graceful
termination for consumer-group hand-off, and persistent volumes when its topology uses local
RocksDB state.

**Why GKE rather than a normal Cloud Run service.** Kafka Streams is continuously running:
instances hold consumer-group membership, own partitions, rebalance and may maintain local state.
A request-driven service that can scale to zero is the wrong lifecycle. GKE gives the engineers
explicit control over replica placement, rolling updates, termination grace, state stores and
lag-based autoscaling. A GCE managed instance group could also run it, but would make application
placement, health management and releases more procedural.

**The brokers are Google Cloud Managed Service for Apache Kafka**, reached over private
networking and TLS with IAM/SASL authentication. The service supplies multi-zone brokers and
automates provisioning, storage, upgrades and rebalancing. The company still owns topic
configuration, ACLs, retention, capacity decisions and SLOs. This is
the cost/operations trade: brokers do not scale to zero, but engineers spend their time on the
stream application the brief names rather than routine broker maintenance.

**Stricter-reading fallback.** If the assessor intended “managed by the company's engineers” to
include broker binaries and disks, replace the managed broker box with Strimzi on the same
regional GKE platform. The producer/consumer protocol, topics, GCS object contract, Pub/Sub
bridge, processor, retention and BI layers do not change.

### 3.1 Kafka image-record contract (S3.10)

This revision follows the brief literally: **the external producer places the image in the Kafka
record**. A representative envelope is:

```json
{
  "schema_version": 1,
  "event_id": "0f3c9d2a-…",
  "image_base64": "/9j/4AAQSkZJRgABAQ…",
  "sha256": "9f8e7d…",
  "content_type": "image/jpeg",
  "size_bytes": 3145728,
  "source": "external-kafka-service",
  "tenant_id": "t-1042",
  "captured_at": "2026-07-23T14:00:00Z"
}
```

Kafka defaults are near 1 MiB, so this design assumes an enforced maximum image size and aligns
the producer, topic, broker and consumer fetch limits. Oversized images are rejected to a Kafka
dead-letter topic rather than allowed to destabilise broker memory. For much larger media, the
claim-check pattern—GCS first, Kafka pointer second—would be the required evolution.

After validation, the application writes exactly one object to
`gs://kafka-images-landing/{date}/{event_id}.{ext}`. Only after GCS confirms the write does the
application publish a small `image-landed` event, containing `event_id`, `gcs_uri`, generation,
hash and content type, to the Kafka output topic.

### 3.2 Managed Kafka Connect into Pub/Sub

A **Google-managed Kafka Connect cluster** runs a Pub/Sub Sink connector. It consumes the
`image-landed` output topic and publishes the normalized event to the common `image-events`
Pub/Sub topic. Kafka Connect moves metadata only; it does not reconstruct the image.

This gives both routes one downstream contract without making the Cloud Run processor a
long-running Kafka consumer. The Managed Kafka service account receives only
`roles/pubsub.publisher` on that topic. At-least-once delivery is expected: `event_id` and
`(generation, sha256)` make retries safe.

## 4. Processing

The brief: *"Code has already been written by the company's software engineers to process the
images. This code has to be hosted on the cloud."*

**Steps A4–A6 and B5–B7 on the diagram.**

1. `api-images-landing` emits an **object-finalize notification** to `image-events`. The Kafka
   landing bucket deliberately has no processing notification; its confirmed write is represented
   by the `image-landed` Kafka event that Managed Kafka Connect sinks to the same topic.
2. A **push subscription** delivers to the Cloud Run processor with an OIDC token, so the
   processor can require `roles/run.invoker` and reject anything that is not Pub/Sub.
3. The processor reads the source object from the `gcs_uri` in the canonical event.
4. It writes its outputs to `images-derived` at a deterministic path derived from the source
    object, so a redelivery overwrites rather than duplicates.
5. It writes one enriched metadata row per image to BigQuery through the **Storage Write API**.

**Idempotency is not optional.** Pub/Sub is at-least-once, so the processor will see duplicates.
The dedupe key is `(object generation, sha256)` — the generation number distinguishes a genuine
overwrite of the same path from a redelivery of the same write. Derived object paths are
deterministic, and metadata rows are written with that key so a replay updates rather than
double-counts.

**Ordering keys are deliberately not used.** They would give per-key ordering, and with it
head-of-line blocking: one poison image would stall every later image sharing its key. Images
are independent, so ordering buys nothing and costs availability.

## 5. Failure paths

| What fails | What happens | Named mechanism |
|---|---|---|
| Processing code throws on one image | Non-2xx to the push subscription; redelivered with exponential backoff 10 s → 600 s, up to `max_delivery_attempts = 5`; then routed to `image-events-dlq`. Other images are unaffected because there are no ordering keys | Pub/Sub retry policy + dead-letter topic |
| Nobody notices the dead letters | Alert on `subscription/num_undelivered_messages > 0` for the DLQ subscription. **The replay window is bounded by the 7-day purge** — a dead letter triaged on day 8 points at an object that no longer exists. Documented triage SLA: 24 hours | Cloud Monitoring alerting policy; explicit runbook SLA |
| Traffic burst exceeds processing capacity | Pub/Sub absorbs it. Cloud Run scales out to `max-instances`; past that, push delivery gets 429/503 and Pub/Sub backs off and retries. Latency degrades, nothing is lost | Pub/Sub as the buffer; `max-instances` as the cost ceiling |
| …and the burst is sustained | Messages older than the subscription's retention are dropped. Alert on `oldest_unacked_message_age`. Set retention explicitly rather than relying on the default, which has changed | `oldest_unacked_message_age` alert |
| A Kafka Streams pod or zone is lost | GKE reschedules the application; the consumer group reassigns partitions and restores state from changelog topics. Three replicas are spread across zones and protected by a PodDisruptionBudget | GKE regional cluster + Kafka Streams state restoration |
| A managed Kafka broker or zone is lost | The provider-operated multi-zone service replaces failed broker capacity and maintains cluster availability; client retries use bounded exponential backoff | Managed Service for Apache Kafka |
| Kafka image reaches GCS but publishing `image-landed` fails | Retry the Kafka record with the same `event_id` and deterministic GCS object name; rewriting is idempotent. A scheduled reconciliation compares recent Kafka landing objects with event metadata and republishes any orphan | Deterministic object key + idempotent producer + reconciliation job |
| Poison record in Kafka | Consumer routes it to a `.dlt` topic instead of halting the consumer group | Kafka dead-letter topic |
| A region goes down | Honest answer: the hot path is single-region and this is a DR gap by choice, not an oversight. Mitigating it: the data is by construction ≤ 7 days old and reproducible from the clients, and the whole estate is Terraform, so RTO is "apply in a second region and repoint the load balancer" — hours, not minutes. The priced upgrade is a **GCS dual-region bucket with turbo replication** plus a passive Cloud Run revision in the second region behind the same global load balancer. Confirm which region pairs are currently offered before assuming a specific one | Stated RTO/RPO; dual-region + turbo replication as the named upgrade |
| Someone deletes the lifecycle rule | The most dangerous failure here, because it is silent and it is a compliance breach. Terraform is the only writer; humans do not hold `storage.buckets.update`; a Cloud Asset Inventory check asserts the rule exists; an alert fires on any `storage.buckets.update` audit log entry against those buckets | IaC as sole writer + asset-inventory assertion + audit-log alert |
| The KMS key is disabled or destroyed | Data becomes unreadable — a genuine self-inflicted-outage risk that CMEK introduces. Mitigated by separating the key admin role from the data admin role, rotating rather than destroying, and the fact that "destroy the key" is also the emergency purge backstop | Cloud KMS IAM separation of duties |

## 6. Storage and the 7-day purge

The brief: *"the images and their metadata have to be stored in the cloud environment for 7 days,
after which they have to be purged from the environment for compliance and privacy."*

**This needs two mechanisms, not one (S3.11).** The sentence says images *and their metadata*,
and they live in different products with different deletion machinery.

| Surface | What it holds | Purge mechanism |
|---|---|---|
| `gs://…-api-images-landing` | Raw API uploads; object-finalize processing source | GCS Object Lifecycle: `{ action: Delete, condition: { age: 7 } }` |
| `gs://…-kafka-images-landing` | Raw images persisted by the Kafka Streams application; no GCS processing notification | The same rule |
| `gs://…-images-derived` | Processing outputs | The same rule |
| `image_metadata.image_events` | One row per image | BigQuery **partition expiration** of 7 days on a table partitioned by `DATE(ingested_at)` |

A design that sets only the bucket rule ships an environment where the images are gone and every
piece of metadata about them — filename, tenant, capture time, dimensions — is retained
indefinitely. That is the half-answer this requirement invites.

Three details that matter:

- **Object versioning must stay off**, or the lifecycle rule needs a matching
  `daysSinceNoncurrentTime` condition. A `Delete` action on a versioned bucket archives the
  object rather than removing it; the bytes survive the purge as a noncurrent version.
- **Partition expiry drops whole partitions**, so a row can outlive its image by up to about a
  day depending on when the partition boundary falls. If 7 days is a hard compliance ceiling
  rather than a target, set the expiration to 6 days, or add a scheduled `DELETE` for the tail.
- **The other surfaces that quietly hold image identifiers** also need bounding, or "purged from
  the environment" is not true: Kafka input retention (short and explicitly bounded), the
  `image-landed` topic (24 h),
  Pub/Sub subscription retention, and Cloud Logging buckets, whose request logs contain object
  paths. Set log bucket retention to 7 days or less for the logs that carry them.

## 7. Metadata and the BI resource

The brief: *"host a Business Intelligence resource where the company's analysts can access and
perform analytical computation on the data stored."*

**Step 12 on the diagram.**

**BigQuery** holds the metadata: `image_metadata.image_events`, partitioned by
`DATE(ingested_at)`, clustered by `(source, content_type)`, with `partition_expiration_days = 7`.

**Looker Studio** is the BI resource, reading BigQuery through **BI Engine**, which keeps the
hot partitions in memory so dashboards answer in well under a second instead of re-scanning.

Analysts are granted `roles/bigquery.dataViewer` on a dataset of **authorized views**, never on
the base table — the same reasoning as Design 1's Analytics team reading `v_member_profile`
instead of `members`. Any field that could identify a person (uploader ID, tenant, original
filename) carries a **policy tag** so column-level access is enforced by the platform rather
than by convention. **Policy tags for BigQuery column-level access control are not deprecated and
are managed within BigQuery itself** — verified against current documentation. The surrounding
catalog product has been renamed twice: Data Catalog became Dataplex Universal Catalog, which
became **Knowledge Catalog** on 10 April 2026, with the API, client library, CLI and IAM names
left unchanged. So the mechanism this design relies on is stable; only the console's name for the
catalog around it has moved.

**Two writers, deliberately.** The processor writes enriched rows — dimensions, EXIF, derived
object URI, processing duration — through the Storage Write API, because none of that exists
until processing has run. The dead-letter topic writes straight to BigQuery through a **Pub/Sub
BigQuery subscription**, no code at all, because a failure record needs no enrichment. Using the
code-free path where enrichment is unnecessary and the coded path only where it is not is the
efficient split rather than forcing one mechanism onto both.
