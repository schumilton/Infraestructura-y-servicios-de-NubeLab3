# Guía paso a paso — Práctica 1: API de clasificación automática de imágenes (AWS)

Esta guía detalla todos los pasos que debes ejecutar en la **Consola de AWS** y en la instancia EC2 para desplegar, verificar y documentar la Práctica 1 usando el material incluido en `Lab-1/aws-image-classifier-material/aws-image-classifier-material/`.

> **Importante:** No modifiques el código de `image-classifier-api/` ni el esquema de `init-db.sql`. Además, si vas a realizar la Práctica 3 en modo `EC2`, necesitarás mantener esta API desplegada (en la misma VPC) para que la Lambda `Clasificar` pueda invocar `POST /predict/{image_id}`.

---

## 1. Arquitectura y flujo de datos

```mermaid
flowchart LR
    C["Cliente (curl / Swagger UI)"]
    IGW["Internet Gateway (igw-image-classifier)"]
    S3["Amazon S3 (Bucket privado)"]
    CW["Amazon CloudWatch (Metricas y logs)"]

    subgraph VPC["VPC propia: vpc-image-classifier (10.0.0.0/16)"]
        subgraph PUB["subnet-public-1 (AZ a, 10.0.1.0/24, rtb-public)"]
            EC2["Amazon EC2 (ec2-image-classifier, FastAPI + Uvicorn + MobileNetV2 ONNX, SG: sg-ec2-api)"]
        end
        subgraph PRIV["db-subnet-group-private: subnet-private-1 (AZ a, 10.0.10.0/24) y subnet-private-2 (AZ b, 10.0.11.0/24, rtb-private)"]
            RDS["Amazon RDS PostgreSQL (db-image-classifier, BD: image_classifier, SG: sg-rds-postgres)"]
        end
    end

    C -->|"1. HTTP (TCP 8000)"| IGW
    IGW -->|"rtb-public: 0.0.0.0/0 -> IGW"| EC2
    EC2 -->|"2. Sube / descarga imagen (uploads/image_id/filename)"| S3
    EC2 -->|"3. Metadatos y predicciones (TCP 5432, local)"| RDS
    EC2 -.->|"4. Metricas / logs"| CW
    RDS -.->|"4. Metricas"| CW
```

### Flujo principal vs. prueba rápida
- **Flujo principal (persistente en S3 + RDS):**
  1. `POST /images` recibe una imagen (`multipart/form-data`), valida el tipo MIME y tamaño (`MAX_UPLOAD_SIZE_MB`, por defecto `10` MB), genera un `image_id` (UUID), la sube a S3 en `uploads/{image_id}/{filename}` y guarda sus metadatos en la tabla `images` de PostgreSQL.
  2. `POST /predict/{image_id}` busca el registro en `images`, descarga la imagen desde S3, ejecuta inferencia en CPU con `MobileNetV2` (`onnxruntime`, entrada `224x224`) y guarda la predicción (`label`, `confidence`, `class_index`) en la tabla `predictions` de PostgreSQL.
- **Prueba rápida (sin S3 ni base de datos):**
  - `POST /predict-test` recibe una imagen directamente por `multipart/form-data` y devuelve la predicción al instante sin usar S3 ni RDS, ideal para comprobar que FastAPI y ONNX Runtime funcionan en EC2.

---

## 2. Resumen de servicios AWS y seguridad

| Servicio | Recurso / Nombre sugerido | Función en la arquitectura | Seguridad / Red |
| :--- | :--- | :--- | :--- |
| **Amazon S3** | `p1-imagenes-clasificador-<tu-id>` | Almacena las imágenes originales en `uploads/{image_id}/{filename}`. | Bloqueo total de acceso público (*Block all public access*). Acceso desde EC2 vía rol IAM. |
| **Amazon RDS** | `db-image-classifier` (PostgreSQL) | Almacena las tablas `images` y `predictions` en la base de datos `image_classifier`. | **Public access: No**. Security Group `sg-rds-postgres` solo acepta TCP `5432` desde `sg-ec2-api`. |
| **Amazon EC2** | `ec2-image-classifier` (Linux) | Ejecuta FastAPI + Uvicorn en el puerto `8000` e inferencia ONNX en CPU. | En `subnet-public-1` de `vpc-image-classifier`, con IP pública y Security Group `sg-ec2-api` (puertos `22` y `8000`). Rol IAM para S3. |
| **VPC propia y red** | `vpc-image-classifier` (`10.0.0.0/16`), `subnet-public-1` (`10.0.1.0/24`), `subnet-private-1` (`10.0.10.0/24`), `subnet-private-2` (`10.0.11.0/24`), `igw-image-classifier`, `rtb-public`, `rtb-private`, `db-subnet-group-private`, `sg-ec2-api`, `sg-rds-postgres` | Aíslan la base de datos en subredes privadas sin salida a Internet y exponen únicamente la EC2 mediante el Internet Gateway (sin NAT Gateway). | DNS hostnames/resolution habilitados; `rtb-public` enruta `0.0.0.0/0` al IGW; `rtb-private` solo tiene la ruta `local`; comunicación EC2 → RDS interna. |
| **Amazon CloudWatch** | Métricas de EC2/RDS (y logs opcionales) | Permite supervisar CPU, red, conexiones a BD y salud del servicio. | Métricas automáticas en AWS; logs de la app vía `journalctl` (o CloudWatch Agent). |

