"""First-class OCR lifecycle request and response models."""

from typing import Annotated, Any, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, model_validator

from app.core.config import MAX_PDF_PAGES


def _coerce_span(value: Any) -> Any:
    if type(value) is list and len(value) == 2 and type(value[0]) is int and type(value[1]) is int:
        return (value[0], value[1])
    return value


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
Span = Annotated[tuple[int, int], BeforeValidator(_coerce_span)]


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


class SessionRef(ScanModel):
    session_id: str = Field(min_length=1, max_length=64)
    revision: str = Field(min_length=1, max_length=64)
    range: PageRange | None = None

    @model_validator(mode="after")
    def validate_ref_fields(self):
        if any(ord(ch) <= 0x20 or ord(ch) >= 0x7F for ch in self.revision):
            raise ValueError("revision must be printable ASCII")
        if "range" in self.model_fields_set and self.range is None:
            raise ValueError("range cannot be null when provided")
        return self


class CompareRequest(ScanModel):
    operation_id: str = Field(max_length=36)
    old: SessionRef
    new: SessionRef


class EditExcerpt(ScanModel):
    recognition_span: Span | None
    transcript_span: Span | None
    before: str
    after: str


class ComparedTable(ScanModel):
    table_id: str = Field(min_length=1)
    assessment: Literal["STRUCTURED", "UNASSESSED"]
    row_count: int | None = Field(..., ge=0)
    column_count: int | None = Field(..., ge=0)
    warning_codes: list[str]
    transcript_spans: list[Span]
    node_id: str | None
    table_index: int | None = Field(..., ge=0)


class ComparedPage(ScanModel):
    page: int = Field(ge=1, le=MAX_PDF_PAGES)
    review_status: Disposition | None
    recognition_status: RecognitionStatus | None
    recognition_revision: str | None
    review_revision: str | None
    recognition_source: Literal["PDF_TEXT", "OCR"] | None
    provenance_runs: list[Run]
    critical_spans: list[CriticalSpan]
    warning_codes: list[str]
    failed_attempt_warning_codes: list[str]
    excluded_line_ids: list[str]
    edited_line_count: int = Field(ge=0)
    edits: list[EditExcerpt]
    tables: list[ComparedTable]


class SideScope(ScanModel):
    kind: SessionKind
    physical_page_count: int = Field(ge=1, le=MAX_PDF_PAGES)
    revision: str = Field(min_length=1, max_length=64)
    selection: ScanSelection | PageRange
    range: PageRange
    pages: list[ComparedPage]
    warning_codes: list[str]
    edits_truncated: bool


class ScanResult(ScanModel):
    review_required: Literal[True] = True
    processing_status: Literal["COMPLETE", "PARTIAL", "INCOMPLETE"]
    transcript_coverage: Literal["ALL_INCLUDED_PAGES_REVIEWED"] = "ALL_INCLUDED_PAGES_REVIEWED"
    old: SideScope
    new: SideScope
