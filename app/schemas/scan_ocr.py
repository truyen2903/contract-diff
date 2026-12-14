"""First-class OCR lifecycle request and response models."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ScanOCRUnavailable(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    error_code: Literal["OCR_DISABLED", "OCR_CONTAINMENT_UNAVAILABLE"]
    detail: str = Field(max_length=256)


Language = Literal["vie", "eng", "vie+eng"]
Policy = Literal["FORCE_OCR", "AUTO_MIXED"]
SessionKind = Literal["SCAN", "DIGITAL"]
AttemptStatus = Literal["PENDING", "RUNNING", "COMPLETE", "PARTIAL", "FAILED", "CANCELLED"]
RecognitionStatus = Literal["COMPLETE", "PARTIAL", "FAILED", "CANCELLED"]
Disposition = Literal["UNREVIEWED", "CHECKED_AGAINST_IMAGE", "CONFIRMED_BLANK", "EXCLUDED"]
CriticalKind = Literal["money", "date", "number", "percent", "negation"]
ProvenanceKind = Literal["PDF_TEXT", "OCR", "USER_EDITED"]


class ScanModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)


class PageRange(ScanModel):
    first_page: int
    last_page: int


class ScanSelection(PageRange):
    language: Language
    policy: Policy


class RecognizeRequest(ScanModel):
    operation_id: str = Field(max_length=36)


class Preview(ScanModel):
    page: int
    width_px: int = Field(gt=0)
    height_px: int = Field(gt=0)
    width_pt: float = Field(gt=0)
    height_pt: float = Field(gt=0)
    displayed_pt_to_px: tuple[float, float, float, float, float, float]


class Operation(ScanModel):
    operation_id: str
    stage: Literal["PREVIEW", "RECOGNIZE", "COMPARE"]
    page: int | None


class Attempt(ScanModel):
    status: AttemptStatus = "PENDING"
    error_code: str | None = None
    warning_codes: list[str] = Field(default_factory=list)


class PageState(ScanModel):
    page: int
    preview_ready: bool = False
    preview_attempts: int = 0
    recognition_attempts: int
    last_preview_attempt: Attempt = Field(default_factory=Attempt)
    last_recognition_attempt: Attempt
    recognition_status: RecognitionStatus | None
    recognition_revision: str | None
    review_revision: str | None = None
    review_status: Disposition = "UNREVIEWED"
    warning_codes: list[str] = Field(default_factory=list)
    failed_attempt_warning_codes: list[str] = Field(default_factory=list)


class Session(ScanModel):
    session_id: str
    kind: SessionKind
    filename: str
    page_count: int
    revision: str
    selection: ScanSelection | PageRange | None
    expires_at: str
    active: Operation | None
    pages: list[PageState]


class CreatedSession(ScanModel):
    session_token: str
    session: Session


Box = tuple[float, float, float, float]
Span = tuple[int, int]


class Word(ScanModel):
    word_id: str
    span: Span
    box: Box | None
    confidence: float | None
    critical: CriticalKind | None
    readings: list[str]


class Line(ScanModel):
    line_id: str
    span: Span
    source: Literal["OCR", "PDF_TEXT"]
    box: Box | None
    words: list[Word]


class Warning(ScanModel):
    code: str
    detail: str
    box: Box | None = Field(default=None, exclude_if=lambda box: box is None)


class HintCell(ScanModel):
    spans: list[Span]
    box: Box | None


class TableHint(ScanModel):
    table_id: str
    box: Box | None
    line_ids: list[str]
    rows: list[list[HintCell]]
    assessment: Literal["CANDIDATE", "UNRESOLVED"]


class Recognition(ScanModel):
    page: int
    recognition_revision: str
    status: RecognitionStatus
    requested_language: Language
    effective_language: Language | None
    source: Literal["OCR", "PDF_TEXT"] | None
    text: str
    lines: list[Line]
    tables: list[TableHint]
    warnings: list[Warning]
    blank_suggested: bool
    wall_ms: int = Field(ge=0)


class CriticalSpan(ScanModel):
    span: Span
    kind: CriticalKind


class Run(ScanModel):
    span: Span
    kind: ProvenanceKind
    recognition_span: Span | None = Field(default=None, exclude_if=lambda span: span is None)


class ReviewWrite(ScanModel):
    recognition_revision: str | None
    expected_review_revision: str | None
    disposition: Disposition
    text: str
    excluded_line_ids: list[str]


class Review(ScanModel):
    recognition_revision: str | None
    review_revision: str
    disposition: Disposition
    text: str
    excluded_line_ids: list[str]
    provenance_runs: list[Run]
    critical_spans: list[CriticalSpan]
    warning_codes: list[str]
    failed_attempt_warning_codes: list[str]


class ReviewResult(ScanModel):
    review: Review
    revision: str
