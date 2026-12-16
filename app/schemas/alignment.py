"""Validation of side-local references, complete node coverage, b3-v2 evidence & source offsets."""

import json
import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.core.config import PDF_SCOPE_NOTICE
from app.engines.clause_aligner import validate_config
from app.engines.similarity import (
    CHANGE_GUARD_WARNING_CODES,
    body_start,
    canonical_label_key,
    is_polarity_safe_format_only,
)
from app.engines.table_diff import COLUMN_ALIGNMENT_AMBIGUOUS, TABLE_REVIEW_WARNING_CODES
from app.engines.text_diff import TEXT_MOVED_ELSEWHERE, normalize_moved_text
from app.extractors.layout_cleaner import REVIEW_PAGE_WARNINGS


Side = Literal["old", "new"]
Kind = Literal["PREAMBLE", "PARAGRAPH", "ARTICLE", "CLAUSE", "SIGNATURE", "TABLE"]
Score = Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
Offset = Annotated[int, Field(ge=0)]
NodeID = Annotated[str, Field(min_length=1)]
Stage = Literal[
    "EXACT_ANCHOR",
    "STAGE1_ARTICLE",
    "STAGE1_INTRA_CLAUSE",
    "STAGE2_ORPHAN_CLAUSE",
    "STAGE1_BLOCK",
    "STAGE3_RECOVERY",
    "UNMATCHED",
]
# UNCOMPARED: a one-sided row whose counterpart may sit on a page OCR could not read (CONTRACT §3).
Category = Literal["ADDED", "DELETED", "UNCHANGED", "MODIFIED", "MOVED", "MOVED_AND_MODIFIED", "RENUMBERED",
                   "UNCOMPARED"]
ChangeType = Literal[
    "ADDED",
    "DELETED",
    "CONTENT_MODIFIED",
    "RENUMBERED",
    "LABEL_CHANGED",
    "MOVED",
    "PARENT_CHANGED",
    "FORMAT_CHANGED",
    "SPLIT",
    "MERGED",
    "RESTRUCTURED",
]
EntityType = Literal["MONEY", "DATE", "DURATION", "PERCENTAGE", "MODALITY", "CROSS_REF"]
EvidenceScope = Literal["EXPLICIT", "INHERITED", "UNRESOLVED"]
CalendarType = Literal["CALENDAR", "WORKING", "UNSPECIFIED"]
SemanticSignal = Literal[
    "MONEY_CHANGE",
    "DATE_DURATION_CHANGE",
    "PERCENTAGE_CHANGE",
    "MODALITY_SIGNAL_CHANGE",
    "CROSS_REF_CHANGE",
    "TEXT_EDIT",
    "FORMATTING_ONLY",
    "INTERNAL_CROSS_REFERENCE_RISK",
]
ReviewPriority = Literal["LOW", "MEDIUM", "HIGH", "CRITICAL", "UNASSESSED"]
EvidenceKind = Literal[
    "LABEL",
    "CONTENT_INSERT",
    "CONTENT_DELETE",
    "CONTENT_REPLACE",
    "CONTENT_ANCHOR",
    "MOVE_SOURCE",
    "MOVE_TARGET",
    "SPLIT_SOURCE",
    "SPLIT_PART",
    "MERGE_PART",
    "MERGE_TARGET",
    "RESTRUCTURE_PART",
    "PARAGRAPH_MOVE_SOURCE",
    "PARAGRAPH_MOVE_TARGET",
    "TABLE_CELL_CHANGE",
    "TABLE_ROW_MOVE",
    "TABLE_COLUMN_CHANGE",
    "FORMAT_CHANGE",
    "ENTITY_DELTA",
    "CONTEXT_SPAN",
]
RelationType = Literal[
    "ONE_TO_MANY_SPLIT",
    "MANY_TO_ONE_MERGE",
    "MANY_TO_MANY_RESTRUCTURE",
    "CROSS_TYPE_MATCH",
    "PARAGRAPH_MOVE",
    "TABLE_ROW_MOVE",
]
RouteClass = Literal[
    "EXACT_FAST_PATH",
    "CERTIFIED_SHORTCUT",
    "FULL_STRUCTURED",
    "HEURISTIC_ROUTE",
    "BUDGET_LIMITED",
]
TableStatus = Literal["COMPLETE", "INCOMPLETE_BUDGET", "REFUSED_IRREGULAR"]

_RESTRUCTURE_RELATION_MARKER = {
    "ONE_TO_MANY_SPLIT": "SPLIT",
    "MANY_TO_ONE_MERGE": "MERGED",
    "MANY_TO_MANY_RESTRUCTURE": "RESTRUCTURED",
}
_RESTRUCTURE_MARKERS = frozenset(_RESTRUCTURE_RELATION_MARKER.values())


class CompactModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class AlignmentConfig(CompactModel):
    tau_min: Score
    tau_lex_floor: Score
    tau_orphan: Score
    tau_high: Score
    delta_margin: Score
    edge_penalty_alpha: Score
    one_sided_title: Literal["omit", "half", "zero"]
    move_convention: Literal["v2-4.3-zero-based-v1"]

    @model_validator(mode="after")
    def check_thresholds(self):
        validate_config(self.model_dump())
        return self


class SourceSegment(CompactModel):
    page: int = Field(ge=1)
    own_start: Offset
    own_end: Offset
    clean_start: Offset
    clean_end: Offset
    raw_start: Offset
    raw_end: Offset
    raw_exact: bool


class Span(CompactModel):
    start: Offset
    end: Offset

    @model_validator(mode="after")
    def check_order(self):
        if self.end < self.start:
            raise ValueError("span end before start")
        return self


class LayoutBBox(CompactModel):
    page: int = Field(ge=1)
    x0: float = Field(allow_inf_nan=False)
    top: float = Field(allow_inf_nan=False)
    x1: float = Field(allow_inf_nan=False)
    bottom: float = Field(allow_inf_nan=False)


class TableGridCell(CompactModel):
    col_index: Offset
    span: Span
    continuation_spans: list[Span] = Field(default_factory=list)


class TableGridRow(CompactModel):
    row_index: Offset
    span: Span
    cells: list[TableGridCell] = Field(min_length=2)


class OcrGridGeometry(CompactModel):
    page: int = Field(ge=1)
    axis: Literal[0, 1]
    bounds: list[Annotated[float, Field(allow_inf_nan=False)]] = Field(min_length=4, max_length=4)
    cuts: list[Annotated[float, Field(allow_inf_nan=False)]] = Field(min_length=3, max_length=25)
    row_centers: list[Annotated[float, Field(allow_inf_nan=False)]] = Field(min_length=2, max_length=480)


class TableGrid(CompactModel):
    delimiter: Literal["PIPE", "TAB", "PDF_GEOMETRY"]
    ocr_cells: bool | None = None
    ocr_geometry: OcrGridGeometry | None = None
    span: Span
    col_count: int = Field(ge=2)
    rows: list[TableGridRow] = Field(min_length=2)
    panel_spans: list[Span] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_ocr_geometry(self):
        geometry = self.ocr_geometry
        if geometry is not None and (
            len(geometry.cuts) != self.col_count + 1 or len(geometry.row_centers) != len(self.rows)
            or any(a >= b for a, b in zip(geometry.cuts, geometry.cuts[1:]))
            or geometry.bounds[0] >= geometry.bounds[2] or geometry.bounds[1] >= geometry.bounds[3]
        ):
            raise ValueError("OCR grid geometry does not match its shape")
        return self