---

## 3. Preparación previa (Región, IAM y Key Pair)

### 3.1. Misma región en todos los servicios
Selecciona **exactamente la misma región de AWS** en la esquina superior derecha (por ejemplo, `us-east-1` / *N. Virginia* en AWS Academy, o `eu-west-1`).
> **Atención:** En `app/config.py`, `AWS_REGION` toma por defecto `eu-west-1` si no se define. Debes exportar explícitamente `AWS_REGION` con la región real donde crees tu bucket S3 y tu instancia EC2.

### 3.2. Rol IAM para la instancia EC2 (acceso a S3 sin credenciales fijas)
- **Si estás en AWS Academy (Learner Lab):** al lanzar la EC2, asigna el perfil de instancia existente **`LabInstanceProfile`** (incluye permisos de S3). Así `boto3` obtiene credenciales temporales automáticamente sin guardar `AWS_ACCESS_KEY_ID` ni `AWS_SECRET_ACCESS_KEY` en el servidor.
- **Si estás en una cuenta estándar de AWS:** crea un rol IAM para el servicio **EC2** con permisos sobre tu bucket S3 (`s3:PutObject` y `s3:GetObject` sobre `arn:aws:s3:::<TU_S3_BUCKET>/uploads/*`, o `AmazonS3FullAccess` en entorno de laboratorio) y asígnalo como *IAM instance profile* al lanzar la EC2.

### 3.3. Par de claves SSH (Key Pair)
Si aún no tienes una clave `.pem` en esa región, créala en **EC2 → Network & Security → Key Pairs → Create key pair** (tipo `RSA`, formato `.pem`) y protege sus permisos en tu equipo local:
```bash
chmod 400 tu-clave.pem
```

---

## 4. Paso 1 — Crear el bucket en Amazon S3

1. Abre la consola de **Amazon S3** → **Create bucket** (*Crear bucket*).
2. **AWS Region**: confirma que coincide con la región elegida.
3. **Bucket name** (*Nombre del bucket*): introduce un nombre único global en minúsculas, por ejemplo `p1-imagenes-clasificador-2026-<tus-iniciales>`.
4. **Object Ownership**: deja *ACLs disabled (recommended)*.
5. **Block Public Access settings for this bucket**: deja marcada la casilla **Block all public access** *(las imágenes son privadas; solo las lee y escribe la API)*.
6. Deja el resto por defecto y pulsa **Create bucket**.
7. Guarda el nombre exacto del bucket para la variable `S3_BUCKET`.

---

## 5. Paso 2 — Crear la VPC propia, subredes pública/privadas, Internet Gateway y tablas de rutas

En lugar de usar la *Default VPC*, crearemos una VPC propia llamada **`vpc-image-classifier` (`10.0.0.0/16`)** con **1 subred pública** (para EC2) y **2 subredes privadas en 2 zonas de disponibilidad distintas** (obligatorio para crear el *DB Subnet Group* de RDS y útil también para la Lambda `Clasificar` en la Práctica 3).

> **Decisión clave de costes (sin NAT Gateway):** **NO** creamos ningún *NAT Gateway* (~32 $/mes).
> - `ec2-image-classifier` está en `subnet-public-1` con IP pública y sale a Internet (`apt`, `pip`, `S3`) directamente por el **Internet Gateway (`igw-image-classifier`)**.
> - `db-image-classifier` (RDS) está en las subredes privadas (`Public access: No`) y no necesita salida a Internet.
> - En la Práctica 3 (modo `EC2`), la Lambda `Clasificar` se conecta a `subnet-private-1`/`subnet-private-2` y solo habla con la IP privada de la EC2 (`10.0.1.x:8000`) mediante la ruta `local` de la VPC (no usa `boto3` ni Internet).
> - *(Opcional y gratis)* Puedes añadir un **S3 Gateway VPC Endpoint** asociado a `rtb-public` para que el tráfico EC2 → S3 viaje por la red interna de AWS sin coste adicional.

