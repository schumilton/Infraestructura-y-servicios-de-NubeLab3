# Memoria — Práctica 3: Clasificación asíncrona de imágenes
**Asignatura:** Infraestructuras y Servicios Cloud — Ciencia de Datos e Inteligencia Artificial (Curso 2026/2027)

---

## 1. Integrantes del grupo y cuenta de AWS

- **Integrantes del grupo:**
  - *Nombre y apellidos 1*
  - *Nombre y apellidos 2*
- **Cuenta de AWS / ID de cuenta (sin credenciales):** `<ID_CUENTA_AWS o alias>`
- **Región utilizada:** `<ej. us-east-1>`
- **Fecha:** `<DD/MM/2026>`

---

## 2. Descripción del despliegue y modo de clasificación

### 2.1. Modo de clasificación utilizado
- **Modo elegido:** `<EC2 (API privada de la Práctica 1) | SIMULADO>`
- **Configuración de `API_BASE_URL` en `Clasificar`:** `<http://<IP_PRIVADA_EC2>:<PUERTO> | SIMULADO>`
- *(Si es modo EC2)*: La función `Clasificar` se conectó a la misma VPC que la instancia EC2 de la Práctica 1, autorizando en el Security Group de la instancia el tráfico entrante en el puerto de la API desde el Security Group de `Clasificar`. Las funciones `Recibir` y `Procesar` se mantuvieron fuera de la VPC para poder comunicarse con SQS, Lambda y SNS.

### 2.2. Resumen de recursos desplegados en AWS

| Servicio | Recurso | Configuración principal |
| :--- | :--- | :--- |
| **Amazon API Gateway** | `api-clasificaciones` (REST API) | Recurso `POST /clasificaciones` con *Lambda Proxy Integration* hacia `Recibir`, desplegado en etapa `prod`. |
| **AWS Lambda** | `Recibir` | Runtime Python 3.12 (`lambda_function.lambda_handler`), Timeout `10 s`, variable `QUEUE_URL`. |
| **Amazon SQS** | `cola-clasificaciones` (Standard) | *Visibility timeout* `60 s`. Desacopla la recepción del procesamiento. |
| **AWS Lambda** | `Procesar` | Runtime Python 3.12, Timeout `40 s`, Trigger SQS activado, variable `TOPIC_ARN`. |
| **AWS Lambda** | `Clasificar` | Runtime Python 3.12, Timeout `25 s`, variable `API_BASE_URL`. |
| **Amazon SNS** | `tema-resultados-clasificacion` (Standard) | Tema de publicación de resultados (`sns_message_id` + `task_id`). |
| **Amazon CloudWatch** | `/aws/lambda/{Recibir,Procesar,Clasificar}` | Registros JSON estructurados para trazar cada `task_id` de extremo a extremo. |

### 2.3. Formas de comunicación utilizadas

El sistema combina comunicación síncrona y asíncrona en los distintos tramos del flujo:

1. **Comunicación síncrona cliente-servidor (REST HTTP):** El cliente envía `POST /clasificaciones` a API Gateway, que invoca de forma síncrona mediante integración proxy a la Lambda `Recibir`. Si el JSON o `image_id` es inválido, devuelve inmediatamente `400 Bad Request`. Si es válido, encola la petición y responde `202 Accepted` con el `task_id` sin esperar a que termine la clasificación.
2. **Comunicación asíncrona mediante cola de mensajes (SQS):** `Recibir` envía el mensaje `{"image_id": ...}` a la cola estándar SQS `cola-clasificaciones` y finaliza su ejecución. Posteriormente, AWS Lambda consume la cola mediante un *Event Source Mapping* e invoca a `Procesar`, usando el `MessageId` de SQS como `task_id` común.
3. **Invocación directa síncrona entre funciones Lambda:** `Procesar` invoca directamente a `Clasificar` mediante `lambda.invoke(..., InvocationType="RequestResponse")` pasando `task_id` e `image_id`, y espera de forma síncrona la respuesta con la predicción (`modo` y `resultado`, o `error` si la API rechaza la imagen).
4. **Comunicación síncrona interna HTTP (en modo EC2):** `Clasificar` realiza una petición `POST {API_BASE_URL}/predict/{image_id}` hacia el servicio desplegado en EC2 (en modo `SIMULADO` sustituye únicamente esta inferencia devolviendo `{"etiqueta": "gato"}`).
5. **Comunicación asíncrona orientada a eventos (Publicación-Suscripción con SNS):** Cuando `Clasificar` devuelve una predicción válida, `Procesar` publica un evento JSON con `task_id`, `image_id`, `modo` y `resultado` en el tema SNS `tema-resultados-clasificacion`, permitiendo que cualquier suscriptor (correo, cola, webhook u otro microservicio) reciba el resultado de forma desacoplada.

---

## 3. Pruebas mínimas y evidencias

### 3.1. Prueba 1 — Solicitud válida (`HTTP 202` + trazabilidad completa)

- **Petición enviada:** `POST <INVOKE_URL>/clasificaciones` con cuerpo `{"image_id": "<IMAGE_ID_PROBADO>"}`.
- **Resultado obtenido:** Código `HTTP 202` con identificador de tarea `task_id = "<PEGAR_TASK_ID>"`.

#### Captura 1: Respuesta HTTP 202 del servicio
> *[Insertar aquí la captura de terminal / Postman mostrando la petición `POST /clasificaciones` y la respuesta `202` con el `task_id`]*

#### Captura 2: Trazabilidad en CloudWatch Logs
> *[Insertar aquí la captura de CloudWatch Logs Insights (o de los tres grupos `/aws/lambda/Recibir`, `/aws/lambda/Procesar`, `/aws/lambda/Clasificar`) filtrando por el `task_id` anterior y mostrando en secuencia: `aceptada` → `procesando` → `clasificando` → `publicada` con el resultado y `sns_message_id`]*

#### Captura 3 *(opcional)*: Publicación / recepción del evento en SNS
> *[Insertar aquí la captura del correo recibido desde SNS o del mensaje en el suscriptor mostrando el JSON final con el mismo `task_id`]*

---

### 3.2. Prueba 2 — Solicitud sin identificador de imagen (`HTTP 400`)

- **Petición enviada:** `POST <INVOKE_URL>/clasificaciones` con cuerpo `{}`.
- **Resultado obtenido:** Código `HTTP 400` con `{"error": "Se requiere un image_id válido."}`. La petición no se encola en SQS ni se invoca `Procesar` ni `Clasificar`.

#### Captura 4: Respuesta HTTP 400 del servicio
> *[Insertar aquí la captura de terminal / Postman mostrando la petición sin `image_id` y la respuesta `400`]*

#### Captura 5: Comprobación en CloudWatch de que la petición no se procesa
> *[Insertar aquí la captura de CloudWatch Logs mostrando la ausencia de evento `aceptada` en `Recibir` y la ausencia de invocaciones en `Procesar` / `Clasificar` en la franja horaria de la Prueba 2]*

---

<!--
Nota para exportar a PDF antes de entregar:
- Verifica que NO aparezcan credenciales ni tokens de AWS en ninguna captura.
- Puedes exportar este documento a PDF abriéndolo en VS Code (extensión Markdown PDF),
  en un visor Markdown con "Imprimir -> Guardar como PDF", o ejecutando:
  pandoc MEMORIA_PRACTICA_3.md -o MEMORIA_PRACTICA_3.pdf
-->
