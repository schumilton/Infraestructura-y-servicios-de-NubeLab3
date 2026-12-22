# Step-by-Step Guide — Practice 1: Automatic Image Classification API (AWS)

This guide details all the steps you need to perform in the **AWS Console** and on the EC2 instance to deploy, verify, and document Practice 1 using the material in `Lab-1/aws-image-classifier-material/aws-image-classifier-material/`.

> **Important:** Do not modify the code in `image-classifier-api/` or the schema in `init-db.sql`. In addition, if you plan to run Practice 3 in `EC2` mode, you will need this API deployed (in the same VPC) so that the `Clasificar` Lambda can invoke `POST /predict/{image_id}`.

---

## 1. Architecture and data flow

```mermaid
flowchart LR
    C["Client (curl / Swagger UI)"]
    IGW["Internet Gateway (igw-image-classifier)"]
    S3["Amazon S3 (Private bucket)"]
    CW["Amazon CloudWatch (Metrics and logs)"]

    subgraph VPC["Custom VPC: vpc-image-classifier (10.0.0.0/16)"]
        subgraph PUB["subnet-public-1 (AZ a, 10.0.1.0/24, rtb-public)"]
            EC2["Amazon EC2 (ec2-image-classifier, FastAPI + Uvicorn + MobileNetV2 ONNX, SG: sg-ec2-api)"]
        end
        subgraph PRIV["db-subnet-group-private: subnet-private-1 (AZ a, 10.0.10.0/24) and subnet-private-2 (AZ b, 10.0.11.0/24, rtb-private)"]
            RDS["Amazon RDS PostgreSQL (db-image-classifier, DB: image_classifier, SG: sg-rds-postgres)"]
        end
    end

    C -->|"1. HTTP (TCP 8000)"| IGW
    IGW -->|"rtb-public: 0.0.0.0/0 -> IGW"| EC2
    EC2 -->|"2. Upload / download image (uploads/image_id/filename)"| S3
    EC2 -->|"3. Metadata and predictions (TCP 5432, local)"| RDS
    EC2 -.->|"4. Metrics / logs"| CW
    RDS -.->|"4. Metrics"| CW
```

### Main flow vs. quick test
- **Main flow (persisted in S3 + RDS):**
  1. `POST /images` receives an image (`multipart/form-data`), validates its MIME type and size (`MAX_UPLOAD_SIZE_MB`, default `10` MB), generates an `image_id` (UUID), uploads it to S3 at `uploads/{image_id}/{filename}`, and stores its metadata in the PostgreSQL `images` table.
  2. `POST /predict/{image_id}` looks up the record in `images`, downloads the image from S3, runs CPU inference with `MobileNetV2` (`onnxruntime`, `224x224` input), and saves the prediction (`label`, `confidence`, `class_index`) in the PostgreSQL `predictions` table.
- **Quick test (without S3 or database):**
  - `POST /predict-test` receives an image directly via `multipart/form-data` and returns the prediction immediately without using S3 or RDS—ideal for verifying that FastAPI and ONNX Runtime work on EC2.

---

## 2. AWS services and security summary

| Service | Resource / Suggested name | Role in the architecture | Security / Networking |
| :--- | :--- | :--- | :--- |
| **Amazon S3** | `p1-imagenes-clasificador-<your-id>` | Stores uploaded original images under `uploads/{image_id}/{filename}`. | *Block all public access* enabled. Accessed from EC2 via an IAM role. |
| **Amazon RDS** | `db-image-classifier` (PostgreSQL) | Stores the `images` and `predictions` tables in the `image_classifier` database. | **Public access: No**. Security Group `sg-rds-postgres` allows TCP `5432` only from `sg-ec2-api`. |
| **Amazon EC2** | `ec2-image-classifier` (Linux) | Runs FastAPI + Uvicorn on port `8000` and CPU ONNX inference. | In `subnet-public-1` of `vpc-image-classifier`, with a public IP and Security Group `sg-ec2-api` (ports `22` and `8000`). IAM role for S3. |
| **Custom VPC & Networking** | `vpc-image-classifier` (`10.0.0.0/16`), `subnet-public-1` (`10.0.1.0/24`), `subnet-private-1` (`10.0.10.0/24`), `subnet-private-2` (`10.0.11.0/24`), `igw-image-classifier`, `rtb-public`, `rtb-private`, `db-subnet-group-private`, `sg-ec2-api`, `sg-rds-postgres` | Isolate the database in private subnets with no internet route and expose only EC2 via the Internet Gateway (no NAT Gateway). | DNS hostnames/resolution enabled; `rtb-public` routes `0.0.0.0/0` to IGW; `rtb-private` has only the `local` route; internal EC2 → RDS communication. |
| **Amazon CloudWatch** | EC2/RDS metrics (and optional logs) | Monitors CPU, network, DB connections, and service health. | Automatic AWS metrics; app logs via `journalctl` (or CloudWatch Agent). |

