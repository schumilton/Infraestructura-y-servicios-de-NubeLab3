# Complete Architecture and Defense Guide — Labs 1 and 3 (AWS)

**Course:** Cloud Infrastructure and Services (*Infraestructuras y Servicios Cloud*) — Data Science & Artificial Intelligence (2026/2027)  
**Purpose:** Complete bilingual reference (English version; see [GUIA_ARQUITECTURA_Y_DEFENSA.md](GUIA_ARQUITECTURA_Y_DEFENSA.md) for the exact mirrored Spanish edition) covering **the entire architecture, every single technology, every design decision, and every communication pattern** so your team can defend the project with full technical rigor.

> **Zero-omission guarantee:** This guide explains every technology verified in this repository — from AWS serverless services (`API Gateway`, `Lambda`, `SQS`, `SNS`, `CloudWatch`), core infrastructure (`EC2`, `EBS`, `S3`, `RDS PostgreSQL`, `VPC`, `Security Groups`, `IAM/STS`), backend stack & Python libraries (`FastAPI`, `Uvicorn`, `Pydantic v2`, `python-multipart`, `SQLAlchemy 2.0`, `psycopg2-binary`, `boto3`/`botocore`, and stdlib), the ML/computer-vision pipeline (`MobileNetV2`, `ONNX Runtime`, `Pillow`, `NumPy`, `ImageNet-1K`), and the SQL schema (`init-db.sql`), to OS operations and verification tooling (`systemd`, `journalctl`, `swap`, `SSH/SCP`, `OpenAPI/Swagger`, `probar_api.sh`, and `test_local_pipeline.py`).

---

## Table of Contents

