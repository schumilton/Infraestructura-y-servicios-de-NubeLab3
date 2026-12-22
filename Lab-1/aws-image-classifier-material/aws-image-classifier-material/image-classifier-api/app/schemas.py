from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class HealthResponse(BaseModel):
    status: str
    database: str
    s3_bucket_configured: bool


class ImageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    filename: str
    content_type: str
    s3_bucket: str
    s3_key: str
    upload_date: datetime


class PredictionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    image_id: str
    label: str
    confidence: float = Field(ge=0.0, le=1.0)
    class_index: int
    created_at: datetime


class TestPredictionResponse(BaseModel):
    filename: str
    content_type: str
    label: str
    confidence: float = Field(ge=0.0, le=1.0)
    class_index: int


class PredictionListResponse(BaseModel):
    predictions: list[PredictionResponse]
