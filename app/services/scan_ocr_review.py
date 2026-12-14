"""Pure review normalization, provenance anchoring, critical token offsets, and invariants."""

from __future__ import annotations

from collections import Counter
import hashlib
import json
import re
from typing import Any
import unicodedata

from app.core.config import MAX_COMBINING_MARKS_PER_CHAR
from app.core.scan_ocr_config import ScanOCRError
from app.extractors.layout_cleaner import CombiningMarkRunError, check_combining_mark_runs
from app.schemas.scan_ocr import (
    CriticalSpan,
    Line,
    Recognition,
    Review,
    ReviewWrite,
    Run,
    Span,
)

REVIEW_BYTES = 256 * 1024
REVIEW_TEXT_MAX_CHARS = 20_000
REVIEW_CRITICAL_SPAN_LIMIT = 4_096
EDIT_EXCERPT_LIMIT = 128
EDIT_EXCERPT_TEXT_LIMIT = 256
EDIT_EXCERPT_SIDE_MAX_BYTES = 256 * 1024

_UNESCAPED_PIPE = re.compile(r"(?<!\\)\|")
_STANDALONE_PIPE = re.compile(r"(?:^|\s)\|(?:\s|$)")
_NON_WS = re.compile(r"\S+")
_CONFUSABLE_PIPE_TOKEN = re.compile(r"^[0-9OoIl|SB.,+\-−/]{2,12}[%‰]?$")


def _ocr():
    """Lazy access to the pure-Python OCR classifier: the API process must not import the OCR package
    at module import time (legacy import isolation); the package itself is lazy about its native stack."""
    from app.extractors.ocr import critical, models

    return critical, models


def _outer_non_paren_punct() -> str:
    return _ocr()[0]._PUNCT_STRIP.replace("(", "").replace(")", "")


class ReviewError(ScanOCRError):
    """Typed error mapped directly by the first-class OCR request guard."""

    def __init__(self, status: int, code: str) -> None:
        self.status_code = status
        self.error_code = code
        super().__init__()


def validate_revision_token(value: str | None) -> str | None:
    """Validate an opaque server revision string (<=64 printable ASCII chars)."""
    if value is None:
        return None
    if not isinstance(value, str) or not 1 <= len(value) <= 64:
        raise ReviewError(422, "OCR_INVALID_REQUEST")
    if any(ord(ch) <= 0x20 or ord(ch) >= 0x7F for ch in value):
        raise ReviewError(422, "OCR_INVALID_REQUEST")
    return value


def normalize_review_text(text: str) -> str:
    """Reject disallowed controls/surrogates, normalize LF, check combining runs, NFC, and cap length."""
    if not isinstance(text, str):
        raise ReviewError(422, "OCR_INVALID_REQUEST")
    for ch in text:
        cp = ord(ch)
        if 0xD800 <= cp <= 0xDFFF:
            raise ReviewError(422, "OCR_INVALID_REQUEST")
        if (cp < 0x20 and cp not in (0x09, 0x0A, 0x0D)) or (0x7F <= cp <= 0x9F):
            raise ReviewError(422, "OCR_INVALID_REQUEST")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    try:
        check_combining_mark_runs(normalized, MAX_COMBINING_MARKS_PER_CHAR)
    except CombiningMarkRunError:
        raise ReviewError(422, "INVALID_TEXT_COMBINING_RUN") from None
    normalized = unicodedata.normalize("NFC", normalized)
    try:
        check_combining_mark_runs(normalized, MAX_COMBINING_MARKS_PER_CHAR)
    except CombiningMarkRunError:
        raise ReviewError(422, "INVALID_TEXT_COMBINING_RUN") from None
    if len(normalized) > REVIEW_TEXT_MAX_CHARS:
        raise ReviewError(422, "TEXT_TOO_LONG")
    return normalized


