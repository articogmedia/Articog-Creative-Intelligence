from pathlib import Path
from typing import Protocol


class OCRService(Protocol):
    async def extract_text(self, image_path: Path) -> list[dict]:
        """Return text blocks with frame and bounding-box evidence."""


class UnconfiguredOCRService:
    async def extract_text(self, image_path: Path) -> list[dict]:
        raise RuntimeError(f"OCR is not configured; no text was produced for {image_path.name}.")
