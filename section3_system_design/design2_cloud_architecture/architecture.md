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
flowchart LR
  subgraph EXT["External clients"]
    WEBA["Web app A<br/>browser / mobile<br/>uploads via the API"]
    WEBB["Web app B<br/>Kafka producer<br/>operated by the company"]
  end

  subgraph REG["Google Cloud - region asia-southeast1, private subnets, inside a VPC-SC perimeter"]

    subgraph INGA["Ingest path A - API upload"]
      LB["Cloud Load Balancing<br/>global HTTPS + Cloud Armor"]
      API["Cloud Run upload-api<br/>mints a V4 signed URL"]
    end

    subgraph INGB["Ingest path B - Kafka on GKE, run with Strimzi"]
      BRK["Kafka brokers x3, one per zone<br/>RF=3, min.insync.replicas=2<br/>TLS + mTLS, retention 24h"]
      CON["Kafka Connect<br/>Pub/Sub sink connector"]
    end

    LAND[("GCS images-landing<br/>CMEK, UBLA, PAP<br/>lifecycle: delete at 7 days")]
    TOPIC{{"Pub/Sub topic image-events"}}
    SUB{{"Push subscription<br/>backoff 10s to 600s, max 5 attempts"}}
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
  WEBA ==>|"3 - PUT image bytes straight to GCS"| LAND
  WEBB ==>|"4 - PUT image bytes"| LAND
  WEBB -->|"5 - produce a 1 KB pointer message"| BRK
  BRK --> CON
  CON -->|"6 - bridge to Pub/Sub"| TOPIC
  LAND -->|"7 - object-finalize notification"| TOPIC
  TOPIC --> SUB
  SUB -->|"8 - push, OIDC-signed"| PROC
  SUB -.->|"after 5 failed attempts"| DLQ
  PROC ==>|"9 - read bytes"| LAND
  PROC ==>|"10 - write derived objects"| DERV
  PROC -->|"11 - enriched metadata, Storage Write API"| BQ
  DLQ -.->|"BigQuery subscription, no code"| BQ
  BQ --> VIEWS --> BIE --> LOOK
  LOOK -->|"12 - dashboards and ad-hoc SQL"| ANA

  classDef compute fill:#dae8fc,stroke:#6c8ebf,color:#000
  classDef storage fill:#d5e8d4,stroke:#82b366,color:#000
  classDef msg fill:#ffe6cc,stroke:#d79b00,color:#000
  classDef bi fill:#fff2cc,stroke:#d6b656,color:#000
  classDef ext fill:#f8cecc,stroke:#b85450,color:#000
  classDef fail fill:#ffd9cc,stroke:#b85450,color:#000

  class LB,API,BRK,CON,PROC compute
  class LAND,DERV storage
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
  DATA["images-landing, images-derived,<br/>BigQuery dataset, broker disks"]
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
   object path that the *server* chooses (`gs://…-images-landing/{yyyy}/{mm}/{dd}/{hh}/{uuid}.jpg`),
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

**Steps 4–6 on the diagram.**

That last sentence is the constraint that decides the design. A provider-operated Kafka —
Confluent Cloud, or Google's managed Apache Kafka offering — is managed by the *provider's*
engineers, not the company's, so it is out (S3.9). The remaining options are a VM and Kubernetes.

**Kafka runs on a regional GKE cluster under the Strimzi operator.** Three brokers, one per
zone, `replication.factor=3`, `min.insync.replicas=2`, KRaft (no ZooKeeper), TLS between brokers
and mTLS to clients using the cluster CA Strimzi issues, reachable only through an internal load
balancer with no public IP.

**Why not a bare VM.** A VM satisfies the wording — the engineers would certainly be managing it
— but it contradicts four of the brief's own criteria at once. Rolling a broker to a new Kafka
version becomes a hand-written runbook rather than a `kubectl edit` the operator executes
safely (Manageability). Zone-spreading and re-scheduling a dead broker becomes manual
(High Availability, Fault Tolerance). Adding a fourth broker becomes a build-a-VM task rather
than editing a `KafkaNodePool` replica count (Elastic, Scalability). Strimzi keeps the ownership
the brief demands and gives back the operational properties the brief grades.

**Why GKE Standard rather than Autopilot.** Strimzi runs on Autopilot, so this is not a
capability argument. Brokers are always-on, stateful, and want predictably-sized nodes with
attached Persistent Disk; Autopilot's per-pod billing and its constraints on node-level tuning
make it the more expensive and less controllable choice for exactly that shape of workload. A
separate autoscaled node pool for Connect and other stateless workloads is a reasonable hybrid.

### 3.1 The claim-check departure (S3.10)

**The image bytes do not travel through Kafka.** The producer writes the blob to GCS first and
then publishes a small message that points at it:

```json
{
  "schema_version": 1,
  "event_id": "0f3c9d2a-…",
  "gcs_uri": "gs://acme-images-landing/2026/07/23/14/9f8e….jpg",
  "generation": 1721738400123456,
  "sha256": "9f8e7d…",
  "content_type": "image/jpeg",
  "size_bytes": 3145728,
  "source": "kafka-web-app",
  "tenant_id": "t-1042",
  "captured_at": "2026-07-23T14:00:00Z"
}
```