1. [Executive Summary & Evolution (Lab 1 → Lab 3)](#1-executive-summary--evolution-lab-1--lab-3)
   - [1.1. Operating Modes in Lab 3: `EC2` vs. `SIMULADO`](#11-operating-modes-in-lab-3-ec2-vs-simulado)
   - [1.2. Master End-to-End Architecture Diagram](#12-master-end-to-end-architecture-diagram)
2. [Complete Technology Catalog](#2-complete-technology-catalog)
   - [2.1. AWS Serverless & Messaging Services (Lab 3)](#21-aws-serverless--messaging-services-lab-3)
   - [2.2. AWS Core Infrastructure, Storage & Database Services (Lab 1)](#22-aws-core-infrastructure-storage--database-services-lab-1)
   - [2.3. Networking & Security (VPC, Subnets, Security Groups, IAM)](#23-networking--security-vpc-subnets-security-groups-iam)
   - [2.4. Backend Application Stack & Python Libraries (Labs 1 & 3)](#24-backend-application-stack--python-libraries-labs-1--3)
   - [2.5. Machine Learning & Computer Vision Pipeline](#25-machine-learning--computer-vision-pipeline)
   - [2.6. OS, DevOps, Testing & Verification Tooling](#26-os-devops-testing--verification-tooling)
3. [Communication Patterns & End-to-End Flows](#3-communication-patterns--end-to-end-flows)
   - [3.1. The 5 Communication Hops in Lab 3](#31-the-5-communication-hops-in-lab-3)
   - [3.2. Internal Communications in Lab 1](#32-internal-communications-in-lab-1)
   - [3.3. Sequence Diagram of a Valid Request](#33-sequence-diagram-of-a-valid-request)
   - [3.4. The 3 Error Paths & Retry Semantics](#34-the-3-error-paths--retry-semantics)
   - [3.5. Distributed Traceability via `task_id` & CloudWatch Logs Insights](#35-distributed-traceability-via-task_id--cloudwatch-logs-insights)
4. [Defense Playbook](#4-defense-playbook)
   - [4.1. Structured 5-Minute Team Presentation Outline](#41-structured-5-minute-team-presentation-outline)
   - [4.2. 16 High-Probability Evaluator Questions & Model Answers](#42-16-high-probability-evaluator-questions--model-answers)
   - [4.3. Cost & Resource Lifecycle Governance](#43-cost--resource-lifecycle-governance)

---

## 1. Executive Summary & Evolution (Lab 1 → Lab 3)

The combined project solves a single business problem — **automated AI image classification on AWS** — across two complementary architectural stages:

| Dimension | Lab 1 — Synchronous AI Inference Core | Lab 3 — Asynchronous Serverless Pipeline |
| :--- | :--- | :--- |
| **Cloud paradigm** | **IaaS + PaaS** (`EC2` + `S3` + `RDS PostgreSQL`) | **Event-driven Serverless** (`API Gateway` + `Lambda` + `SQS` + `SNS` + `CloudWatch`) |
| **Client experience** | Synchronous: the client sends a request and **blocks** waiting for S3 download, CPU ONNX inference, and RDS persistence. | Asynchronous: the client immediately receives **`HTTP 202 Accepted` with a `task_id`** without waiting for inference. The result is published as an `SNS` event. |
| **Coupling** | Tight (client coupled directly to the EC2 host and inference latency). | Loose (temporal decoupling via `SQS` queue and consumer decoupling via `SNS` Pub/Sub). |
| **Burst & fault tolerance** | Bounded by EC2 CPU/RAM and prone to client-side timeouts under load. | Elastic buffering in `SQS`, automatic retries on transient failures, and automatic scaling in `API Gateway`/`Lambda`. |
| **Role in full system** | Provides durable image upload (`POST /images`), queries (`GET /images/{id}`, `GET /predictions`), quick testing (`POST /predict-test`), and the **private inference engine** (`POST /predict/{image_id}`). | **Wraps and decouples** Lab 1's inference engine behind a resilient public facade (`POST /clasificaciones`), traceable end to end with `task_id`. |

### 1.1. Operating Modes in Lab 3: `EC2` vs. `SIMULADO`

The `Clasificar` Lambda selects at runtime how to perform inference by reading the **`API_BASE_URL`** environment variable:

- **`EC2` mode (full end-to-end integration):** `API_BASE_URL` points to the private address `http://<EC2_PRIVATE_IP>:8000` (no `/predict` suffix, no trailing slash). `Clasificar` is attached to the **same VPC** as the Lab 1 EC2 instance and sends `POST {API_BASE_URL}/predict/{image_id}` over the private network. EC2 queries RDS, downloads the image from S3, runs CPU inference with MobileNetV2 ONNX, saves the prediction to RDS, and returns JSON with `label`, `confidence`, and `class_index`.
- **`SIMULADO` mode (isolated serverless validation):** `API_BASE_URL` is set literally to `SIMULADO`. **Only** the HTTP call to EC2 is replaced by returning `{"etiqueta": "gato"}`. Every other component (**API Gateway, Lambda `Recibir`, SQS, Lambda `Procesar`, Lambda `Clasificar`, SNS, and CloudWatch Logs**) runs **100% live on AWS**.

> **Defense note:** Highlight that none of the Lambda ZIP packages in `Material_P3_Lambdas/paquetes/` are modified to switch modes — behavior is controlled externally via **environment variables** (*12-Factor App* principle).

### 1.2. Master End-to-End Architecture Diagram

```mermaid
flowchart LR
    C["Client (curl / Postman / probar_api.sh)"]

    subgraph P3_EDGE["Serverless Entry Layer (AWS)"]
        APIGW["Amazon API Gateway (REST API Regional, api-clasificaciones, stage prod)"]
        REC["AWS Lambda: Recibir (Python 3.12, 10 s, outside VPC)"]
    end

    subgraph P3_ASYNC["Messaging and Event Layer (AWS)"]
        SQS["Amazon SQS Standard (cola-clasificaciones, Visibility 60 s)"]
        PROC["AWS Lambda: Procesar (Python 3.12, 40 s, outside VPC)"]
        SNS["Amazon SNS Standard (tema-resultados-clasificacion)"]
        SUB["Subscribers (Email / Auxiliary SQS / Webhooks)"]
    end

    subgraph VPC_BOX["Amazon VPC (shared private network)"]
        CLAS["AWS Lambda: Clasificar (Python 3.12, 25 s, SG sg-lambda-clasificar)"]
        EC2["Amazon EC2 (ec2-image-classifier, FastAPI + Uvicorn + MobileNetV2 ONNX, SG sg-ec2-api)"]
        RDS["Amazon RDS PostgreSQL (db-image-classifier, DB image_classifier, SG sg-rds-postgres)"]
    end

    SIM["SIMULADO Mode (fixed response: etiqueta gato)"]
    S3["Amazon S3 (Private bucket: uploads/image_id/filename)"]
    CW["Amazon CloudWatch (Logs Insights and EC2/RDS Metrics)"]

    C -->|"1. POST /clasificaciones (Sync HTTP)"| APIGW
    APIGW -->|"2. Lambda Proxy Integration"| REC
    REC -->|"3. HTTP 202 + task_id or HTTP 400"| C
    REC -->|"4. sqs:SendMessage (Async)"| SQS
    SQS -->|"5. Event Source Mapping"| PROC
    PROC -->|"6. lambda:Invoke RequestResponse (Sync)"| CLAS
    CLAS -->|"7a. POST /predict/image_id (TCP 8000, VPC)"| EC2
    CLAS -.->|"7b. If API_BASE_URL=SIMULADO"| SIM
    EC2 -->|"Download image (boto3 HTTPS)"| S3
    EC2 -->|"Read images / insert predictions (TCP 5432 TLS)"| RDS
    C -.->|"Direct Lab 1 upload and query (HTTP 8000)"| EC2
    PROC -->|"8. sns:Publish JSON event (Async Pub/Sub)"| SNS
    SNS -->|"9. Notification fan-out"| SUB
    REC -.->|"JSON Logs"| CW
    PROC -.->|"JSON Logs"| CW
    CLAS -.->|"JSON Logs"| CW
    EC2 -.->|"Metrics and logs"| CW
    RDS -.->|"Metrics"| CW
```

---

## 2. Complete Technology Catalog

Each technology covers: **(a) what it is**, **(b) its exact role and configuration in our project**, and **(c) why we chose it / how to defend it**.

### 2.1. AWS Serverless & Messaging Services (Lab 3)

#### Amazon API Gateway (REST API, Regional)
- **(a) What it is:** Managed AWS service to create, publish, secure, monitor, and scale RESTful/HTTP APIs without managing servers or load balancers.
- **(b) Exact role & configuration:** Named **`api-clasificaciones`**, classic **REST API** with a **Regional** endpoint, resource **`/clasificaciones`**, method **`POST`**, deployed to stage **`prod`**. Configured with **Lambda Proxy Integration** pointing to `Recibir`.
  - Under *Lambda Proxy Integration*, API Gateway passes the raw request event (`event["body"]` and `event["isBase64Encoded"]`) straight to `Recibir.py` and expects `{statusCode, headers, body}` back verbatim.
- **(c) Why chosen / how to defend:** Classic **REST API** (not *HTTP API* or *REST API Private*) fits the lab requirement for a publicly reachable REST API with explicit resources, stages (`prod`), and standard proxy integration. Without *Lambda Proxy Integration*, `Recibir.py` does not receive `event["body"]` and incorrectly returns `HTTP 400`.

#### AWS Lambda (FaaS — Function as a Service)
- **(a) What it is:** Serverless compute that runs code in response to events, handling provisioning and auto-scaling automatically with millisecond-level pay-per-use billing.
- **(b) Exact role & configuration:** Three separate functions deployed from standalone `.zip` files in `Material_P3_Lambdas/paquetes/`, all configured with:
  - **Runtime:** **`Python 3.12`**, architecture **`x86_64`**.
  - **Handler:** **`lambda_function.lambda_handler`**.
  - **Cold start vs. warm reuse:** `boto3` clients (`sqs = boto3.client("sqs")` in `Recibir.py`, and `funciones = boto3.client("lambda")` / `sns = boto3.client("sns")` in `Procesar.py`) are initialized at **module level** (outside `lambda_handler`). During a *cold start*, AWS initializes the execution environment and imports modules once; across subsequent *warm* invocations, both the client and underlying TLS connection pool are reused, reducing latency.
  - **Functions & responsibilities:**
    1. **`Recibir`** (`Recibir.zip`, ~1.3 KB, timeout **`10 s`**, env **`QUEUE_URL`**, **no VPC**): Decodes Base64 if needed, validates JSON and `image_id`, enqueues to SQS, logs `aceptada`, and returns `202` + `task_id` (or `400`).
    2. **`Procesar`** (`Procesar.zip`, ~1.4 KB, timeout **`40 s`**, env **`TOPIC_ARN`** and optional **`CLASSIFIER_FUNCTION`**, **no VPC**): Triggered by an **Event Source Mapping** attached to SQS (batch size `1` recommended for clean traces, or default `10`). Synchronously invokes `Clasificar`, handles errors, and publishes to SNS.
    3. **`Clasificar`** (`Clasificar.zip`, ~1.2 KB, timeout **`25 s`**, env **`API_BASE_URL`**, **VPC-attached only in `EC2` mode**): Resolves prediction via `POST /predict/{image_id}` (`15 s` internal timeout) or `SIMULADO` mode.
- **(c) Why chosen / how to defend:** Splitting work into three focused functions follows the **Single Responsibility Principle (SRP)**, enables **least-privilege IAM per function** in production, and **isolates VPC networking** strictly to `Clasificar`.

##### Timeout Cascade (Critical Defense Math)

| Component | Configured Timeout | Required Relationship & Technical Reason |
| :--- | :--- | :--- |
| **`Recibir`** (Lambda) | **`10 s`** | Only validates JSON and calls `sqs:SendMessage` (tens of ms). Does not wait for inference. |
| **HTTP call `Clasificar → EC2`** (`urlopen`) | **`15 s`** | Headroom for FastAPI to fetch the image from S3, run MobileNetV2 on CPU, and write to RDS. |
| **`Clasificar`** (Lambda) | **`25 s`** | Strictly larger than `15 s` (`+10 s` buffer for startup/network/serialization so `Clasificar` can catch `HTTPError` cleanly before timing out). |
| **`Procesar`** (Lambda) | **`40 s`** | Strictly larger than `25 s` (`+15 s` buffer to read SQS record, invoke `Clasificar`, wait for result, and publish to SNS). |
| **`cola-clasificaciones`** (SQS *Visibility Timeout*) | **`60 s`** | AWS requires **`>=` `Procesar` timeout** (`60 s >= 40 s`). Prevents Event Source Mapping creation errors and stops another worker from grabbing the same message while `Procesar` is still running. |

#### Amazon SQS (Simple Queue Service — Standard Queue)
- **(a) What it is:** Managed point-to-point message queue that asynchronously and durably decouples producers from consumers.
- **(b) Exact role & configuration:** **Standard** queue named **`cola-clasificaciones`** with **`Visibility timeout = 60 s`**. `Recibir` sends `{"image_id": imagen}` via `sqs.send_message(...)`. AWS returns a unique `MessageId` (UUID) which **becomes the global `task_id`**. Lambda's **Event Source Mapping** polls SQS and delivers batches in `event["Records"]` (`mensaje["messageId"]` and `mensaje["body"]`).
  - **Success:** When `Procesar` returns normally, the Event Source Mapping automatically deletes the message (`DeleteMessage`).
  - **Transient failure:** When `Procesar` raises an exception (e.g., `RuntimeError`), the message is **not deleted**; once the `60 s` Visibility Timeout expires, it becomes visible again and SQS retries automatically.
- **(c) Why Standard over FIFO / how to defend:**
  - **Explicit requirement:** `LEEME.txt` mandates a **Standard** queue.
  - **Technical rationale:** Standard queues provide **virtually unlimited throughput**, lower cost, and lower latency, with *at-least-once* delivery and *best-effort* ordering. Independent image classification tasks do not need strict FIFO ordering (which adds lower TPS caps, `MessageGroupId` management, and deduplication overhead).

#### Amazon SNS (Simple Notification Service — Standard Topic)
- **(a) What it is:** Managed event-driven **Publish-Subscribe (Pub/Sub)** messaging service supporting simultaneous *fan-out* to multiple subscribers.
- **(b) Exact role & configuration:** **Standard** topic named **`tema-resultados-clasificacion`**. On error-free classification, `Procesar` calls `sns.publish(TopicArn=..., Message=json.dumps(resultado))` with:
  `{"task_id": ..., "image_id": ..., "modo": ..., "resultado": ...}`.
  SNS returns `sns_message_id`, logged to CloudWatch alongside `task_id`. Subscribers can include **Email** (requiring the *Confirm subscription* handshake), **auxiliary SQS queues**, **HTTP/HTTPS webhooks**, or additional **Lambda functions**.
- **(c) Why chosen / how to defend:** `Procesar` has zero coupling to downstream consumers. Adding an audit logger, email alert, or dashboard updater later simply requires **subscribing to the SNS topic without touching `Procesar.py`**.

#### Amazon CloudWatch (Logs, Logs Insights & Metrics)
- **(a) What it is:** Managed AWS observability platform for centralized logs, query analytics, metrics, and alarms.
- **(b) Exact role & configuration:**
  - **CloudWatch Logs (Lab 3):** Auto-created log groups: **`/aws/lambda/Recibir`**, **`/aws/lambda/Procesar`**, and **`/aws/lambda/Clasificar`**. Each function emits **structured JSON logs** to `stdout` (`print(json.dumps(...))`) recording events `aceptada`, `procesando`, `clasificando`, `publicada`, or `rechazada`.
  - **CloudWatch Logs Insights:** Executes a single SQL-like query across **all three log groups simultaneously**, filtering by the exact `task_id` and sorting chronologically (`sort @timestamp asc`).
  - **CloudWatch Metrics (Lab 1):** Monitors EC2 (`CPUUtilization`, `NetworkIn`, `NetworkOut`, *Status checks*) and RDS (`DatabaseConnections`, `CPUUtilization`, `FreeableMemory`). FastAPI/Uvicorn application logs on EC2 are checked via `journalctl -u image-classifier` (and can optionally ship to CloudWatch Logs via `amazon-cloudwatch-agent`).
- **(c) Why chosen / how to defend:** In asynchronous distributed architectures, observability is mandatory. Structured JSON logs correlated by a shared **`task_id`** turn scattered logs from three Lambdas into a single auditable trace.

---

### 2.2. AWS Core Infrastructure, Storage & Database Services (Lab 1)

#### Amazon EC2 (IaaS — Elastic Compute Cloud) & Amazon EBS
- **(a) What it is:** Virtual servers in the cloud (IaaS) providing full control over the OS, runtime, and background services. **Amazon EBS** (*Elastic Block Store*) supplies the persistent block disk.
- **(b) Exact role & configuration:** Instance **`ec2-image-classifier`** running **Ubuntu Server 24.04 LTS** (or `22.04 LTS`, `x86_64`) with a **`20 GiB gp3` EBS** root volume (default 8 GiB is tight once `onnxruntime`, `numpy`, `Pillow`, and the 14 MB model are installed).
  - **Recommended size:** **`t3.small`** (2 vCPU, 2 GiB RAM) to prevent OOM (*Out Of Memory*). Fallback if restricted to `t3.micro`/`t2.micro` (1 GiB RAM): configure a **2 GiB Linux swapfile**.
  - **IP duality:** **Public IPv4** (SSH and external Lab 1/Swagger testing) and **Private IPv4** (internal VPC traffic from `Clasificar` in Lab 3).
  - **SSH access:** RSA `.pem` Key Pair restricted locally with `chmod 400`.
- **(c) Why chosen / how to defend:** Hosts a persistent Python runtime with `MobileNetV2` kept warm in RAM (no model reload per request), satisfying Lab 1 and acting as the private inference backend for Lab 3.

#### Amazon S3 (Simple Storage Service — Object Storage)
- **(a) What it is:** Highly scalable object storage offering **99.999999999% (11 nines) durability**, REST HTTPS access, and pay-per-GB pricing.
- **(b) Exact role & configuration:** Private bucket (`p1-imagenes-clasificador-...`) with **`Block all public access`** enabled and **`ACLs disabled`**. Objects follow the collision-free key structure **`uploads/{image_id}/{filename}`** (built by `build_s3_key()` in `app/storage.py`). `boto3` executes `put_object` (preserving `ContentType`) and `get_object`.
- **(c) Why chosen / how to defend:** Binary images should **never** live inside PostgreSQL BLOBs or EC2 local disk:
  - **Local disk** loses data on instance replacement and breaks horizontal scaling.
  - **PostgreSQL BLOBs** bloat backups, degrade buffer-cache RAM, and increase DB costs.
  - **S3** provides durability, privacy by default, IAM access control, and keeps compute *stateless*.

#### Amazon RDS for PostgreSQL (PaaS — Relational Database Service)
- **(a) What it is:** Managed PostgreSQL service where AWS handles patching, automated backups, monitoring, and engine operations.
- **(b) Exact role & configuration:** Instance **`db-image-classifier`** (PostgreSQL 15 or 16, `db.t3.micro` or `db.t4g.micro`), initial database **`image_classifier`**, **`Public access: No`**, Security Group **`sg-rds-postgres`**, TLS/SSL connections (`sslmode=require`).
- **(c) Why chosen / how to defend:** Cuts operational overhead compared to self-managing PostgreSQL on EC2, decouples database lifecycle from compute, and provides ACID persistence and referential integrity for `images` and `predictions`.

---

### 2.3. Networking & Security (VPC, Subnets, Security Groups, IAM)

#### Amazon VPC (Virtual Private Cloud) & Region Consistency
- **(a) What it is:** Logically isolated virtual network inside AWS hosting EC2, RDS, and (optionally) Lambda ENIs, with full control over subnets, route tables, and firewalls.
- **(b) Exact role & configuration:** We deploy a **custom VPC named `vpc-image-classifier` (`10.0.0.0/16`)** with **Enable DNS hostnames** and **Enable DNS resolution** enabled (required to resolve RDS's private endpoint), shared by `ec2-image-classifier`, `db-image-classifier`, and (in `EC2` mode) the `Clasificar` Lambda:
  - **`subnet-public-1` (`10.0.1.0/24`, AZ `a`):** hosts EC2 (`Auto-assign public IPv4`). Associated with **`rtb-public`** (`10.0.0.0/16 → local` and `0.0.0.0/0 → igw-image-classifier`).
  - **`subnet-private-1` (`10.0.10.0/24`, AZ `a`) and `subnet-private-2` (`10.0.11.0/24`, AZ `b`):** isolated subnets grouped into **`db-subnet-group-private`** (2 AZs, required by RDS) and also used by `Clasificar`'s ENIs. Associated with **`rtb-private`** (**only** `10.0.0.0/16 → local`, no `0.0.0.0/0` route).
  - **`igw-image-classifier`:** Internet Gateway attached to `vpc-image-classifier` providing inbound/outbound connectivity for EC2 in `subnet-public-1`.
  - **No NAT Gateway (~$32/month saved):** EC2 reaches the internet directly via the IGW, RDS needs no outbound internet access, and `Clasificar` calls only EC2's private IP (`10.0.1.x:8000`) via the `local` route. *(Optional & free: an **S3 Gateway VPC Endpoint** on `rtb-public` keeps EC2 → S3 traffic on the AWS private backbone.)*
  - **Critical code detail:** `app/config.py` defaults `AWS_REGION` to **`eu-west-1`**. If deploying in `us-east-1` (common in AWS Academy) without explicitly exporting `AWS_REGION=us-east-1`, `boto3` on EC2 will target the wrong region for S3 calls.

#### VPC Attachment Strategy for Lambdas (Critical Defense Point)
- **Attach ONLY `Clasificar` to the VPC** (when using `EC2` mode), using `subnet-private-1` and `subnet-private-2`. AWS attaches **Hyperplane ENIs** inside those subnets so `Clasificar` can reach EC2's **private IP** (`10.0.1.x`). `Clasificar` makes **zero `boto3` calls** — it only performs direct HTTP to EC2.
- **Keep `Recibir` and `Procesar` OUTSIDE the VPC (*VPC: None*).** Why? They must call public AWS service endpoints (`sqs:SendMessage`, `lambda:InvokeFunction`, `sns:Publish`). Placing them inside a VPC without a **NAT Gateway** or **VPC Interface Endpoints** (PrivateLink) blocks those calls and triggers timeouts (while adding NAT Gateway cost unnecessarily).

#### Security Groups (Stateful Virtual Firewalls) & SG Chaining
Instead of hardcoding IP addresses or opening ports to `0.0.0.0/0`, we apply **Security Group chaining** (referencing source SG IDs):

| Security Group | Attached To | Inbound Rules | Outbound Rules |
| :--- | :--- | :--- | :--- |
| **`sg-lambda-clasificar`** | Lambda `Clasificar` (`EC2` mode) | None (Lambda accepts no direct inbound TCP). | TCP `8000` to `sg-ec2-api` (or default `All traffic`). |
| **`sg-ec2-api`** | EC2 instance | TCP `22` (SSH) from `My IP`.<br>TCP `8000` (API) from `My IP` / `0.0.0.0/0` (Lab 1 testing) **and specifically from `sg-lambda-clasificar`** (Lab 3). | `All traffic` (`0.0.0.0/0`) for S3, RDS, `apt`, `pip`. |
| **`sg-rds-postgres`** | RDS PostgreSQL | TCP `5432` (PostgreSQL) **ONLY from `sg-ec2-api`** (never Internet). | Default (no outbound initiated). |

- **Why SG references beat static IPs:** Private IPs can change when instances are replaced or when Lambda scales out ENIs. Referencing `sg-lambda-clasificar` and `sg-ec2-api` lets AWS enforce dynamic identity-based network rules.

#### Network & Security Topology Diagram

```mermaid
flowchart TB
    EXT["Internet / Client / Swagger UI"]
    AWS_PUB["Managed AWS Endpoints (SQS / Lambda / SNS / S3 / CloudWatch)"]

    subgraph OUTSIDE["Outside VPC (AWS Managed Network)"]
        APIGW_N["API Gateway (Regional HTTPS)"]
        REC_N["Lambda: Recibir"]
        PROC_N["Lambda: Procesar"]
    end

    subgraph VPC_N["vpc-image-classifier (10.0.0.0/16, DNS enabled)"]
        IGW_N["Internet Gateway (igw-image-classifier)"]
        subgraph SUB_PUB["subnet-public-1 (AZ a, 10.0.1.0/24, rtb-public: 0.0.0.0/0 -> IGW)"]
            EC2_N["EC2: ec2-image-classifier (SG: sg-ec2-api, Pub IP + Priv IP)"]
        end
        subgraph SUB_PRIV["subnet-private-1 (AZ a, 10.0.10.0/24) and subnet-private-2 (AZ b, 10.0.11.0/24, rtb-private: local only)"]
            CLAS_N["Lambda: Clasificar (Hyperplane ENI, SG: sg-lambda-clasificar)"]
            RDS_N["RDS PostgreSQL: db-image-classifier (db-subnet-group-private, Public access: No, SG: sg-rds-postgres)"]
        end
    end

    EXT -->|"HTTPS 443"| APIGW_N
    EXT -.->|"TCP 22 (My IP) / TCP 8000 (Lab 1)"| IGW_N
    IGW_N --> EC2_N
    APIGW_N --> REC_N
    REC_N -->|"boto3 HTTPS (sqs:SendMessage)"| AWS_PUB
    AWS_PUB -->|"Event Source Mapping"| PROC_N
    PROC_N -->|"boto3 HTTPS (lambda:Invoke / sns:Publish)"| AWS_PUB
    AWS_PUB -->|"Invokes"| CLAS_N
    CLAS_N -->|"HTTP TCP 8000 (allowed from sg-lambda-clasificar, local route)"| EC2_N
    EC2_N -->|"TCP 5432 TLS (allowed ONLY from sg-ec2-api, local route)"| RDS_N
    EC2_N -->|"boto3 HTTPS (s3:PutObject / s3:GetObject, via IGW)"| AWS_PUB
```

#### AWS IAM (Identity & Access Management) & Temporary STS Credentials
- **(a) What it is:** AWS's identity and authorization framework controlling **who** (principal) may execute **which action** on **which resource**.
- **(b) Exact role & configuration:** **100% credential-less architecture**. Zero static `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` values exist in source code, env files, or screenshots.
  - **In AWS Academy (Learner Lab):** Lambdas run with **`LabRole`** and EC2 runs with **`LabInstanceProfile`**. In both places, `boto3` automatically retrieves **short-lived rotated credentials via AWS STS** (*Security Token Service*).
  - **In a production AWS account (least privilege):**
    - `Recibir`: `AWSLambdaBasicExecutionRole` + `sqs:SendMessage` scoped to `cola-clasificaciones`.
    - `Procesar`: `AWSLambdaBasicExecutionRole` + `AWSLambdaSQSQueueExecutionRole` (`sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes`) + `lambda:InvokeFunction` scoped to `Clasificar` + `sns:Publish` scoped to `tema-resultados-clasificacion`.
    - `Clasificar`: `AWSLambdaBasicExecutionRole` + (`EC2` mode) `AWSLambdaVPCAccessExecutionRole` to manage VPC ENIs.
    - EC2 instance profile: `s3:PutObject` and `s3:GetObject` scoped solely to `arn:aws:s3:::<BUCKET>/uploads/*`.

---

### 2.4. Backend Application Stack & Python Libraries (Labs 1 & 3)

#### Python 3.12 & Virtual Environments (`venv`)
- Consistent runtime across AWS Lambda (`Python 3.12`) and EC2 (`python3 -m venv .venv`), isolating application packages from Ubuntu system Python packages managed by `apt`.

#### Python Standard Library in Lambdas (Zero External Dependencies)
- All three deployment archives (`Recibir.zip`, `Procesar.zip`, `Clasificar.zip`) are only **~1.2–1.4 KB** because they bundle **no third-party packages**:
  - `json`, `os`: JSON serialization and reading env vars (`QUEUE_URL`, `TOPIC_ARN`, `CLASSIFIER_FUNCTION`, `API_BASE_URL`).
  - `base64` (`validate=True` in `Recibir.py`): decodes Base64-wrapped request bodies when API Gateway sets `isBase64Encoded: true`.
  - `re` (`Recibir.py`): validates `image_id` against `^[a-zA-Z0-9_-]{1,128}$`.
  - `urllib.request`, `urllib.parse.quote`, `urllib.error.HTTPError` (`Clasificar.py`): executes the HTTP `POST` to EC2 using stdlib instead of `requests`, avoiding megabytes of extra zip payload and slower cold starts.

#### `boto3` & `botocore` (AWS SDK for Python)
- Used by `Recibir.py` (`sqs`), `Procesar.py` (`lambda`, `sns`), and Lab 1's `app/storage.py` (`s3`, singleton cached via `@lru_cache`).
- `app/main.py` catches `BotoCoreError`, `ClientError`, and `NoCredentialsError` and maps them to **`HTTP 502 Bad Gateway`** (`_aws_error`), cleanly separating upstream AWS/S3 failures from client errors (`400`) or internal inference failures (`500`).

#### FastAPI (ASGI Web Framework)
- High-performance Python framework built on type hints. `app/main.py` serves all **7 endpoints** of Lab 1:
  1. `GET /health` — Verifies live PostgreSQL connectivity (`SELECT 1`) and `S3_BUCKET` configuration (`status: "ok"` vs. `"degraded"`).
  2. `POST /predict-test` — Direct `multipart/form-data` inference **bypassing** S3 and RDS (validates FastAPI + ONNX in isolation).
  3. `POST /images` — Validates uploaded image, generates UUIDv4, uploads to S3 (`uploads/{image_id}/{filename}`), inserts metadata into `images` (`HTTP 201 Created`).
  4. `GET /images/{image_id}` — Returns image metadata (`404` if missing).
  5. `POST /predict/{image_id}` — Looks up record in RDS, downloads bytes from S3, runs MobileNetV2 ONNX on CPU, saves prediction to `predictions` (`HTTP 201 Created`). This is the endpoint called by `Clasificar`.
  6. `GET /predictions/{prediction_id}` — Fetches a single prediction (`404` if missing).
  7. `GET /predictions?limit=10` — Lists recent predictions ordered by `created_at DESC` (`Query(ge=1, le=100)`).
- **Key FastAPI design details in our codebase:**
  - **Dependency Injection (`Depends(get_db)`):** guarantees one scoped SQLAlchemy session per request.
  - **`lifespan` hook (`@asynccontextmanager`):** runs `Base.metadata.create_all(bind=engine)` only when `CREATE_TABLES_ON_STARTUP=true`; kept `false` in deployment because schema setup is explicitly managed by `init-db.sql`.
  - **`async def` vs. `def` concurrency model:** file-upload routes (`POST /images`, `POST /predict-test`) use `async def` (`await file.read()`), while blocking SQLAlchemy/S3/ONNX routes (`GET /health`, `POST /predict/{image_id}`, etc.) use sync `def` so FastAPI dispatches them to its worker threadpool without blocking the asyncio event loop.
  - **Auto-generated docs:** serves **OpenAPI 3.0.3** (`/openapi.json`) and **Swagger UI** (`/docs`), alongside the static contract in `swagger/openapi.yaml`.

#### Uvicorn (`uvicorn[standard]`)
- **ASGI** (*Asynchronous Server Gateway Interface*) server running `app.main:app`, bound to **`--host 0.0.0.0 --port 8000`**.
- **Why `0.0.0.0` matters:** binding to `127.0.0.1` would accept only local loopback connections, breaking both external Lab 1 clients and private VPC calls from `Clasificar` in Lab 3.

#### Pydantic v2 (`app/schemas.py`)
- Handles strict request/response validation and OpenAPI schema generation.
- Uses `ConfigDict(from_attributes=True)` to serialize SQLAlchemy ORM instances directly (`ImageRecord`, `PredictionRecord`), and `Field(ge=0.0, le=1.0)` to enforce valid probability bounds on `confidence`.

#### `python-multipart`
- Required by FastAPI to parse **`multipart/form-data`** binary uploads (`UploadFile`, `File`) on `POST /images` and `POST /predict-test`.

#### SQLAlchemy 2.0 (ORM & Core) + `psycopg2-binary`
- **`psycopg2-binary`**: native C PostgreSQL driver for Python.
- **`SQLAlchemy 2.0`** (`app/database.py`, `app/models.py`):
  - `create_engine(settings.database_url, pool_pre_ping=True)`: `pool_pre_ping=True` tests pooled connections before reuse, recovering gracefully from dropped sockets or RDS restarts.
  - `sessionmaker(bind=engine, autoflush=False, autocommit=False)` + generator `get_db()` (`try / yield / finally: db.close()`) prevents leaking RDS connections (`DatabaseConnections`).
  - Typed declarative models using `DeclarativeBase`, `Mapped[...]`, `mapped_column(...)`, and `relationship(..., cascade="all, delete-orphan")`.
  - Explicit `db.rollback()` on commit errors, and `text("SELECT 1")` for `/health`.
  - `urllib.parse.quote_plus()` in `app/config.py` safely escapes special characters (`@`, `/`, `:`, `#`) when assembling the PostgreSQL URI from `POSTGRES_*` variables.

#### PostgreSQL Schema (`init-db.sql`) & `psql`
- `psql` CLI runs on EC2 to apply `init-db.sql` against RDS and inspect tables (`\dt`) and rows (`SELECT`).
- Two normalized tables:
  - **`images`**: PK `id VARCHAR(36)` (UUIDv4), `filename`, `content_type`, `s3_bucket`, `s3_key VARCHAR(1024) UNIQUE`, `upload_date TIMESTAMPTZ DEFAULT NOW()`.
  - **`predictions`**: PK `id VARCHAR(36)` (UUIDv4), FK `image_id REFERENCES images(id) ON DELETE CASCADE`, `label`, `confidence DOUBLE PRECISION CHECK (confidence >= 0 AND confidence <= 1)`, `class_index INTEGER`, `created_at TIMESTAMPTZ DEFAULT NOW()`.
  - **B-tree indexes:** `idx_predictions_image_id` (speeds lookups and cascade deletes by image) and `idx_predictions_created_at ON predictions(created_at DESC)` (directly accelerates `GET /predictions?limit=N`).

```mermaid
erDiagram
    IMAGES ||--o{ PREDICTIONS : "has many (ON DELETE CASCADE)"

    IMAGES {
        varchar_36 id PK "UUIDv4"
        varchar_255 filename "Sanitized filename"
        varchar_100 content_type "MIME image/*"
        varchar_255 s3_bucket "Private bucket"
        varchar_1024 s3_key UK "uploads/image_id/filename"
        timestamptz upload_date "DEFAULT NOW()"
    }

    PREDICTIONS {
        varchar_36 id PK "UUIDv4"
        varchar_36 image_id FK "REFERENCES images(id)"
        varchar_255 label "Human ImageNet label"
        double_precision confidence "CHECK 0 <= c <= 1"
        integer class_index "Index 0..999"
        timestamptz created_at "DEFAULT NOW()"
    }
```

---

### 2.5. Machine Learning & Computer Vision Pipeline

Implemented in `app/inference.py`, `app/utils.py`, and `model/`.

#### MobileNetV2 (ONNX Model Zoo, Apache 2.0, ~14 MB)
- **(a) What it is:** Lightweight convolutional neural network (CNN) engineered for CPU/edge efficiency via *depthwise separable convolutions* and *inverted residual blocks*.
- **(b) Exact role:** `model/mobilenetv2.onnx` (**14 MB**), pre-trained on **ImageNet-1K** (**1,000 classes** in `model/labels.txt`, 31 KB). `_human_label()` strips leading WordNet synset IDs (e.g., `n01443537 goldfish, Carassius auratus` → `goldfish, Carassius auratus`).
- **(c) Why chosen / how to defend:** Strong accuracy across 1,000 general classes with low memory and compute footprint, enabling fast **CPU inference on inexpensive EC2 instances without GPUs**.

#### ONNX & ONNX Runtime (`onnxruntime`, `CPUExecutionProvider`)
- **ONNX** (*Open Neural Network Exchange*) is a framework-agnostic model format; **ONNX Runtime** is a C++-backed inference engine.
- Avoids bundling heavy training frameworks like `PyTorch` or `TensorFlow` (hundreds of MB to GB).
- `load_session()` sets **`intra_op_num_threads = 1`** to avoid thread oversubscription/contention on small 1–2 vCPU instances (`t3.micro`/`t3.small`).
- Both `load_session()` and `load_labels()` use **`@lru_cache`** as process-wide singletons so the 14 MB model and label file load **once per Uvicorn worker** rather than per request.

#### Pillow (`PIL.Image`, `ImageOps`) & NumPy (`numpy`) — Exact Tensor Pipeline
Inside `preprocess_image()` and `predict_image()`:
1. **Structural check (`app/utils.py`):** `Image.open(BytesIO(content)).verify()` confirms the bytes decode as a real image rather than a renamed executable/corrupt file.
2. **RGB conversion & fit (`Pillow`):** `.convert("RGB")` (drops alpha channels or expands grayscale) + `ImageOps.fit(..., (224, 224), method=BILINEAR, centering=(0.5, 0.5))` (aspect-ratio-preserving center crop + bilinear resize, preventing distortion).
3. **Scaling & ImageNet normalization (`NumPy`):**
   - `uint8 [0, 255]` → `float32 [0, 1]` by dividing by `255.0`.
   - Channel-wise normalization: `(x - mean) / std` with `mean = [0.485, 0.456, 0.406]` and `std = [0.229, 0.224, 0.225]`.
4. **Axis layout (`NumPy`):**
   - Transpose **`HWC → CHW`** (`(224, 224, 3)` → `(3, 224, 224)`).
   - Add batch dimension **`CHW → NCHW`** (`(1, 3, 224, 224)`), matching MobileNetV2's expected ONNX input tensor.
5. **Inference & numerically stable Softmax (`NumPy`):**
   - `session.run(None, {input_name: input_tensor})` outputs 1,000 raw *logits*.
   - `softmax()` casts to `float64`, **subtracts `np.max(scores)`** to prevent exponential overflow, exponentiates, and divides by the sum.
   - `np.argmax(probabilities)` extracts `class_index`, `confidence`, and `label`.

#### Input Validation & Defensive Coding Details
- **`Recibir.py`:**
  - Parses JSON after optional Base64 decoding (`validate=True`).
  - Checks **`type(imagen) not in (str, int)`** instead of `isinstance(...)`. In Python **`bool` subclasses `int`** (`isinstance(True, int) == True`), so checking exact `type(...)` rejects payloads like `{"image_id": true}`!
  - Enforces `re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", str(imagen))`, blocking path-injection attempts (`bad/id`), whitespace, and oversized strings.
- **`Clasificar.py`:**
  - Escapes the path segment via **`urllib.parse.quote(str(imagen), safe="")`** before forming `/predict/{identificador}` (defense-in-depth against path injection).
- **`app/utils.py`:**
  - `generate_id()` produces non-predictable UUIDv4 strings.
  - `safe_filename()` applies `Path(filename).name` (defeating `../../` path traversal) and strips unsafe characters via `[^A-Za-z0-9._-]+`.
  - `validate_image_bytes()` rejects empty files, payloads exceeding **`MAX_UPLOAD_SIZE_MB` (10 MB default)**, non-`image/*` MIME headers, or bytes failing `Image.verify()`.

---

### 2.6. OS, DevOps, Testing & Verification Tooling

| Tool / Artifact | Exact Role in the Project | Why It Matters in the Defense |
| :--- | :--- | :--- |
| **`systemd`** (`image-classifier.service`) | Runs FastAPI/Uvicorn continuously in the background after SSH disconnect, with `Restart=always`, `RestartSec=5`, and `EnvironmentFile=/etc/image-classifier.env` locked down with **`chmod 600`**. | Keeps the EC2 service resilient and prevents other local users from reading RDS credentials. |
| **`journalctl`** | Reads stdout/stderr logs for the `image-classifier` unit (`sudo journalctl -u image-classifier -n 50 --no-pager`). | Immediate on-host evidence of startup, requests, and Uvicorn errors. |
| **`run.sh`** | Launch wrapper with `set -euo pipefail`, defaults (`0.0.0.0:8000`), and **`exec python -m uvicorn ...`**. | `exec` replaces the shell PID with Uvicorn so `systemd` delivers `SIGTERM` directly to Python. |
| **Linux Swapfile (`2 GB`)** | Disk-backed swap (`fallocate`, `chmod 600`, `mkswap`, `swapon`, `/etc/fstab`) for 1 GiB RAM instances (`t3.micro`/`t2.micro`). | Stops the Linux *OOM Killer* from terminating `pip install` or `onnxruntime`. |
| **SSH & SCP** | Encrypted remote administration and file transfer to EC2 using an RSA `.pem` key (`chmod 400`). | Disables password-based logins and scopes access to `My IP`. |
| **OpenAPI 3.0.3 & Swagger UI** | Static API contract (`swagger/openapi.yaml`) and live endpoints (`/openapi.json`, `/docs`). | Interactive testing and formal documentation of all schemas and status codes. |
| **`probar_api.sh`** | Automated Bash smoke script (`set -euo pipefail`) using `curl`, `awk`, `sed`, and `python3`. | Reproducibly runs both required AWS checks: Test 1 (`HTTP 202`, prints `task_id` and exact CloudWatch filter) and Test 2 (`{}`, asserts `HTTP 400`). |
| **`test_local_pipeline.py`** | Zero-AWS local end-to-end verifier that leaves Lambda ZIPs untouched. Uses `importlib.util`, mocked `boto3` (`FakeAWSState`), local `http.server.ThreadingHTTPServer` mimicking EC2 (`/predict/42` → 200, others → 404), Base64 event testing, and `contextlib.redirect_stdout`. | Proves all **4 critical paths** before deployment: (1a) valid `SIMULADO`, (1b) valid `EC2` + Base64, (1c) `404` rejection with 0 SNS publishes, and (2) 4 invalid `HTTP 400` inputs with 0 SQS messages. |

---

## 3. Communication Patterns & End-to-End Flows

> **Core grading criterion (Lab 3 PDF):** *"Ability to identify and explain the communication forms used."*

### 3.1. The 5 Communication Hops in Lab 3

| # | Hop | Services Involved | Communication Pattern | Timing | Technical Explanation |
| :---: | :--- | :--- | :--- | :---: | :--- |
| **1** | Client → API Gateway → `Recibir` | API Gateway (REST) + Lambda | **HTTP/REST Request-Reply** (Lambda Proxy) | **Synchronous** | Client waits briefly for JSON validation, SQS enqueue, and `202 Accepted` + `task_id` (or `400 Bad Request`). Does not wait for inference. |
| **2** | `Recibir` → SQS → `Procesar` | Amazon SQS + Lambda | **Point-to-Point Message Queue** (*Event Source Mapping*) | **Asynchronous** | Decouples intake from execution. `Recibir` exits after `sqs:SendMessage`; Lambda polls SQS and triggers `Procesar` using SQS `MessageId` as `task_id`. |
| **3** | `Procesar` → `Clasificar` | AWS Lambda → AWS Lambda | **Direct Function Invocation** (`RequestResponse`) | **Synchronous** | `Procesar` calls `lambda.invoke(..., InvocationType="RequestResponse")` sending `{"task_id", "image_id"}` and waits for JSON (`modo` + `resultado` or `error`). |
| **4** | `Clasificar` → EC2 (`EC2` mode) | Lambda (VPC) → EC2 FastAPI | **Internal Private HTTP** (`POST /predict/{image_id}`) | **Synchronous** | HTTP request with `timeout=15 s` over private VPC routing to Lab 1's API. Bypassed in `SIMULADO` mode (`{"etiqueta": "gato"}`). |
| **5** | `Procesar` → SNS → Subscribers | Amazon SNS | **Event-Driven Publish-Subscribe (Pub/Sub)** | **Asynchronous** | On error-free completion, `Procesar` publishes the JSON event to `tema-resultados-clasificacion`. Subscribers (Email, SQS, webhooks) receive it independently. |

### 3.2. Internal Communications in Lab 1

| Hop | Services Involved | Protocol / Mechanism | Timing |
| :--- | :--- | :--- | :---: |
| Client (or `Clasificar`) → EC2 | FastAPI + Uvicorn | **HTTP/REST** (port `8000`, `multipart/form-data` for uploads or empty `POST` for `/predict/{image_id}`). | Synchronous |
| EC2 → S3 | `boto3` (`put_object`, `get_object`) | **HTTPS / AWS REST API** (authenticated via temporary STS IAM credentials). | Synchronous |
| EC2 → RDS PostgreSQL | SQLAlchemy + `psycopg2-binary` | **TCP `5432` (PostgreSQL wire protocol over TLS/SSL)** inside private VPC. | Synchronous |

### 3.3. Sequence Diagram of a Valid Request

```mermaid
sequenceDiagram
    autonumber
    actor C as Client
    participant APIGW as API Gateway (prod)
    participant REC as Lambda Recibir
    participant SQS as SQS (cola-clasificaciones)
    participant PROC as Lambda Procesar
    participant CLAS as Lambda Clasificar
    participant EC2 as EC2 FastAPI (VPC)
    participant S3 as Amazon S3
    participant RDS as RDS PostgreSQL
    participant SNS as SNS (tema-resultados)
    participant CW as CloudWatch Logs

    C->>APIGW: POST /clasificaciones {"image_id": "42"}
    APIGW->>REC: Invoke Proxy (event.body)
    REC->>REC: Validate JSON and image_id (regex, non-bool)
    REC->>SQS: send_message({"image_id": "42"})
    SQS-->>REC: MessageId (= task_id)
    REC->>CW: Log JSON {"evento":"aceptada","task_id",...}
    REC-->>APIGW: HTTP 202 {"task_id": ...}
    APIGW-->>C: HTTP 202 Accepted (client released)

    Note over SQS,PROC: Asynchronous decoupled processing
    SQS->>PROC: Event Source Mapping (Records[0], messageId=task_id)
    PROC->>CW: Log JSON {"evento":"procesando","task_id",...}
    PROC->>CLAS: lambda.invoke RequestResponse {"task_id","image_id"}
    CLAS->>CW: Log JSON {"evento":"clasificando","task_id","modo":"EC2"}

    alt EC2 Mode
        CLAS->>EC2: POST /predict/42 (timeout 15 s)
        EC2->>RDS: SELECT image metadata
        EC2->>S3: get_object(uploads/42/...)
        EC2->>EC2: MobileNetV2 ONNX Inference (CPU)
        EC2->>RDS: INSERT INTO predictions
        EC2-->>CLAS: HTTP 201 {label, confidence, class_index}
    else SIMULADO Mode
        CLAS->>CLAS: Return {"etiqueta": "gato"}
    end

    CLAS-->>PROC: {"modo": ..., "resultado": ...}
    PROC->>SNS: publish(TopicArn, {task_id, image_id, modo, resultado})
    SNS-->>PROC: sns_message_id
    PROC->>CW: Log JSON {"evento":"publicada","task_id","sns_message_id",...}
    PROC-->>SQS: Return cleanly (deletes message)
```

### 3.4. The 3 Error Paths & Retry Semantics

Distinguishing **input validation errors**, **permanent domain errors**, and **transient infrastructure errors** demonstrates senior-level architectural clarity during defense:

1. **Invalid client request (`{}`, malformed JSON, `image_id` with `/` or boolean):**
   - `Recibir` immediately returns **`HTTP 400 Bad Request`**.
   - **Downstream impact:** **0** `aceptada` logs, **0** SQS messages, **0** `Procesar`/`Clasificar` invocations, **0** SNS publishes. Protects compute and keeps garbage out of SQS.
2. **Permanent domain error in `EC2` mode (EC2 returns `HTTP 400`, `404`, or `422`, e.g., unknown `image_id`):**
   - `Clasificar.py` catches `HTTPError` for `400/404/422` and **returns normally** with `{"modo": "EC2", "error": "La API rechazó la imagen (HTTP 404)"}`.
   - `Procesar.py` detects `clasificacion.get("error")`, logs **`{"evento": "rechazada", ...}`**, and executes **`return`** cleanly.
   - **Why this is smart:** retrying a nonexistent `image_id` will never fix it. Returning success tells SQS's Event Source Mapping to **delete** the message — preventing an infinite retry loop — and **avoids** publishing bogus events to SNS.
3. **Transient infrastructure error (EC2 returns `HTTP 5xx`, timeout, or temporary outage):**
   - `Clasificar.py` **re-raises** the exception (`raise`).
   - `Procesar.py` detects `respuesta.get("FunctionError")` and raises **`RuntimeError`**.
   - **Downstream impact:** Lambda signals failure to the Event Source Mapping; SQS **retains** the message and retries it automatically after the `60 s` Visibility Timeout expires. (In production, pair this with a **Dead-Letter Queue / DLQ** and `maxReceiveCount` to cap retries.)

### 3.5. Distributed Traceability via `task_id` & CloudWatch Logs Insights

The correlation ID (`task_id`) originates at **SQS (`MessageId`)** and propagates unbroken across the entire pipeline:

1. `Recibir` → returns it in the `HTTP 202` JSON body and logs **`"evento": "aceptada"`** to `/aws/lambda/Recibir`.
2. `Procesar` → reads it from `mensaje["messageId"]` and logs **`"evento": "procesando"`** to `/aws/lambda/Procesar`.
3. `Clasificar` → receives it in `event["task_id"]` and logs **`"evento": "clasificando"`** to `/aws/lambda/Clasificar`.
4. `Procesar` → embeds it in the SNS event JSON and logs **`"evento": "publicada"`** (with **`sns_message_id`**) or **`"rechazada"`** to `/aws/lambda/Procesar`.

Unified query in **CloudWatch → Logs → Logs Insights** selecting all 3 log groups together:

```sql
fields @timestamp, @logStream, @message
| filter @message like "<TASK_ID>"
| sort @timestamp asc
```

---

## 4. Defense Playbook

### 4.1. Structured 5-Minute Team Presentation Outline

Designed for 2 speakers (easily split for 3) to hit every grading rubric item crisply:

| Time | Speaker | Talking Points | Visual / Artifact |
| :---: | :---: | :--- | :--- |
| **0:00 – 0:50** | Member 1 | **Problem & evolution:** moving from blocking synchronous inference (Lab 1) to an asynchronous event-driven serverless pipeline (Lab 3); how `EC2` vs. `SIMULADO` toggles solely via `API_BASE_URL`. | Master Architecture Diagram (Section 1.2). |
| **0:50 – 1:50** | Member 1 | **AI Core (Lab 1):** `EC2` (`FastAPI` + `Uvicorn` + `systemd`), `S3` for binaries (`uploads/{id}/{name}`), `RDS PostgreSQL` (`images`/`predictions` via `init-db.sql`), and `MobileNetV2` + `ONNX Runtime` on CPU. | ER Diagram + `POST /predict/{image_id}` flow. |
| **1:50 – 3:05** | Member 2 | **Serverless pipeline & communication patterns (Lab 3):** walk through all **5 hops** (Sync HTTP → Async SQS → Sync `RequestResponse` → Sync private VPC HTTP → Async SNS Pub/Sub) and timeout math (`15s < 25s < 40s <= 60s`). | 5-hop table (Section 3.1) + Sequence Diagram. |
| **3:05 – 4:00** | Member 2 | **Networking, security & error handling:** why **only `Clasificar`** joins the VPC; SG chaining (`sg-lambda-clasificar → sg-ec2-api → sg-rds-postgres`); IAM/STS credential-less design; `400` vs. `404` (`rechazada`) vs. `5xx` (SQS retry). | VPC Topology Diagram (Section 2.3). |
| **4:00 – 5:00** | Both | **Evidence & verification:** `probar_api.sh` (`HTTP 202` + `HTTP 400`), unified **CloudWatch Logs Insights** trace by `task_id` (`aceptada → procesando → clasificando → publicada`), mention `test_local_pipeline.py` and production roadmap. | Terminal, Logs Insights & SNS captures. |

### 4.2. 16 High-Probability Evaluator Questions & Model Answers

1. **Why make image classification asynchronous instead of sticking with Lab 1?**
   > CPU-based ML inference is slow and variable. Synchronously blocking clients wastes connections and risks HTTP timeouts during traffic spikes. By returning `HTTP 202` with a `task_id` backed by SQS, the API acknowledges immediately and absorbs/processes work elastically.

2. **Why do we need BOTH SQS and SNS? Couldn't one replace the other?**
   > They implement different patterns. **SQS is point-to-point with durable buffering**: it holds jobs until `Procesar` finishes and drives retries. **SNS is Pub/Sub fan-out**: it broadcasts completed results to any number of decoupled subscribers (Email, queues, webhooks) without modifying `Procesar`.

3. **Why Standard SQS and Standard SNS instead of FIFO?**
   > Beyond being required by `LEEME.txt`, image classifications are independent jobs that do not need strict global ordering. Standard tiers deliver virtually unlimited throughput, lower cost, and lower latency without `MessageGroupId` or deduplication overhead, using *at-least-once* delivery.

4. **Why is ONLY `Clasificar` inside the VPC while `Recibir` and `Procesar` stay outside?**
   > `Clasificar` is the sole function that connects to EC2's **private IP** (it makes zero `boto3` calls). `Recibir` and `Procesar` call public AWS endpoints (`SQS`, `Lambda`, `SNS`); placing them in a VPC without a NAT Gateway or VPC Endpoints would time out those calls (and a NAT Gateway adds unnecessary cost).

5. **Explain the exact timeout numbers (`10 s`, `15 s`, `25 s`, `40 s`, `60 s`) and what breaks if they are wrong.**
   > `Recibir` is `10 s` (validation + enqueue only). Down the chain, every outer layer exceeds the inner call: `urlopen` (`15 s`) `<` `Clasificar` (`25 s`) `<` `Procesar` (`40 s`) `<=` SQS *Visibility Timeout* (`60 s`). If `Clasificar < 15 s`, it dies before catching `HTTPError`; if `Procesar > 60 s`, AWS rejects the SQS trigger or allows duplicate message processing.

6. **How do you trace a single request across asynchronous, decoupled services?**
   > SQS's **`MessageId` serves as the global `task_id`**. `Recibir` returns it in `HTTP 202` and logs `aceptada`; `Procesar` reads `mensaje["messageId"]` (`procesando`), forwards it to `Clasificar` (`clasificando`), and publishes it to SNS (`publicada` + `sns_message_id`). One **CloudWatch Logs Insights** query across all three log groups reconstructs the complete timeline.

7. **Why does `Procesar` invoke `Clasificar` synchronously (`RequestResponse`) instead of using another queue?**
   > `Procesar` acts as the task orchestrator: it immediately needs the prediction (or error) to decide whether to publish to SNS, log `rechazada`, or throw an error for SQS retry. A second queue would add latency and correlation complexity with no practical benefit here.

8. **What happens if a client submits a nonexistent `image_id` versus if EC2 crashes?**
   > **Permanent error (`404`) vs. transient error (`5xx`/timeout).** On `400/404/422`, `Clasificar` catches `HTTPError` and returns an `{"error": ...}` dict; `Procesar` logs `rechazada` and exits cleanly so SQS **deletes** the message (no pointless retries) and sends **nothing** to SNS. On `5xx`/timeout, the exception propagates so SQS **retains and retries** after `60 s`.

9. **Why store images in S3 and metadata in RDS PostgreSQL instead of putting everything in PostgreSQL or EC2 disk?**
   > EC2 disk is neither shared across instances nor durable on replacement. PostgreSQL BLOBs inflate backups, hurt RAM cache efficiency, and cost more. S3 gives 11 nines of durability, private IAM access, and low per-GB pricing, while PostgreSQL excels at relational metadata, indexes, and constraints (`FK`, `UNIQUE`, `CHECK`).

10. **Why `MobileNetV2` + `ONNX Runtime` on CPU instead of `PyTorch` + GPU?**
    > `MobileNetV2` (14 MB, depthwise separable convolutions) classifies 1,000 ImageNet labels rapidly on CPU. `ONNX Runtime` removes massive framework dependencies and uses `intra_op_num_threads = 1` + `@lru_cache` for reliable, low-cost execution on small instances (`t3.small`).

11. **Why does `Recibir.py` use `type(imagen) not in (str, int)` instead of `isinstance(imagen, (str, int))`?**
    > In Python, `bool` subclasses `int`, meaning `isinstance(True, int)` is `True`. Exact `type(...)` checking ensures `{"image_id": true}` or `false` is properly rejected with `HTTP 400`.

12. **Why is *Lambda Proxy Integration* mandatory in API Gateway?**
    > `Recibir.py` expects API Gateway's proxy event structure (`event["body"]`, `event["isBase64Encoded"]`) and returns `{statusCode, headers, body}`. Without it, `body` is absent and even valid JSON requests return `HTTP 400`.

13. **How do services authenticate across AWS without storing static keys?**
    > Through **IAM Roles and short-lived STS credentials**: `LabRole` on all three Lambdas and `LabInstanceProfile` on EC2 (mapped to dedicated least-privilege roles in production). No static keys exist in code, env files, or screenshots.

14. **What happens during a sudden traffic spike (scalability & bottleneck analysis)?**
    > The serverless tier (`API Gateway`, `Recibir`, `SQS`, `Procesar`, `Clasificar`) scales almost instantaneously while `SQS` buffers bursts. In **`EC2` mode**, the bottleneck is the **single EC2 instance** running CPU ONNX inference (and `db.t3.micro` DB connections). Under heavy concurrency, calls to EC2 may exceed `15 s` and trigger SQS retries.

15. **How did you verify the system both locally and on AWS?**
    > Locally via **`test_local_pipeline.py`**, exercising unmodified Lambdas against mocked `boto3` and a local HTTP EC2 stub (`SIMULADO`, `EC2` + Base64, `404 → rechazada`, and 4 `HTTP 400` cases). On AWS via **`probar_api.sh`** (`HTTP 202` + `HTTP 400`), Lab 1 Swagger/`curl`/`psql`/S3 checks, and **CloudWatch Logs Insights**.

16. **How would you harden this architecture for real production?**
    > 1. **SQS Dead-Letter Queue (DLQ)** with `maxReceiveCount` and CloudWatch alarms.  
    > 2. **API Gateway hardening:** authentication (IAM/JWT/API keys), throttling/usage plans, and **AWS WAF**.  
    > 3. **Elastic ML tier:** replace single EC2 with **ALB + Auto Scaling Group**, **ECS/Fargate**, container-packaged **Lambda**, or **Amazon SageMaker**.  
    > 4. **Network & data resilience:** **VPC Interface Endpoints** (PrivateLink) for private AWS traffic without NAT Gateway; **RDS Multi-AZ** and **AWS Secrets Manager** for DB credentials.  
    > 5. **Idempotency & status API:** persist `task_id` state (`PENDING`, `COMPLETED`, `REJECTED`) in **DynamoDB** or **RDS** with `GET /clasificaciones/{task_id}` (or WebSockets) and deduplicate *at-least-once* SQS deliveries.

### 4.3. Cost & Resource Lifecycle Governance

- **Cost model:**
  - **Lab 3 (serverless):** strictly pay-per-use (`API Gateway`, `Lambda`, `SQS`, `SNS`, `CloudWatch`), largely inside the AWS Free Tier for lab workloads.
  - **Lab 1 (always-on):** `EC2` (`t3.small`/`t3.micro`), `20 GiB gp3 EBS`, and `RDS PostgreSQL` (`db.t3.micro`) accrue hourly charges while running; `S3` bills only per GB stored.
- **Course policy:** keep **all infrastructure running until grading is complete**.
- **Clean shutdown / deletion order after grading:**
  - *Lab 3 (delete):* `API Gateway` (`api-clasificaciones`) → detach SQS trigger & delete Lambdas (`Recibir`, `Procesar`, `Clasificar`) → `SQS` (`cola-clasificaciones`) → `SNS` subscriptions & topic (`tema-resultados-clasificacion`) → `CloudWatch` log groups.
  - *Lab 1 (stop or delete):* stop `EC2` and `RDS` (**note:** AWS auto-restarts stopped RDS instances after **7 days**), and empty/delete the `S3` bucket when no longer needed.
