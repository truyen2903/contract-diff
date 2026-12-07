"""Data models for Adaptive OCR matching the shared OUT.json interface contract."""

from __future__ import annotations

from dataclasses import dataclass, field
import unicodedata
from typing import Literal

SourceKind = Literal["PDF_TEXT", "OCR"]
CriticalKind = Literal["money", "number", "date", "percent", "negation"]


def _round_coord(val: float) -> float:
    return round(float(val), 2)


def _round_conf(val: float | None) -> float | None:
    if val is None:
        return None
    return round(max(0.0, min(100.0, float(val))), 2)


@dataclass(slots=True)
class OCRReading:
    text: str
    conf: float | None
    config: str

    def to_dict(self) -> dict:
        return {
            "text": self.text,
            "conf": _round_conf(self.conf),
            "config": self.config,
        }


@dataclass(slots=True)
class OCRWord:
    text: str
    bbox: list[float]
    conf: float | None
    source: SourceKind
    critical: CriticalKind | None = None
    verified: bool = False
    readings: list[OCRReading] = field(default_factory=list)
    # Internal metadata (never serialized directly into word JSON keys)
    in_table_cell: bool = False
    table_cell_bbox: tuple[float, float, float, float] | None = None
    doubt_reason: str | None = None

    def _schema_safe_verified(self) -> bool:
        # Directive A: OCR tokens (and single-source PDF_TEXT tokens) are never certified verified=True.
        return False

    def to_dict(self) -> dict:
        x0, top, x1, bottom = (_round_coord(v) for v in self.bbox[:4])
        if x1 < x0:
            x0, x1 = x1, x0
        if bottom < top:
            top, bottom = bottom, top
        conf_val = None if self.source == "PDF_TEXT" else _round_conf(0.0 if self.conf is None else self.conf)
        return {
            "text": self.text,
            "bbox": [x0, top, x1, bottom],
            "conf": conf_val,
            "source": self.source,
            "critical": self.critical,
            "verified": self._schema_safe_verified(),
            "readings": [r.to_dict() for r in self.readings],
        }


@dataclass(slots=True)
class OCRLine:
    text: str
    bbox: list[float]
    words: list[OCRWord] = field(default_factory=list)

    def to_dict(self) -> dict:
        x0, top, x1, bottom = (_round_coord(v) for v in self.bbox[:4])
        if x1 < x0:
            x0, x1 = x1, x0
        if bottom < top:
            top, bottom = bottom, top
        return {
            "text": self.text,
            "bbox": [x0, top, x1, bottom],
            "words": [w.to_dict() for w in self.words],
        }


@dataclass(slots=True)
class OCRPageResult:
    page: int
    width: float
    height: float
    rotation: int
    source: SourceKind
    text: str
    lines: list[OCRLine] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    # Internal (not serialized): displayed-CropBox offset so callers can map bboxes back to pdfplumber space.
    disp_offset_x: float = 0.0
    disp_offset_y: float = 0.0

    def to_dict(self) -> dict:
        return {
            "page": int(self.page),
            "width": _round_coord(self.width),
            "height": _round_coord(self.height),
            "rotation": int(self.rotation) % 360,
            "source": self.source,
            "text": self.text,
            "lines": [line.to_dict() for line in self.lines],
            "warnings": list(self.warnings),
        }


@dataclass(slots=True)
class OCRDocumentResult:
    pages: list[OCRPageResult]
    timing_s: float
    peak_rss_mb: float

    def to_dict(self) -> dict:
        return {
            "pages": [p.to_dict() for p in self.pages],
            "timing_s": round(float(self.timing_s), 4),
            "peak_rss_mb": round(float(self.peak_rss_mb), 2),
        }


@dataclass(slots=True)
class QualityMetrics:
    dpi: int
    width_px: int
    height_px: int
    contrast_range: float
    mean_luma: float
    ink_ratio: float
    speckle_ratio: float
    laplacian_var: float
    bg_unevenness: float
    skew_deg: float
    skew_confidence: float
    median_char_height_px: float
    has_multi_column: bool = False
    has_table_grid: bool = False
    is_sideways_suspect: bool = False
    low_contrast_noise: bool = False


@dataclass(slots=True)
class PreprocessPlan:
    dpi: int
    recipe: str
    deskew_deg: float = 0.0
    orient_deg: int = 0
    denoise_mode: str = "none"
    contrast_mode: str = "auto"
    threshold_mode: str = "none"
    sharpen: bool = False
    remove_grid_lines: bool = False
    psm: int = 6
    lang: str = "vie+eng"
    # Blob-count stabilisation deletes small ink components; evidence surfaces used to VERIFY a reading
    # must never delete ink, so they disable it.
    stabilize_blobs: bool = True
    def config_tag(self) -> str:
        parts = [f"dpi={self.dpi}", f"prep={self.recipe}", f"psm={self.psm}", f"lang={self.lang}"]
        if self.orient_deg:
            parts.append(f"orient={self.orient_deg}")
        if abs(self.deskew_deg) >= 0.05:
            parts.append(f"deskew={self.deskew_deg:+.2f}")
        return ",".join(parts)
