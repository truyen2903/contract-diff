"""M5 (P3-ROUTER): Two-Stage Adaptive Diff Router & Wrap-Invariant PARAGRAPH_MOVE."""

from collections import Counter
import hashlib
import json

from app.engines.assignment import solve_assignment
from app.engines.change_guard import symmetric_unexplained_changes, unexplained_changes
from app.engines.clause_aligner import ANCHOR, ARTICLE, BLOCK, LOCAL, weighted_lis
from app.engines.entity_delta import pair_entities
from app.engines.entity_extractor import extract_entities
from app.engines.review_priority import PRIORITY_RANK, classify_pair, max_priority
from app.engines.similarity import (
    body_start,
    canonical_label_key,
    content_key,
    fit_lexical,
    lexical_similarity,
)
from app.engines.text_diff import diff_words, tokenize_with_spans
from app.parsers.sentence_splitter import segment_sentences


PARAGRAPH_MOVE_SIM_THRESHOLD = 0.80
MIN_SENTENCE_FALLBACK_CHARS = 20


def _node_fingerprint(node: dict, id_to_idx: dict[str, int]) -> str:
    parent_id = node.get("parent_id")
    parent_idx = id_to_idx[parent_id] if parent_id is not None and parent_id in id_to_idx else None
    payload = [
        node["node_type"],
        canonical_label_key(node.get("number_label")),
        node.get("number_label"),
        node.get("title"),
        node.get("section_context"),
        node["own_text"],
        parent_idx,
    ]
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _anchor_norm_keys(nodes: list[dict]) -> list[tuple[object, int, str | None]]:
    """Compute case-insensitive anchor keys and lengths matching clause_aligner.prepare."""
    by_id = {n["node_id"]: n for n in nodes}
    body_keys: dict[str, str] = {}
    body_warns: dict[str, str | None] = {}
    for n in nodes:
        off, warn = body_start(n["own_text"], n.get("number_label"))
        body_keys[n["node_id"]] = content_key(n["own_text"][off:]).lower()
        body_warns[n["node_id"]] = warn
    out: list[tuple[object, int, str | None]] = []
    for n in nodes:
        nid = n["node_id"]
        children = n.get("children") or []
        if n["node_type"] != "CLAUSE" and children:
            parts = (body_keys[nid], *(body_keys[c] for c in children if c in body_keys))
            key_len = len(" ".join(parts).strip())
            out.append((parts, key_len, body_warns[nid]))
        else:
            k = body_keys[nid]
            out.append((k, len(k), body_warns[nid]))
    return out


def _build_exact_records(
    old_nodes: list[dict],
    new_nodes: list[dict],
    key_info: list[tuple[object, int, str | None]],
    counts_by_type: dict[str, Counter],
) -> list[dict]:
    records: list[dict] = []
    for old_n, new_n, (norm_key, key_len, body_warn) in zip(old_nodes, new_nodes, key_info):
        kind = old_n["node_type"]
        dup_count = counts_by_type[kind][norm_key]
        warnings: list[str] = []
        if body_warn:
            warnings.append(body_warn)
        if dup_count == 1 and key_len >= 20:
            stage = ANCHOR
            score = 1.0
            gap = 1.0
            confidence = 1.0
        elif dup_count > 1:
            # Conservative duplicate handling (M5-1 / N4-5): matches FULL_STRUCTURED ambiguity & review flags.
            stage = ARTICLE if kind == "ARTICLE" else (LOCAL if kind == "CLAUSE" else BLOCK)
            score = 1.0
            gap = 0.0
            confidence = 0.5
            warnings.append("AMBIGUOUS_CLAUSE_ALIGNMENT")
        else:
            # Single-node EXACT_FAST_PATH with len < 20
            stage = ARTICLE if kind == "ARTICLE" else (LOCAL if kind == "CLAUSE" else BLOCK)
            score = 1.0
            gap = 1.0
            confidence = 1.0
        parent_status = "SAME" if kind == "CLAUSE" else None
        parent_changed = False if kind == "CLAUSE" else None
        records.append({
            "old_node_id": old_n["node_id"],
            "new_node_id": new_n["node_id"],
            "node_type": kind,
            "alignment_stage": stage,
            "category": "UNCHANGED",
            "parent_status": parent_status,
            "parent_changed": parent_changed,
            "similarity_score": score,
            "alignment_confidence": confidence,
            "second_best_gap": gap,
            "alternative_candidates": [],
            "warnings": warnings,
            "needs_review": bool(warnings),
        })
    return records


