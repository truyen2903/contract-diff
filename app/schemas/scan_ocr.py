"""First-class OCR response models for the disabled slice."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ScanOCRUnavailable(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    error_code: Literal["OCR_DISABLED", "OCR_CONTAINMENT_UNAVAILABLE"]
    detail: str = Field(max_length=256)
