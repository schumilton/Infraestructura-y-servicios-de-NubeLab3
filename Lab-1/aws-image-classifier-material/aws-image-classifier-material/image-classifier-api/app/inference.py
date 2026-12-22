from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image, ImageOps

from .config import get_settings


MODEL_INPUT_SIZE = (224, 224)
IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)


@dataclass(frozen=True)
class PredictionResult:
    class_index: int
    label: str
    confidence: float


def _project_root() -> Path:
    return Path(__file__).resolve().parents[1]


def _resolve_project_path(path_value: str) -> Path:
    path = Path(path_value)
    if path.is_absolute():
        return path
    return _project_root() / path


def _human_label(raw_label: str) -> str:
    parts = raw_label.strip().split(maxsplit=1)
    if len(parts) == 2 and parts[0].startswith("n") and parts[0][1:].isdigit():
        return parts[1]
    return raw_label.strip()


@lru_cache
def load_labels() -> list[str]:
    labels_path = _resolve_project_path(get_settings().labels_path)
    with labels_path.open("r", encoding="utf-8") as labels_file:
        return [_human_label(line) for line in labels_file if line.strip()]


@lru_cache
def load_session() -> ort.InferenceSession:
    model_path = _resolve_project_path(get_settings().model_path)
    session_options = ort.SessionOptions()
    session_options.intra_op_num_threads = 1
    return ort.InferenceSession(
        str(model_path),
        sess_options=session_options,
        providers=["CPUExecutionProvider"],
    )


def preprocess_image(content: bytes) -> np.ndarray:
    with Image.open(BytesIO(content)) as image:
        rgb_image = image.convert("RGB")
        resized = ImageOps.fit(
            rgb_image,
            MODEL_INPUT_SIZE,
            method=Image.Resampling.BILINEAR,
            centering=(0.5, 0.5),
        )

    image_array = np.asarray(resized, dtype=np.float32) / 255.0
    normalized = (image_array - IMAGENET_MEAN) / IMAGENET_STD
    channels_first = np.transpose(normalized, (2, 0, 1))
    return np.expand_dims(channels_first, axis=0).astype(np.float32)


def softmax(scores: np.ndarray) -> np.ndarray:
    scores = scores.astype(np.float64)
    scores = scores - np.max(scores)
    exp_scores = np.exp(scores)
    return exp_scores / np.sum(exp_scores)


def predict_image(content: bytes) -> PredictionResult:
    session = load_session()
    labels = load_labels()
    input_name = session.get_inputs()[0].name
    input_tensor = preprocess_image(content)

    raw_output = session.run(None, {input_name: input_tensor})[0]
    scores = np.asarray(raw_output).reshape(-1)
    probabilities = softmax(scores)

    class_index = int(np.argmax(probabilities))
    confidence = float(probabilities[class_index])
    label = labels[class_index] if class_index < len(labels) else f"class_{class_index}"

    return PredictionResult(
        class_index=class_index,
        label=label,
        confidence=confidence,
    )
