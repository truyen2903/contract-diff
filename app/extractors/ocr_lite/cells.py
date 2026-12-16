"""Recognize ruled cells on one raster, preserving the literal text of each crop."""

from __future__ import annotations

from bisect import bisect_right
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from math import ceil, floor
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
MIN_COLUMNS = 2


def ruled_rows(image, dpi):
    """Return rows bounded by both directions of dark rule ink."""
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


def _runs(hits):
    # Half-open intervals of contiguous pixels (or blocks).
    edges = np.flatnonzero(np.diff(hits, prepend=False, append=False))
    return zip(edges[::2], edges[1::2])


def _normal_band(mask, radius):
    """Allow subpixel deskew error perpendicular to the stroke."""
    band = mask.copy()
    for shift in range(1, radius + 1):
        band[shift:] |= mask[:-shift]
        band[:-shift] |= mask[shift:]
    return band


def _horizontal_rules(mask, scale):
    """Locate local horizontal segments using overlapping blocks of rule ink."""
    height, width = mask.shape
    block = max(4, round(28 * scale))
    usable = width // block * block
    if usable < 7 * block:
        return []
    counts = mask[:, :usable].reshape(height, -1, block).sum(axis=2)
    # A pair of blocks can straddle a gap in dashed ruling. Requiring a
    # continuous chain of supported pairs rejects isolated text strokes.
    support = counts[:, 1:] + counts[:, :-1] >= .36 * 2 * block
    candidates = []
    for y in np.flatnonzero(support.sum(axis=1) >= 6):
        for start, stop in _runs(support[y]):
            if stop - start >= 6:
                candidates.append((y, start * block, (stop + 1) * block))
    if len(candidates) > 3000:
        return []
    # Keep the widest evidence where several neighboring scanlines show
    # fragments of the same rule. Recover its thickness within that strip.
    groups = []
    radius = max(1, round(3 * scale))
    for y, left, right in sorted(candidates, key=lambda item: item[1]-item[2]):
        same_rule = next((group for group in groups
                          if group[0]-radius <= y <= group[1]+radius
                          and min(right, group[3])-max(left, group[2]) > .5*(right-left)), None)
        if same_rule is None:
            groups.append([y, y+1, left, right])
        else:
            same_rule[0] = min(y, same_rule[0])
            same_rule[1] = max(y+1, same_rule[1])
    return sorted((top, bottom, left, right) for top, bottom, left, right in groups
                  if bottom-top <= 16*scale)


def _band_columns(vertical, top, bottom, scale):
    _, y0, left, right = top
    y1, _, left2, right2 = bottom
    padding = round(60 * scale)
    if y1-y0 < 14 * scale or abs(left-left2) > padding or abs(right-right2) > padding:
        return []
    x0, x1 = max(0, min(left, left2)-padding), min(vertical.shape[1], max(right, right2)+padding)
    band = vertical[y0:y1, x0:x1]
    coverage = band.mean(axis=0)
    # A border must recur throughout the row height. This rejects ascenders
    # and isolated specks even when they have high overall ink coverage.
    edges = np.linspace(0, len(band), 4, dtype=int)
    spans = np.logical_and.reduce([band[i:j].mean(axis=0) >= .20 for i, j in zip(edges, edges[1:])])
    columns = [(int(i)+x0, int(j)+x0) for i, j in _runs((coverage >= .39) & spans)
               if j-i <= 16 * scale]
    if len(columns) < 2 or abs(columns[0][0]-left) > padding or abs(columns[-1][1]-right) > padding:
        return []
    return columns