class CompactNode(CompactModel):
    node_id: NodeID
    node_type: Kind
    parent_id: NodeID | None
    own_text: str
    section_context: str | None
    number_label: str | None
    title: str | None
    warnings: list[str]
    body_offset: Offset
    raw_offsets_exact: bool
    source_segments: list[SourceSegment]
    # Additive b3-v2 optional fields (M2 / M4)
    number_span: Span | None = None
    label_span: Span | None = None
    heading_span: Span | None = None
    body_span: Span | None = None
    layout_bbox: LayoutBBox | None = None
    layout_boxes: list[LayoutBBox] = Field(default_factory=list)
    paragraph_boundaries: list[Offset] = Field(default_factory=list, max_length=256)
    table_grids: list[TableGrid] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_mapping(self):
        if self.body_offset != body_start(self.own_text, self.number_label)[0]:
            raise ValueError("invalid body offset")
        if self.number_span is not None:
            if not (0 <= self.number_span.start < self.number_span.end <= self.body_offset):
                raise ValueError("number_span outside [0, body_offset)")
        if self.label_span is not None:
            if not (0 <= self.label_span.start < self.label_span.end <= self.body_offset):
                raise ValueError("label_span outside [0, body_offset)")
            if self.number_span is not None:
                if not (self.label_span.start <= self.number_span.start < self.number_span.end <= self.label_span.end):
                    raise ValueError("number_span outside label_span")
        text_len = len(self.own_text)
        for sp_name, sp in (("heading_span", self.heading_span), ("body_span", self.body_span)):
            if sp is not None and not (0 <= sp.start <= sp.end <= text_len):
                raise ValueError(f"{sp_name} outside own_text")
        prev_b = -1
        for b in self.paragraph_boundaries:
            if not (self.body_offset <= b < text_len) or b <= prev_b:
                raise ValueError("paragraph boundaries must be strictly increasing inside [body_offset, len)")
            prev_b = b
        prev_grid_end = 0
        for grid in self.table_grids:
            if not (0 <= grid.span.start < grid.span.end <= text_len) or grid.span.start < prev_grid_end:
                raise ValueError("table_grid span outside own_text or overlapping")
            prev_grid_end = grid.span.end
            panel_end = grid.span.start
            for panel in grid.panel_spans:
                if not (panel_end <= panel.start < panel.end <= grid.span.end):
                    raise ValueError("table_grid panel span outside grid or out of order")
                panel_end = panel.end
            for row in grid.rows:
                if not (grid.span.start <= row.span.start <= row.span.end <= grid.span.end):
                    raise ValueError("table_grid row span outside grid")
                for cell in row.cells:
                    if not (row.span.start <= cell.span.start <= cell.span.end <= row.span.end):
                        raise ValueError("table_grid cell span outside row")
                    end = cell.span.end
                    for part in cell.continuation_spans:
                        if not (end < part.start < part.end <= row.span.end):
                            raise ValueError("table_grid continuation span outside row or out of order")
                        end = part.end
        end = 0
        previous = None
        for s in self.source_segments:
            size = s.own_end - s.own_start
            if (size <= 0 or s.clean_end - s.clean_start != size or s.raw_end <= s.raw_start
                    or (s.raw_exact and s.raw_end - s.raw_start != size)):
                raise ValueError("inconsistent segment length")
            if previous:
                if (s.own_start != end + 1 or self.own_text[end:end + 1] != "\n"
                        or s.clean_start <= previous.clean_end or s.page < previous.page
                        or (s.page == previous.page and s.raw_start <= previous.raw_end)):
                    raise ValueError("source segments out of order")
            elif s.own_start != 0:
                raise ValueError("unmapped prefix")
            end, previous = s.own_end, s
        if end != len(self.own_text) or self.raw_offsets_exact != all(s.raw_exact for s in self.source_segments):
            raise ValueError("incomplete source map")
        return self


class PageWarnings(CompactModel):
    page_number: int = Field(ge=1)
    warnings: list[str]


class PageDimensions(CompactModel):
    page_number: int = Field(ge=1)
    width: float = Field(gt=0, allow_inf_nan=False)
    height: float = Field(gt=0, allow_inf_nan=False)
    rotation: Literal[0, 90, 180, 270]
    x0: float = Field(default=0, allow_inf_nan=False)
    top: float = Field(default=0, allow_inf_nan=False)


class OcrLine(CompactModel):
    id: str = Field(pattern=r"^p[1-9][0-9]{0,4}-l[1-9][0-9]{0,5}$")
    text: str
    bbox: list[float] = Field(min_length=4, max_length=4)
    confidence: float = Field(ge=0, le=1, allow_inf_nan=False)
    needs_review: bool
    corrected: bool
    ocr_text: str | None = None
    second_reading: str | None = None
    # The two scans read differently here, but re-reading the same region of both images agreed:
    # one reading is used on both sides (the original reading is in ocr_text).
    cross_checked: bool | None = None
    cell_boxes: list[Annotated[list[Annotated[float, Field(allow_inf_nan=False)]], Field(min_length=4, max_length=4)]] | None = Field(default=None, max_length=24)

    @model_validator(mode="after")
    def check_cell_boxes(self):
        if self.cell_boxes is not None:
            if len(self.cell_boxes) != self.text.count("\t") + 1:
                raise ValueError("OCR cell count differs from the row")
            if any(x1 <= x0 or y1 <= y0 for x0, y0, x1, y1 in self.cell_boxes):
                raise ValueError("Invalid OCR cell box")
        return self


class OcrPage(CompactModel):
    page_number: int = Field(ge=1)
    status: Literal["ok", "low_confidence", "failed", "timeout"]
    engine: str
    mean_confidence: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)
    width: float = Field(gt=0, allow_inf_nan=False)
    height: float = Field(gt=0, allow_inf_nan=False)
    lines: list[OcrLine]
    message: str | None = None


class CompactDocument(CompactModel):
    side: Side
    source_type: Literal["PLAIN_TEXT", "PDF_DIGITAL"]
    page_count: Offset
    page_warnings: list[PageWarnings]
    warnings: list[str]
    needs_review: bool
    nodes: list[CompactNode]
    page_dimensions: list[PageDimensions] = Field(default_factory=list)
    ocr_pages: list[OcrPage] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_tree(self):
        nodes = {n.node_id: n for n in self.nodes}
        review_pages = any(w in REVIEW_PAGE_WARNINGS for p in self.page_warnings for w in p.warnings)
        if self.needs_review != bool(self.warnings or any(n.warnings for n in self.nodes) or review_pages):
            raise ValueError("inconsistent document review status")
        if len(nodes) != len(self.nodes):
            raise ValueError("duplicate document node")
        if len(self.page_warnings) != self.page_count or any(
                p.page_number != i for i, p in enumerate(self.page_warnings, 1)):
            raise ValueError("incomplete page warnings")
        for node in self.nodes:
            if node.node_type == "CLAUSE":
                parent = nodes.get(node.parent_id)
                if parent is None or parent.node_type != "ARTICLE":
                    raise ValueError("invalid clause parent")
            elif node.parent_id is not None:
                raise ValueError("invalid root parent")
            if any(s.page > self.page_count for s in node.source_segments):
                raise ValueError("unknown page")
        segments = [s for node in self.nodes for s in node.source_segments]
        last_clean, page_ends = -1, {}
        for segment in sorted(segments, key=lambda s: s.clean_start):
            if segment.clean_start < last_clean or segment.raw_start < page_ends.get(segment.page, 0):
                raise ValueError("overlapping source ownership")
            last_clean = segment.clean_end
            page_ends[segment.page] = segment.raw_end
        return self


class Candidate(CompactModel):
    candidate_side: Side
    node_id: NodeID
    score: Score


class WordChange(CompactModel):
    type: Literal["insert", "delete", "replace"]
    old_span: Span | None
    new_span: Span | None
    old_anchor: Offset | None = None
    new_anchor: Offset | None = None


class LabelChange(CompactModel):
    """Emitted ONLY when canonical kappa(old_label) != kappa(new_label).
    Uses old_span/new_span matching experiments/aedd/harness.py:115 and Master Goal §10."""
    old_label: str | None = None
    new_label: str | None = None
    old_canonical: str | None = None
    new_canonical: str | None = None
    old_span: Span | None = None
    new_span: Span | None = None
    kind: Literal["RENUMBERED", "ADDED", "DELETED"]


class EntityEvidence(CompactModel):
    page: int = Field(ge=1)
    clean_start: Offset
    clean_end: Offset
    raw_start: Offset
    raw_end: Offset
    raw_exact: bool
    source_node_id: NodeID | None = None


