"""M8 (P6-TABLES Rev 6 + I-M8-1 Parts 1 & 2 + N6-1..6): Structure-aware table diff & whitespace-safe projection."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict, deque
from functools import lru_cache
import re
import unicodedata

from app.core import config
from app.engines.alignment_budget import AlignmentBudget, AlignmentBudgetError, AlignmentResultTooLargeError
from app.engines.assignment import solve_assignment
from app.engines.change_guard import symmetric_unexplained_changes
from app.engines.clause_aligner import weighted_lis
from app.engines.entity_delta import pair_entities
from app.engines.entity_extractor import _evidence as _node_entity_evidence
from app.engines.entity_extractor import extract_entities
from app.engines.review_priority import PRIORITY_RANK, classify_pair, max_priority
from app.engines.text_diff import (
    diff_words,
    diff_words_with_anchors,
    diff_words_with_anchors_and_meta,
    tokenize_with_spans,
)

# Closed contract-header lexeme set from M8 Rev 6 §2.1(c).
_HEADER_LEXEMES = frozenset({
    "stt", "tt", "mã", "tên", "hạng mục", "mô tả", "miêu tả", "đơn vị", "đvt", "số lượng", "sl",
    "đơn giá", "thành tiền", "giá trị", "ghi chú", "thời gian", "tiến độ",
    "item", "code", "description", "unit", "qty", "quantity", "price", "amount",
    "total", "notes", "vị trí", "khối lượng", "tỷ lệ", "tiền tệ", "hạn giao",
    "nội dung", "danh mục", "thông số", "tiêu chí", "mức độ", "tài liệu",
    "minh chứng", "bảo hành", "chiết khấu", "thuế", "xuất xứ", "địa điểm",
    "ngày", "tổng mức", "bên mua", "bên bán",
})
_COL_INDEX_CELL_RE = re.compile(r"^\(?\s*0*(?P<num>\d+)\s*\)?(?:\s*=\s*\S+)?$")
_PARENTHESIZED_COL_INDEX_RE = re.compile(r"\(\d+\)")
_ORDINAL_HEADER_RE = re.compile(r"^(?:stt|tt|no\.?|#|số\s*thứ\s*tự)$", re.I)
_IDENTIFIER_HEADER_RE = re.compile(
    r"^(?:mã|mã\s*hiệu|ký\s*hiệu|mã\s*công\s*việc|mã\s*vật\s*tư|mã\s*định\s*mức|"
    r"code|id|sku|số\s*hiệu|mã\s*hàng(?:\s*hóa)?|mã\s*sp|item\s*code|part\s*no\.?)$",
    re.I,
)
_LABEL_HEADER_RE = re.compile(
    r"^(?:hạng\s*mục|tên|mô\s*tả|miêu\s*tả|nội\s*dung|danh\s*mục|công\s*việc|vật\s*tư|vật\s*liệu|"
    r"thiết\s*bị|sản\s*phẩm|hàng\s*hóa|khoản\s*mục|đầu\s*việc|tiêu\s*chí|chức\s*năng|"
    r"yêu\s*cầu|quy\s*định|quyền\s*xử\s*lý|chỉ\s*tiêu|thông\s*số|"
    r"item|items|name|description|title|scope|deliverable|task|service|material|"
    r"equipment|product|feature|criterion|criteria)(?:\b|\s|\(|:|$)",
    re.I,
)
_NON_IDENTIFYING_HEADER_RE = re.compile(
    r"^(?:đvt|đơn\s*vị(?:\s*tính)?|unit|units|uom|"
    r"tiền\s*tệ|loại\s*tiền|đồng\s*tiền|currency|"
    r"tình\s*trạng|trạng\s*thái|status|"
    r"xuất\s*xứ|hãng(?:\s*sản\s*xuất)?|nhà\s*sản\s*xuất|origin|brand|"
    r"thông\s*số\s*kỹ\s*thuật|(?:technical\s+)?specifications?|"
    r"ghi\s*chú|notes?|remarks?)(?:\b|\s|\(|:|$)",
    re.I,
)
_SUMMARY_ROW_RE = re.compile(r"^(?:tổng|cộng|total)\b", re.I)
_STEP_PREFIX_RE = re.compile(r"^([0-9]{1,6})[.)]\s+")
_GROUP_HEADING_LINE_RE = re.compile(
    r"^(?:[A-ZĐ][.)]\s+\S|[IVXLCDM]+[.)]\s+\S|\d+[.)]\s+[A-ZÀ-Ỹ]|"
    r"(?:Phần|PHẦN|Mục|MỤC|Nhóm|NHÓM|Hạng\s+mục|HẠNG\s+MỤC|"
    r"Tổng\s+cộng|TỔNG\s+CỘNG|Tổng|TỔNG|Cộng|CỘNG|Total|TOTAL|Subtotal|SUBTOTAL)(?:\b|:))"
)
_PURE_NUM_RE = re.compile(
    r"^(?:[+\-−–]?\s*\d+(?:[.,\s]\d+)*(?:\s*[%‰])?|\(\s*\d+(?:[.,\s]\d+)*(?:\s*[%‰])?\s*\))$"
)
_ROMAN_VALS = {
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8,
    "ix": 9, "x": 10, "xi": 11, "xii": 12, "xiii": 13, "xiv": 14, "xv": 15,
    "xvi": 16, "xvii": 17, "xviii": 18, "xix": 19, "xx": 20,
}
_CROSS_REF_HINT_RE = re.compile(r"\b(?:điều|khoản|điểm)\b", re.I)
COLUMN_ALIGNMENT_AMBIGUOUS = "COLUMN_ALIGNMENT_AMBIGUOUS"
TABLE_REVIEW_WARNING_CODES = frozenset({
    "IRREGULAR_TABLE_STRUCTURE",
    "TABLE_REQUIRES_MANUAL_REVIEW",
    "TABLE_BUDGET_EXCEEDED",
    "TABLE_GRID_TOO_LARGE",
    COLUMN_ALIGNMENT_AMBIGUOUS,
})
_COL_EVIDENCE_SAMPLE_LIMIT = 32
_COL_NUMERIC_VALUE_RATIO = 0.50
_COL_TOKEN_SIMILARITY_MIN = 0.50
_PLACEHOLDER_CELL_RE = re.compile(r"^(?:n/?a|n\.a\.?|none|null|nil|tbd|tba)$", re.I)


def _norm_cell(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _cell_text(text: str, cell: dict, *, join_wraps: bool = True) -> str:
    spans = [cell["span"], *cell.get("continuation_spans", ())]
    parts = [text[span["start"]:span["end"]].strip() for span in spans]
    if not join_wraps or len(parts) == 1:
        return " ".join(parts)
    merged = [parts[0]]
    for previous, part in zip(parts, parts[1:]):
        # Only elide whitespace at a known wrap inside a token. Keep inline
        # spaces and keep standalone list markers separated from their text.
        separator = "" if (
            len(previous) > 1 and previous[-1] in "-/" and not previous[-2].isspace()
        ) else " "
        merged.extend((separator, part))
    return "".join(merged)


def _has_overlapping_rows(grid: dict) -> bool:
    rows = grid["rows"]
    return any(left["span"]["end"] > right["span"]["start"] for left, right in zip(rows, rows[1:]))


def _cell_diff_input(text: str, cell: dict) -> str:
    """Keep source offsets while excluding other columns between wrapped fragments."""
    span = cell["span"]
    parts = [text[span["start"]:span["end"]]]
    end = span["end"]
    for part in cell.get("continuation_spans", ()):
        parts.append(" " * (part["start"] - end))
        parts.append(text[part["start"]:part["end"]])
        end = part["end"]
    return "".join(parts)


def _is_numeric_or_value_cell(text: str) -> bool:
    s = _norm_cell(text)
    if not s:
        return False
    if _PURE_NUM_RE.match(s):
        return True
    stub = {"node_id": "cell", "own_text": text, "body_offset": 0, "source_segments": []}
    try:
        ents = extract_entities(stub, None, max_entities=8)
    except AlignmentResultTooLargeError:
        return True
    return any(e["signal_type"] in {"MONEY", "PERCENTAGE", "DATE", "DURATION"} for e in ents)


def _is_pure_numeric_for_header(text: str) -> bool:
    s = _norm_cell(text)
    if not s:
        return False
    return bool(_PURE_NUM_RE.match(s))


def _row_numeric_ratio(cells: list[str]) -> float:
    non_empty = [c for c in cells if c.strip()]
    if not non_empty:
        return 0.0
    return sum(1 for c in non_empty if _is_pure_numeric_for_header(c)) / len(non_empty)


def _cell_matches_header_lexeme(text: str) -> bool:
    s = _norm_cell(text)
    if not s:
        return False
    if s in _HEADER_LEXEMES:
        return True
    # Match when a lexeme appears as a leading phrase (e.g. "đơn giá (vnd)", "mã hàng hóa")
    for lex in _HEADER_LEXEMES:
        if (
            s.startswith(lex + " ")
            or s.startswith(lex + "(")
            or s.startswith(lex + ".")
            or s.startswith(lex + "[")
            or s.startswith(lex + ":")
        ):
            return True
    return False


def _is_col_index_row(cells: list[str]) -> bool:
    if len(cells) < 3:
        return False
    for idx, txt in enumerate(cells, start=1):
        m = _COL_INDEX_CELL_RE.fullmatch(txt.strip())
        if not m or int(m.group("num")) != idx:
            return False
    return True


def _header_core(label: str) -> str:
    """Strip parenthetical/bracketed qualifiers (e.g. '(VNĐ)', '[ghi tên...]', '(*)') for core header matching."""
    s = _norm_cell(label)
    if not s:
        return ""
    cleaned = re.sub(r"\([^)]*\)|\[[^\]]*\]|\*+", " ", s)
    cleaned = re.sub(r"[):;\]]+$", " ", cleaned)
    return " ".join(cleaned.split())


def _is_non_identifying_header(header: str | None) -> bool:
    """Match generic headers directly and on the leaf of merged 'Parent / Leaf' headers."""
    if not header:
        return False
    candidates = [_norm_cell(header), _header_core(header)]
    if "/" in header:
        leaf = header.rsplit("/", 1)[-1]
        candidates.extend((_norm_cell(leaf), _header_core(leaf)))
    return any(cand and bool(_NON_IDENTIFYING_HEADER_RE.match(cand)) for cand in candidates)


def _is_placeholder_cell(norm_val: str) -> bool:
    if not norm_val or not any(ch.isalnum() for ch in norm_val):
        return True
    return bool(_PLACEHOLDER_CELL_RE.fullmatch(norm_val))


def _distinct_col_values_in_order(data: list[list[str]], col_idx: int) -> list[str]:
    """Collect distinct non-placeholder normalized cell values in deterministic row-index order."""
    seen: set[str] = set()
    ordered: list[str] = []
    for row in data:
        val = _norm_cell(row[col_idx])
        if _is_placeholder_cell(val) or val in seen:
            continue
        seen.add(val)
        ordered.append(val)
    return ordered


def _is_pure_numeric_sample(values: list[str]) -> bool:
    if not values:
        return False
    sample = values[:_COL_EVIDENCE_SAMPLE_LIMIT]
    num_cnt = sum(1 for v in sample if _PURE_NUM_RE.fullmatch(v))
    return (num_cnt / len(sample)) >= _COL_NUMERIC_VALUE_RATIO


def _has_header_labels(row: list[str]) -> bool:
    return sum(_cell_matches_header_lexeme(cell) for cell in row) >= 2


def _detect_header(old_rows: list[list[str]], new_rows: list[list[str]]) -> bool:
    """M8 §2.1(1): Deterministic 3-rule header detection."""
    if not old_rows or not new_rows:
        return False
    r0_o, r0_n = old_rows[0], new_rows[0]
    # Rule (c): >= 2 cells in Row 0 match the closed contract-header lexeme set on either side.
    if _has_header_labels(r0_o) or _has_header_labels(r0_n):
        return True
    # Rule (a): Old Row 0 and new Row 0 share >= 50% normalized cell labels AND Row 0 differs from Row 1 on >= 1 col
    # (guarded against pure-numeric data rows).
    if _row_numeric_ratio(r0_o) == 0.0 and _row_numeric_ratio(r0_n) == 0.0:
        norm_o = [_norm_cell(c) for c in r0_o if c.strip()]
        norm_n = [_norm_cell(c) for c in r0_n if c.strip()]
        if norm_o and norm_n:
            shared = len(set(norm_o) & set(norm_n))
            denom = max(len(set(norm_o)), len(set(norm_n)))
            differs_from_r1 = (
                (len(old_rows) > 1 and [_norm_cell(c) for c in r0_o] != [_norm_cell(c) for c in old_rows[1]])
                or (len(new_rows) > 1 and [_norm_cell(c) for c in r0_n] != [_norm_cell(c) for c in new_rows[1]])
            )
            if denom > 0 and shared / denom >= 0.50 and differs_from_r1:
                return True
    # Rule (b): Every cell in Row 0 is digit-free text while data rows contain numeric/currency/date values.
    if (
        _row_numeric_ratio(r0_o) == 0.0
        and _row_numeric_ratio(r0_n) == 0.0
        and not any(re.search(r"\d", c) for c in [*r0_o, *r0_n])
    ):
        old_data_num = any(_is_numeric_or_value_cell(c) for r in old_rows[1:] for c in r)
        new_data_num = any(_is_numeric_or_value_cell(c) for r in new_rows[1:] for c in r)
        if old_data_num or new_data_num:
            return True
    return False


def _multi_row_header(rows: list[list[str]]) -> bool:
    if len(rows) < 3 or len(rows[0]) != len(rows[1]):
        return False
    top, leaf = rows[:2]
    if sum(_cell_matches_header_lexeme(cell) for cell in top) >= 2 and _is_col_index_row(leaf):
        return True
    group_labels = [_norm_cell(cell) for cell in top if cell.strip()]
    has_groups = (len(group_labels) < len(top) or len(set(group_labels)) < len(group_labels)
                  or any(not cell.strip() for cell in leaf))
    return (has_groups and sum(_cell_matches_header_lexeme(cell) for cell in leaf) >= 2
            and _row_numeric_ratio(leaf) == 0.0
            and all(a.strip() or b.strip() for a, b in zip(top, leaf)))


def _geometry_header_depth(rows: list[list[str]]) -> int:
    if _multi_row_header(rows):
        return 2 + int(len(rows) >= 4 and _is_col_index_row(rows[2]))
    if len(rows) >= 3:
        top, leaf = rows[:2]
        # A header may place a parenthesized column number on its own
        # baseline alongside the leaf labels of a neighboring group.
        cleaned = ["" if parent and _PARENTHESIZED_COL_INDEX_RE.fullmatch(cell.strip()) else cell
                   for parent, cell in zip(top, leaf)]
        if cleaned != leaf and _has_header_labels(top) and _multi_row_header([top, cleaned, rows[2]]):
            return 2
    return int(bool(rows) and _has_header_labels(rows[0])
               and not any(_is_pure_numeric_for_header(cell) for cell in rows[0]))


def _has_numbered_form_header(rows, depth):
    if depth < 2 or not _ORDINAL_HEADER_RE.fullmatch(rows[0][0].strip()):
        return False
    if _is_col_index_row(rows[depth - 1]):
        return True
    # Some forms print the column indices inside the labels.
    return sum(
        any(re.search(rf"(?<!\w)\({col}\)", value) for value in labels)
        for col, labels in enumerate(zip(*rows[:depth]), 1)
    ) >= max(3, len(rows[0]) - 2)


def _is_sparse_form_template(rows):
    non_ordinal = {col for row in rows for col, value in enumerate(row[1:], 1) if value.strip()}
    return len(non_ordinal) <= 1 and sum(
        bool(re.fullmatch(r"\d+[.)]?", row[0].strip())) for row in rows
    ) >= 2


def _is_geometry_header_rename(header_rows: list[list[str]], depth: int, other_rows: list[list[str]]) -> bool:
    """Use a known header to distinguish renamed labels from a leading body row."""
    if len(other_rows) < 2:
        return False
    header, other = header_rows[0], other_rows[0]
    if len(header) != len(other) or [bool(c.strip()) for c in header] != [bool(c.strip()) for c in other]:
        return False
    labels = [_header_core(c) for c in other]
    if any(cell.strip() and (not any(ch.isalpha() for ch in label) or any(ch.isdigit() for ch in label))
           for cell, label in zip(other, labels)):
        return False
    normalized = [_norm_cell(c) for c in other]
    if any(normalized == [_norm_cell(c) for c in row] for row in header_rows[depth:]):
        return False
    if any(label and label == _header_core(known) for known, label in zip(header, labels)):
        return True
    # A header can be translated in full. Look for the same body-row start
    # or a label-to-value transition in corresponding columns on both sides.
    if len(header_rows) == depth:
        return False
    known_body, other_body = header_rows[depth], other_rows[1]
    return ([_norm_cell(c) for c in known_body] == [_norm_cell(c) for c in other_body]
            or any(label and _is_numeric_or_value_cell(known) and _is_numeric_or_value_cell(value)
                   for label, known, value in zip(labels, known_body, other_body)))


def _paired_geometry_header_depths(old_rows, old_depth, new_rows, new_depth) -> tuple[int, int]:
    if old_depth and not new_depth and _is_geometry_header_rename(old_rows, old_depth, new_rows):
        return old_depth, 1 + int(old_depth == 2 and _is_col_index_row(new_rows[1]))
    if new_depth and not old_depth and _is_geometry_header_rename(new_rows, new_depth, old_rows):
        return 1 + int(new_depth == 2 and _is_col_index_row(old_rows[1])), new_depth
    return old_depth, new_depth


def _column_headers(rows: list[list[str]], depth: int) -> list[str | None]:
    if not depth:
        return [None] * len(rows[0])
    if depth > 1 and _is_col_index_row(rows[depth - 1]):
        depth -= 1
    leaves = [next((label for label in reversed(levels)
                    if label.strip() and (label == levels[0] or not _PARENTHESIZED_COL_INDEX_RE.fullmatch(label.strip()))),
                   levels[0]) for levels in zip(*rows[:depth])]
    if depth == 1:
        return leaves
    parents: list[str] = []
    active_parent = ""
    for top_cell, leaf_cell in zip(rows[0], rows[1]):
        if top_cell.strip():
            active_parent = top_cell.strip() if leaf_cell.strip() else ""
            parents.append(top_cell.strip())
        elif leaf_cell.strip():
            parents.append(active_parent)
        else:
            parents.append("")
    labels = [_norm_cell(label) for label in leaves]
    repeated = {label for label, count in Counter(labels).items() if count > 1}
    return [f"{parent} / {label}" if normalized in repeated and parent and parent != label else label
            for parent, label, normalized in zip(parents, leaves, labels)]


def _is_irregular_grid(grid: dict, cell_texts: list[list[str]], header_depth: int) -> bool:
    """M8 §1: Conservative refusal rules (never guess merged/sparse/non-uniform grids)."""
    rows = grid.get("rows") or []
    col_count = grid.get("col_count", 0)
    if len(rows) < 2 or col_count < 2:
        return True
    if any(len(r.get("cells") or ()) != col_count for r in rows):
        return True
    # Merged-cell / sparse interior row heuristic (> 40% empty in any interior row,
    # excluding row 0 and a single final summary row starting with Tổng/Cộng/Total)
    # for unanchored text delimiters (PIPE/TAB). PDF_GEOMETRY cells are x-anchored per column.
    if grid.get("delimiter") != "PDF_GEOMETRY":
        last_idx = len(cell_texts) - 1
        for r_idx in range(max(1, header_depth), len(cell_texts)):
            row_vals = cell_texts[r_idx]
            if r_idx == last_idx:
                first_non_empty = next((c.strip() for c in row_vals if c.strip()), "")
                if _SUMMARY_ROW_RE.match(first_non_empty):
                    continue
            empty_cnt = sum(1 for c in row_vals if not c.strip())
            if empty_cnt / col_count > 0.40:
                return True
    return False


def _keep_mutual_best(matrix: list[list[float | None]]) -> None:
    def unique_best(scores):
        best_score, best_index = 0.0, None
        for i, score in enumerate(scores):
            if score is None:
                continue
            if score > best_score:
                best_score, best_index = score, i
            elif score == best_score:
                best_index = None
        return best_index

    old_best = [unique_best(scores) for scores in matrix]
    new_best = [unique_best(scores) for scores in zip(*matrix)]
    for i, scores in enumerate(matrix):
        for j in range(len(scores)):
            if old_best[i] != j or new_best[j] != i:
                scores[j] = None


def _ocr_geometry_overlap(old_grid, new_grid):
    old, new = old_grid.get("ocr_geometry"), new_grid.get("ocr_geometry")
    if not old or not new or old["page"] != new["page"] or old["axis"] != new["axis"]:
        return 0.0
    a, b = old["bounds"], new["bounds"]
    common = max(0, min(a[2], b[2])-max(a[0], b[0])) * max(0, min(a[3], b[3])-max(a[1], b[1]))
    union = (a[2]-a[0])*(a[3]-a[1]) + (b[2]-b[0])*(b[3]-b[1]) - common
    return common/union if union > 0 else 0.0


def _registered_ocr_axes(old_grid, new_grid):
    """Compare independent lattices in local coordinates after affine registration."""
    if _ocr_geometry_overlap(old_grid, new_grid) < .65:
        return (), ()
    old, new = old_grid["ocr_geometry"], new_grid["ocr_geometry"]

    def units(values, start, end):
        return [(value-start)/(end-start) for value in values] if start != end else []

    # Corresponding intervals must share both edges; this avoids assigning
    # a merged cell to two columns or crossing two row positions.
    def matched(left, right, tolerance):
        if tolerance <= 0:
            return []
        ordered = sorted((values[0], j) for j, values in enumerate(right))
        starts = [start for start, _ in ordered]
        pairs = []
        for i, a in enumerate(left):
            spot = bisect_left(starts, a[0])
            for _, j in ordered[max(0, spot-1):spot+1]:
                if max(abs(x-y) for x, y in zip(a, right[j], strict=True)) <= tolerance:
                    pairs.append((i, j))
        return pairs

    def col_intervals(geometry):
        cuts = geometry["cuts"]
        norm = units(cuts, cuts[0], cuts[-1])
        return list(zip(norm, norm[1:]))

    def row_centers(geometry):
        axis = 1-geometry["axis"]
        bounds = geometry["bounds"]
        return [(position,) for position in units(geometry["row_centers"], bounds[axis], bounds[axis+2])]

    old_cols, new_cols = col_intervals(old), col_intervals(new)
    old_rows, new_rows = row_centers(old), row_centers(new)
    col_pitch = min((right-left for left, right in old_cols+new_cols), default=0.0)
    row_pitch = min((abs(b[0]-a[0]) for rows in (old_rows, new_rows) for a, b in zip(rows, rows[1:])),
                    default=0.0)
    return matched(old_cols, new_cols, .25*col_pitch), matched(old_rows, new_rows, .25*row_pitch)


def _align_columns_with_meta(
    old_data: list[list[str]],
    new_data: list[list[str]],
    old_headers: list[str | None],
    new_headers: list[str | None],
    budget: AlignmentBudget,
    *,
    inferred_header: bool = False,
    geometry_pairs=(),
) -> tuple[list[dict], list[tuple[int, int]]]:
    """Align columns by labels, cell values, or anchored positions; also return header-only pairs."""
    n_old_cols = len(old_headers)
    n_new_cols = len(new_headers)

    matched_pairs: list[tuple[int, int]] = []
    header_only_pairs: list[tuple[int, int]] = []
    used_old: set[int] = set()
    used_new: set[int] = set()

    # Pass 1: Unique exact labels. Repeated labels need body evidence.
    old_labels = [_norm_cell(header or "") for header in old_headers]
    new_labels = [_norm_cell(header or "") for header in new_headers]
    old_count, new_count = Counter(old_labels), Counter(new_labels)
    old_by_label = {label: i for i, label in enumerate(old_labels) if label and old_count[label] == 1}
    for nc, label in enumerate(new_labels):
        oc = old_by_label.get(label)
        if oc is not None and new_count[label] == 1:
            matched_pairs.append((oc, nc))
            header_only_pairs.append((oc, nc))
            used_old.add(oc)
            used_new.add(nc)

    # Pass 1b: Unique stripped header cores & unambiguous header-token overlap (>= 0.50)
    old_cores = [_header_core(header or "") for header in old_headers]
    new_cores = [_header_core(header or "") for header in new_headers]
    rem_old_1b = [c for c in range(n_old_cols) if c not in used_old]
    rem_new_1b = [c for c in range(n_new_cols) if c not in used_new]
    if rem_old_1b and rem_new_1b:
        rem_old_core_cnt = Counter(old_cores[c] for c in rem_old_1b if old_cores[c])
        rem_new_core_cnt = Counter(new_cores[c] for c in rem_new_1b if new_cores[c])
        old_by_core = {old_cores[c]: c for c in rem_old_1b if old_cores[c] and rem_old_core_cnt[old_cores[c]] == 1}
        for nc in list(rem_new_1b):
            core = new_cores[nc]
            oc = old_by_core.get(core)
            if oc is not None and rem_new_core_cnt[core] == 1:
                matched_pairs.append((oc, nc))
                header_only_pairs.append((oc, nc))
                used_old.add(oc)
                used_new.add(nc)
        rem_old_tok = [c for c in range(n_old_cols) if c not in used_old]
        rem_new_tok = [c for c in range(n_new_cols) if c not in used_new]
        if rem_old_tok and rem_new_tok:
            o_htoks = [set(re.findall(r"\w+", old_cores[c])) for c in rem_old_tok]
            n_htoks = [set(re.findall(r"\w+", new_cores[c])) for c in rem_new_tok]
            h_matrix: list[list[float | None]] = []
            for ot in o_htoks:
                h_row: list[float | None] = []
                for nt in n_htoks:
                    union = len(ot | nt)
                    jacc = (len(ot & nt) / union) if union else 0.0
                    h_row.append(jacc if jacc >= 0.50 else None)
                h_matrix.append(h_row)
            _keep_mutual_best(h_matrix)
            h_pairs = solve_assignment(
                h_matrix, 0.50, 0.05,
                old_pos=rem_old_tok, new_pos=rem_new_tok, scope=(n_old_cols, n_new_cols),
                old_keys=[old_cores[c] for c in rem_old_tok],
                new_keys=[new_cores[c] for c in rem_new_tok],
                budget=budget, stage="TABLE_COL_ALIGN",
            )
            for i, j in h_pairs:
                oc, nc = rem_old_tok[i], rem_new_tok[j]
                matched_pairs.append((oc, nc))
                header_only_pairs.append((oc, nc))
                used_old.add(oc)
                used_new.add(nc)

    # Pass 2: Remaining unmatched columns by data-row cell-value Jaccard >= 0.50 via quantized L2^2 assignment
    rem_old = [c for c in range(n_old_cols) if c not in used_old]
    rem_new = [c for c in range(n_new_cols) if c not in used_new]
    if rem_old and rem_new and old_data and new_data:
        old_col_sets = [{_norm_cell(r[c]) for r in old_data if r[c].strip()} for c in rem_old]
        new_col_sets = [{_norm_cell(r[c]) for r in new_data if r[c].strip()} for c in rem_new]
        matrix: list[list[float | None]] = []
        for oc, s_o in zip(rem_old, old_col_sets):
            row_scores: list[float | None] = []
            for nc, s_n in zip(rem_new, new_col_sets):
                shared = len(s_o & s_n)
                union = len(s_o) + len(s_n) - shared
                jacc = shared / union if union else 0.0
                labels_disagree = old_labels[oc] and new_labels[nc] and old_labels[oc] != new_labels[nc]
                row_scores.append(jacc if jacc >= 0.50 and (not labels_disagree or shared >= 2) else None)
            matrix.append(row_scores)
        _keep_mutual_best(matrix)
        pairs = solve_assignment(
            matrix,
            0.50,
            0.05,
            old_pos=rem_old,
            new_pos=rem_new,
            scope=(n_old_cols, n_new_cols),
            old_keys=[_norm_cell(old_headers[c] or "") for c in rem_old],
            new_keys=[_norm_cell(new_headers[c] or "") for c in rem_new],
            budget=budget,
            stage="TABLE_COL_ALIGN",
        )
        for i, j in pairs:
            oc, nc = rem_old[i], rem_new[j]
            matched_pairs.append((oc, nc))
            used_old.add(oc)
            used_new.add(nc)

    # Pass 3: Positional anchors can resolve unlabeled columns and columns
    # in a jointly inferred header. Keep other label conflicts unpaired.
    if (matched_pairs or inferred_header) and n_old_cols == n_new_cols and all(oc == nc for oc, nc in matched_pairs):
        for c in range(n_old_cols):
            if c not in used_old and c not in used_new and (inferred_header or not (old_labels[c] and new_labels[c])):
                matched_pairs.append((c, c))
                used_old.add(c)
                used_new.add(c)

    for oc, nc in geometry_pairs:
        if oc in used_old or nc in used_new:
            continue
        # Geometry fills an otherwise unresolved slot. A column whose label
        # points to a different slot is already handled by content matching.
        matched_pairs.append((oc, nc))
        used_old.add(oc)
        used_new.add(nc)

    # Determine MOVED vs MATCHED via weighted LIS on matched_pairs.
    edges = [(oc, nc, 1) for oc, nc in sorted(matched_pairs)]
    stable = weighted_lis(edges, n_old_cols, n_new_cols) if edges else set()

    columns: list[dict] = []
    for oc, nc in sorted(matched_pairs):
        columns.append({
            "old_col": oc,
            "new_col": nc,
            "old_header": old_headers[oc],
            "new_header": new_headers[nc],
            "status": "MATCHED" if (oc, nc) in stable else "MOVED",
        })
    for oc in range(n_old_cols):
        if oc not in used_old:
            columns.append({
                "old_col": oc,
                "new_col": None,
                "old_header": old_headers[oc],
                "new_header": None,
                "status": "DELETED",
            })
    for nc in range(n_new_cols):
        if nc not in used_new:
            columns.append({
                "old_col": None,
                "new_col": nc,
                "old_header": None,
                "new_header": new_headers[nc],
                "status": "ADDED",
            })
    columns.sort(key=lambda item: (
        item["old_col"] if item["old_col"] is not None else 10**6,
        item["new_col"] if item["new_col"] is not None else 10**6,
    ))
    return columns, sorted(header_only_pairs)


def _align_columns(
    old_data: list[list[str]],
    new_data: list[list[str]],
    old_headers: list[str | None],
    new_headers: list[str | None],
    budget: AlignmentBudget,
    *,
    inferred_header: bool = False,
) -> list[dict]:
    """Align columns by labels, cell values, or anchored positions."""
    columns, _ = _align_columns_with_meta(
        old_data, new_data, old_headers, new_headers, budget, inferred_header=inferred_header,
    )
    return columns


def _is_consecutive_sequence(vals: list[str]) -> bool:
    if len(vals) < 2:
        return False
    cleaned = [_norm_cell(v).rstrip(".)") for v in vals]
    if all(v.isdigit() for v in cleaned):
        nums = [int(v) for v in cleaned]
        return nums == list(range(nums[0], nums[0] + len(nums))) and nums[0] in (0, 1)
    if all(v in _ROMAN_VALS for v in cleaned):
        nums = [_ROMAN_VALS[v] for v in cleaned]
        return nums == list(range(1, len(nums) + 1))
    return False


def _is_ordinal_col(col_map: dict, old_data: list[list[str]], new_data: list[list[str]]) -> bool:
    for h in (col_map["old_header"], col_map["new_header"]):
        if h and _ORDINAL_HEADER_RE.match(_norm_cell(h)):
            return True
    oc, nc = col_map["old_col"], col_map["new_col"]
    if oc is not None and nc is not None:
        old_vals = [r[oc] for r in old_data]
        new_vals = [r[nc] for r in new_data]
        if _is_consecutive_sequence(old_vals) and _is_consecutive_sequence(new_vals):
            return True
    return False


def _is_value_col(col_map: dict, old_data: list[list[str]], new_data: list[list[str]]) -> bool:
    """M8-2: Exclude numeric/value/measurement columns unless header matches identifier regex."""
    for h in (col_map["old_header"], col_map["new_header"]):
        if h and _IDENTIFIER_HEADER_RE.match(_norm_cell(h)):
            return False
    oc, nc = col_map["old_col"], col_map["new_col"]
    for data, col_idx in ((old_data, oc), (new_data, nc)):
        if col_idx is None or not data:
            continue
        non_empty = [r[col_idx] for r in data if r[col_idx].strip()]
        if not non_empty:
            continue
        # Sample up to first 32 non-empty rows for O(1) bounded classification on 300-row tables.
        sample = non_empty[:32]
        val_cnt = sum(1 for c in sample if _is_numeric_or_value_cell(c))
        if val_cnt / len(sample) >= 0.50:
            return True
    return False


def _negative_number(value: str) -> bool:
    return (
        (value.startswith(("-", "−", "–")) or (value.startswith("(") and value.endswith(")")))
        and bool(_PURE_NUM_RE.fullmatch(value))
    )


@lru_cache(maxsize=8192)
def _folded_cell_tokens(value: str) -> frozenset[str]:
    decomposed = unicodedata.normalize("NFD", value.casefold()).replace("đ", "d")
    folded = "".join(c for c in decomposed if not unicodedata.combining(c))
    return frozenset(folded.split())


def _cell_token_similarity(left: str, right: str) -> float:
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    if _PURE_NUM_RE.fullmatch(left) or _PURE_NUM_RE.fullmatch(right):
        return 0.0
    lt, rt = set(left.split()), set(right.split())
    if not lt or not rt:
        return 0.0
    sim = len(lt & rt) / len(lt | rt)
    if sim <= 0.50 and (not left.isascii() or not right.isascii()):
        lf, rf = _folded_cell_tokens(left), _folded_cell_tokens(right)
        if lf and lf == rf:
            return 1.0
        if sim < 0.50 and lf and rf:
            sim = max(sim, len(lf & rf) / len(lf | rf))
    return sim if sim >= 0.50 else 0.0


def _identifying_cols_conflict_completely(
    old_row: tuple[str, ...] | dict[int, str],
    new_row: tuple[str, ...] | dict[int, str],
    check_cols: set[int] | list[int],
) -> bool:
    if not check_cols:
        return False
    has_both = False
    for c in check_cols:
        ov = old_row[c] if isinstance(old_row, tuple) else old_row.get(c, "")
        nv = new_row[c] if isinstance(new_row, tuple) else new_row.get(c, "")
        if not ov and not nv:
            continue
        if ov and nv:
            has_both = True
            sim = 1.0 if ov == nv else _cell_token_similarity(ov, nv)
            if sim > 0.0:
                return False
    return has_both


def _is_header_only_ambiguous_column(
    oc: int,
    nc: int,
    old_header: str | None,
    new_header: str | None,
    old_data: list[list[str]],
    new_data: list[list[str]],
) -> bool:
    """True when a column paired only by header label has populated bodies that share nothing."""
    old_vals = _distinct_col_values_in_order(old_data, oc)
    new_vals = _distinct_col_values_in_order(new_data, nc)
    if not old_vals or not new_vals:
        return False
    if _is_consecutive_sequence([r[oc] for r in old_data]) and _is_consecutive_sequence([r[nc] for r in new_data]):
        return False
    new_lookup = set(new_vals)
    if any(val in new_lookup for val in old_vals):
        return False
    old_sample = old_vals[:_COL_EVIDENCE_SAMPLE_LIMIT]
    new_sample = new_vals[:_COL_EVIDENCE_SAMPLE_LIMIT]
    if any(
        _cell_token_similarity(ov, nv) >= _COL_TOKEN_SIMILARITY_MIN
        for ov in old_sample
        for nv in new_sample
    ):
        return False
    is_generic = _is_non_identifying_header(old_header) or _is_non_identifying_header(new_header)
    if not is_generic and _is_pure_numeric_sample(old_vals) and _is_pure_numeric_sample(new_vals):
        return False
    return True


def _classify_identifying_cols(
    aligned_cols: list[dict],
    eligible: list[int],
    old: list[tuple[str, ...]],
    new: list[tuple[str, ...]],
) -> tuple[set[int], set[int], set[int]]:
    """Return (identifier_cols, identifying_cols, non_identifying_cols) over aligned_cols indices."""
    identifier_cols: set[int] = set()
    label_cols: set[int] = set()
    non_id_cols: set[int] = set()
    for k in eligible:
        raw_headers = [h for h in (aligned_cols[k]["old_header"], aligned_cols[k]["new_header"]) if h]
        headers = [_norm_cell(h) for h in raw_headers]
        if any(_IDENTIFIER_HEADER_RE.match(h) for h in headers):
            identifier_cols.add(k)
        elif any(_is_non_identifying_header(h) for h in raw_headers):
            non_id_cols.add(k)
        elif any(_LABEL_HEADER_RE.match(h) for h in headers):
            label_cols.add(k)

    identifying_cols = identifier_cols | label_cols
    if not identifier_cols and len(label_cols) > 1:
        # A sparse label can anchor physical subrows even when it also
        # appears on standalone section banners.
        def nested_labels(rows):
            values = {col: {i for i, row in enumerate(rows) if row[col]} for col in label_cols}
            banners = {i for i, row in enumerate(rows) if sum(bool(value) for value in row) == 1}
            return {(label, detail) for label in label_cols for detail in label_cols
                    if len(values[label]) < len(values[detail])
                    and values[label] & values[detail]
                    and values[label] - values[detail] <= banners}

        identifying_cols -= {detail for _, detail in nested_labels(old) & nested_labels(new)}
    if not identifying_cols:
        candidates = [k for k in eligible if k not in non_id_cols]
        if candidates:
            unique_cands = []
            for k in candidates:
                o_vals = [r[k] for r in old if r[k]]
                n_vals = [r[k] for r in new if r[k]]
                o_uniq = len(set(o_vals)) == len(o_vals) if len(o_vals) >= 2 else False
                n_uniq = len(set(n_vals)) == len(n_vals) if len(n_vals) >= 2 else False
                if o_uniq and n_uniq:
                    unique_cands.append(k)
            identifying_cols = {unique_cands[0]} if unique_cands else {candidates[0]}
    return identifier_cols, identifying_cols, non_id_cols


def _business_key_pairs(
    old,
    new,
    key_idxs,
    evidence_cols,
    old_frequency,
    new_frequency,
    *,
    is_identifier: bool = False,
    variable_cols: set[int] | None = None,
    identifying_cols: set[int] | None = None,
    label_key: bool = False,
    ordinal_cols: set[int] | None = None,
):
    variable_cols = variable_cols or set()
    identifying_cols = identifying_cols or set()
    id_evidence_cols = [c for c in evidence_cols if c in identifying_cols]

    def groups(rows):
        result = defaultdict(list)
        for i, row in enumerate(rows):
            key = tuple(row[k] for k in key_idxs)
            if all(key):
                result[key].append(i)
        return result

    old_groups, new_groups = groups(old), groups(new)
    ordinal_cols = sorted(ordinal_cols or ())

    def ordinal_occurrences(rows, group):
        result = defaultdict(list)
        for idx in group:
            key = tuple(rows[idx][col].rstrip(".)") for col in ordinal_cols)
            if all(value and any(ch.isalnum() for ch in value) for value in key):
                result[key].append(idx)
        return result

    pairs = []
    for key, old_group in old_groups.items():
        new_group = new_groups.get(key)
        if not new_group:
            continue
        if len(old_group) == len(new_group) == 1:
            oi0, ni0 = old_group[0], new_group[0]
            if not is_identifier and _identifying_cols_conflict_completely(old[oi0], new[ni0], id_evidence_cols):
                continue
            # Non-identifier singleton key groups require at least one agreeing
            # non-key evidence cell when evidence columns exist. A unique, exactly equal
            # value in a header-labelled item/description column is itself row evidence.
            if (is_identifier or label_key or not evidence_cols
                    or any(old[oi0][c] and old[oi0][c] == new[ni0][c] for c in evidence_cols)):
                pairs.append((oi0, ni0))
            continue

        def occurrences(rows, group):
            buckets = defaultdict(deque)
            for i in group:
                fingerprint = tuple(rows[i][k] for k in evidence_cols)
                if any(fingerprint):
                    buckets[fingerprint].append(i)
            return buckets

        # Equal evidence fingerprints can pair by occurrence. An insertion or
        # deletion among indistinguishable occurrences leaves the bucket unresolved.
        old_buckets, new_buckets = occurrences(old, old_group), occurrences(new, new_group)
        used_old, used_new = set(), set()
        for fingerprint, old_occ in old_buckets.items():
            new_occ = new_buckets.get(fingerprint, ())
            if len(old_occ) == len(new_occ):
                pairs.extend(zip(old_occ, new_occ))
                used_old.update(old_occ)
                used_new.update(new_occ)

        def distinguish(rows, group):
            evidence = defaultdict(list)
            for i in group:
                for col in evidence_cols:
                    value = rows[i][col]
                    if value:
                        evidence[(col, value)].append(i)
                    # A uniquely signed numeric field can distinguish a credit
                    # from charges when the amount itself is edited.
                    if _negative_number(value):
                        evidence[(col, None)].append(i)
            return evidence

        old_evidence = distinguish(old, old_group)
        new_evidence = distinguish(new, new_group)
        support = Counter()
        distinctive = set()
        textual_identity = set()
        for (col, value), oi in old_evidence.items():
            ni = new_evidence.get((col, value), ())
            if len(oi) == len(ni) == 1 and oi[0] not in used_old and ni[0] not in used_new:
                i, j = oi[0], ni[0]
                if _identifying_cols_conflict_completely(old[i], new[j], id_evidence_cols):
                    continue
                pair = i, j
                if value is None:
                    # A matching negative sign alone cannot pair unrelated credits;
                    # require corroborating non-key agreement without an uncorroborated
                    # textual conflict.
                    agreeing = [c for c in evidence_cols if old[i][c] and old[i][c] == new[j][c]]
                    if not agreeing:
                        continue
                    has_var_agree = any(c in variable_cols for c in agreeing)
                    has_text_conflict = any(
                        old[i][c] and new[j][c] and old[i][c] != new[j][c]
                        and not _PURE_NUM_RE.fullmatch(old[i][c])
                        and not _PURE_NUM_RE.fullmatch(new[j][c])
                        for c in evidence_cols
                    )
                    if not has_var_agree and has_text_conflict:
                        continue
                    support[pair] += 1
                    distinctive.add(pair)
                else:
                    support[pair] += 1
                    if old_frequency[col][value] == new_frequency[col][value] == 1:
                        distinctive.add(pair)
                        if not _PURE_NUM_RE.fullmatch(value):
                            textual_identity.add(pair)
                    elif not _PURE_NUM_RE.fullmatch(value):
                        # Unique non-numeric value within this key group makes (key, value)
                        # globally unique; accept when corroborated by another agreeing column,
                        # without bypassing the sign-flip guard.
                        agree_cnt = sum(bool(old[i][c] and old[i][c] == new[j][c]) for c in evidence_cols)
                        if agree_cnt >= 2:
                            distinctive.add(pair)
        old_best, new_best = defaultdict(set), defaultdict(set)
        for (i, j), count in support.items():
            if count < 2 and (i, j) not in distinctive:
                continue
            # A shared quantity or unit alone cannot identify an edited credit
            # as a charge in a duplicate-key bucket.
            if (i, j) not in textual_identity and any(
                _PURE_NUM_RE.fullmatch(old[i][col]) and _PURE_NUM_RE.fullmatch(new[j][col])
                and _negative_number(old[i][col]) != _negative_number(new[j][col])
                for col in evidence_cols
            ):
                continue
            old_best[i].add(j)
            new_best[j].add(i)
        for i, candidates in old_best.items():
            if len(candidates) == 1:
                j = next(iter(candidates))
                if new_best[j] == {i}:
                    pairs.append((i, j))
                    used_old.add(i)
                    used_new.add(j)
        if ordinal_cols:
            # Resolve the remaining duplicate keys using ordinals unique
            # within the entire key group on each side.
            old_ordinals = ordinal_occurrences(old, old_group)
            new_ordinals = ordinal_occurrences(new, new_group)
            for ordinal, old_occ in old_ordinals.items():
                new_occ = new_ordinals.get(ordinal, ())
                if len(old_occ) == len(new_occ) == 1:
                    i, j = old_occ[0], new_occ[0]
                    if (i not in used_old and j not in used_new
                            and not _identifying_cols_conflict_completely(old[i], new[j], id_evidence_cols)):
                        pairs.append((i, j))
    return pairs


def _select_business_key(
    aligned_cols: list[dict],
    old_data: list[list[str]],
    new_data: list[list[str]],
) -> tuple[list[int], set[int], set[int], list[tuple[int, int]], set[int], set[int]]:
    """Select a supported one- or two-column business key and its evidenced row pairs."""
    ordinal_idxs: set[int] = set()
    value_idxs: set[int] = set()
    eligible: list[int] = []
    for idx, cm in enumerate(aligned_cols):
        if _is_ordinal_col(cm, old_data, new_data):
            ordinal_idxs.add(idx)
            continue
        if _is_value_col(cm, old_data, new_data):
            value_idxs.add(idx)
            continue
        eligible.append(idx)

    if not eligible or not old_data or not new_data:
        return [], ordinal_idxs, value_idxs, [], set(), set()

    def normalized(data, side):
        return [tuple(_norm_cell(row[cm[f"{side}_col"]]) for cm in aligned_cols) for row in data]

    old, new = normalized(old_data, "old"), normalized(new_data, "new")
    old_frequency = [Counter(values) for values in zip(*old)]
    new_frequency = [Counter(values) for values in zip(*new)]
    identifier_cols, identifying_cols, non_id_cols = _classify_identifying_cols(aligned_cols, eligible, old, new)
    variable_all = {
        k for k in range(len(aligned_cols))
        if len(old_frequency[k].keys() - {""}) > 1 or len(new_frequency[k].keys() - {""}) > 1
    }
    variable = variable_all & set(eligible)
    header_labelled = {
        k for k in identifying_cols
        if any(h and (_IDENTIFIER_HEADER_RE.match(_norm_cell(h)) or _LABEL_HEADER_RE.match(_norm_cell(h)))
               for h in (aligned_cols[k]["old_header"], aligned_cols[k]["new_header"]))
    }
    best_score = None
    selected, selected_pairs = (), []
    capped = eligible[:6]
    keys = [(k,) for k in eligible]
    keys.extend((k, j) for i, k in enumerate(capped) for j in capped[i + 1:])
    for key in keys:
        if identifying_cols and not any(k in identifying_cols for k in key):
            continue
        evidence = [i for i in range(len(aligned_cols)) if i not in key and i not in ordinal_idxs]
        if any(k not in variable for k in key) and len(old) > 1 and len(new) > 1:
            continue
        is_id = len(key) == 1 and key[0] in identifier_cols
        pairs = _business_key_pairs(
            old, new, key, evidence, old_frequency, new_frequency,
            is_identifier=is_id, variable_cols=variable_all, identifying_cols=identifying_cols,
            label_key=len(key) == 1 and key[0] in header_labelled,
            ordinal_cols=ordinal_idxs,
        )
        if not pairs:
            continue
        agree = sum(bool(old[i][k] and old[i][k] == new[j][k]) for i, j in pairs for k in evidence)
        if evidence and not agree:
            continue
        distinct_keys = len({tuple(old[i][k] for k in key) for i, _ in pairs})
        score = (
            is_id,
            agree / len(evidence) if evidence else len(pairs),
            len(pairs),
            distinct_keys,
            -len(key),
        )
        if best_score is None or score > best_score:
            best_score, selected, selected_pairs = score, key, pairs
    return list(selected), ordinal_idxs, value_idxs, selected_pairs, identifying_cols, non_id_cols


def _match_identical_bucket(
    old_occ: list[int],
    new_occ: list[int],
    ordinal_idxs: set[int],
    aligned_cols: list[dict],
    old_data: list[list[str]],
    new_data: list[list[str]],
) -> list[tuple[int, int]]:
    """Pair occurrences of identical non-ordinal rows, using ordinals when present."""
    if len(old_occ) == len(new_occ) or not ordinal_idxs:
        return list(zip(old_occ, new_occ))
    m, n = len(old_occ), len(new_occ)
    k = min(m, n)
    if k == 0:
        return []

    def ord_vals(data, idx, side):
        return tuple(_norm_cell(data[idx][aligned_cols[c][f"{side}_col"]]) for c in sorted(ordinal_idxs))

    def cost(oi: int, nj: int) -> tuple[int, int]:
        ord_diff = 0
        if ordinal_idxs:
            ord_diff = 0 if ord_vals(old_data, oi, "old") == ord_vals(new_data, nj, "new") else 1
        return ord_diff, abs(oi - nj)

    # Bounded monotone DP: pick k pairs (old_occ[a], new_occ[b]) in increasing order with minimum cost.
    if m * n > 256:
        return list(zip(old_occ, new_occ))
    inf = (10**9, 10**9)
    dp = [[inf] * (n + 1) for _ in range(m + 1)]
    take = [[False] * (n + 1) for _ in range(m + 1)]
    for i in range(m + 1):
        for j in range(n + 1):
            if i == 0 or j == 0:
                dp[i][j] = (0, 0) if min(i, j) == 0 else inf
    # Match exact k pairs along the shorter axis.
    if m <= n:
        # Match every old_occ[i] to a strictly increasing new_occ[j]
        dp = [[inf] * (n + 1) for _ in range(m + 1)]
        for j in range(n + 1):
            dp[0][j] = (0, 0)
        for i in range(1, m + 1):
            for j in range(i, n + 1):
                skip = dp[i][j - 1]
                c = cost(old_occ[i - 1], new_occ[j - 1])
                prev = dp[i - 1][j - 1]
                use = (prev[0] + c[0], prev[1] + c[1])
                if use <= skip:
                    dp[i][j] = use
                    take[i][j] = True
                else:
                    dp[i][j] = skip
        res = []
        i, j = m, n
        while i > 0 and j > 0:
            if take[i][j]:
                res.append((old_occ[i - 1], new_occ[j - 1]))
                i -= 1
                j -= 1
            else:
                j -= 1
        res.reverse()
        return res
    else:
        # Match every new_occ[j] to a strictly increasing old_occ[i]
        dp = [[inf] * (n + 1) for _ in range(m + 1)]
        for i in range(m + 1):
            dp[i][0] = (0, 0)
        for j in range(1, n + 1):
            for i in range(j, m + 1):
                skip = dp[i - 1][j]
                c = cost(old_occ[i - 1], new_occ[j - 1])
                prev = dp[i - 1][j - 1]
                use = (prev[0] + c[0], prev[1] + c[1])
                if use <= skip:
                    dp[i][j] = use
                    take[i][j] = True
                else:
                    dp[i][j] = skip
        res = []
        i, j = m, n
        while i > 0 and j > 0:
            if take[i][j]:
                res.append((old_occ[i - 1], new_occ[j - 1]))
                i -= 1
                j -= 1
            else:
                i -= 1
        res.reverse()
        return res


def _align_rows(
    aligned_cols: list[dict],
    key_pairs: list[tuple[int, int]],
    ordinal_idxs: set[int],
    value_idxs: set[int],
    old_data: list[list[str]],
    new_data: list[list[str]],
    budget: AlignmentBudget,
    *,
    identifying_cols: set[int] | None = None,
    non_id_cols: set[int] | None = None,
    numbered_template: bool = False,
    geometry_pairs=(),
) -> tuple[list[tuple[int, int]], set[tuple[int, int]]]:
    """Align by business key, exact row content, then unambiguous content overlap."""
    identifying_cols = identifying_cols or set()
    non_id_cols = non_id_cols or set()
    non_ord_cols = [i for i in range(len(aligned_cols)) if i not in ordinal_idxs]
    content_cols = [i for i in range(len(aligned_cols)) if i not in ordinal_idxs and i not in value_idxs]
    if not content_cols:
        content_cols = non_ord_cols
    text_sim_cols = identifying_cols or {c for c in content_cols if c not in non_id_cols}

    def _is_rowspan_subrow(data: list[list[str]], idx: int, side: str) -> bool:
        if not identifying_cols:
            return False
        row_vals = data[idx]
        if any(row_vals[aligned_cols[c][f"{side}_col"]].strip() for c in identifying_cols):
            return False
        if any(row_vals[aligned_cols[c][f"{side}_col"]].strip() for c in ordinal_idxs):
            return False
        non_empty = [row_vals[aligned_cols[c][f"{side}_col"]].strip() for c in non_ord_cols if row_vals[aligned_cols[c][f"{side}_col"]].strip()]
        if not non_empty or _SUMMARY_ROW_RE.match(non_empty[0]):
            return False
        return True

    def _align_subset(
        cand_old: list[int],
        cand_new: list[int],
        seed_pairs: list[tuple[int, int]],
        *,
        check_id_conflict: bool = True,
    ) -> list[tuple[int, int]]:
        cand_old_set = set(cand_old)
        cand_new_set = set(cand_new)
        sub_matched = [(i, j) for i, j in seed_pairs if i in cand_old_set and j in cand_new_set]
        sub_used_old = {i for i, _ in sub_matched}
        sub_used_new = {j for _, j in sub_matched}

        rem_o = [i for i in cand_old if i not in sub_used_old]
        rem_n = [j for j in cand_new if j not in sub_used_new]
        if rem_o and rem_n and non_ord_cols:
            old_buckets: dict[tuple[str, ...], list[int]] = {}
            new_buckets: dict[tuple[str, ...], list[int]] = {}
            for i in rem_o:
                tup = tuple(_norm_cell(old_data[i][aligned_cols[c]["old_col"]]) for c in non_ord_cols)
                if any(tup):
                    old_buckets.setdefault(tup, []).append(i)
            for j in rem_n:
                tup = tuple(_norm_cell(new_data[j][aligned_cols[c]["new_col"]]) for c in non_ord_cols)
                if any(tup):
                    new_buckets.setdefault(tup, []).append(j)
            for tup, old_occ in old_buckets.items():
                new_occ = new_buckets.get(tup)
                if not new_occ:
                    continue
                for i, j in _match_identical_bucket(old_occ, new_occ, ordinal_idxs, aligned_cols, old_data, new_data):
                    sub_matched.append((i, j))
                    sub_used_old.add(i)
                    sub_used_new.add(j)

        rem_o = [i for i in cand_old if i not in sub_used_old]
        rem_n = [j for j in cand_new if j not in sub_used_new]

        def _run_assignment_step(cols_to_score, *, threshold: float, require_text_sim: bool = False):
            nonlocal rem_o, rem_n
            if not (rem_o and rem_n and cols_to_score
                    and len(rem_o) <= config.MAX_ASSIGNMENT_DIMENSION
                    and len(rem_n) <= config.MAX_ASSIGNMENT_DIMENSION):
                return
            check_cols = set(cols_to_score) | (identifying_cols if check_id_conflict else set())
            old_vals = [
                {c: _norm_cell(old_data[i][aligned_cols[c]["old_col"]])
                 for c in check_cols if old_data[i][aligned_cols[c]["old_col"]].strip()}
                for i in rem_o
            ]
            new_vals = [
                {c: _norm_cell(new_data[j][aligned_cols[c]["new_col"]])
                 for c in check_cols if new_data[j][aligned_cols[c]["new_col"]].strip()}
                for j in rem_n
            ]
            matrix: list[list[float | None]] = []
            for vo in old_vals:
                row_scores: list[float | None] = []
                for vn in new_vals:
                    if check_id_conflict and _identifying_cols_conflict_completely(vo, vn, identifying_cols):
                        row_scores.append(None)
                        continue
                    shared = 0.0
                    step_similarity = 0.0
                    text_sim_ok = not require_text_sim
                    vo_scored = 0
                    vn_scored = 0
                    for c in cols_to_score:
                        ov, nv = vo.get(c, ""), vn.get(c, "")
                        if ov:
                            vo_scored += 1
                        if nv:
                            vn_scored += 1
                        if ov and nv:
                            sim = _cell_token_similarity(ov, nv) if ov != nv else 1.0
                            shared += sim
                            if not check_id_conflict and sim:
                                old_step, new_step = _STEP_PREFIX_RE.match(ov), _STEP_PREFIX_RE.match(nv)
                                if old_step and new_step and old_step[1] == new_step[1]:
                                    step_similarity = _cell_token_similarity(
                                        ov[old_step.end():], nv[new_step.end():],
                                    )
                            if require_text_sim and c in text_sim_cols and sim >= 0.50:
                                text_sim_ok = True
                    denom = vo_scored + vn_scored - shared
                    jacc = (shared / denom) if denom > 0 else 0.0
                    # One populated cell already has a token similarity.
                    # Also consider the text after an agreeing step number.
                    if vo_scored == vn_scored == 1:
                        jacc = max(shared, step_similarity)
                    row_scores.append(jacc if text_sim_ok and jacc >= threshold else None)
                matrix.append(row_scores)
            _keep_mutual_best(matrix)
            pairs = solve_assignment(matrix, threshold, 0.05, budget=budget, stage="TABLE_ROW_ALIGN")
            for ii, jj in pairs:
                sub_matched.append((rem_o[ii], rem_n[jj]))
                sub_used_old.add(rem_o[ii])
                sub_used_new.add(rem_n[jj])
            rem_o = [i for i in cand_old if i not in sub_used_old]
            rem_n = [j for j in cand_new if j not in sub_used_new]

        _run_assignment_step(content_cols, threshold=0.50)
        if rem_o and rem_n and value_idxs and content_cols != non_ord_cols:
            _run_assignment_step(non_ord_cols, threshold=0.60, require_text_sim=True)
        return sub_matched

    old_is_sub = [_is_rowspan_subrow(old_data, i, "old") for i in range(len(old_data))]
    new_is_sub = [_is_rowspan_subrow(new_data, j, "new") for j in range(len(new_data))]
    has_attached_subs = (
        (any(old_is_sub) and not old_is_sub[0])
        or (any(new_is_sub) and not new_is_sub[0])
    )
    if has_attached_subs:
        old_anchors: list[int] = []
        old_subs: dict[int, list[int]] = defaultdict(list)
        cur_o_anc = None
        for i, is_sub in enumerate(old_is_sub):
            if is_sub and cur_o_anc is not None:
                old_subs[cur_o_anc].append(i)
            else:
                old_anchors.append(i)
                cur_o_anc = i
        new_anchors: list[int] = []
        new_subs: dict[int, list[int]] = defaultdict(list)
        cur_n_anc = None
        for j, is_sub in enumerate(new_is_sub):
            if is_sub and cur_n_anc is not None:
                new_subs[cur_n_anc].append(j)
            else:
                new_anchors.append(j)
                cur_n_anc = j
        matched = _align_subset(old_anchors, new_anchors, key_pairs, check_id_conflict=True)
        for oi_anc, nj_anc in list(matched):
            if old_subs.get(oi_anc) and new_subs.get(nj_anc):
                matched.extend(_align_subset(old_subs[oi_anc], new_subs[nj_anc], [], check_id_conflict=False))
    else:
        matched = _align_subset(list(range(len(old_data))), list(range(len(new_data))), key_pairs, check_id_conflict=True)

    # Step 3c: Summary/total rows ("Tổng cộng ...") pair by an identical, side-unique label even when
    # every amount changed (the label is the row identity; the amounts are reported as cell edits).
    used_old_s = {i for i, _ in matched}
    used_new_s = {j for _, j in matched}

    def _summary_label(data: list[list[str]], idx: int, side: str) -> str | None:
        first = next((data[idx][cm[f"{side}_col"]].strip() for cm in aligned_cols
                      if data[idx][cm[f"{side}_col"]].strip()), "")
        return _norm_cell(first) if first and _SUMMARY_ROW_RE.match(first) else None

    old_sum: dict[str, list[int]] = defaultdict(list)
    new_sum: dict[str, list[int]] = defaultdict(list)
    for i in range(len(old_data)):
        lbl = _summary_label(old_data, i, "old")
        if lbl:
            old_sum[lbl].append(i)
    for j in range(len(new_data)):
        lbl = _summary_label(new_data, j, "new")
        if lbl:
            new_sum[lbl].append(j)
    for lbl, o_list in old_sum.items():
        n_list = new_sum.get(lbl, [])
        if (len(o_list) == len(n_list) == 1 and o_list[0] not in used_old_s
                and n_list[0] not in used_new_s):
            matched.append((o_list[0], n_list[0]))

    # Step 4: Section-scoped ordinal slot pairing for blank bid-form template rows
    # (one side has a clean ordinal and ALL non-ordinal cells blank, matched within LIS section bounds).
    if ordinal_idxs and non_ord_cols:
        used_old = {i for i, _ in matched}
        used_new = {j for _, j in matched}
        ord_sorted = sorted(ordinal_idxs)

        def _ord_key(data: list[list[str]], idx: int, side: str) -> tuple[str, ...] | None:
            raw = (_norm_cell(data[idx][aligned_cols[c][f"{side}_col"]]) for c in ord_sorted)
            vals = tuple(value.rstrip(".)") or value for value in raw)
            return vals if any(vals) else None

        def _is_blank_ord_slot(data: list[list[str]], idx: int, side: str) -> bool:
            return _ord_key(data, idx, side) is not None and all(
                not data[idx][aligned_cols[c][f"{side}_col"]].strip() for c in non_ord_cols
            )

        has_blank_slot = any(_is_blank_ord_slot(old_data, i, "old") for i in range(len(old_data)) if i not in used_old) or any(
            _is_blank_ord_slot(new_data, j, "new") for j in range(len(new_data)) if j not in used_new
        )
        if has_blank_slot or numbered_template:
            matched_sorted = sorted(matched)
            lis_anchors = sorted(weighted_lis([(i, j, 1) for i, j in matched_sorted], len(old_data), len(new_data))) if matched_sorted else []
            bounds = [(-1, -1), *lis_anchors, (len(old_data), len(new_data))]
            for (o_lo, n_lo), (o_hi, n_hi) in zip(bounds, bounds[1:]):
                sec_o = [i for i in range(o_lo + 1, o_hi) if i not in used_old]
                sec_n = [j for j in range(n_lo + 1, n_hi) if j not in used_new]
                if not sec_o or not sec_n:
                    continue
                o_by_ord: dict[tuple[str, ...], list[int]] = defaultdict(list)
                n_by_ord: dict[tuple[str, ...], list[int]] = defaultdict(list)
                for i in sec_o:
                    ok = _ord_key(old_data, i, "old")
                    if ok is not None:
                        o_by_ord[ok].append(i)
                for j in sec_n:
                    nk = _ord_key(new_data, j, "new")
                    if nk is not None:
                        n_by_ord[nk].append(j)
                form_slots = []
                blank_slots = []
                for ok, o_list in o_by_ord.items():
                    n_list = n_by_ord.get(ok, ())
                    if len(o_list) == len(n_list) == 1:
                        oi0, nj0 = o_list[0], n_list[0]
                        old_blank = _is_blank_ord_slot(old_data, oi0, "old")
                        new_blank = _is_blank_ord_slot(new_data, nj0, "new")
                        # Punctuation placeholders only identify another
                        # blank slot with the same marker in this section.
                        clean_ordinal = all(not value or any(ch.isalnum() for ch in value) for value in ok)
                        if (old_blank and new_blank) or (clean_ordinal and (old_blank or new_blank)):
                            matched.append((oi0, nj0))
                            used_old.add(oi0)
                            used_new.add(nj0)
                            blank_slots.append((oi0, nj0))
                        elif numbered_template and len(ok) == 1 and ok[0].isdecimal():
                            form_slots.append((oi0, nj0))
                # A preprinted template can have a description in each
                # otherwise blank slot. Require an ordered run of agreeing
                # ordinals before using its numbering as identity evidence.
                if form_slots and len(form_slots) + len(blank_slots) >= 2:
                    ordered = sorted([*form_slots, *blank_slots])
                    if all(a[1] < b[1] for a, b in zip(ordered, ordered[1:])):
                        matched.extend(form_slots)

    used_old = {i for i, _ in matched}
    used_new = {j for _, j in matched}
    for i, j in geometry_pairs:
        if i in used_old or j in used_new:
            continue
        # Trailing prose punctuation can differ between cell OCR passes.
        # Keep it in the diff, but let a registered row use the label as evidence.
        agreements = [
            _cell_token_similarity(
                re.sub(r"(?<=[^\W\d_])[.,:;]+$", "", old_data[i][col["old_col"]]),
                re.sub(r"(?<=[^\W\d_])[.,:;]+$", "", new_data[j][col["new_col"]]),
            )
            for col in aligned_cols
            if old_data[i][col["old_col"]].strip() and new_data[j][col["new_col"]].strip()
        ]
        if agreements and max(agreements) >= .5 and sum(agreements) >= .5*len(agreements):
            matched.append((i, j))
            used_old.add(i)
            used_new.add(j)

    matched.sort()
    edges = [(i, j, 1) for i, j in matched]
    stable = weighted_lis(edges, len(old_data), len(new_data)) if edges else set()
    return matched, stable


def _fast_equal_line_lis(
    old_grid: dict,
    new_grid: dict,
    old_text: str,
    new_text: str,
) -> list[tuple[int, int]]:
    """O(R log R) exact-line stable LIS used for whitespace-safe projection even when table_cells overflows."""
    old_rows = old_grid["rows"]
    new_rows = new_grid["rows"]
    old_lines = [old_text[r["span"]["start"] : r["span"]["end"]] for r in old_rows]
    new_lines = [new_text[r["span"]["start"] : r["span"]["end"]] for r in new_rows]
    new_pos: dict[str, list[int]] = {}
    for j, line in enumerate(new_lines):
        new_pos.setdefault(line, []).append(j)
    matched: list[tuple[int, int]] = []
    used_new: set[int] = set()
    for i, line in enumerate(old_lines):
        bucket = new_pos.get(line)
        if bucket:
            j = bucket.pop(0)
            matched.append((i, j))
            used_new.add(j)
    if not matched:
        return []
    stable = weighted_lis([(i, j, 1) for i, j in matched], len(old_rows), len(new_rows))
    return sorted(stable)


def _target_was_renumbered(entity: dict, renumbered_targets: dict[str, str]) -> bool:
    target = entity.get("cross_ref_target")
    if not target or not renumbered_targets:
        return False
    normalized = " ".join(target.upper().split())
    if normalized in renumbered_targets:
        return True
    m_ca = re.search(r"\bKHOẢN\s+\d+(?:\.\d+)?\s+ĐIỀU\s+\d+(?:\.\d+)?", normalized)
    if m_ca and " ".join(m_ca.group(0).split()) in renumbered_targets:
        return True
    m_a = re.search(r"\bĐIỀU\s+\d+(?:\.\d+)?", normalized)
    if m_a and " ".join(m_a.group(0).split()) in renumbered_targets:
        return True
    return False


def _shift_entity_to_node(ent: dict, owner_node: dict, base_offset: int, suffix: str) -> dict:
    s = ent["char_start"] + base_offset
    e = ent["char_end"] + base_offset
    return {
        **ent,
        "entity_id": f"{ent['signal_type'].lower()}-{s}-{e}-{suffix}",
        "char_start": s,
        "char_end": e,
        "raw_text": owner_node["own_text"][s:e],
        "source_evidence": _node_entity_evidence(owner_node, s, e),
    }


def _shift_delta_to_nodes(delta: dict, old_node: dict | None, old_off: int, new_node: dict | None, new_off: int, tag: str) -> dict:
    out = dict(delta)
    if out.get("old_entity") and old_node is not None:
        out["old_entity"] = _shift_entity_to_node(out["old_entity"], old_node, old_off, f"o{tag}")
    if out.get("new_entity") and new_node is not None:
        out["new_entity"] = _shift_entity_to_node(out["new_entity"], new_node, new_off, f"n{tag}")
    return out


class _TableEntityQuotaExceeded(Exception):
    pass


def _diff_single_grid(
    table_index: int,
    old_grid: dict,
    new_grid: dict,
    old_node: dict,
    new_node: dict,
    renumbered_targets: dict[str, str],
    budget: AlignmentBudget,
    per_table_entity_cap: int,
    next_rel_id,
) -> tuple[dict, list[dict], dict, list[tuple[int, int]]]:
    """Evaluate one paired rectangular table grid per M8 Rev 6 + I-M8-1 Parts 1 & 2.

    Returns (TableDiffResult dict, TABLE_ROW_MOVE relations, aggregate summary for owning row,
             stable row index pairs for whitespace-safe word_changes projection).
    """
    old_text = old_node["own_text"]
    new_text = new_node["own_text"]

    # Row intervals can overlap when a merged cell wraps past the next
    # physical row. Evaluate each row using only the text it owns.
    def row_texts(text, grid, cells):
        if _has_overlapping_rows(grid):
            return [" ".join(value for value in row if value) for row in cells]
        return [text[row["span"]["start"]:row["span"]["end"]] for row in grid["rows"]]

    old_cell_texts = [
        [_cell_text(old_text, c) for c in r["cells"]]
        for r in old_grid["rows"]
    ]
    new_cell_texts = [
        [_cell_text(new_text, c) for c in r["cells"]]
        for r in new_grid["rows"]
    ]

    old_multi = _multi_row_header(old_cell_texts)
    new_multi = _multi_row_header(new_cell_texts)

    # Step 1: Conservative refusal check (NEVER excluded from row B3!)
    if (_is_irregular_grid(old_grid, old_cell_texts, 2 if old_multi else 1)
            or _is_irregular_grid(new_grid, new_cell_texts, 2 if new_multi else 1)):
        refused = {
            "table_index": table_index,
            "table_status": "REFUSED_IRREGULAR",
            "has_header": False,
            "key_columns": [],
            "columns": [],
            "rows": [],
            "review_priority": "HIGH",
            "warnings": ["IRREGULAR_TABLE_STRUCTURE", "TABLE_REQUIRES_MANUAL_REVIEW"],
            "needs_review": True,
        }
        summary = {
            "exclude_from_b3": False,
            "priority": "HIGH",
            "warnings": {"IRREGULAR_TABLE_STRUCTURE", "TABLE_REQUIRES_MANUAL_REVIEW"},
            "reasons": {"IRREGULAR_TABLE_STRUCTURE", "TABLE_REQUIRES_MANUAL_REVIEW"},
            "signals": set(),
            "overflow": False,
        }
        return refused, [], summary, []

    # Step 2: Charge isolated table_cells budget (MAX_TABLE_CELLS_TOTAL = 4_000)
    total_cells = len(old_grid["rows"]) * old_grid["col_count"] + len(new_grid["rows"]) * new_grid["col_count"]
    try:
        budget.charge("table_cells", total_cells, "TABLE_DIFF")
    except AlignmentBudgetError:
        stable_fallback = _fast_equal_line_lis(old_grid, new_grid, old_text, new_text)
        overflow_res = {
            "table_index": table_index,
            "table_status": "INCOMPLETE_BUDGET",
            "has_header": False,
            "key_columns": [],
            "columns": [],
            "rows": [],
            "review_priority": "CRITICAL",
            "warnings": ["CRITICAL_PRIORITY_CHANGE", "TABLE_BUDGET_EXCEEDED", "TABLE_REQUIRES_MANUAL_REVIEW"],
            "needs_review": True,
        }
        summary = {
            "exclude_from_b3": True,
            "priority": "CRITICAL",
            "warnings": {"CRITICAL_PRIORITY_CHANGE", "TABLE_BUDGET_EXCEEDED", "TABLE_REQUIRES_MANUAL_REVIEW"},
            "reasons": {"CRITICAL_PRIORITY_CHANGE", "TABLE_BUDGET_EXCEEDED", "TABLE_REQUIRES_MANUAL_REVIEW"},
            "signals": set(),
            "overflow": True,
        }
        return overflow_res, [], summary, stable_fallback

    old_row_texts = row_texts(old_text, old_grid, old_cell_texts)
    new_row_texts = row_texts(new_text, new_grid, new_cell_texts)

    # Step 3: Header detection, column alignment, business key selection, row alignment + Fenwick LIS
    old_geometry = old_grid["delimiter"] == "PDF_GEOMETRY"
    new_geometry = new_grid["delimiter"] == "PDF_GEOMETRY"
    inferred_header = False
    if old_geometry or new_geometry:
        # Require a header anchor before inferring labels in a PDF fragment.
        old_start = _geometry_header_depth(old_cell_texts) if old_geometry else (
            2 if old_multi else int(_detect_header(old_cell_texts, old_cell_texts))
        )
        new_start = _geometry_header_depth(new_cell_texts) if new_geometry else (
            2 if new_multi else int(_detect_header(new_cell_texts, new_cell_texts))
        )
        paired_depths = _paired_geometry_header_depths(old_cell_texts, old_start, new_cell_texts, new_start)
        inferred_header = paired_depths != (old_start, new_start)
        old_start, new_start = paired_depths
    else:
        has_header = old_multi or new_multi or _detect_header(old_cell_texts, new_cell_texts)
        old_start = 2 if old_multi else int(_detect_header(old_cell_texts, old_cell_texts) if new_multi else has_header)
        new_start = 2 if new_multi else int(_detect_header(new_cell_texts, new_cell_texts) if old_multi else has_header)
    has_header = bool(old_start or new_start)
    old_data = old_cell_texts[old_start:]
    new_data = new_cell_texts[new_start:]
    old_headers = _column_headers(old_cell_texts, old_start)
    new_headers = _column_headers(new_cell_texts, new_start)
    col_geometry, row_geometry = _registered_ocr_axes(old_grid, new_grid)
    if not has_header:
        # A headerless fragment may contain successive rows of the same
        # template. Leave their identity to the content matcher.
        row_geometry = ()
    columns, header_only_pairs = _align_columns_with_meta(
        old_data, new_data, old_headers, new_headers, budget, inferred_header=inferred_header,
        geometry_pairs=col_geometry,
    )
    has_ambiguous_col = any(
        _is_header_only_ambiguous_column(
            oc, nc, old_headers[oc], new_headers[nc], old_data, new_data,
        )
        for oc, nc in header_only_pairs
    )
    aligned_cols = [c for c in columns if c["old_col"] is not None and c["new_col"] is not None]
    aligned_runs: list[list[tuple[int, int]]] = []
    for c in aligned_cols:
        oc, nc = c["old_col"], c["new_col"]
        if not aligned_runs or aligned_runs[-1][-1] != (oc - 1, nc - 1):
            aligned_runs.append([])
        aligned_runs[-1].append((oc, nc))
    same_column_layout = (len(aligned_cols) == old_grid["col_count"] == new_grid["col_count"]
                          and len(aligned_runs) == 1)
    old_unpaired = {c["old_col"] for c in columns if c["new_col"] is None}
    new_unpaired = {c["new_col"] for c in columns if c["old_col"] is None}
    separators = {"PDF_GEOMETRY": " ", "TAB": "\t", "PIPE": " | "}
    old_sep = separators[old_grid["delimiter"]]
    new_sep = separators[new_grid["delimiter"]]
    key_idxs, ordinal_idxs, value_idxs, key_pairs, identifying_cols, non_id_cols = _select_business_key(
        aligned_cols, old_data, new_data,
    )
    key_old_cols = [aligned_cols[k]["old_col"] for k in key_idxs]
    numbered_template = False
    if (old_geometry and new_geometry and len(aligned_cols) >= min(old_grid["col_count"], new_grid["col_count"]) - 1
            and _has_numbered_form_header(old_cell_texts, old_start)
            and _has_numbered_form_header(new_cell_texts, new_start)):
        numbered_template = _is_sparse_form_template(old_data) != _is_sparse_form_template(new_data)
    matched_data, stable_data = _align_rows(
        aligned_cols, key_pairs, ordinal_idxs, value_idxs, old_data, new_data, budget,
        identifying_cols=identifying_cols, non_id_cols=non_id_cols, numbered_template=numbered_template,
        geometry_pairs=[(i-old_start, j-new_start) for i, j in row_geometry if i >= old_start and j >= new_start],
    )

    # Full grid stable row index pairs for whitespace-safe word_changes projection
    stable_grid_rows: list[tuple[int, int]] = []
    stable_grid_rows.extend((i, i) for i in range(min(old_start, new_start)))
    for or_d, nr_d in sorted(stable_data):
        stable_grid_rows.append((or_d + old_start, nr_d + new_start))

    # Isolated per-table entity quota helper (R4-M8-4 + I-M8-1 Part 2)
    table_ents_used = 0

    def charge_table_entities(count: int) -> None:
        nonlocal table_ents_used
        if count <= 0:
            return
        if table_ents_used + count > per_table_entity_cap:
            raise _TableEntityQuotaExceeded("per-table entity cap exceeded")
        budget.charge("table_entities", count, "TABLE_DIFF")
        table_ents_used += count

    def extract_seg_entities(seg_text: str) -> list[dict]:
        stub = {"node_id": "tseg", "own_text": seg_text, "body_offset": 0, "source_segments": []}
        ents = extract_entities(stub, None)
        charge_table_entities(len(ents))
        return ents

    def eval_changed_segment(old_seg: str, new_seg: str) -> tuple[str, set[str], set[str], set[str], list[dict], list[dict]]:
        old_e = extract_seg_entities(old_seg)
        new_e = extract_seg_entities(new_seg)
        ops = diff_words(old_seg, new_seg)
        deltas = pair_entities(old_e, new_e, ops)
        classified = classify_pair("MODIFIED", "CLAUSE", None, [], deltas, old_e, new_e)
        guard = symmetric_unexplained_changes(old_seg, 0, new_seg, 0, ops, deltas)
        prio = classified["review_priority"]
        warns = set(classified["warnings"]) | set(guard)
        reasons = set(classified["review_reasons"]) | set(guard)
        sigs = set(classified["semantic_signals"])
        if guard:
            prio = max_priority(prio, "HIGH")
        if prio == "CRITICAL":
            warns.add("CRITICAL_PRIORITY_CHANGE")
            reasons.add("CRITICAL_PRIORITY_CHANGE")
        return prio, warns, reasons, sigs, deltas, ops

    def eval_unpaired_segment(seg_text: str, side: str) -> tuple[str, set[str], set[str], set[str], list[dict]]:
        """N6-2: Always pass node_type='CLAUSE' (never 'ARTICLE') for added/deleted table lines & cells."""
        ents = extract_seg_entities(seg_text)
        op = (
            [{"type": "delete", "old_span": {"start": 0, "end": len(seg_text)}, "new_span": None}]
            if side == "old" and seg_text
            else ([{"type": "insert", "old_span": None, "new_span": {"start": 0, "end": len(seg_text)}}] if seg_text else [])
        )
        deltas = pair_entities(ents, [], op) if side == "old" else pair_entities([], ents, op)
        cat = "DELETED" if side == "old" else "ADDED"
        classified = classify_pair(cat, "CLAUSE", None, [], deltas, ents if side == "old" else [], ents if side == "new" else [])
        prio = max_priority("HIGH", classified["review_priority"])
        warns = set(classified["warnings"]) | {"TABLE_REQUIRES_MANUAL_REVIEW"}
        reasons = set(classified["review_reasons"]) | {"TABLE_REQUIRES_MANUAL_REVIEW"}
        sigs = set(classified["semantic_signals"])
        if prio == "CRITICAL":
            warns.add("CRITICAL_PRIORITY_CHANGE")
            reasons.add("CRITICAL_PRIORITY_CHANGE")
        return prio, warns, reasons, sigs, deltas

    def structural_context(cells: list[str], unpaired: set[int], sep: str) -> tuple[str, list[dict]]:
        """Keep entities that depend on both a matched and an added/deleted column."""
        line = sep.join(cells)
        if not any(cells[i] for i in unpaired):
            return line, []
        spans = {True: [], False: []}
        start = 0
        for i, cell in enumerate(cells):
            end = start + len(cell)
            if cell:
                spans[i in unpaired].append((start, end))
            start = end + len(sep)
        entities = [entity for entity in extract_seg_entities(line)
                    if all(any(start < entity["char_end"] and entity["char_start"] < end for start, end in ranges)
                           for ranges in spans.values())]
        return line, entities

    def scan_line_crossref_and_ambiguity(line_text: str, *, line_changed: bool) -> tuple[str, set[str], set[str], set[str]]:
        """R5-M8-1 step (f): Retain cross-ref & ambiguity on EVERY grid line (changed or unchanged);
        unchanged lines without cross-refs or ambiguities charge 0 table_entities!"""
        stub = {"node_id": "tline", "own_text": line_text, "body_offset": 0, "source_segments": []}
        ents = extract_entities(stub, None)
        relevant = [e for e in ents if e["signal_type"] == "CROSS_REF" or e.get("is_ambiguous")]
        if not relevant:
            return "LOW", set(), set(), set()
        charge_table_entities(len(relevant))
        prio = "LOW"
        warns: set[str] = set()
        reasons: set[str] = set()
        sigs: set[str] = set()
        for e in relevant:
            if e["signal_type"] == "CROSS_REF":
                if e.get("evidence_scope") == "UNRESOLVED":
                    warns.update({"UNRESOLVED_CROSS_REFERENCE", "AMBIGUOUS_ENTITY"})
                    reasons.update({"UNRESOLVED_CROSS_REFERENCE", "AMBIGUOUS_ENTITY"})
                    prio = max_priority(prio, "HIGH")
                if _target_was_renumbered(e, renumbered_targets):
                    warns.add("INTERNAL_CROSS_REFERENCE_RISK")
                    reasons.add("INTERNAL_CROSS_REFERENCE_RISK")
                    sigs.add("INTERNAL_CROSS_REFERENCE_RISK")
                    prio = max_priority(prio, "HIGH")
            elif e.get("is_ambiguous"):
                warns.add("AMBIGUOUS_ENTITY")
                reasons.add("AMBIGUOUS_ENTITY")
                prio = max_priority(prio, "HIGH")
        return prio, warns, reasons, sigs

    # Priority-first §2.3 steps (a)-(f) wrapped for I-M8-1 Part 2 + R4-M8-4 overflow isolation!
    header_prio = "LOW"
    header_warns: set[str] = set()
    header_reasons: set[str] = set()
    header_signals: set[str] = set()
    col_prio = "LOW"
    col_warns: set[str] = set()
    col_reasons: set[str] = set()
    col_signals: set[str] = set()
    table_own_warns: set[str] = set()
    table_base_prio = "LOW"
    all_signals: set[str] = set()
    all_reasons: set[str] = set()
    if has_ambiguous_col:
        table_base_prio = max_priority(table_base_prio, "HIGH")
        table_own_warns.add(COLUMN_ALIGNMENT_AMBIGUOUS)
        all_reasons.add(COLUMN_ALIGNMENT_AMBIGUOUS)
    row_diffs: list[dict] = []
    row_move_rels: list[dict] = []
    overflowed = False

    try:
        # Step (a): Changed header cells (R4-M8-1) + changed header whole-line floor (R5-M8-1)
        if has_header:
            for cm in aligned_cols:
                oh, nh = cm["old_header"] or "", cm["new_header"] or ""
                if oh != nh:
                    p, w, r, s, _, _ = eval_changed_segment(oh, nh)
                    header_prio = max_priority(header_prio, p)
                    header_warns |= w
                    header_reasons |= r
                    header_signals |= s
            def header_text(text, grid, depth):
                if not depth:
                    return ""
                rows = grid["rows"]
                return text[rows[0]["span"]["start"]:rows[depth - 1]["span"]["end"]]

            old_hline = header_text(old_text, old_grid, old_start)
            new_hline = header_text(new_text, new_grid, new_start)
            if old_hline != new_hline:
                p, w, r, s, _, _ = eval_changed_segment(old_hline, new_hline)
                header_prio = max_priority(header_prio, p)
                header_warns |= w
                header_reasons |= r
                header_signals |= s
            # Step (f) on header lines
            for hline in (old_hline, new_hline):
                p, w, r, s = scan_line_crossref_and_ambiguity(hline, line_changed=(old_hline != new_hline))
                header_prio = max_priority(header_prio, p)
                header_warns |= w
                header_reasons |= r
                header_signals |= s

        # Repeated panel headers on page 2+ (joined PDF_GEOMETRY panels)
        old_rh_spans = _repeated_panel_header_spans(old_grid)
        new_rh_spans = _repeated_panel_header_spans(new_grid)
        for o_hs, n_hs in zip(old_rh_spans, new_rh_spans):
            old_rh = old_text[o_hs[0]:o_hs[1]].strip()
            new_rh = new_text[n_hs[0]:n_hs[1]].strip()
            if old_rh != new_rh:
                p, w, r, s, _, _ = eval_changed_segment(old_rh, new_rh)
                header_prio = max_priority(header_prio, p)
                header_warns |= w
                header_reasons |= r
                header_signals |= s
            for rh in (old_rh, new_rh) if old_rh != new_rh else (old_rh,):
                if rh:
                    p, w, r, s = scan_line_crossref_and_ambiguity(rh, line_changed=(old_rh != new_rh))
                    header_prio = max_priority(header_prio, p)
                    header_warns |= w
                    header_reasons |= r
                    header_signals |= s
        for extra_spans, src_text in (
            (old_rh_spans[len(new_rh_spans):], old_text),
            (new_rh_spans[len(old_rh_spans):], new_text),
        ):
            for hs in extra_spans:
                rh = src_text[hs[0]:hs[1]].strip()
                if rh:
                    p, w, r, s = scan_line_crossref_and_ambiguity(rh, line_changed=False)
                    header_prio = max_priority(header_prio, p)
                    header_warns |= w
                    header_reasons |= r
                    header_signals |= s

        # Step (b): ADDED / DELETED columns (R4-M8-1)
        for cm in columns:
            if cm["status"] == "DELETED" and cm["old_col"] is not None:
                table_base_prio = max_priority(table_base_prio, "HIGH")
                col_warns.add("TABLE_REQUIRES_MANUAL_REVIEW")
                col_reasons.add("TABLE_REQUIRES_MANUAL_REVIEW")
                oc = cm["old_col"]
                for r_vals in old_cell_texts:
                    if r_vals[oc].strip():
                        p, w, r, s, _ = eval_unpaired_segment(r_vals[oc], "old")
                        col_prio = max_priority(col_prio, p)
                        col_warns |= w
                        col_reasons |= r
                        col_signals |= s
            elif cm["status"] == "ADDED" and cm["new_col"] is not None:
                table_base_prio = max_priority(table_base_prio, "HIGH")
                col_warns.add("TABLE_REQUIRES_MANUAL_REVIEW")
                col_reasons.add("TABLE_REQUIRES_MANUAL_REVIEW")
                nc = cm["new_col"]
                for r_vals in new_cell_texts:
                    if r_vals[nc].strip():
                        p, w, r, s, _ = eval_unpaired_segment(r_vals[nc], "new")
                        col_prio = max_priority(col_prio, p)
                        col_warns |= w
                        col_reasons |= r
                        col_signals |= s
            elif cm["status"] == "MOVED":
                table_base_prio = max_priority(table_base_prio, "MEDIUM")
                table_own_warns.add("TABLE_REQUIRES_MANUAL_REVIEW")
                all_reasons.add("TABLE_REQUIRES_MANUAL_REVIEW")

        # Build row diffs in deterministic reading order: matched, deleted, added
        matched_new_set = {j for _, j in matched_data}
        matched_by_old = {i: j for i, j in matched_data}

        # Process matched data rows (steps c, e [I-M8-1 Part 1], f) and deleted data rows (steps d, e, f)
        for i in range(len(old_data)):
            og_idx = i + old_start
            og_row = old_grid["rows"][og_idx]
            old_line = old_row_texts[og_idx]
            if i in matched_by_old:
                j = matched_by_old[i]
                ng_idx = j + new_start
                ng_row = new_grid["rows"][ng_idx]
                new_line = new_row_texts[ng_idx]
                moved = (i, j) not in stable_data
                row_key = (
                    " | ".join(old_data[i][aligned_cols[k]["old_col"]] for k in key_idxs)
                    if key_idxs
                    else None
                )
                cell_diffs: list[dict] = []
                any_cell_modified = False
                row_warns: set[str] = set()
                row_reasons: set[str] = set()
                row_signals: set[str] = set()
                row_prio = "LOW"

                # Step (c): MODIFIED data cells
                for cm in aligned_cols:
                    oc, nc = cm["old_col"], cm["new_col"]
                    o_cell = og_row["cells"][oc]
                    n_cell = ng_row["cells"][nc]
                    o_cell_span = o_cell["span"]
                    n_cell_span = n_cell["span"]
                    o_val = old_data[i][oc]
                    n_val = new_data[j][nc]
                    if o_val.split() != n_val.split():
                        # A line wrap can occur at an existing space, too.
                        if (o_cell.get("continuation_spans") or n_cell.get("continuation_spans")) and (
                            _cell_text(old_text, o_cell, join_wraps=False).split()
                            == _cell_text(new_text, n_cell, join_wraps=False).split()
                        ):
                            continue
                        any_cell_modified = True
                        o_raw = _cell_diff_input(old_text, o_cell)
                        n_raw = _cell_diff_input(new_text, n_cell)
                        cp, cw, cr, cs, cdeltas, cops = eval_changed_segment(o_raw, n_raw)
                        shifted_ops = [
                            {
                                "type": op["type"],
                                "old_span": (
                                    {"start": op["old_span"]["start"] + o_cell_span["start"], "end": op["old_span"]["end"] + o_cell_span["start"]}
                                    if op["old_span"] else None
                                ),
                                "new_span": (
                                    {"start": op["new_span"]["start"] + n_cell_span["start"], "end": op["new_span"]["end"] + n_cell_span["start"]}
                                    if op["new_span"] else None
                                ),
                            }
                            for op in cops
                        ]
                        shifted_deltas = [
                            _shift_delta_to_nodes(d, old_node, o_cell_span["start"], new_node, n_cell_span["start"], f"t{table_index}r{i}c{oc}")
                            for d in cdeltas
                        ]
                        cell_diffs.append({
                            "col_index_old": oc,
                            "col_index_new": nc,
                            "column_header": cm["old_header"] or cm["new_header"],
                            "old_span": dict(o_cell_span),
                            "new_span": dict(n_cell_span),
                            **({"old_continuation_spans": og_row["cells"][oc]["continuation_spans"]}
                               if og_row["cells"][oc].get("continuation_spans") else {}),
                            **({"new_continuation_spans": ng_row["cells"][nc]["continuation_spans"]}
                               if ng_row["cells"][nc].get("continuation_spans") else {}),
                            "word_changes": shifted_ops,
                            "entity_deltas": shifted_deltas,
                            "review_priority": cp,
                            "warnings": sorted(cw),
                            "needs_review": bool(cw),
                        })
                        row_prio = max_priority(row_prio, cp)
                        row_warns |= cw
                        row_reasons |= cr
                        row_signals |= cs

                if moved:
                    row_status = "MOVED_AND_MODIFIED" if any_cell_modified else "MOVED"
                    row_prio = max_priority(row_prio, "HIGH" if any_cell_modified else "MEDIUM")
                    row_warns.add("TABLE_REQUIRES_MANUAL_REVIEW")
                    row_reasons.add("TABLE_REQUIRES_MANUAL_REVIEW")
                elif any_cell_modified:
                    row_status = "MODIFIED"
                    row_prio = max_priority(row_prio, "MEDIUM")
                else:
                    row_status = "UNCHANGED"

                # Compare columns in their mapped order. Runs retain context
                # for values written across adjacent cells (e.g. amount and currency).
                line_changed = old_line != new_line
                if same_column_layout:
                    segments = [(old_line, new_line)]
                else:
                    segments = [(old_sep.join(old_data[i][oc] for oc, _ in run),
                                 new_sep.join(new_data[j][nc] for _, nc in run))
                                for run in aligned_runs if len(run) > 1]
                for before, after in segments:
                    if before == after:
                        continue
                    lp, lw, lr, ls, _, _ = eval_changed_segment(before, after)
                    row_prio = max_priority(row_prio, lp)
                    row_warns |= lw
                    row_reasons |= lr
                    row_signals |= ls

                # One-sided cells are reviewed with their columns. At row
                # scope retain semantic effects that cross into a matched cell.
                if not same_column_layout:
                    before, old_context = structural_context(old_data[i], old_unpaired, old_sep)
                    after, new_context = structural_context(new_data[j], new_unpaired, new_sep)
                    if old_context or new_context:
                        deltas = pair_entities(old_context, new_context, diff_words(before, after))
                        review = classify_pair("MODIFIED", "CLAUSE", None, [], deltas, old_context, new_context)
                        row_prio = max_priority(row_prio, review["review_priority"])
                        row_warns.update(review["warnings"])
                        row_reasons.update(review["review_reasons"])
                        row_signals.update(review["semantic_signals"])

                # Step (f): Cross-reference & ambiguity retention on EVERY grid line (changed OR unchanged!)
                for ln in (old_line, new_line) if line_changed else (old_line,):
                    xp, xw, xr, xs = scan_line_crossref_and_ambiguity(ln, line_changed=line_changed)
                    row_prio = max_priority(row_prio, xp)
                    row_warns |= xw
                    row_reasons |= xr
                    row_signals |= xs

                if row_prio == "CRITICAL":
                    row_warns.add("CRITICAL_PRIORITY_CHANGE")
                    row_reasons.add("CRITICAL_PRIORITY_CHANGE")

                row_diffs.append({
                    "row_key": row_key,
                    "old_row_index": i,
                    "new_row_index": j,
                    "old_row_span": dict(og_row["span"]),
                    "new_row_span": dict(ng_row["span"]),
                    "status": row_status,
                    "review_priority": row_prio,
                    "cell_diffs": cell_diffs,
                    "warnings": sorted(row_warns),
                    "needs_review": bool(row_warns),
                })
                all_signals |= row_signals
                all_reasons |= row_reasons

                # Emit TABLE_ROW_MOVE NodeRelation conforming to SDM-1 (8 invariants!)
                if moved and og_row["span"]["start"] < og_row["span"]["end"] and ng_row["span"]["start"] < ng_row["span"]["end"]:
                    rel_id = next_rel_id("trow")
                    rel_warns = sorted(row_warns | {"TABLE_REQUIRES_MANUAL_REVIEW"})
                    rel_reasons = sorted(row_reasons | {"TABLE_REQUIRES_MANUAL_REVIEW"})
                    row_move_rels.append({
                        "relation_id": rel_id,
                        "relation_type": "TABLE_ROW_MOVE",
                        "members": [
                            {"side": "old", "node_id": old_node["node_id"], "role": "PRIMARY", "span": dict(og_row["span"]), "label_change": None},
                            {"side": "new", "node_id": new_node["node_id"], "role": "PRIMARY", "span": dict(ng_row["span"]), "label_change": None},
                        ],
                        "evidence": [
                            {"side": "old", "node_id": old_node["node_id"], "span": dict(og_row["span"]), "cell_ref": None, "kind": "TABLE_ROW_MOVE", "paired_with_index": 1},
                            {"side": "new", "node_id": new_node["node_id"], "span": dict(ng_row["span"]), "cell_ref": None, "kind": "TABLE_ROW_MOVE", "paired_with_index": 0},
                        ],
                        "confidence": 0.95,
                        "warnings": rel_warns,
                        "needs_review": True,
                        "review_priority": row_prio,
                        "review_reasons": rel_reasons,
                        "evidence_basis": None,
                    })
            else:
                # Step (d) + (e) + (f): DELETED data row
                table_base_prio = max_priority(table_base_prio, "HIGH")
                row_prio = "HIGH"
                row_warns = {"TABLE_REQUIRES_MANUAL_REVIEW"}
                row_reasons = {"TABLE_REQUIRES_MANUAL_REVIEW"}
                row_signals = set()
                for cm in aligned_cols:
                    oc = cm["old_col"]
                    if old_data[i][oc].strip():
                        p, w, r, s, _ = eval_unpaired_segment(old_data[i][oc], "old")
                        row_prio = max_priority(row_prio, p)
                        row_warns |= w
                        row_reasons |= r
                        row_signals |= s
                lp, lw, lr, ls, _ = eval_unpaired_segment(old_line, "old")
                row_prio = max_priority(row_prio, lp)
                row_warns |= lw
                row_reasons |= lr
                row_signals |= ls
                xp, xw, xr, xs = scan_line_crossref_and_ambiguity(old_line, line_changed=True)
                row_prio = max_priority(row_prio, xp)
                row_warns |= xw
                row_reasons |= xr
                row_signals |= xs
                if row_prio == "CRITICAL":
                    row_warns.add("CRITICAL_PRIORITY_CHANGE")
                    row_reasons.add("CRITICAL_PRIORITY_CHANGE")
                row_key = (
                    " | ".join(old_data[i][aligned_cols[k]["old_col"]] for k in key_idxs)
                    if key_idxs
                    else None
                )
                row_diffs.append({
                    "row_key": row_key,
                    "old_row_index": i,
                    "new_row_index": None,
                    "old_row_span": dict(og_row["span"]),
                    "new_row_span": None,
                    "status": "DELETED",
                    "review_priority": row_prio,
                    "cell_diffs": [],
                    "warnings": sorted(row_warns),
                    "needs_review": True,
                })
                all_signals |= row_signals
                all_reasons |= row_reasons

        # Step (d) + (e) + (f): ADDED data rows
        for j in range(len(new_data)):
            if j in matched_new_set:
                continue
            ng_idx = j + new_start
            ng_row = new_grid["rows"][ng_idx]
            new_line = new_row_texts[ng_idx]
            table_base_prio = max_priority(table_base_prio, "HIGH")
            row_prio = "HIGH"
            row_warns = {"TABLE_REQUIRES_MANUAL_REVIEW"}
            row_reasons = {"TABLE_REQUIRES_MANUAL_REVIEW"}
            row_signals = set()
            for cm in aligned_cols:
                nc = cm["new_col"]
                if new_data[j][nc].strip():
                    p, w, r, s, _ = eval_unpaired_segment(new_data[j][nc], "new")
                    row_prio = max_priority(row_prio, p)
                    row_warns |= w
                    row_reasons |= r
                    row_signals |= s
            lp, lw, lr, ls, _ = eval_unpaired_segment(new_line, "new")
            row_prio = max_priority(row_prio, lp)
            row_warns |= lw
            row_reasons |= lr
            row_signals |= ls
            xp, xw, xr, xs = scan_line_crossref_and_ambiguity(new_line, line_changed=True)
            row_prio = max_priority(row_prio, xp)
            row_warns |= xw
            row_reasons |= xr
            row_signals |= xs
            if row_prio == "CRITICAL":
                row_warns.add("CRITICAL_PRIORITY_CHANGE")
                row_reasons.add("CRITICAL_PRIORITY_CHANGE")
            row_key = (
                " | ".join(new_data[j][aligned_cols[k]["new_col"]] for k in key_idxs)
                if key_idxs
                else None
            )
            row_diffs.append({
                "row_key": row_key,
                "old_row_index": None,
                "new_row_index": j,
                "old_row_span": None,
                "new_row_span": dict(ng_row["span"]),
                "status": "ADDED",
                "review_priority": row_prio,
                "cell_diffs": [],
                "warnings": sorted(row_warns),
                "needs_review": True,
            })
            all_signals |= row_signals
            all_reasons |= row_reasons

    except (_TableEntityQuotaExceeded, AlignmentBudgetError, AlignmentResultTooLargeError):
        # R4-M8-4 + MANDATORY CONDITION I-M8-1 Part 2:
        # ANY table entity overflow OR per-cell/per-line 64-entity / 256-candidate limit error
        # is treated as unassessed material -> INCOMPLETE_BUDGET + unconditional CRITICAL floor!
        overflowed = True

    all_signals |= header_signals | col_signals
    all_reasons |= header_reasons | col_reasons

    if overflowed:
        t_warns = sorted(
            table_own_warns
            | header_warns
            | col_warns
            | {w for r in row_diffs for w in r["warnings"]}
            | {"CRITICAL_PRIORITY_CHANGE", "TABLE_BUDGET_EXCEEDED", "TABLE_REQUIRES_MANUAL_REVIEW"}
        )
        t_reasons = all_reasons | set(t_warns)
        t_result = {
            "table_index": table_index,
            "table_status": "INCOMPLETE_BUDGET",
            "has_header": has_header,
            "key_columns": key_old_cols,
            "columns": columns,
            "rows": row_diffs,
            "review_priority": "CRITICAL",
            "warnings": t_warns,
            "needs_review": True,
        }
        summary = {
            "exclude_from_b3": True,
            "priority": "CRITICAL",
            "warnings": set(t_warns),
            "reasons": t_reasons,
            "signals": all_signals,
            "overflow": True,
        }
        return t_result, row_move_rels, summary, stable_grid_rows

    # Hierarchical warning, review & priority aggregation (R4-M8-2, R5-M8-1)
    t_warns_set = (
        table_own_warns
        | header_warns
        | col_warns
        | {w for r in row_diffs for w in r["warnings"]}
    )
    t_prio = max_priority(
        table_base_prio,
        header_prio,
        col_prio,
        *(r["review_priority"] for r in row_diffs),
    )
    if t_prio == "CRITICAL":
        t_warns_set.add("CRITICAL_PRIORITY_CHANGE")
        all_reasons.add("CRITICAL_PRIORITY_CHANGE")
    t_warns = sorted(t_warns_set)
    t_result = {
        "table_index": table_index,
        "table_status": "COMPLETE",
        "has_header": has_header,
        "key_columns": key_old_cols,
        "columns": columns,
        "rows": row_diffs,
        "review_priority": t_prio,
        "warnings": t_warns,
        "needs_review": bool(t_warns),
    }
    summary = {
        "exclude_from_b3": True,
        "priority": t_prio,
        "warnings": set(t_warns),
        "reasons": all_reasons | set(t_warns),
        "signals": all_signals,
        "overflow": False,
    }
    return t_result, row_move_rels, summary, stable_grid_rows


def _adjacent_group_headings(node: dict, grids: list[dict]) -> list[str]:
    """Extract normalized intra-table / grid-adjacent group-heading lines outside grid spans."""
    if not grids:
        return []
    text = node["own_text"]
    body_start = node.get("body_offset", 0)
    heading_span = node.get("heading_span")
    if heading_span and heading_span["end"] > body_start:
        body_start = heading_span["end"]
    grid_spans = [(g["span"]["start"], g["span"]["end"]) for g in grids]
    lines: list[tuple[int, int, str, bool]] = []
    pos = 0
    for raw_line in text.splitlines(keepends=True):
        s = pos
        e = pos + len(raw_line.rstrip("\r\n"))
        pos += len(raw_line)
        stripped = text[s:e].strip()
        if stripped and s >= body_start:
            in_grid = any(gs <= s and e <= ge for gs, ge in grid_spans)
            lines.append((s, e, stripped, in_grid))
    headings: list[str] = []
    for idx, (s, e, stripped, in_grid) in enumerate(lines):
        if in_grid:
            continue
        adj_prev = idx > 0 and lines[idx - 1][3]
        adj_next = idx + 1 < len(lines) and lines[idx + 1][3]
        between_grids = s > grid_spans[0][0] and e < grid_spans[-1][1]
        if (adj_prev or adj_next or between_grids) and _GROUP_HEADING_LINE_RE.match(stripped):
            headings.append(" ".join(stripped.split()))
    return headings


def _repeated_panel_header_spans(grid: dict) -> list[tuple[int, int]]:
    """Return (start, end) spans of repeated header lines on continuation panels 2..k."""
    panel_spans = grid.get("panel_spans") or ()
    if len(panel_spans) <= 1:
        return []
    rows = grid.get("rows") or ()
    spans: list[tuple[int, int]] = []
    for ps in panel_spans[1:]:
        p_start, p_end = ps["start"], ps["end"]
        first_body = next((r["span"]["start"] for r in rows if p_start <= r["span"]["start"] <= p_end), None)
        if first_body is not None and first_body > p_start:
            spans.append((p_start, first_body))
    return spans


def _panel_exclude_spans(grid: dict, changed_panel_indices: set[int]) -> list[tuple[int, int]]:
    """Return B3 exclusion spans for a grid, leaving changed page-2+ repeated headers unmasked."""
    panel_spans = grid.get("panel_spans")
    if not panel_spans:
        return [(grid["span"]["start"], grid["span"]["end"])]
    rows = grid.get("rows") or ()
    out: list[tuple[int, int]] = []
    for p_idx, ps in enumerate(panel_spans):
        p_start, p_end = ps["start"], ps["end"]
        if p_idx > 0 and (p_idx - 1) in changed_panel_indices:
            first_body = next((r["span"]["start"] for r in rows if p_start <= r["span"]["start"] <= p_end), None)
            if first_body is not None and first_body < p_end:
                out.append((first_body, p_end))
                continue
        out.append((p_start, p_end))
    return out


_NUMBERED_TABLE_CAPTION_RE = re.compile(r"^(bảng|biểu|table)\s+(?:số\s+)?(\d+)\b")
_GRID_MATCH_THRESHOLD = 0.35
_GRID_MATCH_MARGIN = 0.05
_GRID_CAPTION_BONUS = 2 * _GRID_MATCH_MARGIN
_GRID_ORDINAL_RE = re.compile(r"(?:\d+(?:\.\d+)*[a-z]?[.)]?|[IVXLCDM]+[.)]?)")


def _numbered_table_caption(lines):
    for line in reversed(lines):
        match = _NUMBERED_TABLE_CAPTION_RE.match(line)
        if match:
            kind, number = match.groups()
            return kind, number.lstrip("0") or "0"
    return None


def numbered_form_caption(node, budget):
    """Caption evidence for nodes whose contents consist of one numbered form."""
    grids = node.get("table_grids", ())
    if len(grids) != 1 or grids[0]["delimiter"] != "PDF_GEOMETRY":
        return ""
    grid = grids[0]
    text = node["own_text"]
    caption = _norm_cell(text[:grid["span"]["start"]])
    if not caption or "\n" in text[:grid["span"]["start"]].strip():
        return ""
    budget.charge("score_work", 3 * grid["col_count"], "TABLE_GRID_ALIGN")
    rows = [[_cell_text(text, cell) for cell in row["cells"]] for row in grid["rows"][:4]]
    return caption if _has_numbered_form_header(rows, _geometry_header_depth(rows)) else ""


def _grid_content_profile(raw_rows: list[list[str]], rows: list[list[str]], depth: int):
    col_hdrs = _column_headers(raw_rows, depth) if raw_rows else []
    body_rows = rows[depth:] if len(rows) > depth else rows[1:]
    values = set().union(*body_rows) - {""} if body_rows else (set().union(*rows) - {""})
    headers = ({_norm_cell(h) for h in col_hdrs if h} | {_header_core(h) for h in col_hdrs if h}) - {""}
    if depth and not headers and rows:
        headers = set(rows[0]) - {""}
    tokens = {tok for h in headers for tok in re.findall(r"\w+", h)}
    features = {("c", ci, val) for row in body_rows for ci, val in enumerate(row) if val}
    features.update(("r", tuple(row)) for row in body_rows if any(row))
    return values, headers, tokens, features


def _node_grid_profiles(node: dict):
    text = node["own_text"]
    previous_end = node.get("body_offset", 0)
    heading_span = node.get("heading_span")
    if heading_span and heading_span["end"] > previous_end:
        previous_end = heading_span["end"]
    for grid in node.get("table_grids", ()):
        raw_rows = [[_cell_text(text, cell) for cell in row["cells"]] for row in grid["rows"]]
        depth = (_geometry_header_depth(raw_rows) if grid["delimiter"] == "PDF_GEOMETRY"
                 else 2 if _multi_row_header(raw_rows) else 1)
        rows = [[_norm_cell(c) for c in row] for row in raw_rows]
        profile = _grid_content_profile(raw_rows, rows, depth)
        variants = {depth: profile}
        if depth == 0 and len(rows) >= 2:
            variants[1] = _grid_content_profile(raw_rows, rows, 1)
            if _is_col_index_row(raw_rows[1]):
                variants[2] = _grid_content_profile(raw_rows, rows, 2)
        caption_lines = [_norm_cell(line) for line in text[previous_end:grid["span"]["start"]].splitlines()
                         if line.strip()][-2:]
        caption_tokens = {tok for line in caption_lines
                          for tok in _NUMBERED_TABLE_CAPTION_RE.sub("", line).lstrip(" .:)-").split()}
        yield raw_rows, depth, variants, caption_lines, caption_tokens
        previous_end = grid["span"]["end"]


def _set_overlap(left: set, right: set) -> float:
    if not left or not right:
        return 0.0
    shared = len(left & right)
    return shared / (len(left) + len(right) - shared)


def _weighted_set_overlap(left: set, right: set, freq_l: Counter, freq_r: Counter) -> float:
    if not left or not right:
        return 0.0
    union = left | right
    num = sum(1.0 / max(freq_l.get(item, 0), freq_r.get(item, 0), 1) for item in (left & right))
    den = sum(1.0 / max(freq_l.get(item, 0), freq_r.get(item, 0), 1) for item in union)
    return num / den if den > 0 else 0.0


def _substantive_cross_profile(raw_rows: list[list[str]], rows: list[list[str]], depth: int):
    """Extract non-ordinal, non-generic-unit body features and substantive text in deterministic order."""
    if not raw_rows or not rows:
        return set(), set(), [], []
    ncols = len(rows[0])
    col_hdrs = _column_headers(raw_rows, depth) if depth else [None] * ncols
    body_rows = rows[depth:] if len(rows) > depth else rows[1:]
    if not body_rows:
        return set(), set(), [], []

    # Exclude trailing summary row ('Tổng cộng' / 'Total') so boilerplate summary rows do not act as identity.
    eff_rows = body_rows
    if len(body_rows) >= 2:
        first_last = next((c.strip() for c in raw_rows[-1] if c.strip()), "")
        if first_last and _SUMMARY_ROW_RE.match(first_last):
            eff_rows = body_rows[:-1]

    ord_cols: set[int] = set()
    non_id_cols: set[int] = set()
    id_label_cols: set[int] = set()
    for ci in range(ncols):
        hdr = col_hdrs[ci] if ci < len(col_hdrs) else None
        norm_h = _norm_cell(hdr) if hdr else ""
        col_vals = [r[ci] for r in eff_rows if ci < len(r)]
        if (
            (depth > 0 and norm_h and _ORDINAL_HEADER_RE.match(norm_h))
            or _is_consecutive_sequence(col_vals)
            or (ci == 0 and not depth and col_vals and all(not v or _GRID_ORDINAL_RE.fullmatch(v.strip()) for v in col_vals))
        ):
            ord_cols.add(ci)
            continue
        if depth > 0 and hdr and _is_non_identifying_header(hdr):
            non_id_cols.add(ci)
            continue
        if depth > 0 and norm_h and (_IDENTIFIER_HEADER_RE.match(norm_h) or _LABEL_HEADER_RE.match(norm_h)):
            id_label_cols.add(ci)

    pos_cols = [ci for ci in range(ncols) if ci not in ord_cols and ci not in non_id_cols]
    pos_values: set[str] = set()
    pos_features: set[tuple] = set()
    subst_seen: set[str] = set()
    subst_list: list[str] = []
    col_alpha: dict[int, list[str]] = {ci: [] for ci in pos_cols}
    col_alpha_seen: dict[int, set[str]] = {ci: set() for ci in pos_cols}

    for r in eff_rows:
        row_sig = []
        for ci in pos_cols:
            val = r[ci] if ci < len(r) else ""
            if _is_placeholder_cell(val):
                row_sig.append("")
                continue
            row_sig.append(val)
            pos_values.add(val)
            pos_features.add(("c", ci, val))
            pos_features.add(("v", val))
            if any(ch.isalpha() for ch in val):
                if val not in subst_seen:
                    subst_seen.add(val)
                    subst_list.append(val)
                if val not in col_alpha_seen[ci]:
                    col_alpha_seen[ci].add(val)
                    col_alpha[ci].append(val)
        if any(row_sig):
            pos_features.add(("r", tuple(row_sig)))

    # Select primary identifying text cells in deterministic column/row order.
    primary_cols = [ci for ci in pos_cols if ci in id_label_cols and col_alpha[ci]]
    if not primary_cols:
        primary_cols = [
            ci for ci in pos_cols
            if any((" " in v) or (any(c.isalpha() for c in v) and any(c.isdigit() for c in v)) for v in col_alpha[ci])
        ]
    if primary_cols:
        prim_seen: set[str] = set()
        prim_list: list[str] = []
        for ci in primary_cols:
            for val in col_alpha[ci]:
                if val not in prim_seen:
                    prim_seen.add(val)
                    prim_list.append(val)
    else:
        prim_list = list(subst_list)

    return pos_values, pos_features, subst_list, prim_list


def _pair_grids(old_node: dict, new_node: dict, budget: AlignmentBudget) -> list[tuple[int, int]]:
    """Match consolidated logical grids by content and nearby captions."""
    old, new = list(_node_grid_profiles(old_node)), list(_node_grid_profiles(new_node))
    multi = len(old) > 1 or len(new) > 1
    old_labels = [_numbered_table_caption(cap) for _, _, _, cap, _ in old] if multi else []
    new_labels = [_numbered_table_caption(cap) for _, _, _, cap, _ in new] if multi else []
    new_label_counts = Counter(new_labels)
    unique_labels = {label for label, count in Counter(old_labels).items()
                     if label and count == new_label_counts[label] == 1}
    numbered_scope = multi and all(old_labels) and all(new_labels)
    old_feat_freq = Counter(f for _, depth, variants, _, _ in old for f in variants[depth][3]) if multi else Counter()
    new_feat_freq = Counter(f for _, depth, variants, _, _ in new for f in variants[depth][3]) if multi else Counter()
    old_cap_freq = Counter(t for _, _, _, _, toks in old for t in toks) if multi else Counter()
    new_cap_freq = Counter(t for _, _, _, _, toks in new for t in toks) if multi else Counter()

    def descriptions(rows, depth):
        first_body = rows[depth:]
        ordinal = (_ORDINAL_HEADER_RE.fullmatch(rows[0][0].strip()) if depth else
                   all(not row[0] or _GRID_ORDINAL_RE.fullmatch(row[0].strip()) for row in first_body))
        start = 1 if ordinal else 0
        return {_norm_cell(value) for row in first_body for value in row[start:]
                if any(c.isalpha() for c in value)}

    old_desc = [descriptions(rows, depth) for rows, depth, *_ in old] if numbered_scope else []
    new_desc = [descriptions(rows, depth) for rows, depth, *_ in new] if numbered_scope else []
    old_desc_freq = Counter(value for desc in old_desc for value in desc)
    new_desc_freq = Counter(value for desc in new_desc for value in desc)

    def description_weight(values):
        return sum(1.0 / max(old_desc_freq[value], new_desc_freq[value]) for value in values)

    scores: dict[tuple[int, int], float] = {}
    content_scores: dict[tuple[int, int], float] = {}
    for oi, (orows, od, oprofiles, ocap_lines, ocap_toks) in enumerate(old):
        for ni, (nrows, nd, nprofiles, ncap_lines, ncap_toks) in enumerate(new):
            ov, oh, _, _ = oprofiles[od]
            nv, nh, _, _ = nprofiles[nd]
            try:
                budget.charge("score_work", min(len(ov), len(nv)) + min(len(oh), len(nh)) + 1, "TABLE_GRID_ALIGN")
            except AlignmentBudgetError:
                return []
            old_depth, new_depth = _paired_geometry_header_depths(orows, od, nrows, nd)
            ov, oh, oh_toks, ofeat = oprofiles[old_depth]
            nv, nh, nh_toks, nfeat = nprofiles[new_depth]
            body = _set_overlap(ov, nv)
            headers = _set_overlap(oh, nh)
            hdr_tok_ov = _set_overlap(oh_toks, nh_toks)
            eff_headers = max(headers, 0.85 * hdr_tok_ov)
            shared_labels = sum(_cell_matches_header_lexeme(label) for label in oh & nh)
            if (
                body < 0.35
                and shared_labels < 2
                and not (headers >= 0.50 and body >= 0.20)
                and not (hdr_tok_ov >= 0.50 and shared_labels >= 1 and body >= 0.10)
            ):
                continue
            if (not multi and old_node["table_grids"][oi]["delimiter"] == "PDF_GEOMETRY"
                    and new_node["table_grids"][ni]["delimiter"] == "PDF_GEOMETRY"
                    and _has_numbered_form_header(orows, old_depth)
                    and _has_numbered_form_header(nrows, new_depth)):
                # Shared form headers and slot numbers alone cannot establish
                # identity between different forms in the same state.
                obody, nbody = orows[old_depth:], nrows[new_depth:]
                if _is_sparse_form_template(obody) == _is_sparse_form_template(nbody):
                    old_details = descriptions(orows, old_depth)
                    new_details = descriptions(nrows, new_depth)
                    if (old_details or new_details) and not old_details & new_details:
                        continue
            if multi:
                w_body = _weighted_set_overlap(ofeat, nfeat, old_feat_freq, new_feat_freq)
                eff_body = 0.4 * body + 0.6 * w_body
                w_cap = _weighted_set_overlap(ocap_toks, ncap_toks, old_cap_freq, new_cap_freq)
                cap_bonus = 0.15 * w_cap
            else:
                eff_body = body
                cap_bonus = 0.15 if ocap_lines and ocap_lines[-1] == (ncap_lines[-1] if ncap_lines else "") else 0.0
            content = 0.7 * eff_body + 0.3 * eff_headers
            if shared_labels >= 2 and eff_headers >= 0.40:
                content = max(content, 0.55 * eff_headers + 0.25 * eff_body)
            if numbered_scope and old_desc[oi] and new_desc[ni]:
                left, right = old_desc[oi], new_desc[ni]
                shared = description_weight(left & right)
                if not shared and not w_body:
                    continue
                # Compare descriptive cells independently of column positions.
                # A sparse grid can retain its labels while dropping its header
                # or gaining new columns in the other document.
                coverage = shared / min(description_weight(left), description_weight(right))
                content = 0.55 * coverage + 0.20 * eff_body + 0.25 * eff_headers
            geometry = _ocr_geometry_overlap(old_node["table_grids"][oi], new_node["table_grids"][ni])
            score = content + .14*geometry
            if not numbered_scope:
                score += cap_bonus
            if score >= _GRID_MATCH_THRESHOLD:
                scores[(oi, ni)] = score
                if unique_labels:
                    content_scores[(oi, ni)] = content

    if unique_labels:
        best_old, best_new = defaultdict(float), defaultdict(float)
        for (oi, ni), score in content_scores.items():
            best_old[oi] = max(best_old[oi], score)
            best_new[ni] = max(best_new[ni], score)
        for (oi, ni), score in content_scores.items():
            label = old_labels[oi]
            if (label in unique_labels and label == new_labels[ni]
                    and max(best_old[oi], best_new[ni]) - score < _GRID_MATCH_MARGIN):
                scores[(oi, ni)] += _GRID_CAPTION_BONUS

    if numbered_scope and scores and max(len(old), len(new)) <= budget.max_dimension:
        # A bounded global assignment lets another grid claim a good second
        # choice when its best candidate is spoken for.
        scale = 1 + _GRID_CAPTION_BONUS
        threshold = _GRID_MATCH_THRESHOLD / scale
        matrix = [[scores.get((oi, ni), 0.0) / scale for ni in range(len(new))] for oi in range(len(old))]
        try:
            return solve_assignment(matrix, threshold=threshold, alpha=threshold / 2,
                                    budget=budget, stage="TABLE_GRID_ALIGN")
        except AlignmentBudgetError:
            pass

    def unambiguous(choices):
        if choices and (len(choices) == 1 or choices[0][0] - choices[1][0] >= _GRID_MATCH_MARGIN):
            return choices[0][1]
        return None

    rem_old = set(range(len(old)))
    rem_new = set(range(len(new)))
    matched: list[tuple[int, int]] = []
    while rem_old and rem_new:
        old_choices: dict[int, list[tuple[float, int]]] = {oi: [] for oi in rem_old}
        new_choices: dict[int, list[tuple[float, int]]] = {ni: [] for ni in rem_new}
        for (oi, ni), sc in scores.items():
            if oi in rem_old and ni in rem_new:
                old_choices[oi].append((sc, ni))
                new_choices[ni].append((sc, oi))
        for choices in old_choices.values():
            choices.sort(reverse=True)
        for choices in new_choices.values():
            choices.sort(reverse=True)
        old_best = {oi: unambiguous(ch) for oi, ch in old_choices.items()}
        new_best = {ni: unambiguous(ch) for ni, ch in new_choices.items()}
        round_pairs = [
            (oi, ni) for oi, ni in old_best.items()
            if ni is not None and new_best.get(ni) == oi
        ]
        if not round_pairs:
            break
        for oi, ni in round_pairs:
            matched.append((oi, ni))
            rem_old.remove(oi)
            rem_new.remove(ni)
    matched.sort()
    return matched


def _pair_residual_grids_cross_node(
    residual_old: list[tuple[int, str, int]],
    residual_new: list[tuple[int, str, int]],
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
    budget: AlignmentBudget,
) -> list[tuple[tuple[int, str, int], tuple[int, str, int]]]:
    """Bounded document-wide second pass over residual unpaired grids across different alignment rows.

    Requires positive non-ordinal, non-unit body overlap (weighted by document-wide inverse frequency)
    and substantive text agreement when text is present, and accepts only strict single-round
    mutual-best matches clearing _GRID_MATCH_MARGIN.
    """
    if not residual_old or not residual_new:
        return []

    def build_doc_catalog(nodes_map: dict[str, dict]):
        by_key: dict[tuple[str, int], dict] = {}
        feat_freq: Counter = Counter()
        cap_freq: Counter = Counter()
        text_freq: Counter = Counter()
        for nid, node in nodes_map.items():
            grids = node.get("table_grids") or ()
            if not grids:
                continue
            for gi, (raw_rows, depth, variants, cap_lines, cap_toks) in enumerate(_node_grid_profiles(node)):
                grid = grids[gi]
                norm_rows = [[_norm_cell(c) for c in r] for r in raw_rows]
                irregular = _is_irregular_grid(grid, raw_rows, 2 if _multi_row_header(raw_rows) else 1)
                subst_variants = {
                    d: _substantive_cross_profile(raw_rows, norm_rows, d)
                    for d in variants
                }
                pos_vals, pos_feats, subst_list, _ = subst_variants[depth]
                feat_freq.update(pos_feats)
                cap_freq.update(cap_toks)
                text_freq.update(subst_list)
                by_key[(nid, gi)] = {
                    "raw_rows": raw_rows,
                    "norm_rows": norm_rows,
                    "depth": depth,
                    "variants": variants,
                    "subst_variants": subst_variants,
                    "cap_lines": cap_lines,
                    "cap_toks": cap_toks,
                    "irregular": irregular,
                    "index_tokens": pos_vals | {tok for v in subst_list for tok in re.findall(r"\w+", v) if len(tok) >= 2},
                }
        return by_key, feat_freq, cap_freq, text_freq

    old_cat, old_feat_freq, old_cap_freq, old_text_freq = build_doc_catalog(old_nodes)
    new_cat, new_feat_freq, new_cap_freq, new_text_freq = build_doc_catalog(new_nodes)

    old_entries = [old_cat[(nid, gi)] for _, nid, gi in residual_old]
    new_entries = [new_cat[(nid, gi)] for _, nid, gi in residual_new]

    # Bounded candidate generation via inverted index when residual grid pair count is large.
    candidate_pairs: list[tuple[int, int]] = []
    if len(residual_old) * len(residual_new) > 64:
        postings: dict[str, list[int]] = defaultdict(list)
        for nj, n_ent in enumerate(new_entries):
            if n_ent["irregular"]:
                continue
            for tok in sorted(n_ent["index_tokens"]):
                postings[tok].append(nj)
        max_post = max(16, len(residual_new) // 2)
        for oi, (o_ridx, _, _) in enumerate(residual_old):
            o_ent = old_entries[oi]
            if o_ent["irregular"]:
                continue
            try:
                budget.charge("score_work", max(1, len(o_ent["index_tokens"])), "TABLE_GRID_ALIGN")
            except AlignmentBudgetError:
                return []
            toks = sorted(o_ent["index_tokens"], key=lambda t: (len(postings.get(t, ())), t))
            hits: set[int] = set()
            for tok in toks:
                plist = postings.get(tok)
                if not plist:
                    continue
                if len(plist) > max_post and hits:
                    break
                hits.update(plist[:max_post] if len(plist) > max_post else plist)
            for nj in sorted(hits):
                if residual_new[nj][0] != o_ridx:
                    candidate_pairs.append((oi, nj))
    else:
        for oi, (o_ridx, _, _) in enumerate(residual_old):
            if old_entries[oi]["irregular"]:
                continue
            for nj, (n_ridx, _, _) in enumerate(residual_new):
                if o_ridx != n_ridx and not new_entries[nj]["irregular"]:
                    candidate_pairs.append((oi, nj))

    old_labels = [_numbered_table_caption(e["cap_lines"]) for e in old_entries]
    new_labels = [_numbered_table_caption(e["cap_lines"]) for e in new_entries]
    new_label_counts = Counter(new_labels)
    unique_labels = {
        lbl for lbl, cnt in Counter(old_labels).items()
        if lbl and cnt == new_label_counts[lbl] == 1
    }

    scores: dict[tuple[int, int], float] = {}
    content_scores: dict[tuple[int, int], float] = {}
    for oi, nj in candidate_pairs:
        o_ent = old_entries[oi]
        n_ent = new_entries[nj]
        ov0, oh0, _, _ = o_ent["variants"][o_ent["depth"]]
        nv0, nh0, _, _ = n_ent["variants"][n_ent["depth"]]
        try:
            budget.charge("score_work", min(len(ov0), len(nv0)) + min(len(oh0), len(nh0)) + 1, "TABLE_GRID_ALIGN")
        except AlignmentBudgetError:
            return []

        old_d, new_d = _paired_geometry_header_depths(
            o_ent["raw_rows"], o_ent["depth"], n_ent["raw_rows"], n_ent["depth"],
        )
        o_subst_var = o_ent["subst_variants"].get(old_d) or _substantive_cross_profile(
            o_ent["raw_rows"], o_ent["norm_rows"], old_d,
        )
        n_subst_var = n_ent["subst_variants"].get(new_d) or _substantive_cross_profile(
            n_ent["raw_rows"], n_ent["norm_rows"], new_d,
        )
        o_pos_vals, o_pos_feats, o_subst_list, o_prim_list = o_subst_var
        n_pos_vals, n_pos_feats, n_subst_list, n_prim_list = n_subst_var
        if not o_pos_vals or not n_pos_vals:
            continue

        pos_body = _set_overlap(o_pos_vals, n_pos_vals)
        w_pos_body = _weighted_set_overlap(o_pos_feats, n_pos_feats, old_feat_freq, new_feat_freq)
        if pos_body <= 0.0 or (pos_body < 0.25 and w_pos_body < 0.25):
            continue

        # When substantive alphabetic text is present on either side, require substantive text agreement.
        if bool(o_subst_list) != bool(n_subst_list):
            continue
        if o_subst_list:
            n_prim_set = set(n_prim_list)
            n_prim_sample = n_prim_list[:_COL_EVIDENCE_SAMPLE_LIMIT]
            matched_prim = sum(
                1 for ov in o_prim_list
                if ov in n_prim_set
                or any(_cell_token_similarity(ov, nv) >= _COL_TOKEN_SIMILARITY_MIN for nv in n_prim_sample)
            )
            prim_cov = matched_prim / max(1, min(len(o_prim_list), len(n_prim_list)))
            if matched_prim < 1 or prim_cov < 0.34:
                continue
            w_text = _weighted_set_overlap(set(o_subst_list), set(n_subst_list), old_text_freq, new_text_freq)
            if w_text <= 0.0 and prim_cov < 0.50:
                continue

        _, oh, oh_toks, _ = (o_ent["variants"].get(old_d) or _grid_content_profile(o_ent["raw_rows"], o_ent["norm_rows"], old_d))
        _, nh, nh_toks, _ = (n_ent["variants"].get(new_d) or _grid_content_profile(n_ent["raw_rows"], n_ent["norm_rows"], new_d))
        eff_headers = max(_set_overlap(oh, nh), 0.85 * _set_overlap(oh_toks, nh_toks))
        eff_body = 0.4 * pos_body + 0.6 * w_pos_body
        content = 0.7 * eff_body + 0.3 * eff_headers
        if content < _GRID_MATCH_THRESHOLD:
            continue
        w_cap = _weighted_set_overlap(o_ent["cap_toks"], n_ent["cap_toks"], old_cap_freq, new_cap_freq)
        score = content + 0.15 * w_cap
        scores[(oi, nj)] = score
        if unique_labels:
            content_scores[(oi, nj)] = content

    if not scores:
        return []

    if unique_labels:
        best_old, best_new = defaultdict(float), defaultdict(float)
        for (oi, nj), sc in content_scores.items():
            best_old[oi] = max(best_old[oi], sc)
            best_new[nj] = max(best_new[nj], sc)
        for (oi, nj), sc in content_scores.items():
            lbl = old_labels[oi]
            if (
                lbl in unique_labels
                and lbl == new_labels[nj]
                and max(best_old[oi], best_new[nj]) - sc < _GRID_MATCH_MARGIN
            ):
                scores[(oi, nj)] += _GRID_CAPTION_BONUS

    # Single-round strict mutual-best ambiguity guard (never peel away competitors to force leftover lookalikes).
    def unambiguous(choices: list[tuple[float, int]]) -> int | None:
        if choices and (len(choices) == 1 or choices[0][0] - choices[1][0] >= _GRID_MATCH_MARGIN):
            return choices[0][1]
        return None

    old_choices: dict[int, list[tuple[float, int]]] = defaultdict(list)
    new_choices: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for (oi, nj), sc in scores.items():
        old_choices[oi].append((sc, nj))
        new_choices[nj].append((sc, oi))
    for ch in old_choices.values():
        ch.sort(reverse=True)
    for ch in new_choices.values():
        ch.sort(reverse=True)
    old_best = {oi: unambiguous(ch) for oi, ch in old_choices.items()}
    new_best = {nj: unambiguous(ch) for nj, ch in new_choices.items()}

    matched: list[tuple[tuple[int, str, int], tuple[int, str, int]]] = []
    for oi in sorted(old_best):
        nj = old_best[oi]
        if nj is not None and new_best.get(nj) == oi:
            matched.append((residual_old[oi], residual_new[nj]))
    return matched


def evaluate_table_diffs(
    records: list[dict],
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
    renumbered_targets: dict[str, str],
    budget: AlignmentBudget,
    *,
    schedule_pairs: set[tuple[str, str]] | None = None,
) -> tuple[dict[int, dict], list[dict], list[dict], list[str]]:
    """Evaluate all paired table grids across alignment rows (Pass 1 intra-node + Pass 2 cross-node).

    Returns:
      - row_table_info: dict keyed by row index in `records` containing:
          table_diffs, exclude_old, exclude_new, projections, priority, warnings, reasons, signals, relation_ids
      - relations: list of TABLE_ROW_MOVE NodeRelations
      - decisions: list of RoutingDecisions
      - limitations: list of limitation strings (e.g. 'TABLE_BUDGET_EXCEEDED')
    """
    any_old_grids = any(n.get("table_grids") for n in old_nodes.values())
    any_new_grids = any(n.get("table_grids") for n in new_nodes.values())
    if not any_old_grids and not any_new_grids:
        return {}, [], [], []

    # Pass 1: Intra-row pairing within aligned node pairs (unchanged behavior).
    intra_pairs_by_row: dict[int, list[tuple[int, int]]] = {}
    paired_old_keys: set[tuple[str, int]] = set()
    paired_new_keys: set[tuple[str, int]] = set()
    for row_idx, row in enumerate(records):
        old_nid, new_nid = row["old_node_id"], row["new_node_id"]
        if old_nid is None or new_nid is None:
            continue
        old_node = old_nodes[old_nid]
        new_node = new_nodes[new_nid]
        old_grids = old_node.get("table_grids") or []
        new_grids = new_node.get("table_grids") or []
        if not old_grids and not new_grids:
            continue
        if schedule_pairs and (old_nid, new_nid) in schedule_pairs:
            # The alignment fallback already matched the unique caption and grid header.
            gpairs = [(0, 0)]
        else:
            gpairs = _pair_grids(old_node, new_node, budget)
        intra_pairs_by_row[row_idx] = gpairs
        for oi, ni in gpairs:
            paired_old_keys.add((old_nid, oi))
            paired_new_keys.add((new_nid, ni))

    # Pass 2: Bounded document-wide second pass over residual unpaired grids across different rows.
    residual_old: list[tuple[int, str, int]] = []
    residual_new: list[tuple[int, str, int]] = []
    for row_idx, row in enumerate(records):
        old_nid = row["old_node_id"]
        if old_nid is not None:
            for oi in range(len(old_nodes[old_nid].get("table_grids") or ())):
                if (old_nid, oi) not in paired_old_keys:
                    residual_old.append((row_idx, old_nid, oi))
        new_nid = row["new_node_id"]
        if new_nid is not None:
            for ni in range(len(new_nodes[new_nid].get("table_grids") or ())):
                if (new_nid, ni) not in paired_new_keys:
                    residual_new.append((row_idx, new_nid, ni))

    cross_matches = _pair_residual_grids_cross_node(
        residual_old, residual_new, old_nodes, new_nodes, budget,
    )
    cross_by_old_row: dict[int, list[tuple[int, int, str, int]]] = defaultdict(list)
    cross_old_keys: set[tuple[str, int]] = set()
    cross_new_keys: set[tuple[str, int]] = set()
    for (o_ridx, old_nid, oi), (n_ridx, new_nid, ni) in cross_matches:
        paired_old_keys.add((old_nid, oi))
        paired_new_keys.add((new_nid, ni))
        cross_old_keys.add((old_nid, oi))
        cross_new_keys.add((new_nid, ni))
        cross_by_old_row[o_ridx].append((oi, n_ridx, new_nid, ni))

    total_paired_tables = sum(len(v) for v in intra_pairs_by_row.values()) + len(cross_matches)
    if total_paired_tables == 0:
        has_paired_unmatched_grid = any(
            row["old_node_id"] is not None
            and row["new_node_id"] is not None
            and (bool(old_nodes[row["old_node_id"]].get("table_grids")) or bool(new_nodes[row["new_node_id"]].get("table_grids")))
            for row in records
        )
        if not has_paired_unmatched_grid:
            return {}, [], [], []

    per_table_entity_cap = min(
        budget.max_table_entities,
        max(256, budget.max_table_entities // max(1, total_paired_tables)),
    )

    row_table_info: dict[int, dict] = {}
    relations: list[dict] = []
    decisions: list[dict] = []
    limitations: list[str] = []
    rel_counter = 0

    def next_rel_id(prefix: str) -> str:
        nonlocal rel_counter
        rel_counter += 1
        return f"rel-{prefix}-{rel_counter:04d}"

    def ensure_info(r_idx: int) -> dict:
        info = row_table_info.get(r_idx)
        if info is None:
            info = {
                "table_diffs": [],
                "exclude_old": [],
                "exclude_new": [],
                "projections": [],
                "priority": "LOW",
                "warnings": set(),
                "reasons": set(),
                "signals": set(),
                "relation_ids": [],
            }
            row_table_info[r_idx] = info
        return info

    for row_idx, row in enumerate(records):
        old_nid, new_nid = row["old_node_id"], row["new_node_id"]
        old_node = old_nodes[old_nid] if old_nid is not None else None
        new_node = new_nodes[new_nid] if new_nid is not None else None
        old_grids = (old_node.get("table_grids") or []) if old_node else []
        new_grids = (new_node.get("table_grids") or []) if new_node else []
        grid_pairs = intra_pairs_by_row.get(row_idx, [])
        cross_list = sorted(cross_by_old_row.get(row_idx, []))

        has_paired_row_grids = old_node is not None and new_node is not None and bool(old_grids or new_grids)
        if not grid_pairs and not cross_list and not has_paired_row_grids:
            continue

        info = ensure_info(row_idx)
        intra_projections: list[tuple[dict, dict, list[tuple[int, int]], bool]] = []

        # 1. Intra-node grid pairs (new_node_id omitted / None as today)
        for t_idx, new_idx in grid_pairs:
            og = old_grids[t_idx]
            ng = new_grids[new_idx]
            t_res, t_rels, summary, stable_rows = _diff_single_grid(
                t_idx, og, ng, old_node, new_node, renumbered_targets, budget, per_table_entity_cap, next_rel_id,
            )
            if new_idx != t_idx:
                t_res["new_table_index"] = new_idx
            info["table_diffs"].append(t_res)
            if summary["exclude_from_b3"]:
                old_rh_spans = _repeated_panel_header_spans(og)
                new_rh_spans = _repeated_panel_header_spans(ng)
                changed_rh = {
                    idx for idx, (o_hs, n_hs) in enumerate(zip(old_rh_spans, new_rh_spans))
                    if old_node["own_text"][o_hs[0]:o_hs[1]].strip() != new_node["own_text"][n_hs[0]:n_hs[1]].strip()
                }
                info["exclude_old"].extend(_panel_exclude_spans(og, changed_rh))
                info["exclude_new"].extend(_panel_exclude_spans(ng, changed_rh))
                if not (og.get("panel_spans") or ng.get("panel_spans")
                        or _has_overlapping_rows(og) or _has_overlapping_rows(ng)):
                    same_slots = not (og.get("ocr_geometry") or ng.get("ocr_geometry")) or (
                        t_res["table_status"] == "COMPLETE"
                        and len(t_res["columns"]) == og["col_count"] == ng["col_count"]
                        and all(col["old_col"] == col["new_col"] for col in t_res["columns"])
                    )
                    intra_projections.append((og, ng, stable_rows, same_slots))
            info["priority"] = max_priority(info["priority"], summary["priority"])
            info["warnings"] |= summary["warnings"]
            info["reasons"] |= summary["reasons"]
            info["signals"] |= summary["signals"]
            if summary["overflow"] and "TABLE_BUDGET_EXCEEDED" not in limitations:
                limitations.append("TABLE_BUDGET_EXCEEDED")
            for rel in t_rels:
                relations.append(rel)
                info["relation_ids"].append(rel["relation_id"])

            decisions.append({
                "scope": f"table:{old_node['node_id']}:{t_idx}",
                "route_class": "BUDGET_LIMITED" if summary["overflow"] else "FULL_STRUCTURED",
                "stage1_strategy": "TABLE_DIFF",
                "stage2_actions": ["UNRESOLVED_FALLBACK"] if summary["overflow"] else [],
                "reason": f"Table grid {t_idx} evaluated with status={t_res['table_status']}",
                "old_node_ids": [old_node["node_id"]],
                "new_node_ids": [new_node["node_id"]],
            })

        # 2. Cross-node grid pairs attached to old_node's row with new_node_id = target_new_nid
        for t_idx, target_new_ridx, target_new_nid, new_idx in cross_list:
            og = old_grids[t_idx]
            target_new_node = new_nodes[target_new_nid]
            ng = target_new_node["table_grids"][new_idx]
            t_res, t_rels, summary, _ = _diff_single_grid(
                t_idx, og, ng, old_node, target_new_node, renumbered_targets, budget, per_table_entity_cap, next_rel_id,
            )
            t_res["new_node_id"] = target_new_nid
            if new_idx != t_idx:
                t_res["new_table_index"] = new_idx
            if _adjacent_group_headings(old_node, [og]) != _adjacent_group_headings(target_new_node, [ng]):
                t_res["review_priority"] = max_priority(t_res["review_priority"], "HIGH")
                if "TABLE_REQUIRES_MANUAL_REVIEW" not in t_res["warnings"]:
                    t_res["warnings"] = sorted([*t_res["warnings"], "TABLE_REQUIRES_MANUAL_REVIEW"])
                t_res["needs_review"] = True
                summary["priority"] = max_priority(summary["priority"], "HIGH")
                summary["warnings"].add("TABLE_REQUIRES_MANUAL_REVIEW")
                summary["reasons"].add("TABLE_REQUIRES_MANUAL_REVIEW")
            info["table_diffs"].append(t_res)
            target_info = ensure_info(target_new_ridx)
            if summary["exclude_from_b3"]:
                old_rh_spans = _repeated_panel_header_spans(og)
                new_rh_spans = _repeated_panel_header_spans(ng)
                changed_rh = {
                    idx for idx, (o_hs, n_hs) in enumerate(zip(old_rh_spans, new_rh_spans))
                    if old_node["own_text"][o_hs[0]:o_hs[1]].strip() != target_new_node["own_text"][n_hs[0]:n_hs[1]].strip()
                }
                info["exclude_old"].extend(_panel_exclude_spans(og, changed_rh))
                target_info["exclude_new"].extend(_panel_exclude_spans(ng, changed_rh))
            info["priority"] = max_priority(info["priority"], summary["priority"])
            info["warnings"] |= summary["warnings"]
            info["reasons"] |= summary["reasons"]
            info["signals"] |= summary["signals"]
            if summary["overflow"] and "TABLE_BUDGET_EXCEEDED" not in limitations:
                limitations.append("TABLE_BUDGET_EXCEEDED")
            for rel in t_rels:
                relations.append(rel)
                info["relation_ids"].append(rel["relation_id"])
                target_info["relation_ids"].append(rel["relation_id"])

            decisions.append({
                "scope": f"table:{old_node['node_id']}:{t_idx}",
                "route_class": "BUDGET_LIMITED" if summary["overflow"] else "FULL_STRUCTURED",
                "stage1_strategy": "TABLE_DIFF",
                "stage2_actions": ["UNRESOLVED_FALLBACK"] if summary["overflow"] else [],
                "reason": f"Cross-node table grid {t_idx}->{target_new_nid}:{new_idx} evaluated with status={t_res['table_status']}",
                "old_node_ids": [old_node["node_id"]],
                "new_node_ids": [target_new_nid],
            })

        # 3. Remaining unpaired grids on paired rows -> REFUSED_IRREGULAR, NEVER excluded from row B3!
        if old_node is not None and new_node is not None:
            unpaired = [i for i in range(len(old_grids)) if (old_nid, i) not in paired_old_keys]
            extra_new = sum(1 for j in range(len(new_grids)) if (new_nid, j) not in paired_new_keys)
            unpaired.extend(range(len(old_grids), len(old_grids) + max(0, extra_new - len(unpaired))))
            for extra_idx in unpaired:
                info["table_diffs"].append({
                    "table_index": extra_idx,
                    "table_status": "REFUSED_IRREGULAR",
                    "has_header": False,
                    "key_columns": [],
                    "columns": [],
                    "rows": [],
                    "review_priority": "HIGH",
                    "warnings": ["IRREGULAR_TABLE_STRUCTURE", "TABLE_REQUIRES_MANUAL_REVIEW"],
                    "needs_review": True,
                })
                info["priority"] = max_priority(info["priority"], "HIGH")
                info["warnings"] |= {"IRREGULAR_TABLE_STRUCTURE", "TABLE_REQUIRES_MANUAL_REVIEW"}
                info["reasons"] |= {"IRREGULAR_TABLE_STRUCTURE", "TABLE_REQUIRES_MANUAL_REVIEW"}

            intra_old_grids = [g for i, g in enumerate(old_grids) if (old_nid, i) not in cross_old_keys]
            intra_new_grids = [g for j, g in enumerate(new_grids) if (new_nid, j) not in cross_new_keys]
            if (intra_old_grids or intra_new_grids) and (
                _adjacent_group_headings(old_node, intra_old_grids) != _adjacent_group_headings(new_node, intra_new_grids)
            ):
                info["priority"] = max_priority(info["priority"], "HIGH")
                info["warnings"].add("TABLE_REQUIRES_MANUAL_REVIEW")
                info["reasons"].add("TABLE_REQUIRES_MANUAL_REVIEW")
                for t_res in info["table_diffs"]:
                    if t_res.get("new_node_id") is None:
                        t_res["review_priority"] = max_priority(t_res["review_priority"], "HIGH")
                        if "TABLE_REQUIRES_MANUAL_REVIEW" not in t_res["warnings"]:
                            t_res["warnings"] = sorted([*t_res["warnings"], "TABLE_REQUIRES_MANUAL_REVIEW"])
                        t_res["needs_review"] = True

            # Crossing table matches cannot be projected onto a monotone edit stream.
            if not any(left[1] > right[1] for left, right in zip(grid_pairs, grid_pairs[1:])):
                info["projections"] = intra_projections

    # Finalize deterministic ordering and prune empty info entries (e.g. paired rows whose grids all moved away)
    finalized: dict[int, dict] = {}
    for r_idx, info in row_table_info.items():
        if not (info["table_diffs"] or info["exclude_old"] or info["exclude_new"] or info["relation_ids"]):
            continue
        info["table_diffs"].sort(key=lambda diff: diff["table_index"])
        info["exclude_old"].sort()
        info["exclude_new"].sort()
        finalized[r_idx] = info

    return finalized, relations, decisions, limitations


def _diff_chunk_shifted(
    old_text: str,
    old_s: int,
    old_e: int,
    new_text: str,
    new_s: int,
    new_e: int,
    budget: AlignmentBudget,
    *,
    diff_max_gap_steps: int | None = None,
) -> tuple[list[dict], bool]:
    """Run anchor-guided step-capped diff_words_with_anchors_and_meta on [old_s:old_e] vs [new_s:new_e]
    and shift into own_text (F-M9-1 / M9-2: zero legacy product > MAX_DIFF_PAIR_WORK rejection)."""
    old_seg = old_text[old_s:old_e] if old_s < old_e else ""
    new_seg = new_text[new_s:new_e] if new_s < new_e else ""
    old_toks = tokenize_with_spans(old_seg)
    new_toks = tokenize_with_spans(new_seg)
    if [t["text"] for t in old_toks] == [t["text"] for t in new_toks]:
        return [], False

    if diff_max_gap_steps is not None:
        raw_ops, approximated, steps_used = diff_words_with_anchors_and_meta(
            old_seg, new_seg, max_gap_steps=diff_max_gap_steps,
        )
    else:
        raw_ops, approximated, steps_used = diff_words_with_anchors_and_meta(old_seg, new_seg)
    if steps_used > 0:
        budget.charge("diff_total", steps_used, "local diff")

    shifted: list[dict] = []
    for op in raw_ops:
        item = {"type": op["type"]}
        for skey, base in (("old_span", old_s), ("new_span", new_s)):
            sp = op[skey]
            item[skey] = {k: v + base for k, v in sp.items()} if sp else None
        if op.get("old_anchor") is not None:
            item["old_anchor"] = op["old_anchor"] + old_s
        if op.get("new_anchor") is not None:
            item["new_anchor"] = op["new_anchor"] + new_s
        shifted.append(item)
    return shifted, approximated


def build_table_aware_word_changes(
    old_node: dict,
    new_node: dict,
    projections: list[tuple[dict, dict, list[tuple[int, int]], bool]],
    budget: AlignmentBudget,
    *,
    diff_max_gap_steps: int | None = None,
) -> tuple[list[dict], bool]:
    """M8 §3.2 (R4-M8-3) + M9 F-16 (F-M9-1): Whitespace-token-safe per-row word_changes projection passing validate_edits()."""
    old_text = old_node["own_text"]
    new_text = new_node["own_text"]
    o_cur = old_node["body_offset"]
    n_cur = new_node["body_offset"]
    o_end_all = len(old_text)
    n_end_all = len(new_text)

    ordered = sorted(projections, key=lambda item: (item[0]["span"]["start"], item[1]["span"]["start"]))
    changes: list[dict] = []
    approximated = False

    for og, ng, stable_rows, same_slots in ordered:
        og_s, og_e = max(o_cur, og["span"]["start"]), min(o_end_all, og["span"]["end"])
        ng_s, ng_e = max(n_cur, ng["span"]["start"]), min(n_end_all, ng["span"]["end"])
        # 1. Prose before this grid
        if o_cur < og_s or n_cur < ng_s:
            ops, approx = _diff_chunk_shifted(
                old_text, o_cur, og_s, new_text, n_cur, ng_s, budget,
                diff_max_gap_steps=diff_max_gap_steps,
            )
            changes.extend(ops)
            approximated = approximated or approx

        # 2. Inside grid: walk gaps & stable matched rows in ascending offset order
        o_rows = og["rows"]
        n_rows = ng["rows"]
        prev_o_r = 0
        prev_n_r = 0
        # Ensure stable_rows are strictly increasing
        clean_stable = []
        last_o = last_n = -1
        for oi, ni in sorted(stable_rows):
            if 0 <= oi < len(o_rows) and 0 <= ni < len(n_rows) and oi > last_o and ni > last_n:
                clean_stable.append((oi, ni))
                last_o, last_n = oi, ni

        for oi, ni in clean_stable:
            # Non-LIS gap before (oi, ni)
            if prev_o_r < oi or prev_n_r < ni:
                gs_o = o_rows[prev_o_r]["span"]["start"] if prev_o_r < oi else o_rows[oi]["span"]["start"]
                ge_o = o_rows[oi - 1]["span"]["end"] if prev_o_r < oi else gs_o
                gs_n = n_rows[prev_n_r]["span"]["start"] if prev_n_r < ni else n_rows[ni]["span"]["start"]
                ge_n = n_rows[ni - 1]["span"]["end"] if prev_n_r < ni else gs_n
                ops, approx = _diff_chunk_shifted(
                    old_text, gs_o, ge_o, new_text, gs_n, ge_n, budget,
                    diff_max_gap_steps=diff_max_gap_steps,
                )
                changes.extend(ops)
                approximated = approximated or approx
            # Stable row (oi, ni)
            rs_o, re_o = o_rows[oi]["span"]["start"], o_rows[oi]["span"]["end"]
            rs_n, re_n = n_rows[ni]["span"]["start"], n_rows[ni]["span"]["end"]
            old_cells, new_cells = o_rows[oi]["cells"], n_rows[ni]["cells"]
            if same_slots and og.get("ocr_cells") and ng.get("ocr_cells") and len(old_cells) == len(new_cells):
                chunks = [
                    (left["span"]["start"], left["span"]["end"], right["span"]["start"], right["span"]["end"])
                    for left, right in zip(old_cells, new_cells)
                ]
            else:
                chunks = [(rs_o, re_o, rs_n, re_n)]
            for left_start, left_end, right_start, right_end in chunks:
                if old_text[left_start:left_end] == new_text[right_start:right_end]:
                    continue
                ops, approx = _diff_chunk_shifted(
                    old_text, left_start, left_end, new_text, right_start, right_end, budget,
                    diff_max_gap_steps=diff_max_gap_steps,
                )
                changes.extend(ops)
                approximated = approximated or approx
            prev_o_r = oi + 1
            prev_n_r = ni + 1

        # Trailing non-LIS gap after last stable row
        if prev_o_r < len(o_rows) or prev_n_r < len(n_rows):
            gs_o = o_rows[prev_o_r]["span"]["start"] if prev_o_r < len(o_rows) else og_e
            ge_o = o_rows[-1]["span"]["end"] if prev_o_r < len(o_rows) else gs_o
            gs_n = n_rows[prev_n_r]["span"]["start"] if prev_n_r < len(n_rows) else ng_e
            ge_n = n_rows[-1]["span"]["end"] if prev_n_r < len(n_rows) else gs_n
            ops, approx = _diff_chunk_shifted(
                old_text, gs_o, ge_o, new_text, gs_n, ge_n, budget,
                diff_max_gap_steps=diff_max_gap_steps,
            )
            changes.extend(ops)
            approximated = approximated or approx

        o_cur = og_e
        n_cur = ng_e

    # 3. Trailing prose after last grid
    if o_cur < o_end_all or n_cur < n_end_all:
        ops, approx = _diff_chunk_shifted(
            old_text, o_cur, o_end_all, new_text, n_cur, n_end_all, budget,
            diff_max_gap_steps=diff_max_gap_steps,
        )
        changes.extend(ops)
        approximated = approximated or approx

    return changes, approximated
