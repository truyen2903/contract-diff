"""Fallback-safe anchor-guided word diff (M9 F-16 + F-09 raw-span NFC)."""

from __future__ import annotations

from bisect import bisect_left
from collections import Counter
from difflib import SequenceMatcher
import re
import unicodedata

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
