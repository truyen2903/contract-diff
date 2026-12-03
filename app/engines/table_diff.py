"""M8 (P6-TABLES Rev 6 + I-M8-1 Parts 1 & 2 + N6-1..6): Structure-aware table diff & whitespace-safe projection."""

from __future__ import annotations

from collections import Counter, defaultdict, deque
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
    "stt", "mã", "tên", "hạng mục", "mô tả", "đơn vị", "đvt", "số lượng", "sl",
    "đơn giá", "thành tiền", "giá trị", "ghi chú", "thời gian", "tiến độ",
    "item", "code", "description", "unit", "qty", "quantity", "price", "amount",
    "total", "notes", "vị trí", "khối lượng", "tỷ lệ", "tiền tệ", "hạn giao", "vị trí", "khối lượng", "tỷ lệ", "tiền tệ", "hạn giao",
})
_ORDINAL_HEADER_RE = re.compile(r"^(?:stt|tt|no\.?|#|số\s*thứ\s*tự)$", re.I)
_IDENTIFIER_HEADER_RE = re.compile(
    r"^(?:mã|code|id|sku|số\s*hiệu|mã\s*hàng|mã\s*sp|item\s*code|part\s*no\.?)$",
    re.I,
)
_SUMMARY_ROW_RE = re.compile(r"^(?:tổng|cộng|total)\b", re.I)
_PURE_NUM_RE = re.compile(
    r"^(?:[+\-−–]?\s*\d+(?:[.,\s]\d+)*(?:\s*[%‰])?|\(\s*\d+(?:[.,\s]\d+)*(?:\s*[%‰])?\s*\))$"
)
_ROMAN_VALS = {
    "i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8,
    "ix": 9, "x": 10, "xi": 11, "xii": 12, "xiii": 13, "xiv": 14, "xv": 15,
    "xvi": 16, "xvii": 17, "xviii": 18, "xix": 19, "xx": 20,
}
_CROSS_REF_HINT_RE = re.compile(r"\b(?:điều|khoản|điểm)\b", re.I)


def _norm_cell(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).casefold().split())


def _cell_text(text: str, cell: dict) -> str:
    spans = [cell["span"], *cell.get("continuation_spans", ())]
    return " ".join(text[span["start"]:span["end"]].strip() for span in spans)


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


def _multi_row_header(rows: list[list[str]]) -> bool:
    if len(rows) < 3 or len(rows[0]) != len(rows[1]):
        return False
    top, leaf = rows[:2]
    group_labels = [_norm_cell(cell) for cell in top if cell.strip()]
    has_groups = (len(group_labels) < len(top) or len(set(group_labels)) < len(group_labels)
                  or any(not cell.strip() for cell in leaf))
    return (has_groups and sum(_cell_matches_header_lexeme(cell) for cell in leaf) >= 2
            and _row_numeric_ratio(leaf) == 0.0
            and all(a.strip() or b.strip() for a, b in zip(top, leaf)))


def _column_headers(rows: list[list[str]], depth: int) -> list[str | None]:
    if not depth:
        return [None] * len(rows[0])
    leaves = [next((label for label in reversed(levels) if label.strip()), "")
              for levels in zip(*rows[:depth])]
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
    # excluding row 0 and a single final summary row starting with Tổng/Cộng/Total).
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


def _align_columns(
    old_data: list[list[str]],
    new_data: list[list[str]],
    old_headers: list[str | None],
    new_headers: list[str | None],
    budget: AlignmentBudget,
) -> list[dict]:
    """Align columns by labels, cell values, or anchored positions."""
    n_old_cols = len(old_headers)
    n_new_cols = len(new_headers)

    matched_pairs: list[tuple[int, int]] = []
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

    # Pass 3: Same-width, positionally anchored grids may have unlabeled
    # columns. A label conflict or unresolved duplicate is left unpaired.
    if matched_pairs and n_old_cols == n_new_cols and all(oc == nc for oc, nc in matched_pairs):
        for c in range(n_old_cols):
            if c not in used_old and c not in used_new and not (old_labels[c] and new_labels[c]):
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


