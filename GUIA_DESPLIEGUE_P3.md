# Guía paso a paso — Práctica 3: Clasificación asíncrona de imágenes (AWS)

Esta guía detalla todos los pasos que debes ejecutar en la **Consola de AWS** para desplegar, verificar y documentar la Práctica 3 usando los paquetes ya extraídos en `Material_P3_Lambdas/paquetes/`.

> **Importante:** No modifiques el código ni los ZIP de `Material_P3_Lambdas/paquetes/`. El flujo completo ya ha sido verificado localmente con `test_local_pipeline.py`.

---

## 1. Arquitectura y flujo de datos

```mermaid
flowchart LR
    C["Cliente (curl / Postman)"] -->|"1. POST /clasificaciones (síncrono)"| APIGW["Amazon API Gateway (REST API)"]
    APIGW -->|"2. Proxy Lambda"| R["Lambda: Recibir"]
    R -->|"3. HTTP 202 + task_id / HTTP 400"| C
    R -->|"4. SendMessage (asíncrono)"| SQS["Amazon SQS (cola estándar)"]
    SQS -->|"5. Event Source Mapping"| P["Lambda: Procesar"]
    P -->|"6. Invoke RequestResponse (síncrono)"| CL["Lambda: Clasificar"]
    CL -->|"7a. POST /predict/{image_id} (VPC)"| EC2["EC2 API Práctica 1"]
    CL -.->|"7b. Modo SIMULADO"| SIM["Etiqueta: gato"]
    P -->|"8. Publish evento (asíncrono Pub/Sub)"| SNS["Amazon SNS (tema estándar)"]
    SNS -->|"9. Notificación"| SUB["Suscriptores (Email / SQS opcional)"]
    R -.-> CW["Amazon CloudWatch Logs"]
    P -.-> CW
    CL -.-> CW
```

### Trazabilidad mediante `task_id`
- Al aceptar una petición válida, `Recibir` envía un mensaje a SQS y utiliza el `MessageId` devuelto por SQS como `task_id` (en el cuerpo HTTP `202` y en su log JSON `{"evento": "aceptada", "task_id": ...}`).
- Cuando `Procesar` recibe el mensaje desde SQS, lee `mensaje["messageId"]` —que coincide exactamente con el `task_id` devuelto al cliente— y lo propaga tanto a `Clasificar` como al mensaje final publicado en SNS (`sns_message_id` + `task_id`).

---

## 2. Formas de comunicación utilizadas

Este apartado te servirá directamente para la memoria (criterio de evaluación: *"Capacidad para identificar y explicar las formas de comunicación utilizadas"*):

| Tramo | Servicios | Tipo de comunicación | Explicación |
| :--- | :--- | :--- | :--- |
| Cliente → API Gateway → `Recibir` | API Gateway + Lambda | **Síncrona (Petición-Respuesta HTTP/REST)** | El cliente espera brevemente a que la API valide el JSON (`image_id`), encole la tarea y devuelva inmediatamente `202 Accepted` con `task_id` (o `400 Bad Request` si es inválida). |
| `Recibir` → SQS → `Procesar` | Amazon SQS + Lambda | **Asíncrona basada en cola (Punto a punto)** | Desacopla la recepción de la petición de su procesamiento. `Recibir` encola el mensaje y termina sin esperar a la inferencia; SQS entrega el mensaje a `Procesar` mediante un *Event Source Mapping*. |
| `Procesar` → `Clasificar` | AWS Lambda | **Síncrona (Invocación directa entre funciones)** | `Procesar` invoca `Clasificar` mediante `lambda.invoke(..., InvocationType="RequestResponse")` y espera a recibir el JSON con la predicción (`modo` y `resultado` o `error`). |
| `Clasificar` → EC2 (si no es `SIMULADO`) | Lambda (en VPC) → EC2 | **Síncrona (HTTP interno en red privada)** | `Clasificar` realiza una petición HTTP `POST {API_BASE_URL}/predict/{image_id}` con *timeout* de 15 segundos hacia la API privada de la Práctica 1. |
| `Procesar` → SNS → Suscriptores | Amazon SNS | **Asíncrona orientada a eventos (Publicación-Suscripción)** | Al finalizar la clasificación sin error, `Procesar` publica un evento JSON en el tema SNS. Todos los suscriptores del tema reciben el resultado de forma desacoplada. |

---

## 3. Preparación previa (Región, IAM y Modo)