### 5.1. Diseño de red objetivo

| Recurso | Nombre | CIDR / Configuración | Zona / Asociación |
| :--- | :--- | :--- | :--- |
| **VPC** | `vpc-image-classifier` | `10.0.0.0/16` — **Enable DNS hostnames** y **Enable DNS resolution** activados | Región elegida |
| **Subred pública** | `subnet-public-1` | `10.0.1.0/24` (auto-assign public IPv4 activado en EC2) | AZ `a` (ej. `us-east-1a`) |
| **Subred privada 1** | `subnet-private-1` | `10.0.10.0/24` (sin IP pública ni ruta a Internet) | AZ `a` (ej. `us-east-1a`) |
| **Subred privada 2** | `subnet-private-2` | `10.0.11.0/24` (obligatoria para RDS en 2 AZs) | AZ `b` (ej. `us-east-1b`) |
| **Internet Gateway** | `igw-image-classifier` | Adjuntado a `vpc-image-classifier` | VPC |
| **Tabla de rutas pública** | `rtb-public` | `10.0.0.0/16 → local` y `0.0.0.0/0 → igw-image-classifier` | Asociada a `subnet-public-1` |
| **Tabla de rutas privada** | `rtb-private` | **Solo** `10.0.0.0/16 → local` (sin `0.0.0.0/0`, sin NAT) | Asociada a `subnet-private-1` y `subnet-private-2` |

### 5.2. Opción A (recomendada y rápida): asistente «VPC and more»
1. Abre la consola de **VPC** → **Your VPCs** → **Create VPC**.
2. Selecciona **VPC and more**.
3. **Name tag auto-generation**: `image-classifier` *(o renombra al final a los nombres de la tabla anterior)*.
4. **IPv4 CIDR block**: `10.0.0.0/16`.
5. **Number of Availability Zones (AZs)**: **`2`**.
6. **Number of public subnets**: **`1`** *(si deseas `subnet-public-1` con `10.0.1.0/24`, ajústalo en *Customize subnets CIDR blocks* junto con `10.0.10.0/24` y `10.0.11.0/24` para las privadas)*.
7. **Number of private subnets**: **`2`**.
8. **NAT gateways**: **`None`** *(importante para evitar costes)*.
9. **VPC endpoints**: **`None`** *(o **`S3 Gateway`** gratuito asociado a la tabla pública)*.
10. **DNS options**: deja marcadas **Enable DNS hostnames** y **Enable DNS resolution** *(imprescindible para resolver el endpoint de RDS)*.
11. Pulsa **Create VPC** y comprueba en la vista previa que AWS crea automáticamente la VPC, el **Internet Gateway**, las 3 subredes y las tablas de rutas pública y privada.

### 5.3. Opción B (paso a paso manual o para verificación)
1. **VPC:** **VPC → Your VPCs → Create VPC** → *VPC only*, nombre `vpc-image-classifier`, CIDR `10.0.0.0/16`. Después, en **Actions → Edit VPC settings**, confirma que **Enable DNS hostnames** y **Enable DNS resolution** están activados.
2. **Subredes:** **VPC → Subnets → Create subnet** (seleccionando `vpc-image-classifier`):
   - `subnet-public-1` en AZ `a`, CIDR `10.0.1.0/24` *(en **Edit subnet settings**, puedes activar *Enable auto-assign public IPv4 address*)*.
   - `subnet-private-1` en AZ `a`, CIDR `10.0.10.0/24`.
   - `subnet-private-2` en AZ `b`, CIDR `10.0.11.0/24`.
3. **Internet Gateway:** **VPC → Internet gateways → Create internet gateway** → `igw-image-classifier`. Tras crearlo, pulsa **Actions → Attach to VPC** y elige `vpc-image-classifier`.
4. **Tabla de rutas pública (`rtb-public`):** **VPC → Route tables → Create route table** → `rtb-public` en `vpc-image-classifier`.
   - En **Routes → Edit routes**: añade destino `0.0.0.0/0` con objetivo *Internet Gateway* → `igw-image-classifier` y guarda.
   - En **Subnet associations → Edit subnet associations**: asocia **`subnet-public-1`**.
5. **Tabla de rutas privada (`rtb-private`):** **VPC → Route tables → Create route table** → `rtb-private` en `vpc-image-classifier`.
   - En **Routes**: comprueba que **solo** existe `10.0.0.0/16 → local` (sin ruta `0.0.0.0/0`).
   - En **Subnet associations → Edit subnet associations**: asocia **`subnet-private-1`** y **`subnet-private-2`**.

---

## 6. Paso 3 — Crear los Security Groups, el DB Subnet Group y Amazon RDS PostgreSQL

