"""Compact own_text spans and their piecewise mapping to the B1 line ledger."""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import dataclass, replace

from app.core import config
from app.engines.alignment_budget import AlignmentBudget, AlignmentBudgetError, AlignmentResultTooLargeError
from app.engines.budget_tier import has_automatic_budget_raise, resolve_alignment_budget_kwargs
from app.engines.clause_aligner import ALIGNMENT_CONFIG, align_anchored_documents, align_documents
from app.engines.change_guard import symmetric_unexplained_changes, unexplained_changes
from app.engines.diff_router import detect_paragraph_moves, route_stage1
from app.engines.entity_delta import pair_entities
from app.engines.entity_extractor import (
    _mask_excluded_spans, canonical_cross_ref, extract_direct_modalities, extract_entities, named_headings,
)
from app.engines.legal_tokens import _TOKEN_RE, tokenize_legal_spans
from app.engines.relationship_recovery import recover_relationships
from app.engines.review_priority import PRIORITY_RANK, classify_pair, max_priority, prose_risk_codes
import unicodedata
from app.engines.similarity import (
    BENIGN_FORMAT_PUNCT as _BENIGN_SENTENCE_PUNCT,
    body_start,
    canonical_label_key,
    extract_number_span,
    is_polarity_safe_format_only as _is_polarity_safe_format_only,
)
from app.engines.structural_review import (
    NumberedReferences, apply_structural_review, contextual_reference_pairs, is_numbered_reference,
)
from app.engines.table_diff import _diff_chunk_shifted, build_table_aware_word_changes, evaluate_table_diffs
from app.engines.text_diff import (
    detect_moved_text,
    diff_words,
    diff_words_with_anchors,
    diff_words_with_anchors_and_meta,
    tokenize_with_spans,
)
from app.extractors.ocr_lite.critical import critical_tokens
from app.parsers.contract_parser import TABLE_PARSE_BUDGET_WARNING

_ORIG_DIFF_WORDS = diff_words


def source_segments(node, lines, starts, claimed, *, allow_empty_tab_rows=False):
    result = []
    own = 0
    for span in node["source_spans"]:
        first = bisect_left(starts, span["clean_char_start"])
        stop = bisect_left(starts, span["clean_char_end"])
        if (first == stop or lines[first]["clean_start"] != span["clean_char_start"]
                or lines[stop - 1]["clean_end"] != span["clean_char_end"]):
            raise ValueError("source span does not follow line boundaries")
        for i in range(first, stop):
            line = lines[i]
            end = own + len(line["text"])
            has_content = bool(line["text"].strip()) or (allow_empty_tab_rows and "\t" in line["text"])
            if (claimed[i] or node["own_text"][own:end] != line["text"] or line["page_number"] != span["page_number"]
                    or line["masked"] or not has_content):
                raise ValueError("source line ownership mismatch")
            claimed[i] = 1
            segment = {"own_start": own, "own_end": end, "page": line["page_number"],
                       "clean_start": line["clean_start"], "clean_end": line["clean_end"],
                       "raw_start": line["raw_start"], "raw_end": line["raw_end"],
                       "raw_exact": line.get("raw_offsets_exact", False)}
            last = result[-1] if result else None
            if (last and last["page"] == segment["page"] and last["raw_exact"] and segment["raw_exact"]
                    and last["clean_end"] + 1 == segment["clean_start"]
                    and last["raw_end"] + 1 == segment["raw_start"]):
                for field in ("own_end", "clean_end", "raw_end"):
                    last[field] = segment[field]
            else:
                result.append(segment)
            own = end + 1
    if max(0, own - 1) != len(node["own_text"]):
        raise ValueError("source map does not cover own_text")
    return result


def source_locations(segments, span):
    if span is None:
        return []
    result = []
    first = bisect_right(segments, span["start"], key=lambda segment: segment["own_end"])
    for i in range(first, len(segments)):
        segment = segments[i]
        if segment["own_start"] >= span["end"]:
            break
        start = max(segment["own_start"], span["start"]) - segment["own_start"]
        end = min(segment["own_end"], span["end"]) - segment["own_start"]
        if start < end:
            exact = segment["raw_exact"]
            result.append({"page": segment["page"], "clean_start": segment["clean_start"] + start,
                           "clean_end": segment["clean_start"] + end, "raw_exact": exact,
                           "raw_start": segment["raw_start"] + start if exact else segment["raw_start"],
                           "raw_end": segment["raw_start"] + end if exact else segment["raw_end"]})
    return result


def compact_document(tree, side):
    lines = tree["lines"]
    starts = [line["clean_start"] for line in lines]
    claimed = bytearray(len(lines))
    allow_empty_tab_rows = "scan_scope" in tree
    nodes = []
    for node in tree["nodes"]:
        item = {k: node[k] for k in ("node_id", "node_type", "parent_id", "section_context",
                                      "number_label", "title", "own_text", "warnings")}
        item["body_offset"], _ = body_start(node["own_text"], node["number_label"])
        item["number_span"] = extract_number_span(node["own_text"], node["number_label"], item["body_offset"])
        for opt_key in ("label_span", "heading_span", "body_span", "layout_bbox"):
            if node.get(opt_key) is not None:
                item[opt_key] = node[opt_key]
        if node.get("paragraph_boundaries"):
            item["paragraph_boundaries"] = list(node["paragraph_boundaries"])
        if node.get("table_grids"):
            item["table_grids"] = list(node["table_grids"])
        segments = source_segments(node, lines, starts, claimed, allow_empty_tab_rows=allow_empty_tab_rows)
        item["source_segments"] = segments
        item["raw_offsets_exact"] = all(s["raw_exact"] for s in segments)
        nodes.append(item)
    if any(
        not used and not line["masked"] and (line["text"].strip() or (allow_empty_tab_rows and "\t" in line["text"]))
        for used, line in zip(claimed, lines)
    ):
        raise ValueError("incomplete source line ownership")
    return {"side": side, "nodes": nodes, "source_type": tree["source_type"], "page_count": tree["page_count"],
            "warnings": tree["warnings"], "page_warnings": tree["page_warnings"], "needs_review": tree["needs_review"]}


def _changed_tokens(old_text, new_text, ops, offsets=(0, 0)):
    count = 0
    for op in ops:
        for key, text, offset in (("old_span", old_text, offsets[0]), ("new_span", new_text, offsets[1])):
            span = op.get(key)
            if span:
                count += len(text[span["start"] + offset:span["end"] + offset].split())
    return count


_BURIED_BLOCK = 15
_BURIED_LINES = 3


def _op_lines(old_text, new_text, op, offsets=(0, 0)):
    lines = 0
    for key, text, offset in (("old_span", old_text, offsets[0]), ("new_span", new_text, offsets[1])):
        span = op.get(key)
        if span:
            lines = max(lines, text[span["start"] + offset:span["end"] + offset].count("\n") + 1)
    return lines


def _coarse_projection_regions(old_text, new_text, projected):
    """Yield complete, adjacent opcode groups that cover a block of rows on both sides."""
    for start, op in enumerate(projected):
        stop = start + 1
        if op["type"] == "replace":
            old, new = op["old_span"], op["new_span"]
        else:
            adjacent = projected[start:stop + 1]
            if {item["type"] for item in adjacent} != {"delete", "insert"}:
                continue
            deletion, insertion = adjacent if op["type"] == "delete" else adjacent[::-1]
            old, new = deletion["old_span"], insertion["new_span"]
            old_anchor, new_anchor = insertion.get("old_anchor"), deletion.get("new_anchor")
            if old_anchor is None or new_anchor is None:
                continue
            old_edge = old["end"] if op["type"] == "delete" else old["start"]
            new_edge = new["start"] if op["type"] == "delete" else new["end"]
            if (old_text[min(old_anchor, old_edge):max(old_anchor, old_edge)].strip()
                    or new_text[min(new_anchor, new_edge):max(new_anchor, new_edge)].strip()):
                continue
            stop += 1
        if all(text.count("\n", span["start"], span["end"]) + 1 >= _BURIED_LINES
               for text, span in ((old_text, old), (new_text, new))):
            yield start, stop, old, new


def _table_position_rows(text, span):
    # Include original tab positions even when token spans omit empty edge cells.
    if span["start"] >= span["end"]:
        return
    start = text.rfind("\n", 0, span["start"]) + 1
    stop = text.find("\n", span["end"] - 1)
    for line in text[start:stop if stop >= 0 else len(text)].split("\n"):
        end = start + len(line)
        if end > span["start"] and start < span["end"] and "\t" in line:
            cells = [" ".join(cell.split()) for cell in line.split("\t")]
            occupied = tuple((i, cell) for i, cell in enumerate(cells) if cell)
            if occupied:
                yield cells[0], occupied, len(cells), start, end
        start = end + 1


def _transferred_table_rows(old_keyed, new_keyed):
    removed = defaultdict(set)
    added = defaultdict(set)
    for key, before in old_keyed.items():
        after = new_keyed[key]
        before_cells, after_cells = dict(before), dict(after)
        for index, value in before:
            if index and after_cells.get(index) != value:
                removed[value].add((key, index not in after_cells))
        for index, value in after:
            if index and before_cells.get(index) != value:
                added[value].add((key, index not in before_cells))

    keys = set()
    for value in removed.keys() & added.keys():
        locations = removed[value] | added[value]
        involved = {key for key, _ in locations}
        if len(involved) > 1 and any(vacant for _, vacant in locations):
            keys.update(involved)
    return keys


def _changed_repeated_row_keys(before, after):
    return {key for key in before.keys() & after.keys()
            if max(len(before[key]), len(after[key])) > 1 and before[key] != after[key]}


