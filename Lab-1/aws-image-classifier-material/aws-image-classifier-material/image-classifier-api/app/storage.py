from functools import lru_cache

import boto3

from .config import get_settings


@lru_cache
def get_s3_client():
    settings = get_settings()
    return boto3.client("s3", region_name=settings.aws_region)


def require_bucket_name() -> str:
    bucket = get_settings().s3_bucket
    if not bucket:
        raise RuntimeError("La variable de entorno S3_BUCKET no esta configurada")
    return bucket


def build_s3_key(image_id: str, filename: str) -> str:
    return f"uploads/{image_id}/{filename}"


def upload_image(content: bytes, key: str, content_type: str) -> str:
    bucket = require_bucket_name()
    get_s3_client().put_object(
        Bucket=bucket,
        Key=key,
        Body=content,
        ContentType=content_type,
    )
    return bucket


def download_image(bucket: str, key: str) -> bytes:
    response = get_s3_client().get_object(Bucket=bucket, Key=key)
    return response["Body"].read()