---

## 3. Prerequisites (Region, IAM, and Key Pair)

### 3.1. Same region across all services
Select **the exact same AWS region** in the top-right corner (for example, `us-east-1` / *N. Virginia* in AWS Academy, or `eu-west-1`).
> **Watch out:** In `app/config.py`, `AWS_REGION` defaults to `eu-west-1` if unset. You must explicitly export `AWS_REGION` matching the actual region where you create your S3 bucket and EC2 instance.

### 3.2. IAM role for the EC2 instance (S3 access without hardcoded keys)
- **If you are on AWS Academy (Learner Lab):** when launching the EC2 instance, attach the existing **`LabInstanceProfile`** instance profile (it includes S3 permissions). That way `boto3` obtains temporary credentials automatically without storing `AWS_ACCESS_KEY_ID` or `AWS_SECRET_ACCESS_KEY` on the server.
- **If you are on a standard AWS account:** create an IAM role for the **EC2** service with permissions on your S3 bucket (`s3:PutObject` and `s3:GetObject` on `arn:aws:s3:::<YOUR_S3_BUCKET>/uploads/*`, or `AmazonS3FullAccess` in a lab environment) and attach it as the *IAM instance profile* when launching EC2.

### 3.3. SSH Key Pair
If you do not already have a `.pem` key in that region, create one in **EC2 → Network & Security → Key Pairs → Create key pair** (`RSA`, `.pem` format) and restrict its permissions locally:
```bash
chmod 400 your-key.pem
```

---

## 4. Step 1 — Create the bucket in Amazon S3

1. Open the **Amazon S3** console → **Create bucket**.
2. **AWS Region**: confirm it matches your chosen region.
3. **Bucket name**: enter a globally unique lowercase name, for example `p1-imagenes-clasificador-2026-<your-initials>`.
4. **Object Ownership**: leave *ACLs disabled (recommended)*.
5. **Block Public Access settings for this bucket**: keep **Block all public access** checked *(images are private; only the API reads and writes them)*.
6. Leave everything else at defaults and click **Create bucket**.
7. Save the exact bucket name for the `S3_BUCKET` environment variable.

---

## 5. Step 2 — Create the custom VPC, public/private subnets, Internet Gateway, and route tables

Instead of relying on the *Default VPC*, we build a dedicated custom VPC named **`vpc-image-classifier` (`10.0.0.0/16`)** with **1 public subnet** (for EC2) and **2 private subnets across 2 Availability Zones** (required by the RDS *DB Subnet Group* and also ideal for the `Clasificar` Lambda in Practice 3).

> **Key cost decision (no NAT Gateway):** We create **NO** *NAT Gateway* (~$32/month).
> - `ec2-image-classifier` sits in `subnet-public-1` with a public IPv4 address and reaches the internet (`apt`, `pip`, `S3`) directly through the **Internet Gateway (`igw-image-classifier`)**.
> - `db-image-classifier` (RDS) sits in the private subnets (`Public access: No`) and needs zero outbound internet access.
> - In Practice 3 (`EC2` mode), the `Clasificar` Lambda attaches to `subnet-private-1`/`subnet-private-2` and only calls EC2's private IP (`10.0.1.x:8000`) over the VPC `local` route (no `boto3` or internet calls).
> - *(Optional & free)* You may add an **S3 Gateway VPC Endpoint** on `rtb-public` so EC2 → S3 traffic stays on the AWS private backbone at $0 extra cost.

### 5.1. Target network layout

