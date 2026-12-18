"""Entrada de la API. Variable de entorno obligatoria: QUEUE_URL."""
import base64
import json
import os
import re

import boto3

sqs = boto3.client("sqs")


def respuesta(codigo, datos):
    return {
        "statusCode": codigo,
        "headers": {"Content-Type": "application/json"},
        "body": json.dumps(datos),
    }


def lambda_handler(event, context):
    cuerpo = event.get("body") or ""
    try:
        if event.get("isBase64Encoded"):
            cuerpo = base64.b64decode(cuerpo, validate=True)
        datos = json.loads(cuerpo)
    except (ValueError, TypeError):
        return respuesta(400, {"error": "El cuerpo debe ser JSON válido."})

    imagen = datos.get("image_id") if isinstance(datos, dict) else None
    # Admitimos números enteros y cadenas como los UUID.
    if type(imagen) not in (str, int) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", str(imagen)):
        return respuesta(400, {"error": "Se requiere un image_id válido."})

    envio = sqs.send_message(
        QueueUrl=os.environ["QUEUE_URL"],
        MessageBody=json.dumps({"image_id": imagen}),
    )
    tarea = envio["MessageId"]
    print(json.dumps({"evento": "aceptada", "task_id": tarea, "image_id": imagen}))
    return respuesta(202, {"task_id": tarea})