### 6.1. Crear el Security Group de la EC2 (`sg-ec2-api`)
1. Ve a **VPC** (o **EC2**) → **Security Groups** → **Create security group**.
2. **Security group name**: `sg-ec2-api`.
3. **Description**: `Acceso SSH y API FastAPI puerto 8000`.
4. **VPC**: selecciona **`vpc-image-classifier`** *(no uses la Default VPC)*.
5. **Inbound rules** (*Reglas de entrada*):
   - **SSH (TCP `22`)**: Source `My IP` *(recomendado para conectarte por SSH)*.
   - **Custom TCP (puerto `8000`)**: Source `My IP` (para pruebas privadas) o `0.0.0.0/0` *(si necesitas acceder desde otros equipos o para la corrección)*.
6. **Outbound rules**: deja `All traffic` (`0.0.0.0/0`).
7. Pulsa **Create security group**.

### 6.2. Crear el Security Group de RDS (`sg-rds-postgres`)
1. Ve a **Security Groups** → **Create security group**.
2. **Security group name**: `sg-rds-postgres`.
3. **Description**: `Acceso PostgreSQL 5432 solo desde sg-ec2-api`.
4. **VPC**: **`vpc-image-classifier`** (la misma VPC que `sg-ec2-api`).
5. **Inbound rules**:
   - **Type**: `PostgreSQL` (puerto TCP `5432`).
   - **Source**: selecciona **Custom** y elige el Security Group **`sg-ec2-api`** *(no abras el `5432` a `0.0.0.0/0`)*.
6. Pulsa **Create security group**.

### 6.3. Crear el DB Subnet Group privado para RDS (`db-subnet-group-private`)
1. Abre la consola de **Amazon RDS** → **Subnet groups** (*Grupos de subredes*) → **Create DB subnet group**.
2. **Name**: `db-subnet-group-private`.
3. **Description**: `Subredes privadas en 2 AZs para RDS PostgreSQL`.
4. **VPC**: **`vpc-image-classifier`**.
5. **Add subnets**:
   - **Availability Zones**: selecciona las dos AZs de tus subredes privadas (AZ `a` y AZ `b`).
   - **Subnets**: selecciona **únicamente** **`subnet-private-1`** (`10.0.10.0/24`) y **`subnet-private-2`** (`10.0.11.0/24`).
6. Pulsa **Create**.

### 6.4. Crear la instancia de Amazon RDS PostgreSQL
1. Abre la consola de **Amazon RDS** → **Databases** → **Create database**.
2. **Creation method**: **Standard create**.
3. **Engine options**: **PostgreSQL** (versión 15 o 16 recomendada).
4. **Templates**: **Free tier** *(o **Sandbox** / **Dev/Test** si Free tier no aparece disponible en tu cuenta)*.
5. **Settings**:
   - **DB instance identifier**: `db-image-classifier`.
   - **Master username**: `postgres`.
   - **Credentials management**: **Self managed** → introduce y anota una **Master password** segura (evita caracteres problemáticos si usas `DATABASE_URL` directo, o usa las variables `POSTGRES_*` separadas).
6. **Instance configuration**: `db.t3.micro` o `db.t4g.micro`.
7. **Connectivity**:
   - **Compute resource**: *Don't connect to an EC2 compute resource* (lo conectamos explícitamente por Security Group).
   - **Virtual private cloud (VPC)**: **`vpc-image-classifier`**.
   - **DB subnet group**: **`db-subnet-group-private`**.
   - **Public access**: **No**.
   - **VPC security group (firewall)**: **Choose existing** → selecciona **`sg-rds-postgres`** (quita `default`).
8. **Additional configuration** *(despliega esta sección — muy importante)*:
   - **Initial database name**: **`image_classifier`** *(si lo dejas vacío, RDS no creará la base de datos y tendrás que crearla a mano con `CREATE DATABASE image_classifier;`)*.
9. Pulsa **Create database** (tardará unos 5–10 minutos en pasar a estado *Available*).
10. Cuando esté *Available*, entra en `db-image-classifier` → **Connectivity & security** y copia el **Endpoint** (ej. `db-image-classifier.xxxxxxxxxxxx.us-east-1.rds.amazonaws.com`).

---

## 7. Paso 4 — Lanzar la instancia Amazon EC2