| Resource | Name | CIDR / Configuration | AZ / Association |
| :--- | :--- | :--- | :--- |
| **VPC** | `vpc-image-classifier` | `10.0.0.0/16` — **Enable DNS hostnames** and **Enable DNS resolution** checked | Chosen region |
| **Public subnet** | `subnet-public-1` | `10.0.1.0/24` (auto-assign public IPv4 enabled on EC2) | AZ `a` (e.g. `us-east-1a`) |
| **Private subnet 1** | `subnet-private-1` | `10.0.10.0/24` (no public IP, no internet route) | AZ `a` (e.g. `us-east-1a`) |
| **Private subnet 2** | `subnet-private-2` | `10.0.11.0/24` (required for RDS across 2 AZs) | AZ `b` (e.g. `us-east-1b`) |
| **Internet Gateway** | `igw-image-classifier` | Attached to `vpc-image-classifier` | VPC |
| **Public route table** | `rtb-public` | `10.0.0.0/16 → local` and `0.0.0.0/0 → igw-image-classifier` | Associated with `subnet-public-1` |
| **Private route table** | `rtb-private` | **Only** `10.0.0.0/16 → local` (no `0.0.0.0/0`, no NAT) | Associated with `subnet-private-1` and `subnet-private-2` |

### 5.2. Option A (recommended & fast): "VPC and more" wizard
1. Open the **VPC** console → **Your VPCs** → **Create VPC**.
2. Choose **VPC and more**.
3. **Name tag auto-generation**: `image-classifier` *(or rename resources afterwards to match the table above)*.
4. **IPv4 CIDR block**: `10.0.0.0/16`.
5. **Number of Availability Zones (AZs)**: **`2`**.
6. **Number of public subnets**: **`1`** *(to use `10.0.1.0/24`, `10.0.10.0/24`, and `10.0.11.0/24`, set them under *Customize subnets CIDR blocks*)*.
7. **Number of private subnets**: **`2`**.
8. **NAT gateways**: **`None`** *(important to avoid charges)*.
9. **VPC endpoints**: **`None`** *(or free **`S3 Gateway`** attached to the public route table)*.
10. **DNS options**: leave both **Enable DNS hostnames** and **Enable DNS resolution** checked *(required for RDS endpoint resolution)*.
11. Click **Create VPC** and verify in the preview that AWS creates the VPC, **Internet Gateway**, 3 subnets, and both route tables automatically.

### 5.3. Option B (manual step-by-step or verification)
1. **VPC:** **VPC → Your VPCs → Create VPC** → *VPC only*, name `vpc-image-classifier`, CIDR `10.0.0.0/16`. Then under **Actions → Edit VPC settings**, verify **Enable DNS hostnames** and **Enable DNS resolution** are both enabled.
2. **Subnets:** **VPC → Subnets → Create subnet** (select `vpc-image-classifier`):
   - `subnet-public-1` in AZ `a`, CIDR `10.0.1.0/24` *(under **Edit subnet settings**, you may enable *Enable auto-assign public IPv4 address*)*.
   - `subnet-private-1` in AZ `a`, CIDR `10.0.10.0/24`.
   - `subnet-private-2` in AZ `b`, CIDR `10.0.11.0/24`.
3. **Internet Gateway:** **VPC → Internet gateways → Create internet gateway** → `igw-image-classifier`. After creation, click **Actions → Attach to VPC** and choose `vpc-image-classifier`.
4. **Public route table (`rtb-public`):** **VPC → Route tables → Create route table** → `rtb-public` in `vpc-image-classifier`.
   - Under **Routes → Edit routes**: add destination `0.0.0.0/0` targeting *Internet Gateway* → `igw-image-classifier` and save.
   - Under **Subnet associations → Edit subnet associations**: associate **`subnet-public-1`**.
5. **Private route table (`rtb-private`):** **VPC → Route tables → Create route table** → `rtb-private` in `vpc-image-classifier`.
   - Under **Routes**: confirm **only** `10.0.0.0/16 → local` exists (no `0.0.0.0/0` route).
   - Under **Subnet associations → Edit subnet associations**: associate **`subnet-private-1`** and **`subnet-private-2`**.

---

## 6. Step 3 — Create the Security Groups, DB Subnet Group, and Amazon RDS PostgreSQL database

