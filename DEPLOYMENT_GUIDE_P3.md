# Step-by-Step Guide — Practice 3: Asynchronous Image Classification (AWS)

This guide details all the steps you need to perform in the **AWS Console** to deploy, verify, and document Practice 3 using the packages already extracted in `Material_P3_Lambdas/paquetes/`.

> **Important:** Do not modify the code or the ZIP files in `Material_P3_Lambdas/paquetes/`. The full workflow has already been verified locally with `test_local_pipeline.py`.

---

## 1. Architecture and data flow

```mermaid
flowchart LR
    C["Client (curl / Postman)"] -->|"1. POST /clasificaciones (synchronous)"| APIGW["Amazon API Gateway (REST API)"]
    APIGW -->|"2. Lambda Proxy"| R["Lambda: Recibir"]
    R -->|"3. HTTP 202 + task_id / HTTP 400"| C
    R -->|"4. SendMessage (asynchronous)"| SQS["Amazon SQS (Standard queue)"]
    SQS -->|"5. Event Source Mapping"| P["Lambda: Procesar"]
    P -->|"6. Invoke RequestResponse (synchronous)"| CL["Lambda: Clasificar"]
    CL -->|"7a. POST /predict/{image_id} (VPC)"| EC2["EC2 Practice 1 API"]
    CL -.->|"7b. SIMULADO mode"| SIM["Label: gato"]
    P -->|"8. Publish event (asynchronous Pub/Sub)"| SNS["Amazon SNS (Standard topic)"]
    SNS -->|"9. Notification"| SUB["Subscribers (Email / optional SQS)"]
    R -.-> CW["Amazon CloudWatch Logs"]
    P -.-> CW
    CL -.-> CW
```

### Traceability via `task_id`
- When accepting a valid request, `Recibir` sends a message to SQS and uses the `MessageId` returned by SQS as the `task_id` (in the HTTP `202` response body and in its JSON log `{"evento": "aceptada", "task_id": ...}`).
- When `Procesar` receives the message from SQS, it reads `mensaje["messageId"]` —which matches the exact `task_id` returned to the client— and propagates it to both `Clasificar` and the final message published to SNS (`sns_message_id` + `task_id`).

---

## 2. Communication patterns used

This section will help you directly when writing the report (grading criterion: *"Ability to identify and explain the communication patterns used"*):

| Segment | Services | Communication type | Explanation |
| :--- | :--- | :--- | :--- |
| Client → API Gateway → `Recibir` | API Gateway + Lambda | **Synchronous (HTTP/REST Request-Response)** | The client briefly waits for the API to validate the JSON (`image_id`), enqueue the task, and immediately return `202 Accepted` with `task_id` (or `400 Bad Request` if invalid). |
| `Recibir` → SQS → `Procesar` | Amazon SQS + Lambda | **Asynchronous queue-based (Point-to-point)** | Decouples request ingestion from processing. `Recibir` enqueues the message and exits without waiting for inference; SQS delivers the message to `Procesar` via an *Event Source Mapping*. |
| `Procesar` → `Clasificar` | AWS Lambda | **Synchronous (Direct function-to-function invocation)** | `Procesar` invokes `Clasificar` using `lambda.invoke(..., InvocationType="RequestResponse")` and waits to receive the JSON with the prediction (`modo` and `resultado` or `error`). |
| `Clasificar` → EC2 (when not `SIMULADO`) | Lambda (in VPC) → EC2 | **Synchronous (Internal HTTP on private network)** | `Clasificar` sends an HTTP `POST {API_BASE_URL}/predict/{image_id}` request with a 15-second timeout to the private Practice 1 API. |
| `Procesar` → SNS → Subscribers | Amazon SNS | **Asynchronous event-driven (Publish-Subscribe)** | When classification finishes without error, `Procesar` publishes a JSON event to the SNS topic. All subscribers to the topic receive the result in a decoupled manner. |