class NormalizedEntityValue(CompactModel):
    entity_id: str = Field(min_length=1)
    signal_type: EntityType
    raw_text: str
    char_start: Offset
    char_end: Offset
    normalized_value: str | None = None
    money_amount: str | None = Field(default=None, pattern=r"^\d+(?:\.\d+)?$")
    money_currency: str | None = Field(default=None, pattern=r"^[A-Z][A-Z0-9]{1,7}$")
    money_numeric_raw: str | None = None
    money_spelled_raw: str | None = None
    duration_value: str | None = Field(default=None, pattern=r"^\d+(?:\.\d+)?$")
    duration_unit: Literal["HOUR", "DAY", "WEEK", "MONTH", "YEAR"] | None = None
    calendar_type: CalendarType | None = None
    date_iso: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    percentage_rate: str | None = Field(default=None, pattern=r"^\d+(?:\.\d+)?$")
    percentage_period: Literal["DAY", "MONTH", "YEAR", "NONE"] | None = None
    percentage_base: str | None = None
    percentage_cap: str | None = None
    percentage_trigger: str | None = None
    modality_group: Literal["OBLIGATION", "PERMISSION", "PROHIBITION_EXEMPTION"] | None = None
    cross_ref_target: str | None = None
    is_ambiguous: bool = False
    ambiguity_reason: str | None = None
    evidence_scope: EvidenceScope = "EXPLICIT"
    context_source_node_id: NodeID | None = None
    source_evidence: list[EntityEvidence] = Field(default_factory=list)


class EntityDelta(CompactModel):
    signal_type: SemanticSignal
    old_entity: NormalizedEntityValue | None = None
    new_entity: NormalizedEntityValue | None = None
    is_value_changed: bool
    summary: str
    pairing_status: Literal["PAIRED", "ADDED", "DELETED", "AMBIGUOUS", "ORDER_CHANGED"]


class TableCellRef(CompactModel):
    table_index: Offset = 0
    row_index: Offset
    col_index: Offset
    column_header: str | None = None


class EvidenceRef(CompactModel):
    side: Side
    node_id: NodeID
    span: Span | None = None
    cell_ref: TableCellRef | None = None
    kind: EvidenceKind
    paired_with_index: Offset | None = None


class RelationMember(CompactModel):
    side: Side
    node_id: NodeID
    role: Literal["PRIMARY", "SOURCE", "TARGET", "PART", "PARAGRAPH_UNIT"]
    span: Span | None = None
    label_change: LabelChange | None = None


class NodeRelation(CompactModel):
    relation_id: str = Field(min_length=1)
    relation_type: RelationType
    members: list[RelationMember] = Field(min_length=2)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    confidence: Score
    warnings: list[str] = Field(default_factory=list)
    needs_review: bool
    review_priority: ReviewPriority
    review_reasons: list[str] = Field(default_factory=list)
    evidence_basis: str | None = None


class RoutingDecision(CompactModel):
    scope: str = Field(min_length=1)
    route_class: RouteClass
    stage1_strategy: Literal["EXACT_MATCH", "TABLE_DIFF", "STRUCTURED_DIFF", "TEXT_DIFF"]
    stage2_actions: list[Literal[
        "GLOBAL_ALIGNMENT",
        "PARAGRAPH_MOVE_DETECTION",
        "RECOVERY",
        "UNRESOLVED_FALLBACK",
    ]] = Field(default_factory=list)
    reason: str = Field(min_length=1)
    old_node_ids: list[NodeID] = Field(default_factory=list)
    new_node_ids: list[NodeID] = Field(default_factory=list)


class RoutingMetadata(CompactModel):
    processing_status: Literal["COMPLETE", "PARTIAL"]
    decisions: list[RoutingDecision] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


class TableColumnMapping(CompactModel):
    old_col: Offset | None = None
    new_col: Offset | None = None
    old_header: str | None = None
    new_header: str | None = None
    status: Literal["MATCHED", "MOVED", "ADDED", "DELETED"]


class TableCellDiff(CompactModel):
    col_index_old: Offset | None = None
    col_index_new: Offset | None = None
    column_header: str | None = None
    old_span: Span | None = None
    new_span: Span | None = None
    old_continuation_spans: list[Span] = Field(default_factory=list)
    new_continuation_spans: list[Span] = Field(default_factory=list)
    word_changes: list[WordChange] = Field(default_factory=list)
    entity_deltas: list[EntityDelta] = Field(default_factory=list)
    review_priority: ReviewPriority = "LOW"
    warnings: list[str] = Field(default_factory=list)
    needs_review: bool = False


class TableRowDiff(CompactModel):
    row_key: str | None = None
    old_row_index: Offset | None = None
    new_row_index: Offset | None = None
    old_row_span: Span | None = None
    new_row_span: Span | None = None
    status: Literal["UNCHANGED", "MODIFIED", "MOVED", "MOVED_AND_MODIFIED", "ADDED", "DELETED"]
    review_priority: ReviewPriority = "LOW"
    cell_diffs: list[TableCellDiff] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    needs_review: bool = False


class TableDiffResult(CompactModel):
    table_index: Offset = 0
    new_table_index: Offset | None = None
    new_node_id: NodeID | None = None
    table_status: TableStatus
    has_header: bool = False
    key_columns: list[Offset] = Field(default_factory=list)
    columns: list[TableColumnMapping] = Field(default_factory=list)
    rows: list[TableRowDiff] = Field(default_factory=list)
    review_priority: ReviewPriority = "HIGH"
    warnings: list[str] = Field(default_factory=list)
    needs_review: bool = True

    @model_validator(mode="after")
    def check_review_warnings(self):
        if (set(self.warnings) & TABLE_REVIEW_WARNING_CODES) and not self.needs_review:
            raise ValueError("table review warning requires needs_review")
        return self


class MovedTextLink(CompactModel):
    from_node_id: NodeID
    to_node_id: NodeID
    similarity: Score
    from_start: Offset | None = None
    from_end: Offset | None = None
    to_start: Offset | None = None
    to_end: Offset | None = None

    @model_validator(mode="after")
    def check_spans(self):
        spans = (self.from_start, self.from_end, self.to_start, self.to_end)
        present = [v is not None for v in spans]
        if any(present) and not all(present):
            raise ValueError("moved_text span offsets must be all present or all absent")
        if all(present) and (self.from_start >= self.from_end or self.to_start >= self.to_end):
            raise ValueError("moved_text span must satisfy start < end")
        return self


class Uncompared(CompactModel):
    failed_side: Side
    pages: list[int] = Field(min_length=1)

    @model_validator(mode="after")
    def check_pages(self):
        if any(p < 1 for p in self.pages) or self.pages != sorted(set(self.pages)):
            raise ValueError("uncompared pages must be sorted unique page numbers")
        return self


class AlignedPair(CompactModel):
    old_node_id: NodeID | None
    new_node_id: NodeID | None
    node_type: Kind
    category: Category
    alignment_stage: Stage
    parent_status: Literal["SAME", "CHANGED", "UNKNOWN"] | None
    parent_changed: bool | None
    similarity_score: Score
    alignment_confidence: Score
    second_best_gap: Score
    alternative_candidates: list[Candidate] = Field(max_length=2)
    warnings: list[str]
    needs_review: bool
    word_changes: list[WordChange]
    old_entities: list[NormalizedEntityValue] = Field(default_factory=list)
    new_entities: list[NormalizedEntityValue] = Field(default_factory=list)
    entity_deltas: list[EntityDelta] = Field(default_factory=list)
    semantic_signals: list[SemanticSignal] = Field(default_factory=list)
    review_priority: ReviewPriority = "LOW"
    review_reasons: list[str] = Field(default_factory=list)
    # Additive b3-v2 optional fields
    change_types: list[ChangeType] = Field(default_factory=list)
    label_change: LabelChange | None = None
    relation_ids: list[str] = Field(default_factory=list)
    cross_type_match: bool = False
    new_node_type: Kind | None = None
    table_diffs: list[TableDiffResult] = Field(default_factory=list)
    moved_text: list[MovedTextLink] = Field(default_factory=list)
    evidence_basis: str | None = None
    uncompared: Uncompared | None = None


TOKEN = re.compile(r"\S+")
_DIGITAL_IMAGE_PAGES_RE = re.compile(
    r"^DIGITAL_IMAGE_PAGES:(?:old=(\d+(?:,\d+)*)(?:;new=(\d+(?:,\d+)*))?|new=(\d+(?:,\d+)*))$"
)


