"""Cross-version visual check of OCR readings (numpy + Pillow, no OpenCV).

Two scans of the same text are read independently by OCR, so identical ink can come back as two
different strings ("gấp" / "gắp"). Before the texts are compared, each word (or table cell) of one
version is located on the other version's page and the two image regions are compared directly.
When the ink matches within a small tolerance, both versions carry the same reading. When it does
not match, both readings are kept and the text comparison reports the change as before.

The ink test is built to keep small but meaningful marks: a lost comma, a tone mark, a minus sign or
a changed digit leaves an unmatched blob whose size is measured against the text height, while the
thin edge slivers left by a different resolution, JPEG quality or a slight skew are removed first.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

import numpy as np
from PIL import Image

# Rendering resolution of both pages for the ink test (pixels per inch).
DPI = 300
# Unmatched blob limit as a fraction of the squared glyph height (see ``glyph_height``). On 2,016
# synthetic minimal pairs (9-13 pt, 150-300 DPI, JPEG, skew, blur) 95% of identical pairs measure 0.0,
# while a changed digit measures 0.007-0.03 h² (median 0.017), so the limit sits well below that.
BLOB_LIMIT = 0.004
# Total unmatched ink limit as a fraction of the region's ink (identical pairs: 99th percentile 0.004).
TOTAL_LIMIT = 0.02
_TOL = 0.025


def _box_sum(mask: np.ndarray, ry: int, rx: int) -> np.ndarray:
    """Sum of ``mask`` over a (2ry+1) x (2rx+1) window centred on each pixel (zero padded)."""
    padded = np.pad(mask.astype(np.int32), ((ry + 1, ry), (rx + 1, rx)))
    integral = padded.cumsum(0).cumsum(1)
    h, w = mask.shape
    wy, wx = 2 * ry + 1, 2 * rx + 1
    return (integral[wy:wy + h, wx:wx + w] - integral[0:h, wx:wx + w]
            - integral[wy:wy + h, 0:w] + integral[0:h, 0:w])


def dilate(mask: np.ndarray, r: int) -> np.ndarray:
    if r <= 0:
        return mask.copy()
    return _box_sum(mask, r, r) > 0


def erode(mask: np.ndarray, ry: int, rx: int) -> np.ndarray:
    return _box_sum(mask, ry, rx) == (2 * ry + 1) * (2 * rx + 1)


def _otsu(values: np.ndarray) -> float:
    hist = np.bincount(values.ravel(), minlength=256).astype(np.float64)
    total = hist.sum()
    if total == 0:
        return 128.0
    levels = np.arange(256, dtype=np.float64)
    weight = hist.cumsum()
    mean = (hist * levels).cumsum()
    grand = mean[-1]
    between = (grand * weight - mean * total) ** 2 / np.maximum(weight * (total - weight), 1e-9)
    between[(weight == 0) | (weight == total)] = 0
    # Class 0 is values <= argmax; callers test value < threshold.
    return float(np.argmax(between)) + 0.5


def ink(gray: np.ndarray, height: float) -> np.ndarray:
    """Binary ink of a crop with ruling lines removed (True = ink)."""
    if gray.size == 0:
        return np.zeros(gray.shape, bool)
    low, high = np.percentile(gray, 2), np.percentile(gray, 98)
    if high - low < 48:  # flat crop: paper or a solid area only
        return np.zeros(gray.shape, bool)
    mask = gray < _otsu(gray)
    # Table rules and underlines: runs much longer than a glyph is wide or tall.
    span = max(9, int(round(1.6 * height)))
    if mask.shape[1] > 2 * span:
        rule = dilate(erode(mask, 0, span // 2), 1)
        mask &= ~_box_sum(rule, 0, span // 2).astype(bool)
    if mask.shape[0] > 2 * span:
        rule = dilate(erode(mask, span // 2, 0), 1)
        mask &= ~_box_sum(rule, span // 2, 0).astype(bool)
    return mask


def _components(mask: np.ndarray) -> list[int]:
    """Areas of 8-connected components (only for the sparse residue masks)."""
    ys, xs = np.nonzero(mask)
    if len(ys) == 0:
        return []
    seen = set()
    points = set(zip(ys.tolist(), xs.tolist()))
    areas = []
    for start in list(points):
        if start in seen:
            continue
        stack = [start]
        seen.add(start)
        area = 0
        while stack:
            y, x = stack.pop()
            area += 1
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    nxt = (y + dy, x + dx)
                    if nxt in points and nxt not in seen:
                        seen.add(nxt)
                        stack.append(nxt)
        areas.append(area)
    return areas


@dataclass
class InkMatch:
    same: bool
    blob: float      # largest unmatched blob / h²
    residue: float   # unmatched ink / ink
    ink: int


def _shifted(mask: np.ndarray, dy: int, dx: int) -> np.ndarray:
    out = np.zeros_like(mask)
    h, w = mask.shape
    if abs(dy) >= h or abs(dx) >= w:
        return out
    ys = slice(max(0, dy), min(h, h + dy))
    yd = slice(max(0, -dy), min(h, h - dy))
    xs = slice(max(0, dx), min(w, w + dx))
    xd = slice(max(0, -dx), min(w, w - dx))
    out[ys, xs] = mask[yd, xd]
    return out


def compare_ink(a: np.ndarray, b: np.ndarray, height: float) -> InkMatch:
    """Compare two binary crops of the same size showing (perhaps) the same text of ``height`` px."""
    total = int(a.sum() + b.sum())
    if total == 0:
        return InkMatch(True, 0.0, 0.0, 0)
    if a.sum() == 0 or b.sum() == 0:
        return InkMatch(False, 1.0, 1.0, total)
    reach = max(2, int(round(0.18 * height)))
    best, shift = -1, (0, 0)
    near_a = dilate(a, 1)
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            overlap = int((near_a & _shifted(b, dy, dx)).sum())
            if overlap > best:
                best, shift = overlap, (dy, dx)
    b = _shifted(b, *shift)
    tolerance = max(1, int(round(_TOL * height)))
    worst, residue = 0.0, 0
    for own, other in ((a, b), (b, a)):
        rest = own & ~dilate(other, tolerance)
        # Edge slivers from a different stroke weight are one or two pixels thick.
        rest &= dilate(erode(rest, 1, 1), 1)
        residue += int(rest.sum())
        areas = _components(rest)
        if areas:
            worst = max(worst, max(areas) / (height * height))
    share = residue / total
    return InkMatch(worst < BLOB_LIMIT and share < TOTAL_LIMIT, round(worst, 4), round(share, 4), total)


def glyph_height(a: np.ndarray, b: np.ndarray, height: float) -> float:
    """Height of the text itself in two ink crops.

    ``height`` is the line or cell box, which can be two or three times the glyphs (cell padding,
    line spacing). Blob limits measured against the box would let a changed digit or a tone mark
    pass as noise, so the limits use the ink's own vertical extent (5th-95th percentile of ink rows,
    which spans accents and descenders but not a stray speck)."""
    masks = []
    for m in (a, b):
        # Rules left in a short crop (a cell border spanning the crop) are not text.
        m = m & ~(m.sum(axis=0) > 0.5 * m.shape[0])[None, :] & ~(m.sum(axis=1) > 0.5 * m.shape[1])[:, None]
        if m.any():
            masks.append(m)
    if not masks:
        return height
    profile = sum(m.sum(axis=1) for m in masks).astype(np.float64)
    inked = profile > 0
    # Bands of inked rows, joined across the small gap between a letter and its tone mark; the band
    # with the most ink is the line being compared (partial lines above and below are cut off).
    gap = max(2, int(round(0.08 * height)))
    bands, start, last = [], None, None
    for y in np.nonzero(inked)[0]:
        if start is None or y - last > gap:
            if start is not None:
                bands.append((start, last))
            start = y
        last = y
    bands.append((start, last))
    lo, hi = max(bands, key=lambda band: profile[band[0]:band[1] + 1].sum())
    return float(min(height, max(hi - lo + 1, 0.3 * height, 8.0)))


def same_region(old: np.ndarray, new: np.ndarray, height: float) -> InkMatch:
    """Compare two grey crops (same size) chunk by chunk so a slight skew stays within reach."""
    a, b = ink(old, height), ink(new, height)
    height = glyph_height(a, b, height)
    width = a.shape[1]
    step = max(60, int(3 * height))
    if width <= int(1.5 * step):
        return compare_ink(a, b, height)
    results = []
    for start in range(0, width, step):
        end = min(width, start + step + int(0.3 * height))
        results.append(compare_ink(a[:, start:end], b[:, start:end], height))
    total = sum(item.ink for item in results)
    return InkMatch(all(item.same for item in results), max(item.blob for item in results),
                    round(sum(item.residue * item.ink for item in results) / max(total, 1), 4), total)


def crop(page: np.ndarray, box, pad: float) -> np.ndarray:
    """Crop ``box`` (pixels, x0 y0 x1 y1) grown by ``pad`` pixels, filling outside the page with paper."""
    x0, y0, x1, y1 = (int(math.floor(box[0] - pad)), int(math.floor(box[1] - pad)),
                      int(math.ceil(box[2] + pad)), int(math.ceil(box[3] + pad)))
    out = np.full((max(1, y1 - y0), max(1, x1 - x0)), 255, np.uint8)
    h, w = page.shape
    sy0, sx0, sy1, sx1 = max(0, y0), max(0, x0), min(h, y1), min(w, x1)
    if sy1 > sy0 and sx1 > sx0:
        out[sy0 - y0:sy1 - y0, sx0 - x0:sx1 - x0] = page[sy0:sy1, sx0:sx1]
    return out


def resize_to(gray: np.ndarray, shape) -> np.ndarray:
    if gray.shape == tuple(shape):
        return gray
    image = Image.fromarray(gray).resize((shape[1], shape[0]), Image.BILINEAR)
    return np.asarray(image)