---

## 3. Prerequisites (Region, IAM, and Mode)

### 3.1. Same region across all services
Select **the exact same AWS region** in the top-right corner (for example, `us-east-1` / *N. Virginia*, or the region where your Practice 1 EC2 instance is already running). **If you use EC2 mode, everything must be deployed in the same region as the EC2 instance.**

### 3.2. IAM Role for the Lambda functions
- **If you are on AWS Academy (Learner Lab):** use the existing **`LabRole`** role for all three Lambda functions. It already includes the required permissions for Lambda, SQS, SNS, CloudWatch Logs, and VPC.
- **If you are on a standard AWS account:** create or assign IAM roles with these minimum permissions:
  - **`Recibir`**: `AWSLambdaBasicExecutionRole` + `sqs:SendMessage` on the SQS queue.
  - **`Procesar`**: `AWSLambdaBasicExecutionRole` + `AWSLambdaSQSQueueExecutionRole` (`sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes` permissions) + `lambda:InvokeFunction` on `Clasificar` + `sns:Publish` on the SNS topic.
  - **`Clasificar`**: `AWSLambdaBasicExecutionRole` (and add `AWSLambdaVPCAccessExecutionRole` if you are going to use EC2 mode inside a VPC).

### 3.3. Choose the classification mode
- **`EC2` mode (recommended if your Practice 1 API is available):** in the `API_BASE_URL` environment variable of `Clasificar`, set the private URL `http://<EC2_PRIVATE_IP>:<PORT>` (without `/predict`). You will need `Clasificar` to be in the same VPC as the EC2 instance and use an `image_id` already registered in that API.
- **`SIMULADO` mode:** in `API_BASE_URL`, enter `SIMULADO` exactly. It always returns `{"etiqueta": "gato"}`. All other services (API Gateway, Recibir, SQS, Procesar, SNS, CloudWatch) run 100% live on AWS.

---

## 4. Step 1 — Create the standard queue in Amazon SQS

1. Open the **Amazon SQS** console → **Create queue**.
2. **Type**: **Standard**. *(Mandatory per `LEEME.txt`; do not use FIFO).*
3. **Name**: `cola-clasificaciones`.
4. Under **Configuration**:
   - **Visibility timeout**: **`60` seconds** (1 minute).
   > **Why 60 seconds?** AWS requires the queue's *Visibility timeout* to be greater than or equal to the *Timeout* of the `Procesar` Lambda (which we will set to 40 seconds) to avoid duplicates or errors when creating the trigger.
5. Leave the remaining settings at their defaults and click **Create queue**.
6. In the newly created queue's details, copy and save:
   - **URL** (e.g. `https://sqs.us-east-1.amazonaws.com/123456789012/cola-clasificaciones`).
   - **ARN** (e.g. `arn:aws:sqs:us-east-1:123456789012:cola-clasificaciones`).

---

## 5. Step 2 — Create the standard topic in Amazon SNS

1. Open the **Amazon SNS** console → **Topics** → **Create topic**.
2. **Type**: **Standard**. *(Mandatory per `LEEME.txt`; do not use FIFO).*
3. **Name**: `tema-resultados-clasificacion`.
4. Click **Create topic**.
5. Copy and save the topic's **ARN** (e.g. `arn:aws:sns:us-east-1:123456789012:tema-resultados-clasificacion`).
6. *(Optional, but very useful for evidence)* Add a subscription to the topic:
   - Click **Create subscription**.
   - **Protocol**: **Email** (enter your email address) or **Amazon SQS** (creating an auxiliary output queue to inspect messages in the console).
   - If you choose **Email**, open the AWS email and click **Confirm subscription**; this way you will receive the published JSON in your inbox for each classification.

---

## 6. Step 3 — Create and configure the 3 functions in AWS Lambda

Open the **AWS Lambda** console → **Functions**. It is recommended to create them in reverse call order (`Clasificar` → `Procesar` → `Recibir`) so that the names and resources are already available.