1. Abre la consola de **Amazon EC2** → **Instances** → **Launch instances**.
2. **Name**: `ec2-image-classifier`.
3. **Application and OS Images (AMI)**: **Ubuntu** → **Ubuntu Server 24.04 LTS** (o `22.04 LTS`), arquitectura **`64-bit (x86)`**. *(Si prefieres Amazon Linux 2023, recuerda que el usuario SSH es `ec2-user` y el gestor de paquetes es `dnf` en lugar de `apt`).*
4. **Instance type**:
   - **Recomendado:** **`t3.small`** (2 vCPU, 2 GiB RAM) para instalar `onnxruntime`/`numpy` y ejecutar inferencia sin problemas de memoria.
   - Si tu cuenta solo permite **`t3.micro`** o **`t2.micro`** (1 GiB RAM), funcionará, pero crea el archivo **swap de 2 GB** indicado en el Paso 5.
5. **Key pair (login)**: selecciona tu clave `.pem`.
6. **Network settings → Edit**:
   - **VPC**: **`vpc-image-classifier`**.
   - **Subnet**: **`subnet-public-1`** (`10.0.1.0/24`).
   - **Auto-assign public IP**: **Enable**.
   - **Firewall (security groups)**: **Select existing security group** → **`sg-ec2-api`**.
7. **Configure storage**: **`20` GiB `gp3`** (8 GiB por defecto puede quedarse justo al instalar librerías Python y el modelo ONNX).
8. **Advanced details → IAM instance profile**:
   - Selecciona **`LabInstanceProfile`** (AWS Academy) o tu rol IAM con acceso a S3.
9. Pulsa **Launch instance**.
10. Cuando esté en estado *Running*, anota:
    - **Public IPv4 address** (`<IP_PUBLICA_EC2>`) — para conectarte por SSH y probar la API/Swagger desde fuera.
    - **Private IPv4 address** (`<IP_PRIVADA_EC2>`, dentro de `10.0.1.0/24`) — útil para redes internas y necesaria si luego conectas la Práctica 3 en modo `EC2`.

---

## 8. Paso 5 — Conectarse a EC2, subir el material e inicializar PostgreSQL

### 8.1. Subir el código a la instancia EC2 desde tu terminal local
Sitúate en la raíz del repositorio en tu ordenador y copia la carpeta del material a la EC2:

```bash
scp -i /ruta/a/tu-clave.pem -r \
  "Lab-1/aws-image-classifier-material/aws-image-classifier-material" \
  ubuntu@<IP_PUBLICA_EC2>:~/aws-image-classifier-material
```

### 8.2. Conectarse por SSH e instalar dependencias del sistema
```bash
ssh -i /ruta/a/tu-clave.pem ubuntu@<IP_PUBLICA_EC2>
```

Dentro de la EC2:
```bash
sudo apt update && sudo apt install -y python3-venv python3-pip postgresql-client
```

*(Opcional — **solo si usas `t3.micro` o `t2.micro`** con 1 GiB de RAM)*: añade 2 GB de swap para evitar bloqueos durante `pip install` o la carga de `onnxruntime`:
```bash
sudo fallocate -l 2G /swapfile
sudo chmod 600 /swapfile
sudo mkswap /swapfile
sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

### 8.3. Inicializar las tablas en Amazon RDS PostgreSQL
Asegúrate de que `db-image-classifier` ya está en estado **Available** en RDS y ejecuta `init-db.sql` desde la EC2 (que sí tiene acceso al puerto `5432` vía `sg-ec2-api` → `sg-rds-postgres`):

```bash
psql "host=<ENDPOINT_RDS> port=5432 dbname=image_classifier user=postgres sslmode=require" \
  -f ~/aws-image-classifier-material/init-db.sql
```

Introduce la contraseña maestra de RDS cuando te la pida. Comprueba que las dos tablas (`images` y `predictions`) se crearon correctamente:

```bash
psql "host=<ENDPOINT_RDS> port=5432 dbname=image_classifier user=postgres sslmode=require" -c "\dt"
```

---

## 9. Paso 6 — Preparar Python, variables de entorno y arrancar la API

### 9.1. Crear entorno virtual e instalar dependencias
```bash
cd ~/aws-image-classifier-material/image-classifier-api
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

### 9.2. Prueba rápida en primer plano (para validar configuración)
Exporta las variables de entorno en la sesión actual.
> **Nota sobre la conexión a PostgreSQL:** `app/config.py` soporta tanto `DATABASE_URL` como las variables `POSTGRES_*` por separado. Usar las variables `POSTGRES_*` por separado es más seguro si tu contraseña contiene caracteres especiales (`@`, `/`, `:`, `#`), ya que `config.py` la codifica automáticamente con `quote_plus`.

```bash
export S3_BUCKET="p1-imagenes-clasificador-2026-<tus-iniciales>"
export AWS_REGION="<TU_REGION_AWS>"          # ej. us-east-1 (por defecto en código es eu-west-1)
export POSTGRES_HOST="<ENDPOINT_RDS>"
export POSTGRES_PORT="5432"
export POSTGRES_DB="image_classifier"
export POSTGRES_USER="postgres"
export POSTGRES_PASSWORD="<TU_PASSWORD_RDS>"
export PORT="8000"
export MAX_UPLOAD_SIZE_MB="10"
export CREATE_TABLES_ON_STARTUP="false"
```

