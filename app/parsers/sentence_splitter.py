"""Internal linear wrap-invariant Vietnamese sentence splitter (M4 §2.2, zero wire bytes)."""

import re
from collections.abc import Sequence


_VI_ABBREVIATIONS = frozenset({
    "tp.", "q.", "p.", "tnhh.", "cp.", "v.v.", "stt.", "số.",
    "mr.", "ms.", "mrs.", "dr.", "qđ.", "nđ.", "tt.", "blds.",
})
_DOT_DATE = re.compile(r"\b\d{1,2}\.\d{1,2}\.\d{2,4}\b")
_LINE_START_LABEL = re.compile(
    r"^[ \t]*(?:(?:Điều|ĐIỀU|Khoản|KHOẢN|Mục|MỤC)[ \t]+(?:[0-9]+[a-zA-Z]?|[IVXLCDM]+)|[0-9]+(?:\.[0-9]+)*|[a-zđ])\."
)


def _is_dot_inside_date(text: str, dot_idx: int, date_spans: list[tuple[int, int]]) -> bool:
    for s, e in date_spans:
        if s <= dot_idx < e:
            return True
        if s > dot_idx:
            break
    return False


def _is_abbrev_dot(text: str, dot_idx: int) -> bool:
    if dot_idx >= 1 and text[dot_idx - 1:dot_idx + 3].lower() == "v.v.":
        return True
    if dot_idx >= 3 and text[dot_idx - 3:dot_idx + 1].lower() == "v.v.":
        return True
    start = dot_idx
    while start > 0 and text[start - 1].isalpha():
        start -= 1
    return start < dot_idx and text[start:dot_idx + 1].lower() in _VI_ABBREVIATIONS


def _is_line_start_label_dot(text: str, para_start: int, dot_idx: int) -> bool:
    """Suppress sentence break ONLY when the dot closes a numbering label at start of paragraph/line."""
    line_start = text.rfind("\n", para_start, dot_idx)
    line_start = para_start if line_start == -1 else line_start + 1
    m = _LINE_START_LABEL.match(text, line_start)
    return m is not None and m.end() - 1 == dot_idx


def _trim_span(text: str, start: int, end: int) -> tuple[int, int] | None:
    while start < end and text[start].isspace():
        start += 1
    while end > start and text[end - 1].isspace():
        end -= 1
    return (start, end) if start < end else None


def segment_sentences(
    own_text: str,
    body_offset: int = 0,
    paragraph_boundaries: Sequence[int] = (),
) -> list[tuple[int, int]]:
    """Split own_text[body_offset:] into wrap-invariant sentence spans (start, end).

    Treats physical newlines inside a paragraph as whitespace, breaks strictly on
    paragraph_boundaries and true sentence terminators (., !, ?, ...), while
    excluding decimals, dot-dates, Vietnamese abbreviations, and line-start labels.
    Mid-sentence references like '... Điều 5. Bên B ...' split cleanly at the period.
    """
    n = len(own_text)
    if body_offset >= n:
        return []
    cuts = [body_offset]
    for b in paragraph_boundaries:
        if body_offset < b < n and b > cuts[-1]:
            cuts.append(b)
    cuts.append(n)

    date_spans = [m.span() for m in _DOT_DATE.finditer(own_text, body_offset)]
    sentences: list[tuple[int, int]] = []
    for p_idx in range(len(cuts) - 1):
        p_start, p_end = cuts[p_idx], cuts[p_idx + 1]
        cur_start = p_start
        i = p_start
        while i < p_end:
            ch = own_text[i]
            is_term = False
            if ch in "!?…":
                is_term = True
            elif ch == ".":
                # Ellipsis "..." terminates at its final dot
                if i + 1 < p_end and own_text[i + 1] == ".":
                    i += 1
                    continue
                if (
                    i > p_start
                    and i + 1 < p_end
                    and own_text[i - 1].isdigit()
                    and own_text[i + 1].isdigit()
                ):
                    is_term = False
                elif _is_dot_inside_date(own_text, i, date_spans):
                    is_term = False
                elif _is_abbrev_dot(own_text, i):
                    is_term = False
                elif _is_line_start_label_dot(own_text, p_start, i):
                    is_term = False
                else:
                    # Must be followed by end-of-paragraph, whitespace, or closing quote/paren + whitespace/end
                    nxt = i + 1
                    while nxt < p_end and own_text[nxt] in ")]\"'”’»":
                        nxt += 1
                    is_term = (nxt == p_end) or own_text[nxt].isspace()
            if is_term:
                end = i + 1
                while end < p_end and own_text[end] in ")]\"'”’»":
                    end += 1
                span = _trim_span(own_text, cur_start, end)
                if span is not None:
                    sentences.append(span)
                cur_start = end
                i = end
                continue
            i += 1
        tail = _trim_span(own_text, cur_start, p_end)
        if tail is not None:
            sentences.append(tail)
    return sentences
