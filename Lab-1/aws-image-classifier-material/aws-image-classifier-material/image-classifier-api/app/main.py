from contextlib import asynccontextmanager
from typing import Annotated

from botocore.exceptions import BotoCoreError, ClientError, NoCredentialsError
from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile, status
from sqlalchemy import desc, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from .config import get_settings
from .database import Base, engine, get_db
from .inference import predict_image
from .models import ImageRecord, PredictionRecord
from .schemas import (
    HealthResponse,
    ImageResponse,
    PredictionListResponse,
    PredictionResponse,
    TestPredictionResponse,
)
from .storage import build_s3_key, download_image, upload_image
from .utils import generate_id, safe_filename, validate_image_bytes


settings = get_settings()


@asynccontextmanager
async def lifespan(_: FastAPI):
    if settings.create_tables_on_startup:
        Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="Image Classifier API",
    description="API docente para subir imagenes a S3, clasificar con MobileNetV2 ONNX y guardar resultados en PostgreSQL/RDS.",
    version="1.0.0",
    lifespan=lifespan,
)


def _aws_error(exc: Exception) -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_502_BAD_GATEWAY,
        detail=f"Error accediendo a AWS/S3: {exc}",
    )


@app.post("/predict-test", response_model=TestPredictionResponse)
async def predict_test_endpoint(
    file: Annotated[UploadFile, File(description="Imagen para probar el modelo sin S3 ni PostgreSQL")],
) -> TestPredictionResponse:
    content = await file.read()
    try:
        validate_image_bytes(content, file.content_type, settings.max_upload_size_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    try:
        result = predict_image(content)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error ejecutando inferencia ONNX: {exc}",
        ) from exc

    return TestPredictionResponse(
        filename=safe_filename(file.filename),
        content_type=file.content_type or "application/octet-stream",
        label=result.label,
        confidence=result.confidence,
        class_index=result.class_index,
    )


@app.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    database_status = "ok"
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except SQLAlchemyError:
        database_status = "error"

    return HealthResponse(
        status="ok" if database_status == "ok" else "degraded",
        database=database_status,
        s3_bucket_configured=bool(settings.s3_bucket),
    )


@app.post("/images", response_model=ImageResponse, status_code=status.HTTP_201_CREATED)
async def upload_image_endpoint(
    file: Annotated[UploadFile, File(description="Imagen a subir")],
    db: Annotated[Session, Depends(get_db)],
) -> ImageRecord:
    content = await file.read()
    try:
        validate_image_bytes(content, file.content_type, settings.max_upload_size_bytes)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    image_id = generate_id()
    filename = safe_filename(file.filename)
    content_type = file.content_type or "application/octet-stream"
    s3_key = build_s3_key(image_id, filename)

    try:
        bucket = upload_image(content, s3_key, content_type)
    except (BotoCoreError, ClientError, NoCredentialsError, RuntimeError) as exc:
        raise _aws_error(exc) from exc

    image_record = ImageRecord(
        id=image_id,
        filename=filename,
        content_type=content_type,
        s3_bucket=bucket,
        s3_key=s3_key,
    )

    db.add(image_record)
    try:
        db.commit()
        db.refresh(image_record)
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error guardando metadatos en PostgreSQL: {exc}",
        ) from exc

    return image_record


@app.get("/images/{image_id}", response_model=ImageResponse)
def get_image(image_id: str, db: Annotated[Session, Depends(get_db)]) -> ImageRecord:
    image_record = db.get(ImageRecord, image_id)
    if image_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Imagen no encontrada")
    return image_record


@app.post("/predict/{image_id}", response_model=PredictionResponse, status_code=status.HTTP_201_CREATED)
def predict_image_endpoint(
    image_id: str,
    db: Annotated[Session, Depends(get_db)],
) -> PredictionRecord:
    image_record = db.get(ImageRecord, image_id)
    if image_record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Imagen no encontrada")

    try:
        content = download_image(image_record.s3_bucket, image_record.s3_key)
    except (BotoCoreError, ClientError, NoCredentialsError) as exc:
        raise _aws_error(exc) from exc

    try:
        result = predict_image(content)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error ejecutando inferencia ONNX: {exc}",
        ) from exc

    prediction = PredictionRecord(
        id=generate_id(),
        image_id=image_record.id,
        label=result.label,
        confidence=result.confidence,
        class_index=result.class_index,
    )

    db.add(prediction)
    try:
        db.commit()
        db.refresh(prediction)
    except SQLAlchemyError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Error guardando prediccion en PostgreSQL: {exc}",
        ) from exc

    return prediction


@app.get("/predictions/{prediction_id}", response_model=PredictionResponse)
def get_prediction(
    prediction_id: str,
    db: Annotated[Session, Depends(get_db)],
) -> PredictionRecord:
    prediction = db.get(PredictionRecord, prediction_id)
    if prediction is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Prediccion no encontrada")
    return prediction


@app.get("/predictions", response_model=PredictionListResponse)
def list_predictions(
    db: Annotated[Session, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 10,
) -> PredictionListResponse:
    predictions = (
        db.query(PredictionRecord)
        .order_by(desc(PredictionRecord.created_at))
        .limit(limit)
        .all()
    )
    return PredictionListResponse(predictions=predictions)
