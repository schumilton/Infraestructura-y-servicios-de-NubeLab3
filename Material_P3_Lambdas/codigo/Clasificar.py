"""API_BASE_URL admite la URL base de la práctica 1 o el valor SIMULADO."""
import json
import os
from urllib.error import HTTPError
from urllib.parse import quote
from urllib.request import Request, urlopen


def lambda_handler(event, context):
    base = os.environ["API_BASE_URL"].strip().rstrip("/")
    tarea = event["task_id"]
    imagen = event["image_id"]
    simulado = base == "SIMULADO"
    modo = "simulado" if simulado else "EC2"
    print(json.dumps({
        "evento": "clasificando", "task_id": tarea, "image_id": imagen, "modo": modo
    }))

    if simulado:
        return {"modo": modo, "resultado": {"etiqueta": "gato"}}

    identificador = quote(str(imagen), safe="")
    peticion = Request(f"{base}/predict/{identificador}", method="POST", data=b"")
    try:
        with urlopen(peticion, timeout=15) as respuesta:
            resultado = json.load(respuesta)
    except HTTPError as error:
        # Una imagen desconocida no se resolverá repitiendo la misma solicitud.
        if error.code in (400, 404, 422):
            return {"modo": modo, "error": f"La API rechazó la imagen (HTTP {error.code})"}
        raise

    return {"modo": modo, "resultado": resultado}
