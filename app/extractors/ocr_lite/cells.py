"""Recognize ruled cells on one raster, preserving the literal text of each crop."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from math import ceil, floor
from pathlib import Path
from statistics import median
import tempfile
import re
import time
import unicodedata

import numpy as np
from PIL import Image, ImageFilter, ImageOps

from app.extractors.ocr_lite.limits import remaining
from app.extractors.ocr_lite.critical import CURRENCIES, critical_tokens
from app.extractors.ocr_lite.preprocess import rotate_box_mapper, skew_angle


MAX_CELLS = 480
CELL_DPI = 225
MAX_BATCH_HEIGHT = 3000
MIN_COLUMNS = 2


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


def _dark_projected_rows(image, dpi):
    dark = np.asarray(image) < 135
    return _projected_rows(dark, dark, dpi)


def _projected_rows(horizontal, vertical, dpi, faint=False):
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
        if not 4 <= len(columns) <= 25:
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
            if len(columns) < 4 or columns[-1][1] - columns[0][0] < width * .32:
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


def _projected_grid(image, dpi):
    """Find a grid and the two coordinate maps for its OCR raster."""
    source = image
    rows = _dark_projected_rows(image, dpi)
    angle = 0.0
    if not rows:
        angle = skew_angle(image.reduce(2), step=.125)
        if angle:
            image = image.rotate(angle, Image.Resampling.BICUBIC, fillcolor=255)
            rows = _dark_projected_rows(image, dpi)
        if not rows:
            offset = max(2, round(6 * dpi / 300))

            def faint_grid(raster):
                gray = np.asarray(raster, dtype=np.int16)
                return _projected_rows(_thin_ink(gray, offset), _thin_ink(gray.T, offset).T, dpi, faint=True)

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


def _page_words(entries, rows, margin):
    readings = defaultdict(list)
    unassigned = []
    for line, bbox, words in entries:
        text = line["text"].split()
        scores = line["word_confidences"]
        if len(text) != len(words) or len(scores) != len(words) or bbox[2]-bbox[0] < bbox[3]-bbox[1]:
            unassigned.extend(text)
            continue
        for value, box, score in zip(text, words, scores, strict=True):
            slots = [(r, c) for r, cells in enumerate(rows) for c, bounds in enumerate(cells)
                     if _center_inside(box, bounds) and _inside(box, bounds, margin)]
            if len(slots) == 1:
                readings[slots[0]].append({"text": value, "bbox": box, "word_confidences": [score]})
            else:
                unassigned.append(value)
    return readings, unassigned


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


def _read_cells(image, rows, dpi, engine, value_engine, cutoff, *, retry=False):
    occupied = {}
    for row, boxes in enumerate(rows):
        for col, box in enumerate(boxes):
            crop = _crop(image, box, dpi)
            if crop is not None:
                occupied[row, col] = crop
    if not occupied:
        return {}, {}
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
            return occupied, {}
        missing = [key for key in occupied if key not in cells] if retry else []
        for row, col in missing[:12]:
            crop = occupied[row, col]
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

    return occupied, cells


def _mapped_entries(lines, from_source):
    return [(line, from_source(line["bbox"]), [from_source(box) for box in line.get("_word_boxes", ())])
            for line in lines]


def _map_reading(line, to_source):
    line["bbox"] = to_source(line["bbox"])
    line["cell_boxes"] = [to_source(box) for box in line["cell_boxes"]]
    return line


def _read_projected(grid, dpi, original, engine, value_engine, cutoff):
    """Keep the conservative row-by-row reading for regions that need it."""
    image, rows, to_source, from_source = grid
    occupied, cells = _read_cells(image, rows, dpi, engine, value_engine, cutoff)
    if not cells:
        return original
    entries = _mapped_entries(original, from_source)
    accepted = []
    for i, boxes in enumerate(rows):
        readings = [cells.get((i, col), []) for col in range(len(boxes))]
        if not any(readings) or any((i, col) in occupied and not lines for col, lines in enumerate(readings)):
            continue
        hits = [entry for entry in entries if _intersects(boxes, entry[1])
                or any(_intersects(boxes, box) for box in entry[2])]
        if any(not all(_within_row(boxes, word) and (not words or _intersects(boxes, word))
                       for word in (words or [bbox])) for _, bbox, words in hits):
            continue
        entries = [entry for entry in entries if entry not in hits]
        accepted.append(_map_reading(_row_reading(readings, boxes), to_source))
    if not accepted:
        return original
    return sorted([line for line, _, _ in entries] + accepted, key=lambda line: (line["bbox"][1], line["bbox"][0]))


def _overlap(a, b):
    return max(a[0], b[0]) < min(a[2], b[2]) and max(a[1], b[1]) < min(a[3], b[3])


def _region(rows, group):
    return (min(rows[r][0][0] for r in group), rows[group[0]][0][1],
            max(rows[r][-1][2] for r in group), rows[group[-1]][0][3])


def _candidate_regions(image, rows, dpi):
    groups = _row_groups(rows, dpi)
    regions = [_region(rows, group) for group in groups]
    gray = np.asarray(image)
    for index, (group, bounds) in enumerate(zip(groups, regions, strict=True)):
        if any(i != index and _overlap(bounds, other) for i, other in enumerate(regions)):
            # Partial rules in vertically merged cells can produce nested chains.
            continue
        boxes = [box for row in group for box in rows[row]]
        # A narrow strip is not a viable crop at the batched OCR resolution.
        if min(x1-x0 for x0, _, x1, _ in boxes) < 24*dpi/300:
            continue
        # A long rule inside a proposed cell is evidence of a missing boundary.
        if any((gray[y0:y1, x0:x1] < 135).mean(axis=1).max() > .65 for x0, y0, x1, y1 in boxes):
            continue
        yield bounds, [rows[r] for r in group]


def _same_slots(boxes, other, margin):
    return len(boxes) == len(other) and all(
        max(abs(x-y) for x, y in zip(a, b, strict=True)) <= margin
        for a, b in zip(boxes, other, strict=True)
    )


def _accent_forms(text):
    forms = defaultdict(list)
    for word in re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", text).casefold()):
        base = "".join(c for c in unicodedata.normalize("NFD", word) if not unicodedata.combining(c))
        forms[base.replace("đ", "d")].append(word)
    return forms


def _accents_disagree(page, cell):
    left, right = _accent_forms(page), _accent_forms(cell)
    return any(left[base] != right[base] and any(word != base for word in left[base] + right[base])
               for base in left.keys() & right.keys())


def _deny_words(text):
    from app.extractors.ocr_lite.service import DENY_WORDS
    return Counter(w for w in re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", text).casefold())
                   if w in DENY_WORDS)


def _grid_agrees(page_words, readings, unassigned=()):
    """Keep the page reading when a second reading could change its meaning."""
    if unassigned:
        page = " ".join(unassigned)
        candidate = " ".join(line["text"] for lines in readings.values() for line in lines)
        if critical_tokens(page) or _accents_disagree(page, candidate) or _deny_words(page):
            return False
    for key, words in page_words.items():
        page = " ".join(word["text"] for word in words)
        cell = " ".join(line["text"] for line in readings.get(key, []))
        if critical_tokens(page) != critical_tokens(cell) or _accents_disagree(page, cell):
            return False
        if _deny_words(page) != _deny_words(cell):
            return False
        trusted = Counter(word["text"] for word in words
                          if word["word_confidences"][0] >= .9
                          and any(c.isalnum() for c in word["text"]))
        missing = trusted - Counter(cell.split())
        if missing.total() > max(1, .25*trusted.total()) or (trusted and missing.total() >= trusted.total()):
            return False
    return True


def _read_recovery(source, dpi, original, legacy, engine, value_engine, deadline):
    cutoff = min(time.monotonic() + 8, deadline - 8)
    image, candidates, to_source, from_source = table_grid(source, dpi)
    if not candidates:
        return legacy
    entries = _mapped_entries(original, from_source)
    result = _mapped_entries(legacy, from_source)
    blocks = []
    margin = 14*dpi/300
    for bounds, rows in _candidate_regions(image, candidates, dpi):
        prior = [entry for entry in result if _overlap(entry[1], bounds)]
        anchors = [(line, [from_source(box) for box in line["cell_boxes"]])
                   for line, _, _ in prior if line.get("cell_boxes")]
        anchored = {}
        for line, boxes in anchors:
            slots = [i for i, candidate in enumerate(rows) if _same_slots(boxes, candidate, margin)]
            if len(slots) != 1 or slots[0] in anchored:
                break
            anchored[slots[0]] = line
        if len(anchored) != len(anchors) or len(anchored) == len(rows) or cutoff-time.monotonic() < .4:
            continue
        hits = [entry for entry in entries if _center_inside(entry[1], bounds)
                or any(_center_inside(box, bounds) for box in entry[2])]
        # The page recognizer can emit vertical lines on dashed tables. Protect
        # any text with visible ink outside the region before replacing the block.
        if any(_has_ink_outside(image, box, bounds, margin)
               for _, bbox, words in hits for box in (words or [bbox])):
            continue
        occupied, cells = _read_cells(image, rows, dpi, engine, value_engine, cutoff, retry=True)
        page_words, unassigned = _page_words(hits, rows, margin)
        for key in occupied.keys() - cells.keys():
            if key in page_words:
                cells[key] = page_words[key]
        if occupied.keys() - cells.keys() or not _grid_agrees(page_words, cells, unassigned):
            continue
        block = []
        for i, boxes in enumerate(rows):
            readings = [cells.get((i, col), []) for col in range(len(boxes))]
            anchor = anchored.get(i)
            if not any(readings):
                if anchor is not None:
                    break
                continue
            line = _row_reading(readings, boxes)
            if anchor is not None and line["text"] != anchor["text"]:
                break
            block.append(anchor if anchor is not None else _map_reading(line, to_source))
        else:
            if len(block) > len(anchors):
                blocks.append(block)
                result = [entry for entry in result if entry not in hits and not (
                    entry[0].get("cell_boxes") and entry in prior)]
    if not blocks:
        return legacy
    ordered = [[line] for line, _, _ in result] + blocks
    ordered.sort(key=lambda block: (block[0]["bbox"][1], block[0]["bbox"][0]))
    return [line for block in ordered for line in block]


def read_table(source, dpi, original, engine, value_engine, deadline):
    """Recover incomplete table regions using a second, locally supported lattice."""
    if not 240 <= dpi <= 360 or remaining(deadline) < 12:
        return original
    grid = _projected_grid(source, dpi)
    cutoff = min(time.monotonic() + 8, deadline - 8)
    legacy = _read_projected(grid, dpi, original, engine, value_engine, cutoff)
    if deadline-time.monotonic() < 9:
        return legacy
    return _read_recovery(source, dpi, original, legacy, engine, value_engine, deadline)