def _validate_digital_image_pages_warning(
    warning: str,
    old_doc: CompactDocument,
    new_doc: CompactDocument,
) -> None:
    match = _DIGITAL_IMAGE_PAGES_RE.match(warning)
    if not match:
        raise ValueError("invalid DIGITAL_IMAGE_PAGES warning format")
    old_csv, new_csv_both, new_csv_only = match.groups()
    new_csv = new_csv_both if new_csv_both is not None else new_csv_only
    for side_name, csv_part, doc in (("old", old_csv, old_doc), ("new", new_csv, new_doc)):
        if csv_part is None:
            continue
        tokens = csv_part.split(",")
        if any(tok.startswith("0") for tok in tokens):
            raise ValueError("DIGITAL_IMAGE_PAGES forbids leading-zero page numbers")
        pages = [int(tok) for tok in tokens]
        if pages != sorted(set(pages)) or pages[0] < 1 or pages[-1] > doc.page_count:
            raise ValueError("DIGITAL_IMAGE_PAGES page numbers must be strictly sorted within [1, page_count]")
        if doc.source_type != "PDF_DIGITAL":
            raise ValueError("DIGITAL_IMAGE_PAGES requires PDF_DIGITAL source_type")


OCR_PAGE_UNCOMPARED = "OCR_PAGE_UNCOMPARED"
OCR_LIST_KINDS = ("OCR_PAGES", "OCR_FAILED_PAGES", "OCR_LOW_CONFIDENCE")
_OCR_SIDED_RE = re.compile(r"^(OCR_PAGES|OCR_FAILED_PAGES|OCR_LOW_CONFIDENCE):(old|new)=([1-9]\d*(?:,[1-9]\d*)*)$")
_OCR_FAILED = ("failed", "timeout")


def _ocr_lists(doc: CompactDocument) -> dict[str, str]:
    """The OCR page lists a document must carry, computed from its ocr_pages."""
    def numbers(predicate):
        return ",".join(str(p.page_number) for p in doc.ocr_pages if predicate(p))

    lists = {"OCR_PAGES": numbers(lambda p: True),
             "OCR_FAILED_PAGES": numbers(lambda p: p.status in _OCR_FAILED),
             "OCR_LOW_CONFIDENCE": numbers(lambda p: any(line.needs_review for line in p.lines))}
    return {kind: pages for kind, pages in lists.items() if pages}


def _combined_ocr_warnings(old_doc: CompactDocument, new_doc: CompactDocument) -> set[str]:
    """Check each document's sided OCR codes against its ocr_pages; return the combined top-level codes."""
    parts: dict[str, list[str]] = {}
    for doc in (old_doc, new_doc):
        sided = {}
        for warning in doc.warnings:
            match = _OCR_SIDED_RE.match(warning)
            if match:
                kind, side, pages = match.groups()
                if side != doc.side or kind in sided:
                    raise ValueError("OCR page warning on the wrong document or repeated")
                sided[kind] = pages
            elif warning.startswith(OCR_LIST_KINDS):
                raise ValueError("invalid OCR page warning format")
        if sided != _ocr_lists(doc):
            raise ValueError("OCR page warnings disagree with ocr_pages")
        unavailable = f"OCR_UNAVAILABLE:{doc.side}"
        other = "OCR_UNAVAILABLE:" + ("new" if doc.side == "old" else "old")
        if other in doc.warnings:
            raise ValueError("OCR_UNAVAILABLE on the wrong document")
        if unavailable in doc.warnings and (
                not doc.ocr_pages or any(p.status not in _OCR_FAILED or p.lines for p in doc.ocr_pages)):
            raise ValueError("OCR_UNAVAILABLE requires every OCR page failed")
        for kind, pages in sided.items():
            parts.setdefault(kind, []).append(f"{doc.side}={pages}")
    return {f"{kind}:{';'.join(values)}" for kind, values in parts.items()}


def _validate_ocr_rows(response) -> None:
    docs = {"old": response.old_document, "new": response.new_document}
    failed = {side: {p.page_number for p in doc.ocr_pages if p.status in _OCR_FAILED} for side, doc in docs.items()}
    for row in response.alignments:
        if row.uncompared is not None and not set(row.uncompared.pages) <= failed[row.uncompared.failed_side]:
            raise ValueError("UNCOMPARED pages must be failed OCR pages of failed_side")
    seen = set()
    for item in response.ocr_review:
        if item.row >= len(response.alignments) or item.change >= len(response.alignments[item.row].word_changes):
            raise ValueError("ocr_review refers to a missing word change")
        if (item.row, item.change) in seen:
            raise ValueError("duplicate ocr_review item")
        seen.add((item.row, item.change))


def validate_edits(old, new, changes):
    """Replay unchanged gaps in lockstep. A one-sided opcode has an implicit opposite cursor."""
    nodes = (old, new)
    bodies = [n.own_text[n.body_offset:] if n else "" for n in nodes]
    identical = bodies[0].split() == bodies[1].split()
    if identical != (not changes):
        raise ValueError("word changes inconsistent with body tokens")
    if not changes:
        return
    streams = [TOKEN.finditer(n.own_text, n.body_offset) if n else iter(()) for n in nodes]
    heads = [next(it, None) for it in streams]
    for change in changes:
        spans = (change.old_span, change.new_span)
        if (spans[0] is None) != (change.type == "insert") or (spans[1] is None) != (change.type == "delete"):
            raise ValueError("invalid opcode spans")
        # Validate zero-length opposite-side anchors (M2-4)
        if change.type == "replace" and (change.old_anchor is not None or change.new_anchor is not None):
            raise ValueError("replace opcode cannot carry zero-length anchor")
        if change.type == "insert":
            if change.new_anchor is not None:
                raise ValueError("insert opcode cannot carry new_anchor")
            if change.old_anchor is not None:
                if old is None or not (old.body_offset <= change.old_anchor <= len(old.own_text)):
                    raise ValueError("insert old_anchor outside old body")
        if change.type == "delete":
            if change.old_anchor is not None:
                raise ValueError("delete opcode cannot carry old_anchor")
            if change.new_anchor is not None:
                if new is None or not (new.body_offset <= change.new_anchor <= len(new.own_text)):
                    raise ValueError("delete new_anchor outside new body")
        while any(s and h and h.start() < s.start for s, h in zip(spans, heads)):
            if not all(heads) or heads[0].group() != heads[1].group():
                raise ValueError("mismatched unchanged opcode prefix")
            heads = [next(it, None) for it in streams]
        for i, span in enumerate(spans):
            if span is None:
                continue
            head = heads[i]
            if not head or head.start() != span.start:
                raise ValueError("opcode does not start at current token")
            while head and head.end() < span.end:
                head = next(streams[i], None)
            if not head or head.end() != span.end:
                raise ValueError("opcode does not end on a complete token")
            heads[i] = next(streams[i], None)
    while all(heads) and heads[0].group() == heads[1].group():
        heads = [next(it, None) for it in streams]
    if any(heads):
        raise ValueError("word changes do not cover the suffix")