def _has_unresolved_table_positions(old_text, new_text, old_span, new_span):
    """Spot positional changes a whitespace-blind word diff cannot preserve."""
    before = list(_table_position_rows(old_text, old_span))
    after = list(_table_position_rows(new_text, new_span))
    old_rows, new_rows = ([(key, cells) for key, cells, _, _, _ in rows] for rows in (before, after))
    grids = []
    for rows in (old_rows, new_rows):
        keyed = defaultdict(list)
        for key, cells in rows:
            if key:
                keyed[key].append(cells)
        grids.append(keyed)
    if _changed_repeated_row_keys(*grids):
        return True
    old_keys = Counter(key for key, _ in old_rows if key)
    new_keys = Counter(key for key, _ in new_rows if key)
    common = {key for key in old_keys.keys() & new_keys.keys() if old_keys[key] == new_keys[key] == 1}
    old_keyed = {key: cells for key, cells in old_rows if key in common}
    new_keyed = {key: cells for key, cells in new_rows if key in common}
    if tuple(old_keyed) != tuple(new_keyed):
        return True

    # An unchanged value can move even while the first cell of its row is edited.
    def columns_by_value(rows):
        result = defaultdict(Counter)
        for key, cells, slots, _, _ in rows:
            if key in common:
                continue  # Compare paired rows locally, so unrelated edits cannot look like a move.
            for index, value in cells:
                if index:
                    result[value][index, slots, len(cells) < slots] += 1
        return result

    widths = Counter(width for _, _, width, _, _ in before + after)
    nominal = max(widths, key=lambda width: (widths[width], width), default=0)
    old_values, new_values = columns_by_value(before), columns_by_value(after)
    for value in old_values.keys() & new_values.keys():
        old_slots, new_slots = old_values[value], new_values[value]
        added = new_slots - old_slots
        for i, old_width, old_empty in old_slots - new_slots:
            for j, new_width, new_empty in added:
                # Cancel unchanged occurrences first so duplicates cannot mask a move.
                # A much narrower continuation line alone does not establish a column.
                comparable = old_width == new_width or min(old_width, new_width) >= nominal - 1
                if i != j and (comparable or old_empty or new_empty):
                    return True

    old_slot_map = {key: slots for key, _, slots, _, _ in before if key in common}
    new_slot_map = {key: slots for key, _, slots, _, _ in after if key in common}
    for key, before_row in old_keyed.items():
        after_row = new_keyed[key]
        old_w, new_w = old_slot_map[key], new_slot_map[key]
        if old_w != new_w and (min(old_w, new_w) >= nominal - 1 or len(before_row) < old_w or len(after_row) < new_w):
            return True
        if before_row == after_row:
            continue
        before_columns = {index for index, _ in before_row}
        after_columns = {index for index, _ in after_row}
        if before_columns - after_columns and after_columns - before_columns:
            return True
        before_slots, after_slots = defaultdict(set), defaultdict(set)
        for index, cell in before_row:
            before_slots[cell].add(index)
        for index, cell in after_row:
            after_slots[cell].add(index)
        if any(before_slots[cell] != after_slots[cell] for cell in before_slots.keys() & after_slots.keys()):
            return True
    # If a value leaves a slot empty and reappears in another row (or fills a
    # previously empty slot there), a word diff can align the value with itself.
    if _transferred_table_rows(old_keyed, new_keyed):
        return True
    if _column_crossing_pairs(
        _region_table_rows(old_text, old_span),
        _region_table_rows(new_text, new_span),
        old_non_tab=_non_tab_tokens(old_text, old_span),
        new_non_tab=_non_tab_tokens(new_text, new_span),
    ):
        return True

    # An unchanged sequence of row words can still be reassigned to different cells.
    # Check it independently of the key, which may itself have moved between slots.
    def layouts(rows):
        result = defaultdict(set)
        order = []
        for _, cells in rows:
            if cells:
                text = " ".join(cell for _, cell in cells)
                result[text].add(cells)
                order.append(text)
        return result, order

    old_layouts, old_order = layouts(old_rows)
    new_layouts, new_order = layouts(new_rows)
    shared = old_layouts.keys() & new_layouts.keys()
    if any(old_layouts[row] != new_layouts[row] for row in shared):
        return True
    old_counts, new_counts = Counter(old_order), Counter(new_order)
    unique = {row for row in shared if old_counts[row] == new_counts[row] == 1}
    return [row for row in old_order if row in unique] != [row for row in new_order if row in unique]


@dataclass(frozen=True)
class _TableRow:
    index: int
    key: str
    occupied: tuple[tuple[int, str], ...]
    slots: int
    raw_cells: tuple[tuple[int, int, str], ...]
    clamped_cells: tuple[tuple[int, int, str], ...]
    words: str
    body_words: str
    tok_start: int
    tok_end: int
    line_start: int
    line_end: int
    complete: bool


def _region_table_rows(text, span):
    """Parse tab-delimited rows intersecting span with raw and clamped cell bounds."""
    if span["start"] >= span["end"]:
        return []
    rows = []
    start = text.rfind("\n", 0, span["start"]) + 1
    stop = text.find("\n", span["end"] - 1)
    span_start, span_end = span["start"], span["end"]
    for line in text[start:stop if stop >= 0 else len(text)].split("\n"):
        end = start + len(line)
        if end > span_start and start < span_end and "\t" in line:
            raw_cells = []
            clamped_cells = []
            pos = start
            for part in line.split("\t"):
                part_end = pos + len(part)
                norm = " ".join(part.split())
                raw_cells.append((pos, part_end, norm))
                cs = min(max(pos, span_start), span_end)
                ce = min(max(part_end, span_start), span_end)
                clamped_cells.append((cs, ce, norm))
                pos = part_end + 1
            occupied = tuple((i, norm) for i, (_, _, norm) in enumerate(raw_cells) if norm)
            if occupied:
                lo, hi = max(start, span_start), min(end, span_end)
                complete = not text[start:lo].strip() and not text[hi:end].strip()
                slice_text = text[lo:hi]
                tok_start = lo + len(slice_text) - len(slice_text.lstrip())
                tok_end = hi - (len(slice_text) - len(slice_text.rstrip()))
                non_key = [cell for i, cell in occupied if i > 0]
                body_words = " ".join(non_key) if len(non_key) >= 2 else ""
                rows.append(_TableRow(
                    index=len(rows),
                    key=raw_cells[0][2],
                    occupied=occupied,
                    slots=len(raw_cells),
                    raw_cells=tuple(raw_cells),
                    clamped_cells=tuple(clamped_cells),
                    words=" ".join(cell for _, cell in occupied),
                    body_words=body_words,
                    tok_start=tok_start,
                    tok_end=tok_end,
                    line_start=start,
                    line_end=end,
                    complete=complete,
                ))
        start = end + 1
    return rows


def _trim_span(text, start, end):
    if start >= end:
        return start, start
    chunk = text[start:end]
    if not chunk.strip():
        return start, start
    lo = start + len(chunk) - len(chunk.lstrip())
    hi = end - (len(chunk) - len(chunk.rstrip()))
    return lo, hi


def _find_wrapped_row_end(side_rows, start_idx, other_row, side_text, other_all_keys, nominal):
    """Detect when consecutive full-content narrow lines wrap a single wide row."""
    first = side_rows[start_idx]
    if (not first.complete or other_row.slots != nominal or first.slots >= other_row.slots
            or len(first.occupied) != first.slots or len(other_row.occupied) != other_row.slots):
        return None
    combined = [norm for _, _, norm in first.raw_cells]
    end_idx = start_idx
    while len(combined) < other_row.slots and end_idx + 1 < len(side_rows):
        nxt = side_rows[end_idx + 1]
        if (not nxt.complete or side_text[side_rows[end_idx].line_end:nxt.line_start].strip()
                or len(nxt.occupied) != nxt.slots or (nxt.key and nxt.key in other_all_keys)):
            break
        combined.extend(norm for _, _, norm in nxt.raw_cells)
        end_idx += 1
    if end_idx == start_idx or len(combined) != other_row.slots:
        return None
    other_norms = [norm for _, _, norm in other_row.raw_cells]
    if combined == other_norms:
        return end_idx
    if combined[0] == other_norms[0] and sum(a == b for a, b in zip(combined, other_norms)) >= other_row.slots - 1:
        return end_idx
    return None


def _interval_compatible(anchor, other):
    """True if other lies strictly before, strictly after, or fully inside anchor on both sides."""
    o_lo, o_hi, n_lo, n_hi = anchor
    bo_lo, bo_hi, bn_lo, bn_hi = other
    return (
        (bo_hi < o_lo and bn_hi < n_lo)
        or (bo_lo > o_hi and bn_lo > n_hi)
        or (o_lo <= bo_lo and bo_hi <= o_hi and n_lo <= bn_lo and bn_hi <= n_hi)
    )


def _repeated_group_can_diff_by_row(o_grp, n_grp):
    """True when adjacent rows sharing a key only have safe, in-place cell edits."""
    if len(o_grp) != len(n_grp) or any(o.slots != n.slots for o, n in zip(o_grp, n_grp)):
        return False
    removed, added = defaultdict(set), defaultdict(set)
    changed_indices = []
    for idx, (o_row, n_row) in enumerate(zip(o_grp, n_grp)):
        if o_row.occupied == n_row.occupied:
            continue
        changed_indices.append(idx)
        o_cols = {c for c, _ in o_row.occupied}
        n_cols = {c for c, _ in n_row.occupied}
        if o_cols - n_cols and n_cols - o_cols:
            return False
        before, after = dict(o_row.occupied), dict(n_row.occupied)
        row_rem, row_add = set(), set()
        for col, val in o_row.occupied:
            if col and after.get(col) != val:
                removed[val].add(idx)
                row_rem.add(val)
        for col, val in n_row.occupied:
            if col and before.get(col) != val:
                added[val].add(idx)
                row_add.add(val)
        if row_rem & row_add:
            return False
    if any(len(removed[v] | added[v]) > 1 for v in removed.keys() & added.keys()):
        return False
    old_words = {r.words for r in o_grp}
    new_words = {r.words for r in n_grp}
    if any(o_grp[i].words != n_grp[i].words and (o_grp[i].words in new_words or n_grp[i].words in old_words)
           for i in changed_indices):
        return False
    emptied_cols = {
        c for idx in changed_indices
        for c in ({c for c, _ in o_grp[idx].occupied} - {c for c, _ in n_grp[idx].occupied})
    }
    filled_cols = {
        c for idx in changed_indices
        for c in ({c for c, _ in n_grp[idx].occupied} - {c for c, _ in o_grp[idx].occupied})
    }
    if emptied_cols & filled_cols:
        return False
    if len(changed_indices) > 1:
        o_sets = [{(c, norm) for c, (_, _, norm) in enumerate(r.raw_cells) if c > 0} for r in o_grp]
        n_sets = [{(c, norm) for c, (_, _, norm) in enumerate(r.raw_cells) if c > 0} for r in n_grp]
        for idx in changed_indices:
            stable = o_sets[idx] & n_sets[idx]
            if not stable or any(
                j != idx and (stable <= o_sets[j] or stable <= n_sets[j])
                for j in range(len(o_grp))
            ):
                return False
    return True


def _unique_row_pairs(left_map, right_map):
    return {
        (left_map[k][0].index, right_map[k][0].index)
        for k in left_map.keys() & right_map.keys()
        if len(left_map[k]) == len(right_map[k]) == 1
    }


def _non_tab_tokens(text, span):
    """Collect whitespace tokens from non-tab lines intersecting span (OCR-fragmented rows)."""
    if span["start"] >= span["end"]:
        return set()
    tokens = set()
    start = text.rfind("\n", 0, span["start"]) + 1
    stop = text.find("\n", span["end"] - 1)
    span_start, span_end = span["start"], span["end"]
    for line in text[start:stop if stop >= 0 else len(text)].split("\n"):
        end = start + len(line)
        if end > span_start and start < span_end and "\t" not in line:
            lo, hi = max(start, span_start), min(end, span_end)
            tokens.update(text[lo:hi].split())
        start = end + 1
    return tokens


