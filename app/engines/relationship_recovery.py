"""Stage 3: Evidence-validated relationship recovery (M7 / P5-RECOVERY Rev 5 + I-M7-1)."""

from __future__ import annotations

from collections import Counter
from difflib import SequenceMatcher
import math
import re

from app.core import config
from app.engines.alignment_budget import AlignmentBudget, AlignmentBudgetError, AlignmentResultTooLargeError
from app.engines.change_guard import symmetric_unexplained_changes
from app.engines.clause_aligner import prune_candidate_pairs
from app.engines.entity_delta import pair_entities
from app.engines.entity_extractor import extract_direct_modalities, extract_entities
from app.engines.review_priority import PRIORITY_RANK, classify_pair, max_priority
from app.engines.similarity import (
    canonical_label_key,
    content_key,
    distinctive_tokens,
    fit_lexical_with_idf,
    lexical_similarity,
    project_lexical,
    title_similarity,
)
from app.engines.text_diff import diff_words, diff_words_with_anchors, tokenize_with_spans
from app.parsers.sentence_splitter import segment_sentences

# Closed sentence punctuation allowed in strict Rule 5 verbatim splits (N5-2: NEVER % or - or parens!).
_STRICT_SPLIT_SENTENCE_PUNCT = frozenset(".,;:")
_WORD_SPAN_RE = re.compile(r"\w+")
_STRUCTURAL_LABEL_TOKEN_RE = re.compile(
    r"^(?:điều|khoản|điểm|mục|chương|phần|phụ|lục|\d+(?:\.\d+)*[.):]?|[a-zđ][.)])$",
    re.I,
)
_ONE_TO_ONE_MIN_LEN = 15
_MAX_GROUP_K = 4
_MAX_UNMATCHED_WINDOW = 12


def _node_body(node: dict) -> str:
    off = node.get("body_offset", 0)
    text = node["own_text"][off:]
    return text if text.strip() else node["own_text"]


def _dist_list(text: str) -> list[str]:
    return [t for t in distinctive_tokens(text) if len(t) >= 2]


def _dist_set(text: str) -> set[str]:
    return set(_dist_list(text))


def _dist_cosine_counts(c1: Counter, c2: Counter, word_idf: dict[str, float]) -> float:
    if not c1 or not c2:
        return 0.0
    n1_sq = 0.0
    w1: dict[str, float] = {}
    for t, cnt in c1.items():
        val = cnt * word_idf.get(t, 1.0)
        w1[t] = val
        n1_sq += val * val
    n2_sq = 0.0
    dot = 0.0
    for t, cnt in c2.items():
        val = cnt * word_idf.get(t, 1.0)
        n2_sq += val * val
        if t in w1:
            dot += w1[t] * val
    if n1_sq <= 0.0 or n2_sq <= 0.0:
        return 0.0
    return dot / (math.sqrt(n1_sq) * math.sqrt(n2_sq))


def _dist_cosine_texts(a: str, b: str, word_idf: dict[str, float]) -> float:
    return _dist_cosine_counts(Counter(_dist_list(a)), Counter(_dist_list(b)), word_idf)


def _dist_cosine_sets(s1: set[str], s2: set[str], word_idf: dict[str, float]) -> float:
    return _dist_cosine_counts(Counter(s1), Counter(s2), word_idf)


def _word_tokens_with_spans(text: str) -> tuple[list[str], list[tuple[int, int]]]:
    words: list[str] = []
    spans: list[tuple[int, int]] = []
    for m in _WORD_SPAN_RE.finditer(text):
        words.append(m.group(0).lower())
        spans.append((m.start(), m.end()))
    return words, spans


def _common_run_residue_conflict(text_u: str, text_v: str, word_idf: dict[str, float]) -> bool:
    """M7 §2.4(3): Reject 1:1 / cross-type pairs dominated by a single >=50% common word run with conflicting residues."""
    wu = _WORD_SPAN_RE.findall(content_key(text_u).lower())
    wv = _WORD_SPAN_RE.findall(content_key(text_v).lower())
    min_len = min(len(wu), len(wv))
    if min_len == 0:
        return False
    match = SequenceMatcher(None, wu, wv, autojunk=False).find_longest_match(0, len(wu), 0, len(wv))
    if match.size < 0.50 * min_len:
        return False
    res_u = wu[: match.a] + wu[match.a + match.size :]
    res_v = wv[: match.b] + wv[match.b + match.size :]
    d_res_u = _dist_set(" ".join(res_u))
    d_res_v = _dist_set(" ".join(res_v))
    if d_res_u and d_res_v and _dist_cosine_sets(d_res_u, d_res_v, word_idf) < 0.25:
        return True
    return False


def _match_fragments_in_combined(
    combined_text: str,
    fragments: list[str],
    word_idf: dict[str, float],
    budget: AlignmentBudget,
) -> tuple[float, list[float], list[float], float, list[tuple[int, int] | None]]:
    """M7 §2.2(2): Locate contiguous non-overlapping spans for each fragment inside combined_text.

    Returns (s_sub, coverages, frag_cosines, rho_ov, char_spans).
    """
    c_words, c_spans = _word_tokens_with_spans(combined_text)
    d_combined = _dist_set(combined_text)
    n_c = len(c_words)
    if n_c == 0 or not d_combined:
        return 0.0, [0.0] * len(fragments), [0.0] * len(fragments), 0.0, [None] * len(fragments)

    # Precompute sentence word-index intervals via M4 internal sentence_splitter.
    sent_char_spans = segment_sentences(combined_text)
    sent_word_bounds: list[tuple[int, int]] = []
    for s_start, s_end in sent_char_spans:
        w_start = next((i for i, (a, b) in enumerate(c_spans) if b > s_start), None)
        w_end = None
        for i in range(n_c - 1, -1, -1):
            if c_spans[i][0] < s_end:
                w_end = i + 1
                break
        if w_start is not None and w_end is not None and w_start < w_end:
            sent_word_bounds.append((w_start, w_end))

    # Build candidate contiguous sentence windows (1..3 consecutive sentences).
    base_windows: set[tuple[int, int]] = set()
    for i in range(len(sent_word_bounds)):
        for span_len in range(1, min(4, len(sent_word_bounds) - i + 1)):
            base_windows.add((sent_word_bounds[i][0], sent_word_bounds[i + span_len - 1][1]))
    base_windows.add((0, n_c))

    claim_count = [0] * n_c
    coverages: list[float] = []
    frag_cosines: list[float] = []
    chosen_char_spans: list[tuple[int, int] | None] = []

    for frag in fragments:
        df = _dist_set(frag)
        if not df:
            coverages.append(0.0)
            frag_cosines.append(0.0)
            chosen_char_spans.append(None)
            continue
        f_words = _WORD_SPAN_RE.findall(content_key(frag).lower())
        max_win_words = max(2 * len(f_words), len(f_words) + 12)

        hit_positions = [i for i, w in enumerate(c_words) if w in df]
        budget.charge("recovery_work", max(1, len(c_words) + len(hit_positions)), "STAGE3_RECOVERY")
        if not hit_positions:
            coverages.append(0.0)
            frag_cosines.append(0.0)
            chosen_char_spans.append(None)
            continue

        windows: set[tuple[int, int]] = set(base_windows)
        # Add bounded token-anchored contiguous windows around matching distinctive hits.
        max_hits = hit_positions[:40]
        for idx_a, pos_a in enumerate(max_hits):
            for pos_b in max_hits[idx_a:]:
                if pos_b - pos_a + 1 > max_win_words:
                    break
                windows.add((pos_a, pos_b + 1))

        f_word_set = set(f_words)
        best_key = None
        best_win = None
        for a, b in sorted(windows):
            if a >= b:
                continue
            unclaimed_set: set[str] = set()
            total_set: set[str] = set()
            overlap_pen = 0
            noise_words = 0
            for i in range(a, b):
                w = c_words[i]
                if w not in f_word_set:
                    noise_words += 1
                if w in df:
                    total_set.add(w)
                    if claim_count[i] == 0:
                        unclaimed_set.add(w)
                    else:
                        overlap_pen += 1
            if not total_set:
                continue
            is_sent_aligned = 1 if (a, b) in base_windows else 0
            # Prefer maximal unclaimed coverage, minimal overlap, minimal noise outside fragment,
            # sentence-boundary alignment, maximal total, tighter span, earliest start.
            key = (len(unclaimed_set), -overlap_pen, -noise_words, is_sent_aligned, len(total_set), -(b - a), -a)
            if best_key is None or key > best_key:
                best_key = key
                best_win = (a, b)

        if best_win is None:
            coverages.append(0.0)
            frag_cosines.append(0.0)
            chosen_char_spans.append(None)
            continue

        a, b = best_win
        # Expand window edges to include matching non-distinctive leading/trailing words (e.g. "Bên")
        # when unclaimed so evidence spans cover the full fragment sentence verbatim.
        if f_words:
            # Align leading edge against fragment prefix
            first_match_in_f = next((k for k, fw in enumerate(f_words) if fw == c_words[a]), None)
            if first_match_in_f is not None:
                fk = first_match_in_f - 1
                while fk >= 0 and a > 0 and claim_count[a - 1] == 0 and c_words[a - 1] == f_words[fk]:
                    a -= 1
                    fk -= 1
            # Align trailing edge against fragment suffix
            last_match_in_f = next((k for k in range(len(f_words) - 1, -1, -1) if f_words[k] == c_words[b - 1]), None)
            if last_match_in_f is not None:
                fk = last_match_in_f + 1
                while fk < len(f_words) and b < n_c and claim_count[b] == 0 and c_words[b] == f_words[fk]:
                    b += 1
                    fk += 1
        matched_words_in_win = set()
        for i in range(a, b):
            w = c_words[i]
            if w in df:
                matched_words_in_win.add(w)
                claim_count[i] += 1
        cov = len(matched_words_in_win) / max(1, len(df))
        char_a, char_b = c_spans[a][0], c_spans[b - 1][1]
        # Extend trailing punctuation if immediately attached to end of matched sentence.
        while char_b < len(combined_text) and combined_text[char_b] in ".;:!?":
            char_b += 1
        sub_text = combined_text[char_a:char_b]
        f_cos = _dist_cosine_texts(frag, sub_text, word_idf)
        coverages.append(cov)
        frag_cosines.append(f_cos)
        chosen_char_spans.append((char_a, char_b))

    matched_indices = [i for i in range(n_c) if claim_count[i] >= 1]
    overlap_indices = [i for i in matched_indices if claim_count[i] >= 2]
    rho_ov = len(overlap_indices) / max(1, len(matched_indices))
    covered_dist_types = {c_words[i] for i in matched_indices} & d_combined
    s_sub = (len(covered_dist_types) / max(1, len(d_combined))) * (1.0 - rho_ov)
    return s_sub, coverages, frag_cosines, rho_ov, chosen_char_spans