def route_stage1(
    old_tree: dict,
    new_tree: dict,
    *,
    force_full_structured: bool = False,
) -> tuple[dict, list[dict] | None]:
    """Stage 1 pure input router implementing 5-class taxonomy (M5-1, N4-5).

    Returns (stage1_decision, shortcut_records_or_None).
    """
    old_nodes = old_tree["nodes"]
    new_nodes = new_tree["nodes"]
    old_ids = [n["node_id"] for n in old_nodes]
    new_ids = [n["node_id"] for n in new_nodes]

    # Priority 1: EXACT_MATCH (EXACT_FAST_PATH for <= 1 node, CERTIFIED_SHORTCUT iff M5-1 anchor/dup holds)
    if not force_full_structured and len(old_nodes) == len(new_nodes):
        old_idx = {n["node_id"]: i for i, n in enumerate(old_nodes)}
        new_idx = {n["node_id"]: i for i, n in enumerate(new_nodes)}
        identical = all(
            _node_fingerprint(o, old_idx) == _node_fingerprint(n, new_idx)
            for o, n in zip(old_nodes, new_nodes)
        )
        if identical:
            key_info = _anchor_norm_keys(old_nodes)
            counts_by_type: dict[str, Counter] = {}
            for n, (nk, _, _) in zip(old_nodes, key_info):
                counts_by_type.setdefault(n["node_type"], Counter())[nk] += 1

            if len(old_nodes) <= 1:
                records = _build_exact_records(old_nodes, new_nodes, key_info, counts_by_type)
                decision = {
                    "scope": "document",
                    "route_class": "EXACT_FAST_PATH",
                    "stage1_strategy": "EXACT_MATCH",
                    "stage2_actions": [],
                    "reason": "Identical full-metadata SHA-256 with <= 1 node",
                    "old_node_ids": old_ids,
                    "new_node_ids": new_ids,
                }
                return decision, records

            # Certified shortcut precondition (M5-1 / N4-5):
            # Every node in every node_type group must have key_len >= 20 (either unique EXACT_ANCHOR
            # or exact case-insensitive duplicate group flagged AMBIGUOUS_CLAUSE_ALIGNMENT).
            # Any short (< 20-char) node falls through to FULL_STRUCTURED so zero review signals are lost.
            certified = all(key_len >= 20 for _, key_len, _ in key_info)
            if certified:
                records = _build_exact_records(old_nodes, new_nodes, key_info, counts_by_type)
                decision = {
                    "scope": "document",
                    "route_class": "CERTIFIED_SHORTCUT",
                    "stage1_strategy": "EXACT_MATCH",
                    "stage2_actions": [],
                    "reason": "Identical full-metadata SHA-256; all nodes certified >=20-char anchors or explicit duplicates",
                    "old_node_ids": old_ids,
                    "new_node_ids": new_ids,
                }
                return decision, records

    # Priority 3 / 4: STRUCTURED_DIFF vs TEXT_DIFF (Priority 2 TABLE_DIFF hooks cleanly in M8)
    has_structure = any(n["node_type"] in ("ARTICLE", "CLAUSE") for n in old_nodes) and any(
        n["node_type"] in ("ARTICLE", "CLAUSE") for n in new_nodes
    )
    strategy = "STRUCTURED_DIFF" if has_structure else "TEXT_DIFF"
    decision = {
        "scope": "document",
        "route_class": "FULL_STRUCTURED",
        "stage1_strategy": strategy,
        "stage2_actions": ["GLOBAL_ALIGNMENT"],
        "reason": (
            "Structured ARTICLE/CLAUSE hierarchy detected"
            if has_structure
            else "Prose-only / unstructured block comparison"
        ),
        "old_node_ids": old_ids,
        "new_node_ids": new_ids,
    }
    return decision, None


def _trim_span(text: str, start: int, end: int) -> tuple[int, int] | None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return (start, end) if start < end else None


def _prose_start_offset(node: dict) -> int:
    start = node.get("body_offset", 0)
    hs = node.get("heading_span")
    if node.get("node_type") == "ARTICLE" and hs is not None:
        own = node["own_text"]
        after_h = hs["end"]
        # Skip trailing punctuation/whitespace/newline between standalone heading line and prose body.
        if after_h < len(own) and own[after_h] in "\r\n":
            start = after_h + 1
    return start


