"""M8 (P6-TABLES Rev 6 + I-M8-1 Parts 1 & 2 + N6-1..6): Structure-aware table diff & whitespace-safe projection."""

from __future__ import annotations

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
from app.engines.text_diff import diff_words, diff_words_with_anchors, tokenize_with_spans

# Closed contract-header lexeme set from M8 Rev 6 §2.1(c).
_HEADER_LEXEMES = frozenset({
    "stt", "mã", "tên", "hạng mục", "mô tả", "đơn vị", "đvt", "số lượng", "sl",
    "đơn giá", "thành tiền", "giá trị", "ghi chú", "thời gian", "tiến độ",
    "item", "code", "description", "unit", "qty", "quantity", "price", "amount",
    "total", "notes",
})
_ORDINAL_HEADER_RE = re.compile(r"^(?:stt|tt|no\.?|#|số\s*thứ\s*tự)$", re.I)
_IDENTIFIER_HEADER_RE = re.compile(
    r"^(?:mã|code|id|sku|số\s*hiệu|mã\s*hàng|mã\s*sp|item\s*code|part\s*no\.?)$",
    re.I,
)
_SUMMARY_ROW_RE = re.compile(r"^(?:tổng|cộng|total)\b", re.I)
_PURE_NUM_RE = re.compile(r"^[+-−–]?\s*\d+(?:[.,\s]\d+)*(?:\s*[%‰])?$")
_ROMAN_VALS = {
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8,
    "ix": 9, "x": 10, "xi": 11, "xii": 12, "xiii": 13, "xiv": 14, "xv": 15,
    "xvi": 16, "xvii": 17, "xviii": 18, "xix": 19, "xx": 20,
}
_CROSS_REF_HINT_RE = re.compile(r"\b(?:điều|khoản|điểm)\b", re.I)


