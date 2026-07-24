# Submission

This repository is a completed submission for the GovTech Data Engineer (II) Tech Challenge
below. The brief itself is reproduced **verbatim, unedited** starting at the `---` rule further
down this file; everything above that rule is a navigational index added on top of it.

| # | Deliverable | Directory | Headline result |
|---|---|---|---|
| 1 | Data pipeline | [`section1_data_pipeline/`](section1_data_pipeline/) | 4,999 input rows → **706 successful / 4,293 unsuccessful**; 171 tests passing, ruff + mypy clean, verified on Python 3.11-3.14 |
| 2 | PostgreSQL database + ER diagram + SQL | [`section2_database/`](section2_database/) | Dockerfile + DDL stand up the schema (6 tables, 3 views); 706 members · 40 manufacturers · 200 items · 500 item prices · 60,000 transactions · 180,504 line items; both required queries answered plus a price-change-impact query |
| 3 (Design 1) | RBAC on the Section 2 database | [`section3_system_design/design1_database_access/`](section3_system_design/design1_database_access/) | 3 least-privilege roles (Logistics/Analytics/Sales); **33/33** grant cases proven against a running container |
| 3 (Design 2) | GCP image-processing architecture | [`section3_system_design/design2_cloud_architecture/`](section3_system_design/design2_cloud_architecture/) | Three editable draw.io diagrams with JPG exports + written design + Terraform (53 resources) — **validated, never applied** |

**[`assumptions.md`](assumptions.md)** is the register of every judgment call made across all
four deliverables — what was ambiguous, what was decided, why, and how to verify it. Read it
alongside the section READMEs above, not instead of them.

**[`docs/design/`](docs/design/)** holds the Section 1 design document written before that
pipeline was implemented, kept as a record of the reasoning that preceded the code.

### Quickest way to verify each section

Each command below is independent and assumes the repo root as the starting directory.

```bash
# Section 1 — containerised pipeline tests
docker build -f section1_data_pipeline/Dockerfile.test -t section1-tests . && docker run --rm section1-tests  # 144 passed

# Section 2 — database up; healthcheck gates on seeded data, not just pg_isready
(cd section2_database && docker compose up -d --build)                       # wait for "healthy"

# Section 3, Design 1 — fresh database + containerised pytest RBAC proof
(cd section3_system_design/design1_database_access && docker compose up --build --abort-on-container-exit --exit-code-from access-tests)  # 33 passed

# Section 3, Design 2 — Terraform validated offline (no GCP project, never applied)
(cd section3_system_design/design2_cloud_architecture/terraform && terraform init -backend=false && terraform validate)
```

[`.pre-commit-config.yaml`](.pre-commit-config.yaml) wires ruff and mypy in as
pre-commit hooks for fast local feedback (`pre-commit install` once per clone).

The same pytest checks run automatically through
[`tests.yml`](.github/workflows/tests.yml) on every push and pull request: ruff and mypy,
the 171 Section 1 pipeline tests across Python 3.11, 3.12, 3.13 and 3.14, the Airflow DAG
structure checks, and the 33 Section 3 database-access tests.

---

# Data Engineer (II) Tech Challenge
---
This test is split into 3 sections:
1. Data Pipelines
2. Databases 
3. System Design

---
## Submission Guidelines
Please create a GitHub repository containing your submission and send us an email containing a link to the repository. Ensure that the repository is marked as `Private`, and grant access to the users provided to you separately.

Dos:
- Frequent commits
- Descriptive commit messages
- Clear documentation
- Comments in your code

Don't:
- Only one commit containing all the files
- Submitting a zip file
- Sparse or absent documentation
- Code which is hard to read
---
## Section 1: Data Pipelines
An e-commerce company requires that users sign up for a membership on the website in order to purchase a product from the platform. As a data engineer under this company, you are tasked with designing and implementing a pipeline to process the membership applications submitted by users on an hourly interval.

Applications are batched into a varying number of datasets and dropped into a folder on an hourly basis. You are required to set up a pipeline to ingest, clean, perform validity checks, and create membership IDs for successful applications. An application is successful if:

- Application mobile number is 8 digits
- Applicant is over 18 years old as of 1 Jan 2022
- Applicant has a valid email (email ends with @emailprovider.com or @emailprovider.net)