> **For all 3 functions:**
> - **Runtime**: **`Python 3.12`**
> - **Architecture**: `x86_64`
> - **Execution role**: `LabRole` (or the appropriate IAM role)
> - **Handler**: confirm under **Code → Runtime settings** that it is exactly `lambda_function.lambda_handler` (this is the default in AWS Lambda).

### 6.1. Function 1: `Clasificar`
1. Click **Create function** → **Author from scratch**.
2. **Function name**: **`Clasificar`** *(if you use a different name, remember to set `CLASSIFIER_FUNCTION` in `Procesar`)*.
3. **Runtime**: `Python 3.12`, **Role**: `LabRole` → **Create function**.
4. In the **Code** tab → **Upload from** → **.zip file** → upload `Material_P3_Lambdas/paquetes/Clasificar.zip`.
5. Under **Configuration → General configuration → Edit**:
   - **Timeout**: **`25` sec** *(the HTTP request to EC2 has an internal timeout of 15 s; the default 3 s would not be enough in EC2 mode)*.
6. Under **Configuration → Environment variables → Edit → Add environment variable**:
   - Key: **`API_BASE_URL`**
   - Value:
     - EC2 mode: `http://<EC2_PRIVATE_IP>:<PORT>` (for example `http://10.0.1.45:8000`, **with protocol and port, WITHOUT `/predict` and WITHOUT a trailing slash**).
     - Simulated mode: `SIMULADO`.