Arranca la API **desde dentro de `image-classifier-api/`** (necesario para que Python resuelva `app.main:app` y las rutas `model/mobilenetv2.onnx` y `model/labels.txt`):
```bash
cd ~/aws-image-classifier-material/image-classifier-api
chmod +x run.sh
./run.sh
```

Verás `Uvicorn running on http://0.0.0.0:8000`. Cuando compruebes en el Paso 7 que responde bien, pulsa `Ctrl+C` y déjala configurada como servicio `systemd` para que siga activa tras cerrar SSH.

### 9.3. Dejar la API ejecutándose en segundo plano con `systemd` (recomendado)
1. Crea el fichero protegido con las variables de entorno:
   ```bash
   sudo tee /etc/image-classifier.env > /dev/null <<'EOF'
   S3_BUCKET=p1-imagenes-clasificador-2026-<tus-iniciales>
   AWS_REGION=<TU_REGION_AWS>
   POSTGRES_HOST=<ENDPOINT_RDS>
   POSTGRES_PORT=5432
   POSTGRES_DB=image_classifier
   POSTGRES_USER=postgres
   POSTGRES_PASSWORD=<TU_PASSWORD_RDS>
   PORT=8000
   MAX_UPLOAD_SIZE_MB=10
   CREATE_TABLES_ON_STARTUP=false
   EOF
   sudo chmod 600 /etc/image-classifier.env
   ```

2. Crea el servicio `/etc/systemd/system/image-classifier.service`:
   ```bash
   sudo tee /etc/systemd/system/image-classifier.service > /dev/null <<'EOF'
   [Unit]
   Description=FastAPI Image Classifier API (Practica 1)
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

3. Activa e inicia el servicio:
   ```bash
   sudo systemctl daemon-reload
   sudo systemctl enable --now image-classifier
   sudo systemctl status image-classifier --no-pager
   ```

---

## 10. Paso 7 — Verificar todos los endpoints mínimos y Swagger UI

Puedes ejecutar estos comandos desde tu ordenador local usando `<IP_PUBLICA_EC2>` (sustituye `imagen.jpg` por una imagen JPEG/PNG real).

### 10.1. Documentación interactiva Swagger / OpenAPI
Abre en tu navegador:
- Swagger UI: `http://<IP_PUBLICA_EC2>:8000/docs`
- Especificación OpenAPI: `http://<IP_PUBLICA_EC2>:8000/openapi.json` *(también incluida en `swagger/openapi.yaml`)*

### 10.2. Pruebas de todos los endpoints mínimos
1. **`GET /health` — Estado de la API y conectividad con RDS y S3:**
   ```bash
   curl -i "http://<IP_PUBLICA_EC2>:8000/health"
   ```
   Esperado: `HTTP/1.1 200 OK` con `{"status":"ok","database":"ok","s3_bucket_configured":true}`.

2. **`POST /predict-test` — Inferencia directa sin S3 ni PostgreSQL:**
   ```bash
   curl -i -X POST "http://<IP_PUBLICA_EC2>:8000/predict-test" \
     -F "file=@imagen.jpg;type=image/jpeg"
   ```
   Esperado: `HTTP/1.1 200 OK` con `filename`, `content_type`, `label`, `confidence` y `class_index`.

3. **`POST /images` — Subida a S3 y registro de metadatos en RDS:**
   ```bash
   curl -i -X POST "http://<IP_PUBLICA_EC2>:8000/images" \
     -F "file=@imagen.jpg;type=image/jpeg"
   ```
   Esperado: `HTTP/1.1 201 Created` con el JSON de la imagen (`id`, `filename`, `content_type`, `s3_bucket`, `s3_key`, `upload_date`). **Copia el campo `id` (`<IMAGE_ID>`).**

4. **`GET /images/{image_id}` — Consulta de metadatos:**
   ```bash
   curl -i "http://<IP_PUBLICA_EC2>:8000/images/<IMAGE_ID>"
   ```

5. **`POST /predict/{image_id}` — Descarga desde S3, inferencia ONNX y guardado en RDS:**
   ```bash
   curl -i -X POST "http://<IP_PUBLICA_EC2>:8000/predict/<IMAGE_ID>"
   ```
   Esperado: `HTTP/1.1 201 Created` con `id` (`<PREDICTION_ID>`), `image_id`, `label`, `confidence`, `class_index`, `created_at`.