### 6.1. Create the EC2 Security Group (`sg-ec2-api`)
1. Go to **VPC** (or **EC2**) → **Security Groups** → **Create security group**.
2. **Security group name**: `sg-ec2-api`.
3. **Description**: `SSH access and FastAPI port 8000`.
4. **VPC**: select **`vpc-image-classifier`** *(do not use the Default VPC)*.
5. **Inbound rules**:
   - **SSH (TCP `22`)**: Source `My IP` *(recommended for SSH access)*.
   - **Custom TCP (port `8000`)**: Source `My IP` (for private testing) or `0.0.0.0/0` *(if you need access from other machines or for grading)*.
6. **Outbound rules**: leave `All traffic` (`0.0.0.0/0`).
7. Click **Create security group**.

### 6.2. Create the RDS Security Group (`sg-rds-postgres`)
1. Go to **Security Groups** → **Create security group**.
2. **Security group name**: `sg-rds-postgres`.
3. **Description**: `PostgreSQL 5432 access only from sg-ec2-api`.
4. **VPC**: **`vpc-image-classifier`** (the same VPC as `sg-ec2-api`).
5. **Inbound rules**:
   - **Type**: `PostgreSQL` (TCP port `5432`).
   - **Source**: choose **Custom** and select the **`sg-ec2-api`** Security Group *(do not open port `5432` to `0.0.0.0/0`)*.
6. Click **Create security group**.

### 6.3. Create the private DB Subnet Group for RDS (`db-subnet-group-private`)
1. Open the **Amazon RDS** console → **Subnet groups** → **Create DB subnet group**.
2. **Name**: `db-subnet-group-private`.
3. **Description**: `Private subnets across 2 AZs for RDS PostgreSQL`.
4. **VPC**: **`vpc-image-classifier`**.
5. **Add subnets**:
   - **Availability Zones**: select the two AZs of your private subnets (AZ `a` and AZ `b`).
   - **Subnets**: select **only** **`subnet-private-1`** (`10.0.10.0/24`) and **`subnet-private-2`** (`10.0.11.0/24`).
6. Click **Create**.

### 6.4. Create the Amazon RDS PostgreSQL instance
1. Open the **Amazon RDS** console → **Databases** → **Create database**.
2. **Creation method**: **Standard create**.
3. **Engine options**: **PostgreSQL** (version 15 or 16 recommended).
4. **Templates**: **Free tier** *(or **Sandbox** / **Dev/Test** if Free tier is not available on your account)*.
5. **Settings**:
   - **DB instance identifier**: `db-image-classifier`.
   - **Master username**: `postgres`.
   - **Credentials management**: **Self managed** → enter and record a strong **Master password** (avoid special URL characters if using a raw `DATABASE_URL`, or use the separate `POSTGRES_*` variables).
6. **Instance configuration**: `db.t3.micro` or `db.t4g.micro`.
7. **Connectivity**:
   - **Compute resource**: *Don't connect to an EC2 compute resource* (we wire it explicitly via Security Groups).
   - **Virtual private cloud (VPC)**: **`vpc-image-classifier`**.
   - **DB subnet group**: **`db-subnet-group-private`**.
   - **Public access**: **No**.
   - **VPC security group (firewall)**: **Choose existing** → select **`sg-rds-postgres`** (remove `default`).
8. **Additional configuration** *(expand this section — very important)*:
   - **Initial database name**: **`image_classifier`** *(if left blank, RDS will not create the database and you will have to create it manually with `CREATE DATABASE image_classifier;`)*.
9. Click **Create database** (it takes about 5–10 minutes to reach *Available*).
10. Once *Available*, open `db-image-classifier` → **Connectivity & security** and copy the **Endpoint** (e.g. `db-image-classifier.xxxxxxxxxxxx.us-east-1.rds.amazonaws.com`).

---

## 7. Step 4 — Launch the Amazon EC2 instance

1. Open the **Amazon EC2** console → **Instances** → **Launch instances**.
2. **Name**: `ec2-image-classifier`.
3. **Application and OS Images (AMI)**: **Ubuntu** → **Ubuntu Server 24.04 LTS** (or `22.04 LTS`), **`64-bit (x86)`** architecture. *(If you prefer Amazon Linux 2023, note that the SSH user is `ec2-user` and the package manager is `dnf` instead of `apt`.)*
4. **Instance type**:
   - **Recommended:** **`t3.small`** (2 vCPU, 2 GiB RAM) so installing `onnxruntime`/`numpy` and running inference will not hit memory limits.
   - If your account only allows **`t3.micro`** or **`t2.micro`** (1 GiB RAM), it still works—just create the **2 GB swap file** shown in Step 5.
