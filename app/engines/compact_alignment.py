"""Compact own_text spans and their piecewise mapping to the B1 line ledger."""

from bisect import bisect_left, bisect_right
import re

from app.core import config
from app.engines.alignment_budget import AlignmentBudget, AlignmentBudgetError, AlignmentResultTooLargeError
from app.engines.clause_aligner import ALIGNMENT_CONFIG, align_documents
from app.engines.change_guard import symmetric_unexplained_changes, unexplained_changes
from app.engines.diff_router import detect_paragraph_moves, route_stage1
from app.engines.entity_delta import pair_entities
from app.engines.entity_extractor import extract_direct_modalities, extract_entities
from app.engines.legal_tokens import _TOKEN_RE, tokenize_legal_spans
from app.engines.relationship_recovery import recover_relationships
from app.engines.review_priority import PRIORITY_RANK, classify_pair, max_priority
import unicodedata
from app.engines.similarity import (
    BENIGN_FORMAT_PUNCT as _BENIGN_SENTENCE_PUNCT,
    body_start,
    canonical_label_key,
    extract_number_span,
    is_polarity_safe_format_only as _is_polarity_safe_format_only,
)
from app.engines.text_diff import diff_words, diff_words_with_anchors, tokenize_with_spans

_ORIG_DIFF_WORDS = diff_words


def source_segments(node, lines, starts, claimed):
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
            if (claimed[i] or node["own_text"][own:end] != line["text"] or line["page_number"] != span["page_number"]
                    or line["masked"] or not line["text"].strip()):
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
        segments = source_segments(node, lines, starts, claimed)
        item["source_segments"] = segments
        item["raw_offsets_exact"] = all(s["raw_exact"] for s in segments)
        nodes.append(item)
    if any(not used and not line["masked"] and line["text"].strip() for used, line in zip(claimed, lines)):
        raise ValueError("incomplete source line ownership")
    return {"side": side, "nodes": nodes, "source_type": tree["source_type"], "page_count": tree["page_count"],
            "warnings": tree["warnings"], "page_warnings": tree["page_warnings"], "needs_review": tree["needs_review"]}


def add_local_changes(records, old, new, budget):
    total_opcodes = 0
    for row in records:
        changes = []
        row["word_changes"] = changes
        if row["category"] not in ("MODIFIED", "MOVED_AND_MODIFIED", "ADDED", "DELETED"):
            continue
        pair = (old.get(row["old_node_id"]), new.get(row["new_node_id"]))
        paired = pair[0] is not None and pair[1] is not None
        offsets = [n["body_offset"] if n else 0 for n in pair]
        bodies = [n["own_text"][offset:] if n else "" for n, offset in zip(pair, offsets)]
        product = len(tokenize_with_spans(bodies[0])) * len(tokenize_with_spans(bodies[1]))
        if product > config.MAX_DIFF_PAIR_WORK:
            raise AlignmentBudgetError(f"local diff: {product} > {config.MAX_DIFF_PAIR_WORK}")
        budget.charge("diff_total", product, "local diff")
        diff_items = diff_words_with_anchors(*bodies) if diff_words is _ORIG_DIFF_WORDS else diff_words(*bodies)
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


def _build_renumbered_targets(records, old, new) -> dict[str, str]:
    """F-07.3, F-07.4, F-07.5: Canonical target map across ALL renumbered rows (no self-maps, no double prefix)."""
    renumbered_targets: dict[str, str] = {}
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


def _populate_structural_evidence(records, old, new, *, semantic_complete: bool) -> None:
    """Attach label_change & change_types cleanly even on INCOMPLETE_BUDGET fallback."""
    for row in records:
        row.pop("_via_recovery_gate", None)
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