def _negative_number(value: str) -> bool:
    return (
        (value.startswith(("-", "−", "–")) or (value.startswith("(") and value.endswith(")")))
        and bool(_PURE_NUM_RE.fullmatch(value))
    )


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
    return sim if sim >= 0.50 else 0.0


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
):
    variable_cols = variable_cols or set()

    def groups(rows):
        result = defaultdict(list)
        for i, row in enumerate(rows):
            key = tuple(row[k] for k in key_idxs)
            if all(key):
                result[key].append(i)
        return result

    old_groups, new_groups = groups(old), groups(new)
    pairs = []
    for key, old_group in old_groups.items():
        new_group = new_groups.get(key)
        if not new_group:
            continue
        if len(old_group) == len(new_group) == 1:
            oi0, ni0 = old_group[0], new_group[0]
            # Non-identifier singleton key groups require at least one agreeing
            # non-key evidence cell when evidence columns exist.
            if (is_identifier or not evidence_cols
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
    return pairs


def _select_business_key(
    aligned_cols: list[dict],
    old_data: list[list[str]],
    new_data: list[list[str]],
) -> tuple[list[int], set[int], set[int], list[tuple[int, int]]]:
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
        return [], ordinal_idxs, value_idxs, []

    def normalized(data, side):
        return [tuple(_norm_cell(row[cm[f"{side}_col"]]) for cm in aligned_cols) for row in data]

    old, new = normalized(old_data, "old"), normalized(new_data, "new")
    old_frequency = [Counter(values) for values in zip(*old)]
    new_frequency = [Counter(values) for values in zip(*new)]
    identifier_cols = {
        k for k in eligible
        if any(header and _IDENTIFIER_HEADER_RE.match(_norm_cell(header))
               for header in (aligned_cols[k]["old_header"], aligned_cols[k]["new_header"]))
    }
    variable_all = {
        k for k in range(len(aligned_cols))
        if len(old_frequency[k].keys() - {""}) > 1 or len(new_frequency[k].keys() - {""}) > 1
    }
    variable = variable_all & set(eligible)
    best_score = None
    selected, selected_pairs = (), []
    capped = eligible[:6]
    keys = [(k,) for k in eligible]
    keys.extend((k, j) for i, k in enumerate(capped) for j in capped[i + 1:])
    for key in keys:
        evidence = [i for i in range(len(aligned_cols)) if i not in key and i not in ordinal_idxs]
        if any(k not in variable for k in key) and len(old) > 1 and len(new) > 1:
            continue
        is_id = len(key) == 1 and key[0] in identifier_cols
        pairs = _business_key_pairs(
            old, new, key, evidence, old_frequency, new_frequency,
            is_identifier=is_id, variable_cols=variable_all,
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
    return list(selected), ordinal_idxs, value_idxs, selected_pairs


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
) -> tuple[list[tuple[int, int]], set[tuple[int, int]]]:
    """Align by business key, exact row content, then unambiguous content overlap."""
    matched = list(key_pairs)
    used_old = {i for i, _ in matched}
    used_new = {j for _, j in matched}

    # Step 2: Exact non-ordinal row-tuple hash for remaining rows
    non_ord_cols = [i for i in range(len(aligned_cols)) if i not in ordinal_idxs]
    rem_old = [i for i in range(len(old_data)) if i not in used_old]
    rem_new = [j for j in range(len(new_data)) if j not in used_new]
    if rem_old and rem_new and non_ord_cols:
        old_buckets: dict[tuple[str, ...], list[int]] = {}
        new_buckets: dict[tuple[str, ...], list[int]] = {}
        for i in rem_old:
            tup = tuple(_norm_cell(old_data[i][aligned_cols[c]["old_col"]]) for c in non_ord_cols)
            if any(tup):
                old_buckets.setdefault(tup, []).append(i)
        for j in rem_new:
            tup = tuple(_norm_cell(new_data[j][aligned_cols[c]["new_col"]]) for c in non_ord_cols)
            if any(tup):
                new_buckets.setdefault(tup, []).append(j)
        for tup, old_occ in old_buckets.items():
            new_occ = new_buckets.get(tup)
            if not new_occ:
                continue
            for i, j in _match_identical_bucket(old_occ, new_occ, ordinal_idxs, aligned_cols, old_data, new_data):
                matched.append((i, j))
                used_old.add(i)
                used_new.add(j)

    # Step 3: Quantized L2^2 assignment on non-ordinal, non-value cell similarity >= 0.50 (M8-2!)
    rem_old = [i for i in range(len(old_data)) if i not in used_old]
    rem_new = [j for j in range(len(new_data)) if j not in used_new]
    content_cols = [i for i in range(len(aligned_cols)) if i not in ordinal_idxs and i not in value_idxs]
    if not content_cols:
        content_cols = non_ord_cols

    def _run_assignment_step(cols_to_score, *, threshold: float, require_text_sim: bool = False):
        nonlocal rem_old, rem_new
        if not (rem_old and rem_new and cols_to_score
                and len(rem_old) <= config.MAX_ASSIGNMENT_DIMENSION
                and len(rem_new) <= config.MAX_ASSIGNMENT_DIMENSION):
            return
        old_vals = [
            {c: _norm_cell(old_data[i][aligned_cols[c]["old_col"]])
             for c in cols_to_score if old_data[i][aligned_cols[c]["old_col"]].strip()}
            for i in rem_old
        ]
        new_vals = [
            {c: _norm_cell(new_data[j][aligned_cols[c]["new_col"]])
             for c in cols_to_score if new_data[j][aligned_cols[c]["new_col"]].strip()}
            for j in rem_new
        ]
        matrix: list[list[float | None]] = []
        for vo in old_vals:
            row_scores: list[float | None] = []
            for vn in new_vals:
                shared = 0.0
                text_sim_ok = not require_text_sim
                for c in cols_to_score:
                    ov, nv = vo.get(c, ""), vn.get(c, "")
                    if ov and nv:
                        sim = _cell_token_similarity(ov, nv) if ov != nv else 1.0
                        shared += sim
                        if require_text_sim and c in content_cols and sim >= 0.50:
                            text_sim_ok = True
                denom = len(vo) + len(vn) - shared
                jacc = (shared / denom) if denom > 0 else 0.0
                row_scores.append(jacc if text_sim_ok and jacc >= threshold else None)
            matrix.append(row_scores)
        _keep_mutual_best(matrix)
        pairs = solve_assignment(matrix, threshold, 0.05, budget=budget, stage="TABLE_ROW_ALIGN")
        for ii, jj in pairs:
            matched.append((rem_old[ii], rem_new[jj]))
            used_old.add(rem_old[ii])
            used_new.add(rem_new[jj])
        rem_old = [i for i in range(len(old_data)) if i not in used_old]
        rem_new = [j for j in range(len(new_data)) if j not in used_new]

    _run_assignment_step(content_cols, threshold=0.50)

    # Step 3b: If text-only rows remain unmatched and value columns exist, allow
    # pairing when a non-value text cell has strong token overlap (>= 0.50) AND
    # overall non-ordinal row similarity (including values) >= 0.60.
    if rem_old and rem_new and value_idxs and content_cols != non_ord_cols:
        _run_assignment_step(non_ord_cols, threshold=0.60, require_text_sim=True)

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

    # Step 3: Header detection, column alignment, business key selection, row alignment + Fenwick LIS
    has_header = old_multi or new_multi or _detect_header(old_cell_texts, new_cell_texts)
    old_start = 2 if old_multi else int(_detect_header(old_cell_texts, old_cell_texts) if new_multi else has_header)
    new_start = 2 if new_multi else int(_detect_header(new_cell_texts, new_cell_texts) if old_multi else has_header)
    old_data = old_cell_texts[old_start:]
    new_data = new_cell_texts[new_start:]
    columns = _align_columns(old_data, new_data, _column_headers(old_cell_texts, old_start),
                             _column_headers(new_cell_texts, new_start), budget)
    aligned_cols = [c for c in columns if c["old_col"] is not None and c["new_col"] is not None]
    key_idxs, ordinal_idxs, value_idxs, key_pairs = _select_business_key(aligned_cols, old_data, new_data)
    key_old_cols = [aligned_cols[k]["old_col"] for k in key_idxs]
    matched_data, stable_data = _align_rows(aligned_cols, key_pairs, ordinal_idxs, value_idxs, old_data, new_data, budget)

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
        matched_old_set = {i for i, _ in matched_data}
        matched_new_set = {j for _, j in matched_data}
        matched_by_old = {i: j for i, j in matched_data}

        # Process matched data rows (steps c, e [I-M8-1 Part 1], f) and deleted data rows (steps d, e, f)
        for i in range(len(old_data)):
            og_idx = i + old_start
            og_row = old_grid["rows"][og_idx]
            old_line = old_text[og_row["span"]["start"] : og_row["span"]["end"]]
            if i in matched_by_old:
                j = matched_by_old[i]
                ng_idx = j + new_start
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
                    o_val = old_data[i][oc]
                    n_val = new_data[j][nc]
                    if o_val.split() != n_val.split():
                        any_cell_modified = True
                        o_raw = _cell_diff_input(old_text, og_row["cells"][oc])
                        n_raw = _cell_diff_input(new_text, ng_row["cells"][nc])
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
            ng_idx = j + new_start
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


def _pair_grids(old_node: dict, new_node: dict, budget: AlignmentBudget) -> list[tuple[int, int]]:
    """Require a clear, mutual best match by grid content and nearby captions."""

    def profiles(node):
        text = node["own_text"]
        previous_end = node.get("body_offset", 0)
        heading_span = node.get("heading_span")
        if heading_span and heading_span["end"] > previous_end:
            previous_end = heading_span["end"]
        for grid in node.get("table_grids", ()):
            rows = [[_norm_cell(_cell_text(text, cell)) for cell in row["cells"]] for row in grid["rows"]]
            values = set().union(*rows) - {""}
            first = set(rows[0]) - {""}
            body_rows = rows[1:] if len(rows) > 1 else rows
            features = {
                ("c", ci, val)
                for row in body_rows
                for ci, val in enumerate(row)
                if val
            }
            features.update(("r", tuple(row)) for row in body_rows if any(row))
            caption_lines = [_norm_cell(line) for line in text[previous_end:grid["span"]["start"]].splitlines()
                             if line.strip()][-2:]
            caption_tokens = {tok for line in caption_lines for tok in line.split()}
            yield values, first, features, caption_lines, caption_tokens
            previous_end = grid["span"]["end"]

    def overlap(left, right):
        if not left or not right:
            return 0.0
        shared = len(left & right)
        return shared / (len(left) + len(right) - shared)

    old, new = list(profiles(old_node)), list(profiles(new_node))
    multi = len(old) > 1 or len(new) > 1
    old_feat_freq = Counter(f for _, _, feats, _, _ in old for f in feats) if multi else Counter()
    new_feat_freq = Counter(f for _, _, feats, _, _ in new for f in feats) if multi else Counter()
    old_cap_freq = Counter(t for _, _, _, _, toks in old for t in toks) if multi else Counter()
    new_cap_freq = Counter(t for _, _, _, _, toks in new for t in toks) if multi else Counter()

    def weighted_overlap(left, right, freq_l, freq_r):
        if not left or not right:
            return 0.0
        union = left | right
        num = sum(1.0 / max(freq_l.get(item, 0), freq_r.get(item, 0), 1) for item in (left & right))
        den = sum(1.0 / max(freq_l.get(item, 0), freq_r.get(item, 0), 1) for item in union)
        return num / den if den > 0 else 0.0

    scores: dict[tuple[int, int], float] = {}
    for oi, (ov, oh, ofeat, ocap_lines, ocap_toks) in enumerate(old):
        for ni, (nv, nh, nfeat, ncap_lines, ncap_toks) in enumerate(new):
            try:
                budget.charge("score_work", min(len(ov), len(nv)) + min(len(oh), len(nh)) + 1, "TABLE_GRID_ALIGN")
            except AlignmentBudgetError:
                return []
            body = overlap(ov, nv)
            headers = overlap(oh, nh)
            shared_labels = sum(_cell_matches_header_lexeme(label) for label in oh & nh)
            if body < 0.35 and shared_labels < 2 and not (headers >= 0.50 and body >= 0.20):
                continue
            if multi:
                w_body = weighted_overlap(ofeat, nfeat, old_feat_freq, new_feat_freq)
                eff_body = 0.4 * body + 0.6 * w_body
                w_cap = weighted_overlap(ocap_toks, ncap_toks, old_cap_freq, new_cap_freq)
                cap_bonus = 0.15 * w_cap
            else:
                eff_body = body
                cap_bonus = 0.15 if ocap_lines and ocap_lines[-1] == (ncap_lines[-1] if ncap_lines else "") else 0.0
            score = 0.7 * eff_body + 0.3 * headers + cap_bonus
            if score >= 0.35:
                scores[(oi, ni)] = score

    def unambiguous(choices):
        if choices and (len(choices) == 1 or choices[0][0] - choices[1][0] >= 0.05):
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

        grid_pairs = _pair_grids(old_node, new_node, budget)
        for t_idx, new_idx in grid_pairs:
            og = old_grids[t_idx]
            ng = new_grids[new_idx]
            t_res, t_rels, summary, stable_rows = _diff_single_grid(
                t_idx, og, ng, old_node, new_node, renumbered_targets, budget, per_table_entity_cap, next_rel_id,
            )
            if new_idx != t_idx:
                t_res["new_table_index"] = new_idx
            table_diffs.append(t_res)
            if summary["exclude_from_b3"]:
                old_rh_spans = _repeated_panel_header_spans(og)
                new_rh_spans = _repeated_panel_header_spans(ng)
                changed_rh = {
                    idx for idx, (o_hs, n_hs) in enumerate(zip(old_rh_spans, new_rh_spans))
                    if old_node["own_text"][o_hs[0]:o_hs[1]].strip() != new_node["own_text"][n_hs[0]:n_hs[1]].strip()
                }
                exclude_old.extend(_panel_exclude_spans(og, changed_rh))
                exclude_new.extend(_panel_exclude_spans(ng, changed_rh))
                if not og.get("panel_spans") and not ng.get("panel_spans"):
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
        paired_old = {oi for oi, _ in grid_pairs}
        paired_new = {ni for _, ni in grid_pairs}
        unpaired = [i for i in range(len(old_grids)) if i not in paired_old]
        extra_new = len(new_grids) - len(paired_new)
        # A refused grid on each side can share one review record.
        unpaired.extend(range(len(old_grids), len(old_grids) + max(0, extra_new - len(unpaired))))
        for extra_idx in unpaired:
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

        # Crossing table matches cannot be projected onto a monotone edit
        # stream. The enclosing node's regular word diff covers those spans.
        if any(left[1] > right[1] for left, right in zip(grid_pairs, grid_pairs[1:])):
            projections = []
        row_table_info[row_idx] = {
            "table_diffs": sorted(table_diffs, key=lambda diff: diff["table_index"]),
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
    projections: list[tuple[dict, dict, list[tuple[int, int]]]],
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

    for og, ng, stable_rows in ordered:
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
            if old_text[rs_o:re_o] != new_text[rs_n:re_n]:
                ops, approx = _diff_chunk_shifted(
                    old_text, rs_o, re_o, new_text, rs_n, re_n, budget,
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