def _match_m2m_fragments_in_combined(
    combined_text: str,
    fragments: list[str],
    word_idf: dict[str, float],
    budget: AlignmentBudget,
) -> tuple[float, list[float], list[float], float]:
    """Match multi-sentence M:N fragments sentence-by-sentence against combined_text without overlap."""
    sub_frags: list[str] = []
    owner_idx: list[int] = []
    for f_idx, frag in enumerate(fragments):
        sents = [frag[s:e].strip() for s, e in segment_sentences(frag) if frag[s:e].strip()]
        if not sents:
            sents = [frag]
        for s in sents:
            if _dist_set(s):
                sub_frags.append(s)
                owner_idx.append(f_idx)
    if not sub_frags:
        return 0.0, [0.0] * len(fragments), [0.0] * len(fragments), 0.0
    s_sub, sub_covs, sub_cos, rho_ov, _ = _match_fragments_in_combined(
        combined_text, sub_frags, word_idf, budget,
    )
    # Aggregate per-node coverage as weighted average of its sentences' distinctive coverage.
    node_cov_num = [0.0] * len(fragments)
    node_cov_den = [0] * len(fragments)
    node_min_cos = [1.0] * len(fragments)
    for sf, o_idx, cov, fcos in zip(sub_frags, owner_idx, sub_covs, sub_cos):
        w = max(1, len(_dist_set(sf)))
        node_cov_num[o_idx] += cov * w
        node_cov_den[o_idx] += w
        if fcos < node_min_cos[o_idx]:
            node_min_cos[o_idx] = fcos
    covs = [node_cov_num[i] / node_cov_den[i] if node_cov_den[i] else 0.0 for i in range(len(fragments))]
    coses = [node_min_cos[i] if node_cov_den[i] else 0.0 for i in range(len(fragments))]
    return s_sub, covs, coses, rho_ov


def _composite_score(
    s_body: float,
    s_sub: float,
    s_head: float | None,
    s_parent: float,
    s_nbr: float,
    s_ord: float,
) -> float:
    """M7 §2.3 Exact 2-branch closed-form composite score (weights sum strictly to 1.00)."""
    if s_head is None:
        return 0.50 * s_body + 0.25 * s_sub + 0.10 * s_parent + 0.08 * s_nbr + 0.07 * s_ord
    return 0.45 * s_body + 0.20 * s_sub + 0.12 * s_head + 0.09 * s_parent + 0.07 * s_nbr + 0.07 * s_ord


def _anchor_neighbors(
    indices: list[int],
    side_anchors: list[tuple[int, tuple[str, str]]],
) -> tuple[set[tuple[str, str]], tuple[str, str] | None, tuple[str, str] | None]:
    """Find nearest exact-anchor pairs bracketing indices (up to 2 before and 2 after -> nearest prev & next)."""
    if not indices or not side_anchors:
        return set(), None, None
    lo, hi = min(indices), max(indices)
    prev_pair = None
    next_pair = None
    for pos, pair in side_anchors:
        if pos < lo:
            prev_pair = pair
        elif pos > hi:
            next_pair = pair
            break
    nbrs: set[tuple[str, str]] = set()
    if prev_pair is not None:
        nbrs.add(prev_pair)
    if next_pair is not None:
        nbrs.add(next_pair)
    return nbrs, prev_pair, next_pair


def _compute_structural_signals(
    left_ids: list[str],
    right_ids: list[str],
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
    old_idx_map: dict[str, int],
    new_idx_map: dict[str, int],
    old_anchors: list[tuple[int, tuple[str, str]]],
    new_anchors: list[tuple[int, tuple[str, str]]],
    parents: dict[str, str],
    old_art_pos: dict[str, int],
    new_art_pos: dict[str, int],
) -> tuple[float | None, float, float, float]:
    # s_head
    t_old = old_nodes[left_ids[0]].get("title")
    t_new = new_nodes[right_ids[0]].get("title")
    s_head = title_similarity(t_old, t_new, 0.5) if (t_old and t_new) else None

    # s_parent
    old_pids = [old_nodes[u].get("parent_id") for u in left_ids]
    new_pids = [new_nodes[v].get("parent_id") for v in right_ids]
    if all(p is not None for p in old_pids) and all(p is not None for p in new_pids):
        if len(set(old_pids)) == 1 and len(set(new_pids)) == 1 and parents.get(old_pids[0]) == new_pids[0]:
            s_parent = 1.0
        else:
            # Adjacent parent articles check
            mapped_new_idx = [new_art_pos[parents[p]] for p in old_pids if p in parents and parents[p] in new_art_pos]
            actual_new_idx = [new_art_pos[p] for p in new_pids if p in new_art_pos]
            if mapped_new_idx and actual_new_idx and min(
                abs(a - b) for a in mapped_new_idx for b in actual_new_idx
            ) <= 1:
                s_parent = 0.5
            else:
                s_parent = 0.0
    else:
        s_parent = 0.0

    # s_nbr & s_ord (M7-3: explicit s_nbr = 0.0 when anchor sets empty)
    l_indices = [old_idx_map[u] for u in left_ids]
    r_indices = [new_idx_map[v] for v in right_ids]
    n_l, prev_l, next_l = _anchor_neighbors(l_indices, old_anchors)
    n_r, prev_r, next_r = _anchor_neighbors(r_indices, new_anchors)
    union_n = n_l | n_r
    if not union_n:
        s_nbr = 0.0
    else:
        s_nbr = len(n_l & n_r) / len(union_n)

    if prev_l is not None and prev_l == prev_r and next_l is not None and next_l == next_r:
        s_ord = 1.0
    elif (prev_l is not None and prev_l == prev_r) or (next_l is not None and next_l == next_r):
        s_ord = 0.5
    elif not old_anchors and not new_anchors:
        rel_l = (sum(l_indices) / len(l_indices)) / max(1, len(old_idx_map) - 1)
        rel_r = (sum(r_indices) / len(r_indices)) / max(1, len(new_idx_map) - 1)
        s_ord = 0.5 if abs(rel_l - rel_r) <= 0.25 else 0.0
    else:
        s_ord = 0.0

    return s_head, s_parent, s_nbr, s_ord


def _passes_discriminative_gate(
    concat_old: str,
    concat_new: str,
    word_idf: dict[str, float],
    median_idf: float,
) -> tuple[bool, int]:
    """M7 §2.4(1): >= 3 shared distinctive terms and >= 2 with word_idf >= median_idf."""
    shared = _dist_set(concat_old) & _dist_set(concat_new)
    if len(shared) < 3:
        return False, len(shared)
    high_idf_count = sum(1 for t in shared if word_idf.get(t, 0.0) >= median_idf)
    return high_idf_count >= 2, len(shared)


def _concat_with_offsets(node_ids: list[str], nodes: dict[str, dict]) -> tuple[str, list[dict]]:
    """Concatenate member body texts with single spaces and record exact char offset maps."""
    parts: list[str] = []
    mapping: list[dict] = []
    cursor = 0
    for idx, nid in enumerate(node_ids):
        node = nodes[nid]
        off = node.get("body_offset", 0)
        body = node["own_text"][off:]
        if not body.strip():
            off = 0
            body = node["own_text"]
        if idx > 0:
            parts.append(" ")
            cursor += 1
        start = cursor
        end = start + len(body)
        parts.append(body)
        mapping.append({
            "node_id": nid,
            "body_offset": off,
            "concat_start": start,
            "concat_end": end,
        })
        cursor = end
    return "".join(parts), mapping


def _is_strict_structural_or_punct_only(text: str) -> bool:
    """R4-M7-1 / N5-2: True iff text contains ONLY whitespace, closed sentence punct {.,;:}, or structural label tokens."""
    if not text:
        return True
    for ch in text:
        if ch.isspace() or ch in _STRICT_SPLIT_SENTENCE_PUNCT:
            continue
        if not (ch.isalnum() or ch in "._)"):
            # Immediately reject %, -, +, (, ), [, ], !, ?, quotes, math/polarity symbols (N5-2!)
            return False
    # Check remaining non-punct tokens are strictly structural labels (or empty).
    cleaned = "".join(" " if (ch.isspace() or ch in _STRICT_SPLIT_SENTENCE_PUNCT) else ch for ch in text)
    tokens = [tok for tok in cleaned.split() if tok]
    if not tokens:
        return True
    return all(_STRUCTURAL_LABEL_TOKEN_RE.match(tok) is not None for tok in tokens)


def _entity_identity_key(ent: dict) -> tuple:
    return (
        ent.get("signal_type"),
        ent.get("normalized_value"),
        ent.get("money_amount"),
        ent.get("money_currency"),
        ent.get("duration_value"),
        ent.get("duration_unit"),
        ent.get("date_iso"),
        ent.get("percentage_rate"),
        ent.get("percentage_period"),
        ent.get("modality_group"),
        ent.get("cross_ref_target"),
    )


def _verbatim_unchanged_spans(concat_old: str, concat_new: str, opcodes: list[dict]) -> list[tuple[int, int, int, int]]:
    """Compute exact aligned verbatim unchanged char intervals between opcodes via token alignment."""
    old_toks = [(t["text"], t["start"], t["end"]) for t in tokenize_with_spans(concat_old)]
    new_toks = [(t["text"], t["start"], t["end"]) for t in tokenize_with_spans(concat_new)]
    if not opcodes:
        if concat_old == concat_new and concat_old:
            return [(0, len(concat_old), 0, len(concat_new))]
        # Token-equal with whitespace differences: map token-by-token verbatim runs.
        runs: list[tuple[int, int, int, int]] = []
        if len(old_toks) == len(new_toks):
            for (_, os, oe), (_, ns, ne) in zip(old_toks, new_toks):
                if concat_old[os:oe] == concat_new[ns:ne]:
                    if runs and runs[-1][1] + 1 == os and runs[-1][3] + 1 == ns and concat_old[runs[-1][1]:os] == concat_new[runs[-1][3]:ns]:
                        prev = runs[-1]
                        runs[-1] = (prev[0], oe, prev[2], ne)
                    else:
                        runs.append((os, oe, ns, ne))
        return runs

    # Replay unchanged tokens in lockstep outside opcodes to derive exact verbatim char spans.
    runs = []
    oi = 0
    ni = 0
    for op in opcodes:
        osp = op["old_span"]
        nsp = op["new_span"]
        while oi < len(old_toks) and ni < len(new_toks):
            o_end_limit = osp["start"] if osp else len(concat_old) + 1
            n_end_limit = nsp["start"] if nsp else len(concat_new) + 1
            if old_toks[oi][1] >= o_end_limit or new_toks[ni][1] >= n_end_limit:
                break
            ot, os, oe = old_toks[oi]
            nt, ns, ne = new_toks[ni]
            if ot == nt:
                if runs and concat_old[runs[-1][1]:os] == concat_new[runs[-1][3]:ns] and (os - runs[-1][1]) == (ns - runs[-1][3]):
                    prev = runs[-1]
                    runs[-1] = (prev[0], oe, prev[2], ne)
                else:
                    runs.append((os, oe, ns, ne))
            oi += 1
            ni += 1
        if osp:
            while oi < len(old_toks) and old_toks[oi][1] < osp["end"]:
                oi += 1
        if nsp:
            while ni < len(new_toks) and new_toks[ni][1] < nsp["end"]:
                ni += 1
    while oi < len(old_toks) and ni < len(new_toks):
        ot, os, oe = old_toks[oi]
        nt, ns, ne = new_toks[ni]
        if ot == nt:
            if runs and concat_old[runs[-1][1]:os] == concat_new[runs[-1][3]:ns] and (os - runs[-1][1]) == (ns - runs[-1][3]):
                prev = runs[-1]
                runs[-1] = (prev[0], oe, prev[2], ne)
            else:
                runs.append((os, oe, ns, ne))
        oi += 1
        ni += 1
    return runs