def _logical_units(old_node: dict, new_node: dict) -> tuple[list[tuple[int, int]], list[tuple[int, int]]]:
    """Segment paired prose nodes wrap-invariantly using M4 paragraph_boundaries (primary)
    or wrap-invariant segment_sentences fallback (DEC-M5-SENTENCE-FALLBACK-20261202)."""
    old_bounds = old_node.get("paragraph_boundaries") or []
    new_bounds = new_node.get("paragraph_boundaries") or []
    old_start = _prose_start_offset(old_node)
    new_start = _prose_start_offset(new_node)

    def _from_boundaries(text: str, base_start: int, bounds: list[int]) -> list[tuple[int, int]]:
        cuts = [base_start] + [b for b in bounds if base_start < b < len(text)] + [len(text)]
        spans = []
        for a, b in zip(cuts, cuts[1:]):
            trimmed = _trim_span(text, a, b)
            if trimmed is not None:
                spans.append(trimmed)
        return spans

    if old_bounds and new_bounds:
        return (
            _from_boundaries(old_node["own_text"], old_start, old_bounds),
            _from_boundaries(new_node["own_text"], new_start, new_bounds),
        )

    # Wrap-invariant sentence fallback: treats physical \n strictly as whitespace (zero wrap sensitivity).
    old_sents = segment_sentences(old_node["own_text"], old_start, ())
    new_sents = segment_sentences(new_node["own_text"], new_start, ())
    if (
        len(old_sents) >= 2
        and len(new_sents) >= 2
        and all((e - s) >= MIN_SENTENCE_FALLBACK_CHARS for s, e in old_sents)
        and all((e - s) >= MIN_SENTENCE_FALLBACK_CHARS for s, e in new_sents)
    ):
        return old_sents, new_sents
    return [], []