5. **Key pair (login)**: select your `.pem` key.
6. **Network settings → Edit**:
   - **VPC**: **`vpc-image-classifier`**.
   - **Subnet**: **`subnet-public-1`** (`10.0.1.0/24`).
   - **Auto-assign public IP**: **Enable**.
   - **Firewall (security groups)**: **Select existing security group** → **`sg-ec2-api`**.
7. **Configure storage**: **`20` GiB `gp3`** (the default 8 GiB can get tight after installing Python dependencies and the ONNX model).
8. **Advanced details → IAM instance profile**:
   - Select **`LabInstanceProfile`** (AWS Academy) or your IAM role with S3 access.
9. Click **Launch instance**.
10. Once in *Running* state, record:
    - **Public IPv4 address** (`<EC2_PUBLIC_IP>`) — for SSH and external API/Swagger testing.
    - **Private IPv4 address** (`<EC2_PRIVATE_IP>`, inside `10.0.1.0/24`) — useful for internal networking and required later if connecting Practice 3 in `EC2` mode.

---

## 8. Step 5 — Connect to EC2, upload the material, and initialize PostgreSQL

### 8.1. Upload the code to the EC2 instance from your local terminal
From the repository root on your machine, copy the material folder to EC2:

```bash
scp -i /path/to/your-key.pem -r \
  "Lab-1/aws-image-classifier-material/aws-image-classifier-material" \
  ubuntu@<EC2_PUBLIC_IP>:~/aws-image-classifier-material
```

### 8.2. Connect over SSH and install system dependencies
```bash
ssh -i /path/to/your-key.pem ubuntu@<EC2_PUBLIC_IP>
```

On the EC2 instance:
```bash
sudo apt update && sudo apt install -y python3-venv python3-pip postgresql-client
```

*(Optional — **only if using `t3.micro` or `t2.micro`** with 1 GiB RAM)*: add 2 GB of swap to avoid out-of-memory errors during `pip install` or loading `onnxruntime`:
```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

### 8.3. Initialize the tables in Amazon RDS PostgreSQL
Make sure `db-image-classifier` is already **Available** in RDS, then run `init-db.sql` from the EC2 instance (which has access to port `5432` via `sg-ec2-api` → `sg-rds-postgres`):

```bash
psql "host=<RDS_ENDPOINT> port=5432 dbname=image_classifier user=postgres sslmode=require" \
  -f ~/aws-image-classifier-material/init-db.sql
```

Enter the RDS master password when prompted. Verify that both tables (`images` and `predictions`) were created:

```bash
psql "host=<RDS_ENDPOINT> port=5432 dbname=image_classifier user=postgres sslmode=require" -c "\dt"
```

---

## 9. Step 6 — Set up Python, environment variables, and start the API

### 9.1. Create the virtual environment and install dependencies
```bash
cd ~/aws-image-classifier-material/image-classifier-api
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 9.2. Quick foreground run (to validate configuration)
Export the environment variables in your current shell.
> **PostgreSQL connection note:** `app/config.py` supports both `DATABASE_URL` and separate `POSTGRES_*` variables. Using the separate `POSTGRES_*` variables is safer if your password contains special characters (`@`, `/`, `:`, `#`), because `config.py` automatically URL-encodes it via `quote_plus`.

```bash
export S3_BUCKET="p1-imagenes-clasificador-2026-<your-initials>"
export AWS_REGION="<YOUR_AWS_REGION>"       # e.g. us-east-1 (code default is eu-west-1)
export POSTGRES_HOST="<RDS_ENDPOINT>"
export POSTGRES_PORT="5432"
export POSTGRES_DB="image_classifier"
export POSTGRES_USER="postgres"
export POSTGRES_PASSWORD="<YOUR_RDS_PASSWORD>"
export PORT="8000"
export MAX_UPLOAD_SIZE_MB="10"
export CREATE_TABLES_ON_STARTUP="false"
```

