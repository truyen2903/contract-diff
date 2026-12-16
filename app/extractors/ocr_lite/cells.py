"""Recognize ruled cells on one raster, preserving the literal text of each crop."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
import tempfile
import re
import time

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from app.extractors.ocr_lite.limits import remaining
from app.extractors.ocr_lite.critical import CURRENCIES, critical_tokens
from app.extractors.ocr_lite.preprocess import rotate_box_mapper, skew_angle


MAX_CELLS = 480
CELL_DPI = 225
MAX_BATCH_HEIGHT = 3000
MIN_COLUMNS = 3


def _thin_runs(projection, threshold, max_thickness):
    hits = np.flatnonzero(projection >= threshold)
    return [
        (int(run[0]), int(run[-1]) + 1)
        for run in np.split(hits, np.flatnonzero(np.diff(hits) > 1) + 1)
        if 0 < len(run) <= max_thickness
    ]


def _vertical_rules(dark, y0, y1, scale, coverage=.78):
    runs = _thin_runs(dark[y0:y1].mean(0), coverage, round(14 * scale))
    rules = []
    for left, right in runs:
        if rules and left - rules[-1][1] < 24 * scale:
            before, after = rules[-1]
            if dark[y0:y1, left:right].mean() > dark[y0:y1, before:after].mean():
                rules[-1] = (left, right)
        else:
            rules.append((left, right))
    return rules


def ruled_rows(image, dpi):
    """Return rows bounded by observed horizontal and vertical ink."""
    dark = np.asarray(image) < 135
    return _grid_rows(dark, dark, dpi)


def _thin_ink(gray, offset):
    """Pixels darker than their surroundings on both sides of a thin stroke."""
    mask = np.zeros(gray.shape, dtype=bool)
    center = gray[offset:-offset]
    mask[offset:-offset] = (center < 235) & (
        center + 9 < np.minimum(gray[:-2*offset], gray[2*offset:])
    )
    return mask


def _grid_rows(horizontal, vertical, dpi, faint=False):
    scale = dpi / 300
    height, width = horizontal.shape
    rules = _thin_runs(horizontal.mean(1), .24 if faint else .37, round(16 * scale))
    if not 5 <= len(rules) <= 100:
        return []
    bands = []
    for top, bottom in zip(rules, rules[1:]):
        y0, y1 = top[1], bottom[0]
        if not 18 * scale <= y1-y0 <= height * (.26 if faint else .15):
            continue
        columns = _vertical_rules(vertical, y0, y1, scale, .54 if faint else .78)
        if not MIN_COLUMNS + 1 <= len(columns) <= 25:
            continue
        x0, x1 = columns[0][0], columns[-1][1]
        if x1 - x0 < width * (.32 if faint else .45):
            continue
        if faint:
            margin = max(1, round(3 * scale))
            supports = [horizontal[max(0, start-margin):end+margin, x0:x1].any(axis=0).mean()
                        for start, end in (top, bottom)]
        else:
            supports = [horizontal[start:end, x0:x1].mean() for start, end in (top, bottom)]
        if min(supports) < (.55 if faint else .66):
            continue
        bands.append((y0, y1, columns))

    rows = []
    inset = max(1, round(2 * scale))
    cell_count = 0
    for index, (y0, y1, columns) in enumerate(bands):
        if faint:
            # Each proposed boundary needs ink in this band and support in
            # nearby bands. Repeated text stems alone cannot bound a row.
            neighbors = [other for j, (start, end, other) in enumerate(bands)
                         if j != index and abs(index-j) <= 3
                         and max(start-y1, y0-end) <= height * .13]
            tolerance = 8 * scale
            columns = [
                (left, right) for left, right in columns
                if sum(any(abs(left-a) <= tolerance for a, _ in group) for group in neighbors) >= 2
            ]
            if len(columns) < MIN_COLUMNS + 1 or columns[-1][1] - columns[0][0] < width * .32:
                continue
        boxes = [(left[1]+inset, y0+inset, right[0]-inset, y1-inset)
                 for left, right in zip(columns, columns[1:])]
        if any(box[2] <= box[0] or box[3] <= box[1] for box in boxes):
            continue
        cell_count += len(boxes)
        if cell_count > MAX_CELLS:
            return []
        rows.append(boxes)
    return rows if len(rows) >= 4 else []


def table_grid(image, dpi):
    """Find a grid and the two coordinate maps for its OCR raster."""
    source = image
    rows = ruled_rows(image, dpi)
    angle = 0.0
    if not rows:
        angle = skew_angle(image.reduce(2), step=.125)
        if angle:
            image = image.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255)
            rows = ruled_rows(image, dpi)
        if not rows:
            offset = max(2, round(6 * dpi / 300))

            def faint_grid(raster):
                gray = np.asarray(raster, dtype=np.int16)
                return _grid_rows(_thin_ink(gray, offset), _thin_ink(gray.T, offset).T, dpi, faint=True)

            rows = faint_grid(image)
            if not rows and angle:
                rows = faint_grid(source)
                image, angle = source, 0.0
    return image, rows, rotate_box_mapper(image, angle), rotate_box_mapper(image, -angle)


def _crop(image, box, dpi):
    crop = image.crop(box)
    ink = crop.point(lambda value: 255 if value < 160 else 0).getbbox()
    if ink is None:
        return None
    crop = ImageOps.expand(crop.crop(ink), border=4, fill=255)
    scale = min(1.0, CELL_DPI / dpi)
    size = max(1, round(crop.width*scale)), max(1, round(crop.height*scale))
    return crop.resize(size, Image.Resampling.LANCZOS)


def _batches(crops):
    batch = []
    height = 14
    for key, image in crops:
        if batch and (len(batch) == 24 or height + image.height + 25 > MAX_BATCH_HEIGHT):
            yield batch
            batch = []
            height = 14
        batch.append((key, image))
        height += image.height + 25
    if batch:
        yield batch


def _read_batch(batch, index, directory, engine, dpi, deadline, soften=False):
    origins = []
    y = 14
    for cell, crop in batch:
        origins.append((cell, y, y + crop.height))
        y += crop.height + 25
    width = max(crop.width for _, crop in batch) + 24
    if width * y > 4_000_000:
        return {}
    with Image.new("L", (width, y), 255) as canvas:
        for (_, crop), (_, top, _) in zip(batch, origins):
            if soften:
                crop = crop.filter(ImageFilter.GaussianBlur(.55)).point(_CELL_TONE)
            canvas.paste(crop, (12, top))
        file = directory / f"batch-{index}.png"
        canvas.save(file, compress_level=1)
    tops = [top for _, top, _ in origins]
    cells = defaultdict(list)
    for line in engine.recognize(str(file), dpi, remaining(deadline)):
        _, y0, _, y1 = line["bbox"]
        slot = bisect_right(tops, (y0+y1)/2) - 1
        if slot >= 0:
            key, top, bottom = origins[slot]
            if top <= y0 and y1 <= bottom:
                cells[key].append(line)
    return cells


_CELL_TONE = [round(255 * (value/255)**2) for value in range(256)]
_CURRENCY_BOUNDARY = re.compile(rf"(?<=[{CURRENCIES}])(?=[0-9])|(?<=[0-9])(?=[{CURRENCIES}])")
_CURRENCY = re.compile(rf"[{CURRENCIES}]")


def _reread_currency(cells, crops, directory, engine, dpi, cutoff):
    """Read currency glyphs in isolation, keeping every protected token."""
    candidates = []
    for key, lines in cells.items():
        if len(lines) == 1 and _CURRENCY.search(lines[0]["text"]) and lines[0]["confidence"] < .90:
            candidates.append(key)
    for key in candidates[:12]:
        if cutoff - time.monotonic() < .4:
            break
        row, col = key
        file = directory / f"value-{row}-{col}.png"
        crops[key].save(file, compress_level=1)
        first = cells[key][0]
        try:
            reading = engine.recognize(str(file), dpi, remaining(cutoff))
        except (TimeoutError, OSError, RuntimeError):
            continue
        if len(reading) != 1:
            continue
        second = reading[0]
        if (critical_tokens(first["text"]) == critical_tokens(second["text"])
                and second["confidence"] > max(.75, first["confidence"] + .05)
                and not any(c.isalpha() for c in first["text"] + second["text"])):
            if first["text"] != second["text"]:
                second["raw_text"] = first["text"]
            cells[key] = reading


def _intersects(row, box):
    a, b, c, d = box
    x0, y0 = row[0][:2]
    x1, y1 = row[-1][2:]
    return x0-6 <= (a+c)/2 <= x1+6 and y0-3 <= (b+d)/2 <= y1+3


def _within_row(row, bbox):
    x0, y0, x1, y1 = bbox
    return (x0 >= row[0][0]-12 and x1 <= row[-1][2]+12
            and y0 >= row[0][1]-12 and y1 <= row[-1][3]+12)


def _row_reading(readings, boxes):
    ordered = [sorted(lines, key=lambda line: (line["bbox"][1], line["bbox"][0])) for lines in readings]
    levels = [score for lines in ordered for line in lines for score in line["word_confidences"]]
    raw = "\t".join(" ".join(line.get("raw_text", line["text"]) for line in lines) for lines in ordered)
    text = "\t".join(" ".join(_CURRENCY_BOUNDARY.sub(" ", line["text"]) for line in lines) for lines in ordered)
    return {
        "text": text,
        **({"raw_text": raw} if raw != text else {}),
        "bbox": [*boxes[0][:2], *boxes[-1][2:]],
        "cell_boxes": boxes,
        "confidence": sum(levels) / len(levels) if levels else 0.0,
        "word_confidences": levels,
        "disputed": raw != text or min(levels, default=0.0) < .8,
    }


def read_table(source, dpi, original, engine, value_engine, deadline):
    """Keep any row with unread ink on the existing whole-page OCR path."""
    if not 240 <= dpi <= 360 or remaining(deadline) < 12:
        return original
    image, rows, to_source, from_source = table_grid(source, dpi)
    if not rows:
        return original
    # Keep time available for the existing verifier and page IPC.
    cutoff = min(time.monotonic() + 8, deadline - 8)
    occupied = {}
    for row, boxes in enumerate(rows):
        for col, box in enumerate(boxes):
            crop = _crop(image, box, dpi)
            if crop is not None:
                occupied[row, col] = crop
    if not occupied:
        return original
    # Small glyphs and punctuation lose detail if smoothed. Reinforce light
    # strokes only when the typical crop retains enough pixels after scaling.
    soften = median(crop.height for crop in occupied.values()) >= 31
    with tempfile.TemporaryDirectory(prefix="cd-ocr-cells-") as temp:
        directory = Path(temp)
        batches = list(_batches(occupied.items()))

        def run(index_batch):
            index, batch = index_batch
            return _read_batch(batch, index, directory, engine, min(dpi, CELL_DPI), cutoff, soften)

        cells = {}
        try:
            with ThreadPoolExecutor(max_workers=3) as pool:
                for batch in pool.map(run, enumerate(batches)):
                    cells.update(batch)
        except (TimeoutError, OSError, RuntimeError):
            return original
        _reread_currency(cells, occupied, directory, value_engine, min(dpi, CELL_DPI), cutoff)

    result = [(line, from_source(line["bbox"]),
               [from_source(box) for box in line.get("_word_boxes", ())]) for line in original]
    readings_in_grid = []
    for index, boxes in enumerate(rows):
        # If a nonempty crop wasn't read, preserve all existing lines of the row.
        readings = [cells.get((index, col), []) for col in range(len(boxes))]
        if not any(readings) or any((index, col) in occupied and not lines for col, lines in enumerate(readings)):
            continue
        # Lines touching a row but extending out of it may carry other text.
        hits = [entry for entry in result if _intersects(boxes, entry[1])
                or any(_intersects(boxes, box) for box in entry[2])]
        if any(not all(_within_row(boxes, word) and (not words or _intersects(boxes, word))
                       for word in (words or [bbox])) for _, bbox, words in hits):
            continue
        result = [line for line in result if line not in hits]
        line = _row_reading(readings, boxes)
        line["bbox"] = to_source(line["bbox"])
        line["cell_boxes"] = [to_source(box) for box in line["cell_boxes"]]
        readings_in_grid.append(line)
    if not readings_in_grid:
        return original
    return sorted([line for line, _, _ in result] + readings_in_grid,
                  key=lambda line: (line["bbox"][1], line["bbox"][0]))
