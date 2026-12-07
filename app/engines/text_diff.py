"""Fallback-safe anchor-guided word diff (M9 F-16 + F-09 raw-span NFC)."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter, defaultdict
from collections.abc import Iterator
from difflib import SequenceMatcher
import math
import re
import unicodedata

from app.parsers.sentence_splitter import segment_sentences

TEXT_MOVED_ELSEWHERE = "TEXT_MOVED_ELSEWHERE"

# High-frequency Vietnamese function words excluded from non_stop_max_freq (M9-2).
_DIFF_STOPWORDS = frozenset({
    "của", "và", "các", "theo", "trong", "tại", "với", "cho", "về", "là", "có",
    "này", "đó", "được", "phải", "sẽ", "nếu", "khi", "hoặc", "hay", "từ", "đến",
    "trên", "dưới", "để", "do", "bởi", "một", "những", "bên", "hợp", "đồng",
    "quy", "định", "điều", "khoản", "ngày", "tháng", "năm", "không", "như", "sau",
})

_DEFAULT_MAX_GAP_STEPS = 500_000
_DEFAULT_MAX_TOTAL_STEPS = 2_000_000
_SEQ_MATCHER_MAX_PRODUCT = 20_000
_SEQ_MATCHER_MAX_NON_STOP_FREQ = 32
_SEQ_MATCHER_MAX_ANY_FREQ = 64
_PATIENCE_MAX_DEPTH = 4


def tokenize_with_spans(text: str) -> list[dict]:
    result = []
    for match in re.finditer(r"\S+", text):
        result.append({
            "text": match.group(),
            "start": match.start(),
            "end": match.end(),
        })
    return result


def _patience_anchors(a: list[str], a0: int, a1: int, b: list[str], b0: int, b1: int) -> list[tuple[int, int]]:
    """Find LIS of tokens occurring exactly once in a[a0:a1] and exactly once in b[b0:b1]."""
    cnt_a: dict[str, int] = {}
    pos_a: dict[str, int] = {}
    for i in range(a0, a1):
        tok = a[i]
        cnt_a[tok] = cnt_a.get(tok, 0) + 1
        pos_a[tok] = i
    cnt_b: dict[str, int] = {}
    pos_b: dict[str, int] = {}
    for j in range(b0, b1):
        tok = b[j]
        cnt_b[tok] = cnt_b.get(tok, 0) + 1
        pos_b[tok] = j

    pairs: list[tuple[int, int]] = []
    for i in range(a0, a1):
        tok = a[i]
        if cnt_a[tok] == 1 and cnt_b.get(tok) == 1:
            pairs.append((i, pos_b[tok]))
    if not pairs:
        return []

    # Standard O(A log A) Patience LIS on j values.
    tails: list[int] = []
    tail_indices: list[int] = []
    prev: list[int] = [-1] * len(pairs)
    for idx, (_, j) in enumerate(pairs):
        k = bisect_left(tails, j)
        if k == len(tails):
            tails.append(j)
            tail_indices.append(idx)
        else:
            tails[k] = j
            tail_indices[k] = idx
        if k > 0:
            prev[idx] = tail_indices[k - 1]

    lis: list[tuple[int, int]] = []
    cur = tail_indices[-1]
    while cur >= 0:
        lis.append(pairs[cur])
        cur = prev[cur]
    lis.reverse()
    return lis


def _myers_ses_opcodes(
    a: list[str],
    a0: int,
    a1: int,
    b: list[str],
    b0: int,
    b1: int,
    step_limit: int,
) -> tuple[list[tuple[str, int, int, int, int]] | None, int]:
    """Step-capped exact Myers shortest edit script returning coalesced opcodes or None on cap."""
    n = a1 - a0
    m = b1 - b0
    if n == 0 and m == 0:
        return [], 0
    if n == 0:
        return [("insert", a0, a0, b0, b1)], m
    if m == 0:
        return [("delete", a0, a1, b0, b0)], n
    if step_limit <= 0:
        return None, 0

    max_d = n + m
    v: dict[int, int] = {1: 0}
    trace: list[dict[int, int]] = []
    steps = 0
    found_d = -1

    for d in range(max_d + 1):
        trace.append(dict(v))
        for k in range(-d, d + 1, 2):
            steps += 1
            if steps > step_limit:
                return None, steps
            if k == -d or (k != d and v.get(k - 1, -1) < v.get(k + 1, -1)):
                x = v.get(k + 1, 0)
            else:
                x = v.get(k - 1, 0) + 1
            y = x - k
            while x < n and y < m and a[a0 + x] == b[b0 + y]:
                x += 1
                y += 1
            v[k] = x
            if x >= n and y >= m:
                found_d = d
                break
        if found_d >= 0:
            break

    if found_d < 0:
        return None, steps

    # Backtrack edit actions in reverse order: ('D', x_idx) or ('I', y_idx)
    edits: list[tuple[str, int, int]] = []
    x, y = n, m
    for d in range(found_d, 0, -1):
        prev_v = trace[d]
        k = x - y
        if k == -d or (k != d and prev_v.get(k - 1, -1) < prev_v.get(k + 1, -1)):
            prev_k = k + 1
        else:
            prev_k = k - 1
        prev_x = prev_v[prev_k]
        prev_y = prev_x - prev_k
        if prev_k == k - 1:
            # Deletion at prev_x
            edits.append(("D", prev_x, prev_y))
        else:
            # Insertion at prev_y
            edits.append(("I", prev_x, prev_y))
        x, y = prev_x, prev_y
    edits.reverse()

    # Coalesce consecutive deletions & insertions into SequenceMatcher-compatible opcodes.
    opcodes: list[tuple[str, int, int, int, int]] = []
    idx = 0
    num_edits = len(edits)
    while idx < num_edits:
        cur_x = edits[idx][1]
        cur_y = edits[idx][2]
        del_start = cur_x
        ins_start = cur_y
        del_end = cur_x
        ins_end = cur_y
        while idx < num_edits:
            kind, ex, ey = edits[idx]
            if kind == "D" and ex == del_end and ey == ins_end:
                del_end += 1
                idx += 1
            elif kind == "I" and ex == del_end and ey == ins_end:
                ins_end += 1
                idx += 1
            else:
                break
        if del_end > del_start and ins_end > ins_start:
            opcodes.append(("replace", a0 + del_start, a0 + del_end, b0 + ins_start, b0 + ins_end))
        elif del_end > del_start:
            opcodes.append(("delete", a0 + del_start, a0 + del_end, b0 + ins_start, b0 + ins_start))
        elif ins_end > ins_start:
            opcodes.append(("insert", a0 + del_start, a0 + del_start, b0 + ins_start, b0 + ins_end))
    return opcodes, steps


def _is_benign_seq_gap(a: list[str], a0: int, a1: int, b: list[str], b0: int, b1: int, cap: int) -> bool:
    la = a1 - a0
    lb = b1 - b0
    if la <= 0 or lb <= 0:
        return False
    prod = la * lb
    if prod > min(_SEQ_MATCHER_MAX_PRODUCT, cap):
        return False
    fa = Counter(a[a0:a1])
    fb = Counter(b[b0:b1])
    max_any = max(max(fa.values()), max(fb.values()))
    if max_any > _SEQ_MATCHER_MAX_ANY_FREQ:
        return False
    non_stop = max(
        (c for w, c in fa.items() if w.lower() not in _DIFF_STOPWORDS),
        default=0,
    )
    non_stop = max(
        non_stop,
        max((c for w, c in fb.items() if w.lower() not in _DIFF_STOPWORDS), default=0),
    )
    return non_stop <= _SEQ_MATCHER_MAX_NON_STOP_FREQ


def _diff_gap_recursive(
    a: list[str],
    a0: int,
    a1: int,
    b: list[str],
    b0: int,
    b1: int,
    depth: int,
    max_gap_steps: int,
    state: dict,
    out_ops: list[tuple[str, int, int, int, int]],
) -> None:
    # Benign short inputs match baseline SequenceMatcher directly so greedy prefix/suffix
    # trimming never shifts repeated-phrase deletions (e.g. "Bên A và Bên A và Bên B").
    if depth == 0:
        remaining_total = max(0, state["max_total_steps"] - state["steps"])
        cap0 = min(max_gap_steps, remaining_total)
        if _is_benign_seq_gap(a, a0, a1, b, b0, b1, cap0):
            matcher = SequenceMatcher(a=a[a0:a1], b=b[b0:b1], autojunk=False)
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                if tag != "equal":
                    out_ops.append((tag, a0 + i1, a0 + i2, b0 + j1, b0 + j2))
            state["steps"] += max(1, (a1 - a0) * (b1 - b0))
            return

    # Step 1: O(min) common prefix & suffix trim
    while a0 < a1 and b0 < b1 and a[a0] == b[b0]:
        a0 += 1
        b0 += 1
    while a0 < a1 and b0 < b1 and a[a1 - 1] == b[b1 - 1]:
        a1 -= 1
        b1 -= 1

    la = a1 - a0
    lb = b1 - b0
    if la == 0 and lb == 0:
        return
    if la == 0:
        out_ops.append(("insert", a0, a0, b0, b1))
        state["steps"] += lb
        return
    if lb == 0:
        out_ops.append(("delete", a0, a1, b0, b0))
        state["steps"] += la
        return

    # Step 2: Recursive Patience unique-token anchor splitting (depth <= 4)
    if depth < _PATIENCE_MAX_DEPTH and max_gap_steps > 1 and (la > 4 or lb > 4):
        anchors = _patience_anchors(a, a0, a1, b, b0, b1)
        if anchors:
            cur_a, cur_b = a0, b0
            for ai, bj in anchors:
                if ai > cur_a or bj > cur_b:
                    _diff_gap_recursive(a, cur_a, ai, b, cur_b, bj, depth + 1, max_gap_steps, state, out_ops)
                cur_a = ai + 1
                cur_b = bj + 1
            if cur_a < a1 or cur_b < b1:
                _diff_gap_recursive(a, cur_a, a1, b, cur_b, b1, depth + 1, max_gap_steps, state, out_ops)
            return

    # Step 3: Calibrated local gap diff (SequenceMatcher on benign gaps, else step-capped Myers SES)
    prod = la * lb
    remaining_total = max(0, state["max_total_steps"] - state["steps"])
    cap = min(max_gap_steps, remaining_total)
    if _is_benign_seq_gap(a, a0, a1, b, b0, b1, cap):
        matcher = SequenceMatcher(a=a[a0:a1], b=b[b0:b1], autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag != "equal":
                out_ops.append((tag, a0 + i1, a0 + i2, b0 + j1, b0 + j2))
        state["steps"] += max(1, prod)
        return

    myers_ops, used_steps = _myers_ses_opcodes(a, a0, a1, b, b0, b1, cap)
    state["steps"] += used_steps
    if myers_ops is not None:
        out_ops.extend(myers_ops)
        return

    # Step cap reached: emit single deterministic coarse replace opcode and signal approximated=True (Invariant S3!)
    out_ops.append(("replace", a0, a1, b0, b1))
    state["approximated"] = True


def _materialize_changes(
    old_text: str,
    new_text: str,
    old_tokens: list[dict],
    new_tokens: list[dict],
    raw_opcodes: list[tuple[str, int, int, int, int]],
    *,
    include_anchors: bool,
) -> list[dict]:
    changes: list[dict] = []
    for tag, i1, i2, j1, j2 in raw_opcodes:
        old_span = None
        new_span = None
        old_anchor = None
        new_anchor = None
        if i1 < i2:
            old_span = {
                "start": old_tokens[i1]["start"],
                "end": old_tokens[i2 - 1]["end"],
            }
        else:
            if i1 < len(old_tokens):
                old_anchor = old_tokens[i1]["start"]
            elif i1 > 0:
                old_anchor = old_tokens[i1 - 1]["end"]
            else:
                old_anchor = 0
        if j1 < j2:
            new_span = {
                "start": new_tokens[j1]["start"],
                "end": new_tokens[j2 - 1]["end"],
            }
        else:
            if j1 < len(new_tokens):
                new_anchor = new_tokens[j1]["start"]
            elif j1 > 0:
                new_anchor = new_tokens[j1 - 1]["end"]
            else:
                new_anchor = 0
        old_fragment = old_text[old_span["start"]:old_span["end"]] if old_span is not None else ""
        new_fragment = new_text[new_span["start"]:new_span["end"]] if new_span is not None else ""
        item = {
            "type": tag,
            "old_text": old_fragment,
            "new_text": new_fragment,
            "old_span": old_span,
            "new_span": new_span,
        }
        if include_anchors:
            item["old_anchor"] = old_anchor
            item["new_anchor"] = new_anchor
        changes.append(item)
    return changes


def diff_words_with_anchors_and_meta(
    old_text: str,
    new_text: str,
    *,
    max_gap_steps: int = _DEFAULT_MAX_GAP_STEPS,
    max_total_steps: int = _DEFAULT_MAX_TOTAL_STEPS,
) -> tuple[list[dict], bool, int]:
    """Fallback-safe F-16 anchor-guided diff with F-09 raw-span NFC comparison and step accounting."""
    old_tokens = tokenize_with_spans(old_text)
    new_tokens = tokenize_with_spans(new_text)
    # F-09: Compare NFC-normalized token keys while keeping exact raw char spans from old_text/new_text.
    old_keys = [unicodedata.normalize("NFC", tok["text"]) for tok in old_tokens]
    new_keys = [unicodedata.normalize("NFC", tok["text"]) for tok in new_tokens]
    if old_keys == new_keys:
        return [], False, 0

    state = {"steps": 0, "approximated": False, "max_total_steps": max_total_steps}
    raw_ops: list[tuple[str, int, int, int, int]] = []
    _diff_gap_recursive(
        old_keys, 0, len(old_keys), new_keys, 0, len(new_keys), 0, max_gap_steps, state, raw_ops,
    )
    changes = _materialize_changes(old_text, new_text, old_tokens, new_tokens, raw_ops, include_anchors=True)
    return changes, bool(state["approximated"]), max(1, int(state["steps"]))


def diff_words_with_meta(
    old_text: str,
    new_text: str,
    *,
    max_gap_steps: int = _DEFAULT_MAX_GAP_STEPS,
    max_total_steps: int = _DEFAULT_MAX_TOTAL_STEPS,
) -> tuple[list[dict], bool]:
    """Return (word_changes, approximated) without anchor fields (M9 §1.2)."""
    changes, approximated, _ = diff_words_with_anchors_and_meta(
        old_text, new_text, max_gap_steps=max_gap_steps, max_total_steps=max_total_steps,
    )
    stripped = [
        {k: v for k, v in item.items() if k not in ("old_anchor", "new_anchor")}
        for item in changes
    ]
    return stripped, approximated


def diff_words_with_anchors(old_text: str, new_text: str) -> list[dict]:
    changes, _, _ = diff_words_with_anchors_and_meta(old_text, new_text)
    return changes


def diff_words(old_text: str, new_text: str) -> list[dict]:
    changes, _ = diff_words_with_meta(old_text, new_text)
    return changes


_MOVED_WORD_RE = re.compile(r"\w+")
_LEADING_LABEL_RE = re.compile(
    r"^\s*(?:(?:\w+\s+)?\d+(?:\.\d+)*[.):–—-]+|(?:[ivxlcdm]+|[a-zđ])[.)])\s+",
    re.I,
)
_MIN_MOVED_WORDS = 6
_MIN_MOVED_ALNUM_CHARS = 20
_MOVED_SIM_THRESHOLD = 0.85
_MOVED_MARGIN = 0.05
_MOVED_SHINGLE_K = 3
_MAX_SHINGLE_POSTINGS = 32
_MAX_CANDIDATES_PER_SOURCE = 16
_MAX_MOVED_CANDIDATE_EVALS = 4_096


def _mask_spans_blank(text: str, spans: list[tuple[int, int]] | None) -> str:
    if not spans:
        return text
    chars = list(text)
    n = len(chars)
    for s, e in spans:
        for idx in range(max(0, s), min(n, e)):
            if not chars[idx].isspace():
                chars[idx] = " "
    return "".join(chars)


def _norm_words(text: str) -> tuple[str, ...]:
    norm = unicodedata.normalize("NFC", text).casefold()
    return tuple(_MOVED_WORD_RE.findall(norm))


def _moved_token_variants(text: str) -> tuple[tuple[str, ...] | None, list[tuple[str, ...]]]:
    raw_toks = _norm_words(text)
    stripped_text = _LEADING_LABEL_RE.sub("", text)
    stripped_toks = _norm_words(stripped_text) if stripped_text != text else raw_toks

    valid: list[tuple[str, ...]] = []
    for cand in (stripped_toks, raw_toks):
        if (
            len(cand) >= _MIN_MOVED_WORDS
            and sum(len(w) for w in cand) >= _MIN_MOVED_ALNUM_CHARS
            and cand not in valid
        ):
            valid.append(cand)
    if not valid:
        return None, []
    return valid[0], valid


def _shingles_3(tokens: tuple[str, ...]) -> list[tuple[str, str, str]]:
    seen: set[tuple[str, str, str]] = set()
    out: list[tuple[str, str, str]] = []
    for i in range(len(tokens) - _MOVED_SHINGLE_K + 1):
        sh = (tokens[i], tokens[i + 1], tokens[i + 2])
        if sh not in seen:
            seen.add(sh)
            out.append(sh)
    return out


def normalize_moved_text(text: str) -> str:
    """Normalize exact move evidence while preserving punctuation and case."""
    return " ".join(unicodedata.normalize("NFC", text).split())


def _iter_lines_with_spans(text: str, base_offset: int) -> list[tuple[str, int, int]]:
    out = []
    for line in text.splitlines(keepends=True):
        fragment = line.rstrip()
        if fragment:
            out.append((fragment, base_offset, base_offset + len(fragment)))
        base_offset += len(line)
    return out


def _extract_source_fragments_with_spans(
    body: str,
    body_start: int,
) -> list[tuple[str, int, int]]:
    raw_candidates = [(body, body_start, body_start + len(body))]
    if "\n" in body:
        raw_candidates.extend(_iter_lines_with_spans(body, body_start))
    raw_candidates.extend((body[s:e], body_start + s, body_start + e) for s, e in segment_sentences(body))
    return raw_candidates


def _extract_target_fragments_with_spans(
    row: dict,
    new_node: dict,
    old_node: dict | None,
    ex_new: list[tuple[int, int]] | None,
) -> list[tuple[str, int, int]]:
    """Extract candidate inserted text units and exact char bounds in new_node['own_text']."""
    masked_new = _mask_spans_blank(new_node["own_text"], ex_new)
    cat = row["category"]
    raw_candidates: list[tuple[str, int, int]] = []
    if cat == "ADDED":
        b_off = new_node.get("body_offset", 0)
        body = masked_new[b_off:]
        if not body.strip():
            b_off = 0
            body = masked_new
        raw_candidates.append((body, b_off, len(masked_new)))
        if "\n" in body:
            raw_candidates.extend(_iter_lines_with_spans(body, b_off))
        sents = segment_sentences(body)
        if len(sents) > 1:
            raw_candidates.extend((body[s:e], b_off + s, b_off + e) for s, e in sents)
    elif cat in ("MODIFIED", "MOVED_AND_MODIFIED"):
        old_text = old_node["own_text"] if old_node else ""
        for wc in row.get("word_changes", ()):
            nsp = wc.get("new_span")
            if nsp is None:
                continue
            seg_start, seg_end = nsp["start"], nsp["end"]
            seg = masked_new[seg_start:seg_end]
            if not seg.strip():
                continue
            if wc["type"] == "insert":
                raw_candidates.append((seg, seg_start, seg_end))
                if "\n" in seg:
                    raw_candidates.extend(_iter_lines_with_spans(seg, seg_start))
                sents = segment_sentences(seg)
                if len(sents) > 1:
                    raw_candidates.extend((seg[s:e], seg_start + s, seg_start + e) for s, e in sents)
            elif wc["type"] == "replace":
                osp = wc.get("old_span")
                old_seg = old_text[osp["start"]:osp["end"]] if osp else ""
                old_w = _norm_words(old_seg)
                new_w = _norm_words(seg)
                if len(new_w) - len(old_w) < _MIN_MOVED_WORDS:
                    continue
                old_w_set = set(old_w)
                if "\n" in seg:
                    for ln, ls, le in _iter_lines_with_spans(seg, seg_start):
                        lw = _norm_words(ln)
                        if len(lw) >= _MIN_MOVED_WORDS and len(set(lw) - old_w_set) >= max(3, len(set(lw)) // 2):
                            raw_candidates.append((ln, ls, le))
                for s, e in segment_sentences(seg):
                    sub = seg[s:e]
                    sw = _norm_words(sub)
                    if len(sw) >= _MIN_MOVED_WORDS and len(set(sw) - old_w_set) >= max(3, len(set(sw)) // 2):
                        raw_candidates.append((sub, seg_start + s, seg_start + e))
    return raw_candidates


def _exact_move_candidates(
    text: str,
    fragments: list[tuple[str, int, int]],
    excluded: list[tuple[int, int]],
) -> Iterator[tuple[str, tuple[int, int]]]:
    for fragment, start, end in fragments:
        label = _LEADING_LABEL_RE.match(fragment)
        for candidate_start in (start, start + label.end()) if label else (start,):
            raw = text[candidate_start:end]
            left = candidate_start + len(raw) - len(raw.lstrip())
            right = candidate_start + len(raw.rstrip())
            if left >= right or any(left < stop and begin < right for begin, stop in excluded):
                continue
            yield normalize_moved_text(text[left:right]), (left, right)


def _occurs_once_at(needle: str, normalized: str, raw: str, start: int) -> bool:
    first = normalized.find(needle)
    if first == -1 or normalized.find(needle, first + 1) != -1:
        return False
    prefix = normalize_moved_text(raw[:start])
    if prefix and raw[start - 1].isspace():
        prefix += " "
    return first == len(prefix) and normalized.startswith(prefix)


def detect_moved_text(
    records: list[dict],
    old_nodes: dict[str, dict],
    new_nodes: dict[str, dict],
) -> None:
    """Populate additive `moved_text` links and `TEXT_MOVED_ELSEWHERE` warning/reason in one bounded post-pass.

    Never alters `category`, `review_priority`, `change_types`, `word_changes`, or row/entity counts.
    """
    for row in records:
        row.setdefault("moved_text", [])

    ex_old_by_node: dict[str, list[tuple[int, int]]] = defaultdict(list)
    ex_new_by_node: dict[str, list[tuple[int, int]]] = defaultdict(list)
    for row in records:
        onid = row.get("old_node_id")
        for td in row.get("table_diffs", ()):
            if td.get("table_status") == "REFUSED_IRREGULAR":
                continue
            t_idx = td["table_index"]
            if onid is not None and onid in old_nodes:
                ogrids = old_nodes[onid].get("table_grids") or ()
                if 0 <= t_idx < len(ogrids):
                    osp = ogrids[t_idx]["span"]
                    ex_old_by_node[onid].append((osp["start"], osp["end"]))
            nnid = td.get("new_node_id") or row.get("new_node_id")
            nt_idx = t_idx if td.get("new_table_index") is None else td["new_table_index"]
            if nnid is not None and nnid in new_nodes:
                ngrids = new_nodes[nnid].get("table_grids") or ()
                if 0 <= nt_idx < len(ngrids):
                    nsp = ngrids[nt_idx]["span"]
                    ex_new_by_node[nnid].append((nsp["start"], nsp["end"]))

    sources: list[tuple[int, str, tuple[str, ...], list[tuple[str, ...]]]] = []
    targets: list[tuple[int, str, int, tuple[str, ...], list[tuple[str, ...]]]] = []

    for r_idx, row in enumerate(records):
        cat = row["category"]
        if cat == "DELETED" and row.get("old_node_id") is not None:
            src_id = row["old_node_id"]
            onode = old_nodes[src_id]
            masked_old = _mask_spans_blank(onode["own_text"], ex_old_by_node.get(src_id))
            body = masked_old[onode.get("body_offset", 0):]
            if not body.strip():
                body = masked_old
            primary, variants = _moved_token_variants(body)
            if primary is not None:
                sources.append((r_idx, src_id, primary, variants))
        elif cat in ("ADDED", "MODIFIED", "MOVED_AND_MODIFIED") and row.get("new_node_id") is not None:
            dst_id = row["new_node_id"]
            nnode = new_nodes[dst_id]
            onode = old_nodes.get(row["old_node_id"]) if row.get("old_node_id") else None
            ex_new = ex_new_by_node.get(dst_id)
            seen_t: set[tuple[str, ...]] = set()
            for frag_idx, (frag, _, _) in enumerate(
                _extract_target_fragments_with_spans(row, nnode, onode, ex_new)
            ):
                primary, variants = _moved_token_variants(frag)
                if primary is not None and primary not in seen_t:
                    seen_t.add(primary)
                    targets.append((r_idx, dst_id, frag_idx, primary, variants))

    if not sources or not targets:
        return

    # Single linear corpus pass for document-internal word IDF & verbatim boilerplate repetition check.
    word_df: Counter[str] = Counter()
    old_word_str: dict[str, str] = {}
    new_word_str: dict[str, str] = {}
    old_word_nodes: dict[str, list[str]] = defaultdict(list)
    new_word_nodes: dict[str, list[str]] = defaultdict(list)

    for nid, node in old_nodes.items():
        toks = _norm_words(node["own_text"])
        old_word_str[nid] = " " + " ".join(toks) + " "
        uniq = sorted(set(toks))
        for w in uniq:
            word_df[w] += 1
            old_word_nodes[w].append(nid)
    for nid, node in new_nodes.items():
        toks = _norm_words(node["own_text"])
        new_word_str[nid] = " " + " ".join(toks) + " "
        uniq = sorted(set(toks))
        for w in uniq:
            word_df[w] += 1
            new_word_nodes[w].append(nid)

    n_docs = len(old_nodes) + len(new_nodes)
    common_df_cutoff = max(3, int(0.25 * n_docs))

    def idf_val(w: str) -> float:
        return 1.0 + math.log((1.0 + n_docs) / (1.0 + word_df.get(w, 0)))

    def idf_cosine(ta: tuple[str, ...], tb: tuple[str, ...]) -> float:
        ca = Counter(ta)
        cb = Counter(tb)
        na_sq = 0.0
        wa: dict[str, float] = {}
        for w, c in ca.items():
            v = c * idf_val(w)
            wa[w] = v
            na_sq += v * v
        nb_sq = 0.0
        dot = 0.0
        for w, c in cb.items():
            v = c * idf_val(w)
            nb_sq += v * v
            if w in wa:
                dot += wa[w] * v
        if na_sq <= 0.0 or nb_sq <= 0.0:
            return 0.0
        return dot / (math.sqrt(na_sq) * math.sqrt(nb_sq))

    def count_verbatim_occurrences(toks: tuple[str, ...], side: str) -> int:
        if not toks:
            return 0
        rare_w = min(toks, key=lambda w: (word_df.get(w, 0), w))
        node_list = old_word_nodes.get(rare_w, ()) if side == "old" else new_word_nodes.get(rare_w, ())
        str_map = old_word_str if side == "old" else new_word_str
        needle = " " + " ".join(toks) + " "
        hits = 0
        for nid in node_list:
            if needle in str_map[nid]:
                hits += 1
                if hits >= 2:
                    return hits
        return hits

    def is_repeated_boilerplate(ta: tuple[str, ...], tb: tuple[str, ...]) -> bool:
        return (
            count_verbatim_occurrences(ta, "old") >= 2
            or count_verbatim_occurrences(ta, "new") >= 2
            or count_verbatim_occurrences(tb, "old") >= 2
            or count_verbatim_occurrences(tb, "new") >= 2
        )

    # Index targets by exact variant tuples and 3-word shingles in deterministic target order.
    exact_index: dict[tuple[str, ...], list[int]] = defaultdict(list)
    shingle_index: dict[tuple[str, str, str], list[int]] = defaultdict(list)
    target_shingles: list[set[tuple[str, str, str]]] = []
    for t_idx, (_, _, _, t_prim, t_vars) in enumerate(targets):
        for v in t_vars:
            exact_index[v].append(t_idx)
        sh_list = _shingles_3(t_prim)
        target_shingles.append(set(sh_list))
        for sh in sh_list:
            shingle_index[sh].append(t_idx)

    # Score candidate (source_idx, target_idx) pairs with bounded shingle lookup.
    pair_scores: dict[tuple[int, int], tuple[float, tuple[str, ...], tuple[str, ...]]] = {}
    eval_count = 0

    for s_idx, (_, _, s_prim, s_vars) in enumerate(sources):
        cand_counts: Counter[int] = Counter()
        for sv in s_vars:
            for t_idx in exact_index.get(sv, ()):
                cand_counts[t_idx] += 1000
        s_shingles = _shingles_3(s_prim)
        s_shingle_set = set(s_shingles)
        ordered_sh = sorted(s_shingles, key=lambda sh: (len(shingle_index.get(sh, ())), sh))
        for sh in ordered_sh:
            plist = shingle_index.get(sh)
            if not plist:
                continue
            if len(plist) > _MAX_SHINGLE_POSTINGS and cand_counts:
                break
            for t_idx in (plist[:_MAX_SHINGLE_POSTINGS] if len(plist) > _MAX_SHINGLE_POSTINGS else plist):
                cand_counts[t_idx] += 1

        if not cand_counts:
            continue
        ranked_targets = sorted(cand_counts.items(), key=lambda item: (-item[1], item[0]))[:_MAX_CANDIDATES_PER_SOURCE]

        for t_idx, _ in ranked_targets:
            _, _, _, t_prim, t_vars = targets[t_idx]
            # 1. Exact normalized match across variants
            exact_shared = next((sv for sv in s_vars if sv in t_vars), None)
            if exact_shared is not None:
                pair_scores[(s_idx, t_idx)] = (1.0, exact_shared, exact_shared)
                continue

            if eval_count >= _MAX_MOVED_CANDIDATE_EVALS:
                continue
            eval_count += 1

            # 2. High-similarity slightly-edited check
            best_sim = 0.0
            best_pair_toks: tuple[tuple[str, ...], tuple[str, ...]] | None = None
            for sv in s_vars:
                for tv in t_vars:
                    la, lb = len(sv), len(tv)
                    if min(la, lb) / max(la, lb) < 0.75:
                        continue
                    sh_a = s_shingle_set if sv is s_prim else set(_shingles_3(sv))
                    sh_b = target_shingles[t_idx] if tv is t_prim else set(_shingles_3(tv))
                    if sh_a and sh_b:
                        sh_union = len(sh_a | sh_b)
                        if sh_union and (len(sh_a & sh_b) / sh_union) < 0.55:
                            continue
                    # Specific-token guard against repeated document templates (e.g. 'phân khu 04' vs 'phân khu 25')
                    if n_docs >= 10:
                        spec_a = {w for w in sv if word_df.get(w, 0) <= common_df_cutoff}
                        spec_b = {w for w in tv if word_df.get(w, 0) <= common_df_cutoff}
                        if spec_a or spec_b:
                            spec_cov = len(spec_a & spec_b) / max(1, min(len(spec_a), len(spec_b)) if (spec_a and spec_b) else max(len(spec_a), len(spec_b)))
                            if spec_cov < 0.50:
                                continue
                    if idf_cosine(sv, tv) < _MOVED_SIM_THRESHOLD:
                        continue
                    matcher = SequenceMatcher(None, sv, tv, autojunk=False)
                    sim = matcher.ratio()
                    if sim < _MOVED_SIM_THRESHOLD:
                        continue
                    # Reject multi-word topic replacements inside a shared legal boilerplate frame.
                    topic_conflict = False
                    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                        if tag == "replace" and (i2 - i1) >= 4 and (j2 - j1) >= 4:
                            if not (set(sv[i1:i2]) & set(tv[j1:j2])):
                                topic_conflict = True
                                break
                    if topic_conflict:
                        continue
                    if sim > best_sim:
                        best_sim = sim
                        best_pair_toks = (sv, tv)

            if best_pair_toks is not None and best_sim >= _MOVED_SIM_THRESHOLD:
                pair_scores[(s_idx, t_idx)] = (round(min(1.0, best_sim), 6), best_pair_toks[0], best_pair_toks[1])

    if not pair_scores:
        return

    # Aggregate best fragment score per (source_idx, dst_row_idx) so sub-spans inside the same target row do not self-compete.
    row_pair_scores: dict[tuple[int, int], tuple[float, int, tuple[str, ...], tuple[str, ...]]] = {}
    for (s_idx, t_idx), (sim, sv, tv) in pair_scores.items():
        dst_ridx = targets[t_idx][0]
        key = (s_idx, dst_ridx)
        prev = row_pair_scores.get(key)
        if prev is None or (sim, -t_idx) > (prev[0], -prev[1]):
            row_pair_scores[key] = (sim, t_idx, sv, tv)

    # Strict mutual-best selection across (s_idx, dst_ridx)
    src_choices: dict[int, list[tuple[float, int]]] = defaultdict(list)
    dst_choices: dict[int, list[tuple[float, int]]] = defaultdict(list)
    for (s_idx, dst_ridx), (sim, _, _, _) in row_pair_scores.items():
        src_choices[s_idx].append((sim, dst_ridx))
        dst_choices[dst_ridx].append((sim, s_idx))

    for ch in src_choices.values():
        ch.sort(key=lambda item: (-item[0], item[1]))
    for ch in dst_choices.values():
        ch.sort(key=lambda item: (-item[0], item[1]))

    def unambiguous_choice(ch: list[tuple[float, int]]) -> int | None:
        if ch and (len(ch) == 1 or ch[0][0] - ch[1][0] >= _MOVED_MARGIN):
            return ch[0][1]
        return None

    src_best = {s_idx: unambiguous_choice(ch) for s_idx, ch in src_choices.items()}
    dst_best = {d_ridx: unambiguous_choice(ch) for d_ridx, ch in dst_choices.items()}

    def exact_spans(src_nid: str, dst_ridx: int) -> tuple[int, int, int, int] | None:
        # Candidate scoring selects the nodes. Only the original text proves offsets.
        row = records[dst_ridx]
        dst_nid = row["new_node_id"]
        old_node = old_nodes[src_nid]
        new_node = new_nodes[dst_nid]
        old_text, new_text = old_node["own_text"], new_node["own_text"]
        ex_old = ex_old_by_node.get(src_nid, [])
        ex_new = ex_new_by_node.get(dst_nid, [])
        masked_old = _mask_spans_blank(old_text, ex_old)
        body_start = old_node.get("body_offset", 0)
        if not masked_old[body_start:].strip():
            body_start = 0

        source_fragments = _extract_source_fragments_with_spans(masked_old[body_start:], body_start)
        label = _LEADING_LABEL_RE.match(masked_old)
        if label and 0 < body_start == label.end():
            source_fragments.insert(0, (masked_old, 0, len(masked_old)))

        targets_by_text = dict(_exact_move_candidates(
            new_text,
            _extract_target_fragments_with_spans(row, new_node, old_nodes.get(row.get("old_node_id")), ex_new),
            ex_new,
        ))
        old_normalized = normalize_moved_text(old_text)
        new_normalized = normalize_moved_text(new_text)
        proof = None
        for text, (start, end) in _exact_move_candidates(old_text, source_fragments, ex_old):
            target = targets_by_text.get(text)
            if (
                target is None
                or not _occurs_once_at(text, old_normalized, old_text, start)
                or not _occurs_once_at(text, new_normalized, new_text, target[0])
            ):
                continue
            tokens = _norm_words(text)
            if (
                len(tokens) < _MIN_MOVED_WORDS
                or sum(map(len, tokens)) < _MIN_MOVED_ALNUM_CHARS
                or is_repeated_boilerplate(tokens, tokens)
            ):
                continue
            match = (start, end, *target)
            if start <= body_start and end == len(old_text.rstrip()):
                return match
            if proof is not None and proof != match:
                return None
            proof = match
        return proof

    for s_idx in sorted(src_best):
        dst_ridx = src_best[s_idx]
        if dst_ridx is None or dst_best.get(dst_ridx) != s_idx:
            continue
        sim, _, sv, tv = row_pair_scores[(s_idx, dst_ridx)]
        if is_repeated_boilerplate(sv, tv):
            continue
        src_ridx, src_nid, _, _ = sources[s_idx]
        dst_nid = records[dst_ridx]["new_node_id"]
        link = {
            "from_node_id": src_nid,
            "to_node_id": dst_nid,
            "similarity": sim,
        }
        spans = exact_spans(src_nid, dst_ridx)
        if spans is not None:
            link.update(zip(("from_start", "from_end", "to_start", "to_end"), spans))
        for r_idx in (src_ridx, dst_ridx):
            row = records[r_idx]
            if link not in row["moved_text"]:
                row["moved_text"].append(link)
            row["warnings"] = sorted(set(row["warnings"]) | {TEXT_MOVED_ELSEWHERE})
            row["review_reasons"] = sorted(set(row["review_reasons"]) | {TEXT_MOVED_ELSEWHERE})
            row["needs_review"] = True

