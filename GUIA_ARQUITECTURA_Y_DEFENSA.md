# Guía Completa de Arquitectura y Defensa — Prácticas 1 y 3 (AWS)

**Asignatura:** Infraestructuras y Servicios Cloud — Ciencia de Datos e Inteligencia Artificial (Curso 2026/2027)  
**Propósito:** Explicación integral y bilingüe (versión en español; consulta [ARCHITECTURE_AND_DEFENSE_GUIDE.md](ARCHITECTURE_AND_DEFENSE_GUIDE.md) para la versión idéntica en inglés) de **toda la arquitectura, cada tecnología, cada decisión de diseño y cada patrón de comunicación** para preparar la defensa oral con rigor técnico total.

> **Alcance garantizado:** Esta guía cubre absolutamente todas las tecnologías verificadas en el repositorio —desde los servicios serverless de AWS (`API Gateway`, `Lambda`, `SQS`, `SNS`, `CloudWatch`), la infraestructura base (`EC2`, `EBS`, `S3`, `RDS PostgreSQL`, `VPC`, `Security Groups`, `IAM/STS`), el stack backend y librerías Python (`FastAPI`, `Uvicorn`, `Pydantic v2`, `python-multipart`, `SQLAlchemy 2.0`, `psycopg2-binary`, `boto3`/`botocore` y stdlib), el pipeline de ML/visión por computador (`MobileNetV2`, `ONNX Runtime`, `Pillow`, `NumPy`, `ImageNet-1K`), el esquema SQL (`init-db.sql`), hasta la operación y verificación (`systemd`, `journalctl`, `swap`, `SSH/SCP`, `OpenAPI/Swagger`, `probar_api.sh` y `test_local_pipeline.py`).

---

## Tabla de contenidos

