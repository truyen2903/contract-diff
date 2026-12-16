"""Compact own_text spans and their piecewise mapping to the B1 line ledger."""

from bisect import bisect_left, bisect_right
from collections import Counter, defaultdict
from dataclasses import replace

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


def _has_unresolved_table_positions(old_text, new_text, old_span, new_span):
    """Spot positional changes a whitespace-blind word diff cannot preserve."""
    before = list(_table_position_rows(old_text, old_span))
    after = list(_table_position_rows(new_text, new_span))
    old_rows, new_rows = ([(key, cells) for key, cells, _, _, _ in rows] for rows in (before, after))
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

    for key, before in old_keyed.items():
        after = new_keyed[key]
        if before == after:
            continue
        before_columns = {index for index, _ in before}
        after_columns = {index for index, _ in after}
        if before_columns - after_columns and after_columns - before_columns:
            return True
        before_slots, after_slots = defaultdict(set), defaultdict(set)
        for index, cell in before:
            before_slots[cell].add(index)
        for index, cell in after:
            after_slots[cell].add(index)
        if any(before_slots[cell] != after_slots[cell] for cell in before_slots.keys() & after_slots.keys()):
            return True
    # If a value leaves a slot empty and reappears in another row (or fills a
    # previously empty slot there), a word diff can align the value with itself.
    if _transferred_table_rows(old_keyed, new_keyed):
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


def _projection_row_anchors(old_text, new_text, old, new):
    """Identify rows whose structure must stay visible during local refinement."""
    def rows_and_keys(text, span):
        found, keys = defaultdict(list), defaultdict(list)
        for key, cells, _, start, end in _table_position_rows(text, span):
            lo, hi = max(start, span["start"]), min(end, span["end"])
            line = text[lo:hi]
            if text[start:lo].strip() or text[hi:end].strip():
                continue
            lo += len(line) - len(line.lstrip())
            hi -= len(line) - len(line.rstrip())
            found[" ".join(cell for _, cell in cells)].append((cells, lo, hi))
            if key:
                keys[key].append((cells, lo, hi))
        return found, keys

    def shared_unique(left, right):
        return {key for key in left.keys() & right.keys() if len(left[key]) == len(right[key]) == 1}

    def reordered(left, right, shared):
        return [key for key in left if key in shared] != [key for key in right if key in shared]

    (before, old_keys), (after, new_keys) = rows_and_keys(old_text, old), rows_and_keys(new_text, new)
    same_keys = shared_unique(old_keys, new_keys)
    same_words = shared_unique(before, after)
    if reordered(old_keys, new_keys, same_keys) or reordered(before, after, same_words):
        # An anchor would conceal rows that crossed it from the subsequent checks in each gap.
        return []
    def pair(a, b):
        return (*a[1:], *b[1:])

    anchors = {pair(before[k][0], after[k][0]) for k in same_words if before[k][0][0] != after[k][0][0]}
    transferred = _transferred_table_rows(
        {key: old_keys[key][0][0] for key in same_keys}, {key: new_keys[key][0][0] for key in same_keys},
    )
    anchors.update(pair(old_keys[key][0], new_keys[key][0]) for key in transferred)
    anchors = sorted(anchors)
    if any(a[1] > b[0] or a[3] > b[2] for a, b in zip(anchors, anchors[1:])):
        return []
    return anchors


def _diff_with_projection_anchors(old_text, new_text, old, new, anchors, budget, max_gap_steps):
    changes = []
    left, right = old["start"], new["start"]
    tail = (old["end"], old["end"], new["end"], new["end"])
    for old_start, old_end, new_start, new_end in (*anchors, tail):
        if (left < old_start and right < new_start and _has_unresolved_table_positions(
                old_text, new_text,
                {"start": left, "end": old_start}, {"start": right, "end": new_start})):
            return [], True
        ops, approximated = _diff_chunk_shifted(
            old_text, left, old_start, new_text, right, new_start, budget, diff_max_gap_steps=max_gap_steps,
        )
        if approximated:
            return [], True
        changes.extend(ops)
        if old_start != old_end:
            changes.extend((
                {"type": "delete", "old_span": {"start": old_start, "end": old_end},
                 "new_span": None, "new_anchor": new_start},
                {"type": "insert", "old_span": None,
                 "new_span": {"start": new_start, "end": new_end}, "old_anchor": old_end},
            ))
        left, right = old_end, new_end
    return changes, False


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
    used = Counter(i for start, stop, _, _ in regions for i in range(start, stop))
    result, cursor = [], 0
    for start, stop, old, new in regions:
        if any(used[i] != 1 for i in range(start, stop)):
            continue
        count = _changed_tokens(old_text, new_text, projected[start:stop])
        if count < _BURIED_BLOCK:
            continue
        unresolved = _has_unresolved_table_positions(old_text, new_text, old, new)
        anchors = _projection_row_anchors(old_text, new_text, old, new) if unresolved else []
        if unresolved and not anchors:
            continue
        finer, approximated = _diff_with_projection_anchors(
            old_text, new_text, old, new, anchors, budget, diff_max_gap_steps,
        )
        if (approximated or count <= 2 * _changed_tokens(old_text, new_text, finer) + 10
                or not any(_is_fine_table_edit(old_text, new_text, op) for op in finer)):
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
