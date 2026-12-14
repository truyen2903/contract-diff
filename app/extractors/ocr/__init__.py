"""Adaptive OCR module for ContractDiff (Stage 1: standalone offline extractor & CLI).

Public names are resolved lazily (PEP 562) so that importing a light submodule such as
``app.extractors.ocr.critical`` or ``app.extractors.ocr.models`` from the API process does not import
the native image stack (numpy, PIL, cv2) that the OCR pipeline needs."""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS = {
    "OCREngineUnavailableError": "app.extractors.ocr.limits",
    "OCRInvalidPDFError": "app.extractors.ocr.limits",
    "OCRLimits": "app.extractors.ocr.limits",
    "OCRResourceLimitError": "app.extractors.ocr.limits",
    "OCRTimeoutError": "app.extractors.ocr.limits",
    "OCRDocumentResult": "app.extractors.ocr.models",
    "OCRLine": "app.extractors.ocr.models",
    "OCRPageResult": "app.extractors.ocr.models",
    "OCRReading": "app.extractors.ocr.models",
    "OCRWord": "app.extractors.ocr.models",
    "process_pdf": "app.extractors.ocr.pipeline",
    "process_pdf_to_json_file": "app.extractors.ocr.pipeline",
    "is_tesseract_available": "app.extractors.ocr.tesseract",
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str) -> Any:
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_EXPORTS))