Start the API **from inside `image-classifier-api/`** (required so Python resolves `app.main:app` and the relative paths `model/mobilenetv2.onnx` and `model/labels.txt`):
```bash
cd ~/aws-image-classifier-material/image-classifier-api
chmod +x run.sh
./run.sh
```

You will see `Uvicorn running on http://0.0.0.0:8000`. Once you confirm in Step 7 that it responds properly, press `Ctrl+C` and configure it as a `systemd` service so it stays running after closing SSH.

### 9.3. Keep the API running in the background with `systemd` (recommended)
1. Create the protected environment file:
   ```bash
   sudo tee /etc/image-classifier.env > /dev/null <<'EOF'
   S3_BUCKET=p1-imagenes-clasificador-2026-<your-initials>
   AWS_REGION=<YOUR_AWS_REGION>
   POSTGRES_HOST=<RDS_ENDPOINT>
   POSTGRES_PORT=5432
   POSTGRES_DB=image_classifier
   POSTGRES_USER=postgres
   POSTGRES_PASSWORD=<YOUR_RDS_PASSWORD>
   PORT=8000
   MAX_UPLOAD_SIZE_MB=10
   CREATE_TABLES_ON_STARTUP=false
   EOF
   sudo chmod 600 /etc/image-classifier.env
   ```

2. Create the `/etc/systemd/system/image-classifier.service` unit file:
   ```bash
   sudo tee /etc/systemd/system/image-classifier.service > /dev/null <<'EOF'
   [Unit]
   Description=FastAPI Image Classifier API (Practice 1)
   After=network-online.target
   Wants=network-online.target

   [Service]
   Type=simple
   User=ubuntu
   WorkingDirectory=/home/ubuntu/aws-image-classifier-material/image-classifier-api
   EnvironmentFile=/etc/image-classifier.env
   ExecStart=/home/ubuntu/aws-image-classifier-material/image-classifier-api/.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
   Restart=always
   RestartSec=5

   [Install]
   WantedBy=multi-user.target
   EOF
   ```

3. Enable and start the service:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now image-classifier
   sudo systemctl status image-classifier --no-pager
   ```

---

## 10. Step 7 — Verify all minimum endpoints and Swagger UI

You can run these commands from your local machine against `<EC2_PUBLIC_IP>` (replace `imagen.jpg` with a real JPEG/PNG image).

### 10.1. Interactive Swagger / OpenAPI documentation
Open in your browser:
- Swagger UI: `http://<EC2_PUBLIC_IP>:8000/docs`
- OpenAPI specification: `http://<EC2_PUBLIC_IP>:8000/openapi.json` *(also provided in `swagger/openapi.yaml`)*

### 10.2. Testing every minimum endpoint
1. **`GET /health` — API status and RDS/S3 connectivity:**
   ```bash
   curl -i "http://<EC2_PUBLIC_IP>:8000/health"
   ```
   Expected: `HTTP/1.1 200 OK` with `{"status":"ok","database":"ok","s3_bucket_configured":true}`.

2. **`POST /predict-test` — Direct inference without S3 or PostgreSQL:**
   ```bash
   curl -i -X POST "http://<EC2_PUBLIC_IP>:8000/predict-test" \
     -F "file=@imagen.jpg;type=image/jpeg"
   ```
   Expected: `HTTP/1.1 200 OK` with `filename`, `content_type`, `label`, `confidence`, and `class_index`.

3. **`POST /images` — Upload to S3 and record metadata in RDS:**
   ```bash
   curl -i -X POST "http://<EC2_PUBLIC_IP>:8000/images" \
     -F "file=@imagen.jpg;type=image/jpeg"
   ```
   Expected: `HTTP/1.1 201 Created` with the image JSON (`id`, `filename`, `content_type`, `s3_bucket`, `s3_key`, `upload_date`). **Copy the `id` field (`<IMAGE_ID>`).**

4. **`GET /images/{image_id}` — Query image metadata:**
   ```bash
   curl -i "http://<EC2_PUBLIC_IP>:8000/images/<IMAGE_ID>"
   ```