def add_semantic_entities(records, old, new, budget):
    """Run the bounded B3 stage after B2 local diff and before result aggregation."""
    # Pre-populate structural change_types so F-07.3 sees ALL renumbered rows (incl. MODIFIED/MOVED!).
    for row in records:
        old_node = old.get(row.get("old_node_id"))
        new_node = new.get(row.get("new_node_id"))
        ct, lc = _compute_change_types(row, old_node, new_node, body_format_only=False)
        row["change_types"] = ct
        row["label_change"] = lc
    renumbered_targets = _build_renumbered_targets(records, old, new)

    def target_article(target: str) -> str | None:
        match = re.search(r"\bĐIỀU\s+\d+(?:\.\d+)?", target.upper())
        return match.group(0) if match else None

    def target_clause_article(target: str) -> str | None:
        match = re.search(r"\bKHOẢN\s+\d+(?:\.\d+)?\s+ĐIỀU\s+\d+(?:\.\d+)?", target.upper())
        return " ".join(match.group(0).split()) if match else None

    def target_was_renumbered(entity) -> bool:
        target = entity.get("cross_ref_target")
        if not target:
            return False
        normalized = " ".join(target.upper().split())
        if normalized in renumbered_targets:
            return True
        clause_art = target_clause_article(normalized)
        if clause_art and clause_art in renumbered_targets:
            return True
        article = target_article(normalized)
        return bool(article and article in renumbered_targets)

    old_parent_modalities: dict[str, list] = {}
    new_parent_modalities: dict[str, list] = {}

    def _cached_parent_modalities(cache: dict[str, list], parent_node: dict | None):
        if not parent_node:
            return None
        pid = parent_node["node_id"]
        if pid not in cache:
            cache[pid] = extract_direct_modalities(parent_node)
        return cache[pid]

    for row in records:
        row.setdefault("old_entities", [])
        row.setdefault("new_entities", [])
        row.setdefault("entity_deltas", [])
        row.setdefault("semantic_signals", [])
        row.setdefault("review_priority", "LOW")
        row.setdefault("review_reasons", [])
        old_node = old.get(row.get("old_node_id"))
        new_node = new.get(row.get("new_node_id"))
        old_parent = old.get(old_node.get("parent_id")) if old_node and old_node.get("parent_id") else None
        new_parent = new.get(new_node.get("parent_id")) if new_node and new_node.get("parent_id") else None
        if old_node:
            # F-23.2: zero-allocation exact legal token count matching len(tokenize_legal_spans(text)).
            norm_old = unicodedata.normalize("NFC", old_node["own_text"]).replace("\u00a0", " ").replace("\ufeff", " ")
            budget.charge("b3_token_ops", sum(1 for _ in _TOKEN_RE.finditer(norm_old)), "B3 tokenization")
            row["old_entities"] = extract_entities(
                old_node, old_parent, parent_modalities=_cached_parent_modalities(old_parent_modalities, old_parent),
            )
        if new_node:
            norm_new = unicodedata.normalize("NFC", new_node["own_text"]).replace("\u00a0", " ").replace("\ufeff", " ")
            budget.charge("b3_token_ops", sum(1 for _ in _TOKEN_RE.finditer(norm_new)), "B3 tokenization")
            row["new_entities"] = extract_entities(
                new_node, new_parent, parent_modalities=_cached_parent_modalities(new_parent_modalities, new_parent),
            )
        budget.charge("b3_entities", len(row["old_entities"]) + len(row["new_entities"]), "B3 extraction")
        if row["category"] in ("UNCHANGED", "RENUMBERED"):
            deltas = []
        else:
            deltas = pair_entities(row["old_entities"], row["new_entities"], row["word_changes"],
                                   max_candidates=budget.max_b3_pair_candidates)
        budget.charge("b3_pair_candidates_total", len(row["old_entities"]) * len(row["new_entities"]), "B3 pairing")
        row["entity_deltas"] = deltas
        residue_format_only = (
            _has_only_formatting_residue(old_node, new_node, row["word_changes"], deltas)
            if old_node and new_node and row["category"] in ("MODIFIED", "MOVED_AND_MODIFIED")
            else False
        )
        classification = classify_pair(
            row["category"],
            row["node_type"],
            row.get("parent_changed"),
            row["warnings"],
            deltas,
            row["old_entities"],
            row["new_entities"],
            parent_status=row.get("parent_status"),
            body_format_only=residue_format_only if row["category"] in ("MODIFIED", "MOVED_AND_MODIFIED") else None,
        )
        row.update(classification)
        guard_codes = []
        if old_node and new_node and row["category"] in ("MODIFIED", "MOVED_AND_MODIFIED"):
            guard_codes = symmetric_unexplained_changes(
                old_node["own_text"], old_node["body_offset"],
                new_node["own_text"], new_node["body_offset"],
                row["word_changes"], row["entity_deltas"],
                guard_fn=unexplained_changes,
                old_paragraph_boundaries=old_node.get("paragraph_boundaries") or (),
                new_paragraph_boundaries=new_node.get("paragraph_boundaries") or (),
            )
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
        if any(target_was_renumbered(entity) for entity in cross_refs):
            row["warnings"] = sorted(set(row["warnings"]) | {"INTERNAL_CROSS_REFERENCE_RISK"})
            row["review_reasons"] = sorted(set(row["review_reasons"]) | {"INTERNAL_CROSS_REFERENCE_RISK"})
            row["needs_review"] = True
            row["review_priority"] = "HIGH" if row["review_priority"] != "CRITICAL" else row["review_priority"]