7. **VPC and dedicated Security Group configuration (ONLY if using EC2 mode; if using `SIMULADO`, skip this step):**
   - **IMPORTANT:** Attach **only** the `Clasificar` function to the VPC (never `Recibir` or `Procesar`, since `Recibir` and `Procesar` need access to the SQS/Lambda/SNS endpoints and `Clasificar` does not use `boto3`).
   - **7.1. Create a dedicated Security Group `sg-lambda-clasificar` (do NOT reuse Lab 1 Security Groups):**
     1. Open **VPC → Security Groups → Create security group**.
     2. **Security group name**: **`sg-lambda-clasificar`**.
     3. **Description**: `HTTP egress from Lambda Clasificar to EC2 API`.
     4. **VPC**: select **`vpc-image-classifier`** (the same VPC from Practice 1).
     5. **Inbound rules**: leave **empty** *(Lambda does not accept direct inbound TCP connections)*.
     6. **Outbound rules**: leave default `All traffic` (`0.0.0.0/0`), or restrict strictly to **Custom TCP `8000`** targeting **`sg-ec2-api`**.
     7. Click **Create security group**.
     > **Why NOT reuse `sg-ec2-api` or `sg-rds-postgres`?** Assigning `sg-ec2-api` to `Clasificar` would automatically grant the Lambda network access to **RDS port `5432`** (because `sg-rds-postgres` trusts `sg-ec2-api`), violating least privilege. Reusing `sg-rds-postgres` would mix compute and database layers. A dedicated SG preserves strict 3-tier isolation: `sg-lambda-clasificar` — *(TCP `8000` only)* → `sg-ec2-api` — *(TCP `5432` only)* → `sg-rds-postgres`.
   - **7.2. Attach `Clasificar` to the VPC:**
     - In `Clasificar` → **Configuration → VPC → Edit**:
       - **VPC**: select **`vpc-image-classifier`** (the same VPC hosting your Practice 1 EC2 and RDS).
       - **Subnets**: select the private subnets **`subnet-private-1`** and **`subnet-private-2`** *(no NAT Gateway is needed because `Clasificar` only reaches EC2's private IP over the `local` route)*.
       - **Security groups**: select **`sg-lambda-clasificar`**.
   - **7.3. Allow traffic in `sg-ec2-api`:**
     - Go to **EC2 → Security Groups** → select **`sg-ec2-api`** → **Inbound rules** → **Edit inbound rules**:
       - Add a **Custom TCP** rule on port **`8000`** (or your API port) whose **Source** is **`sg-lambda-clasificar`**.
   - Verify on your EC2 instance that the Practice 1 API is running, listening on `0.0.0.0:<PORT>` (not just `127.0.0.1`), and has at least one registered image whose `image_id` you know.

### 6.2. Function 2: `Procesar`
1. **Create function** → **Author from scratch**.
2. **Function name**: `Procesar`, **Runtime**: `Python 3.12`, **Role**: `LabRole` → **Create function**.
3. **Code → Upload from → .zip file** → upload `Material_P3_Lambdas/paquetes/Procesar.zip`.
4. **Configuration → General configuration → Edit**:
   - **Timeout**: **`40` sec** *(must be greater than the 25 s of `Clasificar` and less than or equal to the 60 s SQS Visibility Timeout)*.
5. **Configuration → Environment variables → Edit**:
   - Key: **`TOPIC_ARN`** → Value: the ARN of the SNS topic (`arn:aws:sns:...:tema-resultados-clasificacion`).
   - *(Only if you did not name the previous function `Clasificar`)* Key: **`CLASSIFIER_FUNCTION`** → Value: name or ARN of your classifier function.
6. Do **NOT** connect it to any VPC (leave VPC as None).
7. **Add the SQS trigger:**
   - In the top view of `Procesar` (**Function overview**), click **+ Add trigger**.
   - **Select a source**: **SQS**.
   - **SQS queue**: select `cola-clasificaciones`.
   - **Activate trigger**: checked.
   - **Batch size**: `1` (recommended to inspect each task cleanly) or `10` (default).
   - Click **Add**.

### 6.3. Function 3: `Recibir`
1. **Create function** → **Author from scratch**.
2. **Function name**: `Recibir`, **Runtime**: `Python 3.12`, **Role**: `LabRole` → **Create function**.
3. **Code → Upload from → .zip file** → upload `Material_P3_Lambdas/paquetes/Recibir.zip`.
4. **Configuration → General configuration → Edit**:
   - **Timeout**: **`10` sec**.
5. **Configuration → Environment variables → Edit**:
   - Key: **`QUEUE_URL`** → Value: the URL of the SQS queue (`https://sqs..../cola-clasificaciones`).
6. Do **NOT** connect it to any VPC (leave VPC as None).

---

## 7. Step 4 — Deploy the REST API in Amazon API Gateway

1. Open the **Amazon API Gateway** console → **Create API**.
2. Find **REST API** (the classic REST API option, **NOT** *HTTP API* or *REST API Private*) → click **Build**.
3. **API name**: `api-clasificaciones`, **API endpoint type**: `Regional` → **Create API**.
4. **Create the `/clasificaciones` resource:**
   - With `/` selected under **Resources**, click **Create resource**.
   - **Resource name**: `clasificaciones` (the path will be `/clasificaciones`) → **Create resource**.
5. **Create the `POST` method:**
   - With `/clasificaciones` selected, click **Create method**.
   - **Method type**: `POST`.
   - **Integration type**: **Lambda function**.
   - **Lambda proxy integration**: **ENABLE THIS CHECKBOX** *(mandatory: `Recibir.py` reads `event["body"]` and `event["isBase64Encoded"]`, which come from proxy integration)*.
   - **Lambda function**: select `Recibir` (in your region).
   - Click **Create method**.
6. **Deploy the API:**
   - Click the **Deploy API** button.
   - **Stage**: `*New stage*`, **Stage name**: `prod`.
   - Click **Deploy**.
7. On the **Stage details** screen, copy the **Invoke URL** (e.g. `https://xyz123.execute-api.us-east-1.amazonaws.com/prod`).
   - Your full endpoint will be `<INVOKE_URL>/clasificaciones`.

---

## 8. Step 5 — Run the two minimum tests

You can use the automated script included in the workspace or run `curl` directly from your terminal.

### Option A: Use the `probar_api.sh` script (recommended)
Replace `<INVOKE_URL>` and `<IMAGE_ID>` (in `SIMULADO` mode any ID such as `img_01` or `1` works; in `EC2` mode use an actual `image_id` registered in your API):

```bash
./probar_api.sh "https://YOUR_API_ID.execute-api.YOUR_REGION.amazonaws.com/prod" "1"
```

The script runs both tests, checks the `202` and `400` status codes, and prints the exact `task_id` to look up in CloudWatch.

### Option B: Manual `curl` commands
**Test 1 — Valid request (expected: HTTP `202` + `task_id`):**
```bash
curl -i -X POST "https://YOUR_API_ID.execute-api.YOUR_REGION.amazonaws.com/prod/clasificaciones" \
  -H "Content-Type: application/json" \
  -d '{"image_id": "1"}'
```

**Test 2 — Request without `image_id` (expected: HTTP `400` and not processed):**
```bash
curl -i -X POST "https://YOUR_API_ID.execute-api.YOUR_REGION.amazonaws.com/prod/clasificaciones" \
  -H "Content-Type: application/json" \
  -d '{}'
```

> Take a screenshot of the terminal showing both requests and their response status codes (`HTTP/1.1 202 Accepted` or `HTTP/2 202` with `{"task_id": "..."}`, and `HTTP/2 400` with `{"error": "Se requiere un image_id válido."}`).

---

## 9. Step 6 — Verify traceability in Amazon CloudWatch Logs

1. Open the **Amazon CloudWatch** console.
2. Under **Logs → Log groups**, you will see the three log groups automatically created after the first execution:
   - `/aws/lambda/Recibir`
   - `/aws/lambda/Procesar`
   - `/aws/lambda/Clasificar`

### 9.1. View full task traceability on a single screen (Logs Insights)
This is the cleanest way to demonstrate traceability in the report:
1. Go to **CloudWatch → Logs → Logs Insights**.
2. In **Select log group(s)**, select **all 3 log groups at once**:
   - `/aws/lambda/Recibir`
   - `/aws/lambda/Procesar`
   - `/aws/lambda/Clasificar`
3. Set the time range (e.g. *Last 15 minutes*).
4. Paste this query, replacing `<TASK_ID>` with the UUID returned in Test 1, and click **Run query**:

```sql
fields @timestamp, @logStream, @message
| filter @message like "<TASK_ID>"
| sort @timestamp asc
```

You will see, in exact chronological order, the four JSON log entries linked by the same `task_id`:
1. `{"evento": "aceptada", "task_id": "...", "image_id": "..."}` *(from `Recibir`)*
2. `{"evento": "procesando", "task_id": "...", "image_id": "..."}` *(from `Procesar`)*
3. `{"evento": "clasificando", "task_id": "...", "image_id": "...", "modo": "..."}` *(from `Clasificar`)*
4. `{"evento": "publicada", "task_id": "...", "image_id": "...", "modo": "...", "resultado": ..., "sns_message_id": "..."}` *(from `Procesar`)*

### 9.2. Verify that Test 2 (HTTP 400) is NOT processed
1. Open `/aws/lambda/Recibir` (most recent stream) to view the invocation that returned 400: you will see that it does **not** print any `aceptada` event.
2. Open `/aws/lambda/Procesar` and `/aws/lambda/Clasificar` (or run a **Logs Insights** query for the exact minute of Test 2): you will see that **no new invocations exist** in `Procesar` or `Clasificar`.

---

## 10. Step 7 — Screenshot checklist for the PDF report

Before exporting `MEMORIA_PRACTICA_3.md` to PDF, make sure to include:
- [ ] **Screenshot 1 (Test 1 — Valid request):** terminal/Postman showing `POST /clasificaciones` with `image_id`, `HTTP 202` response, and the `task_id`.
- [ ] **Screenshot 2 (Traceability in CloudWatch):** **Logs Insights** query (or screenshots of the 3 Log Groups) showing for that same `task_id`: `aceptada` → `procesando` → `clasificando` → `publicada` (with `resultado` and `sns_message_id`).
- [ ] **Screenshot 3 (SNS event — optional but recommended):** email received from SNS or message in a subscribed queue showing the published JSON with that `task_id`.
- [ ] **Screenshot 4 (Test 2 — Request without `image_id`):** terminal/Postman showing `POST /clasificaciones` with `{}` and `HTTP 400` response.
- [ ] **Screenshot 5 (Evidence of non-processing in Test 2):** log or time range in CloudWatch showing that neither `Procesar` nor `Clasificar` executed after the invalid request.
- [ ] **Security:** verify that **no** AWS credentials appear in any screenshot (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, session tokens, etc.).

---

## 11. Step 8 — Troubleshooting common issues

| Symptom | Most likely cause | Solution |
| :--- | :--- | :--- |
| `POST /clasificaciones` returns `400` even when sending `{"image_id": "1"}` | You did not enable **Lambda proxy integration** in API Gateway | Edit or recreate the Integration Request for `POST /clasificaciones` to enable *Use Lambda Proxy integration* and click **Deploy API** to `prod` again. |
| `POST /clasificaciones` returns `403 Missing Authentication Token` | You called the base URL without `/clasificaciones`, used `GET` instead of `POST`, or did not deploy the API | Make sure you send `POST` to `<INVOKE_URL>/clasificaciones` and have clicked **Deploy API**. |
| Error creating the SQS trigger in `Procesar` | The SQS *Visibility timeout* is less than the `Procesar` *Timeout* | Set the SQS *Visibility timeout* to `60` s and the `Procesar` *Timeout* to `40` s. |
| `Procesar` fails with `AccessDeniedException` when invoking `Clasificar` or publishing to SNS | Missing IAM permissions on a standard account, or `CLASSIFIER_FUNCTION` does not match | Use `LabRole` in AWS Academy, or add `lambda:InvokeFunction` and `sns:Publish` to the `Procesar` role. |
| `Clasificar` hits *Task timed out* in EC2 mode | `Clasificar` is not in the VPC, the EC2 Security Group blocks the port, or the EC2 API is down / bound to `127.0.0.1` | Review section 6.1 step 7 (VPC + EC2 SG + API listening on `0.0.0.0:<PORT>`). |
| `Procesar` logs `{"evento": "rechazada", ... HTTP 404}` and does not publish to SNS | In EC2 mode you sent an `image_id` that does not exist in the Practice 1 API | Register the image in the Practice 1 API first or use an existing `image_id`. |
| `Recibir` or `Procesar` time out when calling SQS / SNS | You attached `Recibir` or `Procesar` to a VPC without internet access or VPC Endpoints | Detach `Recibir` and `Procesar` from the VPC (*VPC: None*). Only `Clasificar` should be in a VPC. |

---

## 12. Step 9 — Cleanup after grading

> **Course rule:** Keep all infrastructure running until the assignment is graded. Once evaluated, delete the resources in this order to avoid unnecessary charges:

1. **API Gateway:** delete the `api-clasificaciones` API.
2. **AWS Lambda:** in `Procesar`, delete the SQS trigger; then delete the `Recibir`, `Procesar`, and `Clasificar` functions.
3. **Amazon SQS:** delete the `cola-clasificaciones` queue (and any auxiliary queues).
4. **Amazon SNS:** delete the subscriptions and the `tema-resultados-clasificacion` topic.
5. **Amazon CloudWatch:** delete the log groups `/aws/lambda/Recibir`, `/aws/lambda/Procesar`, and `/aws/lambda/Clasificar`.
6. **EC2 (if no longer needed):** stop or terminate the Practice 1 instance.