def _validate_v2_truth_table(row, old, new, row_relations, incomplete):
    """Enforce exhaustive SHARED-DATA-MODEL Rev 4 §1.3 truth table for b3-v2."""
    ct = row.change_types
    if ct != sorted(set(ct)):
        raise ValueError("change_types must be sorted and unique")
    ct_set = set(ct)
    paired = old is not None and new is not None

    expected_rel_markers = {
        _RESTRUCTURE_RELATION_MARKER[rel.relation_type]
        for rel in row_relations
        if rel.relation_type in _RESTRUCTURE_RELATION_MARKER
    }
    actual_rel_markers = ct_set & _RESTRUCTURE_MARKERS
    if actual_rel_markers != expected_rel_markers:
        raise ValueError("restructuring change_types markers disagree with relation_ids")

    non_rel = ct_set - _RESTRUCTURE_MARKERS
    if ("PARENT_CHANGED" in non_rel) != (row.parent_status == "CHANGED"):
        raise ValueError("PARENT_CHANGED inconsistent with parent_status")

    if not paired:
        if row.label_change is not None:
            raise ValueError("unpaired row cannot carry label_change")
        if row.category == "UNCOMPARED":
            if ct_set:
                raise ValueError("UNCOMPARED row cannot carry change_types")
            return
        expected_base = {"ADDED"} if row.category == "ADDED" else {"DELETED"}
        if non_rel != expected_base:
            raise ValueError("unpaired change_types inconsistent with category")
        return

    ko = canonical_label_key(old.number_label)
    kn = canonical_label_key(new.number_label)
    renumbered = ko is not None and kn is not None and ko != kn
    label_one_sided = (ko is None) != (kn is None)
    label_format_only = (ko == kn) and (old.number_label != new.number_label)

    # Validate label_change presence & kind
    if ko == kn:
        if row.label_change is not None:
            raise ValueError("label_change forbidden when canonical labels are equal")
    else:
        if row.label_change is None:
            raise ValueError("label_change required when canonical labels differ")
        expected_kind = "RENUMBERED" if renumbered else ("ADDED" if ko is None else "DELETED")
        if (row.label_change.kind != expected_kind
                or row.label_change.old_canonical != ko
                or row.label_change.new_canonical != kn):
            raise ValueError("label_change metadata inconsistent with canonical labels")
        if row.label_change.old_span is not None:
            if not (0 <= row.label_change.old_span.start < row.label_change.old_span.end <= old.body_offset):
                raise ValueError("label_change.old_span outside old [0, body_offset)")
        if row.label_change.new_span is not None:
            if not (0 <= row.label_change.new_span.start < row.label_change.new_span.end <= new.body_offset):
                raise ValueError("label_change.new_span outside new [0, body_offset)")

    # Validate category <-> change_types rows
    cat = row.category
    if cat == "UNCHANGED":
        if renumbered:
            raise ValueError("UNCHANGED row cannot be renumbered")
        expected = {"LABEL_CHANGED"} if label_one_sided else ({"FORMAT_CHANGED"} if label_format_only else set())
        if non_rel != expected:
            raise ValueError(f"UNCHANGED change_types mismatch: {non_rel} != {expected}")
    elif cat == "RENUMBERED":
        if not renumbered:
            raise ValueError("RENUMBERED category requires differing non-null canonical labels")
        if non_rel != {"RENUMBERED"}:
            raise ValueError(f"RENUMBERED change_types mismatch: {non_rel}")
    elif cat == "MODIFIED":
        body_markers = non_rel & {"CONTENT_MODIFIED", "FORMAT_CHANGED"}
        if len(body_markers) != 1:
            raise ValueError("MODIFIED requires exactly one of CONTENT_MODIFIED or FORMAT_CHANGED")
        if "FORMAT_CHANGED" in body_markers:
            if incomplete:
                raise ValueError("INCOMPLETE_BUDGET forbids body FORMAT_CHANGED")
            guard_present = (set(row.warnings) | set(row.review_reasons)) & CHANGE_GUARD_WARNING_CODES
            if not is_polarity_safe_format_only(old, new, row.word_changes, row.entity_deltas, guard_present):
                raise ValueError("MODIFIED body FORMAT_CHANGED preconditions not satisfied")
        expected_extra = set()
        if renumbered:
            expected_extra.add("RENUMBERED")
        if label_one_sided:
            expected_extra.add("LABEL_CHANGED")
        if non_rel - body_markers != expected_extra:
            raise ValueError(f"MODIFIED extra change_types mismatch: {non_rel - body_markers} != {expected_extra}")
    elif cat == "MOVED":
        expected = {"MOVED"}
        if row.parent_status == "CHANGED":
            expected.add("PARENT_CHANGED")
        if renumbered:
            expected.add("RENUMBERED")
        if label_one_sided:
            expected.add("LABEL_CHANGED")
        elif label_format_only:
            expected.add("FORMAT_CHANGED")
        if non_rel != expected:
            raise ValueError(f"MOVED change_types mismatch: {non_rel} != {expected}")
    elif cat == "MOVED_AND_MODIFIED":
        body_markers = non_rel & {"CONTENT_MODIFIED", "FORMAT_CHANGED"}
        if len(body_markers) != 1:
            raise ValueError("MOVED_AND_MODIFIED requires exactly one of CONTENT_MODIFIED or FORMAT_CHANGED")
        if "FORMAT_CHANGED" in body_markers:
            if incomplete:
                raise ValueError("INCOMPLETE_BUDGET forbids body FORMAT_CHANGED")
            guard_present = (set(row.warnings) | set(row.review_reasons)) & CHANGE_GUARD_WARNING_CODES
            if not is_polarity_safe_format_only(old, new, row.word_changes, row.entity_deltas, guard_present):
                raise ValueError("MOVED_AND_MODIFIED body FORMAT_CHANGED preconditions not satisfied")
        expected_extra = {"MOVED"}
        if row.parent_status == "CHANGED":
            expected_extra.add("PARENT_CHANGED")
        if renumbered:
            expected_extra.add("RENUMBERED")
        if label_one_sided:
            expected_extra.add("LABEL_CHANGED")
        if non_rel - body_markers != expected_extra:
            raise ValueError(f"MOVED_AND_MODIFIED extra change_types mismatch: {non_rel - body_markers} != {expected_extra}")