def build_result(old, new, *, alignment_config=None, budget=None, force_full_structured=False):
    cfg = {**ALIGNMENT_CONFIG, **(alignment_config or {})}
    budget = budget or AlignmentBudget()
    stage1_decision, shortcut_records = route_stage1(old, new, force_full_structured=force_full_structured)
    if shortcut_records is not None:
        records = shortcut_records
    else:
        records = align_documents(old["nodes"], new["nodes"], cfg, budget)
    a, b = compact_document(old, "old"), compact_document(new, "new")
    old_nodes, new_nodes = {n["node_id"]: n for n in a["nodes"]}, {n["node_id"]: n for n in b["nodes"]}
    add_local_changes(records, old_nodes, new_nodes, budget)
    # Publish B3 atomically: a resource failure must not leak provisional priorities.
    semantic_records = [{**row, "warnings": list(row["warnings"])} for row in records]
    semantic_stage = {"status": "COMPLETE", "error": None}
    routing_decisions = [stage1_decision]
    limitations: list[str] = []
    try:
        add_semantic_entities(semantic_records, old_nodes, new_nodes, budget)
    except (AlignmentBudgetError, AlignmentResultTooLargeError) as error:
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
        for row in records:
            row.update(old_entities=[], new_entities=[], entity_deltas=[], semantic_signals=[],
                       review_priority="UNASSESSED", review_reasons=["SEMANTIC_ANALYSIS_INCOMPLETE"],
                       warnings=sorted(set(row["warnings"]) | {"SEMANTIC_ANALYSIS_INCOMPLETE"}), needs_review=True)
        _populate_structural_evidence(records, old_nodes, new_nodes, semantic_complete=False)
    else:
        _populate_structural_evidence(semantic_records, old_nodes, new_nodes, semantic_complete=True)
        records = semantic_records

    # Stage 2: Wrap-invariant PARAGRAPH_MOVE detection (M5 §3)
    old_parents_with_children = {n["node_id"] for n in old["nodes"] if n.get("children")}
    new_parents_with_children = {n["node_id"] for n in new["nodes"] if n.get("children")}
    relations: list[dict] = []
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

    warnings = sorted(
        {w for row in records for w in row["warnings"]}
        | {w for rel in relations for w in rel["warnings"]}
        | set(a["warnings"])
        | set(b["warnings"])
    )
    if semantic_stage["status"] != "COMPLETE":
        warnings = sorted(set(warnings) | {"SEMANTIC_ANALYSIS_INCOMPLETE"})
    processing_status = "PARTIAL" if (semantic_stage["status"] != "COMPLETE" or limitations) else "COMPLETE"
    routing_metadata = {
        "processing_status": processing_status,
        "decisions": routing_decisions,
        "limitations": sorted(set(limitations)),
    }
    return {"old_document": a, "new_document": b, "alignments": records, "warnings": warnings,
            "needs_review": bool(warnings or a["needs_review"] or b["needs_review"]), "config": cfg,
            "b3_schema_version": "b3-v2", "entity_rules_version": "b3-rules-v1",
            "priority_rules_version": "b3-priority-v2", "semantic_stage": semantic_stage,
            "relations": relations, "routing_metadata": routing_metadata}
