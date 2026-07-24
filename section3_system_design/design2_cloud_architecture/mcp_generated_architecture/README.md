# MCP-generated architecture diagram

This folder contains a second, independently generated version of the Section 3 Design 2
architecture. It was produced with the `infrastructure-diagrams` MCP using the Python
`diagrams` package and Graphviz.

## Diagram set

### 1. High-level architecture

- `generated-diagrams/gcp_image_platform_mcp_v4.drawio`
- `generated-diagrams/gcp_image_platform_mcp_v4.png`

The executive overview: two ingestion routes, explicit ownership boundaries, shared processing,
storage and BI.

### 2. Detailed data flow and failure handling

- `generated-diagrams/gcp_image_platform_detailed_data_flow.drawio`
- `generated-diagrams/gcp_image_platform_detailed_data_flow.png`

Expands the same flow with event fields, Kafka invalid-record handling, Pub/Sub retry and DLQ,
OIDC delivery, processor idempotency, deterministic object paths and seven-day retention.

### 3. Detailed security, operations and resilience

- `generated-diagrams/gcp_image_platform_detailed_security_operations_v2.drawio`
- `generated-diagrams/gcp_image_platform_detailed_security_operations_v2.png`

Uses the same runtime flow as its centre spine and adds Workload Identity Federation, supply-chain
controls, workload IAM, Secret Manager, private networking, CMEK, VPC Service Controls,
observability, multi-zone availability and regional recovery.

Each diagram also has a `.dot` Graphviz source emitted by the MCP.

The diagram represents:

- Route A: Web App A → HTTPS Load Balancer and Cloud Armor → Cloud Run upload API → signed
  upload to the API landing bucket → GCS finalize event.
- Route B: external image service → Google Managed Kafka → company-managed Java Kafka Streams
  application on GKE → Kafka landing bucket → `image-landed` topic → Managed Kafka Connect
  Pub/Sub Sink.
- Convergence: common Pub/Sub topic → OIDC push → Cloud Run image processor → derived GCS and
  BigQuery → Looker Studio.

The original hand-authored diagram remains in the parent directory and was not overwritten.

Earlier MCP renders were rejected after visual inspection. The retained version makes ownership
an explicit architectural boundary:

- **Google-managed infrastructure:** Managed Service for Apache Kafka brokers, input/output
  topics and Managed Kafka Connect.
- **Company-managed application:** Java Kafka Streams application deployed inside a regional
  GKE cluster.

Every node includes its full product name—such as **Google Kubernetes Engine (GKE)**,
**Google Cloud Managed Service for Apache Kafka**, **Google Cloud Pub/Sub** and **Google
BigQuery**—so the diagram does not rely on familiarity with provider icons.