def _is_fragmented_counterpart(row, opp_non_tab):
    """True when an unmatched tab-row's key and tokens already exist as non-tab OCR lines opposite."""
    if not opp_non_tab or not row.key:
        return False
    row_tokens = row.words.split()
    if not row_tokens or row.key.split()[0] not in opp_non_tab:
        return False
    matched = sum(1 for tok in row_tokens if tok in opp_non_tab)
    return matched >= max(len(row_tokens) - 1, (len(row_tokens) + 1) // 2)


def _column_crossing_pairs(old_rows, new_rows, unique_key_pairs=None, *, old_non_tab=None, new_non_tab=None):
    """Detect column-level inversions and renumbering shifts over non-identical rows."""
    if not old_rows or not new_rows:
        return set()
    if unique_key_pairs is None:
        old_by_key, new_by_key = defaultdict(list), defaultdict(list)
        for rows, by_key in ((old_rows, old_by_key), (new_rows, new_by_key)):
            for row in rows:
                if row.key:
                    by_key[row.key].append(row)
        unique_key_pairs = _unique_row_pairs(old_by_key, new_by_key)

    exact_old = {oi for oi, ni in unique_key_pairs
                 if old_rows[oi].occupied == new_rows[ni].occupied and old_rows[oi].slots == new_rows[ni].slots}
    exact_new = {ni for oi, ni in unique_key_pairs
                 if old_rows[oi].occupied == new_rows[ni].occupied and old_rows[oi].slots == new_rows[ni].slots}
    frag_old = {r.index for r in old_rows if r.index not in exact_old and _is_fragmented_counterpart(r, new_non_tab)}
    frag_new = {r.index for r in new_rows if r.index not in exact_new and _is_fragmented_counterpart(r, old_non_tab)}

    def row_signatures(row):
        non_key = tuple((c, v) for c, v in row.occupied if c >= 1)
        if not non_key:
            return
        # Single-column signatures for all non-key cells.
        for c, v in non_key:
            yield ("col", c), v
        # Pairwise and leave-one-out composite signatures catch multi-column keys.
        k = len(non_key)
        if k >= 3:
            limit = min(k, 8)
            for i in range(limit):
                ci, vi = non_key[i]
                for j in range(i + 1, limit):
                    cj, vj = non_key[j]
                    yield ("pair", ci, cj), (vi, vj)
            if 4 <= k <= 12:
                for drop in range(k):
                    sig = non_key[:drop] + non_key[drop + 1:]
                    yield ("drop", non_key[drop][0]), sig

    changed_old_by_sig = defaultdict(lambda: defaultdict(list))
    changed_new_by_sig = defaultdict(lambda: defaultdict(list))
    for rows, skip_set, by_sig in (
        (old_rows, exact_old | frag_old, changed_old_by_sig),
        (new_rows, exact_new | frag_new, changed_new_by_sig),
    ):
        for row in rows:
            if row.index in skip_set or row.slots < 3:
                continue
            for bucket, sig in row_signatures(row):
                by_sig[bucket][sig].append(row)

    key_map_old = {oi: ni for oi, ni in unique_key_pairs}
    key_map_new = {ni: oi for oi, ni in unique_key_pairs}

    def non_key_diffs(o_row, n_row):
        o_map = {c: v for c, v in o_row.occupied if c > 0}
        n_map = {c: v for c, v in n_row.occupied if c > 0}
        return sum(1 for c in o_map.keys() | n_map.keys() if o_map.get(c) != n_map.get(c))

    unchanged_sigs = set()
    for oi in exact_old:
        if old_rows[oi].slots < 3:
            continue
        for bucket, sig in row_signatures(old_rows[oi]):
            unchanged_sigs.add((bucket, sig))

    def is_disturbed_pair(oi, ni):
        return old_rows[oi].words != new_rows[ni].words and non_key_diffs(old_rows[oi], new_rows[ni]) >= 2

    disturbed_old = {
        r.index for r in old_rows
        if r.index not in frag_old and (
            r.index not in key_map_old or is_disturbed_pair(r.index, key_map_old[r.index])
        )
    }
    disturbed_new = {
        r.index for r in new_rows
        if r.index not in frag_new and (
            r.index not in key_map_new or is_disturbed_pair(key_map_new[r.index], r.index)
        )
    }

    def sig_width(bucket, sig):
        if bucket[0] == "col":
            return 1
        if bucket[0] == "pair":
            return 2
        return len(sig)

    crossing = set()
    self_confirm_width = defaultdict(int)
    disturbed_cross_candidates = []

    for bucket in changed_old_by_sig.keys() & changed_new_by_sig.keys():
        pairs_c = list(_unique_row_pairs(changed_old_by_sig[bucket], changed_new_by_sig[bucket]))
        # Same-signature inversions across all non-identical rows catch single & composite reorders.
        for idx_a, (oi_a, ni_a) in enumerate(pairs_c):
            for oi_b, ni_b in pairs_c[idx_a + 1:]:
                if (oi_a - oi_b) * (ni_a - ni_b) < 0:
                    crossing.add((oi_a, oi_a, ni_a, ni_a))
                    crossing.add((oi_b, oi_b, ni_b, ni_b))
        for oi, ni in pairs_c:
            # Find the signature value shared by (oi, ni) in this bucket.
            # Every unique pair in changed_old_by_sig[bucket] & changed_new_by_sig[bucket] matches one sig.
            row_sigs = dict(row_signatures(old_rows[oi]))
            sig = row_sigs.get(bucket)
            if sig is None or (bucket, sig) in unchanged_sigs:
                continue
            width = sig_width(bucket, sig)
            if key_map_old.get(oi) == ni:
                if width > self_confirm_width[(oi, ni)]:
                    self_confirm_width[(oi, ni)] = width
            elif oi in disturbed_old and ni in disturbed_new:
                disturbed_cross_candidates.append((oi, ni, width))

    # A disturbed cross-row match contradicts a key pair when one side is orphaned (deleted/added row
    # causing renumbering) or when a disturbed key partner lacks a self-confirming signature at least
    # as strong as the cross-row match. Stable-key rows with their own unchanged identifiers stay intact.
    for oi, ni, width in disturbed_cross_candidates:
        o_partner = key_map_old.get(oi)
        n_partner = key_map_new.get(ni)
        if o_partner is None and n_partner is None:
            continue
        if o_partner is None or n_partner is None:
            crossing.add((oi, oi, ni, ni))
        elif (self_confirm_width[(oi, o_partner)] < width
              or self_confirm_width[(n_partner, ni)] < width):
            crossing.add((oi, oi, ni, ni))
    return crossing


def _projection_row_plan(old_text, new_text, old, new, *, doc_old_keys=None, doc_new_keys=None):
    """Build monotonic, non-crossing row anchors and contiguous repeated-key groups."""
    old_rows = _region_table_rows(old_text, old)
    new_rows = _region_table_rows(new_text, new)
    if not old_rows or not new_rows:
        return old_rows, new_rows, []

    old_by_key, new_by_key = defaultdict(list), defaultdict(list)
    old_by_words, new_by_words = defaultdict(list), defaultdict(list)
    old_by_body, new_by_body = defaultdict(list), defaultdict(list)
    old_by_key_col1, new_by_key_col1 = defaultdict(list), defaultdict(list)
    for rows, by_key, by_words, by_body, by_kc in (
        (old_rows, old_by_key, old_by_words, old_by_body, old_by_key_col1),
        (new_rows, new_by_key, new_by_words, new_by_body, new_by_key_col1),
    ):
        for row in rows:
            col1 = row.raw_cells[1][2] if len(row.raw_cells) > 1 else ""
            if row.key:
                by_key[row.key].append(row)
                if col1:
                    by_kc[(row.key, col1)].append(row)
            by_words[row.words].append(row)
            if row.body_words:
                by_body[row.body_words].append(row)

    widths = Counter(row.slots for row in old_rows + new_rows)
    nominal = max(widths, key=lambda width: (widths[width], width), default=0)
    all_old_keys = set(old_by_key.keys()) | (doc_old_keys or set())
    all_new_keys = set(new_by_key.keys()) | (doc_new_keys or set())

    unique_key_pairs = _unique_row_pairs(old_by_key, new_by_key)
    key_intervals = set()
    for oi, ni in unique_key_pairs:
        o_end = _find_wrapped_row_end(old_rows, oi, new_rows[ni], old_text, all_new_keys, nominal)
        n_end = (
            _find_wrapped_row_end(new_rows, ni, old_rows[oi], new_text, all_old_keys, nominal)
            if o_end is None else None
        )
        key_intervals.add((oi, o_end if o_end is not None else oi, ni, n_end if n_end is not None else ni))

    word_intervals = {(oi, oi, ni, ni) for oi, ni in _unique_row_pairs(old_by_words, new_by_words)}
    body_intervals = {(oi, oi, ni, ni) for oi, ni in _unique_row_pairs(old_by_body, new_by_body)}
    col_crossing = _column_crossing_pairs(
        old_rows, new_rows, unique_key_pairs,
        old_non_tab=_non_tab_tokens(old_text, old),
        new_non_tab=_non_tab_tokens(new_text, new),
    )

    repeated_keys = {
        k for k in old_by_key.keys() & new_by_key.keys()
        if max(len(old_by_key[k]), len(new_by_key[k])) > 1
    }
    kc_crossing = {
        (oi, oi, ni, ni)
        for (k, col1), o_list in old_by_key_col1.items()
        if k in repeated_keys and len(o_list) == 1 and len(new_by_key_col1.get((k, col1), ())) == 1
        for oi, ni in ((o_list[0].index, new_by_key_col1[(k, col1)][0].index),)
    }

    changed_repeated = _changed_repeated_row_keys(
        {k: [r.occupied for r in rows] for k, rows in old_by_key.items()},
        {k: [r.occupied for r in rows] for k, rows in new_by_key.items()},
    )
    for k in repeated_keys:
        if [r.slots for r in old_by_key[k]] != [r.slots for r in new_by_key[k]]:
            changed_repeated.add(k)

    group_candidates = []
    group_boxes = []
    safe_repeated_rows = set()
    for k in changed_repeated:
        o_grp, n_grp = old_by_key[k], new_by_key[k]
        if not all(r.complete for r in o_grp) or not all(r.complete for r in n_grp):
            continue
        if _repeated_group_can_diff_by_row(o_grp, n_grp):
            safe_repeated_rows.update((o_r.index, o_r.index, n_r.index, n_r.index) for o_r, n_r in zip(o_grp, n_grp))
            continue
        o_contiguous = all(
            b.index == a.index + 1 and not old_text[a.line_end:b.line_start].strip()
            for a, b in zip(o_grp, o_grp[1:])
        )
        n_contiguous = all(
            b.index == a.index + 1 and not new_text[a.line_end:b.line_start].strip()
            for a, b in zip(n_grp, n_grp[1:])
        )
        if o_contiguous and n_contiguous:
            box = (o_grp[0].index, o_grp[-1].index, n_grp[0].index, n_grp[-1].index)
            group_candidates.append(box)
            group_boxes.append(box)

    all_matches = key_intervals | word_intervals | body_intervals | col_crossing | kc_crossing | safe_repeated_rows
    row_candidates = key_intervals | word_intervals | body_intervals | safe_repeated_rows

    def inside_any_group(interval):
        o_lo, o_hi, n_lo, n_hi = interval
        return any(
            (go_lo <= o_hi and o_lo <= go_hi) or (gn_lo <= n_hi and n_lo <= gn_hi)
            for go_lo, go_hi, gn_lo, gn_hi in group_boxes
        )

    anchors = []
    for box in group_candidates:
        if all(_interval_compatible(box, other) for other in all_matches):
            anchors.append(("group", *box))
    for box in row_candidates:
        o_lo, o_hi, n_lo, n_hi = box
        if not (all(old_rows[i].complete for i in range(o_lo, o_hi + 1))
                and all(new_rows[j].complete for j in range(n_lo, n_hi + 1))):
            continue
        if inside_any_group(box):
            continue
        if all(_interval_compatible(box, other) for other in all_matches):
            anchors.append(("row", *box))

    anchors.sort(key=lambda item: (item[1], item[3]))
    # Ensure strict non-overlap among selected anchors (e.g. two intersecting group boxes).
    clean_anchors = []
    for idx, item in enumerate(anchors):
        o_lo, o_hi, n_lo, n_hi = item[1:]
        overlaps = any(
            j != idx and (
                (other[1] <= o_hi and o_lo <= other[2])
                or (other[3] <= n_hi and n_lo <= other[4])
            )
            for j, other in enumerate(anchors)
        )
        if not overlaps:
            clean_anchors.append(item)
    return old_rows, new_rows, clean_anchors


def _token_table_locations(text, base, tokens, rows):
    """Map each token in a gap to (row_idx, col_idx, slots) if inside a tab-row, else None."""
    locs = []
    row_idx = 0
    num_rows = len(rows)
    for tok in tokens:
        ts, te = base + tok["start"], base + tok["end"]
        while row_idx < num_rows and rows[row_idx].line_end <= ts:
            row_idx += 1
        if row_idx < num_rows and rows[row_idx].line_start <= ts and te <= rows[row_idx].line_end:
            row = rows[row_idx]
            col = None
            for c_idx, (cs, ce, _) in enumerate(row.raw_cells):
                if cs <= ts and te <= ce:
                    col = c_idx
                    break
            locs.append((row_idx, col, row.slots) if col is not None else None)
        else:
            locs.append(None)
    return locs


def _gap_ops_preserve_table_structure(old_text, new_text, o_s, o_e, n_s, n_e, ops, old_tabs, new_tabs):
    """Verify post-diff invariants: unchanged tab tokens keep column, slot width, 1-to-1 row, and order."""
    old_toks = tokenize_with_spans(old_text[o_s:o_e])
    new_toks = tokenize_with_spans(new_text[n_s:n_e])
    old_locs = _token_table_locations(old_text, o_s, old_toks, old_tabs)
    new_locs = _token_table_locations(new_text, n_s, new_toks, new_tabs)

    row_o_to_n = defaultdict(set)
    row_n_to_o = defaultdict(set)
    matched_old_rows = set()
    matched_new_rows = set()

    def record_unchanged(oi_idx, ni_idx):
        oloc, nloc = old_locs[oi_idx], new_locs[ni_idx]
        if oloc is not None and nloc is not None:
            orow, ocol, oslots = oloc
            nrow, ncol, nslots = nloc
            if ocol != ncol or oslots != nslots:
                return False
            row_o_to_n[orow].add(nrow)
            row_n_to_o[nrow].add(orow)
            matched_old_rows.add(orow)
            matched_new_rows.add(nrow)
        return True

    oi = ni = 0
    num_old, num_new = len(old_toks), len(new_toks)
    for op in ops:
        osp, nsp = op.get("old_span"), op.get("new_span")
        while ((osp is not None and oi < num_old and o_s + old_toks[oi]["start"] < osp["start"])
               or (nsp is not None and ni < num_new and n_s + new_toks[ni]["start"] < nsp["start"])):
            if oi >= num_old or ni >= num_new or not record_unchanged(oi, ni):
                return False
            oi += 1
            ni += 1
        op_o_locs = []
        if osp is not None:
            while oi < num_old and o_s + old_toks[oi]["end"] <= osp["end"]:
                op_o_locs.append(old_locs[oi])
                oi += 1
        op_n_locs = []
        if nsp is not None:
            while ni < num_new and n_s + new_toks[ni]["end"] <= nsp["end"]:
                op_n_locs.append(new_locs[ni])
                ni += 1
        if op["type"] == "replace":
            o_tab = [loc for loc in op_o_locs if loc is not None]
            n_tab = [loc for loc in op_n_locs if loc is not None]
            if o_tab and n_tab:
                o_rows_hit = {r for r, _, _ in o_tab}
                n_rows_hit = {r for r, _, _ in n_tab}
                if len(o_rows_hit) > 1 or len(n_rows_hit) > 1:
                    return False
                if {c for _, c, _ in o_tab} != {c for _, c, _ in n_tab}:
                    return False
                if {s for _, _, s in o_tab} != {s for _, _, s in n_tab}:
                    return False
                orow, nrow = next(iter(o_rows_hit)), next(iter(n_rows_hit))
                row_o_to_n[orow].add(nrow)
                row_n_to_o[nrow].add(orow)

    while oi < num_old and ni < num_new:
        if not record_unchanged(oi, ni):
            return False
        oi += 1
        ni += 1

    if (any(len(targets) > 1 for targets in row_o_to_n.values())
            or any(len(sources) > 1 for sources in row_n_to_o.values())):
        return False

    for orow, targets in row_o_to_n.items():
        nrow = next(iter(targets))
        if len(old_tabs) == len(new_tabs) >= 2 and orow != nrow:
            return False
        o_cols = {c for c, _ in old_tabs[orow].occupied}
        n_cols = {c for c, _ in new_tabs[nrow].occupied}
        if o_cols - n_cols and n_cols - o_cols:
            return False

    unmatched_old_words = {old_tabs[i].words for i in range(len(old_tabs)) if i not in matched_old_rows}
    unmatched_new_words = {new_tabs[j].words for j in range(len(new_tabs)) if j not in matched_new_rows}
    if unmatched_old_words & unmatched_new_words:
        return False
    return True


def _moved_cell_values(old_rows, new_rows, anchors):
    """Find non-empty cell values moved between columns or transferred across trusted rows."""
    removed, added = defaultdict(set), defaultdict(set)
    moved = set()
    row_pairs = [
        (o_lo, old_rows[o_lo], new_rows[n_lo])
        for kind, o_lo, o_hi, n_lo, n_hi in anchors
        if kind == "row" and o_lo == o_hi and n_lo == n_hi
    ]
    for row_id, o_row, n_row in row_pairs:
        if o_row.slots != n_row.slots or o_row.occupied == n_row.occupied:
            continue
        before = dict(o_row.occupied)
        after = dict(n_row.occupied)
        row_removed, row_added = set(), set()
        for col, val in o_row.occupied:
            if col and after.get(col) != val:
                removed[val].add((row_id, col not in after))
                row_removed.add(val)
        for col, val in n_row.occupied:
            if col and before.get(col) != val:
                added[val].add((row_id, col not in before))
                row_added.add(val)
        moved.update(row_removed & row_added)
    for val in removed.keys() & added.keys():
        locations = removed[val] | added[val]
        if len({row_i for row_i, _ in locations}) > 1 and (
            len(val.split()) > 1 or any(vacant for _, vacant in locations)
        ):
            moved.add(val)
    return moved


def _refine_with_row_plan(old_text, new_text, old, new, budget, max_gap_steps,
                          *, doc_old_keys=None, doc_new_keys=None):
    """Partition a coarse region by monotonic row anchors, preserving ambiguous blocks locally."""
    old_rows, new_rows, anchors = _projection_row_plan(
        old_text, new_text, old, new, doc_old_keys=doc_old_keys, doc_new_keys=doc_new_keys,
    )
    moved_values = _moved_cell_values(old_rows, new_rows, anchors)
    changes = []
    excluded_tokens = 0
    has_fine_edit = False
    left, right = old["start"], new["start"]

    def emit_preserved(o_s, o_e, n_s, n_e):
        nonlocal excluded_tokens
        ops = (
            {"type": "delete", "old_span": {"start": o_s, "end": o_e},
             "new_span": None, "new_anchor": n_s},
            {"type": "insert", "old_span": None,
             "new_span": {"start": n_s, "end": n_e}, "old_anchor": o_e},
        )
        changes.extend(ops)
        excluded_tokens += _changed_tokens(old_text, new_text, ops)

    def process_gap(gap_old_end, gap_new_end):
        nonlocal excluded_tokens, has_fine_edit
        o_s, o_e = _trim_span(old_text, left, gap_old_end)
        n_s, n_e = _trim_span(new_text, right, gap_new_end)
        if o_s >= o_e and n_s >= n_e:
            return False
        if o_s >= o_e:
            op = {"type": "insert", "old_span": None,
                  "new_span": {"start": n_s, "end": n_e}, "old_anchor": left}
            changes.append(op)
            if _op_lines(old_text, new_text, op) >= _BURIED_LINES:
                excluded_tokens += _changed_tokens(old_text, new_text, [op])
            elif _is_fine_table_edit(old_text, new_text, op):
                has_fine_edit = True
            return False
        if n_s >= n_e:
            op = {"type": "delete", "old_span": {"start": o_s, "end": o_e},
                  "new_span": None, "new_anchor": right}
            changes.append(op)
            if _op_lines(old_text, new_text, op) >= _BURIED_LINES:
                excluded_tokens += _changed_tokens(old_text, new_text, [op])
            elif _is_fine_table_edit(old_text, new_text, op):
                has_fine_edit = True
            return False

        gap_old_span = {"start": o_s, "end": o_e}
        gap_new_span = {"start": n_s, "end": n_e}
        gap_old_tabs = _region_table_rows(old_text, gap_old_span)
        gap_new_tabs = _region_table_rows(new_text, gap_new_span)
        if gap_old_tabs and gap_new_tabs and _has_unresolved_table_positions(
            old_text, new_text, gap_old_span, gap_new_span,
        ):
            emit_preserved(o_s, o_e, n_s, n_e)
            return False
        ops, approximated = _diff_chunk_shifted(
            old_text, o_s, o_e, new_text, n_s, n_e, budget, diff_max_gap_steps=max_gap_steps,
        )
        if approximated:
            return True
        if gap_old_tabs and gap_new_tabs and not _gap_ops_preserve_table_structure(
            old_text, new_text, o_s, o_e, n_s, n_e, ops, gap_old_tabs, gap_new_tabs,
        ):
            emit_preserved(o_s, o_e, n_s, n_e)
            return False
        changes.extend(ops)
        if any(_is_fine_table_edit(old_text, new_text, op) for op in ops):
            has_fine_edit = True
        return False

    for kind, o_lo, o_hi, n_lo, n_hi in anchors:
        o_start, o_end = old_rows[o_lo].tok_start, old_rows[o_hi].tok_end
        n_start, n_end = new_rows[n_lo].tok_start, new_rows[n_hi].tok_end
        if process_gap(o_start, n_start):
            return [], True, 0, False

        if kind == "group":
            emit_preserved(o_start, o_end, n_start, n_end)
        else:
            o_slice, n_slice = old_rows[o_lo:o_hi + 1], new_rows[n_lo:n_hi + 1]
            if len(o_slice) == 1 and len(n_slice) == 1:
                o_row, n_row = o_slice[0], n_slice[0]
                if o_row.slots != n_row.slots:
                    emit_preserved(o_start, o_end, n_start, n_end)
                elif o_row.occupied == n_row.occupied:
                    pass
                else:
                    for (ocs, oce, onorm), (ncs, nce, nnorm) in zip(o_row.clamped_cells, n_row.clamped_cells):
                        if onorm == nnorm:
                            continue
                        ops, approximated = _diff_chunk_shifted(
                            old_text, ocs, oce, new_text, ncs, nce, budget, diff_max_gap_steps=max_gap_steps,
                        )
                        if approximated:
                            return [], True, 0, False
                        changes.extend(ops)
                        if onorm in moved_values:
                            excluded_tokens += sum(
                                len(old_text[op["old_span"]["start"]:op["old_span"]["end"]].split())
                                for op in ops if op.get("old_span")
                            )
                        if nnorm in moved_values:
                            excluded_tokens += sum(
                                len(new_text[op["new_span"]["start"]:op["new_span"]["end"]].split())
                                for op in ops if op.get("new_span")
                            )
                        if ((bool(onorm) and onorm not in moved_values)
                                or (bool(nnorm) and nnorm not in moved_values)) and any(
                            _is_fine_table_edit(old_text, new_text, op) for op in ops
                        ):
                            has_fine_edit = True
            else:
                o_cells = [cell for row in o_slice for cell in row.clamped_cells]
                n_cells = [cell for row in n_slice for cell in row.clamped_cells]
                for (ocs, oce, onorm), (ncs, nce, nnorm) in zip(o_cells, n_cells):
                    if onorm == nnorm:
                        continue
                    ops, approximated = _diff_chunk_shifted(
                        old_text, ocs, oce, new_text, ncs, nce, budget, diff_max_gap_steps=max_gap_steps,
                    )
                    if approximated:
                        return [], True, 0, False
                    changes.extend(ops)
                    if any(_is_fine_table_edit(old_text, new_text, op) for op in ops):
                        has_fine_edit = True
        left, right = o_end, n_end

    if process_gap(old["end"], new["end"]):
        return [], True, 0, False
    return changes, False, excluded_tokens, has_fine_edit


def _is_fine_table_edit(old_text, new_text, op):
    if _op_lines(old_text, new_text, op) >= _BURIED_LINES:
        return False
    if op["type"] == "replace":
        return True
    span, text = (op["old_span"], old_text) if op["type"] == "delete" else (op["new_span"], new_text)
    value = text[span["start"]:span["end"]]
    return len(value.split()) <= 3 and bool(critical_tokens(value))


def _refine_table_projection(old_node, new_node, projected, budget, diff_max_gap_steps):
    """Refine only a proven coarse slice, keeping cell edits outside the slice intact."""
    old_text, new_text = old_node["own_text"], new_node["own_text"]
    regions = list(_coarse_projection_regions(old_text, new_text, projected))
    if not regions:
        return projected
    doc_old_keys = {key for key, *_ in _table_position_rows(old_text, {"start": 0, "end": len(old_text)}) if key}
    doc_new_keys = {key for key, *_ in _table_position_rows(new_text, {"start": 0, "end": len(new_text)}) if key}
    used = Counter(i for start, stop, _, _ in regions for i in range(start, stop))
    result, cursor = [], 0
    for start, stop, old, new in regions:
        if any(used[i] != 1 for i in range(start, stop)):
            continue
        count = _changed_tokens(old_text, new_text, projected[start:stop])
        if count < _BURIED_BLOCK:
            continue
        finer, approximated, excluded, has_fine = _refine_with_row_plan(
            old_text, new_text, old, new, budget, diff_max_gap_steps,
            doc_old_keys=doc_old_keys, doc_new_keys=doc_new_keys,
        )
        refined_before = count - excluded
        refined_after = _changed_tokens(old_text, new_text, finer) - excluded
        if (approximated or not has_fine or refined_before < _BURIED_BLOCK
                or refined_before <= 2 * refined_after + 10):
            continue
        result.extend(projected[cursor:start])
        result.extend(finer)
        cursor = stop
    return result + projected[cursor:]


def add_local_changes(records, old, new, budget, *, row_table_info=None, diff_max_gap_steps=None):
    total_opcodes = 0
    approx_rows: list[int] = []
    for row_idx, row in enumerate(records):
        changes = []
        row["word_changes"] = changes
        if row["category"] not in ("MODIFIED", "MOVED_AND_MODIFIED", "ADDED", "DELETED"):
            continue
        pair = (old.get(row["old_node_id"]), new.get(row["new_node_id"]))
        paired = pair[0] is not None and pair[1] is not None
        tinfo = (row_table_info or {}).get(row_idx)
        if paired and tinfo and tinfo["projections"] and diff_words is _ORIG_DIFF_WORDS:
            projected_ops, approximated = build_table_aware_word_changes(
                pair[0], pair[1], tinfo["projections"], budget,
                diff_max_gap_steps=diff_max_gap_steps,
            )
            if not approximated:
                projected_ops = _refine_table_projection(pair[0], pair[1], projected_ops, budget, diff_max_gap_steps)
        if paired and tinfo and tinfo["projections"] and diff_words is _ORIG_DIFF_WORDS and projected_ops is not None:
            if total_opcodes + len(projected_ops) > config.MAX_CHANGE_OPCODES:
                raise AlignmentResultTooLargeError("too many change opcodes")
            total_opcodes += len(projected_ops)
            changes.extend(projected_ops)
            if approximated:
                row["warnings"] = sorted(set(row["warnings"]) | {"DIFF_SEGMENT_APPROXIMATED", "TABLE_REQUIRES_MANUAL_REVIEW"})
                row["needs_review"] = True
                row["_diff_approximated"] = True
                approx_rows.append(row_idx)
                tinfo["warnings"].update({"DIFF_SEGMENT_APPROXIMATED", "TABLE_REQUIRES_MANUAL_REVIEW"})
                tinfo["reasons"].update({"DIFF_SEGMENT_APPROXIMATED", "TABLE_REQUIRES_MANUAL_REVIEW"})
                tinfo["priority"] = max_priority(tinfo["priority"], "HIGH")
            continue
        offsets = [n["body_offset"] if n else 0 for n in pair]
        bodies = [n["own_text"][offset:] if n else "" for n, offset in zip(pair, offsets)]
        # M9 F-16 (M9-2): Removed legacy product > MAX_DIFF_PAIR_WORK pre-diff rejection;
        # charge actual anchor-guided diff steps and enforce S3/S8 on coarse approximation.
        if diff_words is _ORIG_DIFF_WORDS:
            if diff_max_gap_steps is not None:
                diff_items, approximated, steps_used = diff_words_with_anchors_and_meta(
                    *bodies, max_gap_steps=diff_max_gap_steps,
                )
            else:
                diff_items, approximated, steps_used = diff_words_with_anchors_and_meta(*bodies)
            if steps_used > 0:
                budget.charge("diff_total", steps_used, "local diff")
        else:
            product = len(tokenize_with_spans(bodies[0])) * len(tokenize_with_spans(bodies[1]))
            budget.charge("diff_total", product, "local diff")
            diff_items = diff_words(*bodies)
            approximated = False
        if approximated:
            row["warnings"] = sorted(set(row["warnings"]) | {"DIFF_SEGMENT_APPROXIMATED"})
            row["needs_review"] = True
            row["_diff_approximated"] = True
            approx_rows.append(row_idx)
        for change in diff_items:
            total_opcodes += 1
            if total_opcodes > config.MAX_CHANGE_OPCODES:
                raise AlignmentResultTooLargeError("too many change opcodes")
            item = {"type": change["type"]}
            for side, offset in zip(("old_span", "new_span"), offsets):
                span = change[side]
                item[side] = {k: value + offset for k, value in span.items()} if span else None
            if paired:
                if change.get("old_anchor") is not None:
                    item["old_anchor"] = change["old_anchor"] + offsets[0]
                if change.get("new_anchor") is not None:
                    item["new_anchor"] = change["new_anchor"] + offsets[1]
            changes.append(item)
    return approx_rows


def _label_predicates(old_node, new_node):
    ko = canonical_label_key(old_node.get("number_label")) if old_node else None
    kn = canonical_label_key(new_node.get("number_label")) if new_node else None
    paired = old_node is not None and new_node is not None
    renumbered = paired and ko is not None and kn is not None and ko != kn
    label_one_sided = paired and ((ko is None) != (kn is None))
    label_format_only = (
        paired and ko == kn and old_node.get("number_label") != new_node.get("number_label")
    )
    label_change = None
    if paired and ko != kn:
        label_change = {
            "old_label": old_node.get("number_label"),
            "new_label": new_node.get("number_label"),
            "old_canonical": ko,
            "new_canonical": kn,
            "old_span": old_node.get("number_span"),
            "new_span": new_node.get("number_span"),
            "kind": "RENUMBERED" if renumbered else ("ADDED" if ko is None else "DELETED"),
        }
    return ko, kn, renumbered, label_one_sided, label_format_only, label_change


def _has_only_formatting_residue(old_node, new_node, word_changes, deltas) -> bool:
    """F-03C / M2-3 / M2-B1: Delegates verbatim to canonical similarity.is_polarity_safe_format_only."""
    return _is_polarity_safe_format_only(old_node, new_node, word_changes, deltas, ())


def _compute_change_types(row, old_node, new_node, *, body_format_only: bool) -> tuple[list[str], dict | None]:
    _, _, renumbered, label_one_sided, label_format_only, label_change = _label_predicates(old_node, new_node)
    cat = row["category"]
    types: set[str] = set()
    if cat == "ADDED":
        types.add("ADDED")
    elif cat == "DELETED":
        types.add("DELETED")
    elif cat == "UNCHANGED":
        if label_one_sided:
            types.add("LABEL_CHANGED")
        elif label_format_only:
            types.add("FORMAT_CHANGED")
    elif cat == "RENUMBERED":
        types.add("RENUMBERED")
    elif cat == "MODIFIED":
        types.add("FORMAT_CHANGED" if body_format_only else "CONTENT_MODIFIED")
        if renumbered:
            types.add("RENUMBERED")
        if label_one_sided:
            types.add("LABEL_CHANGED")
    elif cat == "MOVED":
        types.add("MOVED")
        if row.get("parent_status") == "CHANGED":
            types.add("PARENT_CHANGED")
        if renumbered:
            types.add("RENUMBERED")
        if label_one_sided:
            types.add("LABEL_CHANGED")
        elif label_format_only:
            types.add("FORMAT_CHANGED")
    elif cat == "MOVED_AND_MODIFIED":
        types.add("MOVED")
        types.add("FORMAT_CHANGED" if body_format_only else "CONTENT_MODIFIED")
        if row.get("parent_status") == "CHANGED":
            types.add("PARENT_CHANGED")
        if renumbered:
            types.add("RENUMBERED")
        if label_one_sided:
            types.add("LABEL_CHANGED")
    return sorted(types), label_change


def _named_target_identities(nodes):
    headings = []
    label_counts = Counter()
    for node_id, node in nodes.items():
        text = node["own_text"]
        matches = list(named_headings(text))
        for index, match in enumerate(matches):
            label = canonical_cross_ref(match["label"])
            label_counts[label] += 1
            kind = label.rsplit(" ", 1)[0]
            end = matches[index + 1].start() if index + 1 < len(matches) else len(text)
            title = match["rest"].strip(" \t:.)–—-")
            identity = " ".join(unicodedata.normalize("NFC", title or text[match.end():end]).casefold().split())
            if identity:
                headings.append(((kind, identity), label, node_id))
    identity_counts = Counter(identity for identity, _, _ in headings)
    return {identity: (label, node_id) for identity, label, node_id in headings
            if identity_counts[identity] == label_counts[label] == 1}


def _build_renumbered_targets(records, old, new, *, heading_nodes=None) -> dict[str, str]:
    """F-07.3, F-07.4, F-07.5: Canonical target map across ALL renumbered rows (no self-maps, no double prefix)."""
    # Section headings may be embedded in unnumbered paragraphs. Match unique headings by
    # title (or body for a bare heading) so a reordered annex can be found across alignment rows.
    old_headings, new_headings = _named_target_identities(old), _named_target_identities(new)
    renumbered_targets = {}
    for identity, (old_label, old_id) in old_headings.items():
        if identity not in new_headings:
            continue
        new_label, new_id = new_headings[identity]
        if old_label != new_label:
            renumbered_targets[old_label] = new_label
            if heading_nodes is not None:
                heading_nodes[0].setdefault(old_id, set()).add(old_label)
                heading_nodes[1].setdefault(new_id, set()).add(new_label)
    for item in records:
        if "RENUMBERED" not in item.get("change_types", ()):
            continue
        old_id, new_id = item.get("old_node_id"), item.get("new_node_id")
        if not old_id or not new_id:
            continue
        before, after = old.get(old_id), new.get(new_id)
        if not before or not after:
            continue
        ko = canonical_label_key(before.get("number_label"))
        kn = canonical_label_key(after.get("number_label"))
        if not ko or not kn:
            continue
        if item["node_type"] == "ARTICLE":
            old_t = f"ĐIỀU {ko}".upper()
            new_t = f"ĐIỀU {kn}".upper()
            if old_t != new_t:
                renumbered_targets[old_t] = new_t
        elif item["node_type"] == "CLAUSE":
            before_art = old.get(before.get("parent_id"))
            after_art = new.get(after.get("parent_id"))
            ko_art = canonical_label_key(before_art.get("number_label")) if before_art else None
            kn_art = canonical_label_key(after_art.get("number_label")) if after_art else None
            if ko_art and kn_art:
                old_t = f"KHOẢN {ko} ĐIỀU {ko_art}".upper()
                new_t = f"KHOẢN {kn} ĐIỀU {kn_art}".upper()
                if old_t != new_t:
                    renumbered_targets[old_t] = new_t
    return renumbered_targets


def _permuted_appendix_labels(targets):
    # Named heading matches are unique per side, so the mapping consists of
    # disjoint chains and cycles. Only cycles reuse the same set of labels.
    visited, permuted = set(), set()
    for first in targets:
        if not first.startswith("PHỤ LỤC ") or first in visited:
            continue
        path = set()
        label = first
        while label in targets and label not in visited:
            path.add(label)
            visited.add(label)
            label = targets[label]
        if label == first:
            permuted.update(path)
    return permuted


def _without_heading_labels(node, labels):
    text = node["own_text"]
    parts, start = [], 0
    for match in named_headings(text):
        if canonical_cross_ref(match["label"]) in labels:
            parts.append(text[start:match.start("label")])
            start = match.end("label")
    parts.append(text[start:])
    return " ".join("".join(parts).split())


def _populate_structural_evidence(records, old, new, *, semantic_complete: bool) -> None:
    """Attach label_change & change_types cleanly even on INCOMPLETE_BUDGET fallback."""
    for row in records:
        row.pop("_via_recovery_gate", None)
        row.pop("_diff_approximated", None)
        old_node = old.get(row.get("old_node_id"))
        new_node = new.get(row.get("new_node_id"))
        body_format = False
        if semantic_complete and row["category"] in ("MODIFIED", "MOVED_AND_MODIFIED"):
            body_format = row.pop("_body_format_only", False)
        else:
            row.pop("_body_format_only", None)
        change_types, label_change = _compute_change_types(row, old_node, new_node, body_format_only=body_format)
        row["change_types"] = change_types
        row["label_change"] = label_change


def _filter_opcodes_outside_spans(word_changes: list[dict], ex_old: list[tuple[int, int]], ex_new: list[tuple[int, int]]) -> list[dict]:
    if not ex_old and not ex_new:
        return word_changes
    kept = []
    for wc in word_changes:
        osp = wc.get("old_span")
        nsp = wc.get("new_span")
        in_old = osp is not None and any(s <= osp["start"] and osp["end"] <= e for s, e in ex_old)
        in_new = nsp is not None and any(s <= nsp["start"] and nsp["end"] <= e for s, e in ex_new)
        if (osp is None or in_old) and (nsp is None or in_new) and (in_old or in_new):
            continue
        kept.append(wc)
    return kept


def _with_changed_neighbors(nodes, changed_ids):
    node_ids = list(nodes)
    nearby = set()
    for index, node_id in enumerate(node_ids):
        if node_id in changed_ids:
            nearby.update(node_ids[max(0, index - 1):index + 2])
    return nearby


def add_semantic_entities(records, old, new, budget, *, row_table_info=None, _precomputed_renumbered=None):
    """Run the bounded B3 stage after B2 local diff and before result aggregation."""
    if _precomputed_renumbered is not None:
        renumbered_targets, old_headings, new_headings = _precomputed_renumbered
    else:
        # Pre-populate structural change_types so F-07.3 sees ALL renumbered rows (incl. MODIFIED/MOVED!).
        for row in records:
            old_node = old.get(row.get("old_node_id"))
            new_node = new.get(row.get("new_node_id"))
            ct, lc = _compute_change_types(row, old_node, new_node, body_format_only=False)
            row["change_types"] = ct
            row["label_change"] = lc
        old_headings, new_headings = {}, {}
        renumbered_targets = _build_renumbered_targets(records, old, new, heading_nodes=(old_headings, new_headings))
    old_renumbered_headings = {label for labels in old_headings.values() for label in labels}
    new_renumbered_headings = {label for labels in new_headings.values() for label in labels}
    required_named_targets = old_renumbered_headings | new_renumbered_headings
    permuted_appendices = _permuted_appendix_labels(renumbered_targets)
    references = NumberedReferences(records, old, new) if renumbered_targets else None
    changed_rows = [row for row in records if row["category"] != "UNCHANGED" or row["change_types"]]
    old_near_changes = _with_changed_neighbors(old, {row["old_node_id"] for row in changed_rows})
    new_near_changes = _with_changed_neighbors(new, {row["new_node_id"] for row in changed_rows})

    old_parent_modalities: dict[str, list] = {}
    new_parent_modalities: dict[str, list] = {}
    renumbered_heading_rows = []
    old_referenced_targets, new_referenced_targets = set(), set()

    def _cached_parent_modalities(cache: dict[str, list], parent_node: dict | None):
        if not parent_node:
            return None
        pid = parent_node["node_id"]
        if pid not in cache:
            cache[pid] = extract_direct_modalities(parent_node)
        return cache[pid]

    for row_idx, row in enumerate(records):
        row.setdefault("old_entities", [])
        row.setdefault("new_entities", [])
        row.setdefault("entity_deltas", [])
        row.setdefault("semantic_signals", [])
        row.setdefault("review_priority", "LOW")
        row.setdefault("review_reasons", [])
        old_node = old.get(row.get("old_node_id"))
        new_node = new.get(row.get("new_node_id"))
        old_labels = old_headings.get(row["old_node_id"], set())
        new_labels = new_headings.get(row["new_node_id"], set())
        appendix_label_only = bool(
            old_labels and new_labels and (old_labels | new_labels) <= permuted_appendices
            and {renumbered_targets[label] for label in old_labels} == new_labels
            and _without_heading_labels(old_node, old_labels) == _without_heading_labels(new_node, new_labels)
        )
        old_parent = old.get(old_node.get("parent_id")) if old_node and old_node.get("parent_id") else None
        new_parent = new.get(new_node.get("parent_id")) if new_node and new_node.get("parent_id") else None
        tinfo = (row_table_info or {}).get(row_idx)
        ex_old = tinfo["exclude_old"] if tinfo else []
        ex_new = tinfo["exclude_new"] if tinfo else []
        if old_node:
            # F-23.2: zero-allocation exact legal token count matching len(tokenize_legal_spans(text)).
            old_scan = _mask_excluded_spans(old_node["own_text"], ex_old) if ex_old else old_node["own_text"]
            norm_old = unicodedata.normalize("NFC", old_scan).replace("\u00a0", " ").replace("\ufeff", " ")
            budget.charge("b3_token_ops", sum(1 for _ in _TOKEN_RE.finditer(norm_old)), "B3 tokenization")
            row["old_entities"] = extract_entities(
                old_node,
                old_parent,
                max_entities=budget.max_b3_entities_per_node,
                parent_modalities=_cached_parent_modalities(old_parent_modalities, old_parent),
                exclude_spans=ex_old or None,
                include_extensions=row["old_node_id"] in old_near_changes,
                required_named_targets=required_named_targets,
                _premasked_text=old_scan,
            )
        if new_node:
            new_scan = _mask_excluded_spans(new_node["own_text"], ex_new) if ex_new else new_node["own_text"]
            norm_new = unicodedata.normalize("NFC", new_scan).replace("\u00a0", " ").replace("\ufeff", " ")
            budget.charge("b3_token_ops", sum(1 for _ in _TOKEN_RE.finditer(norm_new)), "B3 tokenization")
            row["new_entities"] = extract_entities(
                new_node,
                new_parent,
                max_entities=budget.max_b3_entities_per_node,
                parent_modalities=_cached_parent_modalities(new_parent_modalities, new_parent),
                exclude_spans=ex_new or None,
                include_extensions=row["new_node_id"] in new_near_changes,
                required_named_targets=required_named_targets,
                _premasked_text=new_scan,
            )
        budget.charge("b3_entities", len(row["old_entities"]) + len(row["new_entities"]), "B3 extraction")
        if row["category"] in ("UNCHANGED", "RENUMBERED"):
            deltas = []
        else:
            bodies = ((old_scan, old_node["body_offset"]), (new_scan, new_node["body_offset"])) if (
                old_node and new_node
            ) else None
            deltas = pair_entities(row["old_entities"], row["new_entities"], row["word_changes"],
                                   max_candidates=budget.max_b3_pair_candidates, bodies=bodies)
        budget.charge("b3_pair_candidates_total", len(row["old_entities"]) * len(row["new_entities"]), "B3 pairing")
        row["entity_deltas"] = deltas
        positional_refs, same_prose = (
            contextual_reference_pairs(row, old_node, new_node, references)
            if references and old_node and new_node and any(d["signal_type"] == "CROSS_REF_CHANGE" for d in deltas)
            else ([], False)
        )
        consistent_references = bool(positional_refs) and all(
            references.same_destination(before, after) for before, after in positional_refs
        )
        reference_only_edit = consistent_references and same_prose
        numbered_deltas = {
            index for index, delta in enumerate(deltas)
            if delta["signal_type"] == "CROSS_REF_CHANGE"
            and all(is_numbered_reference(entity) for entity in (delta["old_entity"], delta["new_entity"]) if entity)
        } if consistent_references else set()
        # Keep the label edit in the response. Classify it by the identity of the destination.
        priority_deltas = [
            {**delta, "is_value_changed": False}
            if (references and delta["signal_type"] == "CROSS_REF_CHANGE" and delta["is_value_changed"]
                and (index in numbered_deltas
                     or references.same_destination(delta["old_entity"], delta["new_entity"])))
            else delta
            for index, delta in enumerate(deltas)
        ]
        residue_format_only = (
            _has_only_formatting_residue(old_node, new_node, row["word_changes"], deltas)
            if old_node and new_node and row["category"] in ("MODIFIED", "MOVED_AND_MODIFIED") and not tinfo
            else False
        )
        case_or_spacing_only = (
            old_node and new_node and not tinfo
            and unicodedata.normalize("NFC", old_scan[old_node["body_offset"]:]).casefold().split()
            == unicodedata.normalize("NFC", new_scan[new_node["body_offset"]:]).casefold().split()
        )
        guard_codes = []
        risk_codes = []
        if old_node and new_node and row["category"] in ("MODIFIED", "MOVED_AND_MODIFIED"):
            prose_changes = _filter_opcodes_outside_spans(row["word_changes"], ex_old, ex_new)
            if prose_changes and not (reference_only_edit or appendix_label_only):
                guard_deltas = deltas
                if consistent_references:
                    # Explain the actual citation spans to the number guard,
                    # even if the public deltas paired overlapping labels by value.
                    guard_deltas = [delta for index, delta in enumerate(deltas) if index not in numbered_deltas] + [
                        {"old_entity": before, "new_entity": after, "signal_type": "CROSS_REF_CHANGE",
                         "is_value_changed": True}
                        for before, after in positional_refs
                    ]
                guard_codes = symmetric_unexplained_changes(
                    old_node["own_text"], old_node["body_offset"],
                    new_node["own_text"], new_node["body_offset"],
                    prose_changes, guard_deltas,
                    guard_fn=unexplained_changes,
                    old_paragraph_boundaries=old_node.get("paragraph_boundaries") or (),
                    new_paragraph_boundaries=new_node.get("paragraph_boundaries") or (),
                )
                if not (residue_format_only or case_or_spacing_only):
                    risk_codes = prose_risk_codes(
                        old_scan, old_node["body_offset"], new_scan, new_node["body_offset"],
                        prose_changes, row["old_entities"], row["new_entities"],
                    )
        warnings = set(row["warnings"]) | set(risk_codes)
        appendix_context_changed = appendix_label_only and "SECTION_CONTEXT_CHANGED" in warnings
        if appendix_context_changed:
            warnings.remove("SECTION_CONTEXT_CHANGED")
        classification = classify_pair(
            row["category"], row["node_type"], row.get("parent_changed"),
            warnings, priority_deltas, row["old_entities"], row["new_entities"],
            parent_status=row.get("parent_status"),
            body_format_only=(residue_format_only or case_or_spacing_only or reference_only_edit or appendix_label_only or (
                priority_deltas != deltas
                and _has_only_formatting_residue(old_node, new_node, row["word_changes"], priority_deltas)
            ))
            if row["category"] in ("MODIFIED", "MOVED_AND_MODIFIED") else None,
        )
        row.update(classification)
        row["warnings"] = sorted(set(row["warnings"]) | set(guard_codes))
        row["review_reasons"] = sorted(set(row["review_reasons"]) | set(guard_codes))
        row["needs_review"] = bool(row["warnings"])
        # M3 §1.3 Invariant S8 (R4-M3-1): Production unpaired baseline priority floor on F-02 recovery pairs.
        if row.get("_via_recovery_gate") and old_node and new_node:
            del_op = (
                [{"type": "delete", "old_span": {"start": 0, "end": len(old_node["own_text"])}, "new_span": None}]
                if old_node["own_text"]
                else []
            )
            add_op = (
                [{"type": "insert", "old_span": None, "new_span": {"start": 0, "end": len(new_node["own_text"])}}]
                if new_node["own_text"]
                else []
            )
            del_deltas = pair_entities(row["old_entities"], [], del_op, max_candidates=budget.max_b3_pair_candidates)
            add_deltas = pair_entities([], row["new_entities"], add_op, max_candidates=budget.max_b3_pair_candidates)
            p_del = classify_pair(
                "DELETED", old_node["node_type"], False, [], del_deltas, row["old_entities"], [],
            )["review_priority"]
            p_add = classify_pair(
                "ADDED", new_node["node_type"], False, [], add_deltas, [], row["new_entities"],
            )["review_priority"]
            p_base = max_priority(p_del, p_add)
            if PRIORITY_RANK[p_base] > PRIORITY_RANK[row["review_priority"]]:
                row["review_priority"] = p_base
                if p_base == "CRITICAL":
                    row["warnings"] = sorted(set(row["warnings"]) | {"CRITICAL_PRIORITY_CHANGE"})
                    row["review_reasons"] = sorted(set(row["review_reasons"]) | {"CRITICAL_PRIORITY_CHANGE"})
            row["warnings"] = sorted(set(row["warnings"]) | {"AMBIGUOUS_CLAUSE_ALIGNMENT"})
            row["review_reasons"] = sorted(set(row["review_reasons"]) | {"AMBIGUOUS_CLAUSE_ALIGNMENT"})
            row["needs_review"] = True
        row["_body_format_only"] = (
            residue_format_only and (not guard_codes) and (not row.get("_via_recovery_gate"))
        )
        cross_refs = [entity for entity in row["old_entities"] + row["new_entities"]
                      if entity.get("signal_type") == "CROSS_REF"]
        if any(entity.get("evidence_scope") == "UNRESOLVED" for entity in cross_refs):
            row["warnings"] = sorted(set(row["warnings"]) | {"UNRESOLVED_CROSS_REFERENCE"})
            row["review_reasons"] = sorted(set(row["review_reasons"]) | {"UNRESOLVED_CROSS_REFERENCE"})
            row["needs_review"] = True
            if row["review_priority"] == "LOW":
                row["review_priority"] = "HIGH"
        references_renumbering = (
            any(e.get("cross_ref_target") in old_renumbered_headings for e in cross_refs)
            or any(e.get("cross_ref_target") in new_renumbered_headings for e in row["new_entities"])
        )
        old_referenced_targets.update(e["cross_ref_target"] for e in row["old_entities"] if e.get("cross_ref_target"))
        new_referenced_targets.update(e["cross_ref_target"] for e in row["new_entities"] if e.get("cross_ref_target"))
        if old_labels or new_labels:
            renumbered_heading_rows.append((row, old_labels, new_labels, appendix_context_changed))
        if references_renumbering or ((old_labels or new_labels) and not appendix_label_only):
            codes = {"CROSS_REFERENCE_TARGET_RENUMBERED"}
            if references_renumbering:
                codes.add("INTERNAL_CROSS_REFERENCE_RISK")
                row["semantic_signals"] = sorted(set(row["semantic_signals"]) | {"INTERNAL_CROSS_REFERENCE_RISK"})
            row["warnings"] = sorted(set(row["warnings"]) | codes)
            row["review_reasons"] = sorted(set(row["review_reasons"]) | codes)
            row["needs_review"] = True
            row["review_priority"] = max_priority(row["review_priority"], "HIGH" if references_renumbering else "MEDIUM")
        # M9-1 / N4-1 (Invariants S3 & S8): Coarse diff approximation forces HIGH floor + DIFF_SEGMENT_APPROXIMATED + needs_review.
        if row.get("_diff_approximated"):
            row["warnings"] = sorted(set(row["warnings"]) | {"DIFF_SEGMENT_APPROXIMATED"})
            row["review_reasons"] = sorted(set(row["review_reasons"]) | {"DIFF_SEGMENT_APPROXIMATED"})
            row["review_priority"] = max_priority(row["review_priority"], "HIGH")
            row["needs_review"] = True
            row["_body_format_only"] = False
        # M8 §3.1 (R4-M8-2, R5-M8-1, N6-1): Merge structured table evidence into owning row.
        if tinfo:
            if tinfo["table_diffs"]:
                row["table_diffs"] = tinfo["table_diffs"]
            merged_prio = max_priority(row["review_priority"], tinfo["priority"])
            merged_warns = set(row["warnings"]) | set(tinfo["warnings"])
            merged_reasons = set(row["review_reasons"]) | set(tinfo["reasons"]) | set(tinfo["warnings"])
            merged_signals = set(row["semantic_signals"]) | set(tinfo["signals"])
            if merged_prio == "CRITICAL":
                merged_warns.add("CRITICAL_PRIORITY_CHANGE")
                merged_reasons.add("CRITICAL_PRIORITY_CHANGE")
            row["review_priority"] = merged_prio
            row["warnings"] = sorted(merged_warns)
            row["review_reasons"] = sorted(merged_reasons)
            row["semantic_signals"] = sorted(merged_signals)
            row["needs_review"] = bool(row["warnings"])
            if tinfo["relation_ids"]:
                row["relation_ids"] = sorted(set(row.get("relation_ids", [])) | set(tinfo["relation_ids"]))

    for row, old_labels, new_labels, appendix_context_changed in renumbered_heading_rows:
        if old_labels & old_referenced_targets or new_labels & new_referenced_targets:
            codes = {"CROSS_REFERENCE_TARGET_RENUMBERED"}
            row["review_reasons"] = sorted(set(row["review_reasons"]) | codes)
            if appendix_context_changed:
                codes.add("SECTION_CONTEXT_CHANGED")
            row["warnings"] = sorted(set(row["warnings"]) | codes)
            row["needs_review"] = True
            row["review_priority"] = max_priority(row["review_priority"], "HIGH")


_ORIG_ADD_SEMANTIC_ENTITIES = add_semantic_entities


def build_result(
    old, new, *, alignment_config=None, budget=None, force_full_structured=False,
    diff_max_gap_steps=None, tier_deadline=None, force_scope_notice=False,
    scan_hooks=None,
):
    cfg = {**ALIGNMENT_CONFIG, **(alignment_config or {})}
    allow_anchored_fallback = budget is None and old.get("source_type") == new.get("source_type") == "PDF_DIGITAL"
    if budget is None:
        overrides = resolve_alignment_budget_kwargs(old, new)
        budget = AlignmentBudget(**overrides)
        if tier_deadline is not None and has_automatic_budget_raise(overrides):
            budget.deadline = tier_deadline
    budget.check_deadline()
    stage1_decision, shortcut_records = route_stage1(old, new, force_full_structured=force_full_structured)
    alignment_limitation = None
    schedule_pairs = set()
    if shortcut_records is not None:
        records = shortcut_records
    else:
        try:
            records = align_documents(old["nodes"], new["nodes"], cfg, budget)
        except AlignmentBudgetError as error:
            if not allow_anchored_fallback or error.resource != "score_work":
                raise
            budget.check_deadline()
            anchored = align_anchored_documents(old["nodes"], new["nodes"], cfg, budget)
            if anchored is None:
                raise
            records, schedule_pairs = anchored
            alignment_limitation = str(error)
            for row in records:
                row["warnings"].append("ALIGNMENT_ANALYSIS_INCOMPLETE")
                row["needs_review"] = True
    budget.check_deadline()
    a, b = compact_document(old, "old"), compact_document(new, "new")
    old_nodes, new_nodes = {n["node_id"]: n for n in a["nodes"]}, {n["node_id"]: n for n in b["nodes"]}

    # Precompute renumbered targets for M8 step (f) cross-reference risk on unchanged table lines (Case A)
    # and reuse in B3 add_semantic_entities (avoiding duplicate full-document heading regex + NFC scans).
    for row in records:
        ct, lc = _compute_change_types(
            row, old_nodes.get(row.get("old_node_id")), new_nodes.get(row.get("new_node_id")), body_format_only=False,
        )
        row["change_types"] = ct
        row["label_change"] = lc
    pre_old_headings, pre_new_headings = {}, {}
    pre_renumbered_targets = _build_renumbered_targets(
        records, old_nodes, new_nodes, heading_nodes=(pre_old_headings, pre_new_headings),
    )
    pre_renumbered_bundle = (pre_renumbered_targets, pre_old_headings, pre_new_headings)

    # M8: Evaluate structured table diffs on paired grids.
    table_budget = budget
    routing_decisions = [stage1_decision]
    document_warnings = set(a["warnings"]) | set(b["warnings"])
    limitations = [TABLE_PARSE_BUDGET_WARNING] if any(
        w.startswith(TABLE_PARSE_BUDGET_WARNING + ":") for w in document_warnings
    ) else []
    if alignment_limitation:
        # Grid scoring gets a fresh allowance, with room for the cell budget even
        # when the configured clause-alignment allowance is unusually small.
        table_budget = replace(budget, max_score_work=max(budget.max_score_work, budget.max_table_cells))
        table_budget.deadline = budget.deadline
        limitations.append("ALIGNMENT_ANALYSIS_INCOMPLETE")
        routing_decisions.append({
            "scope": "alignment",
            "route_class": "BUDGET_LIMITED",
            "stage1_strategy": stage1_decision["stage1_strategy"],
            "stage2_actions": ["UNRESOLVED_FALLBACK"],
            "reason": (
                f"{alignment_limitation}. Kept unique exact matches and single-table caption matches. "
                "Alternative candidates were not assessed and remaining nodes may be unpaired."
            ),
        })
    relations: list[dict] = []
    row_table_info, table_relations, table_decisions, table_limitations = evaluate_table_diffs(
        records, old_nodes, new_nodes, pre_renumbered_targets, table_budget, schedule_pairs=schedule_pairs,
    )
    budget.check_deadline()
    relations.extend(table_relations)
    routing_decisions.extend(table_decisions)
    limitations.extend(table_limitations)

    approx_rows = add_local_changes(
        records, old_nodes, new_nodes, budget,
        row_table_info=row_table_info,
        diff_max_gap_steps=diff_max_gap_steps,
    )
    if approx_rows:
        limitations.append("DIFF_SEGMENT_APPROXIMATED")
        routing_decisions.append({
            "scope": "local_diff",
            "route_class": "BUDGET_LIMITED",
            "stage1_strategy": stage1_decision["stage1_strategy"],
            "stage2_actions": ["UNRESOLVED_FALLBACK"],
            "reason": f"{len(approx_rows)} row(s) approximated at Myers step cap",
            "old_node_ids": [records[i]["old_node_id"] for i in approx_rows if records[i]["old_node_id"]],
            "new_node_ids": [records[i]["new_node_id"] for i in approx_rows if records[i]["new_node_id"]],
        })
    # Attach scan warnings/table refusals before copying semantic_records so B3 sees them before classification.
    if scan_hooks is not None:
        scan_hooks.before_classification(a, b, records, row_table_info, relations)
    # Publish B3 atomically: a resource failure must not leak provisional priorities.
    semantic_records = [{**row, "warnings": list(row["warnings"])} for row in records]
    semantic_stage = {"status": "COMPLETE", "error": None}
    try:
        extra_sem_kw = (
            {"_precomputed_renumbered": pre_renumbered_bundle}
            if add_semantic_entities is _ORIG_ADD_SEMANTIC_ENTITIES
            else {}
        )
        if row_table_info:
            add_semantic_entities(
                semantic_records, old_nodes, new_nodes, budget,
                row_table_info=row_table_info, **extra_sem_kw,
            )
        else:
            add_semantic_entities(semantic_records, old_nodes, new_nodes, budget, **extra_sem_kw)
    except (AlignmentBudgetError, AlignmentResultTooLargeError) as error:
        budget.check_deadline()
        semantic_stage = {"status": "INCOMPLETE_BUDGET", "error": {"error_code": error.code, "detail": str(error)}}
        limitations.append("SEMANTIC_ANALYSIS_INCOMPLETE")
        routing_decisions.append({
            "scope": "semantic_stage",
            "route_class": "BUDGET_LIMITED",
            "stage1_strategy": stage1_decision["stage1_strategy"],
            "stage2_actions": ["UNRESOLVED_FALLBACK"],
            "reason": str(error),
            "old_node_ids": [],
            "new_node_ids": [],
        })
        for row_idx, row in enumerate(records):
            tinfo = row_table_info.get(row_idx)
            if tinfo:
                if tinfo["table_diffs"]:
                    row["table_diffs"] = tinfo["table_diffs"]
                if tinfo["relation_ids"]:
                    row["relation_ids"] = sorted(set(row.get("relation_ids", [])) | set(tinfo["relation_ids"]))
            row.update(old_entities=[], new_entities=[], entity_deltas=[], semantic_signals=[],
                       review_priority="UNASSESSED", review_reasons=["SEMANTIC_ANALYSIS_INCOMPLETE"],
                       warnings=sorted(set(row["warnings"]) | {"SEMANTIC_ANALYSIS_INCOMPLETE"}), needs_review=True)
        for rel in relations:
            rel["review_priority"] = "UNASSESSED"
            rel["warnings"] = sorted(set(rel["warnings"]) | {"SEMANTIC_ANALYSIS_INCOMPLETE"})
            rel["needs_review"] = True
        _populate_structural_evidence(records, old_nodes, new_nodes, semantic_complete=False)
    else:
        _populate_structural_evidence(semantic_records, old_nodes, new_nodes, semantic_complete=True)
        records = semantic_records
    budget.check_deadline()

    # Stage 2: Wrap-invariant PARAGRAPH_MOVE detection (M5 §3)
    old_parents_with_children = {n["node_id"] for n in old["nodes"] if n.get("children")}
    new_parents_with_children = {n["node_id"] for n in new["nodes"] if n.get("children")}
    if shortcut_records is None:
        pm_relations, pm_decisions = detect_paragraph_moves(
            records,
            old_nodes,
            new_nodes,
            old_parents_with_children,
            new_parents_with_children,
            budget,
            semantic_complete=(semantic_stage["status"] == "COMPLETE"),
        )
        relations.extend(pm_relations)
        routing_decisions.extend(pm_decisions)

        # Stage 3: Evidence-validated relationship recovery (M7 Rev 5 + I-M7-1)
        old_order = [n["node_id"] for n in a["nodes"]]
        new_order = [n["node_id"] for n in b["nodes"]]
        records, s3_relations, s3_decisions, s3_limitations = recover_relationships(
            records,
            old_nodes,
            new_nodes,
            old_order,
            new_order,
            budget,
            semantic_complete=(semantic_stage["status"] == "COMPLETE"),
            existing_relations=relations,
        )
        relations.extend(s3_relations)
        routing_decisions.extend(s3_decisions)
        limitations.extend(s3_limitations)
        budget.check_deadline()

    if semantic_stage["status"] == "COMPLETE":
        apply_structural_review(records, old_nodes, new_nodes)
        if shortcut_records is None:
            detect_moved_text(records, old_nodes, new_nodes)
    budget.check_deadline()

    if scan_hooks is not None:
        scan_hooks.after_classification(
            a, b, records, relations, semantic_complete=(semantic_stage["status"] == "COMPLETE"),
        )
    document_warnings = set(a["warnings"]) | set(b["warnings"])
    warnings = sorted(
        {w for row in records for w in row["warnings"]}
        | {w for rel in relations for w in rel["warnings"]}
        | document_warnings
    )
    if semantic_stage["status"] != "COMPLETE":
        warnings = sorted(set(warnings) | {"SEMANTIC_ANALYSIS_INCOMPLETE"})
    processing_status = "PARTIAL" if (semantic_stage["status"] != "COMPLETE" or limitations) else "COMPLETE"
    routing_metadata = {
        "processing_status": processing_status,
        "decisions": routing_decisions,
        "limitations": sorted(set(limitations)),
    }
    result = {"old_document": a, "new_document": b, "alignments": records, "warnings": warnings,
              "needs_review": bool(warnings or a["needs_review"] or b["needs_review"]), "config": cfg,
              "b3_schema_version": "b3-v2", "entity_rules_version": "b3-rules-v1",
              "priority_rules_version": "b3-priority-v2", "semantic_stage": semantic_stage,
              "relations": relations, "routing_metadata": routing_metadata}
    if force_scope_notice or a["source_type"] == "PDF_DIGITAL" or b["source_type"] == "PDF_DIGITAL":
        result["scope_notice"] = config.PDF_SCOPE_NOTICE
    return result