def write_fingerprint(write: ReviewWrite) -> bytes:
    """Unambiguous 32-byte digest of a ReviewWrite request for bounded replay matching."""
    payload = json.dumps(
        [
            write.recognition_revision,
            write.expected_review_revision,
            write.disposition,
            write.text,
            write.excluded_line_ids,
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(payload).digest()


def _split_lines_with_spans(text: str) -> list[tuple[str, int, int]]:
    if not text:
        return []
    parts = text.split("\n")
    result: list[tuple[str, int, int]] = []
    offset = 0
    for part in parts:
        end = offset + len(part)
        result.append((part, offset, end))
        offset = end + 1
    return result


_DIG = r"[0-9OoIlSB]"  # digits plus the OCR glyphs the classifier reads as digits
_STRICT_PIPE_PERCENT = re.compile(
    r"[-+\u2212\u2013\u2014]?" + _DIG + r"{1,3}\|" + _DIG + r"+(?:[.,]" + _DIG + r"+)*[%\u2030]"
)
_LEADING_PIPE_PERCENT = re.compile(r"\|" + _DIG + r"{1,3}(?:[.,]" + _DIG + r"+)*[%\u2030]")
_NUMERIC_CELL_TOKEN = re.compile(r"[0-9OoIlSB|.,+\-\u2212/%\u2030\u20ab\u0111]+|\u0111\u1ed3ng|vnd|vn\u0111", re.IGNORECASE)


def _pipe_tokens(segment: str) -> list[tuple[int, int, list[int], set[int]]]:
    """Pipe-bearing tokens of a tab segment: (start, end, unescaped pipe positions, value pipe positions).

    Value pipes are OCR confusions inside one percentage, decided by the strict percentage grammar on the
    punctuation-trimmed token: an internal pipe of "1|5%" / "–1|5%" / "1|234.567.890,5%", or the single
    leading pipe of "|5%" (also inside wrappers, "(|5%)"). In "|1|5%" the leading pipe stays a delimiter
    candidate. Everything else, such as "5%|10%", is not protected."""
    punct = _ocr()[0]._PUNCT_STRIP
    tokens = []
    for match in _NON_WS.finditer(segment):
        token = match.group()
        pipes = [match.start() + m.start() for m in _UNESCAPED_PIPE.finditer(token)]
        if not pipes:
            continue
        lead = len(token) - len(token.lstrip(punct))
        core = token[lead:len(token) - (len(token) - len(token.rstrip(punct)))] if lead < len(token) else ""
        base = match.start() + lead
        value: set[int] = set()
        edge_l = len(core) - len(core.lstrip("|"))
        edge_r = len(core) - len(core.rstrip("|"))
        inner = core[edge_l:len(core) - edge_r] if edge_l + edge_r < len(core) else ""
        if inner and _STRICT_PIPE_PERCENT.fullmatch(inner):
            value = {base + edge_l + inner.index("|")}  # edge pipes stay delimiter candidates
        elif edge_l == 1 and edge_r == 0 and _LEADING_PIPE_PERCENT.fullmatch(core):
            value = {base}
        tokens.append((match.start(), match.end(), pipes, value))
    return tokens


def _segment_pipes(segment: str) -> tuple[list[int], list[int], bool, bool]:
    """(all unescaped pipes, pipes that stay delimiter candidates without table evidence, whether every
    pipe is an independently identifiable delimiter: unprotected and inside a non-confusable token, whether
    any pipe is a protected percentage value pipe)."""
    all_pipes, candidates, clear, has_value = [], [], True, False
    for start, end, pipes, value in _pipe_tokens(segment):
        all_pipes.extend(pipes)
        confusable = bool(_CONFUSABLE_PIPE_TOKEN.fullmatch(segment[start:end]))
        wordless = _NUMERIC_CELL_TOKEN.fullmatch(segment[start:end]) is not None  # no real word: never an anchor
        for position in pipes:
            if position not in value:
                candidates.append(position)
            if position in value or confusable or wordless:
                clear = False
            if position in value:
                has_value = True
    return all_pipes, candidates, bool(all_pipes) and clear, has_value


def _pipe_only_segment(segment: str, all_pipes: list[int]) -> bool:
    """The segment has no prose word: every token carries a pipe or is a numeric/unit cell fragment
    ("1 234₫", "10 000"), so spaces inside a cell value do not hide the cell structure."""
    if not all_pipes:
        return False
    marked = set(all_pipes)
    return all(
        any(position in marked for position in range(m.start(), m.end()))
        or _NUMERIC_CELL_TOKEN.fullmatch(m.group()) is not None
        for m in _NON_WS.finditer(segment)
    )


def _line_segments(line: str) -> list[tuple[str, int, list[int], list[int], bool, bool]]:
    """Tab segments of one line: (text, offset in the line, all pipes, candidate pipes, all clear, has value pipe)."""
    segments, start = [], 0
    for part in line.split("\t"):
        all_pipes, candidates, clear, has_value = _segment_pipes(part)
        segments.append((part, start, all_pipes, candidates, clear, has_value))
        start += len(part) + 1
    return segments


def _structured_segments(segments: list[list[tuple]]) -> set[tuple[int, int]]:
    """Segments that are table cells.

    Strong evidence: anchors are segments whose every pipe is an independently identifiable delimiter (so
    multiword headers count); it spreads transitively to vertically adjacent same-column pipe-only segments
    with the same pipe count, even when they hold ambiguous percentage pipes ("42|5%" under "Mã|Tỷ lệ").
    Weak evidence: adjacent same-column pipe-only segments with equal counts and no percentage value pipe
    ("42|43" over "44|45"). Matching counts alone never split a percentage value pipe."""
    structured: set[tuple[int, int]] = set()
    queue: list[tuple[int, int]] = []
    for line_index, line_segments in enumerate(segments):
        for seg_index, segment in enumerate(line_segments):
            if segment[4]:
                structured.add((line_index, seg_index))
                queue.append((line_index, seg_index))

    def neighbours(line_index, seg_index):
        count = len(segments[line_index][seg_index][2])
        for other_line in (line_index - 1, line_index + 1):
            if 0 <= other_line < len(segments) and seg_index < len(segments[other_line]):
                other = segments[other_line][seg_index]
                if len(other[2]) == count and _pipe_only_segment(other[0], other[2]):
                    yield other_line, other

    while queue:
        line_index, seg_index = queue.pop()
        for other_line, _other in neighbours(line_index, seg_index):
            if (other_line, seg_index) not in structured:
                structured.add((other_line, seg_index))
                queue.append((other_line, seg_index))
    for line_index, line_segments in enumerate(segments):
        for seg_index, segment in enumerate(line_segments):
            if (line_index, seg_index) in structured or segment[5] or not _pipe_only_segment(segment[0], segment[2]):
                continue
            if any(not other[5] or (other_line, seg_index) in structured for other_line, other in neighbours(line_index, seg_index)):
                structured.add((line_index, seg_index))
    return structured


def _pipes_to_split(segment: tuple, structured: bool) -> list[int]:
    """Table evidence splits every pipe; otherwise only unambiguous delimiters split (standalone pipe, or a
    pipe inside a token that is not an OCR-confusable digit/letter run); ambiguous prose tokens stay whole."""
    part, _, all_pipes, candidates = segment[:4]
    if structured:
        return all_pipes
    candidate_set = set(candidates)
    standalone = {m.start(1) for m in re.finditer(r"(?:^|\s)(\|)(?=\s|$)", part)}
    chosen = []
    for start, end, pipes, _value in _pipe_tokens(part):
        token_unambiguous = not _CONFUSABLE_PIPE_TOKEN.fullmatch(part[start:end])
        for position in pipes:
            if position in candidate_set and (position in standalone or token_unambiguous):
                chosen.append(position)
    return chosen


def _split_line_cells(
    line_segments: list[tuple], line_offset: int, structured_indices: set[int] | frozenset = frozenset(),
) -> list[tuple[str, int]]:
    cells: list[tuple[str, int]] = []
    for index, segment in enumerate(line_segments):
        part, start = segment[0], segment[1]
        seg_offset = line_offset + start
        splits = sorted(_pipes_to_split(segment, index in structured_indices))
        if splits:
            prev = 0
            for idx in splits:
                cells.append((part[prev:idx], seg_offset + prev))
                prev = idx + 1
            cells.append((part[prev:], seg_offset + prev))
        else:
            cells.append((part, seg_offset))
    return cells


def _trim_critical_span(token: str, token_start: int, critical: str) -> Span | None:
    critical_mod = _ocr()[0]
    _PUNCT_STRIP = critical_mod._PUNCT_STRIP
    _OUTER_NON_PAREN_PUNCT = _outer_non_paren_punct()
    classify_single_token = critical_mod.classify_single_token
    left = 0
    right = len(token)
    while left < right and token[left] in _OUTER_NON_PAREN_PUNCT:
        left += 1
    while right > left and token[right - 1] in _OUTER_NON_PAREN_PUNCT:
        right -= 1
    if left >= right:
        return None
    sub = token[left:right]
    if (
        critical == "percent" and sub[:1] == "(" and re.fullmatch(r"\([^()]+\)[%\u2030]", sub)
        and classify_single_token(sub)[0] == critical
    ):
        return (token_start + left, token_start + right)  # "(1)%": the unit stays attached to its value
    if (
        critical in ("money", "percent", "number")
        and len(sub) > 2
        and sub[0] == "("
        and sub[-1] == ")"
        and "(" not in sub[1:-1]
        and ")" not in sub[1:-1]
        and classify_single_token(sub)[0] == critical
    ):
        return (token_start + left, token_start + right)
    while left < right and token[left] in _PUNCT_STRIP:
        left += 1
    while right > left and token[right - 1] in _PUNCT_STRIP:
        right -= 1
    if left >= right:
        return None
    return (token_start + left, token_start + right)


_GROUP_TAIL = re.compile(r"\d{3}(?:[.,]\d{1,3})*(?:%|\u2030|\u20ab|\u0111|\u0111\u1ed3ng|vnd|vn\u0111)?", re.IGNORECASE)
_SIGNED_SHORT_DIGITS = re.compile(r"[(\[\"'\u201c\u2018\u00ab]?[-+\u2212\u2013\u2014]?\d{1,3}")
_WRAP = "\"'\u201c\u201d\u2018\u2019\u00ab\u00bb:;,.!?[]"
_ITEM_MARKER = re.compile(r"[" + re.escape(_WRAP) + r"]*\(\d{1,3}\)[" + re.escape(_WRAP) + r"]*")

_PLACEHOLDER = "\u00a7"


def _mask_markers(raw_tokens: list[str]) -> tuple[list[str], dict[int, str], list[int]]:
    """Decide closed item markers "(1)" and parenthesized dates before contextual classification and replace
    them by a neutral placeholder so neighbouring amounts cannot absorb them. A semicolon is a hard boundary
    between values: a neutral placeholder is inserted next to it so contextual classification cannot look
    across it. Returns (masked tokens, raw index -> decided kind, raw index -> masked index)."""
    classify_single_token = _ocr()[0].classify_single_token
    masked, fixed, position = [], {}, []
    for index, token in enumerate(raw_tokens):
        core = token.rstrip(".:;,")
        if masked and token[:1] in _HARD_START:
            masked.append(_PLACEHOLDER)
        position.append(len(masked))
        if _ITEM_MARKER.fullmatch(token):
            masked.append(_PLACEHOLDER)
            fixed[index] = "number"
        elif len(core) > 2 and core[0] == "(" and core[-1] == ")" and classify_single_token(core[1:-1])[0] == "date":
            masked.append(_PLACEHOLDER)
            fixed[index] = "date"
        else:
            masked.append(token)
        if index + 1 < len(raw_tokens) and _ends_hard(token):
            masked.append(_PLACEHOLDER)
    return masked, fixed, position


_HARD_START = ";!?"
_CLOSERS = ")]\"'\u201d\u2019\u00bb"


def _ends_hard(token: str) -> bool:
    """A token ends a value when its last non-closing character is a sentence or separator mark. A period
    only counts after a short digit run ("Khoản 1."), never inside or after a grouped amount ("1.234.", "3,5.")."""
    body = token.rstrip(_CLOSERS)
    if not body:
        return False
    last = body[-1]
    if last in ";!?":
        return True
    return last == "." and bool(re.fullmatch(r"\(?\d{1,3}\.", body.lstrip("\"'\u201c\u2018\u00ab[")))


_TAIL_CLOSERS = ")]\"'\u201d\u2019\u00bb.,;:!?"


def _join_grouped_heads(raw_tokens: list[str], words: list, fixed: dict[int, str]) -> None:
    """A 1-3 digit head (optionally signed, opened by a wrapper, never closed by a separator) followed by a
    grouped tail that the classifier already labelled money or percent belongs to the same value
    ("1 234,56 đồng", "10 000%", "-10 000 %", "(1 234,56 đồng)", "“-1 234,56 đồng”"). The tail may only be
    followed by closing punctuation, never opened by it. Offsets stay on the source tokens."""
    for index in range(len(words) - 1, 0, -1):
        word, head = words[index], words[index - 1]
        if (
            word.critical in ("money", "percent") and head.critical == "number" and index - 1 not in fixed
            and _GROUP_TAIL.fullmatch(raw_tokens[index].rstrip(_TAIL_CLOSERS))
            and _SIGNED_SHORT_DIGITS.fullmatch(raw_tokens[index - 1])
        ):
            head.critical = word.critical


def extract_critical_spans(text: str) -> list[CriticalSpan]:
    """Run classify_line_words over span-bearing reviewed tokens, returning sorted deduplicated spans."""
    if not text:
        return []
    critical_mod, models_mod = _ocr()
    classify_line_words, OCRWord = critical_mod.classify_line_words, models_mod.OCRWord
    found: set[tuple[int, int, str]] = set()
    line_records = _split_lines_with_spans(text)
    segments = [_line_segments(line_text) for line_text, _, _ in line_records]
    structured_by_line: dict[int, set[int]] = {}
    for structured_line, structured_seg in _structured_segments(segments):
        structured_by_line.setdefault(structured_line, set()).add(structured_seg)
    for line_index, (line_text, line_start, line_end) in enumerate(line_records):
        if line_start == line_end:
            continue
        structured_indices = structured_by_line.get(line_index, frozenset())
        for cell_text, cell_offset in _split_line_cells(segments[line_index], line_start, structured_indices):
            matches = list(_NON_WS.finditer(cell_text))
            if not matches:
                continue
            raw_tokens = [m.group() for m in matches]
            masked, fixed, position = _mask_markers(raw_tokens)
            masked_words = [OCRWord(text=t, bbox=[0.0, 0.0, 0.0, 0.0], conf=None, source="OCR") for t in masked]
            classify_line_words(masked_words)
            words = [masked_words[k] for k in position]
            for index, kind in fixed.items():
                words[index].critical = kind
            _join_grouped_heads(raw_tokens, words, fixed)
            for match, word in zip(matches, words):
                if word.critical is None:
                    continue
                token = match.group()
                lead = trail = 0
                if "|" in token.strip("|"):
                    # Edge pipes of a token with an intact internal pipe are cell delimiters, not value text.
                    lead, trail = len(token) - len(token.lstrip("|")), len(token) - len(token.rstrip("|"))
                span = _trim_critical_span(
                    token[lead:len(token) - trail], cell_offset + match.start() + lead, word.critical,
                )
                if span is not None and 0 <= span[0] < span[1] <= len(text):
                    found.add((span[0], span[1], word.critical))
    return [CriticalSpan(span=(start, end), kind=kind) for start, end, kind in sorted(found)]


def canonicalize_excluded_line_ids(
    excluded_line_ids: list[str],
    recognition: Recognition | None,
) -> list[str]:
    """Validate unique known recognition line IDs and return them in baseline offset order."""
    if not excluded_line_ids:
        return []
    if recognition is None or recognition.status in ("FAILED", "CANCELLED"):
        raise ReviewError(422, "OCR_INVALID_REQUEST")
    if len(set(excluded_line_ids)) != len(excluded_line_ids):
        raise ReviewError(422, "OCR_INVALID_REQUEST")
    excluded_set = set(excluded_line_ids)
    known_ids = {line.line_id for line in recognition.lines}
    if not excluded_set <= known_ids:
        raise ReviewError(422, "OCR_INVALID_REQUEST")
    return [line.line_id for line in recognition.lines if line.line_id in excluded_set]


def _filtered_baseline(
    recognition: Recognition,
    excluded_line_ids: list[str],
) -> tuple[list[Line], list[str]]:
    excluded = set(excluded_line_ids)
    lines: list[Line] = []
    texts: list[str] = []
    for line in recognition.lines:
        if line.line_id in excluded:
            continue
        start, end = line.span
        if not (0 <= start <= end <= len(recognition.text)):
            raise ReviewError(500, "PROCESSING_FAILED")
        lines.append(line)
        texts.append(recognition.text[start:end])
    return lines, texts


def build_provenance_runs(
    review_text: str,
    recognition: Recognition,
    excluded_line_ids: list[str],
) -> tuple[list[Run], bool, list[tuple[int, int]]]:
    """Compute line provenance runs, edit flag, and monotonic safe anchors against filtered baseline."""
    review_lines = _split_lines_with_spans(review_text)
    if recognition.status in ("FAILED", "CANCELLED"):
        runs = [
            Run(span=(start, end), kind="USER_EDITED")
            for _, start, end in review_lines
            if start < end
        ]
        return runs, True, []

    filtered_lines, baseline_texts = _filtered_baseline(recognition, excluded_line_ids)
    review_texts = [line_text for line_text, _, _ in review_lines]
    baseline_joined = "\n".join(baseline_texts)

    # Fast exact path: complete filtered baseline matches normalized review text identically.
    if (
        filtered_lines
        and review_text == baseline_joined
        and len(review_lines) == len(filtered_lines)
        and all(rt == bt and "\n" not in bt for rt, bt in zip(review_texts, baseline_texts))
    ):
        runs = []
        anchors: list[tuple[int, int]] = []
        for idx, (line_text, start, end) in enumerate(review_lines):
            if start == end:
                continue
            base_line = filtered_lines[idx]
            anchors.append((idx, idx))
            runs.append(Run(span=(start, end), kind=base_line.source, recognition_span=base_line.span))
        return runs, False, anchors

    # Unique exact line matches anchored monotonically with strict relative-order inversion rejection.
    base_counts = Counter(bt for bt in baseline_texts if bt and "\n" not in bt)
    review_counts = Counter(rt for rt in review_texts if rt)
    unique_base_pos = {
        bt: idx
        for idx, bt in enumerate(baseline_texts)
        if bt and "\n" not in bt and base_counts[bt] == 1
    }
    positions = [
        unique_base_pos[rt] if (rt and review_counts[rt] == 1 and rt in unique_base_pos) else -1
        for rt in review_texts
    ]

    ceiling = [len(filtered_lines)] * len(review_lines)
    next_min = len(filtered_lines)
    for j in range(len(review_lines) - 1, -1, -1):
        ceiling[j] = next_min
        if 0 <= positions[j] < next_min:
            next_min = positions[j]

    previous = -1
    anchors = []
    runs = []
    for j, (_, start, end) in enumerate(review_lines):
        pos = positions[j]
        is_anchor = pos >= 0 and pos > previous and pos < ceiling[j]
        if pos > previous:
            previous = pos
        if start == end:
            continue
        if is_anchor:
            base_line = filtered_lines[pos]
            anchors.append((pos, j))
            runs.append(Run(span=(start, end), kind=base_line.source, recognition_span=base_line.span))
        else:
            runs.append(Run(span=(start, end), kind="USER_EDITED"))

    is_edited = review_text != baseline_joined or any(run.kind == "USER_EDITED" for run in runs)
    return runs, is_edited, anchors


def build_edit_excerpts(
    review_text: str,
    recognition: Recognition,
    excluded_line_ids: list[str],
    *,
    max_excerpts: int = EDIT_EXCERPT_LIMIT,
    max_text_chars: int = EDIT_EXCERPT_TEXT_LIMIT,
    max_bytes: int = EDIT_EXCERPT_SIDE_MAX_BYTES,
) -> tuple[list[dict[str, Any]], bool, int]:
    """Diff windows between safe anchors; skip identical windows and enforce SPEC §3.1 bounds."""
    review_lines = _split_lines_with_spans(review_text)
    if recognition.status in ("FAILED", "CANCELLED"):
        filtered_lines: list[Line] = []
        baseline_texts: list[str] = []
        anchors: list[tuple[int, int]] = []
    else:
        filtered_lines, baseline_texts = _filtered_baseline(recognition, excluded_line_ids)
        _, _, anchors = build_provenance_runs(review_text, recognition, excluded_line_ids)

    boundaries = [(-1, -1), *anchors, (len(filtered_lines), len(review_lines))]
    excerpts: list[dict[str, Any]] = []
    truncated = False
    edited_line_count = 0
    used_bytes = 2  # JSON array brackets "[]"

    original_index = {line.line_id: index for index, line in enumerate(recognition.lines)}
    for (b_prev, a_prev), (b_next, a_next) in zip(boundaries, boundaries[1:]):
        base_win = filtered_lines[b_prev + 1 : b_next]
        base_texts = baseline_texts[b_prev + 1 : b_next]
        rev_win = review_lines[a_prev + 1 : a_next]
        rev_texts = [text for text, _, _ in rev_win]
        if base_texts == rev_texts:
            continue
        edited_line_count += max(len(base_win), len(rev_win))
        if len(excerpts) >= max_excerpts:
            truncated = True
            continue
        before = "\n".join(base_texts)
        after = "\n".join(rev_texts)
        # A span is emitted only when it identifies exactly the returned substring: the baseline window
        # must be contiguous in the recognition text (no excluded line inside), and truncation clips it.
        contiguous = all(
            original_index[b.line_id] + 1 == original_index[a.line_id] for b, a in zip(base_win, base_win[1:])
        )
        rec_span = (base_win[0].span[0], base_win[-1].span[1]) if base_win and contiguous else None
        tr_span = (rev_win[0][1], rev_win[-1][2]) if rev_win else None
        if len(before) > max_text_chars:
            before = before[:max_text_chars]
            truncated = True
            if rec_span is not None:
                rec_span = (rec_span[0], rec_span[0] + len(before))
        if len(after) > max_text_chars:
            after = after[:max_text_chars]
            truncated = True
            if tr_span is not None:
                tr_span = (tr_span[0], tr_span[0] + len(after))
        entry = {
            "recognition_span": rec_span,
            "transcript_span": tr_span,
            "before": before,
            "after": after,
        }
        entry_bytes = len(json.dumps(entry, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
        sep = 1 if excerpts else 0
        if used_bytes + sep + entry_bytes > max_bytes:
            truncated = True
            continue
        excerpts.append(entry)
        used_bytes += sep + entry_bytes

    return excerpts, truncated, edited_line_count


def _has_original_ocr_critical_word(recognition: Recognition | None) -> bool:
    if recognition is None or recognition.source != "OCR":
        return False
    return any(word.critical is not None for line in recognition.lines for word in line.words)


def _serialize_review(review: Review) -> bytes:
    return review.model_dump_json(exclude_none=False).encode("utf-8")


def _fit_review_size(
    base_kwargs: dict[str, Any],
    critical_spans: list[CriticalSpan],
    warning_codes: set[str],
) -> tuple[Review, bytes]:
    truncated = False
    spans = critical_spans
    if len(spans) > REVIEW_CRITICAL_SPAN_LIMIT:
        spans = spans[:REVIEW_CRITICAL_SPAN_LIMIT]
        truncated = True
    if truncated:
        warning_codes.add("OCR_CRITICAL_TOKEN_UNVERIFIED")
        warning_codes.add("OCR_WARNING_DETAILS_TRUNCATED")

    review = Review(**base_kwargs, critical_spans=spans, warning_codes=sorted(warning_codes))
    raw = _serialize_review(review)
    if len(raw) <= REVIEW_BYTES:
        return review, raw

    if not spans:
        raise ReviewError(422, "OCR_ARTIFACT_TOO_LARGE")

    # Coalesce omitted critical spans to page-level critical + truncation warnings without asserting omitted positions.
    coalesced_warnings = sorted(warning_codes | {"OCR_CRITICAL_TOKEN_UNVERIFIED", "OCR_WARNING_DETAILS_TRUNCATED"})
    empty_review = Review(**base_kwargs, critical_spans=[], warning_codes=coalesced_warnings)
    empty_raw = _serialize_review(empty_review)
    if len(empty_raw) > REVIEW_BYTES:
        raise ReviewError(422, "OCR_ARTIFACT_TOO_LARGE")

    low, high = 0, len(spans) - 1
    best_review, best_raw = empty_review, empty_raw
    while low <= high:
        mid = (low + high) // 2
        candidate = Review(**base_kwargs, critical_spans=spans[:mid], warning_codes=coalesced_warnings)
        candidate_raw = _serialize_review(candidate)
        if len(candidate_raw) <= REVIEW_BYTES:
            best_review, best_raw = candidate, candidate_raw
            low = mid + 1
        else:
            high = mid - 1
    return best_review, best_raw


def validate_review_invariants(
    review: Review,
    recognition: Recognition | None,
    retained_warning_codes: tuple[str, ...] = (),
) -> None:
    """Server-side invariant enforcement for bounds, ordering, source/revision consistency, and exact identity."""
    expected_rec_rev = recognition.recognition_revision if recognition is not None else None
    if review.recognition_revision != expected_rec_rev:
        raise ReviewError(500, "PROCESSING_FAILED")

    if review.warning_codes != sorted(set(review.warning_codes)):
        raise ReviewError(500, "PROCESSING_FAILED")
    if review.failed_attempt_warning_codes != sorted(set(review.failed_attempt_warning_codes)):
        raise ReviewError(500, "PROCESSING_FAILED")
    required_warnings = set(retained_warning_codes)
    if recognition is not None:
        required_warnings |= {w.code for w in recognition.warnings}
    if not required_warnings <= set(review.warning_codes):
        raise ReviewError(500, "PROCESSING_FAILED")

    if review.disposition in ("EXCLUDED", "UNREVIEWED", "CONFIRMED_BLANK"):
        if review.text or review.excluded_line_ids or review.provenance_runs or review.critical_spans:
            raise ReviewError(500, "PROCESSING_FAILED")
        return

    if not review.text.strip() or recognition is None:
        raise ReviewError(500, "PROCESSING_FAILED")

    excluded_set = set(review.excluded_line_ids)
    allowed_base = {
        line.span: line
        for line in recognition.lines
        if line.line_id not in excluded_set
    }

    prev_end = 0
    for run in review.provenance_runs:
        start, end = run.span
        if not (0 <= start < end <= len(review.text)) or start < prev_end:
            raise ReviewError(500, "PROCESSING_FAILED")
        if "\n" in review.text[start:end]:
            raise ReviewError(500, "PROCESSING_FAILED")
        prev_end = end
        if run.kind == "USER_EDITED":
            if run.recognition_span is not None:
                raise ReviewError(500, "PROCESSING_FAILED")
        else:
            if recognition.status in ("FAILED", "CANCELLED") or run.recognition_span is None:
                raise ReviewError(500, "PROCESSING_FAILED")
            rs, re_end = run.recognition_span
            if not (0 <= rs < re_end <= len(recognition.text)):
                raise ReviewError(500, "PROCESSING_FAILED")
            base_line = allowed_base.get(run.recognition_span)
            if base_line is None or base_line.source != run.kind:
                raise ReviewError(500, "PROCESSING_FAILED")
            if review.text[start:end] != recognition.text[rs:re_end]:
                raise ReviewError(500, "PROCESSING_FAILED")

    if len(review.critical_spans) > REVIEW_CRITICAL_SPAN_LIMIT:
        raise ReviewError(500, "PROCESSING_FAILED")
    prev_key: tuple[int, int, str] | None = None
    for cspan in review.critical_spans:
        start, end = cspan.span
        if not (0 <= start < end <= len(review.text)) or not review.text[start:end].strip():
            raise ReviewError(500, "PROCESSING_FAILED")
        key = (start, end, cspan.kind)
        if prev_key is not None and key <= prev_key:
            raise ReviewError(500, "PROCESSING_FAILED")
        prev_key = key


def validate_review_write_static(write: ReviewWrite) -> str:
    """Validate revision format, text controls/combining/NFC/length, and disposition payload rules."""
    validate_revision_token(write.recognition_revision)
    validate_revision_token(write.expected_review_revision)
    normalized = normalize_review_text(write.text)
    if write.disposition in ("EXCLUDED", "UNREVIEWED", "CONFIRMED_BLANK"):
        if normalized != "" or write.excluded_line_ids:
            raise ReviewError(422, "OCR_INVALID_REQUEST")
    elif not normalized.strip():
        raise ReviewError(422, "OCR_INVALID_REQUEST")
    return normalized


def build_review(
    write: ReviewWrite,
    *,
    review_revision: str,
    recognition: Recognition | None,
    retained_warning_codes: tuple[str, ...],
    failed_attempt_warning_codes: list[str],
) -> tuple[Review, bytes]:
    """Validate and materialize a canonical Review and its serialized UTF-8 JSON bytes."""
    normalized_text = validate_review_write_static(write)
    canonical_excluded = canonicalize_excluded_line_ids(write.excluded_line_ids, recognition)

    warning_codes: set[str] = set(retained_warning_codes)
    if recognition is not None:
        warning_codes.update(w.code for w in recognition.warnings)
    if _has_original_ocr_critical_word(recognition):
        warning_codes.add("OCR_CRITICAL_TOKEN_UNVERIFIED")

    if write.disposition == "CHECKED_AGAINST_IMAGE":
        if recognition is None:
            raise ReviewError(422, "OCR_INVALID_REQUEST")
        provenance_runs, is_edited, _ = build_provenance_runs(normalized_text, recognition, canonical_excluded)
        critical_spans = extract_critical_spans(normalized_text)
        if is_edited:
            warning_codes.add("OCR_USER_EDITED")
        if canonical_excluded:
            warning_codes.add("OCR_LINES_EXCLUDED")
    else:
        provenance_runs = []
        critical_spans = []
        if write.disposition == "EXCLUDED":
            warning_codes.add("OCR_PAGES_EXCLUDED")
        elif write.disposition == "CONFIRMED_BLANK":
            if recognition is None:
                raise ReviewError(422, "OCR_INVALID_REQUEST")
            if recognition.text != "":
                warning_codes.add("OCR_USER_EDITED")

    base_kwargs = {
        "recognition_revision": recognition.recognition_revision if recognition is not None else None,
        "review_revision": review_revision,
        "disposition": write.disposition,
        "text": normalized_text,
        "excluded_line_ids": canonical_excluded,
        "provenance_runs": provenance_runs,
        "failed_attempt_warning_codes": sorted(set(failed_attempt_warning_codes)),
    }
    review, raw = _fit_review_size(base_kwargs, critical_spans, warning_codes)
    validate_review_invariants(review, recognition, retained_warning_codes)
    return review, raw