### 3.1. Misma región en todos los servicios
Selecciona **exactamente la misma región de AWS** arriba a la derecha (por ejemplo, `us-east-1` / *N. Virginia*, o la región donde ya tengas tu instancia EC2 de la Práctica 1). **Si usas el modo EC2, todo debe desplegarse en la misma región que la instancia EC2.**

### 3.2. Rol IAM para las funciones Lambda
- **Si estás en AWS Academy (Learner Lab):** utiliza el rol existente **`LabRole`** en las tres funciones Lambda. Ya incluye los permisos necesarios para Lambda, SQS, SNS, CloudWatch Logs y VPC.
- **Si estás en una cuenta estándar de AWS:** crea o asigna roles IAM con estos permisos mínimos:
  - **`Recibir`**: `AWSLambdaBasicExecutionRole` + `sqs:SendMessage` sobre la cola SQS.
  - **`Procesar`**: `AWSLambdaBasicExecutionRole` + `AWSLambdaSQSQueueExecutionRole` (permisos `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:GetQueueAttributes`) + `lambda:InvokeFunction` sobre `Clasificar` + `sns:Publish` sobre el tema SNS.
  - **`Clasificar`**: `AWSLambdaBasicExecutionRole` (y añade `AWSLambdaVPCAccessExecutionRole` si vas a usar modo EC2 dentro de una VPC).

### 3.3. Elegir el modo de clasificación
- **Modo `EC2` (recomendado si tu API de la Práctica 1 está disponible):** en la variable `API_BASE_URL` de `Clasificar`, pondrás la URL privada `http://<IP_PRIVADA_EC2>:<PUERTO>` (sin `/predict`). Necesitarás que `Clasificar` esté en la misma VPC que la EC2 y usar un `image_id` ya registrado en esa API.
- **Modo `SIMULADO`:** en `API_BASE_URL` escribe exactamente `SIMULADO`. Devuelve siempre `{"etiqueta": "gato"}`. El resto de servicios (API Gateway, Recibir, SQS, Procesar, SNS, CloudWatch) funcionan 100% en AWS de forma real.

---

## 4. Paso 1 — Crear la cola estándar en Amazon SQS

1. Abre la consola de **Amazon SQS** → **Create queue** (*Crear cola*).
2. **Type** (*Tipo*): **Standard** (*Estándar*). *(Obligatorio según `LEEME.txt`; no uses FIFO).*
3. **Name** (*Nombre*): `cola-clasificaciones`.
4. En **Configuration** (*Configuración*):
   - **Visibility timeout** (*Tiempo de espera de visibilidad*): **`60` seconds** (1 minuto).
   > **¿Por qué 60 segundos?** AWS exige que el *Visibility timeout* de la cola sea mayor o igual que el *Timeout* de la Lambda `Procesar` (que pondremos en 40 segundos) para evitar duplicados o errores al crear el desencadenador.
5. Deja el resto por defecto y pulsa **Create queue**.
6. En los detalles de la cola recién creada, copia y guarda:
   - **URL** (ej. `https://sqs.us-east-1.amazonaws.com/123456789012/cola-clasificaciones`).
   - **ARN** (ej. `arn:aws:sqs:us-east-1:123456789012:cola-clasificaciones`).

---

## 5. Paso 2 — Crear el tema estándar en Amazon SNS

1. Abre la consola de **Amazon SNS** → **Topics** (*Temas*) → **Create topic** (*Crear tema*).
2. **Type** (*Tipo*): **Standard** (*Estándar*). *(Obligatorio según `LEEME.txt`; no uses FIFO).*
3. **Name** (*Nombre*): `tema-resultados-clasificacion`.
4. Pulsa **Create topic**.
5. Copia y guarda el **ARN** del tema (ej. `arn:aws:sns:us-east-1:123456789012:tema-resultados-clasificacion`).
6. *(Opcional pero muy útil para evidencias)* Añade una suscripción al tema:
   - Pulsa **Create subscription** (*Crear suscripción*).
   - **Protocol**: **Email** (introduce tu correo) o **Amazon SQS** (creando una cola de salida auxiliar para inspeccionar mensajes en consola).
   - Si eliges **Email**, abre el correo de AWS y pulsa **Confirm subscription**; así recibirás en tu bandeja el JSON publicado con cada clasificación.

---

## 6. Paso 3 — Crear y configurar las 3 funciones en AWS Lambda

