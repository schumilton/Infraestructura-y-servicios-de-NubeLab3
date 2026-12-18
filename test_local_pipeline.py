#!/usr/bin/env python3
"""Verificación local de extremo a extremo del flujo de Práctica 3 sin modificar las Lambdas."""

import base64
import contextlib
import http.server
import importlib.util
import io
import json
import os
import sys
import threading
import types
import uuid
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parent / "Material_P3_Lambdas" / "codigo"


class FakeAWSState:
    """Simula en memoria SQS, invocación directa de Lambda y SNS."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.sqs_messages = []
        self.sns_published = []
        self.lambda_invocations = []
        self.clasificar_fn = None

    def send_message(self, QueueUrl, MessageBody):
        msg_id = str(uuid.uuid4())
        self.sqs_messages.append({
            "queueUrl": QueueUrl,
            "messageId": msg_id,
            "body": MessageBody,
        })
        return {"MessageId": msg_id}

    def invoke(self, FunctionName, InvocationType, Payload):
        self.lambda_invocations.append({
            "FunctionName": FunctionName,
            "InvocationType": InvocationType,
            "Payload": Payload,
        })
        event = json.loads(Payload.decode("utf-8"))
        try:
            result = self.clasificar_fn(event, None)
            return {
                "StatusCode": 200,
                "Payload": io.BytesIO(json.dumps(result).encode("utf-8")),
            }
        except Exception as exc:
            return {
                "StatusCode": 200,
                "FunctionError": "Unhandled",
                "Payload": io.BytesIO(json.dumps({"errorMessage": str(exc)}).encode("utf-8")),
            }

    def publish(self, TopicArn, Message):
        msg_id = str(uuid.uuid4())
        self.sns_published.append({
            "TopicArn": TopicArn,
            "Message": Message,
            "MessageId": msg_id,
        })
        return {"MessageId": msg_id}


def load_lambda_module(name: str, file_path: Path):
    spec = importlib.util.spec_from_file_location(name, str(file_path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def make_mock_boto3(state: FakeAWSState):
    fake_boto3 = types.ModuleType("boto3")

    class SQSClient:
        def send_message(self, **kwargs):
            return state.send_message(**kwargs)

    class LambdaClient:
        def invoke(self, **kwargs):
            return state.invoke(**kwargs)

    class SNSClient:
        def publish(self, **kwargs):
            return state.publish(**kwargs)

    clients = {
        "sqs": SQSClient(),
        "lambda": LambdaClient(),
        "sns": SNSClient(),
    }

    def client(service_name, *args, **kwargs):
        if service_name not in clients:
            raise ValueError(f"Servicio no simulado: {service_name}")
        return clients[service_name]

    fake_boto3.client = client
    return fake_boto3


class MockEC2Handler(http.server.BaseHTTPRequestHandler):
    """Simula el endpoint POST /predict/<image_id> de la API privada en EC2."""

    def do_POST(self):
        if self.path == "/predict/42":
            payload = json.dumps({"etiqueta": "perro", "confianza": 0.98}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return

        payload = json.dumps({"detail": "Imagen no encontrada"}).encode("utf-8")
        self.send_response(404)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, format, *args):
        pass


def parse_json_logs(stdout_text: str):
    return [json.loads(line) for line in stdout_text.strip().splitlines() if line.strip()]


def run_tests():
    state = FakeAWSState()
    sys.modules["boto3"] = make_mock_boto3(state)

    os.environ["QUEUE_URL"] = "https://sqs.us-east-1.amazonaws.com/123456789012/cola-clasificaciones"
    os.environ["TOPIC_ARN"] = "arn:aws:sns:us-east-1:123456789012:tema-resultados-clasificacion"
    os.environ["CLASSIFIER_FUNCTION"] = "Clasificar"

    recibir_mod = load_lambda_module("recibir_lambda", BASE_DIR / "Recibir.py")
    procesar_mod = load_lambda_module("procesar_lambda", BASE_DIR / "Procesar.py")
    clasificar_mod = load_lambda_module("clasificar_lambda", BASE_DIR / "Clasificar.py")
    state.clasificar_fn = clasificar_mod.lambda_handler

    # --- Prueba 1a: Solicitud válida en modo SIMULADO ---
    state.reset()
    state.clasificar_fn = clasificar_mod.lambda_handler
    os.environ["API_BASE_URL"] = "SIMULADO"

    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        resp = recibir_mod.lambda_handler({"body": json.dumps({"image_id": "img_001"})}, None)
        assert resp["statusCode"] == 202, f"Esperado 202, obtenido {resp}"
        task_id = json.loads(resp["body"])["task_id"]
        assert len(state.sqs_messages) == 1
        assert state.sqs_messages[0]["messageId"] == task_id

        procesar_mod.lambda_handler({"Records": [state.sqs_messages[0]]}, None)

    logs_1a = parse_json_logs(buf.getvalue())
    eventos_1a = [entry["evento"] for entry in logs_1a]
    assert eventos_1a == ["aceptada", "procesando", "clasificando", "publicada"], eventos_1a
    assert len(state.sns_published) == 1
    sns_payload_1a = json.loads(state.sns_published[0]["Message"])
    assert sns_payload_1a == {
        "task_id": task_id,
        "image_id": "img_001",
        "modo": "simulado",
        "resultado": {"etiqueta": "gato"},
    }, sns_payload_1a
    print("[OK] Prueba 1a (Solicitud válida - Modo SIMULADO): HTTP 202 -> SQS -> Procesar -> Clasificar -> SNS")

    # --- Prueba 1b: Solicitud válida y rechazo 404 en modo EC2 local ---
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), MockEC2Handler)
    port = server.server_address[1]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        os.environ["API_BASE_URL"] = f"http://127.0.0.1:{port}"

        # Caso válido (image_id = 42, además probando cuerpo Base64 de API Gateway)
        state.reset()
        state.clasificar_fn = clasificar_mod.lambda_handler
        raw_body = base64.b64encode(json.dumps({"image_id": 42}).encode("utf-8")).decode("ascii")

        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            resp = recibir_mod.lambda_handler({"body": raw_body, "isBase64Encoded": True}, None)
            assert resp["statusCode"] == 202, resp
            task_id_ec2 = json.loads(resp["body"])["task_id"]
            procesar_mod.lambda_handler({"Records": [state.sqs_messages[0]]}, None)

        logs_1b = parse_json_logs(buf.getvalue())
        assert [entry["evento"] for entry in logs_1b] == ["aceptada", "procesando", "clasificando", "publicada"]
        assert len(state.sns_published) == 1
        sns_payload_1b = json.loads(state.sns_published[0]["Message"])
        assert sns_payload_1b == {
            "task_id": task_id_ec2,
            "image_id": 42,
            "modo": "EC2",
            "resultado": {"etiqueta": "perro", "confianza": 0.98},
        }, sns_payload_1b
        print("[OK] Prueba 1b (Solicitud válida - Modo EC2 local HTTP 200): HTTP 202 -> /predict/42 -> SNS")

        # Caso imagen inexistente en EC2 (HTTP 404 -> Procesar registra 'rechazada' y NO publica en SNS)
        state.reset()
        state.clasificar_fn = clasificar_mod.lambda_handler
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            resp = recibir_mod.lambda_handler({"body": json.dumps({"image_id": "unknown"})}, None)
            assert resp["statusCode"] == 202, resp
            procesar_mod.lambda_handler({"Records": [state.sqs_messages[0]]}, None)

        logs_404 = parse_json_logs(buf.getvalue())
        assert [entry["evento"] for entry in logs_404] == ["aceptada", "procesando", "clasificando", "rechazada"]
        assert len(state.sns_published) == 0
        print("[OK] Prueba 1c (Imagen rechazada por EC2 HTTP 404): evento 'rechazada', 0 publicaciones SNS")
    finally:
        server.shutdown()
        server.server_close()

    # --- Prueba 2: Solicitudes inválidas ---
    invalid_cases = [
        ("Sin image_id ({})", {"body": "{}"}),
        ("JSON inválido", {"body": "no-json"}),
        ("image_id con '/'", {"body": json.dumps({"image_id": "bad/id"})}),
        ("image_id booleano", {"body": json.dumps({"image_id": True})}),
    ]
    for label, event in invalid_cases:
        state.reset()
        state.clasificar_fn = clasificar_mod.lambda_handler
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            resp = recibir_mod.lambda_handler(event, None)
        assert resp["statusCode"] == 400, f"{label}: esperado 400, obtenido {resp}"
        assert len(state.sqs_messages) == 0, f"{label}: no debe enviar mensajes a SQS"
        assert len(state.lambda_invocations) == 0, f"{label}: no debe invocar Clasificar"
        assert len(state.sns_published) == 0, f"{label}: no debe publicar en SNS"
        assert buf.getvalue() == "", f"{label}: no debe generar log de aceptada"
    print("[OK] Prueba 2 (Solicitudes inválidas -> HTTP 400): 0 mensajes SQS, 0 invocaciones posteriores")


if __name__ == "__main__":
    run_tests()
    print("\nTodas las verificaciones locales han pasado correctamente.")
