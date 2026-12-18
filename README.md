# Infraestructura-y-servicios-de-NubeLab3

Asynchronous image classification pipeline on AWS (Practice 3) using API Gateway, AWS Lambda (`Recibir`, `Procesar`, `Clasificar`), Amazon SQS, Amazon SNS, and Amazon CloudWatch Logs.

## Deployment Guides / Guías de despliegue

- [Deployment Guide (English)](DEPLOYMENT_GUIDE_P3.md)
- [Guía de despliegue (Español)](GUIA_DESPLIEGUE_P3.md)

## Repository Contents

- [MEMORIA_PRACTICA_3.md](MEMORIA_PRACTICA_3.md) — Report template for Practice 3
- [probar_api.sh](probar_api.sh) — Script to run the minimum API tests (`HTTP 202` and `HTTP 400`)
- [test_local_pipeline.py](test_local_pipeline.py) — Local verification script for the Lambda pipeline
- [Material_P3_Lambdas/paquetes/](Material_P3_Lambdas/paquetes/) — Unmodified AWS Lambda deployment packages (`Clasificar.zip`, `Procesar.zip`, `Recibir.zip`)
