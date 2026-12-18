"""Variables: TOPIC_ARN y, si el nombre es distinto, CLASSIFIER_FUNCTION."""
import json
import os

import boto3

funciones = boto3.client("lambda")
sns = boto3.client("sns")


def procesar(mensaje):
    tarea = mensaje["messageId"]
    imagen = json.loads(mensaje["body"])["image_id"]
    datos = {"task_id": tarea, "image_id": imagen}
    print(json.dumps({"evento": "procesando", **datos}))

    respuesta = funciones.invoke(
        FunctionName=os.environ.get("CLASSIFIER_FUNCTION", "Clasificar"),
        InvocationType="RequestResponse",
        Payload=json.dumps(datos).encode("utf-8"),
    )
    if respuesta.get("FunctionError"):
        raise RuntimeError(f"Ha fallado la clasificación de la tarea {tarea}")

    clasificacion = json.load(respuesta["Payload"])
    if clasificacion.get("error"):
        print(json.dumps({"evento": "rechazada", **datos, **clasificacion}))
        return

    resultado = {
        **datos,
        "modo": clasificacion["modo"],
        "resultado": clasificacion["resultado"],
    }
    envio = sns.publish(
        TopicArn=os.environ["TOPIC_ARN"],
        Message=json.dumps(resultado),
    )
    print(json.dumps({
        "evento": "publicada", **resultado, "sns_message_id": envio["MessageId"]
    }))


def lambda_handler(event, context):
    for mensaje in event["Records"]:
        procesar(mensaje)