def _grid_rows(horizontal, vertical, dpi):
    scale = dpi / 300
    radius = max(1, round(scale))
    rules = _horizontal_rules(_normal_band(horizontal, radius), scale)
    if not 3 <= len(rules) <= 180:
        return []
    vertical = _normal_band(vertical.T, radius).T
    chains = []
    # Each segment connects to the next compatible segment with outer
    # vertical support. A wide blank gap splits consecutive tables.
    for index, top in enumerate(rules):
        for next_index in range(index+1, len(rules)):
            bottom = rules[next_index]
            overlap = min(top[3], bottom[3]) - max(top[2], bottom[2])
            if overlap < .78 * max(top[3]-top[2], bottom[3]-bottom[2]):
                continue
            columns = _band_columns(vertical, top, bottom, scale)
            if columns:
                adjacent = next((chain for chain in chains if chain[-1][1] == index), None)
                if adjacent is None:
                    chains.append([(index, next_index, columns)])
                else:
                    adjacent.append((index, next_index, columns))
            break

    rows = []
    tolerance = round(8 * scale)
    for chain in chains:
        if len(chain) < 2:
            continue
        # Recurring dividers define the table lattice. Snap coordinates to
        # the lattice but preserve a missing divider as a merged cell.
        tracks = []
        for band, (_, _, columns) in enumerate(chain):
            for left, right in columns:
                center = (left+right)/2
                for track in tracks:
                    if abs(center-track[0][1]) <= tolerance:
                        track.append((band, center, left, right))
                        break
                else:
                    tracks.append([(band, center, left, right)])
        tracks = sorted((track for track in tracks if len({item[0] for item in track}) >= 2),
                        key=lambda track: track[0][1])
        if not MIN_COLUMNS + 1 <= len(tracks) <= 25:
            continue
        for band, (top, bottom, columns) in enumerate(chain):
            dividers = [(int(median(item[2] for item in track)), int(median(item[3] for item in track)))
                        for track in tracks if any(item[0] == band for item in track)]
            if len(dividers) < 2 or (
                abs(dividers[0][0]-columns[0][0]) > tolerance
                or abs(dividers[-1][1]-columns[-1][1]) > tolerance
            ):
                continue
            y0, y1 = rules[top][1]+radius, rules[bottom][0]-radius
            boxes = [(a[1]+radius, y0, b[0]-radius, y1) for a, b in zip(dividers, dividers[1:])]
            if all(x1 > x0 and y1 > y0 for x0, y0, x1, y1 in boxes):
                rows.append(boxes)
    return sorted(rows, key=lambda row: (row[0][1], row[0][0])) if sum(map(len, rows)) <= MAX_CELLS else []


def table_grid(image, dpi):
    """Deskew once, then detect faint and dark rules in the same coordinate frame."""
    angle = skew_angle(ImageOps.autocontrast(image.reduce(2)), step=.125)
    if angle:
        image = image.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255)
    offset = max(2, round(6 * dpi / 300))
    gray = np.asarray(image, dtype=np.int16)
    dark = gray < 135
    rows = _grid_rows(dark | _thin_ink(gray, offset), dark | _thin_ink(gray.T, offset).T, dpi)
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


def _inside(box, bounds, margin):
    x0, y0, x1, y1 = bounds
    a, b, c, d = box
    return x0-margin <= a <= c <= x1+margin and y0-margin <= b <= d <= y1+margin


def _center_inside(box, bounds):
    x0, y0, x1, y1 = bounds
    a, b, c, d = box
    return x0 <= (a+c)/2 <= x1 and y0 <= (b+d)/2 <= y1


def _has_ink_outside(image, box, bounds, margin):
    """A deskewed word AABB can reach far beyond its actual ink."""
    if _inside(box, bounds, margin):
        return False
    x0, y0, x1, y1 = bounds
    a, b, c, d = box
    inner_left, inner_right = max(a, x0-margin), min(c, x1+margin)
    strips = [
        (a, b, min(c, inner_left), d), (max(a, inner_right), b, c, d),
        (inner_left, b, inner_right, min(d, y0-margin)),
        (inner_left, max(b, y1+margin), inner_right, d),
    ]
    return any(image.crop((floor(left), floor(top), ceil(right), ceil(bottom))).getextrema()[0] < 220
               for left, top, right, bottom in strips if left < right and top < bottom)


