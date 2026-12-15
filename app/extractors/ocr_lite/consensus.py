"""Cross-check independent rasterizations of one page. Never consult the other document."""
import re

from app.extractors.ocr_lite.critical import critical_tokens


def _same_region(a, b):
    x, y, right, bottom = a
    u, v, end, base = b
    intersection = max(0, min(right, end) - max(x, u)) * max(0, min(bottom, base) - max(y, v))
    return intersection > 0.8 * max((right - x) * (bottom - y), (end - u) * (base - v))


def reconcile(primary, alternate, tie_break):
    """Accept a word only with two corroborating readings and matching line geometry.

    Keep every disputed line reviewable even after consensus. Avoid changing
    numeric fields, legal polarity, punctuation, identifiers or word boundaries.
    """
    from app.extractors.ocr_lite.service import DENY_WORDS, skeleton

    if len(primary) != len(alternate):
        return
    for i, (line, other) in enumerate(zip(primary, alternate)):
        if line["text"] == other["text"] or not _same_region(line["bbox"], other["bbox"]):
            continue
        line["disputed"] = True
        if len(tie_break) != len(primary) or not _same_region(line["bbox"], tie_break[i]["bbox"]):
            continue
        words, second, third = (item["text"].split() for item in (line, other, tie_break[i]))
        if len(words) != len(second) or len(words) != len(third):
            continue
        for j, (word, candidate, vote) in enumerate(zip(words, second, third)):
            if candidate != vote or word == candidate or min(len(word), len(candidate)) < 3:
                continue
            if critical_tokens(word) or critical_tokens(candidate):
                continue
            if any(w.casefold() in DENY_WORDS for w in re.findall(r"[^\W\d_]+", word + " " + candidate)):
                continue
            if skeleton(word) != skeleton(candidate):
                continue
            if [c for c in word if not c.isalpha()] != [c for c in candidate if not c.isalpha()]:
                continue
            line.setdefault("raw_text", line["text"])
            words[j] = candidate
        line["text"] = " ".join(words)