That is roughly 400–600 bytes; budget 1 KB.

**This departs from a literal reading of the brief, so here is the literal alternative and the
arithmetic that ruled it out.**

The literal design puts the image bytes in the Kafka message. First it does not work out of the
box: Kafka's broker default `message.max.bytes` is 1,048,588 bytes and the producer default
`max.request.size` is 1,048,576 — about 1 MiB. A 3 MB photo is rejected until you raise the
topic's `max.message.bytes`, the broker's `replica.fetch.max.bytes`, and the consumer's
`fetch.max.bytes` and `max.partition.fetch.bytes` in step. Every one of those is a broker-wide
memory-pressure decision taken to accommodate one topic.

Then the storage cost, at an illustrative 100,000 images/day of 3 MB average:

| | literal — bytes in Kafka | claim-check — 1 KB pointer |
|---|---|---|
| ingested per day | 300 GB | 100 MB |
| written to broker disk per day (×3 replication) | 900 GB | 300 MB |
| steady state at 7-day topic retention | **6.3 TB** across 3 brokers | **2.1 GB** |
| per broker | ~2.1 TB | ~0.7 GB |
| copies of each image that exist | 4 — three broker replicas plus the GCS object the archive requirement demands anyway | 1 |

Three orders of magnitude, for no capability the brief asks for. Prices move, so treat the
figures as orders of magnitude rather than a quote — but 6.3 TB of replicated block storage
against 2.1 GB is not a close call, and the operational costs are worse than the bill: broker
page-cache thrash, degraded replication throughput, and consumer rebalances caused by a single
`poll()` returning tens of megabytes and blowing `max.poll.interval.ms`.

**When the literal reading would be right:** if the payloads were small (a few KB of thumbnails
or telemetry) *and* replaying the bytes themselves from the log were a requirement. Neither
holds here — the 7-day GCS archive is already the replay surface, and it is required by the
brief independently.

The trade the claim-check makes is a real one and worth naming: the message and the object are
now two writes that can diverge. A pointer to an object that failed to upload produces a
`404` in the processor, which is handled the same way as any other processing failure (§5) —
retry, then dead-letter. The reverse case, an object with no message, is caught because GCS
object-finalize notifications also feed the same topic, so the object is processed anyway.

### 3.2 Bridging Kafka into Pub/Sub

A **Kafka Connect** cluster, itself managed by Strimzi as a `KafkaConnect` resource, runs
Google's Pub/Sub sink connector (the `pubsub-group-kafka-connector`, a Google-maintained open
source connector, not a managed service) and republishes the topic onto the same Pub/Sub topic
that the API path feeds.

**Why bridge at all rather than have the processor consume Kafka directly.** Two reasons. First,
one processing code path instead of two is the single biggest maintainability win available
here — the processor has one input contract, one retry policy, one dead-letter path, and one
deployment. Second, Cloud Run's request-driven model does not host a long-lived consumer group
well: scaling to zero terminates the consumer, and a poll loop is not a request. Cloud Run
recently gained a non-request-driven "worker pool" resource aimed precisely at pull workloads
like Kafka consumers; I have not verified its current release stage, so this design does not
depend on it. If it is GA, consuming Kafka directly from a worker pool becomes a legitimate
alternative that removes the Connect cluster.

If the connector version turns out not to fit, the fallback is a small consumer `Deployment` on
the same cluster that reads the topic and publishes to Pub/Sub — a few dozen lines, and the rest
of the architecture is unchanged.

## 4. Processing

The brief: *"Code has already been written by the company's software engineers to process the
images. This code has to be hosted on the cloud."*

**Steps 7–11 on the diagram.**

7. Cloud Storage emits an **object-finalize notification** to the Pub/Sub topic `image-events`
   when the upload completes. The Kafka path arrives on the same topic. From here the two ingest
   paths are indistinguishable.
8. A **push subscription** delivers to the Cloud Run processor with an OIDC token, so the
   processor can require `roles/run.invoker` and reject anything that is not Pub/Sub.
9. The processor reads the object.
10. It writes its outputs to `images-derived` at a deterministic path derived from the source
    object, so a redelivery overwrites rather than duplicates.
11. It writes one enriched metadata row per image to BigQuery through the **Storage Write API**.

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
| A single broker or a whole zone is lost | `replication.factor=3` across three zones with `min.insync.replicas=2` tolerates one zone with no data loss and no write stoppage. Losing two, producers using `acks=all` block rather than lose data. Note the real constraint: broker PersistentVolumes are zonal, so a rescheduled broker pod must land back in its own zone | Strimzi + per-zone node pools + PodDisruptionBudget |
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
| `gs://…-images-landing` | The raw uploads | GCS Object Lifecycle: `{ action: Delete, condition: { age: 7 } }` |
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
  the environment" is not true: the Kafka topic (retention 24 h — it only holds pointers),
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