6. **`GET /predictions` y `GET /predictions/{prediction_id}` — Listado y consulta:**
   ```bash
   curl -i "http://<IP_PUBLICA_EC2>:8000/predictions?limit=10"
   curl -i "http://<IP_PUBLICA_EC2>:8000/predictions/<PREDICTION_ID>"
   ```

### 10.3. Comprobar persistencia real en S3 y PostgreSQL
- **En Amazon S3:** abre tu bucket en la consola de AWS y entra en `uploads/<IMAGE_ID>/` para comprobar que el fichero subido está almacenado ahí.
- **En RDS PostgreSQL (desde la EC2):**
  ```bash
  psql "host=<ENDPOINT_RDS> port=5432 dbname=image_classifier user=postgres sslmode=require" \
    -c "SELECT id, filename, s3_key, upload_date FROM images;" \
    -c "SELECT id, image_id, label, confidence, created_at FROM predictions;"
  ```

---

## 11. Paso 8 — Monitorización y logs en Amazon CloudWatch

1. **Métricas en CloudWatch / Consola de AWS:**
   - Abre **Amazon CloudWatch → Metrics → All metrics** (o la pestaña **Monitoring** de cada servicio):
     - **EC2 (`ec2-image-classifier`):** revisa `CPUUtilization`, `NetworkIn`, `NetworkOut` y *Status checks* tras lanzar varias predicciones.
     - **RDS (`db-image-classifier`):** revisa `DatabaseConnections`, `CPUUtilization` y `FreeableMemory`.
2. **Logs de la aplicación en EC2 (`systemd` / Uvicorn):**
   ```bash
   sudo journalctl -u image-classifier -n 50 --no-pager
   ```
   *(Opcional)* Si quieres enviar también estos logs de consola a **CloudWatch Logs**, instala `amazon-cloudwatch-agent` en la EC2 apuntando a los logs del servicio o redirige la salida a `/var/log/image-classifier.log`.

---

## 12. Paso 9 — Checklist de evidencias para la memoria PDF y solución de problemas

### Checklist de entrega (según `practica_1.pdf`)
- [ ] Integrantes del grupo y cuenta AWS utilizada *(sin mostrar credenciales ni claves)*.
- [ ] Diagrama de arquitectura en AWS con EC2, S3, RDS, **VPC propia (`vpc-image-classifier`, `10.0.0.0/16`), subred pública (`subnet-public-1`), subredes privadas (`subnet-private-1/2`), Internet Gateway (`igw-image-classifier`), tablas de rutas (`rtb-public`, `rtb-private`)** y grupos de seguridad (`sg-ec2-api`, `sg-rds-postgres`).
- [ ] Descripción resumida de la configuración de EC2, S3 y RDS (tipo de instancia, región, rol IAM, puertos, base de datos `image_classifier`).
- [ ] URL de la API (`http://<IP_PUBLICA_EC2>:8000`) y de Swagger/OpenAPI (`/docs`).
- [ ] Capturas / salidas de prueba de: `GET /health`, `POST /predict-test`, `POST /images`, `POST /predict/{image_id}`, `GET /predictions` y consulta `SELECT` en PostgreSQL + objeto en S3.
- [ ] Capturas de monitorización en CloudWatch (EC2 y RDS) y logs de la API (`journalctl`).
- [ ] Conclusiones: problemas encontrados, decisiones tomadas y costes estimados.
- [ ] **Seguridad:** confirma que en ninguna captura aparecen contraseñas de RDS, ficheros `.pem`, ni credenciales temporales/permanentes de AWS.

### Solución de problemas frecuentes

