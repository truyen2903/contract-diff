"""Pure-Python dual-session scan/digital comparison builder, P3c table seam, and warning propagation (P5b)."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import time
from typing import Any

from app.core import config, jobs
from app.core.scan_ocr_config import parse_strict_json_bytes
from app.core.scan_ocr_handoff import EXCLUDED, INCLUDED, UNSELECTED, parse_scan_side
from app.core.worker import PDFExtractionTimeoutError
from app.engines.alignment_budget import AlignmentBudgetError, AlignmentResultTooLargeError, StructureTooLargeError
from app.engines.compact_alignment import build_result
from app.engines.review_priority import max_priority
from app.extractors import ocr_bridge
from app.extractors.layout_cleaner import CombiningMarkRunError, REVIEW_PAGE_WARNINGS, check_combining_mark_runs
from app.extractors.pdf_extractor import InvalidPDFError, PDFPageLimitError, PDFResourceLimitError, TextTooLongError, extract_pdf_lines
from app.parsers.contract_parser import TABLE_PARSE_BUDGET_WARNING, parse_contract_pages
from app.schemas.scan_ocr import PageRange, Recognition, Review, ScanSelection, TableHint, Warning
from app.services.scan_ocr_review import (
    EDIT_EXCERPT_LIMIT,
    EDIT_EXCERPT_SIDE_MAX_BYTES,
    EDIT_EXCERPT_TEXT_LIMIT,
    REVIEW_BYTES,
    build_edit_excerpts,
    build_provenance_runs,
)
from app.services.scan_ocr_storage import FileIdentity

RECOGNITION_BYTES = 1024 * 1024
_LOW_QUALITY_TRIGGERS = frozenset({"LOW_CONFIDENCE", "DPI_CLAMPED_BY_PIXEL_CAP", "EMPTY_RESULT"})
_NON_NODE_PAGE_WARNINGS = frozenset({"OCR_PAGES_EXCLUDED", "DIGITAL_IMAGE_PAGES"})
_SPAN_SCOPED_PAGE_WARNINGS = frozenset({
    "OCR_CONTENT_UNVERIFIED",
    "OCR_USER_EDITED",
    "OCR_CRITICAL_TOKEN_UNVERIFIED",
})
_PROPAGATED_NODE_WARNINGS = frozenset({
    "OCR_CONTENT_UNVERIFIED",
    "OCR_CRITICAL_TOKEN_UNVERIFIED",
    "OCR_USER_EDITED",
    "OCR_LINES_EXCLUDED",
    "OCR_LOW_QUALITY_PAGE",
    "LOW_CONFIDENCE",
    "OCR_UNRECOGNIZED_INK",
    "OCR_VERIFICATION_INCOMPLETE",
    "OCR_READINGS_DISAGREE",
    "OCR_WARNING_DETAILS_TRUNCATED",
    "OCR_PAGE_TIMEOUT_DEGRADED",
    "OCR_PASS_TIMEOUT_DEGRADED",
    "OCR_IMAGE_DECODE_CAP_DEGRADED",
    "OCR_RENDER_FAILED_DEGRADED",
    "OCR_FAILED",
    "OCR_INCOMPLETE",
    "DPI_CLAMPED_BY_PIXEL_CAP",
    "VERIFICATION_BUDGET_REACHED",
    "OCR_SCOPE_GAP_CONTINUATION",
    "OCR_SCOPE_PARENT_UNAVAILABLE",
    "OCR_TABLE_PAGE_BOUNDARY",
    "TABLE_REQUIRES_MANUAL_REVIEW",
    "TABLE_GRID_TOO_LARGE",
})


class CompareJobError(Exception):
    """Typed compare error serialized back to the parent without exposing input or paths."""

    def __init__(self, status_code: int, error_code: str, side: str | None = None) -> None:
        self.status_code = status_code
        self.error_code = error_code
        self.side = side
        super().__init__(error_code)


@dataclass
class _LoadedScanPage:
    page: int
    review: Review
    recognition: Recognition | None
    failed_codes: list[str]
    warning_codes: list[str]
    edited_line_count: int
    edits: list[dict[str, Any]]
    tables: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class _PreparedSide:
    side: str
    kind: str
    physical_page_count: int
    revision: str
    selection: dict[str, Any]
    range: dict[str, int]
    tree: dict[str, Any]
    dimensions: list[dict[str, Any]]
    digital_image_pages: list[int]
    edits_truncated: bool = False
    scan_pages: dict[int, _LoadedScanPage] = field(default_factory=dict)
    digital_raw_pages: dict[int, str] = field(default_factory=dict)
    side_warnings: set[str] = field(default_factory=set)

    @property
    def is_partial(self) -> bool:
        if self.range["first_page"] > 1 or self.range["last_page"] < self.physical_page_count:
            return True
        if self.kind == "SCAN":
            return any(p.review.disposition == "EXCLUDED" for p in self.scan_pages.values())
        return False


def _validate_filename(name: Any) -> str:
    if type(name) is not str or not name or "/" in name or "\\" in name or name in (".", ".."):
        raise CompareJobError(500, "PROCESSING_FAILED")
    return name


def _identity_from_seq(raw: Any) -> FileIdentity:
    if not isinstance(raw, list) or len(raw) != 5 or any(type(v) is not int for v in raw):
        raise CompareJobError(500, "PROCESSING_FAILED")
    return FileIdentity(*raw)


def _read_immutable_bytes(session_dir: str, ref: Any, max_bytes: int) -> bytes:
    from app.core.scan_ocr_jobs import _open_immutable_source

    if not isinstance(ref, list) or len(ref) != 6:
        raise CompareJobError(500, "PROCESSING_FAILED")
    name = _validate_filename(ref[0])
    ident = _identity_from_seq(ref[1:])
    path = Path(session_dir) / name
    with _open_immutable_source(path, ident) as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) != ident.size or not 0 < len(raw) <= max_bytes:
        raise CompareJobError(500, "PROCESSING_FAILED")
    # Enforce strict JSON rules (no duplicate keys, no NaN/Inf) before model validation.
    parse_strict_json_bytes(raw)
    return raw


def _spans_overlap(a_start: int, a_end: int, b_start: int, b_end: int) -> bool:
    return a_start < b_end and b_start < a_end


def _line_spans_with_text(text: str) -> list[tuple[str, int, int]]:
    if text == "":
        return []
    out: list[tuple[str, int, int]] = []
    start = 0
    for part in text.split("\n"):
        end = start + len(part)
        out.append((part, start, end))
        start = end + 1
    return out


def _map_own_span_to_page_raw_spans(node: dict[str, Any], page_num: int, own_start: int, own_end: int) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []
    for seg in node.get("source_segments", ()):
        if int(seg["page"]) != page_num:
            continue
        ov_start = max(own_start, int(seg["own_start"]))
        ov_end = min(own_end, int(seg["own_end"]))
        if ov_start >= ov_end:
            continue
        if seg.get("raw_exact"):
            r_start = int(seg["raw_start"]) + (ov_start - int(seg["own_start"]))
            r_end = int(seg["raw_start"]) + (ov_end - int(seg["own_start"]))
        else:
            r_start, r_end = int(seg["raw_start"]), int(seg["raw_end"])
        if r_start < r_end:
            spans.append((r_start, r_end))
    return spans


def _collect_page_grids(nodes: list[dict[str, Any]], page_num: int) -> list[dict[str, Any]]:
    grids: list[dict[str, Any]] = []
    for node in nodes:
        node_pages = {int(seg["page"]) for seg in node.get("source_segments", ())}
        if page_num not in node_pages:
            continue
        for table_idx, grid in enumerate(node.get("table_grids", ())):
            g_span = grid["span"]
            raw_spans = _map_own_span_to_page_raw_spans(node, page_num, int(g_span["start"]), int(g_span["end"]))
            if not raw_spans:
                continue
            grids.append({
                "node_id": node["node_id"],
                "table_index": table_idx,
                "row_count": len(grid["rows"]),
                "col_count": int(grid["col_count"]),
                "raw_spans": raw_spans,
                "raw_start": min(s for s, _ in raw_spans),
                "raw_end": max(e for _, e in raw_spans),
                "node_warnings": list(node.get("warnings", ())),
            })
    return grids


# === P3c Table-Hint Adapter Seam (SPEC-v2 §4.5) ===


def evaluate_scan_page_tables(
    page_data: _LoadedScanPage,
    nodes: list[dict[str, Any]],
    *,
    parser_budget_skipped: bool,
) -> tuple[list[dict[str, Any]], set[str], set[tuple[str, int]], bool]:
    """Map P3c TableHint records and parsed scan grids onto ComparedTable entries per SPEC-v2 §4.5.

    Returns (compared_tables, unassessed_node_ids, unassessed_grid_keys, page_has_unassessed).
    When P3c is not yet merged (``recognition.tables == []``), this still surfaces parsed
    user/scan TAB/PIPE grids and parser-flagged irregular/budget-refused regions cleanly.
    """
    page_num = page_data.page
    review = page_data.review
    recognition = page_data.recognition
    if review.disposition == "EXCLUDED":
        return [], set(), set(), False

    page_grids = _collect_page_grids(nodes, page_num)
    page_nodes = [
        node for node in nodes
        if any(int(seg["page"]) == page_num for seg in node.get("source_segments", ()))
    ]

    compared: list[dict[str, Any]] = []
    unassessed_nodes: set[str] = set()
    unassessed_grids: set[tuple[str, int]] = set()
    page_unassessed = False
    claimed_grids: set[tuple[str, int]] = set()
    unassessed_raw_regions: list[tuple[int, int]] = []

    hints: list[TableHint] = list(recognition.tables) if recognition is not None else []
    if hints and recognition is not None:
        excluded_set = set(review.excluded_line_ids)
        filtered_lines = [ln for ln in recognition.lines if ln.line_id not in excluded_set]
        filtered_idx_by_id = {ln.line_id: idx for idx, ln in enumerate(filtered_lines)}
        review_lines = _line_spans_with_text(review.text)
        if recognition.status in ("FAILED", "CANCELLED"):
            anchors: list[tuple[int, int]] = []
        else:
            _, _, anchors = build_provenance_runs(review.text, recognition, review.excluded_line_ids)
        anchor_by_base = dict(anchors)

        def _window_for_hint(hint: TableHint) -> tuple[list[tuple[int, int]], bool]:
            """Map hint.line_ids via safe anchors or a uniquely bounded single edit window."""
            base_indices = [filtered_idx_by_id[lid] for lid in hint.line_ids if lid in filtered_idx_by_id]
            if not base_indices:
                return [], False
            first_b, last_b = min(base_indices), max(base_indices)
            # If every hint line is directly anchored consecutively in order, return exact anchored line spans.
            if len(base_indices) == len(hint.line_ids) and all(b in anchor_by_base for b in base_indices):
                rev_indices = [anchor_by_base[b] for b in base_indices]
                if rev_indices == list(range(rev_indices[0], rev_indices[0] + len(rev_indices))):
                    spans = [(review_lines[r][1], review_lines[r][2]) for r in rev_indices if review_lines[r][1] < review_lines[r][2]]
                    return spans, len(spans) == len(rev_indices)
            # Otherwise require surrounding safe anchors (or page edges) to uniquely bound one window.
            prev_anchors = [(b, r) for b, r in anchors if b < first_b]
            next_anchors = [(b, r) for b, r in anchors if b > last_b]
            win_start_idx = (prev_anchors[-1][1] + 1) if prev_anchors else 0
            win_end_idx = next_anchors[0][1] if next_anchors else len(review_lines)
            if win_start_idx >= win_end_idx or win_end_idx > len(review_lines):
                return [], False
            spans = [
                (review_lines[r][1], review_lines[r][2])
                for r in range(win_start_idx, win_end_idx)
                if review_lines[r][1] < review_lines[r][2]
            ]
            # Uniquely bounded only when the base interval contains no extra non-hint lines outside the hint
            # and no empty non-table lines were injected into the review window.
            base_lo = (prev_anchors[-1][0] + 1) if prev_anchors else 0
            base_hi = next_anchors[0][0] if next_anchors else len(filtered_lines)
            unique_bound = (
                base_lo == first_b
                and base_hi == last_b + 1
                and len(spans) == (win_end_idx - win_start_idx)
            )
            return spans, unique_bound

        def _overlapping_nodes_and_grids(raw_spans: list[tuple[int, int]]) -> tuple[list[str], list[dict[str, Any]]]:
            if not raw_spans:
                return [], []
            r_lo = min(s for s, _ in raw_spans)
            r_hi = max(e for _, e in raw_spans)
            hit_nodes: list[str] = []
            for node in page_nodes:
                if any(
                    int(seg["page"]) == page_num and _spans_overlap(int(seg["raw_start"]), int(seg["raw_end"]), r_lo, r_hi)
                    for seg in node.get("source_segments", ())
                ):
                    hit_nodes.append(node["node_id"])
            hit_grids = [
                g for g in page_grids
                if _spans_overlap(g["raw_start"], g["raw_end"], r_lo, r_hi)
            ]
            return hit_nodes, hit_grids

        for hint in hints:
            mapped_spans, uniquely_bounded = _window_for_hint(hint)
            hit_nodes, hit_grids = _overlapping_nodes_and_grids(mapped_spans)
            expected_rows = len(hint.rows)
            expected_cols = len(hint.rows[0]) if expected_rows else 0
            rectangular = (
                expected_rows >= 2
                and expected_cols >= 2
                and all(len(row) == expected_cols for row in hint.rows)
                and len(hint.line_ids) == expected_rows
            )
            excluded_hit = any(lid in excluded_set for lid in hint.line_ids)

            matched_grid: dict[str, Any] | None = None
            if (
                hint.assessment == "CANDIDATE"
                and rectangular
                and not excluded_hit
                and not parser_budget_skipped
                and uniquely_bounded
                and len(mapped_spans) == expected_rows
                and len(hit_grids) == 1
            ):
                candidate = hit_grids[0]
                key = (candidate["node_id"], candidate["table_index"])
                map_lo = min(s for s, _ in mapped_spans)
                map_hi = max(e for _, e in mapped_spans)
                if (
                    key not in claimed_grids
                    and candidate["row_count"] == expected_rows
                    and candidate["col_count"] == expected_cols
                    and candidate["raw_start"] == map_lo
                    and candidate["raw_end"] == map_hi
                    and "TABLE_GRID_TOO_LARGE" not in candidate["node_warnings"]
                    and "TABLE_REQUIRES_MANUAL_REVIEW" not in candidate["node_warnings"]
                ):
                    matched_grid = candidate

            if matched_grid is not None:
                key = (matched_grid["node_id"], matched_grid["table_index"])
                claimed_grids.add(key)
                t_warns = sorted(
                    w for w in matched_grid["node_warnings"]
                    if w in ("OCR_TABLE_PAGE_BOUNDARY", "TABLE_REQUIRES_MANUAL_REVIEW", "TABLE_GRID_TOO_LARGE")
                )
                compared.append({
                    "table_id": hint.table_id,
                    "assessment": "STRUCTURED",
                    "row_count": matched_grid["row_count"],
                    "column_count": matched_grid["col_count"],
                    "warning_codes": t_warns,
                    "transcript_spans": [[s, e] for s, e in matched_grid["raw_spans"]],
                    "node_id": matched_grid["node_id"],
                    "table_index": matched_grid["table_index"],
                })
            else:
                page_unassessed = True
                if mapped_spans:
                    unassessed_raw_regions.append((min(s for s, _ in mapped_spans), max(e for _, e in mapped_spans)))
                for nid in hit_nodes:
                    unassessed_nodes.add(nid)
                for g in hit_grids:
                    unassessed_grids.add((g["node_id"], g["table_index"]))
                    unassessed_nodes.add(g["node_id"])
                compared.append({
                    "table_id": hint.table_id,
                    "assessment": "UNASSESSED",
                    "row_count": None,
                    "column_count": None,
                    "warning_codes": ["TABLE_REQUIRES_MANUAL_REVIEW"],
                    "transcript_spans": [[s, e] for s, e in mapped_spans],
                    "node_id": hit_nodes[0] if len(hit_nodes) == 1 else None,
                    "table_index": None,
                })

    # Surface parsed scan grids not already claimed by a TableHint (including user-supplied TAB/PIPE tables).
    extra_idx = 0
    for grid in page_grids:
        key = (grid["node_id"], grid["table_index"])
        if key in claimed_grids or key in unassessed_grids:
            continue
        if any(_spans_overlap(grid["raw_start"], grid["raw_end"], lo, hi) for lo, hi in unassessed_raw_regions):
            # User-supplied boundaries cannot hide an unresolved original hint.
            unassessed_grids.add(key)
            unassessed_nodes.add(grid["node_id"])
            continue
        extra_idx += 1
        flagged = bool({"TABLE_GRID_TOO_LARGE", "TABLE_REQUIRES_MANUAL_REVIEW"} & set(grid["node_warnings"]))
        if flagged:
            page_unassessed = True
            unassessed_grids.add(key)
            unassessed_nodes.add(grid["node_id"])
            compared.append({
                "table_id": f"p{page_num}_grid_{extra_idx}",
                "assessment": "UNASSESSED",
                "row_count": None,
                "column_count": None,
                "warning_codes": sorted(
                    {"TABLE_REQUIRES_MANUAL_REVIEW"}
                    | ({"TABLE_GRID_TOO_LARGE"} if "TABLE_GRID_TOO_LARGE" in grid["node_warnings"] else set())
                ),
                "transcript_spans": [[s, e] for s, e in grid["raw_spans"]],
                "node_id": grid["node_id"],
                "table_index": None,
            })
        else:
            t_warns = sorted(
                w for w in grid["node_warnings"] if w in ("OCR_TABLE_PAGE_BOUNDARY",)
            )
            compared.append({
                "table_id": f"p{page_num}_grid_{extra_idx}",
                "assessment": "STRUCTURED",
                "row_count": grid["row_count"],
                "column_count": grid["col_count"],
                "warning_codes": t_warns,
                "transcript_spans": [[s, e] for s, e in grid["raw_spans"]],
                "node_id": grid["node_id"],
                "table_index": grid["table_index"],
            })

    # If parser flagged TABLE_GRID_TOO_LARGE / TABLE_REQUIRES_MANUAL_REVIEW on a node with no grids/hints on this page.
    for node in page_nodes:
        if node["node_id"] in unassessed_nodes:
            continue
        if {"TABLE_GRID_TOO_LARGE", "TABLE_REQUIRES_MANUAL_REVIEW"} & set(node.get("warnings", ())):
            if not any(g["node_id"] == node["node_id"] for g in page_grids):
                extra_idx += 1
                page_unassessed = True
                unassessed_nodes.add(node["node_id"])
                spans = _map_own_span_to_page_raw_spans(node, page_num, 0, len(node["own_text"]))
                compared.append({
                    "table_id": f"p{page_num}_unassessed_{extra_idx}",
                    "assessment": "UNASSESSED",
                    "row_count": None,
                    "column_count": None,
                    "warning_codes": sorted(
                        {"TABLE_REQUIRES_MANUAL_REVIEW"}
                        | ({"TABLE_GRID_TOO_LARGE"} if "TABLE_GRID_TOO_LARGE" in node.get("warnings", ()) else set())
                    ),
                    "transcript_spans": [[s, e] for s, e in spans],
                    "node_id": node["node_id"],
                    "table_index": None,
                })

    return compared, unassessed_nodes, unassessed_grids, page_unassessed


# === Side Preparation ===


def _prepare_digital_side(side: str, spec: dict[str, Any], deadline: float) -> _PreparedSide:
    from app.core.scan_ocr_jobs import _open_immutable_source

    physical_count = int(spec["physical_page_count"])
    proj = spec["range"]
    first_page, last_page = int(proj["first_page"]), int(proj["last_page"])
    source_path = spec["source_path"]
    source_ident = _identity_from_seq(spec["source_identity"])
    try:
        with _open_immutable_source(source_path, source_ident) as stream:
            pages = extract_pdf_lines(
                stream,
                config.MAX_PDF_PAGES,
                max_text_chars=config.MAX_TEXT_CHARS,
                deadline=deadline,
                page_range=(first_page, last_page),
            )
    except InvalidPDFError as exc:
        raise CompareJobError(400, "INVALID_OR_ENCRYPTED_PDF", side) from exc
    except PDFPageLimitError as exc:
        raise CompareJobError(422, "PDF_TOO_MANY_PAGES", side) from exc
    except TextTooLongError as exc:
        raise CompareJobError(422, "TEXT_TOO_LONG", side) from exc
    except PDFResourceLimitError as exc:
        raise CompareJobError(422, "PDF_RESOURCE_LIMIT_EXCEEDED", side) from exc
    except PDFExtractionTimeoutError as exc:
        raise CompareJobError(504, "PROCESSING_TIMEOUT", side) from exc

    if len(pages) != physical_count:
        raise CompareJobError(500, "PROCESSING_FAILED")
    total_len = sum(len(p["text"]) for p in pages) + 2 * max(0, len(pages) - 1)
    if total_len > config.MAX_TEXT_CHARS:
        raise CompareJobError(422, "TEXT_TOO_LONG", side)
    try:
        for page in pages:
            if not page.get("scoped_placeholder"):
                check_combining_mark_runs(page["text"])
    except CombiningMarkRunError as exc:
        raise CompareJobError(422, "INVALID_TEXT_COMBINING_RUN", side) from exc

    gap_pages = frozenset(p["page_number"] for p in pages if p.get("scoped_placeholder"))
    scope = {"gap_pages": gap_pages, "scoped": True, "page_local_tables": False} if gap_pages else None
    tree = parse_contract_pages(pages, "PDF_DIGITAL", scope=scope)
    if len(tree["nodes"]) > config.MAX_STRUCTURE_NODES:
        raise CompareJobError(422, "STRUCTURE_TOO_LARGE", side)
    if not any(node["own_text"].strip() for node in tree["nodes"]):
        raise CompareJobError(409, "OCR_NO_COMPARABLE_TEXT", side)

    represented = [p for p in pages if not p.get("scoped_placeholder")]
    dimensions = jobs._page_dimensions(represented)
    digital_images = ocr_bridge.digital_image_pages(pages)
    raw_by_page = {int(p["page_number"]): p["text"] for p in represented}
    prepared = _PreparedSide(
        side=side,
        kind="DIGITAL",
        physical_page_count=physical_count,
        revision=spec["revision"],
        selection=dict(spec["selection"]),
        range={"first_page": first_page, "last_page": last_page},
        tree=tree,
        dimensions=dimensions,
        digital_image_pages=digital_images,
        digital_raw_pages=raw_by_page,
    )
    if prepared.is_partial:
        prepared.side_warnings.add("OCR_SCOPE_PARTIAL")
    prepared.side_warnings.update(tree["warnings"])
    return prepared


def _prepare_scan_side(side: str, spec: dict[str, Any]) -> _PreparedSide:
    physical_count = int(spec["physical_page_count"])
    selection = ScanSelection.model_validate(spec["selection"])
    proj = PageRange.model_validate(spec["range"])
    session_dir = spec["session_dir"]
    pages_by_num: dict[int, dict[str, Any]] = {int(entry["p"]): entry for entry in spec["pages"]}

    loaded: dict[int, _LoadedScanPage] = {}
    digital_images: list[int] = []
    remaining_excerpts = EDIT_EXCERPT_LIMIT
    remaining_bytes = EDIT_EXCERPT_SIDE_MAX_BYTES
    edits_truncated = False

    for page_num in range(proj.first_page, proj.last_page + 1):
        entry = pages_by_num.get(page_num)
        if entry is None:
            raise CompareJobError(500, "PROCESSING_FAILED")
        review_raw = _read_immutable_bytes(session_dir, entry["rev"], REVIEW_BYTES)
        review = Review.model_validate_json(review_raw)
        if review.disposition not in ("CHECKED_AGAINST_IMAGE", "CONFIRMED_BLANK", "EXCLUDED"):
            raise CompareJobError(409, "OCR_CONFIRMATION_REQUIRED", side)

        rec_ref = entry.get("rec")
        recognition: Recognition | None = None
        if isinstance(rec_ref, list):
            rec_raw = _read_immutable_bytes(session_dir, rec_ref, RECOGNITION_BYTES)
            recognition = Recognition.model_validate_json(rec_raw)
        elif isinstance(rec_ref, dict):
            rec_warnings = [Warning(code=c, detail=c) for c in rec_ref.get("wc", ())]
            recognition = Recognition(
                page=page_num,
                recognition_revision=rec_ref["rev"],
                status=rec_ref["st"],
                requested_language=selection.language,
                effective_language=None,
                source=None,
                text="",
                lines=[],
                tables=[],
                warnings=rec_warnings,
                blank_suggested=False,
                wall_ms=0,
            )

        failed_codes = sorted(set(review.failed_attempt_warning_codes) | set(entry.get("fw", ())))
        page_warning_set = set(review.warning_codes)
        if review.disposition != "EXCLUDED" and recognition is not None:
            if recognition.status in ("FAILED", "CANCELLED"):
                page_warning_set.add("OCR_FAILED")
            elif recognition.status == "PARTIAL":
                page_warning_set.add("OCR_INCOMPLETE")
            if (_LOW_QUALITY_TRIGGERS & page_warning_set) and recognition.source != "PDF_TEXT":
                page_warning_set.add("OCR_LOW_QUALITY_PAGE")
            if (
                selection.policy == "AUTO_MIXED"
                and recognition.source == "PDF_TEXT"
                and (
                    "DIGITAL_IMAGE_PAGES" in page_warning_set
                    or any(w.code == "DIGITAL_IMAGE_PAGES" for w in recognition.warnings)
                )
            ):
                digital_images.append(page_num)

        edited_line_count = 0
        page_edits: list[dict[str, Any]] = []
        if review.disposition in ("CHECKED_AGAINST_IMAGE", "CONFIRMED_BLANK") and recognition is not None:
            page_edits, page_trunc, edited_line_count = build_edit_excerpts(
                review.text,
                recognition,
                review.excluded_line_ids,
                max_excerpts=max(0, remaining_excerpts),
                max_text_chars=EDIT_EXCERPT_TEXT_LIMIT,
                max_bytes=max(2, remaining_bytes),
            )
            if page_trunc:
                edits_truncated = True
            if page_edits:
                import json as _json

                used = len(_json.dumps(page_edits, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                remaining_excerpts = max(0, remaining_excerpts - len(page_edits))
                remaining_bytes = max(2, remaining_bytes - used)

        loaded[page_num] = _LoadedScanPage(
            page=page_num,
            review=review,
            recognition=recognition,
            failed_codes=failed_codes,
            warning_codes=sorted(page_warning_set),
            edited_line_count=edited_line_count,
            edits=page_edits,
        )

    physical_records: list[dict[str, Any]] = []
    for p in range(1, physical_count + 1):
        if p < proj.first_page or p > proj.last_page:
            physical_records.append({"physical_page": p, "state": UNSELECTED, "text": ""})
        else:
            lp = loaded[p]
            if lp.review.disposition == "EXCLUDED":
                physical_records.append({"physical_page": p, "state": EXCLUDED, "text": ""})
            else:
                physical_records.append({"physical_page": p, "state": INCLUDED, "text": lp.review.text})

    if all(rec["state"] != INCLUDED for rec in physical_records):
        raise CompareJobError(409, "OCR_NO_COMPARABLE_TEXT", side)
    total_len = sum(len(r["text"]) for r in physical_records) + 2 * max(0, len(physical_records) - 1)
    if total_len > config.MAX_TEXT_CHARS:
        raise CompareJobError(422, "TEXT_TOO_LONG", side)
    try:
        for rec in physical_records:
            if rec["text"]:
                check_combining_mark_runs(rec["text"])
    except CombiningMarkRunError as exc:
        raise CompareJobError(422, "INVALID_TEXT_COMBINING_RUN", side) from exc

    # Reuse P5a parse_scan_side directly (scoped PLAIN_TEXT with layout cleaning off & physical barriers).
    tree = parse_scan_side(physical_records)
    if len(tree["nodes"]) > config.MAX_STRUCTURE_NODES:
        raise CompareJobError(422, "STRUCTURE_TOO_LARGE", side)
    if not any(node["own_text"].strip() for node in tree["nodes"]):
        raise CompareJobError(409, "OCR_NO_COMPARABLE_TEXT", side)

    prepared = _PreparedSide(
        side=side,
        kind="SCAN",
        physical_page_count=physical_count,
        revision=spec["revision"],
        selection=selection.model_dump(mode="json"),
        range=proj.model_dump(mode="json"),
        tree=tree,
        dimensions=[],
        digital_image_pages=sorted(set(digital_images)),
        edits_truncated=edits_truncated,
        scan_pages=loaded,
    )
    prepared.side_warnings.add("OCR_CONTENT_UNVERIFIED")
    if prepared.is_partial:
        prepared.side_warnings.add("OCR_SCOPE_PARTIAL")
    else:
        # parse_scan_side always sets scoped=True; do not emit OCR_SCOPE_PARTIAL when the full document is included.
        tree["warnings"] = [w for w in tree["warnings"] if w != "OCR_SCOPE_PARTIAL"]
    prepared.side_warnings.update(tree["warnings"])
    return prepared


def _compute_processing_status(old_side: _PreparedSide, new_side: _PreparedSide) -> str:
    scan_pages = [
        lp
        for side in (old_side, new_side)
        if side.kind == "SCAN"
        for lp in side.scan_pages.values()
    ]
    if all(
        lp.review.disposition in ("CHECKED_AGAINST_IMAGE", "CONFIRMED_BLANK")
        and lp.recognition is not None
        and lp.recognition.status == "COMPLETE"
        for lp in scan_pages
    ):
        return "COMPLETE"
    for lp in scan_pages:
        if lp.review.disposition == "EXCLUDED" or lp.recognition is None:
            continue
        if lp.recognition.status in ("COMPLETE", "PARTIAL") and lp.recognition.text.strip():
            return "PARTIAL"
        if (
            lp.review.disposition == "CONFIRMED_BLANK"
            and lp.recognition.status == "COMPLETE"
            and lp.recognition.blank_suggested
        ):
            return "PARTIAL"
    return "INCOMPLETE"


def _node_scan_warnings(node: dict[str, Any], side: _PreparedSide) -> set[str]:
    if side.kind != "SCAN":
        return set(node.get("warnings", ())) & _PROPAGATED_NODE_WARNINGS
    found: set[str] = set(node.get("warnings", ())) & _PROPAGATED_NODE_WARNINGS
    for seg in node.get("source_segments", ()):
        lp = side.scan_pages.get(int(seg["page"]))
        if lp is None or lp.review.disposition == "EXCLUDED":
            continue
        raw_start, raw_end = int(seg["raw_start"]), int(seg["raw_end"])
        raw_exact = bool(seg.get("raw_exact"))
        has_ocr_run = False
        has_edited_run = False
        for run in lp.review.provenance_runs:
            rs, re_ = run.span
            intersects = _spans_overlap(raw_start, raw_end, rs, re_) if raw_exact else True
            if not intersects:
                continue
            if run.kind == "OCR":
                has_ocr_run = True
            elif run.kind == "USER_EDITED":
                has_edited_run = True
        if has_ocr_run:
            found.add("OCR_CONTENT_UNVERIFIED")
        if has_edited_run:
            found.add("OCR_USER_EDITED")
            found.add("OCR_CONTENT_UNVERIFIED")

        # Preserve clean AUTO_MIXED PDF_TEXT nodes without false OCR/edit/critical warnings.
        non_scoped_page_warnings = (
            set(lp.warning_codes) - _NON_NODE_PAGE_WARNINGS - _SPAN_SCOPED_PAGE_WARNINGS
        )
        segment_is_clean_pdf_text = (
            lp.recognition is not None
            and lp.recognition.source == "PDF_TEXT"
            and not has_ocr_run
            and not has_edited_run
            and not non_scoped_page_warnings
        )
        if segment_is_clean_pdf_text:
            continue

        for cs in lp.review.critical_spans:
            cs_start, cs_end = cs.span
            if _spans_overlap(raw_start, raw_end, cs_start, cs_end) if raw_exact else True:
                found.add("OCR_CRITICAL_TOKEN_UNVERIFIED")
                break
        if (
            "OCR_CRITICAL_TOKEN_UNVERIFIED" in lp.warning_codes
            and (not raw_exact or "OCR_WARNING_DETAILS_TRUNCATED" in lp.warning_codes)
        ):
            found.add("OCR_CRITICAL_TOKEN_UNVERIFIED")

        for code in lp.warning_codes:
            if code in _NON_NODE_PAGE_WARNINGS:
                continue
            if code in _SPAN_SCOPED_PAGE_WARNINGS and raw_exact:
                continue
            found.add(code)
    return found


def _entity_source_scan_warnings(entity: dict[str, Any], side: _PreparedSide) -> set[str]:
    if side.kind != "SCAN":
        return set()
    found: set[str] = set()
    for ev in entity.get("source_evidence", ()):
        lp = side.scan_pages.get(int(ev["page"]))
        if lp is None or lp.review.disposition == "EXCLUDED":
            continue
        raw_start, raw_end = int(ev["raw_start"]), int(ev["raw_end"])
        raw_exact = bool(ev.get("raw_exact"))
        has_ocr = False
        has_edited = False
        for run in lp.review.provenance_runs:
            if _spans_overlap(raw_start, raw_end, run.span[0], run.span[1]) if raw_exact else True:
                if run.kind == "OCR":
                    has_ocr = True
                elif run.kind == "USER_EDITED":
                    has_edited = True
        if has_ocr:
            found.add("OCR_CONTENT_UNVERIFIED")
        if has_edited:
            found.update({"OCR_USER_EDITED", "OCR_CONTENT_UNVERIFIED"})
        if has_ocr or has_edited:
            for cs in lp.review.critical_spans:
                if _spans_overlap(raw_start, raw_end, cs.span[0], cs.span[1]) if raw_exact else True:
                    found.add("OCR_CRITICAL_TOKEN_UNVERIFIED")
                    break
    return found


class _ScanCompareHooks:
    """Two-phase build_result hooks: attach scan warnings & table refusals before classification, preserve after."""

    def __init__(self, old_side: _PreparedSide, new_side: _PreparedSide) -> None:
        self.sides = {"old": old_side, "new": new_side}
        self._node_reasons: dict[tuple[str, str], set[str]] = {}
        self._unassessed_grids: set[tuple[str, str, int]] = set()
        self._unassessed_nodes: set[tuple[str, str]] = set()

    def before_classification(
        self,
        old_doc: dict[str, Any],
        new_doc: dict[str, Any],
        records: list[dict[str, Any]],
        row_table_info: dict[int, dict[str, Any]],
        relations: list[dict[str, Any]] | None = None,
    ) -> None:
        docs = {"old": old_doc, "new": new_doc}
        for side_name, doc in docs.items():
            side = self.sides[side_name]
            parser_budget_skipped = any(
                w.startswith(TABLE_PARSE_BUDGET_WARNING + ":") for w in doc.get("warnings", ())
            )
            doc_warnings = set(doc.get("warnings", ())) | set(side.side_warnings)
            if side.kind == "SCAN":
                for page_num, lp in sorted(side.scan_pages.items()):
                    tables, u_nodes, u_grids, page_unassessed = evaluate_scan_page_tables(
                        lp, doc["nodes"], parser_budget_skipped=parser_budget_skipped,
                    )
                    lp.tables = tables
                    if page_unassessed:
                        if "TABLE_REQUIRES_MANUAL_REVIEW" not in lp.warning_codes:
                            lp.warning_codes = sorted(set(lp.warning_codes) | {"TABLE_REQUIRES_MANUAL_REVIEW"})
                        doc_warnings.add("TABLE_REQUIRES_MANUAL_REVIEW")
                        side.side_warnings.add("TABLE_REQUIRES_MANUAL_REVIEW")
                    for nid in u_nodes:
                        self._unassessed_nodes.add((side_name, nid))
                    for nid, t_idx in u_grids:
                        self._unassessed_grids.add((side_name, nid, t_idx))
                    # Preserve nodeless/excluded page warnings and failed-attempt codes at page & document levels.
                    for code in lp.warning_codes:
                        if code != "DIGITAL_IMAGE_PAGES":
                            doc_warnings.add(code)
                            side.side_warnings.add(code)
                    for code in lp.failed_codes:
                        doc_warnings.add(code)
                        side.side_warnings.add(code)
                # Populate doc.page_warnings for all physical pages (empty placeholders outside range).
                pw_by_page = {int(pw["page_number"]): pw for pw in doc["page_warnings"]}
                for page_num in range(1, side.physical_page_count + 1):
                    lp = side.scan_pages.get(page_num)
                    if lp is None:
                        pw_by_page[page_num]["warnings"] = []
                    else:
                        combined = sorted(
                            (set(lp.warning_codes) - {"DIGITAL_IMAGE_PAGES"}) | set(lp.failed_codes)
                        )
                        pw_by_page[page_num]["warnings"] = combined

            for node in doc["nodes"]:
                reasons = _node_scan_warnings(node, side)
                if (side_name, node["node_id"]) in self._unassessed_nodes:
                    reasons.add("TABLE_REQUIRES_MANUAL_REVIEW")
                if reasons:
                    node["warnings"] = sorted(set(node.get("warnings", ())) | reasons)
                    self._node_reasons[(side_name, node["node_id"])] = set(reasons)
                    # Surface OCR_SCOPE_* and OCR_TABLE_PAGE_BOUNDARY on SideScope.warning_codes too.
                    for code in reasons:
                        if code.startswith("OCR_SCOPE_") or code in ("OCR_TABLE_PAGE_BOUNDARY", "TABLE_REQUIRES_MANUAL_REVIEW"):
                            side.side_warnings.add(code)

            doc_warnings.discard("DIGITAL_IMAGE_PAGES")
            doc["warnings"] = sorted(doc_warnings)
            review_pages = any(
                w in REVIEW_PAGE_WARNINGS for pw in doc["page_warnings"] for w in pw["warnings"]
            )
            doc["needs_review"] = bool(doc["warnings"] or any(n["warnings"] for n in doc["nodes"]) or review_pages)
            side.side_warnings.discard("DIGITAL_IMAGE_PAGES")

        # Propagate node scan warnings to rows and apply §4.5 table refusals BEFORE priority classification.
        nodes_by_side = {
            "old": {n["node_id"]: n for n in old_doc["nodes"]},
            "new": {n["node_id"]: n for n in new_doc["nodes"]},
        }
        refused_grid_spans: dict[tuple[str, str], list[tuple[int, int]]] = {}
        for row_idx, row in enumerate(records):
            row_reasons: set[str] = set()
            for side_name in ("old", "new"):
                nid = row.get(f"{side_name}_node_id")
                if nid is not None:
                    row_reasons |= self._node_reasons.get((side_name, nid), set())
            tinfo = row_table_info.get(row_idx)
            if tinfo and tinfo.get("table_diffs"):
                old_nid = row.get("old_node_id")
                row_new_nid = row.get("new_node_id")
                for td in tinfo["table_diffs"]:
                    old_idx = int(td["table_index"])
                    tgt_new_nid = td.get("new_node_id") or row_new_nid
                    tgt_new_idx = old_idx if td.get("new_table_index") is None else int(td["new_table_index"])
                    refused = (
                        (old_nid is not None and ("old", old_nid, old_idx) in self._unassessed_grids)
                        or (tgt_new_nid is not None and ("new", tgt_new_nid, tgt_new_idx) in self._unassessed_grids)
                    )
                    if refused:
                        for s_name, nid, g_idx in (("old", old_nid, old_idx), ("new", tgt_new_nid, tgt_new_idx)):
                            if nid is not None:
                                g_list = nodes_by_side[s_name].get(nid, {}).get("table_grids", ())
                                if 0 <= g_idx < len(g_list):
                                    g_sp = g_list[g_idx]["span"]
                                    refused_grid_spans.setdefault((s_name, nid), []).append(
                                        (int(g_sp["start"]), int(g_sp["end"]))
                                    )
                        if td["table_status"] != "INCOMPLETE_BUDGET":
                            td["table_status"] = "REFUSED_IRREGULAR"
                            td["has_header"] = False
                            td["key_columns"] = []
                            td["columns"] = []
                            td["rows"] = []
                            td["review_priority"] = "HIGH"
                            td["warnings"] = sorted(
                                (set(td["warnings"]) - {"COLUMN_ALIGNMENT_AMBIGUOUS"}) | {"TABLE_REQUIRES_MANUAL_REVIEW"}
                            )
                        else:
                            td["warnings"] = sorted(set(td["warnings"]) | {"TABLE_REQUIRES_MANUAL_REVIEW"})
                        td["needs_review"] = True
                        tinfo["warnings"].add("TABLE_REQUIRES_MANUAL_REVIEW")
                        tinfo["reasons"].add("TABLE_REQUIRES_MANUAL_REVIEW")
                        tinfo["priority"] = max_priority(tinfo["priority"], "HIGH")
                    # Propagate scan/OCR table warnings onto TableDiffResult when owning side is SCAN.
                    td_extra = set()
                    if old_nid is not None and self.sides["old"].kind == "SCAN":
                        td_extra |= self._node_reasons.get(("old", old_nid), set())
                    if tgt_new_nid is not None and self.sides["new"].kind == "SCAN":
                        td_extra |= self._node_reasons.get(("new", tgt_new_nid), set())
                    if td_extra:
                        td["warnings"] = sorted(set(td["warnings"]) | td_extra)
                        td["needs_review"] = True
                        row_reasons |= td_extra
            if row_reasons:
                row["warnings"] = sorted(set(row.get("warnings", ())) | row_reasons)
                row["needs_review"] = True

        # Strip unsupported TABLE_ROW_MOVE relations belonging to any refused scan table grid.
        if relations and refused_grid_spans:
            dropped_rel_ids: set[str] = set()
            kept_rels: list[dict[str, Any]] = []
            for rel in relations:
                if rel.get("relation_type") == "TABLE_ROW_MOVE":
                    hits_refused = False
                    for mem in rel.get("members", ()):
                        sp = mem.get("span")
                        spans = refused_grid_spans.get((mem["side"], mem["node_id"]))
                        if sp is not None and spans and any(
                            _spans_overlap(int(sp["start"]), int(sp["end"]), lo, hi) for lo, hi in spans
                        ):
                            hits_refused = True
                            break
                    if hits_refused:
                        dropped_rel_ids.add(rel["relation_id"])
                        continue
                kept_rels.append(rel)
            if dropped_rel_ids:
                relations[:] = kept_rels
                for tinfo in row_table_info.values():
                    if tinfo.get("relation_ids"):
                        tinfo["relation_ids"] = [rid for rid in tinfo["relation_ids"] if rid not in dropped_rel_ids]
                for row in records:
                    if row.get("relation_ids"):
                        row["relation_ids"] = [rid for rid in row["relation_ids"] if rid not in dropped_rel_ids]

    def after_classification(
        self,
        old_doc: dict[str, Any],
        new_doc: dict[str, Any],
        records: list[dict[str, Any]],
        relations: list[dict[str, Any]],
        *,
        semantic_complete: bool,
    ) -> None:
        for row in records:
            propagated: set[str] = set()
            for side_name in ("old", "new"):
                nid = row.get(f"{side_name}_node_id")
                if nid is not None:
                    propagated |= self._node_reasons.get((side_name, nid), set())
            for delta in row.get("entity_deltas", ()):
                for key, side_name in (("old_entity", "old"), ("new_entity", "new")):
                    ent = delta.get(key)
                    if ent is not None:
                        propagated |= _entity_source_scan_warnings(ent, self.sides[side_name])
            if any(
                td.get("table_status") == "REFUSED_IRREGULAR"
                or "TABLE_REQUIRES_MANUAL_REVIEW" in td.get("warnings", ())
                for td in row.get("table_diffs", ())
            ):
                propagated.add("TABLE_REQUIRES_MANUAL_REVIEW")
            if propagated:
                row["warnings"] = sorted(set(row.get("warnings", ())) | propagated)
                row["review_reasons"] = sorted(set(row.get("review_reasons", ())) | propagated)
                row["needs_review"] = bool(row["warnings"])
                if semantic_complete and "TABLE_REQUIRES_MANUAL_REVIEW" in propagated:
                    # §4.5: never set review_priority=UNASSESSED solely for a table refusal with COMPLETE semantics.
                    row["review_priority"] = max_priority(row["review_priority"], "HIGH")
        for doc in (old_doc, new_doc):
            review_pages = any(
                w in REVIEW_PAGE_WARNINGS for pw in doc["page_warnings"] for w in pw["warnings"]
            )
            doc["needs_review"] = bool(doc["warnings"] or any(n["warnings"] for n in doc["nodes"]) or review_pages)


def _build_side_scope(side: _PreparedSide) -> dict[str, Any]:
    pages: list[dict[str, Any]] = []
    for p in range(side.range["first_page"], side.range["last_page"] + 1):
        if side.kind == "DIGITAL":
            raw = side.digital_raw_pages.get(p, "")
            runs = [{"span": [0, len(raw)], "kind": "PDF_TEXT"}] if raw else []
            pages.append({
                "page": p,
                "review_status": None,
                "recognition_status": None,
                "recognition_revision": None,
                "review_revision": None,
                "recognition_source": None,
                "provenance_runs": runs,
                "critical_spans": [],
                "warning_codes": [],
                "failed_attempt_warning_codes": [],
                "excluded_line_ids": [],
                "edited_line_count": 0,
                "edits": [],
                "tables": [],
            })
        else:
            lp = side.scan_pages[p]
            rec = lp.recognition
            is_excluded = lp.review.disposition == "EXCLUDED"
            runs = (
                []
                if is_excluded
                else [run.model_dump(mode="json") for run in lp.review.provenance_runs]
            )
            crits = (
                []
                if is_excluded
                else [cs.model_dump(mode="json") for cs in lp.review.critical_spans]
            )
            pages.append({
                "page": p,
                "review_status": lp.review.disposition,
                "recognition_status": rec.status if rec is not None else None,
                "recognition_revision": rec.recognition_revision if rec is not None else None,
                "review_revision": lp.review.review_revision,
                "recognition_source": rec.source if rec is not None else None,
                "provenance_runs": runs,
                "critical_spans": crits,
                "warning_codes": list(lp.warning_codes),
                "failed_attempt_warning_codes": list(lp.failed_codes),
                "excluded_line_ids": list(lp.review.excluded_line_ids),
                "edited_line_count": lp.edited_line_count,
                "edits": list(lp.edits),
                "tables": list(lp.tables),
            })
    return {
        "kind": side.kind,
        "physical_page_count": side.physical_page_count,
        "revision": side.revision,
        "selection": side.selection,
        "range": side.range,
        "pages": pages,
        "warning_codes": sorted(side.side_warnings),
        "edits_truncated": side.edits_truncated,
    }


def run_compare_job(payload: dict[str, Any], *, worker_deadline: float) -> dict[str, Any]:
    """Execute one dual-session scan/digital comparison inside the contained worker."""
    prepared: dict[str, _PreparedSide] = {}
    for side_name in ("old", "new"):
        spec = payload[side_name]
        if spec["kind"] == "DIGITAL":
            prepared[side_name] = _prepare_digital_side(side_name, spec, worker_deadline)
        elif spec["kind"] == "SCAN":
            prepared[side_name] = _prepare_scan_side(side_name, spec)
        else:
            raise CompareJobError(422, "OCR_INVALID_REQUEST")

    if prepared["old"].kind != "SCAN" and prepared["new"].kind != "SCAN":
        raise CompareJobError(422, "OCR_INVALID_REQUEST")

    hooks = _ScanCompareHooks(prepared["old"], prepared["new"])
    try:
        result = build_result(
            prepared["old"].tree,
            prepared["new"].tree,
            tier_deadline=min(worker_deadline - 3.0, time.monotonic() + max(1.0, config.COMPARISON_TIMEOUT_SECONDS - 4.0)),
            force_scope_notice=True,
            scan_hooks=hooks,
        )
    except StructureTooLargeError as exc:
        raise CompareJobError(422, "STRUCTURE_TOO_LARGE", getattr(exc, "side", None)) from exc
    except AlignmentBudgetError as exc:
        raise CompareJobError(422, "ALIGNMENT_BUDGET_EXCEEDED") from exc
    except AlignmentResultTooLargeError as exc:
        raise CompareJobError(422, "RESULT_TOO_LARGE") from exc

    for side_name, doc_key in (("old", "old_document"), ("new", "new_document")):
        side = prepared[side_name]
        if side.kind == "DIGITAL" and side.dimensions:
            jobs._add_pdf_overlay(result[doc_key], side.dimensions, side.tree)

    ocr_bridge.attach_digital_image_pages_warning(
        result,
        {"old": prepared["old"].digital_image_pages, "new": prepared["new"].digital_image_pages},
    )

    result["scan_ocr"] = {
        "review_required": True,
        "processing_status": _compute_processing_status(prepared["old"], prepared["new"]),
        "transcript_coverage": "ALL_INCLUDED_PAGES_REVIEWED",
        "old": _build_side_scope(prepared["old"]),
        "new": _build_side_scope(prepared["new"]),
    }

    try:
        return jobs.fit_scan_compare_size(result)
    except AlignmentResultTooLargeError as exc:
        raise CompareJobError(422, "RESULT_TOO_LARGE") from exc
