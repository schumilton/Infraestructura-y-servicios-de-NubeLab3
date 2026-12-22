# Practica AWS: API de clasificacion de imagenes

Este material contiene una aplicacion para desplegar en AWS una API de clasificacion automatica de imagenes.

La aplicacion permite:

- Subir imagenes mediante una API REST.
- Guardar los ficheros en Amazon S3.
- Registrar metadatos y predicciones en PostgreSQL/RDS.
- Ejecutar inferencia en CPU con MobileNetV2 en formato ONNX.
- Probar el modelo directamente con un endpoint sin S3 ni base de datos.

## Estructura

```text
.
├── README.md
├── image-classifier-api/
│   ├── app/
│   │   ├── main.py
│   │   ├── config.py
│   │   ├── database.py
│   │   ├── models.py
│   │   ├── schemas.py
│   │   ├── storage.py
│   │   ├── inference.py
│   │   └── utils.py
│   ├── model/
│   │   ├── mobilenetv2.onnx
│   │   └── labels.txt
│   ├── requirements.txt
│   └── run.sh
├── swagger/
│   └── openapi.yaml
└── init-db.sql
```

## Variables de entorno

Variables principales:

```bash
export S3_BUCKET="nombre-del-bucket"
export AWS_REGION="eu-west-1"
export DATABASE_URL="postgresql+psycopg2://usuario:password@host-rds:5432/image_classifier"
```

Tambien se puede construir la conexion a PostgreSQL con variables separadas si no se define `DATABASE_URL`:

```bash
export POSTGRES_HOST="host-rds"
export POSTGRES_PORT="5432"
export POSTGRES_DB="image_classifier"
export POSTGRES_USER="postgres"
export POSTGRES_PASSWORD="postgres"
```

Variables opcionales:

```bash
export PORT="8000"
export MAX_UPLOAD_SIZE_MB="10"
export CREATE_TABLES_ON_STARTUP="false"
```

## Ejecucion local

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
./run.sh
```

La API quedara disponible en:

```text
http://localhost:8000
```

Documentacion interactiva:

```text
http://localhost:8000/docs
```

Para comprobar solo que la API carga el modelo y ejecuta inferencia, se puede usar `POST /predict-test`. Este endpoint no usa S3 ni PostgreSQL.

## Endpoints principales

### Comprobar salud

```bash
curl http://localhost:8000/health
```

### Subir imagen

```bash
curl -X POST "http://localhost:8000/images" \
  -F "file=@imagen.jpg"
```

### Probar inferencia sin S3 ni PostgreSQL

```bash
curl -X POST "http://localhost:8000/predict-test" \
  -F "file=@imagen.jpg"
```

### Consultar metadatos

```bash
curl "http://localhost:8000/images/{image_id}"
```

### Ejecutar prediccion

```bash
curl -X POST "http://localhost:8000/predict/{image_id}"
```

### Consultar prediccion

```bash
curl "http://localhost:8000/predictions/{prediction_id}"
```

### Listar predicciones

```bash
curl "http://localhost:8000/predictions?limit=10"
```

## Modelo incluido

El paquete incluye MobileNetV2 preentrenado en ImageNet en formato ONNX:

- Entrada: imagen RGB.
- Tamano de entrada usado por la API: `224x224`.
- Ejecucion: CPU con `onnxruntime`.
- Salida: probabilidades para 1000 clases ImageNet.

La inferencia esta implementada en `image-classifier-api/app/inference.py`.

El modelo procede del ONNX Model Zoo y se distribuye bajo licencia Apache 2.0 junto con las etiquetas ImageNet usadas por el repositorio de ONNX.