Abre la consola de **AWS Lambda** → **Functions** (*Funciones*). Es recomendable crearlas en orden inverso a la llamada (`Clasificar` → `Procesar` → `Recibir`) para tener ya los nombres y recursos listos.

> **En las 3 funciones:**
> - **Runtime** (*Tiempo de ejecución*): **`Python 3.12`**
> - **Architecture** (*Arquitectura*): `x86_64`
> - **Execution role**: `LabRole` (o el rol IAM correspondiente)
> - **Handler** (*Controlador*): confirma en **Code → Runtime settings** que es exactamente `lambda_function.lambda_handler` (es el valor por defecto en AWS Lambda).

### 6.1. Función 1: `Clasificar`
1. Pulsa **Create function** (*Crear función*) → **Author from scratch**.
2. **Function name**: **`Clasificar`** *(si pones otro nombre, recuerda configurar `CLASSIFIER_FUNCTION` en `Procesar`)*.
3. **Runtime**: `Python 3.12`, **Role**: `LabRole` → **Create function**.
4. En la pestaña **Code** → **Upload from** → **.zip file** → sube `Material_P3_Lambdas/paquetes/Clasificar.zip`.
5. En **Configuration → General configuration → Edit**:
   - **Timeout**: **`25` sec** *(la petición HTTP a EC2 tiene un timeout interno de 15 s; 3 s por defecto no bastaría en modo EC2)*.
6. En **Configuration → Environment variables → Edit → Add environment variable**:
   - Key: **`API_BASE_URL`**
   - Value:
     - Modo EC2: `http://<IP_PRIVADA_EC2>:<PUERTO>` (por ejemplo `http://10.0.1.45:8000`, **con protocolo y puerto, SIN `/predict` y SIN barra final**).
     - Modo simulado: `SIMULADO`.
7. **Configuración de VPC y Security Group dedicado (SOLO si usas modo EC2; si usas `SIMULADO`, salta este punto):**
   - **IMPORTANTE:** Adjunta a la VPC **únicamente** la función `Clasificar` (nunca `Recibir` ni `Procesar`, ya que `Recibir` y `Procesar` necesitan acceso a los endpoints de SQS/Lambda/SNS y `Clasificar` no usa `boto3`).
   - **7.1. Crear un Security Group dedicado `sg-lambda-clasificar` (NO reutilices los de la Práctica 1):**
     1. Abre **VPC → Security Groups → Create security group**.
     2. **Security group name**: **`sg-lambda-clasificar`**.
     3. **Description**: `Salida HTTP desde Lambda Clasificar hacia la API en EC2`.
     4. **VPC**: selecciona **`vpc-image-classifier`** (la misma VPC de la Práctica 1).
     5. **Inbound rules** (*Reglas de entrada*): déjalas **vacías** *(Lambda no recibe conexiones TCP entrantes directas)*.
     6. **Outbound rules** (*Reglas de salida*): deja `All traffic` (`0.0.0.0/0`) por defecto, o restringe a **Custom TCP `8000`** con destino **`sg-ec2-api`**.
     7. Pulsa **Create security group**.
     > **¿Por qué NO reutilizar `sg-ec2-api` ni `sg-rds-postgres`?** Si asignaras `sg-ec2-api` a `Clasificar`, la Lambda heredaría automáticamente acceso de red al puerto **`5432` de RDS** (porque `sg-rds-postgres` confía en `sg-ec2-api`), rompiendo el principio de mínimo privilegio. Y reutilizar `sg-rds-postgres` mezclaría capa de cómputo y base de datos. Con un SG propio mantienes aislamiento estricto en 3 capas: `sg-lambda-clasificar` — *(solo TCP `8000`)* → `sg-ec2-api` — *(solo TCP `5432`)* → `sg-rds-postgres`.
   - **7.2. Adjuntar `Clasificar` a la VPC:**
     - En `Clasificar` → **Configuration → VPC → Edit**:
       - **VPC**: selecciona **`vpc-image-classifier`** (la misma VPC donde está tu EC2 y RDS de la Práctica 1).
       - **Subnets**: selecciona las subredes privadas **`subnet-private-1`** y **`subnet-private-2`** *(no hace falta NAT Gateway porque `Clasificar` solo accede a la IP privada de la EC2 mediante la ruta `local`)*.
       - **Security groups**: selecciona **`sg-lambda-clasificar`**.
   - **7.3. Autorizar el tráfico en `sg-ec2-api`:**
     - Ve a **EC2 → Security Groups** → selecciona **`sg-ec2-api`** → **Inbound rules** (*Reglas de entrada*) → **Edit inbound rules**:
       - Añade una regla **Custom TCP** con el puerto **`8000`** (o el puerto de tu API) cuyo origen (*Source*) sea **`sg-lambda-clasificar`**.
   - Verifica en tu instancia EC2 que la API de la Práctica 1 está arrancada, escucha en `0.0.0.0:<PUERTO>` (no solo `127.0.0.1`) y tiene al menos una imagen registrada cuyo `image_id` conozcas.