def validate_pair(row, nodes, parents, paired_parents, *, is_v2=False, row_relations=(), incomplete=False):
    ids = {"old": row.old_node_id, "new": row.new_node_id}
    old, new = (nodes[side].get(key) for side, key in ids.items())
    paired = old is not None and new is not None
    if not paired and any((row.similarity_score, row.alignment_confidence, row.second_best_gap)):
        raise ValueError("unmatched node with match scores")
    if row.alignment_stage == "EXACT_ANCHOR" and (row.similarity_score != 1 or row.alignment_confidence != 1):
        raise ValueError("invalid anchor score")
    if row.node_type not in ("ARTICLE", "CLAUSE") and row.category in ("MOVED", "MOVED_AND_MODIFIED"):
        raise ValueError("block outside move convention")
    uncompared = row.category == "UNCOMPARED"
    if (row.uncompared is not None) != uncompared:
        raise ValueError("uncompared detail requires the UNCOMPARED category")
    if uncompared:
        # One-sided row; the missing endpoint is the side whose OCR page failed.
        if (paired or (old is None) == (new is None)
                or row.uncompared.failed_side != ("old" if old is None else "new")
                or row.alignment_stage != "UNMATCHED"):
            raise ValueError("UNCOMPARED row must be one-sided with the missing side as failed_side")
        if (row.word_changes or row.moved_text or row.relation_ids or row.entity_deltas
                or OCR_PAGE_UNCOMPARED not in row.warnings or OCR_PAGE_UNCOMPARED not in row.review_reasons):
            raise ValueError("UNCOMPARED row must carry OCR_PAGE_UNCOMPARED and no changes")
    elif ((old is None) != (row.category == "ADDED") or (new is None) != (row.category == "DELETED")
            or paired == (row.alignment_stage == "UNMATCHED")):
        raise ValueError("category or stage inconsistent with endpoints")
    # Cross-type match validation (b3-v2, N4-2: parent_status is None when cross_type_match)
    if is_v2:
        actual_cross = paired and old.node_type != new.node_type
        if row.cross_type_match != actual_cross:
            raise ValueError("cross_type_match inconsistent with endpoint node types")
        if row.cross_type_match:
            if row.alignment_stage != "STAGE3_RECOVERY" or row.new_node_type != new.node_type:
                raise ValueError("cross_type_match requires STAGE3_RECOVERY and matching new_node_type")
        elif row.new_node_type is not None and (not paired or row.new_node_type != new.node_type):
            raise ValueError("new_node_type inconsistent with new endpoint")
    elif row.cross_type_match or row.alignment_stage == "STAGE3_RECOVERY":
        raise ValueError("b3-v1 cannot use cross_type_match or STAGE3_RECOVERY")

    status = None
    if paired and row.node_type == "CLAUSE" and not row.cross_type_match:
        if parents.get(old.parent_id) == new.parent_id:
            status = "SAME"
        elif old.parent_id in parents or new.parent_id in paired_parents:
            status = "CHANGED"
        else:
            status = "UNKNOWN"
    if status != row.parent_status or row.parent_changed != {"CHANGED": True, "SAME": False}.get(status):
        raise ValueError("incorrect parent status")
    moving = row.category in ("MOVED", "MOVED_AND_MODIFIED")
    if (status == "CHANGED" and (not moving or "CROSS_ARTICLE_CLAUSE_MOVE" not in row.warnings)
            or status == "UNKNOWN" and (moving or "PARENT_ALIGNMENT_UNKNOWN" not in row.warnings)):
        raise ValueError("invalid parent classification")
    if row.needs_review != bool(row.warnings):
        raise ValueError("inconsistent review status")
    if paired:
        stages = {"ARTICLE": ("STAGE1_ARTICLE",), "CLAUSE": ("STAGE1_INTRA_CLAUSE", "STAGE2_ORPHAN_CLAUSE")}
        allowed_stages = ("EXACT_ANCHOR", *stages.get(row.node_type, ("STAGE1_BLOCK",)))
        if is_v2:
            allowed_stages = (*allowed_stages, "STAGE3_RECOVERY")
        if row.alignment_stage not in allowed_stages:
            raise ValueError("stage does not match node type")
        if row.alignment_stage == "STAGE1_INTRA_CLAUSE" and status != "SAME":
            raise ValueError("local match outside parent")
    seen = set()
    for c in row.alternative_candidates:
        side = c.candidate_side
        other = nodes[side].get(c.node_id)
        ref = side, c.node_id
        if (ref in seen or not other or other.node_type != row.node_type or c.node_id == ids[side]
                or (not paired and ids[side] is not None)):
            raise ValueError("invalid alternative candidate")
        seen.add(ref)
    if paired and bool(row.word_changes) != (row.category in ("MODIFIED", "MOVED_AND_MODIFIED")):
        raise ValueError("word changes inconsistent with category")
    if not is_v2:
        if paired and row.category in ("UNCHANGED", "RENUMBERED"):
            if (old.number_label == new.number_label) != (row.category == "UNCHANGED"):
                raise ValueError("category inconsistent with numbering")
    else:
        _validate_v2_truth_table(row, old, new, row_relations, incomplete)
    for side, node, entities in (("old", old, row.old_entities), ("new", new, row.new_entities)):
        if node is None and entities:
            raise ValueError(f"{side} entities on an unmatched row")
        if node is None:
            continue
        for entity in entities:
            if entity.evidence_scope != "INHERITED":
                if not (entity.char_start < entity.char_end <= len(node.own_text)):
                    raise ValueError("entity span outside own_text")
                if entity.raw_text != node.own_text[entity.char_start:entity.char_end]:
                    raise ValueError("entity raw text does not match own_text")
                if not entity.source_evidence:
                    raise ValueError("direct entity lacks source evidence")
                for evidence in entity.source_evidence:
                    if evidence.clean_start >= evidence.clean_end or evidence.raw_start > evidence.raw_end:
                        raise ValueError("invalid entity source evidence")
                    if not any(segment.page == evidence.page
                               and segment.clean_start <= evidence.clean_start
                               and evidence.clean_end <= segment.clean_end
                               for segment in node.source_segments):
                        raise ValueError("entity source evidence outside source segments")
            elif entity.char_start != 0 or entity.char_end != 0:
                raise ValueError("contextual entity must not claim a child span")
            if entity.evidence_scope == "INHERITED":
                if not entity.context_source_node_id or entity.context_source_node_id != node.parent_id:
                    raise ValueError("inherited entity lacks owning parent context")
        if any(a.entity_id == b.entity_id for i, a in enumerate(entities) for b in entities[i + 1:]):
            raise ValueError("duplicate entity identifier")
    if row.review_priority == "CRITICAL" and not row.needs_review:
        raise ValueError("critical priority requires review")
    if not is_v2:
        if any(td.new_node_id is not None for td in row.table_diffs):
            raise ValueError("b3-v1 response cannot contain TableDiffResult.new_node_id")
        if row.moved_text:
            raise ValueError("b3-v1 response cannot contain moved_text")
    else:
        for td in row.table_diffs:
            if td.new_node_id is not None:
                if old is None:
                    raise ValueError("cross-node table_diff requires old_node_id on owning row")
                if td.new_node_id not in nodes["new"]:
                    raise ValueError("unknown TableDiffResult.new_node_id")
                if td.new_node_id == row.new_node_id:
                    raise ValueError("intra-pair TableDiffResult must omit new_node_id")
            if td.table_status != "REFUSED_IRREGULAR":
                td_new = nodes["new"].get(td.new_node_id) if td.new_node_id is not None else new
                if old is None or td_new is None:
                    raise ValueError("evaluated table_diff requires valid old and new nodes")
                if not (0 <= td.table_index < len(old.table_grids)):
                    raise ValueError("table_diff.table_index out of range on old node")
                target_new_idx = td.table_index if td.new_table_index is None else td.new_table_index
                if not (0 <= target_new_idx < len(td_new.table_grids)):
                    raise ValueError("table_diff new_table_index out of range on target new node")
                og = old.table_grids[td.table_index]
                ng = td_new.table_grids[target_new_idx]
                og_row_spans = {(r.span.start, r.span.end) for r in og.rows}
                ng_row_spans = {(r.span.start, r.span.end) for r in ng.rows}
                for tr in td.rows:
                    if tr.old_row_span is not None:
                        if (tr.old_row_span.start, tr.old_row_span.end) not in og_row_spans:
                            raise ValueError("table_diff old_row_span does not match old table_grid")
                    if tr.new_row_span is not None:
                        if (tr.new_row_span.start, tr.new_row_span.end) not in ng_row_spans:
                            raise ValueError("table_diff new_row_span does not match target new table_grid")
                    for cd in tr.cell_diffs:
                        if cd.old_span is not None and tr.old_row_span is not None:
                            if not (tr.old_row_span.start <= cd.old_span.start <= cd.old_span.end <= tr.old_row_span.end):
                                raise ValueError("table_diff cell old_span outside old_row_span")
                        if cd.new_span is not None and tr.new_row_span is not None:
                            if not (tr.new_row_span.start <= cd.new_span.start <= cd.new_span.end <= tr.new_row_span.end):
                                raise ValueError("table_diff cell new_span outside new_row_span")
            if not incomplete and COLUMN_ALIGNMENT_AMBIGUOUS in td.warnings:
                if COLUMN_ALIGNMENT_AMBIGUOUS not in row.warnings or COLUMN_ALIGNMENT_AMBIGUOUS not in row.review_reasons:
                    raise ValueError("COLUMN_ALIGNMENT_AMBIGUOUS must propagate to owning alignment warnings and review_reasons")
        for mt in row.moved_text:
            if mt.from_node_id not in nodes["old"] or mt.to_node_id not in nodes["new"]:
                raise ValueError("moved_text references unknown node_id")
            if mt.from_start is not None:
                source = nodes["old"][mt.from_node_id].own_text
                destination = nodes["new"][mt.to_node_id].own_text
                if mt.from_end > len(source):
                    raise ValueError("moved_text from_start/from_end outside source own_text")
                if mt.to_end > len(destination):
                    raise ValueError("moved_text to_start/to_end outside destination own_text")
                moved = normalize_moved_text(source[mt.from_start:mt.from_end])
                if not moved or moved != normalize_moved_text(destination[mt.to_start:mt.to_end]):
                    raise ValueError("moved_text spans must select equal normalized text")
            is_src = row.old_node_id == mt.from_node_id and row.category == "DELETED"
            is_dst = row.new_node_id == mt.to_node_id and row.category in ("ADDED", "MODIFIED", "MOVED_AND_MODIFIED")
            if not (is_src or is_dst):
                raise ValueError("moved_text inconsistent with owning alignment row")
        if row.moved_text and not incomplete:
            if TEXT_MOVED_ELSEWHERE not in row.warnings or TEXT_MOVED_ELSEWHERE not in row.review_reasons:
                raise ValueError("TEXT_MOVED_ELSEWHERE must propagate to moved_text alignment warnings and review_reasons")
    if not uncompared:
        validate_edits(old, new, row.word_changes)


