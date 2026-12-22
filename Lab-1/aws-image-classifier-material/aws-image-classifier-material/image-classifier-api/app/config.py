from dataclasses import dataclass
from functools import lru_cache
import os
from urllib.parse import quote_plus


def _env_bool(name: str, default: bool = False) -> bool:
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _build_database_url() -> str:
    explicit_url = os.getenv("DATABASE_URL")
    if explicit_url:
        return explicit_url

    host = os.getenv("POSTGRES_HOST", "localhost")
    port = os.getenv("POSTGRES_PORT", "5432")
    database = os.getenv("POSTGRES_DB", "image_classifier")
    user = os.getenv("POSTGRES_USER", "postgres")
    password = os.getenv("POSTGRES_PASSWORD", "postgres")
    return f"postgresql+psycopg2://{quote_plus(user)}:{quote_plus(password)}@{host}:{port}/{database}"


@dataclass(frozen=True)
class Settings:
    app_name: str
    aws_region: str
    s3_bucket: str
    database_url: str
    model_path: str
    labels_path: str
    max_upload_size_mb: int
    create_tables_on_startup: bool

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    return Settings(
        app_name=os.getenv("APP_NAME", "image-classifier-api"),
        aws_region=os.getenv("AWS_REGION", "eu-west-1"),
        s3_bucket=os.getenv("S3_BUCKET", ""),
        database_url=_build_database_url(),
        model_path=os.getenv("MODEL_PATH", "model/mobilenetv2.onnx"),
        labels_path=os.getenv("LABELS_PATH", "model/labels.txt"),
        max_upload_size_mb=int(os.getenv("MAX_UPLOAD_SIZE_MB", "10")),
        create_tables_on_startup=_env_bool("CREATE_TABLES_ON_STARTUP", False),
    )
