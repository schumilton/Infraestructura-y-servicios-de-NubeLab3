# Infraestructura-y-servicios-de-NubeLab3

AWS image classification labs (Practice 1 and Practice 3): synchronous FastAPI + ONNX + S3 + RDS PostgreSQL API on EC2 (Lab 1) and asynchronous pipeline with API Gateway, AWS Lambda (`Recibir`, `Procesar`, `Clasificar`), Amazon SQS, Amazon SNS, and Amazon CloudWatch Logs (Lab 3).

## Deployment Guides / Guías de despliegue

### Practice 1 / Práctica 1 (EC2 + S3 + RDS)
- [Lab 1 — Deployment Guide (English)](Lab-1/DEPLOYMENT_GUIDE_P1.md)
- [Práctica 1 — Guía de despliegue (Español)](Lab-1/GUIA_DESPLIEGUE_P1.md)

### Practice 3 / Práctica 3 (API Gateway + Lambda + SQS + SNS)
- [Lab 3 — Deployment Guide (English)](DEPLOYMENT_GUIDE_P3.md)
- [Práctica 3 — Guía de despliegue (Español)](GUIA_DESPLIEGUE_P3.md)

## Architecture & Defense Guides / Guías de arquitectura y defensa
- [Full Architecture & Defense Guide (English)](ARCHITECTURE_AND_DEFENSE_GUIDE.md)
- [Guía completa de arquitectura y defensa (Español)](GUIA_ARQUITECTURA_Y_DEFENSA.md)

## Repository Contents

- [Lab-1/](Lab-1/) — Practice 1 material (`practica_1.pdf`, FastAPI + MobileNetV2 ONNX API, `init-db.sql`) and deployment guides
- [MEMORIA_PRACTICA_3.md](MEMORIA_PRACTICA_3.md) — Report template for Practice 3
- [probar_api.sh](probar_api.sh) — Script to run the minimum API tests (`HTTP 202` and `HTTP 400`)
- [test_local_pipeline.py](test_local_pipeline.py) — Local verification script for the Lambda pipeline
- [Material_P3_Lambdas/paquetes/](Material_P3_Lambdas/paquetes/) — Unmodified AWS Lambda deployment packages (`Clasificar.zip`, `Procesar.zip`, `Recibir.zip`)