5. **`POST /predict/{image_id}` — Download from S3, run ONNX inference, and save to RDS:**
   ```bash
   curl -i -X POST "http://<EC2_PUBLIC_IP>:8000/predict/<IMAGE_ID>"
   ```
   Expected: `HTTP/1.1 201 Created` with `id` (`<PREDICTION_ID>`), `image_id`, `label`, `confidence`, `class_index`, `created_at`.

6. **`GET /predictions` and `GET /predictions/{prediction_id}` — List and query predictions:**
   ```bash
   curl -i "http://<EC2_PUBLIC_IP>:8000/predictions?limit=10"
   curl -i "http://<EC2_PUBLIC_IP>:8000/predictions/<PREDICTION_ID>"
   ```

### 10.3. Verify actual persistence in S3 and PostgreSQL
- **In Amazon S3:** open your bucket in the AWS Console and browse to `uploads/<IMAGE_ID>/` to verify the uploaded file is stored there.
- **In RDS PostgreSQL (from EC2):**
  ```bash
  psql "host=<RDS_ENDPOINT> port=5432 dbname=image_classifier user=postgres sslmode=require" \
    -c "SELECT id, filename, s3_key, upload_date FROM images;" \
    -c "SELECT id, image_id, label, confidence, created_at FROM predictions;"
  ```

---

## 11. Step 8 — Monitoring and logs in Amazon CloudWatch