def _norm_cell(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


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
        if s.startswith(lex + " ") or s.startswith(lex + "(") or s.startswith(lex + "."):
            return True
    return False


def _detect_header(old_rows: list[list[str]], new_rows: list[list[str]]) -> bool:
    """M8 §2.1(1): Deterministic 3-rule header detection."""
    if not old_rows or not new_rows:
        return False
    r0_o, r0_n = old_rows[0], new_rows[0]
    # Rule (c): >= 2 cells in Row 0 match the closed contract-header lexeme set on either side.
    if sum(1 for c in r0_o if _cell_matches_header_lexeme(c)) >= 2:
        return True
    if sum(1 for c in r0_n if _cell_matches_header_lexeme(c)) >= 2:
        return True
    # Rule (b): Every cell in Row 0 is non-numeric while data rows contain numeric/currency/date values.
    if _row_numeric_ratio(r0_o) == 0.0 and _row_numeric_ratio(r0_n) == 0.0:
        old_data_num = any(_is_numeric_or_value_cell(c) for r in old_rows[1:] for c in r)
        new_data_num = any(_is_numeric_or_value_cell(c) for r in new_rows[1:] for c in r)
        if old_data_num or new_data_num:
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
    return False


def _is_irregular_grid(grid: dict, cell_texts: list[list[str]]) -> bool:
    """M8 §1: Conservative refusal rules (never guess merged/sparse/non-uniform grids)."""
    rows = grid.get("rows") or []
    col_count = grid.get("col_count", 0)
    if len(rows) < 2 or col_count < 2:
        return True
    if any(len(r.get("cells") or ()) != col_count for r in rows):
        return True
    # Merged-cell / sparse interior row heuristic (> 40% empty in any interior row,
    # excluding row 0 and a single final summary row starting with Tổng/Cộng/Total).
    last_idx = len(cell_texts) - 1
    for r_idx in range(1, len(cell_texts)):
        row_vals = cell_texts[r_idx]
        if r_idx == last_idx:
            first_non_empty = next((c.strip() for c in row_vals if c.strip()), "")
            if _SUMMARY_ROW_RE.match(first_non_empty):
                continue
        empty_cnt = sum(1 for c in row_vals if not c.strip())
        if empty_cnt / col_count > 0.40:
            return True
    return False


def _align_columns(
    old_rows: list[list[str]],
    new_rows: list[list[str]],
    has_header: bool,
    budget: AlignmentBudget,
) -> list[dict]:
    """M8 §2.1(2): Duplicate-safe 3-pass column alignment."""
    n_old_cols = len(old_rows[0])
    n_new_cols = len(new_rows[0])
    old_headers = old_rows[0] if has_header else [None] * n_old_cols
    new_headers = new_rows[0] if has_header else [None] * n_new_cols
    old_data = old_rows[1:] if has_header else old_rows
    new_data = new_rows[1:] if has_header else new_rows

    matched_pairs: list[tuple[int, int]] = []
    used_old: set[int] = set()
    used_new: set[int] = set()

    # Pass 1: Disambiguated exact (norm_header, occurrence_index)
    if has_header:
        occ_o: dict[str, int] = {}
        old_keyed: dict[tuple[str, int], int] = {}
        for c, h in enumerate(old_headers):
            nh = _norm_cell(h or "")
            if nh:
                idx = occ_o.get(nh, 0)
                occ_o[nh] = idx + 1
                old_keyed[(nh, idx)] = c
        occ_n: dict[str, int] = {}
        for c, h in enumerate(new_headers):
            nh = _norm_cell(h or "")
            if nh:
                idx = occ_n.get(nh, 0)
                occ_n[nh] = idx + 1
                oc = old_keyed.get((nh, idx))
                if oc is not None and oc not in used_old:
                    matched_pairs.append((oc, c))
                    used_old.add(oc)
                    used_new.add(c)

    # Pass 2: Remaining unmatched columns by data-row cell-value Jaccard >= 0.50 via quantized L2^2 assignment
    rem_old = [c for c in range(n_old_cols) if c not in used_old]
    rem_new = [c for c in range(n_new_cols) if c not in used_new]
    if rem_old and rem_new and old_data and new_data:
        old_col_sets = [{_norm_cell(r[c]) for r in old_data if r[c].strip()} for c in rem_old]
        new_col_sets = [{_norm_cell(r[c]) for r in new_data if r[c].strip()} for c in rem_new]
        matrix: list[list[float | None]] = []
        for s_o in old_col_sets:
            row_scores: list[float | None] = []
            for s_n in new_col_sets:
                union = s_o | s_n
                jacc = (len(s_o & s_n) / len(union)) if union else 0.0
                row_scores.append(jacc if jacc >= 0.50 else None)
            matrix.append(row_scores)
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

    # Pass 3: Positional fallback ONLY when unmatched columns share exact index AND zero columns were reordered in Pass 1/2.
    reordered = False
    if len(matched_pairs) >= 2:
        by_old = sorted(matched_pairs)
        reordered = any(by_old[i][1] > by_old[i + 1][1] for i in range(len(by_old) - 1))
    if not reordered:
        for c in range(min(n_old_cols, n_new_cols)):
            if c not in used_old and c not in used_new:
                matched_pairs.append((c, c))
                used_old.add(c)
                used_new.add(c)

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


def _select_business_key(
    aligned_cols: list[dict],
    old_data: list[list[str]],
    new_data: list[list[str]],
) -> tuple[list[int], set[int], set[int]]:
    """M8 §2.2: Select single or 2-col composite business key; refuse agree == 0 ties (M8-2).

    Returns (key_col_indices_into_aligned_cols, ordinal_col_indices, value_col_indices).
    """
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
        return [], ordinal_idxs, value_idxs

    def evaluate_key(key_idxs: tuple[int, ...]) -> tuple[int, int, int, tuple[int, ...]] | None:
        old_map: dict[tuple[str, ...], int] = {}
        for r_i, row in enumerate(old_data):
            kv = tuple(_norm_cell(row[aligned_cols[k]["old_col"]]) for k in key_idxs)
            if any(not part for part in kv) or kv in old_map:
                return None
            old_map[kv] = r_i
        new_map: dict[tuple[str, ...], int] = {}
        for r_j, row in enumerate(new_data):
            kv = tuple(_norm_cell(row[aligned_cols[k]["new_col"]]) for k in key_idxs)
            if any(not part for part in kv) or kv in new_map:
                return None
            new_map[kv] = r_j
        shared_keys = [kv for kv in old_map if kv in new_map]
        if not shared_keys:
            return None
        non_key = [i for i in range(len(aligned_cols)) if i not in key_idxs and i not in ordinal_idxs]
        if not non_key:
            # All other aligned columns are ordinal -> accept by shared key size
            return (len(shared_keys) * 10**6, len(shared_keys), -len(key_idxs), tuple(-k for k in key_idxs))
        agree = 0.0
        for kv in shared_keys:
            ro = old_data[old_map[kv]]
            rn = new_data[new_map[kv]]
            matches = sum(
                1 for k in non_key
                if _norm_cell(ro[aligned_cols[k]["old_col"]]) == _norm_cell(rn[aligned_cols[k]["new_col"]])
            )
            agree += matches / len(non_key)
        # M8-2: Refuse agree == 0 ties!
        if agree <= 0.0:
            return None
        return (round(agree * 10**6), len(shared_keys), -len(key_idxs), tuple(-k for k in key_idxs))

    candidates: list[tuple[tuple[int, int, int, tuple[int, ...]], list[int]]] = []
    for k in eligible:
        sc = evaluate_key((k,))
        if sc is not None:
            candidates.append((sc, [k]))
    if not candidates:
        capped = eligible[:6]
        for i in range(len(capped)):
            for j in range(i + 1, len(capped)):
                sc = evaluate_key((capped[i], capped[j]))
                if sc is not None:
                    candidates.append((sc, [capped[i], capped[j]]))
    if not candidates:
        return [], ordinal_idxs, value_idxs
    candidates.sort(key=lambda item: item[0], reverse=True)
    return candidates[0][1], ordinal_idxs, value_idxs


def _align_rows(
    aligned_cols: list[dict],
    key_idxs: list[int],
    ordinal_idxs: set[int],
    value_idxs: set[int],
    old_data: list[list[str]],
    new_data: list[list[str]],
    budget: AlignmentBudget,
) -> tuple[list[tuple[int, int]], set[tuple[int, int]]]:
    """M8 §2.3(1)-(2): Key-join O(R) + exact tuple hash + non-ordinal/non-value Jaccard fallback + Fenwick LIS."""
    matched: list[tuple[int, int]] = []
    used_old: set[int] = set()
    used_new: set[int] = set()

    # Step 1: O(R) join on selected business key K*
    if key_idxs:
        new_by_key: dict[tuple[str, ...], int] = {}
        for r_j, row in enumerate(new_data):
            kv = tuple(_norm_cell(row[aligned_cols[k]["new_col"]]) for k in key_idxs)
            new_by_key[kv] = r_j
        for r_i, row in enumerate(old_data):
            kv = tuple(_norm_cell(row[aligned_cols[k]["old_col"]]) for k in key_idxs)
            r_j = new_by_key.get(kv)
            if r_j is not None and r_j not in used_new:
                matched.append((r_i, r_j))
                used_old.add(r_i)
                used_new.add(r_j)

    # Step 2: Exact non-ordinal row-tuple hash for remaining rows
    non_ord_cols = [i for i in range(len(aligned_cols)) if i not in ordinal_idxs]
    rem_old = [i for i in range(len(old_data)) if i not in used_old]
    rem_new = [j for j in range(len(new_data)) if j not in used_new]
    if rem_old and rem_new and non_ord_cols:
        new_buckets: dict[tuple[str, ...], list[int]] = {}
        for j in rem_new:
            tup = tuple(_norm_cell(new_data[j][aligned_cols[c]["new_col"]]) for c in non_ord_cols)
            new_buckets.setdefault(tup, []).append(j)
        for i in rem_old:
            tup = tuple(_norm_cell(old_data[i][aligned_cols[c]["old_col"]]) for c in non_ord_cols)
            bucket = new_buckets.get(tup)
            if bucket:
                j = bucket.pop(0)
                matched.append((i, j))
                used_old.add(i)
                used_new.add(j)

    # Step 3: Quantized L2^2 assignment on non-ordinal, non-value cell Jaccard >= 0.50 (M8-2!)
    rem_old = [i for i in range(len(old_data)) if i not in used_old]
    rem_new = [j for j in range(len(new_data)) if j not in used_new]
    content_cols = [i for i in range(len(aligned_cols)) if i not in ordinal_idxs and i not in value_idxs]
    if not content_cols:
        content_cols = non_ord_cols
    if rem_old and rem_new and content_cols and len(rem_old) <= config.MAX_ASSIGNMENT_DIMENSION and len(rem_new) <= config.MAX_ASSIGNMENT_DIMENSION:
        old_sets = [
            {(c, _norm_cell(old_data[i][aligned_cols[c]["old_col"]])) for c in content_cols if old_data[i][aligned_cols[c]["old_col"]].strip()}
            for i in rem_old
        ]
        new_sets = [
            {(c, _norm_cell(new_data[j][aligned_cols[c]["new_col"]])) for c in content_cols if new_data[j][aligned_cols[c]["new_col"]].strip()}
            for j in rem_new
        ]
        matrix: list[list[float | None]] = []
        for s_o in old_sets:
            row_scores: list[float | None] = []
            for s_n in new_sets:
                union = s_o | s_n
                jacc = (len(s_o & s_n) / len(union)) if union else 0.0
                row_scores.append(jacc if jacc >= 0.50 else None)
            matrix.append(row_scores)
        pairs = solve_assignment(
            matrix,
            0.50,
            0.05,
            old_pos=rem_old,
            new_pos=rem_new,
            scope=(len(old_data), len(new_data)),
            old_keys=["|".join(_norm_cell(old_data[i][aligned_cols[c]["old_col"]]) for c in content_cols) for i in rem_old],
            new_keys=["|".join(_norm_cell(new_data[j][aligned_cols[c]["new_col"]]) for c in content_cols) for j in rem_new],
            budget=budget,
            stage="TABLE_ROW_ALIGN",
        )
        for ii, jj in pairs:
            matched.append((rem_old[ii], rem_new[jj]))
            used_old.add(rem_old[ii])
            used_new.add(rem_new[jj])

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
    old_cell_texts = [
        [old_text[c["span"]["start"] : c["span"]["end"]].strip() for c in r["cells"]]
        for r in old_grid["rows"]
    ]
    new_cell_texts = [
        [new_text[c["span"]["start"] : c["span"]["end"]].strip() for c in r["cells"]]
        for r in new_grid["rows"]
    ]

    # Step 1: Conservative refusal check (NEVER excluded from row B3!)
    if _is_irregular_grid(old_grid, old_cell_texts) or _is_irregular_grid(new_grid, new_cell_texts):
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

    # Step 3: Header detection, column alignment, business key selection, row alignment + Fenwick LIS
    has_header = _detect_header(old_cell_texts, new_cell_texts)
    columns = _align_columns(old_cell_texts, new_cell_texts, has_header, budget)
    aligned_cols = [c for c in columns if c["old_col"] is not None and c["new_col"] is not None]
    data_start = 1 if has_header else 0
    old_data = old_cell_texts[data_start:]
    new_data = new_cell_texts[data_start:]
    key_idxs, ordinal_idxs, value_idxs = _select_business_key(aligned_cols, old_data, new_data)
    key_old_cols = [aligned_cols[k]["old_col"] for k in key_idxs]
    matched_data, stable_data = _align_rows(aligned_cols, key_idxs, ordinal_idxs, value_idxs, old_data, new_data, budget)

    # Full grid stable row index pairs for whitespace-safe word_changes projection
    stable_grid_rows: list[tuple[int, int]] = []
    if has_header:
        stable_grid_rows.append((0, 0))
    for or_d, nr_d in sorted(stable_data):
        stable_grid_rows.append((or_d + data_start, nr_d + data_start))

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
            old_hline = old_text[old_grid["rows"][0]["span"]["start"] : old_grid["rows"][0]["span"]["end"]]
            new_hline = new_text[new_grid["rows"][0]["span"]["start"] : new_grid["rows"][0]["span"]["end"]]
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
        matched_old_set = {i for i, _ in matched_data}
        matched_new_set = {j for _, j in matched_data}
        matched_by_old = {i: j for i, j in matched_data}

        # Process matched data rows (steps c, e [I-M8-1 Part 1], f) and deleted data rows (steps d, e, f)
        for i in range(len(old_data)):
            og_idx = i + data_start
            og_row = old_grid["rows"][og_idx]
            old_line = old_text[og_row["span"]["start"] : og_row["span"]["end"]]
            if i in matched_by_old:
                j = matched_by_old[i]
                ng_idx = j + data_start
                ng_row = new_grid["rows"][ng_idx]
                new_line = new_text[ng_row["span"]["start"] : ng_row["span"]["end"]]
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
                    o_cell_span = og_row["cells"][oc]["span"]
                    n_cell_span = ng_row["cells"][nc]["span"]
                    o_val = old_text[o_cell_span["start"] : o_cell_span["end"]].strip()
                    n_val = new_text[n_cell_span["start"] : n_cell_span["end"]].strip()
                    if o_val != n_val:
                        any_cell_modified = True
                        o_raw = old_text[o_cell_span["start"] : o_cell_span["end"]]
                        n_raw = new_text[n_cell_span["start"] : n_cell_span["end"]]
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

                # Step (e) + MANDATORY CONDITION I-M8-1 Part 1:
                # Apply whole-line B3 + H3a8 safety floor on EVERY matched line pair whose line text differs,
                # REGARDLESS of TableRowDiff.status (catches deleted/added/moved columns like Case E 'Tiền tệ'!).
                line_changed = old_line != new_line
                if line_changed:
                    lp, lw, lr, ls, _, _ = eval_changed_segment(old_line, new_line)
                    row_prio = max_priority(row_prio, lp)
                    row_warns |= lw
                    row_reasons |= lr
                    row_signals |= ls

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
            ng_idx = j + data_start
            ng_row = new_grid["rows"][ng_idx]
            new_line = new_text[ng_row["span"]["start"] : ng_row["span"]["end"]]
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


def evaluate_table_diffs(
    records: list[dict],
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
    renumbered_targets: dict[str, str],
    budget: AlignmentBudget,
) -> tuple[dict[int, dict], list[dict], list[dict], list[str]]:
    """Evaluate all paired table grids across alignment rows.

    Returns:
      - row_table_info: dict keyed by row index in `records` containing:
          table_diffs, exclude_old, exclude_new, projections, priority, warnings, reasons, signals, relation_ids
      - relations: list of TABLE_ROW_MOVE NodeRelations
      - decisions: list of RoutingDecisions
      - limitations: list of limitation strings (e.g. 'TABLE_BUDGET_EXCEEDED')
    """
    # Count total paired grids up front for fair-share entity cap (M8 §3.1).
    total_paired_tables = 0
    for row in records:
        if row["old_node_id"] is None or row["new_node_id"] is None:
            continue
        on = old_nodes[row["old_node_id"]]
        nn = new_nodes[row["new_node_id"]]
        og = on.get("table_grids") or []
        ng = nn.get("table_grids") or []
        total_paired_tables += min(len(og), len(ng))

    if total_paired_tables == 0:
        # Check if any paired row has a one-sided table_grid (emit REFUSED_IRREGULAR without excluding!)
        has_one_sided = any(
            row["old_node_id"] is not None
            and row["new_node_id"] is not None
            and bool(old_nodes[row["old_node_id"]].get("table_grids")) != bool(new_nodes[row["new_node_id"]].get("table_grids"))
            for row in records
        )
        if not has_one_sided:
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

    for row_idx, row in enumerate(records):
        if row["old_node_id"] is None or row["new_node_id"] is None:
            continue
        old_node = old_nodes[row["old_node_id"]]
        new_node = new_nodes[row["new_node_id"]]
        old_grids = old_node.get("table_grids") or []
        new_grids = new_node.get("table_grids") or []
        if not old_grids and not new_grids:
            continue

        table_diffs: list[dict] = []
        exclude_old: list[tuple[int, int]] = []
        exclude_new: list[tuple[int, int]] = []
        projections: list[tuple[dict, dict, list[tuple[int, int]]]] = []
        agg_prio = "LOW"
        agg_warns: set[str] = set()
        agg_reasons: set[str] = set()
        agg_signals: set[str] = set()
        row_rel_ids: list[str] = []

        paired_count = min(len(old_grids), len(new_grids))
        for t_idx in range(paired_count):
            og = old_grids[t_idx]
            ng = new_grids[t_idx]
            t_res, t_rels, summary, stable_rows = _diff_single_grid(
                t_idx, og, ng, old_node, new_node, renumbered_targets, budget, per_table_entity_cap, next_rel_id,
            )
            table_diffs.append(t_res)
            if summary["exclude_from_b3"]:
                exclude_old.append((og["span"]["start"], og["span"]["end"]))
                exclude_new.append((ng["span"]["start"], ng["span"]["end"]))
                projections.append((og, ng, stable_rows))
            agg_prio = max_priority(agg_prio, summary["priority"])
            agg_warns |= summary["warnings"]
            agg_reasons |= summary["reasons"]
            agg_signals |= summary["signals"]
            if summary["overflow"] and "TABLE_BUDGET_EXCEEDED" not in limitations:
                limitations.append("TABLE_BUDGET_EXCEEDED")
            for rel in t_rels:
                relations.append(rel)
                row_rel_ids.append(rel["relation_id"])

            decisions.append({
                "scope": f"table:{old_node['node_id']}:{t_idx}",
                "route_class": "BUDGET_LIMITED" if summary["overflow"] else "FULL_STRUCTURED",
                "stage1_strategy": "TABLE_DIFF",
                "stage2_actions": ["UNRESOLVED_FALLBACK"] if summary["overflow"] else [],
                "reason": f"Table grid {t_idx} evaluated with status={t_res['table_status']}",
                "old_node_ids": [old_node["node_id"]],
                "new_node_ids": [new_node["node_id"]],
            })

        # Unpaired extra grids on either side -> REFUSED_IRREGULAR, NEVER excluded from row B3!
        for extra_idx in range(paired_count, max(len(old_grids), len(new_grids))):
            table_diffs.append({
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
            agg_prio = max_priority(agg_prio, "HIGH")
            agg_warns |= {"IRREGULAR_TABLE_STRUCTURE", "TABLE_REQUIRES_MANUAL_REVIEW"}
            agg_reasons |= {"IRREGULAR_TABLE_STRUCTURE", "TABLE_REQUIRES_MANUAL_REVIEW"}

        row_table_info[row_idx] = {
            "table_diffs": table_diffs,
            "exclude_old": exclude_old,
            "exclude_new": exclude_new,
            "projections": projections,
            "priority": agg_prio,
            "warnings": agg_warns,
            "reasons": agg_reasons,
            "signals": agg_signals,
            "relation_ids": row_rel_ids,
        }

    return row_table_info, relations, decisions, limitations


def _diff_chunk_shifted(
    old_text: str,
    old_s: int,
    old_e: int,
    new_text: str,
    new_s: int,
    new_e: int,
    budget: AlignmentBudget,
    *,
    allow_gap_fallback: bool = False,
) -> tuple[list[dict], bool]:
    """Run whitespace-token diff_words_with_anchors on [old_s:old_e] vs [new_s:new_e] and shift into own_text."""
    old_seg = old_text[old_s:old_e] if old_s < old_e else ""
    new_seg = new_text[new_s:new_e] if new_s < new_e else ""
    old_toks = tokenize_with_spans(old_seg)
    new_toks = tokenize_with_spans(new_seg)
    if [t["text"] for t in old_toks] == [t["text"] for t in new_toks]:
        return [], False
    product = len(old_toks) * len(new_toks)
    if product > config.MAX_DIFF_PAIR_WORK:
        if not allow_gap_fallback:
            raise AlignmentBudgetError(f"local diff: {product} > {config.MAX_DIFF_PAIR_WORK}")
        # N4-6: Line-bounded whitespace-token-safe coarse gap opcode + DIFF_SEGMENT_APPROXIMATED
        o_span = {"start": old_s + old_toks[0]["start"], "end": old_s + old_toks[-1]["end"]} if old_toks else None
        n_span = {"start": new_s + new_toks[0]["start"], "end": new_s + new_toks[-1]["end"]} if new_toks else None
        if o_span and n_span:
            return [{"type": "replace", "old_span": o_span, "new_span": n_span}], True
        if o_span:
            return [{"type": "delete", "old_span": o_span, "new_span": None, "new_anchor": new_s}], True
        if n_span:
            return [{"type": "insert", "old_span": None, "new_span": n_span, "old_anchor": old_s}], True
        return [], False

    budget.charge("diff_total", product, "local diff")
    raw_ops = diff_words_with_anchors(old_seg, new_seg)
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
    return shifted, False


def build_table_aware_word_changes(
    old_node: dict,
    new_node: dict,
    projections: list[tuple[dict, dict, list[tuple[int, int]]]],
    budget: AlignmentBudget,
) -> tuple[list[dict], bool]:
    """M8 §3.2 (R4-M8-3): Whitespace-token-safe per-row word_changes projection passing validate_edits()."""
    old_text = old_node["own_text"]
    new_text = new_node["own_text"]
    o_cur = old_node["body_offset"]
    n_cur = new_node["body_offset"]
    o_end_all = len(old_text)
    n_end_all = len(new_text)

    ordered = sorted(projections, key=lambda item: (item[0]["span"]["start"], item[1]["span"]["start"]))
    changes: list[dict] = []
    approximated = False

    for og, ng, stable_rows in ordered:
        og_s, og_e = max(o_cur, og["span"]["start"]), min(o_end_all, og["span"]["end"])
        ng_s, ng_e = max(n_cur, ng["span"]["start"]), min(n_end_all, ng["span"]["end"])
        # 1. Prose before this grid
        if o_cur < og_s or n_cur < ng_s:
            ops, approx = _diff_chunk_shifted(old_text, o_cur, og_s, new_text, n_cur, ng_s, budget)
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
                    old_text, gs_o, ge_o, new_text, gs_n, ge_n, budget, allow_gap_fallback=True,
                )
                changes.extend(ops)
                approximated = approximated or approx
            # Stable row (oi, ni)
            rs_o, re_o = o_rows[oi]["span"]["start"], o_rows[oi]["span"]["end"]
            rs_n, re_n = n_rows[ni]["span"]["start"], n_rows[ni]["span"]["end"]
            if old_text[rs_o:re_o] != new_text[rs_n:re_n]:
                ops, approx = _diff_chunk_shifted(
                    old_text, rs_o, re_o, new_text, rs_n, re_n, budget, allow_gap_fallback=True,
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
                old_text, gs_o, ge_o, new_text, gs_n, ge_n, budget, allow_gap_fallback=True,
            )
            changes.extend(ops)
            approximated = approximated or approx

        o_cur = og_e
        n_cur = ng_e

    # 3. Trailing prose after last grid
    if o_cur < o_end_all or n_cur < n_end_all:
        ops, approx = _diff_chunk_shifted(old_text, o_cur, o_end_all, new_text, n_cur, n_end_all, budget)
        changes.extend(ops)
        approximated = approximated or approx

    return changes, approximated