def _validate_relations(relations: list[NodeRelation], alignments: list[AlignedPair], nodes: dict[str, dict[str, CompactNode]]):
    """Enforce all 8 SDM-1 relation invariants from SHARED-DATA-MODEL Rev 4 §1.2."""
    rel_by_id: dict[str, NodeRelation] = {}
    restructure_claimed: set[tuple[str, str]] = set()
    para_move_spans: dict[tuple[str, str], list[tuple[int, int]]] = {}
    member_to_rel_ids: dict[tuple[str, str], set[str]] = {}

    for rel in relations:
        # 1. Unique relation_id
        if rel.relation_id in rel_by_id:
            raise ValueError(f"duplicate relation_id: {rel.relation_id}")
        rel_by_id[rel.relation_id] = rel

        # 8. Review & warning consistency on relation
        if rel.needs_review != bool(rel.warnings):
            raise ValueError("inconsistent relation review status")
        if rel.review_priority == "CRITICAL" and not rel.needs_review:
            raise ValueError("critical relation requires review")

        # Validate member node existence, spans, and uniqueness (Invariant 3)
        seen_member_span: set[tuple[str, str, tuple[int, int] | None]] = set()
        seen_member_node: set[tuple[str, str]] = set()
        role_counts: dict[tuple[str, str], int] = {}
        for m in rel.members:
            node = nodes[m.side].get(m.node_id)
            if node is None:
                raise ValueError(f"unknown relation member node: {m.side}:{m.node_id}")
            sp_key = (m.span.start, m.span.end) if m.span is not None else None
            if m.span is not None:
                if not (0 <= m.span.start < m.span.end <= len(node.own_text)):
                    raise ValueError("relation member span outside own_text")
            full_key = (m.side, m.node_id, sp_key)
            if full_key in seen_member_span:
                raise ValueError("duplicate (side, node_id, span) in relation.members")
            seen_member_span.add(full_key)
            node_key = (m.side, m.node_id)
            if rel.relation_type in ("ONE_TO_MANY_SPLIT", "MANY_TO_ONE_MERGE", "MANY_TO_MANY_RESTRUCTURE", "CROSS_TYPE_MATCH"):
                if node_key in seen_member_node:
                    raise ValueError("duplicate (side, node_id) in restructuring/cross-type relation")
            seen_member_node.add(node_key)
            role_counts[(m.side, m.role)] = role_counts.get((m.side, m.role), 0) + 1
            member_to_rel_ids.setdefault(node_key, set()).add(rel.relation_id)

        # 2. Per-type member role cardinalities
        rt = rel.relation_type
        if rt == "ONE_TO_MANY_SPLIT":
            if set(role_counts) != {("old", "SOURCE"), ("new", "PART")} or role_counts[("old", "SOURCE")] != 1 or not (2 <= role_counts[("new", "PART")] <= 4):
                raise ValueError("invalid ONE_TO_MANY_SPLIT member roles/cardinalities")
        elif rt == "MANY_TO_ONE_MERGE":
            if set(role_counts) != {("old", "PART"), ("new", "TARGET")} or not (2 <= role_counts[("old", "PART")] <= 4) or role_counts[("new", "TARGET")] != 1:
                raise ValueError("invalid MANY_TO_ONE_MERGE member roles/cardinalities")
        elif rt == "MANY_TO_MANY_RESTRUCTURE":
            if set(role_counts) != {("old", "PART"), ("new", "PART")} or not (2 <= role_counts[("old", "PART")] <= 4) or not (2 <= role_counts[("new", "PART")] <= 4):
                raise ValueError("invalid MANY_TO_MANY_RESTRUCTURE member roles/cardinalities")
        elif rt == "CROSS_TYPE_MATCH":
            if set(role_counts) != {("old", "PRIMARY"), ("new", "PRIMARY")} or role_counts[("old", "PRIMARY")] != 1 or role_counts[("new", "PRIMARY")] != 1:
                raise ValueError("invalid CROSS_TYPE_MATCH member roles/cardinalities")
            old_m = next(m for m in rel.members if m.side == "old")
            new_m = next(m for m in rel.members if m.side == "new")
            if nodes["old"][old_m.node_id].node_type == nodes["new"][new_m.node_id].node_type:
                raise ValueError("CROSS_TYPE_MATCH requires distinct endpoint node types")
        elif rt == "PARAGRAPH_MOVE":
            if set(role_counts) != {("old", "PARAGRAPH_UNIT"), ("new", "PARAGRAPH_UNIT")} or role_counts[("old", "PARAGRAPH_UNIT")] != 1 or role_counts[("new", "PARAGRAPH_UNIT")] != 1:
                raise ValueError("invalid PARAGRAPH_MOVE member roles/cardinalities")
            if any(m.span is None for m in rel.members):
                raise ValueError("PARAGRAPH_MOVE members require non-null spans")
        elif rt == "TABLE_ROW_MOVE":
            if set(role_counts) != {("old", "PRIMARY"), ("new", "PRIMARY")} or role_counts[("old", "PRIMARY")] != 1 or role_counts[("new", "PRIMARY")] != 1:
                raise ValueError("invalid TABLE_ROW_MOVE member roles/cardinalities")
            if any(m.span is None for m in rel.members):
                raise ValueError("TABLE_ROW_MOVE members require non-null spans")

        # 7. Span-claim exclusivity
        if rt in _RESTRUCTURE_RELATION_MARKER:
            for m in rel.members:
                nk = (m.side, m.node_id)
                if nk in restructure_claimed:
                    raise ValueError("node claimed by multiple restructuring relations")
                restructure_claimed.add(nk)
        elif rt == "PARAGRAPH_MOVE":
            for m in rel.members:
                nk = (m.side, m.node_id)
                s, e = m.span.start, m.span.end
                existing = para_move_spans.setdefault(nk, [])
                if any(s < pe and ps < e for ps, pe in existing):
                    raise ValueError("overlapping PARAGRAPH_MOVE member spans on same node")
                existing.append((s, e))

        # 4. Evidence subset of members & 5. Symmetric paired_with_index
        ev_list = rel.evidence
        for k, ev in enumerate(ev_list):
            matching_members = [m for m in rel.members if m.side == ev.side and m.node_id == ev.node_id]
            if not matching_members:
                raise ValueError("evidence references non-member node")
            node = nodes[ev.side][ev.node_id]
            if ev.span is not None:
                if ev.kind == "CONTENT_ANCHOR":
                    if not (0 <= ev.span.start <= ev.span.end <= len(node.own_text)):
                        raise ValueError("evidence span outside own_text")
                elif ev.kind == "TABLE_CELL_CHANGE":
                    if not (0 <= ev.span.start <= ev.span.end <= len(node.own_text)):
                        raise ValueError("evidence span outside own_text")
                    cell_span = None
                    if ev.cell_ref is not None:
                        grids = node.table_grids or []
                        if not (0 <= ev.cell_ref.table_index < len(grids)):
                            raise ValueError("TABLE_CELL_CHANGE cell_ref.table_index out of range")
                        grid = grids[ev.cell_ref.table_index]
                        row_grid = next((r for r in grid.rows if r.row_index == ev.cell_ref.row_index), None)
                        if row_grid is None:
                            raise ValueError("TABLE_CELL_CHANGE cell_ref.row_index out of range")
                        cell_obj = next((c for c in row_grid.cells if c.col_index == ev.cell_ref.col_index), None)
                        if cell_obj is None:
                            raise ValueError("TABLE_CELL_CHANGE cell_ref.col_index out of range")
                        cell_span = cell_obj.span
                    if ev.span.start == ev.span.end:
                        # M2-B3 / SDM-1 inv 4 & N-SDM-1: zero-width TABLE_CELL_CHANGE allowed ONLY
                        # when cell_ref resolves to a validated empty cell in node.table_grids.
                        if cell_span is None:
                            raise ValueError("zero-width TABLE_CELL_CHANGE requires valid cell_ref to an empty cell")
                        if not (cell_span.start <= ev.span.start <= cell_span.end):
                            raise ValueError("zero-width TABLE_CELL_CHANGE span outside referenced cell")
                        if cell_span.start != cell_span.end and node.own_text[cell_span.start:cell_span.end].strip():
                            raise ValueError("zero-width TABLE_CELL_CHANGE span forbidden for non-empty table cell")
                else:
                    if not (0 <= ev.span.start < ev.span.end <= len(node.own_text)):
                        raise ValueError("non-anchor evidence span must have start < end <= len(own_text)")
                if not any(
                    m.span is None or (m.span.start <= ev.span.start and ev.span.end <= m.span.end)
                    for m in matching_members
                ):
                    raise ValueError("evidence span outside member span")
            if ev.paired_with_index is not None:
                j = ev.paired_with_index
                if not (0 <= j < len(ev_list)) or j == k:
                    raise ValueError("invalid evidence paired_with_index")
                partner = ev_list[j]
                if partner.paired_with_index != k or partner.side == ev.side:
                    raise ValueError("asymmetric or same-side evidence paired_with_index")

    # 6. Bidirectional row links
    for row in alignments:
        if len(row.relation_ids) != len(set(row.relation_ids)):
            raise ValueError("duplicate relation_id in row.relation_ids")
        expected_ids: set[str] = set()
        if row.old_node_id is not None:
            expected_ids |= member_to_rel_ids.get(("old", row.old_node_id), set())
        if row.new_node_id is not None:
            expected_ids |= member_to_rel_ids.get(("new", row.new_node_id), set())
        if set(row.relation_ids) != expected_ids:
            raise ValueError("row.relation_ids inconsistent with result.relations members")

    return rel_by_id