def _check_strict_verbatim_split_rule5(
    left_ids: list[str],
    right_ids: list[str],
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
    old_row_by_id: dict[str, dict],
    new_row_by_id: dict[str, dict],
    budget: AlignmentBudget,
) -> tuple[bool, set[tuple[str, str]], list[dict], str, str, list[dict], list[dict]]:
    """Evaluate M7 §3 Rule 5 (R4-M7-1, N-M7-1, N5-2) + prepare positional bijection info.

    Returns (passes_rule5, matched_entity_keys, opcodes, concat_old, concat_new, old_map, new_map).
    """
    concat_old, old_map = _concat_with_offsets(left_ids, old_nodes)
    concat_new, new_map = _concat_with_offsets(right_ids, new_nodes)
    budget.charge("recovery_work", max(1, len(concat_old) + len(concat_new)), "STAGE3_RECOVERY")
    opcodes = diff_words(concat_old, concat_new)

    # Condition 5(a): EVERY non-verbatim residual opcode consists EXCLUSIVELY of structural labels, whitespace, {.,;:}.
    residual_only_structural_punct = True
    for op in opcodes:
        if op["old_span"] is not None:
            seg = concat_old[op["old_span"]["start"] : op["old_span"]["end"]]
            if not _is_strict_structural_or_punct_only(seg):
                residual_only_structural_punct = False
                break
        if op["new_span"] is not None:
            seg = concat_new[op["new_span"]["start"] : op["new_span"]["end"]]
            if not _is_strict_structural_or_punct_only(seg):
                residual_only_structural_punct = False
                break

    # Condition 5(c): H3a8 symmetric_unexplained_changes must be empty on the net residual.
    guard_codes = symmetric_unexplained_changes(concat_old, 0, concat_new, 0, opcodes, [])
    if guard_codes:
        return False, set(), opcodes, concat_old, concat_new, old_map, new_map

    if not residual_only_structural_punct:
        return False, set(), opcodes, concat_old, concat_new, old_map, new_map

    # Condition 5(b): Exact positional 1-to-1 verbatim entity bijection (N-M7-1).
    verbatim_runs = _verbatim_unchanged_spans(concat_old, concat_new, opcodes)
    old_map_by_id = {m["node_id"]: m for m in old_map}
    new_map_by_id = {m["node_id"]: m for m in new_map}

    old_mapped_ents: list[tuple[str, dict, int, int]] = []
    for u in left_ids:
        row = old_row_by_id[u]
        m = old_map_by_id[u]
        for ent in row.get("old_entities", []):
            if ent.get("evidence_scope") == "INHERITED":
                continue
            if ent.get("is_ambiguous"):
                return False, set(), opcodes, concat_old, concat_new, old_map, new_map
            cs = ent["char_start"] - m["body_offset"] + m["concat_start"]
            ce = ent["char_end"] - m["body_offset"] + m["concat_start"]
            if cs < m["concat_start"] or ce > m["concat_end"]:
                return False, set(), opcodes, concat_old, concat_new, old_map, new_map
            old_mapped_ents.append((u, ent, cs, ce))

    new_mapped_ents: list[tuple[str, dict, int, int]] = []
    for v in right_ids:
        row = new_row_by_id[v]
        m = new_map_by_id[v]
        for ent in row.get("new_entities", []):
            if ent.get("evidence_scope") == "INHERITED":
                continue
            if ent.get("is_ambiguous"):
                return False, set(), opcodes, concat_old, concat_new, old_map, new_map
            cs = ent["char_start"] - m["body_offset"] + m["concat_start"]
            ce = ent["char_end"] - m["body_offset"] + m["concat_start"]
            if cs < m["concat_start"] or ce > m["concat_end"]:
                return False, set(), opcodes, concat_old, concat_new, old_map, new_map
            new_mapped_ents.append((v, ent, cs, ce))

    consumed_new: set[int] = set()
    matched_ids: set[tuple[str, str]] = set()
    for u, ent_o, os, oe in old_mapped_ents:
        # Must lie 100% inside a single verbatim unchanged run.
        target_pos = None
        for ro_s, ro_e, rn_s, rn_e in verbatim_runs:
            if ro_s <= os and oe <= ro_e:
                target_pos = (rn_s + (os - ro_s), rn_s + (oe - ro_s))
                break
        if target_pos is None:
            return False, set(), opcodes, concat_old, concat_new, old_map, new_map
        key_o = _entity_identity_key(ent_o)
        found_idx = None
        for idx_n, (v, ent_n, ns, ne) in enumerate(new_mapped_ents):
            if idx_n in consumed_new:
                continue
            if (ns, ne) == target_pos and _entity_identity_key(ent_n) == key_o:
                found_idx = idx_n
                break
        if found_idx is None:
            return False, set(), opcodes, concat_old, concat_new, old_map, new_map
        consumed_new.add(found_idx)
        matched_ids.add(("old", ent_o["entity_id"]))
        matched_ids.add(("new", new_mapped_ents[found_idx][1]["entity_id"]))

    if len(consumed_new) != len(new_mapped_ents):
        return False, set(), opcodes, concat_old, concat_new, old_map, new_map

    return True, matched_ids, opcodes, concat_old, concat_new, old_map, new_map


def _compute_production_unpaired_p_base(
    left_ids: list[str],
    right_ids: list[str],
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
    old_row_by_id: dict[str, dict],
    new_row_by_id: dict[str, dict],
    budget: AlignmentBudget,
) -> str:
    """Compute exact P_base(L, R) via production unpaired pair_entities + classify_pair (M3 §1.3 / M7 §3 step 4)."""
    priorities: list[str] = ["LOW"]
    for u in left_ids:
        row = old_row_by_id[u]
        priorities.append(row.get("review_priority", "LOW"))
        node = old_nodes[u]
        ents = row.get("old_entities", [])
        body_len = len(node["own_text"])
        del_ops = (
            [{"type": "delete", "old_span": {"start": node["body_offset"], "end": body_len}, "new_span": None}]
            if node["body_offset"] < body_len
            else []
        )
        try:
            deltas = pair_entities(ents, [], del_ops, max_candidates=budget.max_b3_pair_candidates)
        except (AlignmentBudgetError, AlignmentResultTooLargeError):
            return "CRITICAL"
        res = classify_pair("DELETED", node["node_type"], None, [], deltas, ents, [])
        priorities.append(res["review_priority"])

    for v in right_ids:
        row = new_row_by_id[v]
        priorities.append(row.get("review_priority", "LOW"))
        node = new_nodes[v]
        ents = row.get("new_entities", [])
        body_len = len(node["own_text"])
        add_ops = (
            [{"type": "insert", "old_span": None, "new_span": {"start": node["body_offset"], "end": body_len}}]
            if node["body_offset"] < body_len
            else []
        )
        try:
            deltas = pair_entities([], ents, add_ops, max_candidates=budget.max_b3_pair_candidates)
        except (AlignmentBudgetError, AlignmentResultTooLargeError):
            return "CRITICAL"
        res = classify_pair("ADDED", node["node_type"], None, [], deltas, [], ents)
        priorities.append(res["review_priority"])

    return max_priority(*priorities)


def _compute_net_p_sem(
    left_ids: list[str],
    right_ids: list[str],
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
    old_row_by_id: dict[str, dict],
    new_row_by_id: dict[str, dict],
    concat_old: str,
    concat_new: str,
    opcodes: list[dict],
    old_map: list[dict],
    new_map: list[dict],
    budget: AlignmentBudget,
) -> str:
    """Compute net semantic priority P_sem on concatenated residual opcodes + H3a8."""
    old_map_by_id = {m["node_id"]: m for m in old_map}
    new_map_by_id = {m["node_id"]: m for m in new_map}
    proj_old = []
    for u in left_ids:
        m = old_map_by_id[u]
        for ent in old_row_by_id[u].get("old_entities", []):
            if ent.get("evidence_scope") == "INHERITED":
                continue
            cs = max(0, ent["char_start"] - m["body_offset"] + m["concat_start"])
            ce = max(cs, ent["char_end"] - m["body_offset"] + m["concat_start"])
            proj_old.append({**ent, "char_start": cs, "char_end": ce})
    proj_new = []
    for v in right_ids:
        m = new_map_by_id[v]
        for ent in new_row_by_id[v].get("new_entities", []):
            if ent.get("evidence_scope") == "INHERITED":
                continue
            cs = max(0, ent["char_start"] - m["body_offset"] + m["concat_start"])
            ce = max(cs, ent["char_end"] - m["body_offset"] + m["concat_start"])
            proj_new.append({**ent, "char_start": cs, "char_end": ce})
    try:
        deltas = pair_entities(proj_old, proj_new, opcodes, max_candidates=budget.max_b3_pair_candidates)
    except (AlignmentBudgetError, AlignmentResultTooLargeError):
        return "CRITICAL"
    primary_type = old_nodes[left_ids[0]]["node_type"]
    res = classify_pair("MODIFIED", primary_type, None, [], deltas, proj_old, proj_new)
    prio = res["review_priority"]
    guard = symmetric_unexplained_changes(concat_old, 0, concat_new, 0, opcodes, deltas)
    if guard:
        prio = max_priority(prio, "HIGH")
    return prio


