"""Read the Vietnamese đồng sign when Tesseract mistakes its isolated glyph.

An amount alone cannot distinguish ₫ from a literal đ or another digit.
Require an đ-shaped bowl and ascender AND a separate, glyph-width lower bar.
Abstain on joined, tiny or skewed shapes. A separately underlined đ can
be visually identical to ₫. Keep such readings available for OCR review.
"""
from __future__ import annotations

import re
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from PIL import Image


_AMOUNT = re.compile(r"[+−-]?[0-9]+(?:[.,][0-9]+)*")
_CANDIDATE = re.compile(r"[đ4]([.,;:!?]?)")


def _dong(image: Image.Image, box: list[int]) -> bool:
    x, y, right, bottom = box
    w, h = right - x, bottom - y
    if not (0 <= x < right <= image.width and 0 <= y < bottom <= image.height
            and 18 <= h <= 256 and 0.3 * h <= w <= 1.3 * h):
        return False

    import numpy as np

    # Include the margins to reject a table rule or a continuous underline.
    pad = max(3, h // 8)
    if x < pad or right + pad > image.width:
        return False
    gray = np.asarray(image.crop((x - pad, y, right + pad, bottom)).convert("L"))
    dark, light = int(gray.min()), int(gray.max())
    if light - dark < 90:
        return False
    ink = gray < (dark + light) // 2
    word = ink[:, pad:-pad]
    # Cut off a trailing punctuation mark at the first blank column.
    cols = np.flatnonzero(word.any(axis=0))
    if not cols.size:
        return False
    stop = np.flatnonzero(np.diff(cols) > 1)
    left = int(cols[0])
    end = int(cols[stop[0] if stop.size else -1]) + 1
    glyph = word[:, left:end]
    rows = np.flatnonzero(glyph.any(axis=1))
    gaps = np.flatnonzero(np.diff(rows) > 1)
    if len(gaps) != 1:
        return False
    split = int(gaps[0])
    body = glyph[rows[0]:rows[split] + 1]
    bar = glyph[rows[split + 1]:rows[-1] + 1]
    height, width = body.shape
    if not (height >= 15 and 0.45 * height <= width <= height
            and len(bar) <= 0.17 * height and rows[split + 1] - rows[split] <= 0.28 * height):
        return False
    line = rows[split + 1] + bar.sum(axis=1).argmax()
    if (glyph[line].mean() < 0.8 or ink[line, :pad].any() or ink[line, -pad:].any()):
        return False
    # An ascender with a crossbar on the right, then two separated
    # upright strokes around the counter, finally a closed lower bowl.
    cross = body[:height // 3]
    widths = cross.sum(axis=1)
    peak = int(widths[:height // 4].argmax())
    if (not height * 0.06 <= peak <= height * 0.26
            or widths[peak] < width * 0.4
            or widths[peak + 1:].min() > widths[peak] * 0.7
            or cross[peak, :width // 4].any()):
        return False
    middle = body[height // 2:3 * height // 4]
    return bool(middle[:, :width // 3].any(axis=1).mean() >= 0.8
                and middle[:, 2 * width // 3:].any(axis=1).mean() >= 0.8
                and middle[:, 2 * width // 5:3 * width // 5].mean() <= 0.1
                and body[4 * height // 5:, width // 2].any())


def recover_currency(image: Image.Image, words: list[tuple[str, list[int]]]) -> list[str]:
    """Return one string per TSV word, preserving punctuation and amount text."""
    result = [text for text, _ in words]
    for i in range(1, len(words)):
        text, box = words[i]
        candidate = _CANDIDATE.fullmatch(text)
        if not candidate:
            continue
        preceding, previous = words[i - 1]
        gap = box[0] - previous[2]
        if (_AMOUNT.fullmatch(preceding) and 0 <= gap <= box[3] - box[1]
                and _dong(image, box)):
            result[i] = "₫" + candidate[1]
    return result
