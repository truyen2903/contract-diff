"""Tesseract LSTM TSV và hai biến thể tiền xử lý."""

import csv
from itertools import groupby
import os
import subprocess
from tempfile import TemporaryDirectory
from pathlib import Path

from .common import line, run_cli


def tesseract_lines(path, dpi, lang="vie", psm=3):
    output = subprocess.check_output(
        ["tesseract", str(path), "stdout", "--oem", "1", "--dpi", str(dpi),
         "-l", lang, "--psm", str(psm), "tsv"],
        text=True, encoding="utf-8", env={**os.environ, "OMP_THREAD_LIMIT": "1"},
    )
    rows = csv.DictReader(output.splitlines(), delimiter="\t", quoting=csv.QUOTE_NONE)
    words = (row for row in rows if row["level"] == "5" and row["text"] and row["text"].strip())
    for _, group in groupby(words, lambda row: (row["block_num"], row["par_num"], row["line_num"])):
        group = list(group)
        boxes = []
        for word in group:
            x, y, w, h = (int(word[key]) for key in ("left", "top", "width", "height"))
            boxes.append((x, y, x + w, y + h))
        x0, y0, x1, y1 = zip(*boxes)
        yield line(" ".join(word["text"] for word in group), (min(x0), min(y0), max(x1), max(y1)),
                   sum(float(word["conf"]) for word in group) / (100 * len(group)))


def deskew(image, cv2, np):
    small = cv2.resize(image, None, fx=.5, fy=.5, interpolation=cv2.INTER_AREA)
    _, ink = cv2.threshold(small, 0, 255, cv2.THRESH_BINARY_INV | cv2.THRESH_OTSU)
    h, w = small.shape
    scores = []
    for angle in np.arange(-3.5, 3.51, .25):
        transform = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
        projected = cv2.warpAffine(ink, transform, (w, h), flags=cv2.INTER_NEAREST)
        scores.append(float(np.square(np.diff(projected.sum(axis=1, dtype=np.float64))).sum()))
    best = int(np.argmax(scores))
    angle = (best - 14) / 4 if scores[best] > 1.03 * scores[14] else 0
    h, w = image.shape
    matrix = cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1)
    corrected = cv2.warpAffine(image, matrix, (w, h), flags=cv2.INTER_CUBIC,
                               borderValue=int(np.median(image[0])))
    return corrected, cv2.invertAffineTransform(matrix)


def preprocess(path, dpi, method):
    import cv2
    import numpy as np

    cv2.setNumThreads(4)
    image = cv2.imread(str(path), cv2.IMREAD_GRAYSCALE)
    if image is None:
        raise ValueError(f"Không đọc được ảnh {path}")
    factor = max(1, 300 / dpi)
    enlarged = cv2.resize(image, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
    corrected, inverse = deskew(enlarged, cv2, np)
    if method == "otsu":
        _, binary = cv2.threshold(corrected, 0, 255, cv2.THRESH_BINARY | cv2.THRESH_OTSU)
    else:
        mean = cv2.boxFilter(corrected, cv2.CV_32F, (41, 41))
        squares = cv2.sqrBoxFilter(corrected, cv2.CV_32F, (41, 41))
        deviation = np.sqrt(np.maximum(0, squares - mean ** 2))
        threshold = mean * (1 + .2 * (deviation / 128 - 1))
        binary = np.where(corrected > threshold, 255, 0).astype(np.uint8)

    def map_box(box):
        x0, y0, x1, y1 = box
        points = np.array([(x0, y0, 1), (x0, y1, 1), (x1, y0, 1), (x1, y1, 1)])
        points = (points @ inverse.T) / factor
        low = np.maximum(0, points.min(axis=0))
        high = np.minimum(image.shape[::-1], points.max(axis=0))
        return [*low, *high]

    return binary, map_box


def recognize(args):
    if args.preprocess is None:
        yield from tesseract_lines(args.image, args.dpi, args.lang, args.psm)
        return
    import cv2

    image, map_box = preprocess(args.image, args.dpi, args.preprocess)
    with TemporaryDirectory() as folder:
        path = Path(folder) / "page.png"
        if not cv2.imwrite(str(path), image):
            raise OSError(f"Không ghi được ảnh {path}")
        for entry in tesseract_lines(path, max(300, args.dpi), args.lang, args.psm):
            yield line(entry["text"], map_box(entry["bbox"]), entry["conf"])


def configure(parser):
    parser.add_argument("--lang", choices=("vie", "vie+eng"), default="vie")
    parser.add_argument("--psm", choices=(3, 6), type=int, default=3)
    parser.add_argument("--preprocess", choices=("otsu", "sauvola"))


def engine_name(args):
    suffix = f"-{args.preprocess}" if args.preprocess else ""
    return f"tess-{args.lang.replace('+', '-')}-psm{args.psm}{suffix}"


if __name__ == "__main__":
    run_cli(engine_name, recognize, configure)
