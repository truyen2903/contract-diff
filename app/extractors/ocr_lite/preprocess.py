"""Adaptive page clean-up for hard scans: deskew and Sauvola binarization (numpy + Pillow, no OpenCV).

Used as a fallback when the plain reading of a page is empty or very weak (heavy noise, low contrast,
skew). Boxes recognized on the cleaned image are mapped back to the original page pixels.
Adapted from the benchmark adapter in experiments/ocr_bench/engines/tesseract.py (window 41, k = 0.2).
"""

from __future__ import annotations

import math

import numpy as np
from PIL import Image


def _box_mean(values: np.ndarray, window: int) -> np.ndarray:
    pad = window // 2
    padded = np.pad(values, pad + 1, mode="edge").astype(np.float64)
    integral = padded.cumsum(0).cumsum(1)
    h, w = values.shape
    top, left = 0, 0
    a = integral[top + window: top + window + h, left + window: left + window + w]
    b = integral[top: top + h, left + window: left + window + w]
    c = integral[top + window: top + window + h, left: left + w]
    d = integral[top: top + h, left: left + w]
    return (a - b - c + d) / (window * window)


def sauvola(image: Image.Image, window: int = 41, k: float = 0.2) -> Image.Image:
    gray = np.asarray(image.convert("L"), dtype=np.float32)
    mean = _box_mean(gray, window)
    squares = _box_mean(gray * gray, window)
    deviation = np.sqrt(np.maximum(0.0, squares - mean * mean))
    threshold = mean * (1 + k * (deviation / 128.0 - 1))
    return Image.fromarray(np.where(gray > threshold, 255, 0).astype(np.uint8))


def skew_angle(image: Image.Image, limit: float = 3.5, step: float = 0.25) -> float:
    """Angle (degrees) that maximizes the row-profile sharpness of the ink, searched in ±limit."""
    small = image.convert("L").reduce(2)
    ink = Image.fromarray(np.where(np.asarray(small) < 128, 255, 0).astype(np.uint8))
    scores = []
    angles = [i * step for i in range(-int(limit / step), int(limit / step) + 1)]
    for angle in angles:
        rotated = np.asarray(ink.rotate(angle, resample=Image.NEAREST, fillcolor=0), dtype=np.float32)
        profile = rotated.sum(axis=1)
        scores.append(float(np.square(np.diff(profile)).sum()))
    zero = angles.index(0.0)
    best = int(np.argmax(scores))
    return angles[best] if scores[best] > 1.03 * scores[zero] else 0.0


def clean_page(image: Image.Image, dpi: int):
    """Return (cleaned image, map_box) where map_box maps a box on the cleaned image back to ``image``."""
    gray = image.convert("L")
    factor = max(1.0, 300.0 / dpi)
    if factor > 1:
        gray = gray.resize((round(gray.width * factor), round(gray.height * factor)), Image.BICUBIC)
    smooth = sauvola(gray)
    angle = skew_angle(smooth)
    if angle:
        background = int(np.median(np.asarray(gray)[0]))
        gray = gray.rotate(angle, resample=Image.BICUBIC, fillcolor=background)
        smooth = sauvola(gray)
    cx, cy = gray.width / 2, gray.height / 2
    radians = math.radians(angle)
    cos, sin = math.cos(radians), math.sin(radians)

    def to_source(x: float, y: float) -> tuple[float, float]:
        # Pillow rotates counter-clockwise by ``angle``; undo it, then undo the upscale.
        dx, dy = x - cx, y - cy
        sx = cx + dx * cos - dy * sin
        sy = cy + dx * sin + dy * cos
        return sx / factor, sy / factor

    def map_box(box):
        x0, y0, x1, y1 = box
        points = [to_source(x, y) for x, y in ((x0, y0), (x0, y1), (x1, y0), (x1, y1))]
        xs = [p[0] for p in points]
        ys = [p[1] for p in points]
        return [max(0.0, min(xs)), max(0.0, min(ys)), min(image.width, max(xs)), min(image.height, max(ys))]

    return smooth, map_box, angle