| Síntoma | Causa más probable | Solución |
| :--- | :--- | :--- |
| La EC2 no tiene Internet (`apt`/`pip` se cuelgan), no entra SSH o no llega a S3 | Se lanzó en una subred privada, falta la ruta `0.0.0.0/0 → igw-image-classifier` en `rtb-public`, o no tiene IP pública | Confirma que la EC2 está en `subnet-public-1` con IP pública, que `igw-image-classifier` está adjunto a `vpc-image-classifier` y que `rtb-public` está asociada a `subnet-public-1`. |
| El endpoint de RDS no se resuelve por DNS desde la EC2 (`could not translate host name`) | Están desactivados **Enable DNS hostnames** o **Enable DNS resolution** en `vpc-image-classifier` | En **VPC → Your VPCs → Actions → Edit VPC settings**, activa ambas casillas y guarda. |
| `GET /health` devuelve `{"status":"degraded","database":"error",...}` | `sg-rds-postgres` no permite TCP `5432` desde `sg-ec2-api`, o `POSTGRES_*` / `DATABASE_URL` es incorrecto, o RDS aún se está creando | Espera a que RDS esté *Available*, revisa la regla `5432` desde `sg-ec2-api`, y prueba la conexión con `psql`. |
| `GET /health` devuelve `"s3_bucket_configured": false` | Falta la variable de entorno `S3_BUCKET` en el proceso que arrancó Uvicorn | Configura `S3_BUCKET` en tu shell o en `/etc/image-classifier.env` y reinicia `image-classifier`. |
| `POST /images` o `POST /predict/{image_id}` devuelve `HTTP 502` (`Error accediendo a AWS/S3`) | La EC2 no tiene rol IAM asignado (`LabInstanceProfile`), `AWS_REGION` no coincide con el bucket, o el nombre de `S3_BUCKET` no existe | Asigna el perfil IAM en **EC2 → Actions → Security → Modify IAM role**, verifica `AWS_REGION` y el nombre exacto del bucket. |
| `POST /images` o `/predict-test` devuelve `HTTP 400` | El fichero está vacío, supera `MAX_UPLOAD_SIZE_MB` (`10` MB), no lleva `Content-Type: image/*`, o no es una imagen válida | Envía una imagen válida (JPEG/PNG) añadiendo `;type=image/jpeg` o `;type=image/png` en `curl -F`. |
| `POST /images` devuelve `HTTP 500` (`Error guardando metadatos en PostgreSQL`) | No se ejecutó `init-db.sql` en la base de datos `image_classifier` | Ejecuta `psql ... -f ~/aws-image-classifier-material/init-db.sql` (o exporta `CREATE_TABLES_ON_STARTUP=true` solo para el primer arranque). |
| No responde `http://<IP_PUBLICA_EC2>:8000` desde tu PC | El Security Group `sg-ec2-api` no abre el puerto `8000` a tu IP, usaste `https://` en lugar de `http://`, o Uvicorn no está escuchando en `0.0.0.0:8000` | Usa `http://` (no `https://`), abre TCP `8000` en `sg-ec2-api` y verifica `sudo systemctl status image-classifier`. |
| `pip install` o la inferencia se cuelgan / terminan con `Killed` | Falta de memoria RAM en `t3.micro` / `t2.micro` (1 GiB) | Usa `t3.small` o crea el swap de 2 GB indicado en el Paso 5. |

---

## 13. Paso 10 — Gestión de recursos tras la corrección (y enlace con la Práctica 3)

> **Norma de la práctica:** Mantén toda la infraestructura disponible hasta que la Práctica 1 haya sido corregida. Una vez evaluada, **detén** los recursos para evitar costes innecesarios, **sin eliminar** los que necesites para la Práctica 3:

1. **Detener (sin eliminar):**
   - **Amazon EC2:** en **Instances**, selecciona `ec2-image-classifier` → **Instance state → Stop instance** *(conserva el disco, el código y las tablas/configuración; al arrancarla de nuevo puede cambiar la IP pública)*.
   - **Amazon RDS:** en **Databases**, selecciona `db-image-classifier` → **Actions → Stop** *(ten en cuenta que AWS reinicia automáticamente las instancias RDS detenidas a los 7 días)*.
   - **Amazon S3:** puedes dejar el bucket (solo ocupa unos KB/MB de las imágenes de prueba) o vaciarlo si ya no necesitas las imágenes.
   - **VPC propia (`vpc-image-classifier`):** la VPC, subredes, tablas de rutas e Internet Gateway **no tienen coste**; mantenlos intactos hasta terminar la Práctica 3. Tras corregir ambas prácticas, elimina en orden: EC2 y RDS → `db-subnet-group-private` → Security Groups (`sg-rds-postgres`, `sg-ec2-api`, `sg-lambda-clasificar`) → desacopla y elimina `igw-image-classifier` → subredes y `vpc-image-classifier`.
2. **Qué necesitarás tener encendido si usas el modo `EC2` en la Práctica 3:**
   - Tanto `ec2-image-classifier` como `db-image-classifier` en estado activo/running dentro de **`vpc-image-classifier`**.
   - Adjunta la Lambda `Clasificar` a **`vpc-image-classifier`** usando las subredes **`subnet-private-1` y `subnet-private-2`** *(sin NAT Gateway necesario, porque solo accede a la IP privada de la EC2)*.
   - El servicio `image-classifier` escuchando en `0.0.0.0:8000`.
   - En `sg-ec2-api`, una regla de entrada **Custom TCP `8000`** cuyo origen sea el Security Group de `Clasificar` (`sg-lambda-clasificar`).
   - En la Lambda `Clasificar`, `API_BASE_URL = http://<IP_PRIVADA_EC2>:8000` (en el rango `10.0.1.x`) y al menos un `<IMAGE_ID>` ya registrado mediante `POST /images`.
