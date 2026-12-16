"""Cross-check independent rasterizations of one page. Never consult the other document."""
from bisect import bisect_left, bisect_right
from itertools import accumulate
import re
import unicodedata

from app.extractors.ocr_lite.critical import critical_tokens

# Combining Vietnamese tone marks (grave, acute, tilde, hook above, dot below).
_VIET_TONES = frozenset((0x0300, 0x0301, 0x0303, 0x0309, 0x0323))


def _tone_count(word: str) -> int:
    return sum(ord(ch) in _VIET_TONES for ch in unicodedata.normalize("NFD", word))


def _vowel_shape(word: str) -> str:
    """Strip only tone marks while preserving base letters, circumflex/breve/horn and đ."""
    return unicodedata.normalize(
        "NFC", "".join(ch for ch in unicodedata.normalize("NFD", word) if ord(ch) not in _VIET_TONES)
    ).casefold()


def _same_region(a, b):
    x, y, right, bottom = a
    u, v, end, base = b
    intersection = max(0, min(right, end) - max(x, u)) * max(0, min(bottom, base) - max(y, v))
    return intersection > 0.8 * max((right - x) * (bottom - y), (end - u) * (base - v))


def matching_lines(primary, alternate):
    """Match unique, mutually overlapping lines despite segmentation elsewhere."""
    ordered = sorted(alternate, key=lambda line: (line["bbox"][1] + line["bbox"][3]) / 2)
    centers = [(line["bbox"][1] + line["bbox"][3]) / 2 for line in ordered]
    pairs = []
    occurrences = {}
    ambiguous_ranges = [0] * (len(ordered) + 1)
    for line in primary:
        top, bottom = line["bbox"][1::2]
        start, end = bisect_left(centers, top), bisect_right(centers, bottom)
        # A long region overlapping many fragments is not a unique line.
        if end - start > 16:
            # Block these votes for other overlapping primary lines too.
            ambiguous_ranges[start] += 1
            ambiguous_ranges[end] -= 1
            pairs.append(None)
            continue
        matches = [
            i for i in range(start, end)
            if _same_region(line["bbox"], ordered[i]["bbox"])
        ]
        index = matches[0] if len(matches) == 1 else None
        pairs.append(index)
        for match in matches:
            occurrences[match] = occurrences.get(match, 0) + 1
    ambiguity = list(accumulate(ambiguous_ranges))
    return [
        ordered[i] if i is not None and occurrences[i] == 1 and not ambiguity[i] else None
        for i in pairs
    ]


def has_disagreements(primary, alternate):
    return any(
        other is not None and line["text"] != other["text"]
        for line, other in zip(primary, matching_lines(primary, alternate))
    )


def reconcile(primary, alternate, tie_break):
    """Accept a word only with two corroborating readings and matching line geometry.

    Keep every disputed line reviewable even after consensus. Avoid changing
    numeric fields, legal polarity, punctuation, identifiers or word boundaries.
    """
    from app.extractors.ocr_lite.service import DENY_WORDS, skeleton

    for line, other, final in zip(
        primary, matching_lines(primary, alternate), matching_lines(primary, tie_break)
    ):
        if other is None or line["text"] == other["text"]:
            continue
        line["disputed"] = True
        if final is None:
            continue
        words, second, third = (item["text"].split() for item in (line, other, final))
        if len(words) != len(second) or len(words) != len(third):
            continue
        for j, (word, candidate, vote) in enumerate(zip(words, second, third)):
            if candidate != vote or word == candidate:
                continue
            same_shape = _vowel_shape(word) == _vowel_shape(candidate)
            w_tones, c_tones = _tone_count(word), _tone_count(candidate)
            # In degraded Vietnamese scans, secondary passes frequently drop a faint tone
            # mark to zero tones (bồi->bôi, khẩn->khân). Never strip a single valid tone mark.
            if same_shape and w_tones == 1 and c_tones == 0:
                continue
            # Allow restoring a dropped tone mark on 2-letter words (tô->tổ, tê->tế) as well.
            is_tone_restore = same_shape and w_tones == 0 and c_tones == 1
            if min(len(word), len(candidate)) < (2 if is_tone_restore else 3):
                continue
            if critical_tokens(word) or critical_tokens(candidate):
                continue
            if any(w.casefold() in DENY_WORDS for w in re.findall(r"[^\W\d_]+", word + " " + candidate)):
                continue
            if skeleton(word) != skeleton(candidate):
                continue
            if [c for c in word if not c.isalpha()] != [c for c in candidate if not c.isalpha()]:
                continue
            if not _corroborated(line, other, final, j):
                continue
            line.setdefault("raw_text", line["text"])
            words[j] = candidate
        line["text"] = " ".join(words)


def _corroborated(primary, alternate, tie_break, word_index):
    """Both readings must support an edit at least as strongly as the original."""
    readings = [line.get("word_confidences") for line in (primary, alternate, tie_break)]
    if any(not scores or word_index >= len(scores) for scores in readings):
        return False
    first, second, third = (scores[word_index] for scores in readings)
    return min(second, third) >= first