def _member_label_change(node: dict, kind: str) -> dict | None:
    """Build LabelChange for an added/deleted split or merge member (M7 §3)."""
    lbl = node.get("number_label")
    canon = canonical_label_key(lbl)
    if canon is None:
        return None
    nspan = node.get("number_span")
    if kind == "ADDED":
        return {
            "old_label": None,
            "new_label": lbl,
            "old_canonical": None,
            "new_canonical": canon,
            "old_span": None,
            "new_span": dict(nspan) if nspan else None,
            "kind": "ADDED",
        }
    return {
        "old_label": lbl,
        "new_label": None,
        "old_canonical": canon,
        "new_canonical": None,
        "old_span": dict(nspan) if nspan else None,
        "new_span": None,
        "kind": "DELETED",
    }


def _recompute_member_row_for_verbatim_rule5(row: dict, matched_entity_ids: set[tuple[str, str]]) -> None:
    """Apply strict Rule 5 verbatim entity delta omission on a member row (ONLY when ALL step 5 conditions hold!)."""
    kept_deltas = []
    for delta in row.get("entity_deltas", []):
        oe = delta.get("old_entity")
        ne = delta.get("new_entity")
        if oe and ne is None and ("old", oe["entity_id"]) in matched_entity_ids:
            continue
        if ne and oe is None and ("new", ne["entity_id"]) in matched_entity_ids:
            continue
        kept_deltas.append(delta)
    row["entity_deltas"] = kept_deltas
    row["evidence_basis"] = "VERBATIM_POSITIONAL_SPLIT_MATCH"

    # Recompute priority strictly from remaining non-moved deltas & structural warnings; verbatim split member -> MEDIUM.
    base_warnings = [w for w in row.get("warnings", []) if w != "CRITICAL_PRIORITY_CHANGE"]
    if "SPLIT_RESTRUCTURE_REVIEW" not in base_warnings:
        base_warnings.append("SPLIT_RESTRUCTURE_REVIEW")

    # Determine if any remaining non-moved critical/high issue persists.
    has_remaining_critical = any(
        d["signal_type"] in {"MONEY_CHANGE", "PERCENTAGE_CHANGE", "MODALITY_SIGNAL_CHANGE"}
        and (
            d["is_value_changed"]
            or any(e and e.get("is_ambiguous") for e in (d.get("old_entity"), d.get("new_entity")))
        )
        for d in kept_deltas
    )
    has_remaining_high = any(
        d["signal_type"] in {"DATE_DURATION_CHANGE", "CROSS_REF_CHANGE"} and d["is_value_changed"]
        for d in kept_deltas
    )
    if has_remaining_critical:
        prio = "CRITICAL"
        if "CRITICAL_PRIORITY_CHANGE" not in base_warnings:
            base_warnings.append("CRITICAL_PRIORITY_CHANGE")
    elif has_remaining_high:
        prio = "HIGH"
    else:
        prio = "MEDIUM"
    for td in row.get("table_diffs", ()):
        prio = max_priority(prio, td.get("review_priority", "LOW"))
    if prio == "CRITICAL" and "CRITICAL_PRIORITY_CHANGE" not in base_warnings:
        base_warnings.append("CRITICAL_PRIORITY_CHANGE")

    row["review_priority"] = prio
    row["warnings"] = sorted(set(base_warnings))
    reasons = [r for r in row.get("review_reasons", []) if r not in {
        "CRITICAL_PRIORITY_CHANGE",
        "MONEY_CHANGE_MATERIAL",
        "PERCENTAGE_CHANGE_MATERIAL",
        "MODALITY_SIGNAL_CHANGE_MATERIAL",
        "CLAUSE_OR_TABLE_ADD_DELETE",
        "ARTICLE_ADD_DELETE",
    }]
    if has_remaining_critical:
        reasons.append("CRITICAL_PRIORITY_CHANGE")
    reasons.append("SPLIT_RESTRUCTURE_REVIEW")
    row["review_reasons"] = sorted(set(reasons))
    row["semantic_signals"] = sorted({d["signal_type"] for d in kept_deltas} | ({"TEXT_EDIT"} if not kept_deltas else set()))
    row["needs_review"] = bool(row["warnings"])


def _append_restructure_marker(row: dict, marker: str, relation_id: str) -> None:
    if relation_id not in row.setdefault("relation_ids", []):
        row["relation_ids"] = sorted(set(row["relation_ids"]) | {relation_id})
    ct = set(row.get("change_types", []))
    ct.add(marker)
    row["change_types"] = sorted(ct)


def _count_one_sided_tokens(word_changes: list[dict], node: dict, side: str) -> int:
    span_key = "old_span" if side == "old" else "new_span"
    text = node["own_text"]
    count = 0
    for wc in word_changes:
        sp = wc.get(span_key)
        if sp is None:
            continue
        if (side == "old" and wc["type"] in ("delete", "replace")) or (
            side == "new" and wc["type"] in ("insert", "replace")
        ):
            count += len(_WORD_SPAN_RE.findall(text[sp["start"] : sp["end"]]))
    return count


def _recompute_pair_semantics_for_recovery(
    row: dict,
    old_node: dict,
    new_node: dict,
    old_row_prev: dict,
    new_row_prev: dict,
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
    budget: AlignmentBudget,
) -> None:
    """Recompute word_changes, entities, deltas, priority with S8 floor max(P_sem, P_base) for recovered 1:1 / cross-type."""
    old_body = old_node["own_text"][old_node["body_offset"] :]
    new_body = new_node["own_text"][new_node["body_offset"] :]
    diff_items = diff_words_with_anchors(old_body, new_body)
    changes = []
    for change in diff_items:
        item = {"type": change["type"]}
        for skey, off in (("old_span", old_node["body_offset"]), ("new_span", new_node["body_offset"])):
            sp = change[skey]
            item[skey] = {k: val + off for k, val in sp.items()} if sp else None
        if change.get("old_anchor") is not None:
            item["old_anchor"] = change["old_anchor"] + old_node["body_offset"]
        if change.get("new_anchor") is not None:
            item["new_anchor"] = change["new_anchor"] + new_node["body_offset"]
        changes.append(item)
    row["word_changes"] = changes

    # Category consistent with SDM-3 truth table and alignment.py
    ko = canonical_label_key(old_node.get("number_label"))
    kn = canonical_label_key(new_node.get("number_label"))
    renumbered = ko is not None and kn is not None and ko != kn
    label_one_sided = (ko is None) != (kn is None)
    label_format_only = ko == kn and old_node.get("number_label") != new_node.get("number_label")

    pstat = row["parent_status"]
    if pstat == "CHANGED":
        row["category"] = "MOVED_AND_MODIFIED" if changes else "MOVED"
    elif changes:
        row["category"] = "MODIFIED"
    elif renumbered:
        row["category"] = "RENUMBERED"
    else:
        row["category"] = "UNCHANGED"

    # Compute P_base from exact pre-recovery production unpaired rows!
    p_base = max_priority(
        old_row_prev.get("review_priority", "LOW"),
        new_row_prev.get("review_priority", "LOW"),
    )

    old_ents = list(old_row_prev.get("old_entities", []))
    new_ents = list(new_row_prev.get("new_entities", []))
    deltas = pair_entities(old_ents, new_ents, changes, max_candidates=budget.max_b3_pair_candidates)

    warnings = list(row.get("warnings", []))
    if "AMBIGUOUS_CLAUSE_ALIGNMENT" not in warnings:
        warnings.append("AMBIGUOUS_CLAUSE_ALIGNMENT")
    if row.get("cross_type_match") and "CROSS_TYPE_ALIGNMENT" not in warnings:
        warnings.append("CROSS_TYPE_ALIGNMENT")
    if pstat == "CHANGED" and "CROSS_ARTICLE_CLAUSE_MOVE" not in warnings:
        warnings.append("CROSS_ARTICLE_CLAUSE_MOVE")
    if pstat == "UNKNOWN" and "PARENT_ALIGNMENT_UNKNOWN" not in warnings:
        warnings.append("PARENT_ALIGNMENT_UNKNOWN")

    classified = classify_pair(
        row["category"],
        row["node_type"],
        row["parent_changed"],
        warnings,
        deltas,
        old_ents,
        new_ents,
        parent_status=pstat,
        body_format_only=False,
    )
    guard_codes = symmetric_unexplained_changes(
        old_node["own_text"],
        old_node["body_offset"],
        new_node["own_text"],
        new_node["body_offset"],
        changes,
        deltas,
        old_paragraph_boundaries=old_node.get("paragraph_boundaries") or (),
        new_paragraph_boundaries=new_node.get("paragraph_boundaries") or (),
    )
    final_warnings = set(classified["warnings"]) | set(guard_codes)
    final_reasons = set(classified["review_reasons"]) | set(guard_codes)
    p_sem = classified["review_priority"]
    if guard_codes:
        p_sem = max_priority(p_sem, "HIGH")

    # S8 floor: row.review_priority = max(P_sem, P_base) ALWAYS!
    final_prio = max_priority(p_sem, p_base)
    if final_prio == "CRITICAL":
        final_warnings.add("CRITICAL_PRIORITY_CHANGE")
        final_reasons.add("CRITICAL_PRIORITY_CHANGE")

    row["old_entities"] = old_ents
    row["new_entities"] = new_ents
    row["entity_deltas"] = deltas
    row["semantic_signals"] = classified["semantic_signals"]
    row["review_priority"] = final_prio
    row["warnings"] = sorted(final_warnings)
    row["review_reasons"] = sorted(final_reasons)
    row["needs_review"] = bool(row["warnings"])

    # Compute change_types & label_change matching SHARED-DATA-MODEL §1.3 truth table
    ct: set[str] = set()
    cat = row["category"]
    if cat == "UNCHANGED":
        if label_one_sided:
            ct.add("LABEL_CHANGED")
        elif label_format_only:
            ct.add("FORMAT_CHANGED")
    elif cat == "RENUMBERED":
        ct.add("RENUMBERED")
    elif cat == "MODIFIED":
        ct.add("CONTENT_MODIFIED")
        if renumbered:
            ct.add("RENUMBERED")
        if label_one_sided:
            ct.add("LABEL_CHANGED")
    elif cat == "MOVED":
        ct.add("MOVED")
        if pstat == "CHANGED":
            ct.add("PARENT_CHANGED")
        if renumbered:
            ct.add("RENUMBERED")
        if label_one_sided:
            ct.add("LABEL_CHANGED")
        elif label_format_only:
            ct.add("FORMAT_CHANGED")
    elif cat == "MOVED_AND_MODIFIED":
        ct.add("MOVED")
        ct.add("CONTENT_MODIFIED")
        if pstat == "CHANGED":
            ct.add("PARENT_CHANGED")
        if renumbered:
            ct.add("RENUMBERED")
        if label_one_sided:
            ct.add("LABEL_CHANGED")
    row["change_types"] = sorted(ct)
    if ko != kn:
        row["label_change"] = {
            "old_label": old_node.get("number_label"),
            "new_label": new_node.get("number_label"),
            "old_canonical": ko,
            "new_canonical": kn,
            "old_span": old_node.get("number_span"),
            "new_span": new_node.get("number_span"),
            "kind": "RENUMBERED" if renumbered else ("ADDED" if ko is None else "DELETED"),
        }
    else:
        row["label_change"] = None