### 6.2. Función 2: `Procesar`
1. **Create function** → **Author from scratch**.
2. **Function name**: `Procesar`, **Runtime**: `Python 3.12`, **Role**: `LabRole` → **Create function**.
3. **Code → Upload from → .zip file** → sube `Material_P3_Lambdas/paquetes/Procesar.zip`.
4. **Configuration → General configuration → Edit**:
   - **Timeout**: **`40` sec** *(debe ser mayor que los 25 s de `Clasificar` y menor o igual que los 60 s de Visibility Timeout de SQS)*.
5. **Configuration → Environment variables → Edit**:
   - Key: **`TOPIC_ARN`** → Value: el ARN del tema SNS (`arn:aws:sns:...:tema-resultados-clasificacion`).
   - *(Solo si no llamaste `Clasificar` a la función anterior)* Key: **`CLASSIFIER_FUNCTION`** → Value: nombre o ARN de tu función clasificadora.
6. **NO** la conectes a ninguna VPC (déjala sin VPC).
7. **Añadir el desencadenador (Trigger) de SQS:**
   - En la vista superior de `Procesar` (**Function overview**), pulsa **+ Add trigger**.
   - **Select a source**: **SQS**.
   - **SQS queue**: selecciona `cola-clasificaciones`.
   - **Activate trigger**: marcado.
   - **Batch size**: `1` (recomendado para ver cada tarea limpia) o `10` (por defecto).
   - Pulsa **Add**.

### 6.3. Función 3: `Recibir`
1. **Create function** → **Author from scratch**.
2. **Function name**: `Recibir`, **Runtime**: `Python 3.12`, **Role**: `LabRole` → **Create function**.
3. **Code → Upload from → .zip file** → sube `Material_P3_Lambdas/paquetes/Recibir.zip`.
4. **Configuration → General configuration → Edit**:
   - **Timeout**: **`10` sec**.
5. **Configuration → Environment variables → Edit**:
   - Key: **`QUEUE_URL`** → Value: la URL de la cola SQS (`https://sqs..../cola-clasificaciones`).
6. **NO** la conectes a ninguna VPC (déjala sin VPC).

---

## 7. Paso 4 — Desplegar la API REST en Amazon API Gateway

1. Abre la consola de **Amazon API Gateway** → **Create API** (*Crear API*).
2. Busca **REST API** (la opción clásica de REST API, **NO** *HTTP API* ni *REST API Private*) → pulsa **Build** (*Crear*).
3. **API name**: `api-clasificaciones`, **API endpoint type**: `Regional` → **Create API**.
4. **Crear el recurso `/clasificaciones`:**
   - Con `/` seleccionado en **Resources**, pulsa **Create resource**.
   - **Resource name**: `clasificaciones` (el path quedará `/clasificaciones`) → **Create resource**.
5. **Crear el método `POST`:**
   - Con `/clasificaciones` seleccionado, pulsa **Create method**.
   - **Method type**: `POST`.
   - **Integration type**: **Lambda function**.
   - **Lambda proxy integration**: **ACTIVA ESTA CASILLA** *(obligatorio: `Recibir.py` lee `event["body"]` e `event["isBase64Encoded"]` propios de la integración proxy)*.
   - **Lambda function**: selecciona `Recibir` (en tu región).
   - Pulsa **Create method**.
6. **Desplegar la API:**
   - Pulsa el botón **Deploy API** (*Implementar API*).
   - **Stage**: `*New stage*`, **Stage name**: `prod`.
   - Pulsa **Deploy**.
7. En la pantalla de **Stage details** (*Detalles de la etapa*), copia la **Invoke URL** (ej. `https://xyz123.execute-api.us-east-1.amazonaws.com/prod`).
   - Tu endpoint completo será `<INVOKE_URL>/clasificaciones`.