1. [Resumen ejecutivo y evolución (Práctica 1 → Práctica 3)](#1-resumen-ejecutivo-y-evolución-práctica-1--práctica-3)
   - [1.1. Modos de operación en la Práctica 3: `EC2` vs. `SIMULADO`](#11-modos-de-operación-en-la-práctica-3-ec2-vs-simulado)
   - [1.2. Diagrama maestro de la arquitectura extremo a extremo](#12-diagrama-maestro-de-la-arquitectura-extremo-a-extremo)
2. [Catálogo completo de tecnologías](#2-catálogo-completo-de-tecnologías)
   - [2.1. Servicios serverless y mensajería en AWS (Práctica 3)](#21-servicios-serverless-y-mensajería-en-aws-práctica-3)
   - [2.2. Infraestructura base, almacenamiento y base de datos en AWS (Práctica 1)](#22-infraestructura-base-almacenamiento-y-base-de-datos-en-aws-práctica-1)
   - [2.3. Redes y seguridad (VPC, subredes, Security Groups e IAM)](#23-redes-y-seguridad-vpc-subredes-security-groups-e-iam)
   - [2.4. Stack de aplicación backend y librerías Python (Prácticas 1 y 3)](#24-stack-de-aplicación-backend-y-librerías-python-prácticas-1-y-3)
   - [2.5. Pipeline de Machine Learning y visión por computador](#25-pipeline-de-machine-learning-y-visión-por-computador)
   - [2.6. Sistema operativo, DevOps, pruebas y verificación](#26-sistema-operativo-devops-pruebas-y-verificación)
3. [Patrones de comunicación y flujos extremo a extremo](#3-patrones-de-comunicación-y-flujos-extremo-a-extremo)
   - [3.1. Los 5 tramos de comunicación de la Práctica 3](#31-los-5-tramos-de-comunicación-de-la-práctica-3)
   - [3.2. Comunicaciones internas de la Práctica 1](#32-comunicaciones-internas-de-la-práctica-1)
   - [3.3. Diagrama de secuencia de una solicitud válida](#33-diagrama-de-secuencia-de-una-solicitud-válida)
   - [3.4. Los 3 caminos de error y semántica de reintentos](#34-los-3-caminos-de-error-y-semántica-de-reintentos)
   - [3.5. Trazabilidad distribuida mediante `task_id` y CloudWatch Logs Insights](#35-trazabilidad-distribuida-mediante-task_id-y-cloudwatch-logs-insights)
4. [Playbook de defensa oral](#4-playbook-de-defensa-oral)
   - [4.1. Guion estructurado de presentación (5 minutos)](#41-guion-estructurado-de-presentación-5-minutos)
   - [4.2. 16 preguntas de alta probabilidad y respuestas modelo](#42-16-preguntas-de-alta-probabilidad-y-respuestas-modelo)
   - [4.3. Gobierno de costes y ciclo de vida de los recursos](#43-gobierno-de-costes-y-ciclo-de-vida-de-los-recursos)

---

## 1. Resumen ejecutivo y evolución (Práctica 1 → Práctica 3)

El proyecto completo resuelve el mismo problema de negocio —**clasificar imágenes automáticamente con inteligencia artificial en la nube de AWS**— a través de dos etapas arquitectónicas complementarias:

| Dimensión | Práctica 1 — Núcleo de IA Síncrono | Práctica 3 — Pipeline Serverless Asíncrono |
| :--- | :--- | :--- |
| **Paradigma cloud** | **IaaS + PaaS** (`EC2` + `S3` + `RDS PostgreSQL`) | **Serverless orientado a eventos** (`API Gateway` + `Lambda` + `SQS` + `SNS` + `CloudWatch`) |
| **Experiencia del cliente** | Síncrona: el cliente envía la petición y **permanece bloqueado** esperando a que termine la descarga desde S3, la inferencia ONNX en CPU y el guardado en RDS. | Asíncrona: el cliente recibe inmediatamente **`HTTP 202 Accepted` con un `task_id`** y no espera a la inferencia. El resultado se publica como evento en `SNS`. |
| **Acoplamiento** | Alto (cliente acoplado directamente a la instancia EC2 y al tiempo de inferencia). | Bajo (desacoplamiento temporal con cola `SQS` y desacoplamiento de consumidores con `SNS` Pub/Sub). |
| **Tolerancia a picos y fallos** | Limitada a la capacidad CPU/RAM de la EC2 y riesgo de *timeouts* en el cliente. | Amortiguamiento elástico en `SQS`, reintentos automáticos en errores transitorios y escalado automático en `API Gateway`/`Lambda`. |
| **Rol en el sistema completo** | Expone almacenamiento persistente de imágenes (`POST /images`), consulta (`GET /images/{id}`, `GET /predictions`), prueba rápida (`POST /predict-test`) y el **motor privado de inferencia** (`POST /predict/{image_id}`). | **Envuelve y desacopla** la inferencia de la Práctica 1 para ofrecer una fachada pública resiliente (`POST /clasificaciones`), trazable de extremo a extremo con `task_id`. |

### 1.1. Modos de operación en la Práctica 3: `EC2` vs. `SIMULADO`

La función Lambda `Clasificar` decide en tiempo de ejecución cómo resolver la inferencia leyendo la variable de entorno **`API_BASE_URL`**:

- **Modo `EC2` (arquitectura completa integrada):** `API_BASE_URL` apunta a la dirección privada `http://<IP_PRIVADA_EC2>:8000` (sin `/predict` ni barra final). La Lambda `Clasificar` se adjunta a la **misma VPC** que la instancia EC2 de la Práctica 1 y realiza un `POST {API_BASE_URL}/predict/{image_id}` sobre red privada. La EC2 consulta RDS, descarga la imagen desde S3, ejecuta inferencia con MobileNetV2 ONNX en CPU, persiste la predicción en RDS y devuelve el JSON con `label`, `confidence` y `class_index`.
- **Modo `SIMULADO` (pruebas aisladas de la capa serverless):** `API_BASE_URL` vale exactamente `SIMULADO`. **Únicamente** se sustituye la llamada HTTP a EC2 por el retorno local `{"etiqueta": "gato"}`. Todo el resto de la infraestructura (**API Gateway, Lambda `Recibir`, SQS, Lambda `Procesar`, Lambda `Clasificar`, SNS y CloudWatch Logs**) se ejecuta al **100% de forma real en AWS**.

> **Nota para la defensa:** Destaca que ningún archivo ZIP en `Material_P3_Lambdas/paquetes/` necesita modificación para cambiar entre ambos modos; es **configuración externa mediante variables de entorno** (principio *12-Factor App*).

### 1.2. Diagrama maestro de la arquitectura extremo a extremo

```mermaid
flowchart LR
    C["Cliente (curl / Postman / probar_api.sh)"]

    subgraph P3_EDGE["Capa de entrada Serverless (AWS)"]
        APIGW["Amazon API Gateway (REST API Regional, api-clasificaciones, stage prod)"]
        REC["AWS Lambda: Recibir (Python 3.12, 10 s, fuera de VPC)"]
    end

    subgraph P3_ASYNC["Capa de mensajeria y eventos (AWS)"]
        SQS["Amazon SQS Standard (cola-clasificaciones, Visibility 60 s)"]
        PROC["AWS Lambda: Procesar (Python 3.12, 40 s, fuera de VPC)"]
        SNS["Amazon SNS Standard (tema-resultados-clasificacion)"]
        SUB["Suscriptores (Email / SQS auxiliar / Webhooks)"]
    end

    subgraph VPC_BOX["Amazon VPC (red privada compartida)"]
        CLAS["AWS Lambda: Clasificar (Python 3.12, 25 s, SG sg-lambda-clasificar)"]
        EC2["Amazon EC2 (ec2-image-classifier, FastAPI + Uvicorn + MobileNetV2 ONNX, SG sg-ec2-api)"]
        RDS["Amazon RDS PostgreSQL (db-image-classifier, BD image_classifier, SG sg-rds-postgres)"]
    end

    SIM["Modo SIMULADO (respuesta fija: etiqueta gato)"]
    S3["Amazon S3 (Bucket privado: uploads/image_id/filename)"]
    CW["Amazon CloudWatch (Logs Insights y Metricas EC2/RDS)"]

    C -->|"1. POST /clasificaciones (Sync HTTP)"| APIGW
    APIGW -->|"2. Lambda Proxy Integration"| REC
    REC -->|"3. HTTP 202 + task_id o HTTP 400"| C
    REC -->|"4. sqs:SendMessage (Async)"| SQS
    SQS -->|"5. Event Source Mapping"| PROC
    PROC -->|"6. lambda:Invoke RequestResponse (Sync)"| CLAS
    CLAS -->|"7a. POST /predict/image_id (TCP 8000, VPC)"| EC2
    CLAS -.->|"7b. Si API_BASE_URL=SIMULADO"| SIM
    EC2 -->|"Descargar imagen (boto3 HTTPS)"| S3
    EC2 -->|"Leer images / insertar predictions (TCP 5432 TLS)"| RDS
    C -.->|"Subida y consulta directa Lab 1 (HTTP 8000)"| EC2
    PROC -->|"8. sns:Publish evento JSON (Async Pub/Sub)"| SNS
    SNS -->|"9. Fan-out notificaciones"| SUB
    REC -.->|"Logs JSON"| CW
    PROC -.->|"Logs JSON"| CW
    CLAS -.->|"Logs JSON"| CW
    EC2 -.->|"Metricas y logs"| CW
    RDS -.->|"Metricas"| CW
```

---

## 2. Catálogo completo de tecnologías

Para cada tecnología se detalla: **(a) qué es**, **(b) cuál es su rol y configuración exacta en nuestro proyecto**, y **(c) por qué se eligió y cómo defenderla**.

### 2.1. Servicios serverless y mensajería en AWS (Práctica 3)

#### Amazon API Gateway (REST API, tipo Regional)
- **(a) Qué es:** Servicio gestionado de AWS para crear, publicar, asegurar, monitorizar y escalar APIs RESTful/HTTP sin gestionar servidores ni balanceadores.
- **(b) Rol y configuración en el proyecto:** API llamada **`api-clasificaciones`**, tipo **REST API** (clásica) con endpoint **Regional**, recurso **`/clasificaciones`**, método **`POST`**, desplegada en la etapa (**stage**) **`prod`**. Utiliza **Lambda Proxy Integration** activada hacia la función `Recibir`.
  - Con *Lambda Proxy Integration*, API Gateway no transforma manualmente el cuerpo ni los códigos HTTP: entrega el JSON completo del evento (incluyendo `event["body"]` y el indicador `event["isBase64Encoded"]`) a `Recibir.py`, y espera un diccionario con `{statusCode, headers, body}`.
- **(c) Por qué se eligió / cómo defenderlo:** Se usa **REST API** (no *HTTP API* ni *REST API Private*) porque el enunciado pide una API REST pública accesible desde clientes externos (`curl`, Postman, `probar_api.sh`) con control clásico de recursos, métodos, etapas (`prod`) e integración proxy estándar de AWS. Si no se activa *Lambda Proxy Integration*, `Recibir.py` recibe un evento distinto sin `body` y devuelve erróneamente `HTTP 400`.

#### AWS Lambda (FaaS — Function as a Service)
- **(a) Qué es:** Servicio de cómputo serverless que ejecuta código en respuesta a eventos, aprovisionando y escalando automáticamente la infraestructura con cobro por invocación y duración (milisegundos).
- **(b) Rol y configuración en el proyecto:** Tres funciones independientes desplegadas desde archivos `.zip` individuales en `Material_P3_Lambdas/paquetes/`, todas con:
  - **Runtime:** **`Python 3.12`**, arquitectura **`x86_64`**.
  - **Controlador (handler):** **`lambda_function.lambda_handler`**.
  - **Reutilización de contexto (*warm starts* vs. *cold starts*):** Los clientes `boto3` (`sqs = boto3.client("sqs")` en `Recibir.py`, y `funciones = boto3.client("lambda")` / `sns = boto3.client("sns")` en `Procesar.py`) están instanciados a **nivel de módulo** (fuera de `lambda_handler`). En un *cold start* AWS inicia el contenedor e importa módulos/clientes una vez; en invocaciones sucesivas (*warm reuse*) el cliente y el pool de conexiones HTTP TLS se reutilizan, reduciendo latencia.
  - **Funciones y responsabilidades:**
    1. **`Recibir`** (`Recibir.zip`, ~1.3 KB, timeout **`10 s`**, env **`QUEUE_URL`**, **sin VPC**): Decodifica Base64 si aplica, valida JSON e `image_id`, encola en SQS, registra `aceptada` y devuelve `202` + `task_id` (o `400`).
    2. **`Procesar`** (`Procesar.zip`, ~1.4 KB, timeout **`40 s`**, env **`TOPIC_ARN`** y opcional **`CLASSIFIER_FUNCTION`**, **sin VPC**): Se activa mediante un **Event Source Mapping** conectado a SQS (batch size `1` recomendado para trazas limpias, o `10` por defecto). Invoca síncronamente a `Clasificar`, gestiona errores y publica en SNS.
    3. **`Clasificar`** (`Clasificar.zip`, ~1.2 KB, timeout **`25 s`**, env **`API_BASE_URL`**, **en VPC solo si es modo `EC2`**): Resuelve la predicción (HTTP `POST /predict/{image_id}` con timeout interno de `15 s` o modo `SIMULADO`).
- **(c) Por qué se eligió / cómo defenderlo:** Separar el flujo en tres Lambdas pequeñas respeta el **principio de responsabilidad única (SRP)**, permite **mínimo privilegio por función** (en producción, cada función solo accede a sus recursos necesarios) y **aisla la configuración de red VPC** únicamente en `Clasificar`.

##### Cascada de *timeouts* (matemática crítica para la defensa)

| Componente | Timeout configurado | Relación obligatoria y razón técnica |
| :--- | :--- | :--- |
| **`Recibir`** (Lambda) | **`10 s`** | Solo valida JSON y llama a `sqs:SendMessage` (decenas de milisegundos). No espera inferencia. |
| **Llamada HTTP `Clasificar → EC2`** (`urlopen`) | **`15 s`** | Margen para que FastAPI descargue la imagen de S3, ejecute MobileNetV2 en CPU e inserte en RDS. |
| **`Clasificar`** (Lambda) | **`25 s`** | Mayor que los `15 s` de `urlopen` (`+10 s` de margen para arranque/red/serialización sin matar la función antes de capturar `HTTPError`). |
| **`Procesar`** (Lambda) | **`40 s`** | Mayor que los `25 s` de `Clasificar` (`+15 s` de margen para leer el evento SQS, invocar `Clasificar`, esperar respuesta y publicar en SNS). |
| **`cola-clasificaciones`** (SQS *Visibility Timeout*) | **`60 s`** | AWS exige que sea **`>=` al timeout de `Procesar`** (`60 s >= 40 s`). Evita errores al crear el *Event Source Mapping* y evita que otro worker coja el mismo mensaje mientras `Procesar` aún está ejecutándose. |

#### Amazon SQS (Simple Queue Service — Cola Standard)
- **(a) Qué es:** Servicio gestionado de colas de mensajes punto a punto que desacopla productores y consumidores de forma asíncrona y duradera.
- **(b) Rol y configuración en el proyecto:** Cola **Standard** llamada **`cola-clasificaciones`**, con **`Visibility timeout = 60 s`**. `Recibir` envía `{"image_id": imagen}` vía `sqs.send_message(...)`. AWS devuelve un `MessageId` único (UUID) que **se reutiliza como `task_id` global**. El *Event Source Mapping* de Lambda realiza *long polling* sobre SQS e invoca `Procesar` entregando cada mensaje en `event["Records"]` (`mensaje["messageId"]` y `mensaje["body"]`).
  - **Éxito:** si `Procesar` finaliza sin lanzar excepción, el *Event Source Mapping* borra automáticamente el mensaje de SQS (`DeleteMessage`).
  - **Fallo transitorio:** si `Procesar` lanza excepción (ej. `RuntimeError`), el mensaje **no se borra**; tras expirar el *Visibility Timeout* (`60 s`), vuelve a ser visible en la cola y SQS lo reintenta automáticamente.
- **(c) Por qué se eligió Standard y no FIFO / cómo defenderlo:**
  - **Requisito explícito:** `LEEME.txt` exige cola **Standard**.
  - **Técnico:** Las colas Standard ofrecen **rendimiento prácticamente ilimitado**, menor latencia y menor coste, con entrega *at-least-once* (al menos una vez) y orden *best-effort*. Para clasificar imágenes independientes, no se requiere orden estricto FIFO (que además impone límites de TPS más bajos y obliga a gestionar `MessageGroupId` y deduplicación).

#### Amazon SNS (Simple Notification Service — Tema Standard)
- **(a) Qué es:** Servicio gestionado de mensajería orientada a eventos con patrón **Publicación-Suscripción (Pub/Sub)** y capacidad de *fan-out* (difusión simultánea a múltiples suscriptores).
- **(b) Rol y configuración en el proyecto:** Tema **Standard** llamado **`tema-resultados-clasificacion`**. Cuando `Clasificar` retorna una predicción sin error, `Procesar` invoca `sns.publish(TopicArn=..., Message=json.dumps(resultado))` con:
  `{"task_id": ..., "image_id": ..., "modo": ..., "resultado": ...}`.
  SNS devuelve `sns_message_id`, que se registra en CloudWatch junto al `task_id`. Entre los suscriptores posibles figuran **Email** (con handshake obligatorio *Confirm subscription*), **colas SQS auxiliares**, **webhooks HTTP/HTTPS** u otras **funciones Lambda**.
- **(c) Por qué se eligió / cómo defenderlo:** `Procesar` no necesita conocer ni acoplarse a quién consume el resultado. Si mañana el equipo añade un servicio de auditoría, una alerta por correo o una actualización de dashboard, basta con **suscribirlo al tema SNS sin tocar una sola línea de `Procesar.py`**.

#### Amazon CloudWatch (Logs, Logs Insights y Métricas)
- **(a) Qué es:** Plataforma de observabilidad gestionada de AWS para logs centralizados, consultas estructuradas, métricas y alarmas.
- **(b) Rol y configuración en el proyecto:**
  - **CloudWatch Logs (Práctica 3):** Grupos creados automáticamente: **`/aws/lambda/Recibir`**, **`/aws/lambda/Procesar`** y **`/aws/lambda/Clasificar`**. Cada función emite **logs JSON estructurados** por `stdout` (`print(json.dumps(...))`) con los eventos `aceptada`, `procesando`, `clasificando`, `publicada` o `rechazada`.
  - **CloudWatch Logs Insights:** Permite lanzar una única consulta SQL-like sobre los **tres grupos de logs simultáneamente**, filtrando por el `task_id` exacto y ordenando cronológicamente (`sort @timestamp asc`).
  - **CloudWatch Metrics (Práctica 1):** Monitorización de la EC2 (`CPUUtilization`, `NetworkIn`, `NetworkOut`, *Status checks*) y de RDS (`DatabaseConnections`, `CPUUtilization`, `FreeableMemory`). Los logs de aplicación de FastAPI/Uvicorn en la EC2 se consultan mediante `journalctl -u image-classifier` (y opcionalmente pueden enviarse a CloudWatch Logs con `amazon-cloudwatch-agent`).
- **(c) Por qué se eligió / cómo defenderlo:** En sistemas asíncronos y distribuidos, la observabilidad no es opcional. Emitir JSON estructurado con un **`task_id` correlador** transforma logs dispersos de tres funciones en una traza auditable extremo a extremo.

---

### 2.2. Infraestructura base, almacenamiento y base de datos en AWS (Práctica 1)

#### Amazon EC2 (IaaS — Elastic Compute Cloud) y Amazon EBS
- **(a) Qué es:** Servidores virtuales en la nube (IaaS) con control completo sobre el sistema operativo, procesos y librerías. **Amazon EBS** (*Elastic Block Store*) proporciona el disco de bloques persistente.
- **(b) Rol y configuración en el proyecto:** Instancia **`ec2-image-classifier`** ejecutando **Ubuntu Server 24.04 LTS** (o `22.04 LTS`, `x86_64`), disco raíz **EBS `20 GiB gp3`** (los 8 GiB por defecto son justos al instalar `onnxruntime`, `numpy`, `Pillow` y el modelo de 14 MB).
  - **Tipo recomendado:** **`t3.small`** (2 vCPU, 2 GiB RAM) para evitar OOM (*Out Of Memory*). Alternativa si la cuenta limita a `t3.micro`/`t2.micro` (1 GiB RAM): añadir un **archivo swap de 2 GiB** en Linux.
  - **Dualidad IP:** **IPv4 Pública** (acceso SSH y pruebas externas/Swagger de la Práctica 1) e **IPv4 Privada** (comunicación interna segura desde la Lambda `Clasificar` en la Práctica 3).
  - **Acceso SSH:** Par de claves RSA (`.pem`) protegido con `chmod 400`.
- **(c) Por qué se eligió / cómo defenderlo:** Permite ejecutar de forma controlada el entorno Python persistente con el modelo `MobileNetV2` cargado en memoria RAM (sin latencia de descarga de modelo en cada invocación), cumpliendo los requisitos de la Práctica 1 y actuando como backend privado en la Práctica 3.

#### Amazon S3 (Simple Storage Service — Almacenamiento de objetos)
- **(a) Qué es:** Almacenamiento de objetos altamente escalable con **99.999999999% (11 nueves) de durabilidad**, acceso HTTP/HTTPS mediante API REST y pago por GB.
- **(b) Rol y configuración en el proyecto:** Bucket privado (`p1-imagenes-clasificador-...`) con **`Block all public access`** activado y **`ACLs disabled`**. Las imágenes se almacenan siguiendo el patrón determinista y libre de colisiones **`uploads/{image_id}/{filename}`** (construido en `app/storage.py` con `build_s3_key()`). La API usa `boto3` para `put_object` (guardando también el `ContentType`) y `get_object`.
- **(c) Por qué se eligió / cómo defenderlo:** **Nunca** deben guardarse archivos binarios grandes (imágenes) como *BLOBs* dentro de PostgreSQL ni en el disco local efímero de la EC2:
  - En **disco local** se pierden si falla o se reemplaza la instancia y no se comparten si la API escala horizontalmente.
  - En **PostgreSQL** disparan el tamaño de los backups, degradan la caché de RAM y encarecen el almacenamiento.
  - En **S3** son duraderos, baratos, privados por defecto, accesibles por IAM y permiten escalar la capa de cómputo de forma *stateless*.

#### Amazon RDS for PostgreSQL (PaaS — Relational Database Service)
- **(a) Qué es:** Base de datos relacional PostgreSQL gestionada por AWS (automatiza parches, copias de seguridad, monitoreo y mantenimiento del motor).
- **(b) Rol y configuración en el proyecto:** Instancia **`db-image-classifier`** (PostgreSQL 15 o 16, `db.t3.micro` o `db.t4g.micro`), base de datos inicial **`image_classifier`**, **`Public access: No`**, Security Group **`sg-rds-postgres`**, conexiones cifradas con **TLS/SSL (`sslmode=require`)**.
- **(c) Por qué se eligió / cómo defenderlo:** Reduce carga operativa frente a instalar PostgreSQL manualmente dentro de la EC2, desacopla los datos del ciclo de vida del servidor de aplicación y garantiza persistencia ACID e integridad referencial para las tablas `images` y `predictions`.

---

### 2.3. Redes y seguridad (VPC, subredes, Security Groups e IAM)

#### Amazon VPC (Virtual Private Cloud) y consistencia de región
- **(a) Qué es:** Red virtual lógicamente aislada dentro de AWS donde se despliegan recursos como EC2, RDS y (opcionalmente) ENIs de Lambda, con control total sobre subredes, tablas de enrutamiento y cortafuegos.
- **(b) Rol y configuración en el proyecto:** Desplegamos una **VPC propia llamada `vpc-image-classifier` (`10.0.0.0/16`)** con **Enable DNS hostnames** y **Enable DNS resolution** activados (obligatorio para resolver el endpoint privado de RDS), compartida por `ec2-image-classifier`, `db-image-classifier` y (en modo `EC2`) la Lambda `Clasificar`:
  - **`subnet-public-1` (`10.0.1.0/24`, AZ `a`):** aloja la EC2 (`Auto-assign public IPv4`). Asociada a **`rtb-public`** (`10.0.0.0/16 → local` y `0.0.0.0/0 → igw-image-classifier`).
  - **`subnet-private-1` (`10.0.10.0/24`, AZ `a`) y `subnet-private-2` (`10.0.11.0/24`, AZ `b`):** subredes aisladas agrupadas en **`db-subnet-group-private`** (2 AZs, obligatorio para RDS) y usadas también por las ENIs de `Clasificar`. Asociadas a **`rtb-private`** (**solo** `10.0.0.0/16 → local`, sin ruta `0.0.0.0/0`).
  - **`igw-image-classifier`:** Internet Gateway adjuntado a `vpc-image-classifier` para dar conectividad entrante/saliente a la EC2 en `subnet-public-1`.
  - **Sin NAT Gateway (ahorro ~32 $/mes):** EC2 sale por el IGW directamente, RDS no necesita Internet y `Clasificar` solo habla con la IP privada de EC2 (`10.0.1.x:8000`) por la ruta `local`. *(Opcional y gratuito: un **S3 Gateway VPC Endpoint** en `rtb-public` mantiene el tráfico EC2 → S3 dentro de la red troncal de AWS.)*
  - **Detalle crítico verificado en el código:** En `app/config.py`, `AWS_REGION` tiene valor por defecto **`eu-west-1`**. Si despliegas en `us-east-1` (habitual en AWS Academy) sin exportar explícitamente `AWS_REGION=us-east-1`, `boto3` en la EC2 apuntará a una región equivocada al acceder a S3.

#### Estrategia de conexión VPC para las funciones Lambda (punto clave de defensa)
- **SOLO `Clasificar` se conecta a la VPC** (en modo `EC2`), en `subnet-private-1` y `subnet-private-2`. AWS le asigna interfaces de red virtuales (**Hyperplane ENIs**) en las subredes elegidas para alcanzar la **IP privada** (`10.0.1.x`) de la instancia EC2. `Clasificar` **no utiliza `boto3`** ni llama a ningún servicio público de AWS; solo hace HTTP directo hacia EC2.
- **`Recibir` y `Procesar` DEBEN permanecer fuera de la VPC (*VPC: None*).** ¿Por qué? Porque necesitan invocar endpoints públicos de AWS (`sqs:SendMessage`, `lambda:InvokeFunction`, `sns:Publish`). Si se colocan dentro de una VPC sin salida por **NAT Gateway** ni **VPC Interface Endpoints** (PrivateLink), las llamadas de `boto3` quedan bloqueadas y terminan en *timeout*. Además, dejarlas fuera evita costes de NAT Gateway y mantiene la latencia de arranque mínima.

#### Security Groups (cortafuegos virtuales con estado / *stateful*) y encadenamiento
En lugar de abrir puertos a rangos de IP fijos o a `0.0.0.0/0`, aplicamos **encadenamiento de Security Groups** (referenciando el *ID* del SG origen):

| Security Group | Adjunto a | Reglas de entrada (*Inbound*) | Reglas de salida (*Outbound*) |
| :--- | :--- | :--- | :--- |
| **`sg-lambda-clasificar`** | Lambda `Clasificar` (modo `EC2`) | Ninguna (Lambda no recibe tráfico entrante TCP directo). | TCP `8000` hacia `sg-ec2-api` (o `All traffic` por defecto). |
| **`sg-ec2-api`** | Instancia EC2 | TCP `22` (SSH) desde `My IP`.<br>TCP `8000` (API) desde `My IP` / `0.0.0.0/0` (pruebas Lab 1) **y específicamente desde `sg-lambda-clasificar`** (Lab 3). | `All traffic` (`0.0.0.0/0`) para acceder a S3, RDS, `apt` y `pip`. |
| **`sg-rds-postgres`** | RDS PostgreSQL | TCP `5432` (PostgreSQL) **ÚNICAMENTE desde `sg-ec2-api`** (nunca desde Internet). | Por defecto (no inicia conexiones salientes). |

- **Ventaja clave de referenciar Security Groups:** Las IPs privadas pueden cambiar si una instancia se reemplaza o si Lambda escala creando nuevas ENIs. Al referenciar `sg-lambda-clasificar` y `sg-ec2-api`, AWS actualiza dinámicamente las reglas de filtrado por identidad lógica de red.

#### Diagrama de topología de red y seguridad

```mermaid
flowchart TB
    EXT["Internet / Cliente / Swagger UI"]
    AWS_PUB["Endpoints gestionados AWS (SQS / Lambda / SNS / S3 / CloudWatch)"]

    subgraph OUTSIDE["Fuera de VPC (AWS Managed Network)"]
        APIGW_N["API Gateway (Regional HTTPS)"]
        REC_N["Lambda: Recibir"]
        PROC_N["Lambda: Procesar"]
    end

    subgraph VPC_N["vpc-image-classifier (10.0.0.0/16, DNS enabled)"]
        IGW_N["Internet Gateway (igw-image-classifier)"]
        subgraph SUB_PUB["subnet-public-1 (AZ a, 10.0.1.0/24, rtb-public: 0.0.0.0/0 -> IGW)"]
            EC2_N["EC2: ec2-image-classifier (SG: sg-ec2-api, IP Pub + IP Priv)"]
        end
        subgraph SUB_PRIV["subnet-private-1 (AZ a, 10.0.10.0/24) y subnet-private-2 (AZ b, 10.0.11.0/24, rtb-private: solo local)"]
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
    AWS_PUB -->|"Invoca"| CLAS_N
    CLAS_N -->|"HTTP TCP 8000 (permitido por sg-lambda-clasificar, ruta local)"| EC2_N
    EC2_N -->|"TCP 5432 TLS (permitido SOLO por sg-ec2-api, ruta local)"| RDS_N
    EC2_N -->|"boto3 HTTPS (s3:PutObject / s3:GetObject, via IGW)"| AWS_PUB
```

#### AWS IAM (Identity & Access Management) y credenciales temporales STS
- **(a) Qué es:** Sistema de control de identidad y acceso de AWS que regula **quién** (principal) puede hacer **qué** (acción) sobre **qué recurso**.
- **(b) Rol y configuración en el proyecto:** **Arquitectura 100% libre de credenciales estáticas**. No existe ningún `AWS_ACCESS_KEY_ID` ni `AWS_SECRET_ACCESS_KEY` en el código fuente, en variables de entorno ni en capturas.
  - **En AWS Academy (Learner Lab):** las Lambdas usan el rol preexistente **`LabRole`** y la instancia EC2 usa el perfil de instancia **`LabInstanceProfile`**. En ambos casos, `boto3` obtiene automáticamente **credenciales temporales rotadas por AWS STS** (*Security Token Service*) desde el entorno de ejecución / metadata de instancia.
  - **En una cuenta estándar de producción (mínimo privilegio):**
    - `Recibir`: `AWSLambdaBasicExecutionRole` + `sqs:SendMessage` sobre el ARN de `cola-clasificaciones`.
    - `Procesar`: `AWSLambdaBasicExecutionRole` + `AWSLambdaSQSQueueExecutionRole` (`sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes`) + `lambda:InvokeFunction` sobre `Clasificar` + `sns:Publish` sobre el ARN de `tema-resultados-clasificacion`.
    - `Clasificar`: `AWSLambdaBasicExecutionRole` + (si modo `EC2`) `AWSLambdaVPCAccessExecutionRole` para gestionar ENIs en la VPC.
    - EC2 (`LabInstanceProfile` equivalente): `s3:PutObject` y `s3:GetObject` restringidos exclusivamente a `arn:aws:s3:::<BUCKET>/uploads/*`.

---

### 2.4. Stack de aplicación backend y librerías Python (Prácticas 1 y 3)

#### Python 3.12 y entornos virtuales (`venv`)
- runtime estándar tanto en AWS Lambda (`Python 3.12`) como en la instancia EC2 (`python3 -m venv .venv`), aislando dependencias del sistema operativo Ubuntu para evitar conflictos con paquetes globales de `apt`.

#### Librería estándar de Python en las Lambdas (cero dependencias externas)
- Los tres paquetes (`Recibir.zip`, `Procesar.zip`, `Clasificar.zip`) pesan **~1.2–1.4 KB** cada uno porque **no empaquetan librerías de terceros**:
  - `json`, `os`: serialización/deserialización JSON y lectura de variables de entorno (`QUEUE_URL`, `TOPIC_ARN`, `CLASSIFIER_FUNCTION`, `API_BASE_URL`).
  - `base64` (`validate=True` en `Recibir.py`): decodifica cuerpos marcados con `isBase64Encoded: true` enviados por API Gateway.
  - `re` (`Recibir.py`): valida `image_id` con la expresión regular `^[a-zA-Z0-9_-]{1,128}$`.
  - `urllib.request`, `urllib.parse.quote`, `urllib.error.HTTPError` (`Clasificar.py`): realiza el `POST` HTTP hacia EC2 usando únicamente la librería estándar en lugar de `requests` (evitando añadir megabytes de dependencias innecesarias y *cold starts* más lentos).

#### `boto3` y `botocore` (AWS SDK para Python)
- Usado en `Recibir.py` (`sqs`), `Procesar.py` (`lambda`, `sns`) y en `app/storage.py` de la Práctica 1 (`s3`, cacheado como singleton con `@lru_cache`).
- En `app/main.py`, las excepciones `BotoCoreError`, `ClientError` y `NoCredentialsError` se traducen explícitamente en **`HTTP 502 Bad Gateway`** (`_aws_error`), diferenciando correctamente un fallo de dependencia externa (S3) de un error del cliente (`400`) o un error interno de inferencia (`500`).

#### FastAPI (framework web ASGI)
- Framework moderno de alto rendimiento basado en *type hints* de Python. En `app/main.py` expone los **7 endpoints** de la Práctica 1:
  1. `GET /health` — Comprueba conectividad real a PostgreSQL (`SELECT 1`) y presencia de `S3_BUCKET`. Devuelve `status: "ok"` o `"degraded"`.
  2. `POST /predict-test` — Inferencia rápida por `multipart/form-data` **sin** usar S3 ni RDS (valida que FastAPI + ONNX funcionan).
  3. `POST /images` — Valida la imagen, genera UUIDv4, sube a S3 (`uploads/{image_id}/{filename}`) y persiste metadatos en `images` (`HTTP 201 Created`).
  4. `GET /images/{image_id}` — Devuelve metadatos de la imagen (`404` si no existe).
  5. `POST /predict/{image_id}` — Busca la imagen en RDS, descarga los bytes desde S3, ejecuta MobileNetV2 ONNX en CPU y persiste el resultado en `predictions` (`HTTP 201 Created`). Este es el endpoint que consume la Lambda `Clasificar`.
  6. `GET /predictions/{prediction_id}` — Consulta una predicción concreta (`404` si no existe).
  7. `GET /predictions?limit=10` — Lista las últimas predicciones ordenadas por `created_at DESC` (`limit` acotado entre `1` y `100` con `Query(ge=1, le=100)`).
- **Detalles técnicos clave de FastAPI en nuestro código:**
  - **Inyección de dependencias (`Depends(get_db)`):** abre y cierra una sesión SQLAlchemy por petición.
  - **Hook `lifespan` (`@asynccontextmanager`):** si `CREATE_TABLES_ON_STARTUP=true`, ejecuta `Base.metadata.create_all(bind=engine)` al arrancar; en despliegue normal se deja `false` porque el esquema se inicializa de forma controlada con `init-db.sql`.
  - **Concurrencia `async def` vs. `def`:** los endpoints con I/O de lectura de ficheros (`POST /images`, `POST /predict-test`) son `async def` (`await file.read()`), mientras que los que realizan llamadas bloqueantes a SQLAlchemy/S3/ONNX (`GET /health`, `POST /predict/{image_id}`, etc.) son `def` normales para que FastAPI los ejecute en su *threadpool* sin bloquear el *event loop*.
  - **Autogeneración de documentación:** expone **OpenAPI 3.0.3** (`/openapi.json`) y **Swagger UI** (`/docs`) automáticamente, además del contrato estático `swagger/openapi.yaml`.

#### Uvicorn (`uvicorn[standard]`)
- Servidor **ASGI** (*Asynchronous Server Gateway Interface*) encargado de ejecutar `app.main:app`. Se arranca escuchando en **`--host 0.0.0.0 --port 8000`**.
- **Por qué `0.0.0.0` es crítico:** si Uvicorn escuchase en `127.0.0.1`, solo aceptaría tráfico de la propia máquina (*loopback*); tanto las peticiones externas de la Práctica 1 como las peticiones privadas de la Lambda `Clasificar` (Práctica 3) serían rechazadas.

#### Pydantic v2 (`app/schemas.py`)
- Valida entradas y serializa respuestas JSON automáticamente (y alimenta el esquema OpenAPI).
- Usa `ConfigDict(from_attributes=True)` para mapear directamente objetos ORM de SQLAlchemy (`ImageRecord`, `PredictionRecord`) a JSON, y `Field(ge=0.0, le=1.0)` para garantizar que `confidence` esté siempre en `[0, 1]`.

#### `python-multipart`
- Dependencia obligatoria en FastAPI para parsear cuerpos **`multipart/form-data`** en los endpoints `POST /images` y `POST /predict-test` (`UploadFile`, `File`).

#### SQLAlchemy 2.0 (ORM & Core) + `psycopg2-binary`
- **`psycopg2-binary`**: driver C nativo de PostgreSQL para Python.
- **`SQLAlchemy 2.0`** (`app/database.py`, `app/models.py`):
  - `create_engine(settings.database_url, pool_pre_ping=True)`: el flag `pool_pre_ping=True` verifica que una conexión del *pool* sigue viva antes de usarla, recuperándose automáticamente de cortes de red o reinicios de RDS.
  - `sessionmaker(bind=engine, autoflush=False, autocommit=False)` + generador `get_db()` con bloque `try / yield / finally: db.close()` para evitar fugas de conexiones en RDS (`DatabaseConnections`).
  - Modelos declarativos modernos con `DeclarativeBase`, anotaciones tipadas `Mapped[...]` / `mapped_column(...)` y `relationship(..., cascade="all, delete-orphan")`.
  - En `app/main.py`, `db.rollback()` protege la transacción si falla el `commit`, y `text("SELECT 1")` comprueba la salud real de la base de datos en `/health`.
  - En `app/config.py`, `urllib.parse.quote_plus()` codifica caracteres especiales (`@`, `/`, `:`, `#`) en usuario/contraseña cuando se construye la URI desde variables `POSTGRES_*`.

#### Esquema relacional PostgreSQL (`init-db.sql`) y `psql`
- `psql` es el cliente CLI de PostgreSQL instalado en la EC2 para ejecutar `init-db.sql` sobre RDS y verificar tablas (`\dt`) y filas (`SELECT`).
- Diseño de las dos tablas:
  - **`images`**: PK `id VARCHAR(36)` (UUIDv4), `filename`, `content_type`, `s3_bucket`, `s3_key VARCHAR(1024) UNIQUE`, `upload_date TIMESTAMPTZ DEFAULT NOW()`.
  - **`predictions`**: PK `id VARCHAR(36)` (UUIDv4), FK `image_id REFERENCES images(id) ON DELETE CASCADE`, `label`, `confidence DOUBLE PRECISION CHECK (confidence >= 0 AND confidence <= 1)`, `class_index INTEGER`, `created_at TIMESTAMPTZ DEFAULT NOW()`.
  - **Índices B-tree:** `idx_predictions_image_id` (acelera joins y borrados en cascada por imagen) e `idx_predictions_created_at ON predictions(created_at DESC)` (optimiza directamente la consulta `GET /predictions?limit=N` ordenada de más reciente a más antigua).

```mermaid
erDiagram
    IMAGES ||--o{ PREDICTIONS : "has many (ON DELETE CASCADE)"

    IMAGES {
        varchar_36 id PK "UUIDv4"
        varchar_255 filename "Nombre saneado"
        varchar_100 content_type "MIME image/*"
        varchar_255 s3_bucket "Bucket privado"
        varchar_1024 s3_key UK "uploads/image_id/filename"
        timestamptz upload_date "DEFAULT NOW()"
    }

    PREDICTIONS {
        varchar_36 id PK "UUIDv4"
        varchar_36 image_id FK "REFERENCES images(id)"
        varchar_255 label "Etiqueta humana ImageNet"
        double_precision confidence "CHECK 0 <= c <= 1"
        integer class_index "Indice 0..999"
        timestamptz created_at "DEFAULT NOW()"
    }
```

---

### 2.5. Pipeline de Machine Learning y visión por computador

Implementado en `app/inference.py`, `app/utils.py` y `model/`.

#### MobileNetV2 (ONNX Model Zoo, Apache 2.0, ~14 MB)
- **(a) Qué es:** Red neuronal convolucional (CNN) ligera diseñada para eficiencia en CPU/dispositivos con recursos limitados mediante *depthwise separable convolutions* y *inverted residual blocks*.
- **(b) Rol en el proyecto:** Archivo `model/mobilenetv2.onnx` (**14 MB**) preentrenado en **ImageNet-1K** (**1.000 clases** listadas en `model/labels.txt`, 31 KB). La función `_human_label()` limpia los identificadores *synset* de WordNet (ej. `n01443537 goldfish, Carassius auratus` → `goldfish, Carassius auratus`).
- **(c) Por qué se eligió / cómo defenderlo:** Ofrece un excelente compromiso entre precisión (1.000 clases reales) y bajo coste computacional/memoria, permitiendo ejecutar inferencia en segundos o milisegundos **en una CPU económica de EC2 sin necesidad de GPUs** (cuyo coste sería desproporcionado para esta carga).

#### ONNX y ONNX Runtime (`onnxruntime`, `CPUExecutionProvider`)
- **ONNX** (*Open Neural Network Exchange*) es un formato estándar e independiente del framework de entrenamiento; **ONNX Runtime** es un motor de inferencia optimizado en C++.
- Evita instalar `PyTorch` o `TensorFlow` (cientos de MB o GB) en la EC2.
- En `load_session()` se fija **`intra_op_num_threads = 1`** para evitar contención/sobresuscripción de hilos en instancias pequeñas (`t3.micro`/`t3.small` con 1–2 vCPU).
- Tanto `load_session()` como `load_labels()` usan el decorador **`@lru_cache`** para cargar el modelo de 14 MB y el archivo de etiquetas **una sola vez** por proceso Uvicorn (patrón singleton), en lugar de recargarlos en cada petición HTTP.

#### Pillow (`PIL.Image`, `ImageOps`) y NumPy (`numpy`) — Preprocesado y postprocesado exactos
El pipeline tensorial en `preprocess_image()` y `predict_image()` es:
1. **Validación estructural (`app/utils.py`):** `Image.open(BytesIO(content)).verify()` confirma que los bytes representan una imagen real y no un binario malicioso o corrupto renombrado a `.jpg`.
2. **Conversión y recorte (`Pillow`):** `.convert("RGB")` (elimina canal alfa de PNG o escala de grises) y `ImageOps.fit(..., (224, 224), method=BILINEAR, centering=(0.5, 0.5))` (mantiene la relación de aspecto mediante recorte central antes de redimensionar, evitando deformar el objeto).
3. **Escalado y normalización ImageNet (`NumPy`):**
   - `uint8 [0, 255]` → `float32 [0, 1]` dividiendo por `255.0`.
   - Normalización por canal: `(x - mean) / std` con `mean = [0.485, 0.456, 0.406]` y `std = [0.229, 0.224, 0.225]`.
4. **Reordenamiento de dimensiones (`NumPy`):**
   - Transposición de **`HWC → CHW`** (`(224, 224, 3)` → `(3, 224, 224)`).
   - Inserción de dimensión de lote (*batch*) **`CHW → NCHW`** (`(1, 3, 224, 224)`), formato estándar que espera ONNX/MobileNetV2.
5. **Inferencia y Softmax numéricamente estable (`NumPy`):**
   - `session.run(None, {input_name: input_tensor})` devuelve 1.000 *logits* crudos.
   - `softmax()` convierte los logits a `float64`, **resta `np.max(scores)`** para evitar desbordamiento exponencial (*overflow*), aplica `exp` y normaliza dividiendo por la suma.
   - `np.argmax(probabilities)` selecciona `class_index`, `confidence` y `label`.

#### Validaciones de entrada y detalles de seguridad en el código
- **`Recibir.py`:**
  - Comprueba JSON válido tras decodificación Base64 opcional (`validate=True`).
  - Verifica **`type(imagen) not in (str, int)`** en lugar de `isinstance(...)`. En Python **`bool` es subclase de `int`** (`isinstance(True, int) == True`), por lo que usar `type(...)` bloquea correctamente payloads como `{"image_id": true}`!
  - Aplica `re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", str(imagen))`, bloqueando inyecciones de ruta (`bad/id`), espacios y payloads excesivamente largos.
- **`Clasificar.py`:**
  - Aplica **`urllib.parse.quote(str(imagen), safe="")`** al construir `/predict/{identificador}` (defensa en profundidad frente a *path injection*).
- **`app/utils.py`:**
  - `generate_id()` genera UUIDv4 aleatorios (no predecibles).
  - `safe_filename()` usa `Path(filename).name` (evita *path traversal* tipo `../../etc/passwd`) y sanea caracteres especiales con regex `[^A-Za-z0-9._-]+`.
  - `validate_image_bytes()` rechaza ficheros vacíos, mayores a **`MAX_UPLOAD_SIZE_MB` (10 MB por defecto)**, sin cabecera MIME `image/*` o que fallen `Image.verify()`.

---

### 2.6. Sistema operativo, DevOps, pruebas y verificación

| Tecnología / Artefacto | Rol exacto en el proyecto | Por qué es importante para la defensa |
| :--- | :--- | :--- |
| **`systemd`** (`image-classifier.service`) | Mantiene la API FastAPI/Uvicorn corriendo en segundo plano tras cerrar la sesión SSH, con `Restart=always`, `RestartSec=5` y `EnvironmentFile=/etc/image-classifier.env` protegido con **`chmod 600`**. | Garantiza disponibilidad continua del servicio en EC2 y protege las variables sensibles (contraseña de RDS) frente a otros usuarios del sistema. |
| **`journalctl`** | Consulta los logs de salida estándar y error del servicio `image-classifier` (`sudo journalctl -u image-classifier -n 50 --no-pager`). | Evidencia local inmediata de arranque, peticiones HTTP y errores de Uvicorn en la instancia EC2. |
| **`run.sh`** | Script de arranque con `set -euo pipefail`, valores por defecto (`0.0.0.0:8000`) y **`exec python -m uvicorn ...`**. | El uso de `exec` reemplaza el proceso shell por Uvicorn, permitiendo que `systemd` envíe señales (`SIGTERM`) directamente al servidor Python. |
| **Linux Swapfile (`2 GB`)** | Espacio de intercambio en disco (`fallocate`, `chmod 600`, `mkswap`, `swapon`, `/etc/fstab`) para instancias con 1 GiB de RAM (`t3.micro`/`t2.micro`). | Previene que el *OOM Killer* de Linux mate `pip install` o la carga de `onnxruntime`. |
| **SSH y SCP** | Administración remota cifrada y subida de código a EC2 usando clave RSA `.pem` (`chmod 400`). | Evita abrir contraseñas SSH y protege el acceso administrativo desde `My IP`. |
| **OpenAPI 3.0.3 y Swagger UI** | Contrato de API estático (`swagger/openapi.yaml`) y dinámico (`/openapi.json`, `/docs`). | Facilita pruebas interactivas, integración entre equipos y verificación de contratos de entrada/salida. |
| **`probar_api.sh`** | Script automatizado en Bash (`set -euo pipefail`) con `curl`, `awk`, `sed` y `python3`. | Ejecuta de forma reproducible las **dos pruebas mínimas** contra AWS: Prueba 1 (`HTTP 202`, extrae `task_id` e imprime el filtro exacto de CloudWatch) y Prueba 2 (`{}`, verifica `HTTP 400`). |
| **`test_local_pipeline.py`** | Verificador local extremo a extremo **sin modificar las Lambdas ni tocar AWS**. Usa `importlib.util`, un `boto3` simulado (`FakeAWSState`), `http.server.ThreadingHTTPServer` simulando EC2 (`/predict/42` → 200, resto → 404), payload Base64 y captura de `stdout` (`contextlib.redirect_stdout`). | Valida los **4 escenarios críticos** antes del despliegue: (1a) válido en `SIMULADO`, (1b) válido en `EC2` + Base64, (1c) rechazo `404` de EC2 sin publicar en SNS, y (2) 4 casos inválidos `HTTP 400` con 0 mensajes SQS. |

---

## 3. Patrones de comunicación y flujos extremo a extremo

> **Criterio clave de evaluación (PDF Práctica 3):** *"Capacidad para identificar y explicar las formas de comunicación utilizadas."*

### 3.1. Los 5 tramos de comunicación de la Práctica 3

| # | Tramo | Servicios implicados | Patrón de comunicación | Sincronía | Explicación técnica |
| :---: | :--- | :--- | :--- | :---: | :--- |
| **1** | Cliente → API Gateway → `Recibir` | API Gateway (REST) + Lambda | **Petición-Respuesta HTTP/REST** (Lambda Proxy) | **Síncrona** | El cliente espera brevemente a que `Recibir` valide el cuerpo, encole en SQS y responda `202 Accepted` con `task_id` (o `400 Bad Request`). No espera la inferencia. |
| **2** | `Recibir` → SQS → `Procesar` | Amazon SQS + Lambda | **Cola de mensajes punto a punto** (*Event Source Mapping*) | **Asíncrona** | Desacopla la recepción del procesamiento. `Recibir` termina tras `sqs:SendMessage`; Lambda sondea SQS y entrega cada mensaje a `Procesar` preservando el `MessageId` como `task_id`. |
| **3** | `Procesar` → `Clasificar` | AWS Lambda → AWS Lambda | **Invocación directa entre funciones** (`RequestResponse`) | **Síncrona** | `Procesar` ejecuta `lambda.invoke(..., InvocationType="RequestResponse")` pasando `{"task_id", "image_id"}` y espera el JSON devuelto (`modo` + `resultado` o `error`). |
| **4** | `Clasificar` → EC2 (modo `EC2`) | Lambda (VPC) → EC2 FastAPI | **HTTP interno en red privada** (`POST /predict/{image_id}`) | **Síncrona** | Petición HTTP con `timeout=15 s` por la red privada de la VPC hacia la API de la Práctica 1. En modo `SIMULADO` se omite la red y se retorna `{"etiqueta": "gato"}`. |
| **5** | `Procesar` → SNS → Suscriptores | Amazon SNS | **Publicación-Suscripción (Pub/Sub)** orientada a eventos | **Asíncrona** | Si no hubo error, `Procesar` publica el evento JSON en `tema-resultados-clasificacion`. Todos los suscriptores (Email, SQS, webhooks) lo reciben desacoplados. |

### 3.2. Comunicaciones internas de la Práctica 1

| Tramo | Servicios implicados | Protocolo / mecanismo | Sincronía |
| :--- | :--- | :--- | :---: |
| Cliente (o `Clasificar`) → EC2 | FastAPI + Uvicorn | **HTTP/REST** (puerto `8000`, `multipart/form-data` para subir imágenes o `POST` sin cuerpo para `/predict/{image_id}`). | Síncrona |
| EC2 → S3 | `boto3` (`put_object`, `get_object`) | **HTTPS / API REST de AWS** (autenticado con rol IAM temporal vía STS). | Síncrona |
| EC2 → RDS PostgreSQL | SQLAlchemy + `psycopg2-binary` | **TCP `5432` (protocolo nativo PostgreSQL sobre TLS/SSL)** dentro de la red privada VPC. | Síncrona |

### 3.3. Diagrama de secuencia de una solicitud válida

```mermaid
sequenceDiagram
    autonumber
    actor C as Cliente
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
    REC->>REC: Validar JSON e image_id (regex, no bool)
    REC->>SQS: send_message({"image_id": "42"})
    SQS-->>REC: MessageId (= task_id)
    REC->>CW: Log JSON {"evento":"aceptada","task_id",...}
    REC-->>APIGW: HTTP 202 {"task_id": ...}
    APIGW-->>C: HTTP 202 Accepted (cliente liberado)

    Note over SQS,PROC: Procesamiento asincrono (desacoplado)
    SQS->>PROC: Event Source Mapping (Records[0], messageId=task_id)
    PROC->>CW: Log JSON {"evento":"procesando","task_id",...}
    PROC->>CLAS: lambda.invoke RequestResponse {"task_id","image_id"}
    CLAS->>CW: Log JSON {"evento":"clasificando","task_id","modo":"EC2"}

    alt Modo EC2
        CLAS->>EC2: POST /predict/42 (timeout 15 s)
        EC2->>RDS: SELECT image metadata
        EC2->>S3: get_object(uploads/42/...)
        EC2->>EC2: Inferencia MobileNetV2 ONNX (CPU)
        EC2->>RDS: INSERT INTO predictions
        EC2-->>CLAS: HTTP 201 {label, confidence, class_index}
    else Modo SIMULADO
        CLAS->>CLAS: Retornar {"etiqueta": "gato"}
    end

    CLAS-->>PROC: {"modo": ..., "resultado": ...}
    PROC->>SNS: publish(TopicArn, {task_id, image_id, modo, resultado})
    SNS-->>PROC: sns_message_id
    PROC->>CW: Log JSON {"evento":"publicada","task_id","sns_message_id",...}
    PROC-->>SQS: Fin sin error (borra mensaje)
```

### 3.4. Los 3 caminos de error y semántica de reintentos

Distinguir **errores de validación**, **errores permanentes de dominio** y **errores transitorios de infraestructura** es una señal de madurez arquitectónica en la defensa:

1. **Error de entrada del cliente (`{}`, JSON malformado, `image_id` con `/` o booleano):**
   - `Recibir` devuelve inmediatamente **`HTTP 400 Bad Request`**.
   - **Impacto aguas abajo:** **0** logs de `aceptada`, **0** mensajes en SQS, **0** invocaciones de `Procesar` o `Clasificar`, **0** publicaciones en SNS. Ahorra cómputo y protege la cola frente a basura.
2. **Error permanente de dominio en modo `EC2` (EC2 responde `HTTP 400`, `404` o `422`, ej. `image_id` inexistente):**
   - En `Clasificar.py`, `except HTTPError` intercepta `400/404/422` y **retorna normalmente** `{"modo": "EC2", "error": "La API rechazó la imagen (HTTP 404)"}` sin lanzar excepción.
   - `Procesar.py` detecta `clasificacion.get("error")`, emite el log **`{"evento": "rechazada", ...}`** y hace **`return`** (finaliza sin error).
   - **Por qué es brillante:** repetir un `image_id` inexistente nunca lo hará aparecer. Al devolver éxito al *Event Source Mapping*, SQS **borra el mensaje** evitando un bucle infinito de reintentos costosos, y **no publica** resultados falsos en SNS.
3. **Error transitorio de infraestructura (EC2 devuelve `HTTP 5xx`, timeout de red o caída temporal):**
   - `Clasificar.py` **relanza la excepción** (`raise`).
   - `Procesar.py` detecta `respuesta.get("FunctionError")` y lanza **`RuntimeError`**.
   - **Impacto aguas abajo:** Lambda informa fallo al *Event Source Mapping*; SQS **conserva el mensaje** y vuelve a entregarlo automáticamente tras vencer el *Visibility Timeout* (`60 s`). (En producción se añadiría una **Dead-Letter Queue / DLQ** con `maxReceiveCount` para evitar reintentos eternos).

### 3.5. Trazabilidad distribuida mediante `task_id` y CloudWatch Logs Insights

El identificador de correlación (`task_id`) nace en **SQS (`MessageId`)** y se propaga sin romperse por todo el sistema:

1. `Recibir` → lo devuelve al cliente en el cuerpo `HTTP 202` y lo registra en `/aws/lambda/Recibir` con **`"evento": "aceptada"`**.
2. `Procesar` → lo lee de `mensaje["messageId"]` y lo registra en `/aws/lambda/Procesar` con **`"evento": "procesando"`**.
3. `Clasificar` → lo recibe en `event["task_id"]` y lo registra en `/aws/lambda/Clasificar` con **`"evento": "clasificando"`**.
4. `Procesar` → lo incluye en el mensaje JSON publicado en SNS y lo registra en `/aws/lambda/Procesar` con **`"evento": "publicada"`** (junto al **`sns_message_id`**) o **`"rechazada"`**.

Consulta unificada en **CloudWatch → Logs → Logs Insights** seleccionando los 3 grupos a la vez:

```sql
fields @timestamp, @logStream, @message
| filter @message like "<TASK_ID>"
| sort @timestamp asc
```

---

## 4. Playbook de defensa oral

### 4.1. Guion estructurado de presentación (5 minutos)

Para un equipo de 2 personas (fácilmente adaptable a 3), este reparto mantiene un ritmo claro y cubre todo el temario:

| Tiempo | Responsable | Qué explicar | Apoyo visual / artefacto |
| :---: | :---: | :--- | :--- |
| **0:00 – 0:50** | Persona 1 | **Problema y evolución:** pasar de inferencia síncrona bloqueante (Práctica 1) a pipeline asíncrono serverless orientado a eventos (Práctica 3), destacando que los modos `EC2` y `SIMULADO` solo cambian `API_BASE_URL`. | Diagrama maestro (Sección 1.2). |
| **0:50 – 1:50** | Persona 1 | **Núcleo de IA (Práctica 1):** `EC2` (`FastAPI` + `Uvicorn` + `systemd`), `S3` para binarios (`uploads/{id}/{name}`), `RDS PostgreSQL` (`images`/`predictions` con `init-db.sql`) y `MobileNetV2` con `ONNX Runtime` en CPU. | Diagrama ER + explicación de `POST /predict/{image_id}`. |
| **1:50 – 3:05** | Persona 2 | **Pipeline serverless y formas de comunicación (Práctica 3):** recorrer los **5 tramos** (Sync HTTP → Async SQS → Sync `RequestResponse` → Sync HTTP privado VPC → Async Pub/Sub SNS) y la cascada de timeouts (`15s < 25s < 40s <= 60s`). | Tabla de los 5 tramos (Sección 3.1) + diagrama de secuencia. |
| **3:05 – 4:00** | Persona 2 | **Red, seguridad y errores:** por qué **solo `Clasificar`** está en VPC; encadenamiento de Security Groups (`sg-lambda-clasificar → sg-ec2-api → sg-rds-postgres`); IAM/STS sin claves estáticas; diferencia entre errores `400`, `404` (`rechazada`) y `5xx` (reintento SQS). | Diagrama de topología VPC (Sección 2.3). |
| **4:00 – 5:00** | Ambos | **Evidencias y verificación:** ejecución de `probar_api.sh` (`HTTP 202` + `HTTP 400`), consulta unificada en **CloudWatch Logs Insights** por `task_id` (`aceptada → procesando → clasificando → publicada`) y mención a `test_local_pipeline.py` y posibles mejoras de producción. | Capturas de terminal, Logs Insights y SNS (si aplica). |

### 4.2. 16 preguntas de alta probabilidad y respuestas modelo

1. **¿Por qué hacer asíncrona la clasificación de imágenes en lugar de quedarnos con la API de la Práctica 1?**
   > Porque la inferencia ML en CPU es una operación relativamente lenta y variable. En un diseño síncrono, el cliente queda bloqueado y cualquier pico de tráfico satura conexiones HTTP y genera *timeouts*. Con SQS y `HTTP 202`, el cliente recibe respuesta inmediata y el procesamiento se absorbe y escala de forma desacoplada.

2. **¿Por qué necesitamos SQS *y* SNS? ¿No podría uno sustituir al otro?**
   > Cumplen patrones distintos. **SQS es punto a punto con buffer persistente**: retiene cada trabajo hasta que `Procesar` lo completa y gestiona reintentos. **SNS es Pub/Sub (*fan-out*)**: no retiene trabajos para un worker, sino que difunde el evento final a múltiples suscriptores (correo, colas, webhooks) sin acoplarlos a `Procesar`.

3. **¿Por qué usamos SQS Standard y SNS Standard en lugar de FIFO?**
   > Además de ser un requisito de `LEEME.txt`, cada imagen se clasifica de forma independiente: no necesitamos ordenación estricta global. Standard ofrece mayor rendimiento, menor coste y menor complejidad (sin `MessageGroupId`), asumiendo entrega *at-least-once*.

4. **¿Por qué *solo* `Clasificar` va dentro de la VPC y `Recibir` / `Procesar` van fuera?**
   > Porque `Clasificar` es la única función que necesita acceder a la **IP privada** de la EC2 (no usa `boto3`). En cambio, `Recibir` y `Procesar` llaman a endpoints públicos de AWS (`SQS`, `Lambda`, `SNS`). Meterlas en una VPC sin NAT Gateway ni VPC Endpoints las bloquearía en *timeout* (y añadir NAT Gateway añade coste innecesario).

5. **Explicad los timeouts exactos (`10 s`, `15 s`, `25 s`, `40 s`, `60 s`) y qué falla si están mal.**
   > `Recibir` dura `10 s` (solo valida y encola). En la cadena de procesamiento, cada capa envuelve a la siguiente con margen: `urlopen` (`15 s`) `<` `Clasificar` (`25 s`) `<` `Procesar` (`40 s`) `<=` SQS *Visibility Timeout* (`60 s`). Si `Clasificar` fuera menor que `15 s`, se cortaría antes de capturar `HTTPError`. Si `Procesar` fuera mayor que el *Visibility Timeout*, AWS rechazaría el trigger SQS o duplicaría la ejecución del mismo mensaje.

6. **¿Cómo garantizáis la trazabilidad de una solicitud concreta si el flujo es asíncrono y atraviesa 3 Lambdas?**
   > Usamos el **`MessageId` de SQS como `task_id` global**. `Recibir` lo devuelve en el `HTTP 202` y lo imprime en JSON (`aceptada`). `Procesar` lo lee de `mensaje["messageId"]` (`procesando`), lo pasa a `Clasificar` (`clasificando`) y lo adjunta al publicar en SNS (`publicada` + `sns_message_id`). Luego filtramos por ese `task_id` en **CloudWatch Logs Insights** sobre los tres grupos a la vez.

7. **¿Por qué `Procesar` invoca a `Clasificar` de forma síncrona (`RequestResponse`) en vez de poner otra cola en medio?**
   > Porque `Procesar` actúa como orquestador de la tarea: necesita inmediatamente la predicción (o el error) de `Clasificar` para decidir si publica en SNS, si marca `rechazada` o si relanza el fallo para que SQS reintente. Meter una segunda cola añadiría latencia y complejidad de correlación sin aportar beneficio en este punto.

8. **¿Qué ocurre si llega un `image_id` inexistente en modo EC2 frente a si la EC2 se cae?**
   > Es un **error permanente (`404`) vs. transitorio (`5xx`/timeout)**. Para `400/404/422`, `Clasificar` captura `HTTPError` y retorna un dict `{"error": ...}`; `Procesar` registra `rechazada` y termina bien para que SQS **borre el mensaje** y no publique en SNS (reintentar nunca creará la imagen). Para `5xx` o timeout, se lanza excepción hasta SQS, que **retiene y reintenta** el mensaje tras `60 s`.

9. **¿Por qué guardar las imágenes en S3 y los metadatos en RDS PostgreSQL en lugar de todo en PostgreSQL o en disco de EC2?**
   > El disco local de EC2 no es compartido ni durable ante reemplazo de instancia. Guardar binarios grandes en PostgreSQL encarece RAM, IOPS y backups. S3 aporta 11 nueves de durabilidad, acceso privado vía IAM y bajo coste por GB, mientras que PostgreSQL gestiona consultas relacionales, índices y restricciones (`FK`, `UNIQUE`, `CHECK`) sobre metadatos pequeños.

10. **¿Por qué `MobileNetV2` + `ONNX Runtime` en CPU en vez de `PyTorch` + GPU?**
    > `MobileNetV2` (14 MB, convoluciones separables en profundidad) ofrece 1.000 clases ImageNet con ejecución rápida en CPU. `ONNX Runtime` desacopla la inferencia del framework de entrenamiento, evita dependencias pesadas y usa `intra_op_num_threads = 1` + `@lru_cache` para ser estable y eficiente en instancias económicas (`t3.small`).

11. **¿Por qué `Recibir.py` usa `type(imagen) not in (str, int)` en vez de `isinstance(imagen, (str, int))`?**
    > Porque en Python `bool` hereda de `int`, así que `isinstance(True, int)` devuelve `True`. Usar `type(...)` garantiza que `{"image_id": true}` o `false` sea rechazado correctamente con `HTTP 400`.

12. **¿Por qué es obligatoria *Lambda Proxy Integration* en API Gateway?**
    > Porque `Recibir.py` lee directamente `event["body"]` y `event["isBase64Encoded"]` y devuelve `{statusCode, headers, body}`. Sin integración proxy, API Gateway no reenvía ese formato estándar y la Lambda devuelve `HTTP 400` incluso con un JSON válido.

13. **¿Cómo se autentican los servicios entre sí sin guardar claves de AWS?**
    > Mediante **IAM Roles y credenciales temporales STS**: `LabRole` en las tres Lambdas y `LabInstanceProfile` en la EC2 (en producción se sustituirían por roles específicos de mínimo privilegio por servicio). Nunca hay claves estáticas en código, variables de entorno ni capturas.

14. **¿Qué ocurre ante un pico repentino de tráfico (dónde está el cuello de botella)?**
    > La capa serverless (`API Gateway`, `Recibir`, `SQS`, `Procesar`, `Clasificar`) escala horizontalmente casi de inmediato y `SQS` amortigua la demanda. En **modo `EC2`**, el cuello de botella pasa a ser la **instancia única EC2** (CPU/RAM ejecutando ONNX) y las conexiones de RDS (`db.t3.micro`). Si las invocaciones concurrentes de `Clasificar` saturan EC2, las peticiones superarán los `15 s` de timeout y SQS reintentará.

15. **¿Cómo habéis verificado que el sistema funciona antes y después de desplegar en AWS?**
    > Localmente con **`test_local_pipeline.py`**, que valida las Lambdas originales sin modificarlas simulando `boto3` y un servidor HTTP EC2 local (cubre modo `SIMULADO`, `EC2` + Base64, `404 → rechazada` y 4 casos `HTTP 400`). En AWS con **`probar_api.sh`** (`HTTP 202` + `HTTP 400`), Swagger/curl en Práctica 1, `psql`/S3 y la traza unificada en **CloudWatch Logs Insights**.

16. **¿Cómo endureceríais y evolucionaríais esta arquitectura para un entorno de producción real?**
    > 1. **SQS Dead-Letter Queue (DLQ)** con `maxReceiveCount` + alarma CloudWatch sobre mensajes en DLQ.  
    > 2. **Seguridad de API Gateway:** autenticación (IAM/JWT/API Keys), *throttling*/*usage plans* y **AWS WAF**.  
    > 3. **Escalado del motor ML:** reemplazar la única EC2 por **ALB + Auto Scaling Group**, **ECS/Fargate**, **Lambda con contenedor** o **Amazon SageMaker**.  
    > 4. **Resiliencia de red y datos:** **VPC Interface Endpoints** (PrivateLink) si se desea tráfico AWS privado sin NAT Gateway; **RDS Multi-AZ** y **AWS Secrets Manager** para rotar contraseñas de BD.  
    > 5. **Idempotencia y consulta de estado:** guardar `task_id` y estado (`PENDING`, `COMPLETED`, `REJECTED`) en **DynamoDB** o **RDS** con un endpoint `GET /clasificaciones/{task_id}` (o WebSockets para *push* al cliente) y deduplicación para la entrega *at-least-once* de SQS.

### 4.3. Gobierno de costes y ciclo de vida de los recursos

- **Modelo de costes:**
  - **Práctica 3 (serverless):** pago estrictamente por uso (`API Gateway`, `Lambda`, `SQS`, `SNS`, `CloudWatch`). Con tráfico de laboratorio cabe prácticamente en la capa gratuita (*Free Tier*).
  - **Práctica 1 (siempre encendido):** `EC2` (`t3.small`/`t3.micro`) + `EBS gp3` (`20 GiB`) + `RDS PostgreSQL` (`db.t3.micro`) facturan por hora mientras estén activos; `S3` factura solo por GB almacenado.
- **Norma de la asignatura:** mantener **toda la infraestructura activa hasta que la práctica haya sido corregida**.
- **Orden limpio de parada / eliminación tras la evaluación:**
  - *Práctica 3 (eliminar):* `API Gateway` (`api-clasificaciones`) → quitar trigger SQS y eliminar Lambdas (`Recibir`, `Procesar`, `Clasificar`) → `SQS` (`cola-clasificaciones`) → suscripciones y tema `SNS` (`tema-resultados-clasificacion`) → grupos de logs de `CloudWatch`.
  - *Práctica 1 (detener o eliminar):* detener instancia `EC2` y base de datos `RDS` (**atención:** AWS reinicia automáticamente una instancia RDS detenida tras **7 días**), y vaciar/eliminar el bucket `S3` si ya no se necesita.
