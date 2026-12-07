"""Adaptive OCR module for ContractDiff (Stage 1: standalone offline extractor & CLI)."""

from __future__ import annotations

from app.extractors.ocr.limits import (
    OCREngineUnavailableError,
    OCRInvalidPDFError,
    OCRLimits,
    OCRResourceLimitError,
    OCRTimeoutError,
)
from app.extractors.ocr.models import (
    OCRDocumentResult,
    OCRLine,
    OCRPageResult,
    OCRReading,
    OCRWord,
)
from app.extractors.ocr.pipeline import process_pdf, process_pdf_to_json_file
from app.extractors.ocr.tesseract import is_tesseract_available

__all__ = [
    "OCRDocumentResult",
    "OCREngineUnavailableError",
    "OCRInvalidPDFError",
    "OCRLimits",
    "OCRLine",
    "OCRPageResult",
    "OCRReading",
    "OCRResourceLimitError",
    "OCRTimeoutError",
    "OCRWord",
    "is_tesseract_available",
    "process_pdf",
    "process_pdf_to_json_file",
]