---

## 8. Paso 5 — Ejecutar las dos pruebas mínimas

Puedes usar el script automático incluido en el workspace o `curl` directamente desde tu terminal.

### Opción A: Usar el script `probar_api.sh` (recomendado)
Sustituye `<INVOKE_URL>` y `<IMAGE_ID>` (en modo `SIMULADO` vale cualquier ID como `img_01` o `1`; en modo `EC2` usa el `image_id` real registrado en tu API):

```bash
./probar_api.sh "https://TU_API_ID.execute-api.TU_REGION.amazonaws.com/prod" "1"
```

El script ejecuta ambas pruebas, comprueba los códigos `202` y `400`, e imprime el `task_id` exacto para buscarlo en CloudWatch.

### Opción B: Comandos `curl` manuales
**Prueba 1 — Solicitud válida (esperado: HTTP `202` + `task_id`):**
```bash
curl -i -X POST "https://TU_API_ID.execute-api.TU_REGION.amazonaws.com/prod/clasificaciones" \
  -H "Content-Type: application/json" \
  -d '{"image_id": "1"}'
```

**Prueba 2 — Solicitud sin `image_id` (esperado: HTTP `400` y no se procesa):**
```bash
curl -i -X POST "https://TU_API_ID.execute-api.TU_REGION.amazonaws.com/prod/clasificaciones" \
  -H "Content-Type: application/json" \
  -d '{}'
```

> Haz captura de pantalla de la terminal mostrando ambas peticiones y sus códigos de respuesta (`HTTP/1.1 202 Accepted` o `HTTP/2 202` con `{"task_id": "..."}`, y `HTTP/2 400` con `{"error": "Se requiere un image_id válido."}`).

---

## 9. Paso 6 — Comprobar trazabilidad en Amazon CloudWatch Logs

1. Abre la consola de **Amazon CloudWatch**.
2. En **Logs → Log groups**, verás los tres grupos creados automáticamente tras la primera ejecución:
   - `/aws/lambda/Recibir`
   - `/aws/lambda/Procesar`
   - `/aws/lambda/Clasificar`

### 9.1. Ver toda la trazabilidad de una tarea en una sola pantalla (Logs Insights)
Esta es la forma más limpia de demostrar la trazabilidad en la memoria:
1. Ve a **CloudWatch → Logs → Logs Insights**.
2. En **Select log group(s)**, selecciona **los 3 grupos a la vez**:
   - `/aws/lambda/Recibir`
   - `/aws/lambda/Procesar`
   - `/aws/lambda/Clasificar`
3. Ajusta el rango temporal (ej. *Last 15 minutes*).
4. Pega esta consulta sustituyendo `<TASK_ID>` por el UUID devuelto en la Prueba 1 y pulsa **Run query**:

```sql
fields @timestamp, @logStream, @message
| filter @message like "<TASK_ID>"
| sort @timestamp asc
```

Verás en orden cronológico exacto los cuatro registros JSON unidos por el mismo `task_id`:
1. `{"evento": "aceptada", "task_id": "...", "image_id": "..."}` *(desde `Recibir`)*
2. `{"evento": "procesando", "task_id": "...", "image_id": "..."}` *(desde `Procesar`)*
3. `{"evento": "clasificando", "task_id": "...", "image_id": "...", "modo": "..."}` *(desde `Clasificar`)*
4. `{"evento": "publicada", "task_id": "...", "image_id": "...", "modo": "...", "resultado": ..., "sns_message_id": "..."}` *(desde `Procesar`)*

### 9.2. Comprobar que la Prueba 2 (HTTP 400) NO se procesa
1. Entra en `/aws/lambda/Recibir` (Stream más reciente) para ver la invocación que devolvió 400: comprobarás que **no** imprime ningún evento `aceptada`.
2. Entra en `/aws/lambda/Procesar` y `/aws/lambda/Clasificar` (o ejecuta una consulta en **Logs Insights** en el minuto exacto de la Prueba 2): comprobarás que **no existe ninguna invocación nueva** en `Procesar` ni en `Clasificar`.

---

## 10. Paso 7 — Checklist de capturas para la memoria PDF

