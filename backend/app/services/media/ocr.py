import asyncio
import json
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Protocol, Sequence


Point = tuple[float, float]
DEFAULT_RECOGNITION_MODEL = "PP-OCRv5_mobile_rec"
_INDIC_RECOGNITION_MODELS = {
    "hindi": "devanagari_PP-OCRv5_mobile_rec",
    "hinglish": "devanagari_PP-OCRv5_mobile_rec",
    "telugu": "te_PP-OCRv5_mobile_rec",
}


@dataclass(frozen=True)
class OCRTextBlock:
    text: str
    confidence: float
    polygon: tuple[Point, ...]


class OCRPipeline(Protocol):
    def predict(self, input: str) -> Sequence[object]:
        ...


class OCRService(Protocol):
    async def extract_text(
        self,
        image_path: Path,
        language_hint: str | None = None,
    ) -> list[OCRTextBlock]:
        """Return recognized text with frame-local bounding polygons."""


class PaddleOCRService:
    def __init__(
        self,
        pipeline_loader: Callable[[str], OCRPipeline] | None = None,
    ) -> None:
        self._pipeline_loader = pipeline_loader or _load_paddle_ocr_pipeline

    async def extract_text(
        self,
        image_path: Path,
        language_hint: str | None = None,
    ) -> list[OCRTextBlock]:
        return await asyncio.to_thread(
            self._extract_text_sync,
            image_path,
            language_hint,
        )

    def _extract_text_sync(
        self,
        image_path: Path,
        language_hint: str | None,
    ) -> list[OCRTextBlock]:
        blocks: list[OCRTextBlock] = []
        for model_name in _recognition_models(language_hint):
            pipeline = self._pipeline_loader(model_name)
            for result in pipeline.predict(input=str(image_path)):
                blocks.extend(_parse_result(result))
        return _deduplicate_blocks(blocks)


def _recognition_models(language_hint: str | None) -> tuple[str, ...]:
    language = (language_hint or "").strip().casefold()
    specialized = next(
        (
            model_name
            for language_name, model_name in _INDIC_RECOGNITION_MODELS.items()
            if language_name in language
        ),
        None,
    )
    if specialized is None:
        return (DEFAULT_RECOGNITION_MODEL,)
    return (specialized, DEFAULT_RECOGNITION_MODEL)


def _parse_result(result: object) -> list[OCRTextBlock]:
    payload: object
    if isinstance(result, dict):
        payload = result
    else:
        payload = getattr(result, "json", None)
        if callable(payload):
            payload = payload()
    if isinstance(payload, str):
        payload = json.loads(payload)
    if not isinstance(payload, dict):
        raise ValueError("PaddleOCR returned an invalid result object.")
    data = payload.get("res", payload)
    if not isinstance(data, dict):
        raise ValueError("PaddleOCR returned malformed result data.")
    polygons = _as_list(data.get("dt_polys"))
    texts = _as_list(data.get("rec_texts"))
    scores = _as_list(data.get("rec_scores"))
    if not (len(polygons) == len(texts) == len(scores)):
        raise ValueError("PaddleOCR returned mismatched text and position results.")

    blocks: list[OCRTextBlock] = []
    for raw_polygon, raw_text, raw_score in zip(polygons, texts, scores, strict=True):
        text = str(raw_text).strip()
        if not text:
            continue
        polygon = _parse_polygon(raw_polygon)
        confidence = float(raw_score)
        if not 0 <= confidence <= 1:
            raise ValueError("PaddleOCR returned a confidence score outside [0, 1].")
        blocks.append(OCRTextBlock(text, confidence, polygon))
    return blocks


def _as_list(value: object) -> list:
    if hasattr(value, "tolist"):
        value = value.tolist()
    if not isinstance(value, list):
        raise ValueError("PaddleOCR returned a non-list result field.")
    return value


def _parse_polygon(value: object) -> tuple[Point, ...]:
    if hasattr(value, "tolist"):
        value = value.tolist()
    if not isinstance(value, list) or len(value) < 4:
        raise ValueError("PaddleOCR returned an invalid text polygon.")
    points: list[Point] = []
    for point in value:
        if hasattr(point, "tolist"):
            point = point.tolist()
        if not isinstance(point, (list, tuple)) or len(point) != 2:
            raise ValueError("PaddleOCR returned an invalid polygon point.")
        x, y = float(point[0]), float(point[1])
        points.append((x, y))
    return tuple(points)


def _deduplicate_blocks(blocks: list[OCRTextBlock]) -> list[OCRTextBlock]:
    unique: list[OCRTextBlock] = []
    for block in blocks:
        duplicate = next(
            (
                index
                for index, existing in enumerate(unique)
                if _same_box(existing.polygon, block.polygon)
            ),
            None,
        )
        if duplicate is None:
            unique.append(block)
        elif block.confidence > unique[duplicate].confidence:
            unique[duplicate] = block
    return unique


def _same_box(first: tuple[Point, ...], second: tuple[Point, ...]) -> bool:
    first_bounds = polygon_bounds(first)
    second_bounds = polygon_bounds(second)
    first_area = max(0.0, first_bounds[2] - first_bounds[0]) * max(
        0.0, first_bounds[3] - first_bounds[1]
    )
    second_area = max(0.0, second_bounds[2] - second_bounds[0]) * max(
        0.0, second_bounds[3] - second_bounds[1]
    )
    intersection_width = max(
        0.0,
        min(first_bounds[2], second_bounds[2]) - max(first_bounds[0], second_bounds[0]),
    )
    intersection_height = max(
        0.0,
        min(first_bounds[3], second_bounds[3]) - max(first_bounds[1], second_bounds[1]),
    )
    intersection = intersection_width * intersection_height
    union = first_area + second_area - intersection
    return union > 0 and intersection / union >= 0.8


def polygon_bounds(polygon: tuple[Point, ...]) -> tuple[float, float, float, float]:
    xs = [point[0] for point in polygon]
    ys = [point[1] for point in polygon]
    return min(xs), min(ys), max(xs), max(ys)


@lru_cache(maxsize=3)
def _load_paddle_ocr_pipeline(recognition_model_name: str) -> OCRPipeline:
    try:
        from paddleocr import PaddleOCR
    except ImportError as error:
        raise RuntimeError("PaddleOCR is not installed.") from error
    return PaddleOCR(
        text_detection_model_name="PP-OCRv5_mobile_det",
        text_recognition_model_name=recognition_model_name,
        use_doc_orientation_classify=False,
        use_doc_unwarping=False,
        use_textline_orientation=False,
        device="cpu",
    )