def _row_groups(rows, dpi):
    groups = []
    tolerance = 24*dpi/300
    for index, boxes in enumerate(rows):
        left, top, *_ = boxes[0]
        right = boxes[-1][2]
        for group in reversed(groups):
            previous = rows[group[-1]]
            if (abs(top-previous[0][3]) <= tolerance
                    and abs(left-previous[0][0]) <= tolerance and abs(right-previous[-1][2]) <= tolerance):
                group.append(index)
                break
        else:
            groups.append([index])
    return groups


def _page_words(entries, rows, group, margin):
    readings = defaultdict(list)
    for line, bbox, words in entries:
        text = line["text"].split()
        scores = line["word_confidences"]
        if len(text) != len(words) or len(scores) != len(words) or bbox[2]-bbox[0] < bbox[3]-bbox[1]:
            continue
        for value, box, score in zip(text, words, scores, strict=True):
            slots = [(r, c) for r in group for c, bounds in enumerate(rows[r])
                     if _center_inside(box, bounds) and _inside(box, bounds, margin)]
            if len(slots) == 1:
                readings[slots[0]].append({"text": value, "bbox": box, "word_confidences": [score]})
    return readings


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
    """Replace a fully read table region while preserving surrounding page OCR."""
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
        for (row, col), crop in [(item, crop) for item, crop in occupied.items() if item not in cells][:12]:
            if cutoff-time.monotonic() < .4:
                break
            path = directory / f"retry-{row}-{col}.png"
            crop.save(path, compress_level=1)
            try:
                reading = value_engine.recognize(str(path), min(dpi, CELL_DPI), remaining(cutoff))
            except (TimeoutError, OSError, RuntimeError):
                continue
            if reading:
                cells[row, col] = reading
        _reread_currency(cells, occupied, directory, value_engine, min(dpi, CELL_DPI), cutoff)

    result = [(line, from_source(line["bbox"]),
               [from_source(box) for box in line.get("_word_boxes", ())]) for line in original]
    readings_in_grid = []
    margin = 14*dpi/300
    for group in _row_groups(rows, dpi):
        bounds = (min(rows[r][0][0] for r in group), rows[group[0]][0][1],
                  max(rows[r][-1][2] for r in group), rows[group[-1]][0][3])
        hits = [entry for entry in result if _center_inside(entry[1], bounds)
                or any(_center_inside(box, bounds) for box in entry[2])]
        # The original recognizer can emit vertical lines on dashed tables.
        # Check the entire footprint before replacing its text as a unit.
        if any(_has_ink_outside(image, box, bounds, margin)
               for _, bbox, words in hits for box in (words or [bbox])):
            continue
        missing = [key for key in occupied if key[0] in group and key not in cells]
        if missing:
            fallback = _page_words(hits, rows, group, margin)
            if any(key not in fallback for key in missing):
                continue
            for key in missing:
                cells[key] = fallback[key]
        if not any((r, c) in cells for r in group for c in range(len(rows[r]))):
            continue
        result = [line for line in result if line not in hits]
        for index in group:
            boxes = rows[index]
            readings = [cells.get((index, col), []) for col in range(len(boxes))]
            if any(readings):
                line = _row_reading(readings, boxes)
                line["bbox"] = to_source(line["bbox"])
                line["cell_boxes"] = [to_source(box) for box in line["cell_boxes"]]
                readings_in_grid.append((group[0], line))
    if not readings_in_grid:
        return original
    blocks = defaultdict(list)
    for group_start, line in readings_in_grid:
        blocks[group_start].append(line)
    ordered = [[line] for line, _, _ in result] + list(blocks.values())
    ordered.sort(key=lambda block: (block[0]["bbox"][1], block[0]["bbox"][0]))
    return [line for block in ordered for line in block]