Antes de exportar `MEMORIA_PRACTICA_3.md` a PDF, asegúrate de incluir:
- [ ] **Captura 1 (Prueba 1 — Solicitud válida):** terminal/Postman mostrando `POST /clasificaciones` con `image_id`, respuesta `HTTP 202` y el `task_id`.
- [ ] **Captura 2 (Trazabilidad en CloudWatch):** consulta en **Logs Insights** (o capturas de los 3 Log Groups) mostrando para ese mismo `task_id`: `aceptada` → `procesando` → `clasificando` → `publicada` (con `resultado` y `sns_message_id`).
- [ ] **Captura 3 (Evento SNS — opcional pero recomendado):** correo recibido de SNS o mensaje en cola suscrita mostrando el JSON publicado con ese `task_id`.
- [ ] **Captura 4 (Prueba 2 — Solicitud sin `image_id`):** terminal/Postman mostrando `POST /clasificaciones` con `{}` y respuesta `HTTP 400`.
- [ ] **Captura 5 (Evidencia de no procesamiento en Prueba 2):** registro o rango horario en CloudWatch mostrando que en `Procesar` / `Clasificar` no hubo ejecución tras la petición inválida.
- [ ] **Seguridad:** verifica que en **ninguna** captura aparecen credenciales de AWS (`AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, tokens de sesión, etc.).

---

## 11. Paso 8 — Solución de problemas frecuentes

| Síntoma | Causa más probable | Solución |
| :--- | :--- | :--- |
| `POST /clasificaciones` devuelve `400` incluso enviando `{"image_id": "1"}` | No marcaste **Lambda proxy integration** en API Gateway | Borra o edita la Integration Request de `POST /clasificaciones` para activar *Use Lambda Proxy integration* y vuelve a pulsar **Deploy API** en `prod`. |
| `POST /clasificaciones` devuelve `403 Missing Authentication Token` | Llamaste a la URL base sin `/clasificaciones` o usaste `GET` en lugar de `POST`, o no desplegaste la API | Asegúrate de usar `POST` hacia `<INVOKE_URL>/clasificaciones` y haber pulsado **Deploy API**. |
| Error al crear el trigger SQS en `Procesar` | El *Visibility timeout* de SQS es menor que el *Timeout* de `Procesar` | Pon *Visibility timeout* de SQS a `60` s y el *Timeout* de `Procesar` a `40` s. |
| `Procesar` falla con `AccessDeniedException` al invocar `Clasificar` o publicar en SNS | En cuenta estándar faltan permisos IAM, o `CLASSIFIER_FUNCTION` no coincide | Usa `LabRole` en AWS Academy, o añade `lambda:InvokeFunction` y `sns:Publish` al rol de `Procesar`. |
| `Clasificar` da *Task timed out* en modo EC2 | `Clasificar` no está en la VPC, o el Security Group de la EC2 bloquea el puerto, o la API EC2 está caída / en `127.0.0.1` | Revisa sección 6.1 punto 7 (VPC + SG de EC2 + API escuchando en `0.0.0.0:<PUERTO>`). |
| `Procesar` registra `{"evento": "rechazada", ... HTTP 404}` y no publica en SNS | En modo EC2 enviaste un `image_id` que no existe en la API de la Práctica 1 | Registra la imagen primero en la API de la Práctica 1 o usa un `image_id` ya existente. |
| `Recibir` o `Procesar` dan *timeout* al intentar llamar a SQS / SNS | Conectaste `Recibir` o `Procesar` a una VPC sin salida a internet ni VPC Endpoints | Desconecta `Recibir` y `Procesar` de la VPC (*VPC: None*). Solo `Clasificar` debe ir en VPC. |

---

## 12. Paso 9 — Limpieza tras la corrección

> **Norma de la práctica:** Mantén toda la infraestructura activa hasta que se corrija la práctica. Una vez evaluada, elimina los recursos en este orden para evitar costes innecesarios:

1. **API Gateway:** elimina la API `api-clasificaciones`.
2. **AWS Lambda:** en `Procesar`, elimina el trigger de SQS; después elimina las funciones `Recibir`, `Procesar` y `Clasificar`.
3. **Amazon SQS:** elimina la cola `cola-clasificaciones` (y cualquier cola auxiliar).
4. **Amazon SNS:** elimina las suscripciones y el tema `tema-resultados-clasificacion`.
5. **Amazon CloudWatch:** elimina los grupos de logs `/aws/lambda/Recibir`, `/aws/lambda/Procesar` y `/aws/lambda/Clasificar`.
6. **EC2 (si ya no se usa):** detén o termina la instancia de la Práctica 1.