class SemanticStageError(CompactModel):
    error_code: Literal["ALIGNMENT_BUDGET_EXCEEDED", "RESULT_TOO_LARGE"]
    detail: str = Field(min_length=1)


class SemanticStage(CompactModel):
    status: Literal["COMPLETE", "INCOMPLETE_BUDGET"] = "COMPLETE"
    error: SemanticStageError | None = None

    @model_validator(mode="after")
    def check_error(self):
        if (self.status == "COMPLETE") != (self.error is None):
            raise ValueError("semantic stage status and error disagree")
        return self


class OcrReviewItem(CompactModel):
    row: int = Field(ge=0)
    change: int = Field(ge=0)
    reason: Literal["ocr_variant", "ocr_low_confidence", "ocr_source"]


class StructuredComparisonResponse(CompactModel):
    old_document: CompactDocument
    new_document: CompactDocument
    alignments: list[AlignedPair]
    config: AlignmentConfig
    warnings: list[str]
    needs_review: bool
    b3_schema_version: str = "b3-v1"
    entity_rules_version: str = "b3-rules-v1"
    priority_rules_version: str = "b3-priority-v2"
    semantic_stage: SemanticStage = Field(default_factory=SemanticStage)
    # Additive b3-v2 optional fields
    relations: list[NodeRelation] = Field(default_factory=list)
    routing_metadata: RoutingMetadata | None = None
    scope_notice: Annotated[str, Field(min_length=1)] | None = None
    ocr_review: list[OcrReviewItem] = Field(default_factory=list)

    @model_validator(mode="after")
    def check_references(self):
        is_v2 = self.b3_schema_version == "b3-v2"
        if not is_v2 and (self.relations or self.routing_metadata is not None):
            raise ValueError("b3-v1 response cannot contain relations or routing_metadata")
        nodes, seen = {}, {"old": set(), "new": set()}
        for side, doc in (("old", self.old_document), ("new", self.new_document)):
            if doc.side != side:
                raise ValueError("incorrect document side")
            nodes[side] = {n.node_id: n for n in doc.nodes}
        parents = {r.old_node_id: r.new_node_id for r in self.alignments
                   if r.node_type == "ARTICLE" and not r.cross_type_match
                   and r.old_node_id is not None and r.new_node_id is not None}
        paired = set(parents.values())
        incomplete = self.semantic_stage.status != "COMPLETE"
        rel_by_id = _validate_relations(self.relations, self.alignments, nodes) if is_v2 else {}
        for row in self.alignments:
            if incomplete:
                if (row.review_priority != "UNASSESSED" or row.old_entities or row.new_entities or
                        row.entity_deltas or row.semantic_signals or not row.needs_review or
                        "SEMANTIC_ANALYSIS_INCOMPLETE" not in row.warnings or
                        "SEMANTIC_ANALYSIS_INCOMPLETE" not in row.review_reasons):
                    raise ValueError("incomplete semantics must be explicitly unassessed")
            elif row.review_priority == "UNASSESSED" or "SEMANTIC_ANALYSIS_INCOMPLETE" in row.warnings:
                raise ValueError("completed semantics cannot contain unassessed rows")
            for side, key in (("old", row.old_node_id), ("new", row.new_node_id)):
                if key is not None:
                    expected_type = row.new_node_type if (side == "new" and row.cross_type_match) else row.node_type
                    if key in seen[side] or key not in nodes[side] or nodes[side][key].node_type != expected_type:
                        raise ValueError("invalid or reused node reference")
                    seen[side].add(key)
            row_rels = [rel_by_id[rid] for rid in row.relation_ids] if is_v2 else []
            validate_pair(row, nodes, parents, paired, is_v2=is_v2, row_relations=row_rels, incomplete=incomplete)
        if any(seen[s] != nodes[s].keys() for s in nodes):
            raise ValueError("missing alignment record")
        if is_v2:
            moved_from: set[tuple[str, str, float, int | None, int | None, int | None, int | None]] = set()
            moved_to: set[tuple[str, str, float, int | None, int | None, int | None, int | None]] = set()
            for row in self.alignments:
                for mt in row.moved_text:
                    key = (
                        mt.from_node_id,
                        mt.to_node_id,
                        mt.similarity,
                        mt.from_start,
                        mt.from_end,
                        mt.to_start,
                        mt.to_end,
                    )
                    if row.old_node_id == mt.from_node_id and row.category == "DELETED":
                        moved_from.add(key)
                    if row.new_node_id == mt.to_node_id and row.category in ("ADDED", "MODIFIED", "MOVED_AND_MODIFIED"):
                        moved_to.add(key)
            if moved_from != moved_to:
                raise ValueError("asymmetric moved_text links across alignments")
        expected = set(self.old_document.warnings + self.new_document.warnings)
        expected.update(w for row in self.alignments for w in row.warnings)
        expected.update(w for rel in self.relations for w in rel.warnings)
        if incomplete:
            expected.add("SEMANTIC_ANALYSIS_INCOMPLETE")
        # Sided OCR page lists of the documents are combined into one top-level code per kind.
        sided_ocr = {w for w in expected if _OCR_SIDED_RE.match(w)}
        expected -= sided_ocr
        expected.update(_combined_ocr_warnings(self.old_document, self.new_document))
        _validate_ocr_rows(self)
        img_page_warnings = [w for w in self.warnings if w.startswith("DIGITAL_IMAGE_PAGES")]
        if len(img_page_warnings) > 1:
            raise ValueError("duplicate DIGITAL_IMAGE_PAGES warning")
        if img_page_warnings:
            _validate_digital_image_pages_warning(
                img_page_warnings[0], self.old_document, self.new_document,
            )
            expected.add(img_page_warnings[0])
        if self.warnings != sorted(expected) or self.needs_review != bool(
                expected or self.old_document.needs_review or self.new_document.needs_review):
            raise ValueError("inconsistent result warnings")
        return self


# ── Wire-Exact Compact Serializer (SDM-2, N-SDM-1) ────────────────────────

_OMIT_IF_NULL_OR_EMPTY_V2_KEYS = frozenset({
    "cross_checked",
    "old_anchor",
    "new_anchor",
    "label_change",
    "number_span",
    "label_span",
    "heading_span",
    "body_span",
    "layout_bbox",
    "layout_boxes",
    "page_dimensions",
    "ocr_pages",
    "ocr_review",
    "ocr_text",
    "second_reading",
    "cell_boxes",
    "ocr_cells",
    "ocr_geometry",
    "message",
    "paragraph_boundaries",
    "table_grids",
    "continuation_spans",
    "panel_spans",
    "new_table_index",
    "old_continuation_spans",
    "new_continuation_spans",
    "relation_ids",
    "relations",
    "table_diffs",
    "moved_text",
    "from_start",
    "from_end",
    "to_start",
    "to_end",
    "routing_metadata",
    "new_node_type",
    "evidence_basis",
    "scope_notice",
    "uncompared",
})


def _strip_default_v2_optionals(obj):
    if isinstance(obj, list):
        return [_strip_default_v2_optionals(item) for item in obj]
    if isinstance(obj, dict):
        cleaned = {}
        for k, v in obj.items():
            if k == "cross_type_match" and v is False:
                continue
            if k == "new_node_id" and v is None and "table_status" in obj:
                continue
            if k in _OMIT_IF_NULL_OR_EMPTY_V2_KEYS and (v is None or v == []):
                continue
            cleaned[k] = _strip_default_v2_optionals(v)
        return cleaned
    return obj


def serialize_structured_response(payload: StructuredComparisonResponse | dict) -> bytes:
    """Validate and encode a StructuredComparisonResponse identically for check_compact_size and FastAPI."""
    model = (
        payload
        if isinstance(payload, StructuredComparisonResponse)
        else StructuredComparisonResponse.model_validate(payload)
    )
    data = _strip_default_v2_optionals(model.model_dump(mode="json"))
    return json.dumps(data, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