def recover_relationships(
    records: list[dict],
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
    old_order: list[str],
    new_order: list[str],
    budget: AlignmentBudget,
    *,
    semantic_complete: bool = True,
    existing_relations: list[dict] | None = None,
) -> tuple[list[dict], list[dict], list[dict], list[str]]:
    """Run M7 Stage 3 relationship recovery.

    Returns (updated_records, new_relations, routing_decisions, limitations).
    """
    if not semantic_complete:
        return records, [], [], []

    old_idx_map = {nid: idx for idx, nid in enumerate(old_order)}
    new_idx_map = {nid: idx for idx, nid in enumerate(new_order)}
    old_art_pos = {nid: idx for idx, nid in enumerate(nid for nid in old_order if old_nodes[nid]["node_type"] == "ARTICLE")}
    new_art_pos = {nid: idx for idx, nid in enumerate(nid for nid in new_order if new_nodes[nid]["node_type"] == "ARTICLE")}

    parents = {
        r["old_node_id"]: r["new_node_id"]
        for r in records
        if r["node_type"] == "ARTICLE" and not r.get("cross_type_match")
        and r["old_node_id"] is not None and r["new_node_id"] is not None
    }
    paired_parents = set(parents.values())

    old_row_by_id = {r["old_node_id"]: r for r in records if r["old_node_id"] is not None}
    new_row_by_id = {r["new_node_id"]: r for r in records if r["new_node_id"] is not None}

    # Quick check: any unmatched node OR paired node with >=3 one-sided diff tokens?
    unmatched_old = [u for u in old_order if old_row_by_id[u]["new_node_id"] is None]
    unmatched_new = [v for v in new_order if new_row_by_id[v]["old_node_id"] is None]
    if not unmatched_old and not unmatched_new:
        return records, [], [], []

    # Exact anchors (in document reading order) for neighborhood & ordering signals and local windows.
    old_anchors: list[tuple[int, tuple[str, str]]] = []
    new_anchors: list[tuple[int, tuple[str, str]]] = []
    anchor_old_set: set[str] = set()
    anchor_new_set: set[str] = set()
    for r in records:
        if r["alignment_stage"] == "EXACT_ANCHOR" and r["old_node_id"] and r["new_node_id"]:
            pair = (r["old_node_id"], r["new_node_id"])
            old_anchors.append((old_idx_map[r["old_node_id"]], pair))
            new_anchors.append((new_idx_map[r["new_node_id"]], pair))
            anchor_old_set.add(r["old_node_id"])
            anchor_new_set.add(r["new_node_id"])
    old_anchors.sort(key=lambda item: item[0])
    new_anchors.sort(key=lambda item: item[0])

    # Unified Stage 3 TF-IDF corpus (M7-3): fit ONCE over ALL nodes of both documents.
    all_ids = [("old", u) for u in old_order] + [("new", v) for v in new_order]
    all_bodies = [
        _node_body(old_nodes[nid] if side == "old" else new_nodes[nid])
        for side, nid in all_ids
    ]
    new_relations: list[dict] = []
    decisions: list[dict] = []
    limitations: list[str] = []
    rel_counter = len(existing_relations or ())
    budget_overflow = False

    def next_rel_id(prefix: str) -> str:
        nonlocal rel_counter
        rel_counter += 1
        return f"rel-{prefix}-{rel_counter:04d}"

    try:
        budget.charge("recovery_work", sum(max(1, len(t)) for t in all_bodies), "STAGE3_RECOVERY")
        all_vecs, word_idf, char_idf = fit_lexical_with_idf(all_bodies)
        split_pt = len(old_order)
        unified_old_vecs = dict(zip(old_order, all_vecs[:split_pt]))
        unified_new_vecs = dict(zip(new_order, all_vecs[split_pt:]))

        unigram_idfs = sorted(val for term, val in word_idf.items() if " " not in term)
        if unigram_idfs:
            mid = len(unigram_idfs) // 2
            median_idf = (
                unigram_idfs[mid]
                if len(unigram_idfs) % 2 == 1
                else (unigram_idfs[mid - 1] + unigram_idfs[mid]) / 2.0
            )
        else:
            median_idf = 0.0

        def proj(text: str):
            budget.charge("recovery_work", max(1, len(text)), "STAGE3_RECOVERY")
            return project_lexical(text, word_idf, char_idf)

        # ── Step 1: Collect ONE_TO_MANY_SPLIT & MANY_TO_ONE_MERGE candidates ──
        restructure_candidates: list[dict] = []
        seen_groups: set[tuple[str, tuple[str, ...], tuple[str, ...]]] = set()

        def eval_split(u: str, r_ids: list[str], paired_base_v: str | None) -> None:
            key = ("ONE_TO_MANY_SPLIT", (u,), tuple(r_ids))
            if key in seen_groups or not (2 <= len(r_ids) <= _MAX_GROUP_K):
                return
            seen_groups.add(key)
            u_body = _node_body(old_nodes[u])
            r_bodies = [_node_body(new_nodes[v]) for v in r_ids]
            # Every fragment must have >= 3 distinctive tokens.
            if any(len(_dist_set(b)) < 3 for b in r_bodies):
                return
            concat_r = " ".join(r_bodies)
            gate_ok, shared_cnt = _passes_discriminative_gate(u_body, concat_r, word_idf, median_idf)
            if not gate_ok:
                return
            s_sub, covs, f_cos, rho_ov, char_spans = _match_fragments_in_combined(u_body, r_bodies, word_idf, budget)
            if rho_ov > 0.10 or any(c < 0.70 for c in covs) or any(fc < 0.50 for fc in f_cos):
                return
            vec_u = unified_old_vecs[u]
            vec_r = proj(concat_r)
            s_body = lexical_similarity(vec_u, vec_r)
            # Asymmetric split rule when paired base (u, v_1) existed.
            if paired_base_v is not None:
                s_base = lexical_similarity(vec_u, unified_new_vecs[paired_base_v])
                if s_body < s_base + 0.02:
                    return
                # Verify every added fragment v_m != v_1 covers >= 0.70 inside u's deleted/unmatched portion.
                base_idx = r_ids.index(paired_base_v)
                base_span = char_spans[base_idx]
                if base_span is not None:
                    unmatched_u_text = (u_body[: base_span[0]] + " " + u_body[base_span[1] :]).strip()
                else:
                    unmatched_u_text = u_body
                d_unmatched = _dist_set(unmatched_u_text)
                for m_idx, v in enumerate(r_ids):
                    if v == paired_base_v:
                        continue
                    dv = _dist_set(r_bodies[m_idx])
                    if len(dv & d_unmatched) / max(1, len(dv)) < 0.70:
                        return
            s_head, s_parent, s_nbr, s_ord = _compute_structural_signals(
                [u], r_ids, old_nodes, new_nodes, old_idx_map, new_idx_map,
                old_anchors, new_anchors, parents, old_art_pos, new_art_pos,
            )
            score = _composite_score(s_body, s_sub, s_head, s_parent, s_nbr, s_ord)
            if score < 0.75:
                return
            restructure_candidates.append({
                "relation_type": "ONE_TO_MANY_SPLIT",
                "left_ids": [u],
                "right_ids": list(r_ids),
                "score": score,
                "covered": shared_cnt,
                "char_spans": char_spans,
            })

        def eval_merge(l_ids: list[str], v: str, paired_base_u: str | None) -> None:
            key = ("MANY_TO_ONE_MERGE", tuple(l_ids), (v,))
            if key in seen_groups or not (2 <= len(l_ids) <= _MAX_GROUP_K):
                return
            seen_groups.add(key)
            v_body = _node_body(new_nodes[v])
            l_bodies = [_node_body(old_nodes[u]) for u in l_ids]
            if any(len(_dist_set(b)) < 3 for b in l_bodies):
                return
            concat_l = " ".join(l_bodies)
            gate_ok, shared_cnt = _passes_discriminative_gate(concat_l, v_body, word_idf, median_idf)
            if not gate_ok:
                return
            s_sub, covs, f_cos, rho_ov, char_spans = _match_fragments_in_combined(v_body, l_bodies, word_idf, budget)
            if rho_ov > 0.10 or any(c < 0.70 for c in covs) or any(fc < 0.50 for fc in f_cos):
                return
            vec_l = proj(concat_l)
            vec_v = unified_new_vecs[v]
            s_body = lexical_similarity(vec_l, vec_v)
            if paired_base_u is not None:
                s_base = lexical_similarity(unified_old_vecs[paired_base_u], vec_v)
                if s_body < s_base + 0.02:
                    return
                base_idx = l_ids.index(paired_base_u)
                base_span = char_spans[base_idx]
                if base_span is not None:
                    unmatched_v_text = (v_body[: base_span[0]] + " " + v_body[base_span[1] :]).strip()
                else:
                    unmatched_v_text = v_body
                d_unmatched = _dist_set(unmatched_v_text)
                for m_idx, u in enumerate(l_ids):
                    if u == paired_base_u:
                        continue
                    du = _dist_set(l_bodies[m_idx])
                    if len(du & d_unmatched) / max(1, len(du)) < 0.70:
                        return
            s_head, s_parent, s_nbr, s_ord = _compute_structural_signals(
                l_ids, [v], old_nodes, new_nodes, old_idx_map, new_idx_map,
                old_anchors, new_anchors, parents, old_art_pos, new_art_pos,
            )
            score = _composite_score(s_body, s_sub, s_head, s_parent, s_nbr, s_ord)
            if score < 0.75:
                return
            restructure_candidates.append({
                "relation_type": "MANY_TO_ONE_MERGE",
                "left_ids": list(l_ids),
                "right_ids": [v],
                "score": score,
                "covered": shared_cnt,
                "char_spans": char_spans,
            })

        # Trigger A: Paired base with >= 3 one-sided deleted (SPLIT) or inserted (MERGE) tokens + adjacent unmatched neighbors.
        unmatched_new_set = set(unmatched_new)
        unmatched_old_set = set(unmatched_old)
        for row in records:
            u, v = row["old_node_id"], row["new_node_id"]
            if u is None or v is None or not row.get("word_changes"):
                continue
            if _count_one_sided_tokens(row["word_changes"], old_nodes[u], "old") >= 3:
                v_pos = new_idx_map[v]
                # Consecutive unmatched ADDED nodes immediately after v (without crossing exact anchor)
                after: list[str] = []
                for pos in range(v_pos + 1, min(len(new_order), v_pos + _MAX_GROUP_K)):
                    cand = new_order[pos]
                    if cand in anchor_new_set or cand not in unmatched_new_set:
                        break
                    after.append(cand)
                    eval_split(u, [v, *after], paired_base_v=v)
                # Consecutive unmatched ADDED nodes immediately before v
                before: list[str] = []
                for pos in range(v_pos - 1, max(-1, v_pos - _MAX_GROUP_K), -1):
                    cand = new_order[pos]
                    if cand in anchor_new_set or cand not in unmatched_new_set:
                        break
                    before.insert(0, cand)
                    eval_split(u, [*before, v], paired_base_v=v)
                # Both before & after combinations up to k=4
                if before and after:
                    for b_take in range(1, len(before) + 1):
                        for a_take in range(1, min(len(after), _MAX_GROUP_K - 1 - b_take) + 1):
                            eval_split(u, [*before[-b_take:], v, *after[:a_take]], paired_base_v=v)

            if _count_one_sided_tokens(row["word_changes"], new_nodes[v], "new") >= 3:
                u_pos = old_idx_map[u]
                after_u: list[str] = []
                for pos in range(u_pos + 1, min(len(old_order), u_pos + _MAX_GROUP_K)):
                    cand = old_order[pos]
                    if cand in anchor_old_set or cand not in unmatched_old_set:
                        break
                    after_u.append(cand)
                    eval_merge([u, *after_u], v, paired_base_u=u)
                before_u: list[str] = []
                for pos in range(u_pos - 1, max(-1, u_pos - _MAX_GROUP_K), -1):
                    cand = old_order[pos]
                    if cand in anchor_old_set or cand not in unmatched_old_set:
                        break
                    before_u.insert(0, cand)
                    eval_merge([*before_u, u], v, paired_base_u=u)
                if before_u and after_u:
                    for b_take in range(1, len(before_u) + 1):
                        for a_take in range(1, min(len(after_u), _MAX_GROUP_K - 1 - b_take) + 1):
                            eval_merge([*before_u[-b_take:], u, *after_u[:a_take]], v, paired_base_u=u)

        # Build local unmatched blocks between nearest exact anchors for Trigger B (unpaired SPLIT/MERGE) & M:N.
        # Filter out container-only header nodes (ARTICLE with children & short header-only text) when building
        # leaf unmatched blocks so sibling unmatched CLAUSEs across articles stay contiguous.
        old_parents_set = {n.get("parent_id") for n in old_nodes.values() if n.get("parent_id")}
        new_parents_set = {n.get("parent_id") for n in new_nodes.values() if n.get("parent_id")}

        def anchor_gaps(order: list[str], anchors_set: set[str], unmatched_set: set[str],
                        nodes_map: dict[str, dict], parents_set: set[str]) -> list[tuple[tuple[str, str] | None, tuple[str, str] | None, list[str]]]:
            blocks: list[tuple[tuple[str, str] | None, tuple[str, str] | None, list[str]]] = []
            cur: list[str] = []
            prev_anc: tuple[str, str] | None = None
            anc_lookup = {pair[0]: pair for _, pair in old_anchors} if order is old_order else {pair[1]: pair for _, pair in new_anchors}
            for nid in order:
                if nid in anchors_set:
                    next_anc = anc_lookup[nid]
                    if cur:
                        blocks.append((prev_anc, next_anc, cur))
                        cur = []
                    prev_anc = next_anc
                elif nid in unmatched_set:
                    node = nodes_map[nid]
                    if nid in parents_set and node["node_type"] == "ARTICLE":
                        continue
                    cur.append(nid)
            if cur:
                blocks.append((prev_anc, None, cur))
            return blocks

        old_gaps = anchor_gaps(old_order, anchor_old_set, unmatched_old_set, old_nodes, old_parents_set)
        new_gaps = anchor_gaps(new_order, anchor_new_set, unmatched_new_set, new_nodes, new_parents_set)
        new_gap_by_bracket: dict[tuple, list[list[str]]] = {}
        for pa, na, blk in new_gaps:
            new_gap_by_bracket.setdefault((pa, na), []).append(blk)

        # Trigger B: Unmatched source u <-> 2..4 consecutive unmatched targets v_1..v_k in corresponding gap.
        for pa, na, o_blk in old_gaps:
            matching_n_blks = new_gap_by_bracket.get((pa, na), [])
            if not matching_n_blks and not old_anchors and not new_anchors:
                matching_n_blks = [blk for _, _, blk in new_gaps]
            for n_blk in matching_n_blks:
                o_slice = o_blk[:_MAX_UNMATCHED_WINDOW]
                n_slice = n_blk[:_MAX_UNMATCHED_WINDOW]
                for u in o_slice:
                    for start in range(len(n_slice)):
                        for k in range(2, min(_MAX_GROUP_K, len(n_slice) - start) + 1):
                            eval_split(u, n_slice[start : start + k], paired_base_v=None)
                for v in n_slice:
                    for start in range(len(o_slice)):
                        for k in range(2, min(_MAX_GROUP_K, len(o_slice) - start) + 1):
                            eval_merge(o_slice[start : start + k], v, paired_base_u=None)

        # Residual local MANY_TO_MANY_RESTRUCTURE (2 <= |L| <= 4, 2 <= |R| <= 4)
        for pa, na, o_blk in old_gaps:
            matching_n_blks = new_gap_by_bracket.get((pa, na), [])
            if not matching_n_blks and not old_anchors and not new_anchors:
                matching_n_blks = [blk for _, _, blk in new_gaps]
            for n_blk in matching_n_blks:
                if len(o_blk) < 2 or len(n_blk) < 2:
                    continue
                o_slice = o_blk[:_MAX_UNMATCHED_WINDOW]
                n_slice = n_blk[:_MAX_UNMATCHED_WINDOW]
                for os_i in range(len(o_slice)):
                    for ol in range(2, min(_MAX_GROUP_K, len(o_slice) - os_i) + 1):
                        l_ids = o_slice[os_i : os_i + ol]
                        l_bodies = [_node_body(old_nodes[u]) for u in l_ids]
                        if any(len(_dist_set(b)) < 3 for b in l_bodies):
                            continue
                        concat_l = " ".join(l_bodies)
                        for ns_i in range(len(n_slice)):
                            for nl in range(2, min(_MAX_GROUP_K, len(n_slice) - ns_i) + 1):
                                r_ids = n_slice[ns_i : ns_i + nl]
                                key = ("MANY_TO_MANY_RESTRUCTURE", tuple(l_ids), tuple(r_ids))
                                if key in seen_groups:
                                    continue
                                seen_groups.add(key)
                                r_bodies = [_node_body(new_nodes[v]) for v in r_ids]
                                if any(len(_dist_set(b)) < 3 for b in r_bodies):
                                    continue
                                concat_r = " ".join(r_bodies)
                                gate_ok, shared_cnt = _passes_discriminative_gate(concat_l, concat_r, word_idf, median_idf)
                                if not gate_ok:
                                    continue
                                s_sub_lr, cov_r, cos_r, ov_r = _match_m2m_fragments_in_combined(concat_l, r_bodies, word_idf, budget)
                                if ov_r > 0.10 or any(c < 0.70 for c in cov_r) or any(fc < 0.50 for fc in cos_r):
                                    continue
                                s_sub_rl, cov_l, cos_l, ov_l = _match_m2m_fragments_in_combined(concat_r, l_bodies, word_idf, budget)
                                if ov_l > 0.10 or any(c < 0.70 for c in cov_l) or any(fc < 0.50 for fc in cos_l):
                                    continue
                                s_sub = min(s_sub_lr, s_sub_rl)
                                s_body = lexical_similarity(proj(concat_l), proj(concat_r))
                                s_head, s_parent, s_nbr, s_ord = _compute_structural_signals(
                                    l_ids, r_ids, old_nodes, new_nodes, old_idx_map, new_idx_map,
                                    old_anchors, new_anchors, parents, old_art_pos, new_art_pos,
                                )
                                score = _composite_score(s_body, s_sub, s_head, s_parent, s_nbr, s_ord)
                                if score < 0.80:
                                    continue
                                restructure_candidates.append({
                                    "relation_type": "MANY_TO_MANY_RESTRUCTURE",
                                    "left_ids": list(l_ids),
                                    "right_ids": list(r_ids),
                                    "score": score,
                                    "covered": shared_cnt,
                                    "char_spans": None,
                                })

        # Deterministic Set Packing for restructuring relations (SDM-1 span-claim exclusivity!)
        # Prefer higher S(L, R), more distinctive covered tokens, then deterministic tie-breakers.
        restructure_candidates.sort(
            key=lambda c: (
                -round(c["score"] * 10**9),
                -c["covered"],
                c["relation_type"],
                tuple(sorted(c["left_ids"])),
                tuple(sorted(c["right_ids"])),
            )
        )
        claimed_restructure: set[tuple[str, str]] = set()
        for r in records:
            for td in r.get("table_diffs", ()):
                if td.get("new_node_id") is not None:
                    if r.get("old_node_id") is not None:
                        claimed_restructure.add(("old", r["old_node_id"]))
                    claimed_restructure.add(("new", td["new_node_id"]))
        accepted_restructures: list[dict] = []
        for cand in restructure_candidates:
            members_keys = {("old", u) for u in cand["left_ids"]} | {("new", v) for v in cand["right_ids"]}
            if members_keys & claimed_restructure:
                continue
            claimed_restructure |= members_keys
            accepted_restructures.append(cand)

        # Materialize accepted restructuring relations with strict Rule 5 + I-M7-1 enforcement!
        for cand in accepted_restructures:
            rt = cand["relation_type"]
            l_ids = cand["left_ids"]
            r_ids = cand["right_ids"]
            rel_id = next_rel_id("split" if rt == "ONE_TO_MANY_SPLIT" else ("merge" if rt == "MANY_TO_ONE_MERGE" else "restruct"))
            marker = "SPLIT" if rt == "ONE_TO_MANY_SPLIT" else ("MERGED" if rt == "MANY_TO_ONE_MERGE" else "RESTRUCTURED")

            members: list[dict] = []
            evidence: list[dict] = []
            if rt == "ONE_TO_MANY_SPLIT":
                u = l_ids[0]
                u_node = old_nodes[u]
                u_off = u_node["body_offset"] if u_node["own_text"][u_node["body_offset"] :].strip() else 0
                members.append({"side": "old", "node_id": u, "role": "SOURCE", "span": None, "label_change": None})
                for idx_r, v in enumerate(r_ids):
                    v_node = new_nodes[v]
                    # Target PART label_change carried on added split parts (M7 §3 / dev_split LABEL 1/1)
                    lc = _member_label_change(v_node, "ADDED") if new_row_by_id[v]["old_node_id"] is None else None
                    members.append({"side": "new", "node_id": v, "role": "PART", "span": None, "label_change": lc})
                    cspan = cand["char_spans"][idx_r]
                    v_off = v_node["body_offset"] if v_node["own_text"][v_node["body_offset"] :].strip() else 0
                    v_end = len(v_node["own_text"])
                    if cspan is not None and cspan[0] < cspan[1] and v_off < v_end:
                        s_u = min(u_off + cspan[0], len(u_node["own_text"]) - 1)
                        e_u = min(u_off + cspan[1], len(u_node["own_text"]))
                        if s_u < e_u:
                            i_src = len(evidence)
                            i_dst = i_src + 1
                            evidence.append({
                                "side": "old", "node_id": u,
                                "span": {"start": s_u, "end": e_u},
                                "cell_ref": None, "kind": "SPLIT_SOURCE", "paired_with_index": i_dst,
                            })
                            evidence.append({
                                "side": "new", "node_id": v,
                                "span": {"start": v_off, "end": v_end},
                                "cell_ref": None, "kind": "SPLIT_PART", "paired_with_index": i_src,
                            })
                    if lc and lc.get("new_span"):
                        evidence.append({
                            "side": "new", "node_id": v,
                            "span": dict(lc["new_span"]),
                            "cell_ref": None, "kind": "LABEL", "paired_with_index": None,
                        })
            elif rt == "MANY_TO_ONE_MERGE":
                v = r_ids[0]
                v_node = new_nodes[v]
                v_off = v_node["body_offset"] if v_node["own_text"][v_node["body_offset"] :].strip() else 0
                for idx_l, u in enumerate(l_ids):
                    u_node = old_nodes[u]
                    lc = _member_label_change(u_node, "DELETED") if old_row_by_id[u]["new_node_id"] is None else None
                    members.append({"side": "old", "node_id": u, "role": "PART", "span": None, "label_change": lc})
                    cspan = cand["char_spans"][idx_l]
                    u_off = u_node["body_offset"] if u_node["own_text"][u_node["body_offset"] :].strip() else 0
                    u_end = len(u_node["own_text"])
                    if cspan is not None and cspan[0] < cspan[1] and u_off < u_end:
                        s_v = min(v_off + cspan[0], len(v_node["own_text"]) - 1)
                        e_v = min(v_off + cspan[1], len(v_node["own_text"]))
                        if s_v < e_v:
                            i_src = len(evidence)
                            i_dst = i_src + 1
                            evidence.append({
                                "side": "old", "node_id": u,
                                "span": {"start": u_off, "end": u_end},
                                "cell_ref": None, "kind": "MERGE_PART", "paired_with_index": i_dst,
                            })
                            evidence.append({
                                "side": "new", "node_id": v,
                                "span": {"start": s_v, "end": e_v},
                                "cell_ref": None, "kind": "MERGE_TARGET", "paired_with_index": i_src,
                            })
                    if lc and lc.get("old_span"):
                        evidence.append({
                            "side": "old", "node_id": u,
                            "span": dict(lc["old_span"]),
                            "cell_ref": None, "kind": "LABEL", "paired_with_index": None,
                        })
                members.append({"side": "new", "node_id": v, "role": "TARGET", "span": None, "label_change": None})
            else:
                # MANY_TO_MANY_RESTRUCTURE
                for u in l_ids:
                    u_node = old_nodes[u]
                    lc = _member_label_change(u_node, "DELETED") if old_row_by_id[u]["new_node_id"] is None else None
                    members.append({"side": "old", "node_id": u, "role": "PART", "span": None, "label_change": lc})
                    if u_node["own_text"]:
                        evidence.append({
                            "side": "old", "node_id": u,
                            "span": {"start": 0, "end": len(u_node["own_text"])},
                            "cell_ref": None, "kind": "RESTRUCTURE_PART", "paired_with_index": None,
                        })
                for v in r_ids:
                    v_node = new_nodes[v]
                    lc = _member_label_change(v_node, "ADDED") if new_row_by_id[v]["old_node_id"] is None else None
                    members.append({"side": "new", "node_id": v, "role": "PART", "span": None, "label_change": lc})
                    if v_node["own_text"]:
                        evidence.append({
                            "side": "new", "node_id": v,
                            "span": {"start": 0, "end": len(v_node["own_text"])},
                            "cell_ref": None, "kind": "RESTRUCTURE_PART", "paired_with_index": None,
                        })

            # Collect unique owning rows of all members
            owning_rows: list[dict] = []
            seen_row_objs: set[int] = set()
            for u in l_ids:
                r = old_row_by_id[u]
                if id(r) not in seen_row_objs:
                    seen_row_objs.add(id(r))
                    owning_rows.append(r)
            for v in r_ids:
                r = new_row_by_id[v]
                if id(r) not in seen_row_objs:
                    seen_row_objs.add(id(r))
                    owning_rows.append(r)

            if rt in ("ONE_TO_MANY_SPLIT", "MANY_TO_ONE_MERGE"):
                passes_r5, matched_eids, opcodes, c_old, c_new, o_map, n_map = _check_strict_verbatim_split_rule5(
                    l_ids, r_ids, old_nodes, new_nodes, old_row_by_id, new_row_by_id, budget,
                )
                if passes_r5:
                    # Strict Rule 5 (R4-M7-1 + I-M7-1): ALL step 5 conditions hold!
                    rel_prio = "MEDIUM"
                    rel_warnings = ["SPLIT_RESTRUCTURE_REVIEW"]
                    rel_reasons = ["SPLIT_RESTRUCTURE_REVIEW"]
                    rel_basis = "VERBATIM_POSITIONAL_SPLIT_MATCH"
                    for r in owning_rows:
                        _append_restructure_marker(r, marker, rel_id)
                        _recompute_member_row_for_verbatim_rule5(r, matched_eids)
                else:
                    # MANDATORY CONDITION I-M7-1: NEVER downgrade member rows; keep full entity_deltas, priority, warnings!
                    p_base = _compute_production_unpaired_p_base(
                        l_ids, r_ids, old_nodes, new_nodes, old_row_by_id, new_row_by_id, budget,
                    )
                    p_sem = _compute_net_p_sem(
                        l_ids, r_ids, old_nodes, new_nodes, old_row_by_id, new_row_by_id,
                        c_old, c_new, opcodes, o_map, n_map, budget,
                    )
                    rel_prio = max_priority(p_sem, p_base, "HIGH")
                    rel_warnings = ["SPLIT_RESTRUCTURE_REVIEW"]
                    rel_reasons = ["SPLIT_RESTRUCTURE_REVIEW"]
                    if rel_prio == "CRITICAL":
                        rel_warnings.append("CRITICAL_PRIORITY_CHANGE")
                        rel_reasons.append("CRITICAL_PRIORITY_CHANGE")
                    rel_basis = None
                    for r in owning_rows:
                        _append_restructure_marker(r, marker, rel_id)
                        r["warnings"] = sorted(set(r["warnings"]) | {"SPLIT_RESTRUCTURE_REVIEW"})
                        r["review_reasons"] = sorted(set(r["review_reasons"]) | {"SPLIT_RESTRUCTURE_REVIEW"})
                        r["needs_review"] = True
            else:
                # MANY_TO_MANY_RESTRUCTURE: ALWAYS max(P_sem, P_base), COMPLEX_RESTRUCTURING, needs_review=True
                c_old, o_map = _concat_with_offsets(l_ids, old_nodes)
                c_new, n_map = _concat_with_offsets(r_ids, new_nodes)
                opcodes = diff_words(c_old, c_new)
                p_base = _compute_production_unpaired_p_base(
                    l_ids, r_ids, old_nodes, new_nodes, old_row_by_id, new_row_by_id, budget,
                )
                p_sem = _compute_net_p_sem(
                    l_ids, r_ids, old_nodes, new_nodes, old_row_by_id, new_row_by_id,
                    c_old, c_new, opcodes, o_map, n_map, budget,
                )
                rel_prio = max_priority(p_sem, p_base, "HIGH")
                rel_warnings = ["COMPLEX_RESTRUCTURING"]
                rel_reasons = ["COMPLEX_RESTRUCTURING"]
                if rel_prio == "CRITICAL":
                    rel_warnings.append("CRITICAL_PRIORITY_CHANGE")
                    rel_reasons.append("CRITICAL_PRIORITY_CHANGE")
                rel_basis = None
                for r in owning_rows:
                    _append_restructure_marker(r, marker, rel_id)
                    r["warnings"] = sorted(set(r["warnings"]) | {"COMPLEX_RESTRUCTURING"})
                    r["review_reasons"] = sorted(set(r["review_reasons"]) | {"COMPLEX_RESTRUCTURING"})
                    r["needs_review"] = True

            new_relations.append({
                "relation_id": rel_id,
                "relation_type": rt,
                "members": members,
                "evidence": evidence,
                "confidence": round(min(1.0, max(0.0, cand["score"])), 6),
                "warnings": sorted(set(rel_warnings)),
                "needs_review": True,
                "review_priority": rel_prio,
                "review_reasons": sorted(set(rel_reasons)),
                "evidence_basis": rel_basis,
            })
            decisions.append({
                "scope": f"stage3:{rel_id}",
                "route_class": "HEURISTIC_ROUTE",
                "stage1_strategy": "STRUCTURED_DIFF",
                "stage2_actions": ["RECOVERY"],
                "reason": f"{rt} recovered with composite score {cand['score']:.4f}",
                "old_node_ids": list(l_ids),
                "new_node_ids": list(r_ids),
            })

        # ── Step 2: ONE_TO_ONE & CROSS_TYPE_MATCH on remaining unclaimed unmatched nodes ──
        rem_old = [
            u for u in unmatched_old
            if ("old", u) not in claimed_restructure and len(_node_body(old_nodes[u]).strip()) >= _ONE_TO_ONE_MIN_LEN
        ]
        rem_new = [
            v for v in unmatched_new
            if ("new", v) not in claimed_restructure and len(_node_body(new_nodes[v]).strip()) >= _ONE_TO_ONE_MIN_LEN
        ]
        if rem_old and rem_new:
            cand_pairs = prune_candidate_pairs(
                rem_old, rem_new, unified_old_vecs, unified_new_vecs, 0.35, budget, "STAGE3_RECOVERY",
            )
            scored_1to1: list[tuple[float, int, str, str, float]] = []
            u_scores: dict[str, list[float]] = {}
            v_scores: dict[str, list[float]] = {}
            for u, v in cand_pairs:
                u_body = _node_body(old_nodes[u])
                v_body = _node_body(new_nodes[v])
                budget.charge("recovery_work", max(1, len(u_body) + len(v_body)), "STAGE3_RECOVERY")
                s_body = lexical_similarity(unified_old_vecs[u], unified_new_vecs[v])
                if s_body < 0.40:
                    continue
                gate_ok, shared_cnt = _passes_discriminative_gate(u_body, v_body, word_idf, median_idf)
                if not gate_ok:
                    continue
                if _dist_cosine_texts(u_body, v_body, word_idf) < 0.40:
                    continue
                if _common_run_residue_conflict(u_body, v_body, word_idf):
                    continue
                du, dv = _dist_set(u_body), _dist_set(v_body)
                s_sub = len(du & dv) / max(1, min(len(du), len(dv)))
                s_head, s_parent, s_nbr, s_ord = _compute_structural_signals(
                    [u], [v], old_nodes, new_nodes, old_idx_map, new_idx_map,
                    old_anchors, new_anchors, parents, old_art_pos, new_art_pos,
                )
                score = _composite_score(s_body, s_sub, s_head, s_parent, s_nbr, s_ord)
                u_scores.setdefault(u, []).append(score)
                v_scores.setdefault(v, []).append(score)
                if score >= 0.60:
                    scored_1to1.append((score, shared_cnt, u, v, s_body))

            # Check margin >= 0.08 over 2nd-best candidate on BOTH sides.
            qualifying_1to1 = []
            for score, shared_cnt, u, v, s_body in scored_1to1:
                us = sorted(u_scores[u], reverse=True)
                vs = sorted(v_scores[v], reverse=True)
                u_runner = us[1] if len(us) > 1 else 0.0
                v_runner = vs[1] if len(vs) > 1 else 0.0
                if score - u_runner >= 0.08 and score - v_runner >= 0.08:
                    qualifying_1to1.append((score, shared_cnt, u, v, s_body))

            qualifying_1to1.sort(key=lambda item: (-round(item[0] * 10**9), -item[1], item[2], item[3]))
            used_u_1to1: set[str] = set()
            used_v_1to1: set[str] = set()
            paired_articles_added = False
            removed_row_ids: set[int] = set()

            for score, _, u, v, s_body in qualifying_1to1:
                if u in used_u_1to1 or v in used_v_1to1:
                    continue
                used_u_1to1.add(u)
                used_v_1to1.add(v)
                old_node = old_nodes[u]
                new_node = new_nodes[v]
                old_row_prev = old_row_by_id[u]
                new_row_prev = new_row_by_id[v]
                cross_type = old_node["node_type"] != new_node["node_type"]

                pstat = None
                pchanged = None
                if not cross_type and old_node["node_type"] == "CLAUSE":
                    if parents.get(old_node["parent_id"]) == new_node["parent_id"]:
                        pstat, pchanged = "SAME", False
                    elif old_node["parent_id"] in parents or new_node["parent_id"] in paired_parents:
                        pstat, pchanged = "CHANGED", True
                    else:
                        pstat, pchanged = "UNKNOWN", None

                # Reuse old_row_prev slot in-place and mark new_row_prev for removal.
                merged_row = {
                    "old_node_id": u,
                    "new_node_id": v,
                    "node_type": old_node["node_type"],
                    "alignment_stage": "STAGE3_RECOVERY",
                    "category": "MODIFIED",
                    "parent_status": pstat,
                    "parent_changed": pchanged,
                    "similarity_score": round(min(1.0, max(0.0, s_body)), 6),
                    "alignment_confidence": round(min(1.0, max(0.0, score)), 6),
                    "second_best_gap": round(
                        max(0.0, score - max(
                            (sorted(u_scores[u], reverse=True)[1] if len(u_scores[u]) > 1 else 0.0),
                            (sorted(v_scores[v], reverse=True)[1] if len(v_scores[v]) > 1 else 0.0),
                        )),
                        6,
                    ),
                    "alternative_candidates": [],
                    "warnings": [],
                    "needs_review": True,
                    "word_changes": [],
                    "relation_ids": [],
                    "cross_type_match": cross_type,
                    "new_node_type": new_node["node_type"] if cross_type else None,
                }
                _recompute_pair_semantics_for_recovery(
                    merged_row, old_node, new_node, old_row_prev, new_row_prev, old_nodes, new_nodes, budget,
                )

                if cross_type:
                    rel_id = next_rel_id("xtype")
                    merged_row["relation_ids"] = [rel_id]
                    ev_list = []
                    if old_node["own_text"] and new_node["own_text"]:
                        ev_list = [
                            {
                                "side": "old", "node_id": u,
                                "span": {"start": 0, "end": len(old_node["own_text"])},
                                "cell_ref": None, "kind": "MOVE_SOURCE", "paired_with_index": 1,
                            },
                            {
                                "side": "new", "node_id": v,
                                "span": {"start": 0, "end": len(new_node["own_text"])},
                                "cell_ref": None, "kind": "MOVE_TARGET", "paired_with_index": 0,
                            },
                        ]
                    rel_warnings = ["CROSS_TYPE_ALIGNMENT", "AMBIGUOUS_CLAUSE_ALIGNMENT"]
                    rel_reasons = ["CROSS_TYPE_ALIGNMENT", "AMBIGUOUS_CLAUSE_ALIGNMENT"]
                    if merged_row["review_priority"] == "CRITICAL":
                        rel_warnings.append("CRITICAL_PRIORITY_CHANGE")
                        rel_reasons.append("CRITICAL_PRIORITY_CHANGE")
                    new_relations.append({
                        "relation_id": rel_id,
                        "relation_type": "CROSS_TYPE_MATCH",
                        "members": [
                            {"side": "old", "node_id": u, "role": "PRIMARY", "span": None, "label_change": None},
                            {"side": "new", "node_id": v, "role": "PRIMARY", "span": None, "label_change": None},
                        ],
                        "evidence": ev_list,
                        "confidence": merged_row["alignment_confidence"],
                        "warnings": sorted(set(rel_warnings)),
                        "needs_review": True,
                        "review_priority": merged_row["review_priority"],
                        "review_reasons": sorted(set(rel_reasons)),
                        "evidence_basis": None,
                    })
                elif old_node["node_type"] == "ARTICLE":
                    parents[u] = v
                    paired_parents.add(v)
                    paired_articles_added = True

                # Preserve any non-restructuring relation_ids (e.g. PARAGRAPH_MOVE) if ever attached
                old_rids = set(old_row_prev.get("relation_ids", [])) | set(new_row_prev.get("relation_ids", []))
                if old_rids:
                    merged_row["relation_ids"] = sorted(set(merged_row["relation_ids"]) | old_rids)

                idx_old_row = records.index(old_row_prev)
                records[idx_old_row] = merged_row
                removed_row_ids.add(id(new_row_prev))
                decisions.append({
                    "scope": f"stage3:{'xtype' if cross_type else '1to1'}:{u}->{v}",
                    "route_class": "HEURISTIC_ROUTE",
                    "stage1_strategy": "STRUCTURED_DIFF",
                    "stage2_actions": ["RECOVERY"],
                    "reason": f"{'CROSS_TYPE_MATCH' if cross_type else 'ONE_TO_ONE'} recovered with S={score:.4f}",
                    "old_node_ids": [u],
                    "new_node_ids": [v],
                })

            if removed_row_ids:
                records = [r for r in records if id(r) not in removed_row_ids]

            # If a same-type ARTICLE pair was recovered, refresh CLAUSE parent_status consistency!
            if paired_articles_added:
                for row in records:
                    if (
                        row["node_type"] == "CLAUSE"
                        and not row.get("cross_type_match")
                        and row["old_node_id"] is not None
                        and row["new_node_id"] is not None
                    ):
                        on = old_nodes[row["old_node_id"]]
                        nn = new_nodes[row["new_node_id"]]
                        if parents.get(on["parent_id"]) == nn["parent_id"]:
                            ns, nc = "SAME", False
                        elif on["parent_id"] in parents or nn["parent_id"] in paired_parents:
                            ns, nc = "CHANGED", True
                        else:
                            ns, nc = "UNKNOWN", None
                        if ns != row["parent_status"]:
                            row["parent_status"] = ns
                            row["parent_changed"] = nc
                            wset = set(row["warnings"])
                            ctset = set(row.get("change_types", []))
                            if ns == "CHANGED":
                                wset.add("CROSS_ARTICLE_CLAUSE_MOVE")
                                wset.discard("PARENT_ALIGNMENT_UNKNOWN")
                                ctset.add("PARENT_CHANGED")
                                if row["category"] not in ("MOVED", "MOVED_AND_MODIFIED"):
                                    row["category"] = "MOVED_AND_MODIFIED" if row["word_changes"] else "MOVED"
                                    ctset.add("MOVED")
                            elif ns == "SAME":
                                wset.discard("PARENT_ALIGNMENT_UNKNOWN")
                                wset.discard("CROSS_ARTICLE_CLAUSE_MOVE")
                                ctset.discard("PARENT_CHANGED")
                            row["warnings"] = sorted(wset)
                            row["change_types"] = sorted(ctset)
                            row["needs_review"] = bool(row["warnings"])

    except AlignmentBudgetError:
        budget_overflow = True
        limitations.append("RECOVERY_BUDGET_EXCEEDED")
        decisions.append({
            "scope": "stage3:recovery_budget",
            "route_class": "BUDGET_LIMITED",
            "stage1_strategy": "STRUCTURED_DIFF",
            "stage2_actions": ["UNRESOLVED_FALLBACK"],
            "reason": f"Stage 3 relationship recovery stopped at max_recovery_work={budget.max_recovery_work}",
            "old_node_ids": [],
            "new_node_ids": [],
        })
        # Mark unrecovered unmatched rows so result.warnings satisfies alignment.py consistency check.
        marked_any = False
        for row in records:
            if row["category"] in ("ADDED", "DELETED"):
                row["warnings"] = sorted(set(row["warnings"]) | {"RECOVERY_BUDGET_EXCEEDED"})
                row["review_reasons"] = sorted(set(row["review_reasons"]) | {"RECOVERY_BUDGET_EXCEEDED"})
                row["needs_review"] = True
                marked_any = True
        if not marked_any and records:
            records[0]["warnings"] = sorted(set(records[0]["warnings"]) | {"RECOVERY_BUDGET_EXCEEDED"})
            records[0]["review_reasons"] = sorted(set(records[0]["review_reasons"]) | {"RECOVERY_BUDGET_EXCEEDED"})
            records[0]["needs_review"] = True

    return records, new_relations, decisions, limitations