You are required to format datasets in the following manner:

- Split name into first_name and last_name
- Format birthday field into YYYYMMDD
- Remove any rows which do not have a name field (treat this as unsuccessful applications)
- Create a new field named above_18 based on the applicant's birthday
- Membership IDs for successful applications should be the user's last name, followed by a SHA256 hash of the applicant's birthday, truncated to first 5 digits of hash (i.e <last_name>_<hash(YYYYMMDD)>)

You are required to consolidate these datasets and output the successful applications into a folder, which will be picked up by downstream engineers. Unsuccessful applications should be consolidated and dropped into a separate folder.

You can use common scheduling solutions such as cron or airflow to implement the scheduling component. Please provide a markdown file as documentation.

Note: Please submit the processed dataset and scripts used

## Section 2: Databases

You are the tech lead for an e-commerce company that operates on the cloud. The company allows users to sign up as members on their website and make purchases on items listed. You are required to design and implement a pipeline that processes membership applications and determine if an application is successful or unsuccessful. Applications are dropped into a location for processing. Engineers have already written code to determine a successful or unsuccessful application, as well as creating membership IDs for successful applications. You may use the processed datasets from section 1 as reference. Successful applications should be sent to a location for storage and reference. 

The e-commerce company also requires you to set up a database for their sales transactions. 
Set up a PostgreSQL database using the Docker [image](https://hub.docker.com/_/postgres) provided. We expect at least a Dockerfile which will stand up your database with the DDL statements to create the necessary tables. You are required to produce entity-relationship diagrams as necessary to illustrate your design, along with the DDL statements that will be required to stand up the database. 
The following are known for each item listed for sale on the e-commerce website:
- Item Name
- Manufacturer Name
- Cost
- Weight (in kg)

Each transaction made by a member contains the following information:
- Membership ID
- Items bought
- Total items price
- Total items weight

Analysts from the e-commerce company will need to query some information from the database. Below are 2 of the sample queries from the analysts. Do note to design your database to account for a wide range of business use cases and queries. 
You are tasked to write a SQL statement for each of the following tasks:
1. Which are the top 10 members by spending
2. Which are the top 3 items that are frequently bought by members


---

## Section 3: System Design

### Design 1
We will be referencing the database from Section2 in this design. This database will be used by several teams within the company to track the orders of members. You are required to implement a strategy for accessing this database based on the various teams' needs. These teams include:
- Logistics: 
    - Get the sales details (in particular the weight of the total items bought)
    - Update the table for completed transactions
- Analytics:
    - Perform analysis on the sales and membership status
    - Should not be able to perform updates on any tables
- Sales:
    - Update database with new items
    - Remove old items from database


### Design 2

You are designing data infrastructure on the cloud for a company whose main business is in processing images.

The company has a web application which allows users to upload images to the cloud using an API. There is also a separate web application which hosts a Kafka stream that uploads images to the same cloud environment. This Kafka stream has to be managed by the company's engineers. 

Code has already been written by the company's software engineers to process the images. This code has to be hosted on the cloud. For archival purposes, the images and their metadata have to be stored in the cloud environment for 7 days, after which they have to be purged from the environment for compliance and privacy. The cloud environment should also host a Business Intelligence resource where the company's analysts can access and perform analytical computation on the data stored.

As a technical lead of the company, you are required to produce a system architecture diagram (Visio, PowerPoint, draw.io) depicting the end-to-end flow of the aforementioned pipeline. You may use any of the cloud providers (e.g. AWS, Azure, GCP) to host the environment. The architecture should specifically address the requirements/concerns above. 

In addition, you will need to address several key points brought by stakeholders. This includes:
- Securing access to the environment and its resources as the company expands
- Security of data at rest and in transit
- Scaling to meet user demand while keeping costs low
- Maintenance of the environment and assets (including processing scripts)


You will need to ensure that the architecture takes into account the best practices of cloud computing. This includes (non-exhaustive):
- Manageability
- Scalability
- Secure
- High Availability
- Elastic
- Fault Tolerant and Disaster Recovery
- Efficient
- Low Latency
- Least Privilege

Do indicate any assumptions you have made regarding the architecture. You are required to provide a detailed explanation on the diagram.