1. **Metrics in CloudWatch / AWS Console:**
   - Open **Amazon CloudWatch → Metrics → All metrics** (or each service's **Monitoring** tab):
     - **EC2 (`ec2-image-classifier`):** check `CPUUtilization`, `NetworkIn`, `NetworkOut`, and *Status checks* after running several predictions.
     - **RDS (`db-image-classifier`):** check `DatabaseConnections`, `CPUUtilization`, and `FreeableMemory`.
2. **Application logs on EC2 (`systemd` / Uvicorn):**
   ```bash
   sudo journalctl -u image-classifier -n 50 --no-pager
   ```
   *(Optional)* To ship these console logs to **CloudWatch Logs** as well, install `amazon-cloudwatch-agent` on the EC2 instance or redirect service output to `/var/log/image-classifier.log`.

---

## 12. Step 9 — Evidence checklist for the PDF report and troubleshooting

### Deliverable checklist (per `practica_1.pdf`)
- [ ] Group members and AWS account used *(without exposing credentials or keys)*.
- [ ] AWS architecture diagram showing EC2, S3, RDS, **custom VPC (`vpc-image-classifier`, `10.0.0.0/16`), public subnet (`subnet-public-1`), private subnets (`subnet-private-1/2`), Internet Gateway (`igw-image-classifier`), route tables (`rtb-public`, `rtb-private`)**, and Security Groups (`sg-ec2-api`, `sg-rds-postgres`).
- [ ] Summary of EC2, S3, and RDS configuration (instance type, region, IAM role, ports, `image_classifier` database).
- [ ] API URL (`http://<EC2_PUBLIC_IP>:8000`) and Swagger/OpenAPI URL (`/docs`).
- [ ] Screenshots / outputs of: `GET /health`, `POST /predict-test`, `POST /images`, `POST /predict/{image_id}`, `GET /predictions`, and PostgreSQL `SELECT` queries + S3 object listing.
- [ ] CloudWatch monitoring screenshots (EC2 and RDS) and API logs (`journalctl`).
- [ ] Conclusions: issues encountered, decisions made, and estimated costs.
- [ ] **Security:** confirm that no RDS passwords, `.pem` files, or temporary/permanent AWS credentials appear in any screenshot.

### Troubleshooting common issues

| Symptom | Most likely cause | Solution |
| :--- | :--- | :--- |
| EC2 has no internet (`apt`/`pip` hang), SSH fails, or S3 is unreachable | Launched in a private subnet, missing `0.0.0.0/0 → igw-image-classifier` route in `rtb-public`, or missing public IP | Confirm EC2 is in `subnet-public-1` with a public IP, `igw-image-classifier` is attached to `vpc-image-classifier`, and `rtb-public` is associated with `subnet-public-1`. |
| RDS endpoint fails to resolve from EC2 (`could not translate host name`) | **Enable DNS hostnames** or **Enable DNS resolution** is disabled on `vpc-image-classifier` | Under **VPC → Your VPCs → Actions → Edit VPC settings**, enable both flags and save. |
| `GET /health` returns `{"status":"degraded","database":"error",...}` | `sg-rds-postgres` does not allow TCP `5432` from `sg-ec2-api`, `POSTGRES_*` / `DATABASE_URL` is wrong, or RDS is still creating | Wait until RDS is *Available*, verify the `5432` rule from `sg-ec2-api`, and test connectivity with `psql`. |
| `GET /health` returns `"s3_bucket_configured": false` | The `S3_BUCKET` environment variable is missing in the process running Uvicorn | Set `S3_BUCKET` in your shell or `/etc/image-classifier.env` and restart `image-classifier`. |
| `POST /images` or `POST /predict/{image_id}` returns `HTTP 502` (`Error accediendo a AWS/S3`) | EC2 has no IAM role attached (`LabInstanceProfile`), `AWS_REGION` does not match the bucket, or `S3_BUCKET` does not exist | Attach the instance profile under **EC2 → Actions → Security → Modify IAM role**, and verify `AWS_REGION` and the exact bucket name. |
| `POST /images` or `/predict-test` returns `HTTP 400` | The file is empty, exceeds `MAX_UPLOAD_SIZE_MB` (`10` MB), lacks `Content-Type: image/*`, or is not a valid image | Send a valid JPEG/PNG image and include `;type=image/jpeg` or `;type=image/png` in `curl -F`. |
| `POST /images` returns `HTTP 500` (`Error guardando metadatos en PostgreSQL`) | `init-db.sql` was not executed against `image_classifier` | Run `psql ... -f ~/aws-image-classifier-material/init-db.sql` (or set `CREATE_TABLES_ON_STARTUP=true` for the first run only). |
| `http://<EC2_PUBLIC_IP>:8000` is unreachable from your PC | `sg-ec2-api` does not allow port `8000` from your IP, you used `https://` instead of `http://`, or Uvicorn is not listening on `0.0.0.0:8000` | Use `http://` (not `https://`), allow TCP `8000` in `sg-ec2-api`, and check `sudo systemctl status image-classifier`. |
| `pip install` or inference hangs / exits with `Killed` | Out of RAM on `t3.micro` / `t2.micro` (1 GiB) | Use `t3.small` or add the 2 GB swap file shown in Step 5. |

---

## 13. Step 10 — Resource management after grading (and link to Practice 3)

> **Course rule:** Keep all infrastructure running until Practice 1 is graded. Once evaluated, **stop** resources to avoid unnecessary charges, **without deleting** those needed for Practice 3:

1. **Stop (do not delete):**
   - **Amazon EC2:** under **Instances**, select `ec2-image-classifier` → **Instance state → Stop instance** *(keeps the disk, code, and configuration; note the public IP may change when started again)*.
   - **Amazon RDS:** under **Databases**, select `db-image-classifier` → **Actions → Stop** *(note that AWS automatically restarts stopped RDS instances after 7 days)*.
   - **Amazon S3:** you can keep the bucket (test images use only a few KB/MB) or empty it if you no longer need the images.
   - **Custom VPC (`vpc-image-classifier`):** the VPC, subnets, route tables, and Internet Gateway incur **no hourly charges**; keep them until Practice 3 is finished. After both labs are graded, delete in order: EC2 and RDS → `db-subnet-group-private` → Security Groups (`sg-rds-postgres`, `sg-ec2-api`, `sg-lambda-clasificar`) → detach & delete `igw-image-classifier` → subnets & `vpc-image-classifier`.
2. **What must be running if you use `EC2` mode in Practice 3:**
   - Both `ec2-image-classifier` and `db-image-classifier` running inside **`vpc-image-classifier`**.
   - Attach the `Clasificar` Lambda to **`vpc-image-classifier`** using **`subnet-private-1` and `subnet-private-2`** *(no NAT Gateway required, as it only calls EC2's private IP)*.
   - The `image-classifier` service listening on `0.0.0.0:8000`.
   - In `sg-ec2-api`, a **Custom TCP `8000`** inbound rule whose Source is the `Clasificar` Lambda's Security Group (`sg-lambda-clasificar`).
   - In the `Clasificar` Lambda, `API_BASE_URL = http://<EC2_PRIVATE_IP>:8000` (in the `10.0.1.x` range) and at least one `<IMAGE_ID>` already registered via `POST /images`.