def detect_paragraph_moves(
    records: list[dict],
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
    old_children_ids: set[str],
    new_children_ids: set[str],
    budget,
    *,
    semantic_complete: bool = True,
) -> tuple[list[dict], list[dict]]:
    """Stage 2 wrap-invariant PARAGRAPH_MOVE detection (M5 §3, SDM-1, S8)."""
    relations: list[dict] = []
    decisions: list[dict] = []
    rel_counter = 0

    for row in records:
        if row["category"] not in ("MODIFIED", "MOVED_AND_MODIFIED"):
            continue
        if not row.get("word_changes"):
            continue
        old_id, new_id = row.get("old_node_id"), row.get("new_node_id")
        if not old_id or not new_id:
            continue
        kind = row["node_type"]
        if kind not in ("PARAGRAPH", "PREAMBLE", "ARTICLE"):
            continue
        if kind == "ARTICLE" and (old_id in old_children_ids or new_id in new_children_ids):
            continue
        old_node, new_node = old_nodes[old_id], new_nodes[new_id]
        old_units, new_units = _logical_units(old_node, new_node)
        if len(old_units) < 2 or len(new_units) < 2:
            continue
        if len(old_units) * len(new_units) > 4096:
            continue

        old_texts = [old_node["own_text"][s:e] for s, e in old_units]
        new_texts = [new_node["own_text"][s:e] for s, e in new_units]
        old_norm = [content_key(t).lower() for t in old_texts]
        new_norm = [content_key(t).lower() for t in new_texts]

        vecs = fit_lexical(old_norm + new_norm)
        old_vecs = vecs[:len(old_units)]
        new_vecs = vecs[len(old_units):]

        matrix: list[list[float | None]] = []
        for i in range(len(old_units)):
            m_row: list[float | None] = []
            for j in range(len(new_units)):
                if old_norm[i] == new_norm[j]:
                    sim = 1.0
                else:
                    sim = lexical_similarity(old_vecs[i], new_vecs[j])
                m_row.append(sim if sim >= PARAGRAPH_MOVE_SIM_THRESHOLD else None)
            matrix.append(m_row)

        pairs = solve_assignment(
            matrix,
            threshold=PARAGRAPH_MOVE_SIM_THRESHOLD,
            alpha=0.0,
            old_keys=old_norm,
            new_keys=new_norm,
            budget=budget,
            stage="STAGE2_PARAGRAPH_MOVE",
        )
        if len(pairs) < 2:
            continue

        edges = [
            (i, j, max(1, len(tokenize_with_spans(old_texts[i])) + len(tokenize_with_spans(new_texts[j]))))
            for i, j in pairs
        ]
        stable = weighted_lis(edges, len(old_units), len(new_units))
        moved_pairs = [(i, j) for i, j in pairs if (i, j) not in stable]
        if not moved_pairs:
            continue

        row_rel_ids = list(row.get("relation_ids") or [])
        for i, j in moved_pairs:
            rel_counter += 1
            rel_id = f"rel-pmove-{rel_counter}"
            os_i, oe_i = old_units[i]
            ns_j, ne_j = new_units[j]
            old_span = {"start": os_i, "end": oe_i}
            new_span = {"start": ns_j, "end": ne_j}
            sim_score = float(matrix[i][j])

            unit_warnings: set[str] = {"PARAGRAPH_MOVE_DETECTED"}
            unit_reasons: set[str] = {"PARAGRAPH_MOVE_DETECTED"}
            unit_priority = "MEDIUM"
            if semantic_complete and old_norm[i] != new_norm[j]:
                u_old_stub = {"node_id": old_id, "own_text": old_texts[i], "body_offset": 0, "source_segments": []}
                u_new_stub = {"node_id": new_id, "own_text": new_texts[j], "body_offset": 0, "source_segments": []}
                u_old_e = extract_entities(u_old_stub, None)
                u_new_e = extract_entities(u_new_stub, None)
                u_changes = diff_words(old_texts[i], new_texts[j])
                u_deltas = pair_entities(u_old_e, u_new_e, u_changes)
                u_cls = classify_pair("MOVED_AND_MODIFIED", "PARAGRAPH", False, [], u_deltas, u_old_e, u_new_e)
                unit_priority = max_priority(unit_priority, u_cls["review_priority"])
                unit_warnings.update(u_cls["warnings"])
                unit_reasons.update(u_cls["review_reasons"])
                guard_codes = symmetric_unexplained_changes(
                    old_texts[i], 0, new_texts[j], 0, u_changes, u_deltas, guard_fn=unexplained_changes,
                )
                unit_warnings.update(guard_codes)
                unit_reasons.update(guard_codes)
                # Propagate guard warnings & S8 priority floor up to owning row cleanly.
                if guard_codes:
                    row["warnings"] = sorted(set(row["warnings"]) | set(guard_codes))
                    row["review_reasons"] = sorted(set(row["review_reasons"]) | set(guard_codes))
            if not semantic_complete:
                unit_priority = "UNASSESSED"
                unit_warnings.add("SEMANTIC_ANALYSIS_INCOMPLETE")
                unit_reasons.add("SEMANTIC_ANALYSIS_INCOMPLETE")
            elif unit_priority == "CRITICAL":
                unit_warnings.add("CRITICAL_PRIORITY_CHANGE")
                unit_reasons.add("CRITICAL_PRIORITY_CHANGE")

            rel = {
                "relation_id": rel_id,
                "relation_type": "PARAGRAPH_MOVE",
                "members": [
                    {"side": "old", "node_id": old_id, "role": "PARAGRAPH_UNIT", "span": old_span},
                    {"side": "new", "node_id": new_id, "role": "PARAGRAPH_UNIT", "span": new_span},
                ],
                "evidence": [
                    {
                        "side": "old",
                        "node_id": old_id,
                        "span": old_span,
                        "kind": "PARAGRAPH_MOVE_SOURCE",
                        "paired_with_index": 1,
                    },
                    {
                        "side": "new",
                        "node_id": new_id,
                        "span": new_span,
                        "kind": "PARAGRAPH_MOVE_TARGET",
                        "paired_with_index": 0,
                    },
                ],
                "confidence": min(1.0, max(0.0, sim_score)),
                "warnings": sorted(unit_warnings),
                "needs_review": bool(unit_warnings),
                "review_priority": unit_priority,
                "review_reasons": sorted(unit_reasons),
            }
            relations.append(rel)
            row_rel_ids.append(rel_id)

            # Invariant S8: never lower owning row priority; escalate if moved paragraph has higher severity.
            if semantic_complete and PRIORITY_RANK[unit_priority] > PRIORITY_RANK[row["review_priority"]]:
                row["review_priority"] = unit_priority
                if unit_priority == "CRITICAL":
                    row["warnings"] = sorted(set(row["warnings"]) | {"CRITICAL_PRIORITY_CHANGE"})
                    row["review_reasons"] = sorted(set(row["review_reasons"]) | {"CRITICAL_PRIORITY_CHANGE"})
            row["needs_review"] = bool(row["warnings"])

        row["relation_ids"] = row_rel_ids
        decisions.append({
            "scope": f"pair:{old_id}:{new_id}",
            "route_class": "HEURISTIC_ROUTE",
            "stage1_strategy": "TEXT_DIFF",
            "stage2_actions": ["PARAGRAPH_MOVE_DETECTION"],
            "reason": f"Detected {len(moved_pairs)} reordered logical paragraph unit(s)",
            "old_node_ids": [old_id],
            "new_node_ids": [new_id],
        })

    return relations, decisions
