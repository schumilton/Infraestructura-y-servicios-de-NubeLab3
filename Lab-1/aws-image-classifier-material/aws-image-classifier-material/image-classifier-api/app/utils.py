from io import BytesIO
from pathlib import Path
import re
from typing import Optional
from uuid import uuid4

from PIL import Image, UnidentifiedImageError


def generate_id() -> str:
    return str(uuid4())


def safe_filename(filename: Optional[str]) -> str:
    original = Path(filename or "image").name
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", original).strip("._")
    return cleaned or "image"


def validate_image_bytes(content: bytes, content_type: Optional[str], max_size_bytes: int) -> None:
    if not content:
        raise ValueError("El fichero esta vacio")

    if len(content) > max_size_bytes:
        raise ValueError("El fichero supera el tamano maximo permitido")

    if not content_type or not content_type.startswith("image/"):
        raise ValueError("El fichero debe enviarse con un content type de imagen")

    try:
        with Image.open(BytesIO(content)) as image:
            image.verify()
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("El fichero no es una imagen valida") from exc
