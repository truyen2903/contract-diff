"""Recognize ruled cells on one raster, preserving the literal text of each crop."""

from __future__ import annotations

from bisect import bisect_right
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
import functools
from math import ceil, floor
from pathlib import Path
from statistics import median
import subprocess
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
    endpoint_tol = min(round(180 * scale), max(padding, round(0.05 * max(right - left, right2 - left2))))
    if y1-y0 < 14 * scale or abs(left-left2) > endpoint_tol or abs(right-right2) > endpoint_tol:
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
    # Outer vertical borders must align strictly with the combined rule extent (within padding).
    if (len(columns) < 2
            or abs(columns[0][0] - min(left, left2)) > padding
            or abs(columns[-1][1] - max(right, right2)) > padding):
        return []
    # When one horizontal edge fell short by more than `padding` (e.g. a faded right corner on a
    # wide table), require a multi-column grid with solid outer vertical borders so stacked forms
    # separated by dashed gaps cannot be bridged into a spurious row.
    if abs(left - left2) > padding or abs(right - right2) > padding:
        first_cov = float(coverage[columns[0][0] - x0:columns[0][1] - x0].max())
        last_cov = float(coverage[columns[-1][0] - x0:columns[-1][1] - x0].max())
        if len(columns) < 4 or min(first_cov, last_cov) < .75:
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


def _connected_rule_span(strip):
    """Widest 4-connected horizontal span in a thin rule strip, as a fraction of its width."""
    h, w = strip.shape
    if not h or not w:
        return 0.0
    row_runs = [list(_runs(strip[r])) for r in range(h)]
    nodes = [(r, int(a), int(b)) for r, runs in enumerate(row_runs) for a, b in runs]
    if not nodes:
        return 0.0
    parent = list(range(len(nodes)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            parent[rb] = ra

    by_row = defaultdict(list)
    for idx, (r, a, b) in enumerate(nodes):
        by_row[r].append((idx, a, b))
    for r in range(h - 1):
        for i1, a1, b1 in by_row.get(r, ()):
            for i2, a2, b2 in by_row.get(r + 1, ()):
                if max(a1, a2) < min(b1, b2):
                    union(i1, i2)

    bounds = {}
    for idx, (_, a, b) in enumerate(nodes):
        root = find(idx)
        if root in bounds:
            lo, hi = bounds[root]
            bounds[root] = (min(lo, a), max(hi, b))
        else:
            bounds[root] = (a, b)
    return max(hi - lo for lo, hi in bounds.values()) / w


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
            if min(supports) < .55:
                continue
        else:
            # Require a continuous 4-connected dark horizontal stroke spanning most of both the
            # table width and the rule's inked columns (handles slight tilt; rejects split strokes).
            supported = True
            for start, end in (top, bottom):
                strip = horizontal[start:end, x0:x1]
                any_cov = float(strip.any(axis=0).mean())
                if any_cov < .66:
                    supported = False
                    break
                conn = _connected_rule_span(strip)
                if conn < .62 or conn < .78 * any_cov:
                    supported = False
                    break
            if not supported:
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
    # Keep faint marks next to the dark ink (a light minus or percent sign at a cell edge).
    faint = crop.point(lambda value: 255 if value < 215 else 0).getbbox() or ink
    ink = (min(ink[0], faint[0]), min(ink[1], faint[1]), max(ink[2], faint[2]), max(ink[3], faint[3]))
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
_STRICT_SYMBOLIC = re.compile(r"^[0-9IVX.,:/\-+−–$€£¥%\[\]()]+(?:\s+[0-9IVX.,:/\-+−–$€£¥%\[\]()]+)*$")
_ROMAN_ONLY = re.compile(r"^(?:I{1,3}|IV|V|VI{0,3}|IX|X)$")
_SERIF_ROMAN_CONFUSION = re.compile(r"^(?=.*[I|])[Il|]{2,3}$")
_BRACKET_NUM = re.compile(r"^\[\d+\]$")
_SYM_SENSITIVE_VIE = re.compile(
    r"[đĐ₫‰]|%o|%0|(?<![^\W\d_])(?:vnđ|vnd|usd|eur|đ)(?![^\W\d_])",
    re.IGNORECASE,
)
_SYM_SUSPICIOUS = re.compile(r"[|\\\[\]()/⁄]")
_SYM_ACCOUNTING_PAREN = re.compile(r"\([^)]*\d[^)]*\)")
_MAX_SYM_PSM7 = 64
_ENG_NODAWG = ("load_system_dawg=0", "load_freq_dawg=0")
_ENG_AVAIL_CACHE: dict[tuple[str, str | None], bool] = {}


def _eng_available(binary, tessdata_dir, timeout=5.0):
    key = (binary, tessdata_dir)
    if key in _ENG_AVAIL_CACHE:
        return _ENG_AVAIL_CACHE[key]
    command = [binary]
    if tessdata_dir:
        command += ["--tessdata-dir", tessdata_dir]
    try:
        out = subprocess.run(
            command + ["--list-langs"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
        )
    except subprocess.TimeoutExpired:
        # Never poison the cache on a tight-budget timeout.
        return False
    except (OSError, subprocess.SubprocessError):
        _ENG_AVAIL_CACHE[key] = False
        return False
    langs = {line.strip() for line in out.stdout.splitlines()[1:]}
    result = out.returncode == 0 and "eng" in langs
    _ENG_AVAIL_CACHE[key] = result
    return result


def _is_trusted_vietnamese_word(text, min_conf):
    """High-confidence well-formed non-Roman word or deny-list word must never be overwritten by eng."""
    if not text:
        return False
    if min_conf >= .50 and _deny_words(text):
        return True
    if min_conf < .75 or _STRICT_SYMBOLIC.fullmatch(text):
        return False
    tokens = text.split()
    return bool(tokens) and all(_well_formed(t) and not _ROMAN_ONLY.fullmatch(t) for t in tokens)


def _preserves_symbolic_marks(vtext, etext):
    """Every sign, accounting-parenthesized amount, exact currency symbol, and %/‰ in vie must survive in eng."""
    v_minus = sum(vtext.count(ch) for ch in "-−–")
    e_minus = sum(etext.count(ch) for ch in "-−–")
    if e_minus < v_minus or etext.count("+") < vtext.count("+"):
        return False
    v_parens = Counter(_SYM_ACCOUNTING_PAREN.findall(_normalized(vtext)))
    if v_parens:
        e_parens = Counter(_SYM_ACCOUNTING_PAREN.findall(_normalized(etext)))
        if v_parens - e_parens:
            return False
    v_signed = Counter(re.findall(r"[-−–+]\d+(?:[.,]\d+)*", _normalized(vtext)))
    if v_signed:
        e_signed = Counter(re.findall(r"[-−–+]\d+(?:[.,]\d+)*", _normalized(etext)))
        if v_signed - e_signed:
            return False
    for ch in "$€£¥₫đĐ%‰":
        if etext.count(ch) != vtext.count(ch):
            return False
    return True


def _symbolic_candidate(crop, lines, dpi):
    """Compact single-line cell that may carry digits, fractions, brackets, or Roman numerals."""
    if crop.height > round(68 * dpi / 300) or crop.width > round(380 * dpi / 300) or len(lines) > 1:
        return False
    if not lines:
        return True
    text = lines[0]["text"].strip()
    if not text:
        return True
    if _SYM_SENSITIVE_VIE.search(text) or len(text) > 16 or len(text.split()) > 2:
        return False
    vconf = min(lines[0].get("word_confidences") or [lines[0].get("confidence", 0.0)])
    if _is_trusted_vietnamese_word(text, vconf):
        return False
    unbalanced = text.count("[") != text.count("]") or text.count("(") != text.count(")")
    malformed = (
        unbalanced
        or bool(set(text) & set("|\\⁄"))
        or text.startswith("/")
        or text.endswith("/")
        or text in ("[]", "()")
    )
    if _STRICT_SYMBOLIC.fullmatch(text) and not malformed and vconf >= .92:
        return False
    return (
        vconf < .88
        or malformed
        or bool(_ROMAN_ONLY.fullmatch(text))
        or bool(_SYM_SUSPICIOUS.search(text))
        or len(text) <= 6
    )


def _accept_symbolic(vie_lines, eng_lines):
    """Accept an independent eng reading only when it is strictly symbolic and beats vie safely."""
    if len(eng_lines) != 1:
        return False
    etext = eng_lines[0]["text"].strip()
    if not etext or not _STRICT_SYMBOLIC.fullmatch(etext):
        return False
    # Reject bare brackets/punctuation without any digit or Roman numeral.
    if not any(c.isdigit() or c in "IVX" for c in etext):
        return False
    # Reject unbalanced brackets/parentheses when eng is noisy.
    if etext.count("[") != etext.count("]") or etext.count("(") != etext.count(")"):
        return False
    econf = min(eng_lines[0].get("word_confidences") or [eng_lines[0].get("confidence", 0.0)])
    vtext = vie_lines[0]["text"].strip() if vie_lines else ""
    vie_unbalanced = vtext.count("[") != vtext.count("]") or vtext.count("(") != vtext.count(")")
    serif_verified = bool(eng_lines[0].get("_serif_roman"))
    # Visually verified upright bilateral-serif Roman numerals and balanced bracketed digits
    # carry slightly lower LSTM confidences than multi-digit decimals.
    min_econf = (
        .62 if serif_verified
        else (.64 if (vie_unbalanced and _BRACKET_NUM.fullmatch(etext))
              else (.68 if _ROMAN_ONLY.fullmatch(etext) else .72))
    )
    if econf < min_econf:
        return False
    # Pure letter readings must be valid Roman numerals (I..X), never random IVX strings.
    if not any(c.isdigit() for c in etext) and not _ROMAN_ONLY.fullmatch(etext):
        return False
    if not vie_lines:
        return econf >= (.62 if serif_verified else .78)
    if etext == vtext:
        return False
    if _SYM_SENSITIVE_VIE.search(vtext):
        return False
    vconf = min(vie_lines[0].get("word_confidences") or [vie_lines[0].get("confidence", 0.0)])
    if _is_trusted_vietnamese_word(vtext, vconf):
        return False
    # Never let eng drop or substitute a sign, accounting parens, currency symbol, or %/‰.
    if vconf >= .50 and not _preserves_symbolic_marks(vtext, etext):
        return False
    # Never let a visually verified serif Roman override a reading containing digits (e.g. "11").
    if serif_verified and any(c.isdigit() for c in vtext):
        return False
    # If vie only had an edge vertical-rule pipe beside a clean, high-confidence symbolic value
    # (e.g. '1/2|'@0.96 or '(500) 600|'@0.96), allow stripping the pipe ONLY — never mutating the value.
    vcore = _strip_border_pipes(vtext)
    if (
        "|" in vtext
        and vcore
        and vconf >= .80
        and _STRICT_SYMBOLIC.fullmatch(vcore)
        and vcore.count("[") == vcore.count("]")
        and vcore.count("(") == vcore.count(")")
        and not vcore.startswith("/")
        and not vcore.endswith("/")
        and vcore not in ("[]", "()")
    ):
        return etext == vcore and econf >= .78
    vie_malformed = (
        vie_unbalanced
        or bool(set(vtext) & set("|\\⁄"))
        or vtext.startswith("/")
        or vtext.endswith("/")
        or vtext in ("[]", "()")
        or not _STRICT_SYMBOLIC.fullmatch(vtext)
    )
    if vie_malformed:
        floor = (
            .62 if serif_verified
            else (.64 if (vie_unbalanced and _BRACKET_NUM.fullmatch(etext))
                  else (.68 if _ROMAN_ONLY.fullmatch(etext) else .78))
        )
        return econf >= floor
    # Clean, balanced strict-symbolic vie readings are never overwritten when confident.
    # Only allow: (a) a visually verified upright-serif stem-count correction on pure Roman I..III
    # below 0.92 confidence (never digits like "11"), or (b) an uncertain vie (<0.80) decisively
    # beaten by eng (>=0.85 and >= vconf + 0.12).
    if serif_verified:
        return (
            bool(_ROMAN_ONLY.fullmatch(vtext))
            and len(etext) != len(vtext)
            and vconf < .92
            and econf >= .62
        )
    return vconf < .80 and econf >= max(.85, vconf + .12)


def _symbolic_crop(image, box, fallback_crop):
    """Crop a compact cell from the native raster scaled gently toward Tesseract's ~30px sweet spot."""
    raw = image.crop(box)
    ink = raw.point(lambda value: 255 if value < 160 else 0).getbbox()
    if ink is None:
        return ImageOps.expand(fallback_crop, border=6, fill=255)
    faint = raw.point(lambda value: 255 if value < 215 else 0).getbbox() or ink
    ink = (min(ink[0], faint[0]), min(ink[1], faint[1]), max(ink[2], faint[2]), max(ink[3], faint[3]))
    crop = raw.crop(ink)
    h = crop.height
    if h < 28:
        scale = min(2.0, 30.0 / max(h, 1))
        crop = crop.resize((max(1, round(crop.width * scale)), max(1, round(crop.height * scale))),
                           Image.Resampling.LANCZOS)
    elif h > 36:
        scale = 32.0 / h
        crop = crop.resize((max(1, round(crop.width * scale)), max(1, round(crop.height * scale))),
                           Image.Resampling.LANCZOS)
    return ImageOps.expand(crop, border=10, fill=255)


def _confirm_serif_roman(crop, text):
    """Verify visually that all vertical stems of an eng bar/I/l reading are upright bilateral-serif 'I'.

    Splits stems in the middle third (where touching serif tips cannot fuse), rejects slanted/italic
    stems, and checks bilateral symmetry on BOTH top and bottom serifs as well as uniform height and
    serif width across stems. Abstains on oblique/italic, sans-serif, lowercase 'l', and digits '11'.
    """
    if not _SERIF_ROMAN_CONFUSION.fullmatch(text):
        return None
    arr = np.asarray(crop.convert("L"))
    ink = arr < 170
    ys = np.flatnonzero(ink.any(axis=1))
    if not len(ys):
        return None
    y0, y1 = int(ys[0]), int(ys[-1]) + 1
    h = y1 - y0
    if h < 16:
        return None
    glyph = ink[y0:y1]
    mid = glyph[h // 3:2 * h // 3]
    stems = [(int(a), int(b)) for a, b in _runs(mid.mean(axis=0) >= .5) if b - a >= 1]
    if not 2 <= len(stems) <= 3:
        return None
    q = max(2, h // 5)
    bounds = [0] + [(stems[i][1] + stems[i + 1][0]) // 2 for i in range(len(stems) - 1)] + [glyph.shape[1]]
    heights, tops, top_ws, bot_ws = [], [], [], []
    for (sa, sb), x0, x1 in zip(stems, bounds[:-1], bounds[1:], strict=True):
        sub = glyph[:, x0:x1]
        sy = np.flatnonzero(sub.any(axis=1))
        if not len(sy):
            return None
        py0, py1 = int(sy[0]), int(sy[-1]) + 1
        ph = py1 - py0
        if ph < 16:
            return None
        part = sub[py0:py1]
        mid_w = float(sb - sa)
        upper_cols = np.flatnonzero(part[ph // 5:ph // 2].mean(axis=0) >= .4)
        lower_cols = np.flatnonzero(part[ph // 2:4 * ph // 5].mean(axis=0) >= .4)
        top_cols = np.flatnonzero(part[:q].any(axis=0))
        bot_cols = np.flatnonzero(part[-q:].any(axis=0))
        if not len(upper_cols) or not len(lower_cols) or not len(top_cols) or not len(bot_cols):
            return None
        u_cx = (upper_cols[0] + upper_cols[-1]) / 2.0
        l_cx = (lower_cols[0] + lower_cols[-1]) / 2.0
        # Reject oblique / italic shear: upright capital 'I' stems are vertical.
        if abs(u_cx - l_cx) > .75:
            return None
        top_w = float(len(top_cols))
        bot_w = float(len(bot_cols))
        if mid_w <= 0 or top_w < 1.45 * mid_w or bot_w < 1.45 * mid_w:
            return None
        if min(top_w, bot_w) < .72 * max(top_w, bot_w):
            return None
        top_left = float(u_cx - top_cols.min())
        top_right = float(top_cols.max() - u_cx)
        bot_left = float(l_cx - bot_cols.min())
        bot_right = float(bot_cols.max() - l_cx)
        if min(top_left, top_right) < .09 * ph or min(top_left, top_right) < .55 * max(top_left, top_right):
            return None
        if min(bot_left, bot_right) < .09 * ph or min(bot_left, bot_right) < .55 * max(bot_left, bot_right):
            return None
        # Also verify bilateral serif symmetry right at the top/bottom cap bars (first/last ~10% rows):
        # rejects italic/bold digit '1' whose left hook sits lower than the top corner of the stem.
        bar = max(2, ph // 10)
        top_bar = np.flatnonzero(part[:bar].any(axis=0))
        bot_bar = np.flatnonzero(part[-bar:].any(axis=0))
        _, ux_ink = np.nonzero(part[ph // 5:2 * ph // 5])
        _, lx_ink = np.nonzero(part[3 * ph // 5:4 * ph // 5])
        if not len(top_bar) or not len(bot_bar) or not len(ux_ink) or not len(lx_ink):
            return None
        u_mean, l_mean = float(ux_ink.mean()), float(lx_ink.mean())
        if abs(u_mean - l_mean) > .35:
            return None
        tb_l, tb_r = u_mean - float(top_bar.min()), float(top_bar.max()) - u_mean
        bb_l, bb_r = l_mean - float(bot_bar.min()), float(bot_bar.max()) - l_mean
        if min(tb_l, tb_r) < .09 * ph or min(tb_l, tb_r) < .50 * max(tb_l, tb_r):
            return None
        if min(bb_l, bb_r) < .09 * ph or min(bb_l, bb_r) < .50 * max(bb_l, bb_r):
            return None
        heights.append(ph)
        tops.append(py0)
        top_ws.append(top_w)
        bot_ws.append(bot_w)
    if max(heights) - min(heights) > max(1, round(.06 * median(heights))) or max(tops) - min(tops) > 2:
        return None
    if (max(top_ws) - min(top_ws) > max(2.0, .25 * median(top_ws))
            or max(bot_ws) - min(bot_ws) > max(2.0, .25 * median(bot_ws))):
        return None
    return "I" * len(stems)


def _normalize_eng_reading(crop, reading):
    """Resolve visually verified serif Roman II/III when eng's LSTM emits 'Il'/'Ill'."""
    if not reading or len(reading) != 1:
        return reading
    text = reading[0]["text"].strip()
    confirmed = _confirm_serif_roman(crop, text)
    if confirmed is None:
        return reading
    updated = dict(reading[0], text=confirmed, _serif_roman=True)
    return [updated]


def _refine_symbolic_cells(cells, occupied, image, rows, directory, base_engine, dpi, cutoff, soften):
    """Single-side eng refinement for compact numeric, fraction, bracket, and Roman cells."""
    binary = getattr(base_engine, "binary", None)
    tessdata_dir = getattr(base_engine, "tessdata_dir", None)
    if not binary or cutoff - time.monotonic() < 1.5:
        return
    eligible = [
        (key, occupied[key]) for key in occupied
        if _symbolic_candidate(occupied[key], cells.get(key, []), dpi)
    ]
    if not eligible:
        return
    rem = cutoff - time.monotonic()
    if rem < 1.0:
        return
    probe_timeout = min(5.0, rem - .5)
    if not _eng_available(binary, tessdata_dir, timeout=probe_timeout):
        return
    if cutoff - time.monotonic() < .6:
        return
    from app.extractors.ocr_lite.engines import TesseractEngine

    eng_batch = TesseractEngine("eng", 6, binary=binary, tessdata_dir=tessdata_dir, config=_ENG_NODAWG)
    eng_line = TesseractEngine("eng", 7, binary=binary, tessdata_dir=tessdata_dir, config=_ENG_NODAWG)
    # Build native-scaled crops (~30px glyph height, generous padding) so tiny Roman/bracket glyphs do not collapse.
    prepared = [(key, _symbolic_crop(image, rows[key[0]][key[1]], crop)) for key, crop in eligible]
    batches = list(_batches(prepared))

    def run_batch(index_batch):
        index, batch = index_batch
        return _read_batch(batch, f"eng-{index}", directory, eng_batch, 300, cutoff, False)

    eng_cells = {}
    try:
        with ThreadPoolExecutor(max_workers=3) as pool:
            for batch in pool.map(run_batch, enumerate(batches)):
                eng_cells.update(batch)
    except (TimeoutError, OSError, RuntimeError):
        return

    # Targeted single-cell PSM 7 tie-break, prioritized by highest ambiguity (unbalanced/non-symbolic/low conf).
    psm7_queue = []
    for key, crop in prepared:
        vlines = cells.get(key, [])
        elines = eng_cells.get(key, [])
        vtext = vlines[0]["text"].strip() if len(vlines) == 1 else ""
        etext = elines[0]["text"].strip() if len(elines) == 1 else ""
        econf = min(elines[0].get("word_confidences") or [0.0]) if len(elines) == 1 else 0.0
        if len(vtext) > 10 and len(etext) > 10:
            continue
        needs_psm7 = (
            not elines
            or not _STRICT_SYMBOLIC.fullmatch(etext)
            or etext.count("[") != etext.count("]")
            or econf < .86
            or (etext != vtext and (len(vtext) <= 5 or any(ch in (vtext + etext) for ch in "[]()/|\\⁄")))
        )
        if needs_psm7:
            priority = (
                0 if (not elines or not _STRICT_SYMBOLIC.fullmatch(etext)) else 1,
                0 if (vtext.count("[") != vtext.count("]") or any(ch in vtext for ch in "|\\⁄")) else 1,
                econf,
            )
            psm7_queue.append((priority, key, crop))

    psm7_queue.sort(key=lambda item: item[0])

    def run_psm7(item):
        _, key, crop = item
        if cutoff - time.monotonic() < .5:
            return key, None
        vlines = cells.get(key, [])
        # Try clean linear 30px first (preserves thin brackets `[1]` and Roman `II`/`III`);
        # only try softened tone reinforcement if linear fails acceptance on faint strokes.
        variants = (crop, crop.filter(ImageFilter.GaussianBlur(.5)).point(_CELL_TONE)) if soften else (crop,)
        best = None
        for idx, img in enumerate(variants):
            if cutoff - time.monotonic() < .5:
                break
            path = directory / f"eng7-{key[0]}-{key[1]}-{idx}.png"
            img.save(path, compress_level=1)
            try:
                reading = eng_line.recognize(str(path), 300, remaining(cutoff))
            except (TimeoutError, OSError, RuntimeError):
                continue
            if not reading:
                continue
            reading = _normalize_eng_reading(crop, reading)
            if _accept_symbolic(vlines, reading):
                return key, reading
            if best is None:
                best = reading
        return key, best

    if psm7_queue and cutoff - time.monotonic() >= .8:
        with ThreadPoolExecutor(max_workers=3) as pool:
            for key, reading in pool.map(run_psm7, psm7_queue[:_MAX_SYM_PSM7]):
                if reading:
                    eng_cells[key] = reading

    crop_by_key = dict(prepared)
    for key, _ in eligible:
        elines = eng_cells.get(key)
        if not elines:
            continue
        elines = _normalize_eng_reading(crop_by_key[key], elines)
        vlines = cells.get(key, [])
        if _accept_symbolic(vlines, elines):
            chosen = {k: v for k, v in elines[0].items() if k != "_serif_roman"}
            if len(vlines) == 1 and vlines[0]["text"] != chosen["text"]:
                chosen["raw_text"] = vlines[0]["text"]
            cells[key] = [chosen]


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


def _within_row(row, bbox, margin_y=12):
    x0, y0, x1, y1 = bbox
    return (x0 >= row[0][0]-12 and x1 <= row[-1][2]+12
            and y0 >= row[0][1]-margin_y and y1 <= row[-1][3]+margin_y)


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
        _refine_symbolic_cells(cells, occupied, image, rows, directory, engine, min(dpi, CELL_DPI), cutoff, soften)

    return occupied, cells


def _mapped_entries(lines, from_source):
    return [(line, from_source(line["bbox"]), [from_source(box) for box in line.get("_word_boxes", ())])
            for line in lines]


def _map_reading(line, to_source):
    line["bbox"] = to_source(line["bbox"])
    line["cell_boxes"] = [to_source(box) for box in line["cell_boxes"]]
    return line


def _is_rule_noise_line(line, bbox, min_text_h):
    """True only for vertical border-rule garbage or thin non-numeric/non-sign border specks."""
    text = line["text"].strip()
    if not text:
        return True
    if _reads_as_text(text, line.get("confidence", 1.0)):
        return False
    # Never delete standalone signs, operators, currency, percent/permille, digits, or protected marks.
    if any(ch in "-−–+=%‰$€£¥₫" or ch.isdigit() for ch in text) or _protected_marks([text]):
        return False
    if _vertical_line({"bbox": bbox}):
        return True
    return (
        bbox[3] - bbox[1] < min_text_h
        and len(text) <= 3
        and (line.get("confidence", 1.0) < .70 or set(text) <= set("|_—―~`'ˆÏ"))
    )


def _read_projected(grid, dpi, original, engine, value_engine, cutoff):
    """Keep the conservative row-by-row reading for regions that need it."""
    image, rows, to_source, from_source = grid
    occupied, cells = _read_cells(image, rows, dpi, engine, value_engine, cutoff, retry=True)
    if not cells:
        return original
    entries = _mapped_entries(original, from_source)
    accepted = []
    accepted_rows = []
    min_text_h = 10 * dpi / 300
    for i, boxes in enumerate(rows):
        readings = [cells.get((i, col), []) for col in range(len(boxes))]
        if not any(readings) or any((i, col) in occupied and not lines for col, lines in enumerate(readings)):
            continue
        hits = [entry for entry in entries if _intersects(boxes, entry[1])
                or any(_intersects(boxes, box) for box in entry[2])]
        row_line = _row_reading(readings, boxes)
        cell_texts = row_line["text"].split("\t")
        row_h = boxes[0][3] - boxes[0][1]
        margin_y = max(12, min(24, round(0.35 * row_h)))

        def _hit_col_text(box):
            cx = (box[0] + box[2]) / 2
            cols = [j for j, cb in enumerate(boxes) if cb[0] - 12 <= cx <= cb[2] + 12]
            return cell_texts[cols[0]] if len(cols) == 1 and cols[0] < len(cell_texts) else None

        overhang_blocked = False
        for line, bbox, words in hits:
            if _is_rule_noise_line(line, bbox, min_text_h):
                continue
            targets = words or [bbox]
            strict_ok = all(_within_row(boxes, word, 12) and (not words or _intersects(boxes, word)) for word in targets)
            # Standalone confident sign/operator inside the row must survive as a standalone token
            # in its own cell (not absorbed as a substring of another signed amount like '-500').
            stripped = line["text"].strip()
            if stripped in ("-", "−", "–", "+") and line.get("confidence", 1.0) >= .60:
                target_cell = _hit_col_text(bbox)
                if target_cell is None or stripped not in target_cell.split():
                    overhang_blocked = True
                    break
            # Any vertically overhanging protected mark (even at <0.60 confidence or 1..12px overhang)
            # must survive in ITS OWN cell — never borrowed from a neighboring cell.
            overhangs_crop = any(word[1] < boxes[0][1] or word[3] > boxes[0][3] for word in targets)
            if (overhangs_crop or not strict_ok) and _protected_marks([line["text"]]):
                if not all(_within_row(boxes, word, margin_y) and (not words or _intersects(boxes, word)) for word in targets):
                    overhang_blocked = True
                    break
                toks = line["text"].split()
                if words and len(words) == len(toks):
                    for tok, wbox in zip(toks, words, strict=True):
                        if _protected_marks([tok]):
                            ct = _hit_col_text(wbox)
                            if ct is None or not _keeps_protected_marks([tok], [ct]):
                                overhang_blocked = True
                                break
                else:
                    ct = _hit_col_text(bbox)
                    if ct is None or not _keeps_protected_marks([line["text"]], [ct]):
                        overhang_blocked = True
                if overhang_blocked:
                    break
                continue
            if not strict_ok:
                if not all(_within_row(boxes, word, margin_y) and (not words or _intersects(boxes, word)) for word in targets):
                    overhang_blocked = True
                    break
        if overhang_blocked:
            continue
        entries = [entry for entry in entries if entry not in hits]
        accepted.append(_map_reading(row_line, to_source))
        accepted_rows.append(boxes)
    if not accepted:
        return original
    # Drop stray rule-dash / vertical border-glyph lines sitting inside an accepted projected table
    # block without carrying readable text, digits, signs, or protected marks.
    if accepted_rows:
        margin = round(14 * dpi / 300)
        blocks = [_region(accepted_rows, group) for group in _row_groups(accepted_rows, dpi)]
        entries = [
            entry for entry in entries
            if not (
                _is_rule_noise_line(entry[0], entry[1], min_text_h)
                and any(_inside(entry[1], bounds, margin) for bounds in blocks)
            )
        ]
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


_VIET_TONES = frozenset((0x0300, 0x0301, 0x0303, 0x0309, 0x0323))
_MALFORMED_DECIMAL = re.compile(r"(?:^|\s)[.,]\d|\b00\d|\b0/\d+")


def _tone_count(word: str) -> int:
    return sum(ord(ch) in _VIET_TONES for ch in unicodedata.normalize("NFD", word))


def _vowel_shape(word: str) -> str:
    return unicodedata.normalize(
        "NFC", "".join(ch for ch in unicodedata.normalize("NFD", word) if ord(ch) not in _VIET_TONES)
    ).casefold()


def _trusted_accent_conflict(page_text, cell_text):
    """True when cell OCR drops or swaps an accent on a trusted page word (allows recovering a dropped tone)."""
    left, right = _accent_forms(page_text), _accent_forms(cell_text)
    for base in left.keys() & right.keys():
        lset, rset = set(left[base]), set(right[base])
        if lset <= rset:
            continue
        # Only allow pure restoration of a missing tone mark (0 tones -> 1 tone, same vowel shape).
        for word in lset - rset:
            if _tone_count(word) != 0:
                return True
            if not any(_vowel_shape(c) == _vowel_shape(word) and _tone_count(c) == 1 for c in rset):
                return True
    return False


def _border_corrupted_grid(hits, page_words, unassigned, occupied, readings, rows):
    """Allow a complete high-confidence cell grid to replace a clearly border-garbled page OCR.

    Enforces strictly PER-CELL protection (never block-wide counters):
    - Edge border pipes are stripped before checking signs, accounting parens, currency, %/‰, and deny words.
    - Clean high-confidence cells must keep exact critical_tokens (no silent digit edits like 248.690->248.610).
    - Trusted Vietnamese tone-marked words and trusted cell vocabularies cannot be dropped or substituted.
    """
    if len(rows) < 2 or any(len(row) < 3 for row in rows):
        return False
    pipes = sum("|" in token for token in unassigned) + sum(
        line["text"].count("|") for line, _, _ in hits
    )
    missing_cols = sum(1 for key in occupied if key not in page_words)
    border_garble = any(
        line["confidence"] < .60 or any(w.startswith("[") and not w.endswith("]") for w in line["text"].split())
        for line, _, _ in hits
    )
    if pipes < 2 and not (missing_cols >= 2 and border_garble):
        return False
    confs = [score for lines in readings.values() for line in lines for score in line["word_confidences"]]
    if not confs or sum(confs) / len(confs) < .85 or min(confs) < .70:
        return False
    sensitive = re.compile(
        rf"\({_AMOUNT}\)|[{_SIGNS}]\d+(?:[.,]\d+)*|[{_CURRENCY_SIGNS}]|(?<![^\W\d_]){_CURRENCY_CODE}(?![^\W\d_])|[%‰]"
    )
    for key, words in page_words.items():
        cell_str = " ".join(line["text"] for line in readings.get(key, []))
        norm_cell = _normalized(cell_str)
        items = [(w["text"].strip("|"), w["word_confidences"][0], "|" in w["text"]) for w in words]
        page_clean = " ".join(t for t, _, _ in items if t)
        # 1. Per-cell protection of signs, accounting parens, currency, %/‰, and deny words
        #    (stripping edge pipes so tokens like '|-500%' are still protected!).
        trusted60 = " ".join(t for t, conf, _ in items if t and conf >= .60)
        if trusted60:
            if _deny_words(trusted60) - _deny_words(cell_str):
                return False
            if Counter(sensitive.findall(_normalized(trusted60))) - Counter(sensitive.findall(norm_cell)):
                return False
        # 2. Per-cell Vietnamese accent and trusted-word retention (including edge-piped tokens like '|tổ').
        trusted75 = [t for t, conf, _ in items if t and conf >= .75]
        if trusted75:
            t75_str = " ".join(trusted75)
            if _trusted_accent_conflict(t75_str, cell_str):
                return False
            cell_words = re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", cell_str).casefold())
            cell_word_counts = Counter(cell_words)
            page_alpha = re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", t75_str).casefold())
            missing_alpha = 0
            for word in page_alpha:
                if cell_word_counts[word] > 0:
                    continue
                if _tone_count(word) >= 1:
                    return False
                # Allow 0-tone -> 1-tone restoration on the exact same vowel shape (e.g. tâng -> tầng).
                if any(_vowel_shape(c) == _vowel_shape(word) and _tone_count(c) == 1 for c in cell_word_counts):
                    continue
                missing_alpha += 1
            if page_alpha and (missing_alpha > max(1, .25 * len(page_alpha)) or missing_alpha >= len(page_alpha)):
                return False
        # 3. Clean, high-confidence cells (even with an edge border pipe or stray '|' debris token)
        #    must never silently change critical tokens unless a non-empty token is low-conf/malformed.
        cell_corrupted = (
            any(conf < .75 for t, conf, _ in items if t)
            or page_clean.count("[") != page_clean.count("]")
            or page_clean.count("(") != page_clean.count(")")
            or bool(_MALFORMED_DECIMAL.search(page_clean))
        )
        if not cell_corrupted and critical_tokens(page_clean) != critical_tokens(cell_str):
            return False
    # Unassigned tokens with unknown cell location must never carry critical tokens, signs, or deny words
    # (never allow borrowing evidence from another cell in the block to excuse an unassigned '|−500').
    if unassigned:
        unassigned_clean = " ".join(tok.strip("|") for tok in unassigned if tok.strip("|"))
        if unassigned_clean:
            if (
                critical_tokens(unassigned_clean)
                or _deny_words(unassigned_clean)
                or sensitive.search(_normalized(unassigned_clean))
            ):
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
        if occupied.keys() - cells.keys() or not (
            _grid_agrees(page_words, cells, unassigned)
            or _border_corrupted_grid(hits, page_words, unassigned, occupied, cells, rows)
        ):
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
                dash_margin = round(24 * dpi / 300)
                min_text_h = 10 * dpi / 300
                result = [
                    entry for entry in result
                    if entry not in hits
                    and not (entry[0].get("cell_boxes") and entry in prior)
                    and not (
                        not entry[0].get("cell_boxes")
                        and _is_rule_noise_line(entry[0], entry[1], min_text_h)
                        and _inside(entry[1], bounds, dash_margin)
                    )
                ]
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


def _vertical_line(line):
    left, top, right, bottom = line["bbox"]
    return bottom - top > 1.4 * (right - left)


def _table_readings_disagree(a, b):
    tables = [[line for line in page["lines"] if line.get("cell_boxes")] for page in (a, b)]
    if [len(line["cell_boxes"]) for line in tables[0]] != [len(line["cell_boxes"]) for line in tables[1]]:
        return True
    if len(tables[0]) < 3:
        return False
    pairs = [(old["bbox"], new["bbox"]) for old, new in zip(*tables, strict=True)]
    shifts = [(new[1] + new[3] - old[1] - old[3]) / 2 for old, new in pairs]
    shift = median(shifts)
    return any(abs(dy - shift) > .45 * min(old[3] - old[1], new[3] - new[1])
               for dy, (old, new) in zip(shifts, pairs, strict=True))


def paired_table_pages(data):
    """Select comparable pages whose independent table readings need another pass."""
    old, new = data["old"], data["new"]
    if old.get("page_count") != new.get("page_count"):
        return []
    pages = []
    by_number = {page["page_number"]: page for page in new["pages"]}
    for a in old["pages"]:
        b = by_number.get(a["page_number"])
        if b is None or any(
            page["status"] != "ok" or page.get("rotation")
            or any(line.get("ocr_turn") for line in page["lines"])
            for page in (a, b)
        ):
            continue
        if any(abs(a[axis] - b[axis]) > .05 * max(a[axis], b[axis]) for axis in ("width", "height")):
            continue
        if _table_readings_disagree(a, b) or any(
            sum(_vertical_line(line) for line in page["lines"]) >= 4 for page in (a, b)
        ):
            pages.append((a, b))
    return pages


def _table_bands(grid, dpi):
    _, rows, to_source, _ = grid
    for indices in _row_groups(rows, dpi):
        if len(indices) >= 3:
            bounds = _region(rows, indices)
            band = [rows[i] for i in indices]
            centers = []
            for row in band:
                x, y = (row[0][0] + row[-1][2]) / 2, _row_center(row)
                centers.append(to_source((x, y, x, y))[1])
            yield band, to_source(bounds), centers


def _paired_bands(grids, dpi):
    """Register only uniquely overlapping tables, each in its own deskewed frame."""
    old, new = [list(_table_bands(grid, dpi)) for grid in grids]

    def compatible(a, b):
        # A page can have several copies of the same form. Require substantial
        # overlap in page coordinates before registering the two local frames.
        x0, y0, x1, y1 = a[1]
        u0, v0, u1, v1 = b[1]
        return (min(x1, u1) - max(x0, u0) > .75 * max(x1 - x0, u1 - u0)
                and min(y1, v1) - max(y0, v0) > .65 * max(y1 - y0, v1 - v0))

    for a in old:
        choices = [b for b in new if compatible(a, b)]
        if len(choices) == 1 and sum(compatible(other, choices[0]) for other in old) == 1:
            yield (a, choices[0])


def _row_center(row):
    return (row[0][1] + row[0][3]) / 2


def _paired_row_indices(bands):
    """Register local row positions and leave ambiguous pairs unclaimed."""
    (old, a, old_centers), (new, b, new_centers) = bands
    pitch = median(row[0][3] - row[0][1] for rows in (old, new) for row in rows)
    top_shift, bottom_shift = b[1] - a[1], b[3] - a[3]
    if abs(top_shift - bottom_shift) <= .4 * pitch:
        shift = (top_shift + bottom_shift) / 2
    else:
        # If one version missed an outer row, scaling by the full
        # extent would gradually move every subsequent row off track.
        shift = min((top_shift, bottom_shift), key=abs)
        if abs(shift) > .35 * pitch:
            return

    def near(i, j):
        height = min(old[i][0][3] - old[i][0][1], new[j][0][3] - new[j][0][1])
        return abs(old_centers[i] + shift - new_centers[j]) < .42 * height

    for i in range(len(old)):
        choices = [j for j in range(len(new)) if near(i, j)]
        if len(choices) == 1 and sum(near(k, choices[0]) for k in range(len(old))) == 1:
            yield i, choices[0]


def _divider_centers(row):
    return [(a[2] + b[0]) / 2 for a, b in zip(row, row[1:])]


def _relative_dividers(row):
    left, right = row[0][0], row[-1][2]
    return [(x - left) / (right - left) for x in _divider_centers(row)]


def _supported_dividers(image, row, peer, peer_rows, dpi):
    """Adopt a missing cut only if its position has local vertical rule ink."""
    left, top, _, bottom = row[0]
    right = row[-1][2]
    peer_left, peer_right = peer[0][0], peer[-1][2]
    existing = _divider_centers(row)
    radius = max(2, round(5 * dpi / 300))
    min_width = round(24 * dpi / 300)
    extra = []
    for cut in _divider_centers(peer):
        if not any(other is not peer and any(abs(edge - cut) <= radius for edge in _divider_centers(other))
                   for other in peer_rows):
            continue
        x = round(left + (cut - peer_left) * (right - left) / (peer_right - peer_left))
        if min(abs(x - edge) for edge in (left, right, *existing)) < min_width:
            continue
        # The expected track is narrow and the evidence must extend into
        # each third of the band, including rows with dashed rule segments.
        strip = np.asarray(image.crop((x - radius - 3, top, x + radius + 4, bottom)), dtype=np.int16)
        ink = (strip < 135) | _thin_ink(strip.T, 3).T
        band = _normal_band(ink.T, 1).T
        coverage = band.mean(axis=0)
        parts = np.array_split(band, 3, axis=0)
        support = (coverage >= .30) & np.logical_and.reduce([part.mean(axis=0) >= .13 for part in parts])
        support[:3] = support[-3:] = False
        if support.any():
            extra.append(x - radius - 3 + int(np.argmax(np.where(support, coverage, 0))))
    if not extra:
        return row
    result = []
    cuts = iter(sorted(set(extra)))
    divider = next(cuts, None)
    for left, top, right, bottom in row:
        while divider is not None and divider < right:
            if left + min_width <= divider <= right - min_width:
                result.append((left, top, divider - 2, bottom))
                left = divider + 2
            divider = next(cuts, None)
        result.append((left, top, right, bottom))
    return result


def _project_pair(grids, bands, dpi):
    indices = list(_paired_row_indices(bands))
    if len(indices) < 3:
        return ()
    result = []
    for side, (grid, band) in enumerate(zip(grids, bands, strict=True)):
        peer = bands[1-side][0]
        result.append([_supported_dividers(grid[0], band[0][pair[side]], peer[pair[1-side]], peer, dpi)
                       for pair in indices])
    pairs = []
    for i, (old, new) in enumerate(zip(*result, strict=True)):
        if len(old) == len(new) and all(
            abs(a - b) <= .015 for a, b in zip(_relative_dividers(old), _relative_dividers(new), strict=True)
        ):
            pairs.append(i)
    complete = len(pairs) == len(bands[0][0]) == len(bands[1][0])
    return [(rows, pairs, complete) for rows in result]


def _page_grid_entries(lines, from_source, dpi):
    scale = dpi / 72

    def pixels(box):
        return from_source([v * scale for v in box])

    return [(line, pixels(line["bbox"]), [pixels(box) for box in line.get("word_boxes", ())],
             [pixels(box) for box in line.get("cell_boxes", ())])
            for line in lines]


def _reading_in_points(cell_lines, boxes, to_source, dpi):
    line = _map_reading(_row_reading(cell_lines, boxes), to_source)
    line["bbox"] = [v * 72 / dpi for v in line["bbox"]]
    line["cell_boxes"] = [[v * 72 / dpi for v in box] for box in line["cell_boxes"]]
    return line


def _read_paired_rows(grid, rows, dpi, engine, value_engine, deadline):
    image, _, to_source, _ = grid
    occupied, readings = _read_cells(image, rows, dpi, engine, value_engine, deadline, retry=True)
    failed_rows = {row for row, _ in occupied.keys() - readings.keys()}
    result = {}
    for i, boxes in enumerate(rows):
        cell_lines = [readings.get((i, j), []) for j in range(len(boxes))]
        if i in failed_rows or not any(cell_lines):
            continue
        result[i] = (_reading_in_points(cell_lines, boxes, to_source, dpi),
                     {j: lines for j, lines in enumerate(cell_lines)})
    return result


def _repair_rotated_band(missing, hits, locked, margin, outer, read_rows):
    """Replace a table read sideways inside an otherwise upright page."""
    if any(line["id"] in locked or not _inside(bbox, outer, margin) for line, bbox, _, _ in hits):
        return None

    def is_horizontal(entry):
        _, (x0, y0, x1, y1), _, _ = entry
        return x1 - x0 >= 1.4 * (y1 - y0) and y1 - y0 >= .55 * margin

    def has_reliable_text(entry):
        line = entry[0]
        return is_horizontal(entry) or (line["confidence"] >= .85 and (
            critical_tokens(line["text"]) or _deny_words(line["text"])
            or any(len(word) >= 3 for word in _accent_forms(line["text"]))))

    local = [entry[:3] for entry in hits if has_reliable_text(entry)]
    page_words, unassigned = _page_words(local, missing, margin)
    if unassigned:
        return None
    results = read_rows(missing)
    if len(results) != len(missing):
        return None
    readings = {(i, j): lines for i, (_, cells) in results.items() for j, lines in cells.items()}
    if not _grid_agrees(page_words, readings) or min(line["confidence"] for line, _ in results.values()) < .78:
        return None
    return {line["id"] for line, _, _, _ in hits}, [dict(line, disputed=True) for line, _ in results.values()]


def _refines_cells(row, boxes, previous, candidate, margin):
    """Preserve the complete reading within each pre-existing cell."""
    before, after = previous.split("\t"), candidate.split("\t")
    if len(before) != len(boxes) or len(after) != len(row):
        return False
    existing = [boxes[0][0], *_divider_centers(boxes), boxes[-1][2]]
    proposed = [row[0][0], *_divider_centers(row), row[-1][2]]
    slots = [min(range(len(proposed)), key=lambda j: abs(edge - proposed[j])) for edge in existing]
    if (slots[0] != 0 or slots[-1] != len(row)
            or any(a >= b for a, b in zip(slots, slots[1:]))
            or any(abs(edge - proposed[j]) > margin for edge, j in zip(existing, slots, strict=True))):
        return False
    return all(value.split() == " ".join(after[a:b]).split()
               for value, a, b in zip(before, slots[:-1], slots[1:], strict=True))


def _repair_band(grid, rows, paired, complete, page, locked, dpi, read_rows, row_id):
    """Read missing rows from this raster and validate against its existing text."""
    _, _, to_source, from_source = grid
    margin = round(14 * dpi / 300)
    entries = _page_grid_entries(page["lines"], from_source, dpi)
    missing = [row for row in rows if not any(
        cells and _same_slots(cells, row, 2 * margin) for _, _, _, cells in entries
    )]
    if not missing:
        return []

    bounds = _region(rows, list(range(len(rows))))
    outer = (bounds[0] - 2 * margin, bounds[1] - 2 * margin,
             bounds[2] + 2 * margin, bounds[3] + 2 * margin)
    hits = [entry for entry in entries if _center_inside(entry[1], outer)]
    plain = [entry for entry in hits if not entry[3]]
    noisy = sum(_vertical_line(line) for line, _, _, _ in plain)
    if (complete and noisy >= max(4, len(missing)) and noisy >= .55 * len(plain)
            and all(any(_same_slots(cells, row, 2 * margin) for row in rows)
                    for _, _, _, cells in hits if cells)):
        repair = _repair_rotated_band(missing, plain, locked, margin, outer, read_rows)
        if repair is None:
            return []
        removed, additions = repair
        anchors = [line for line, _, _, cells in hits if cells]
        removed.update(line["id"] for line in anchors)
        return [(removed, sorted(additions + anchors, key=lambda line: line["bbox"][1]))]

    changes, candidates, reread_plain = [], [], []
    for i in paired:
        row = rows[i]
        if row not in missing:
            continue
        matching = [entry for entry in entries if _intersects(row, entry[1])
                    or any(_intersects(row, word) for word in entry[2])]
        if not matching or any(line["id"] in locked for line, _, _, _ in matching):
            continue
        known_cells = [entry for entry in matching if entry[3]]
        if known_cells:
            # A new divider may split a prior cell. Validate the complete
            # existing reading before accepting the more detailed layout.
            if len(matching) == 1 and _within_row(row, matching[0][1]):
                candidates.append((row, matching[0]))
            continue
        # If the plain page OCR inside this row is border-corrupted (`|`) or garbled,
        # crop and read the cells from this page's own raster instead of projecting junk.
        if any("|" in line["text"] or not _reads_as_text(line["text"], line.get("confidence", 1.0))
               for line, _, _, _ in matching):
            reread_plain.append((row, matching))
            continue
        words, unassigned = _page_words([(line, bbox, boxes) for line, bbox, boxes, _ in matching], [row], margin)
        if not unassigned and words:
            # Project this page's own words into the registered slots.
            # Keep their OCR order within each cell, even for wrapped text.
            cell_lines = []
            for j, box in enumerate(row):
                slot = words.get((0, j), [])
                cell_lines.append([{"text": " ".join(word["text"] for word in slot), "bbox": box,
                                    "word_confidences": [word["word_confidences"][0] for word in slot]}]
                                  if slot else [])
            line = _reading_in_points(cell_lines, row, to_source, dpi)
            line.update(id=row_id(row), disputed=True,
                        raw_text="\n".join(previous.get("raw_text", previous["text"]) for previous, _, _, _ in matching))
            changes.append(({previous["id"] for previous, _, _, _ in matching}, [line]))

    if reread_plain:
        read_map = read_rows([row for row, _ in reread_plain])
        for i, (row, matching) in enumerate(reread_plain):
            if i in read_map:
                line, _ = read_map[i]
                # Enforce protected-mark preservation PER CELL (preventing both '| 500‰' -> '500%'
                # and moving '500‰ | 700' -> '700\t500‰' across cells).
                cell_texts = line["text"].split("\t")
                protected_sources = []
                cell_ok = True
                for prev, pbbox, pword_boxes, _ in matching:
                    toks = prev["text"].split()
                    confs = prev.get("word_confidences") or []
                    line_conf = prev.get("confidence", 1.0)
                    if pword_boxes and len(pword_boxes) == len(toks):
                        wconfs = confs if len(confs) == len(toks) else [line_conf] * len(toks)
                        by_col = defaultdict(list)
                        for tok, wbox, wc in zip(toks, pword_boxes, wconfs, strict=True):
                            clean = tok.strip("|")
                            if not clean or wc < .60 or not _protected_marks([clean]):
                                continue
                            slots = [
                                j for j, cb in enumerate(row)
                                if _center_inside(wbox, cb) and _inside(wbox, cb, margin)
                            ]
                            if len(slots) != 1 or slots[0] >= len(cell_texts):
                                cell_ok = False
                                break
                            by_col[slots[0]].append(clean)
                        if not cell_ok:
                            break
                        for col_idx, col_toks in by_col.items():
                            if not _keeps_protected_marks([" ".join(col_toks)], [cell_texts[col_idx]]):
                                cell_ok = False
                                break
                        if not cell_ok:
                            break
                    if line_conf >= .60:
                        cleaned = _strip_border_pipes(prev["text"])
                        if cleaned:
                            protected_sources.append(cleaned)
                    elif len(toks) == len(confs):
                        kept = [t.strip("|") for t, c in zip(toks, confs) if c >= .60 and t.strip("|")]
                        if kept:
                            protected_sources.append(" ".join(kept))
                if (
                    not cell_ok
                    or not _keeps_protected_marks(protected_sources, [line["text"]])
                    or not _preserves_protected_order(protected_sources, line["text"])
                ):
                    continue
                line = dict(line, disputed=True,
                            raw_text="\n".join(previous.get("raw_text", previous["text"]) for previous, _, _, _ in matching))
                changes.append(({previous["id"] for previous, _, _, _ in matching}, [line]))
            else:
                words, unassigned = _page_words([(l, b, wb) for l, b, wb, _ in matching], [row], margin)
                if not unassigned and words:
                    cell_lines = []
                    for j, box in enumerate(row):
                        slot = words.get((0, j), [])
                        cell_lines.append([{"text": " ".join(w["text"] for w in slot), "bbox": box,
                                            "word_confidences": [w["word_confidences"][0] for w in slot]}]
                                          if slot else [])
                    line = _reading_in_points(cell_lines, row, to_source, dpi)
                    line.update(id=row_id(row), disputed=True,
                                raw_text="\n".join(previous.get("raw_text", previous["text"]) for previous, _, _, _ in matching))
                    changes.append(({previous["id"] for previous, _, _, _ in matching}, [line]))

    if candidates:
        for i, (line, _) in read_rows([row for row, _ in candidates]).items():
            row, (previous, _, _, boxes) = candidates[i]
            if _refines_cells(row, boxes, previous["text"], line["text"], margin):
                refined = dict(previous, text=line["text"], bbox=line["bbox"], cell_boxes=line["cell_boxes"])
                changes.append(({previous["id"]}, [refined]))
    return changes


_VIETNAMESE = re.compile(
    "[a-zàáảãạăằắẳẵặâầấẩẫậèéẻẽẹêềếểễệìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữựỳýỷỹỵđ]+"
)
_CURRENCY_SIGNS = "$€£¥₫"
_CURRENCY_CODE = r"(?:vnđ|vnd|usd|eur|đ)"
_MONEY_UNIT = rf"(?:[{_CURRENCY_SIGNS}]|{_CURRENCY_CODE})"
_SIGNS = "-−–+"
_AMOUNT = rf"[{_SIGNS}]?\d+(?:[.,]\d+)*[%‰]?"
_ACCOUNTING_AMOUNT = re.compile(
    rf"\(\s*(?:(?P<prefix>{_MONEY_UNIT})\s*)?(?P<amount>{_AMOUNT})"
    rf"\s*(?:(?P<suffix>{_MONEY_UNIT})\s*)?\)",
    re.IGNORECASE,
)
_PROTECTED = re.compile(
    rf"\({_AMOUNT}\)|{_AMOUNT}|[{_CURRENCY_SIGNS}]|(?<![^\W\d_]){_CURRENCY_CODE}(?![^\W\d_])"
)


def _normalized(text, fold=True):
    import unicodedata

    text = unicodedata.normalize("NFC", text)
    text = text.casefold() if fold else text
    text = re.sub(rf"([{_SIGNS}])\s*({_MONEY_UNIT})\s*(?=\d)", r"\2 \1", text, flags=re.IGNORECASE)
    text = re.sub(rf"([{_SIGNS}])\s+(?=\d)", r"\1", text)      # "- 284.710" is one signed number
    text = re.sub(r"(?<=\d)\s+([%‰])", r"\1", text)              # "5 %", "5 ‰"
    text = re.sub(rf"(?<=[\d%‰])(?=[{_CURRENCY_SIGNS}]|{_CURRENCY_CODE}(?![^\W\d_]))", " ", text,
                  flags=re.IGNORECASE)  # "284.710₫", "284.710VND"
    text = re.sub(rf"([{_CURRENCY_SIGNS}]|(?<![^\W\d_]){_CURRENCY_CODE})(?=\(|[{_SIGNS}]?\d)", r"\1 ", text,
                  flags=re.IGNORECASE)  # "$5", "USD-5", "$(5)"
    # Keep the accounting sign attached to the amount and the denomination a separate token.
    return _ACCOUNTING_AMOUNT.sub(
        lambda m: " ".join(filter(None, (m["prefix"], f'({m["amount"]})', m["suffix"]))),
        text,
    )


_VOWELS = set("aàáảãạăằắẳẵặâầấẩẫậeèéẻẽẹêềếểễệiìíỉĩịoòóỏõọôồốổỗộơờớởỡợuùúủũụưừứửữựyỳýỷỹỵ")


def _well_formed(token):
    """A number, a code (K33, M-2, 01-05-2026), currency, or a word written the way words are:
    lower case, capitalised or all capitals, with a vowel. Stray glyphs (lI, GSl, lLöl) are not."""
    core = token.strip("().,:;\"'")
    if not core:
        return False
    if _PROTECTED.fullmatch(core.casefold()) or re.fullmatch(r"[A-ZĐ]{0,3}[-/.]?\d[\d./-]*", core):
        return True
    word = core.casefold()
    return (len(core) >= 2 and bool(_VIETNAMESE.fullmatch(word)) and bool(set(word) & _VOWELS)
            and (core == core.lower() or core == core.upper() or core == core[0] + core[1:].lower()))


def _strip_border_pipes(text):
    """Strip literal vertical-rule pipe glyphs so '| 500‰' is still recognized as readable evidence."""
    return " ".join(tok.strip("|") for tok in text.split() if tok.strip("|"))


def _reads_as_text(text, confidence=1.0):
    """The line is a reading of text, not of rules or stray glyphs: fair confidence and most of its
    tokens well formed. Such a line is evidence a cell reading must keep."""
    tokens = _normalized(text, fold=False).split()
    return (confidence >= 0.6 and bool(tokens)
            and sum(_well_formed(t) for t in tokens) >= 0.6 * len(tokens))


def _trusted_evidence_text(line):
    """Return readable text (or high-confidence pipe-stripped protected tokens) for single-side repair safety."""
    text = line["text"]
    conf = line.get("confidence", 1.0)
    if _reads_as_text(text, conf):
        return text
    stripped = _strip_border_pipes(text)
    if stripped and stripped != text and _reads_as_text(stripped, conf):
        return stripped
    # Even when stray glyphs lower the whole-line well-formed ratio (e.g. '| 500‰ lI lI lI' at 0.96),
    # preserve every high-confidence numeric/sign/currency/%/‰ or deny-list token on horizontal lines
    # (never treating vertical sideways-OCR garbage lines as trusted text evidence).
    if not _vertical_line(line) and conf >= .60:
        from app.extractors.ocr_lite.service import DENY_WORDS

        toks = _normalized(stripped or text, fold=False).split()
        protected_toks = [
            t for t in toks
            if _PROTECTED.fullmatch(t.casefold()) or t.casefold() in DENY_WORDS
        ]
        if protected_toks:
            return " ".join(protected_toks)
    return None


def _protected_marks(texts):
    """Exact numbers (with their sign and percent), currency, negation words and words with
    Vietnamese marks, counted per occurrence so another row's value cannot stand in for this one."""
    import unicodedata

    from app.extractors.ocr_lite.service import DENY_WORDS

    marks = Counter()
    for text in texts:
        text = _normalized(text)
        marks.update(_PROTECTED.findall(text))
        for word in re.findall(r"[^\W\d_]+", text):
            if word in DENY_WORDS or (len(word) >= 2 and _VIETNAMESE.fullmatch(word)
                                      and unicodedata.normalize("NFD", word) != word):
                marks[word] += 1
    return marks


def _keeps_protected_marks(previous, replacement):
    """A cell reading never drops a number, sign, %, currency, negation word or accented word that a
    trusted page reading had: a faint minus or leading digit can fall outside the cell crop, and a
    tone mark read wrongly in a small crop would erase a real edit."""
    return not (_protected_marks(previous) - _protected_marks(replacement))


def _same_row_fragments(lines, replacement):
    """A repair only reordered these trusted fragments of one physical row."""
    cells = replacement.get("cell_boxes") or ()
    expected = [_normalized(text).split() for text in replacement["text"].split("\t")]
    if len(cells) != len(expected) or not all(
        _reads_as_text(line["text"], line.get("confidence", 1.0)) for line in lines
    ):
        return False
    ordered = sorted(lines, key=lambda line: line["bbox"][0])
    boxes = [line["bbox"] for line in ordered]
    left, top, right, bottom = replacement["bbox"]
    if not all(left <= x0 < x1 <= right and top <= y0 < y1 <= bottom for x0, y0, x1, y1 in boxes):
        return False
    if max(box[1] for box in boxes) >= min(box[3] for box in boxes):
        return False
    if any(a[2] > b[0] for a, b in zip(boxes, boxes[1:])):
        return False
    received = [[] for _ in cells]
    for line, (x0, y0, x1, y1) in zip(ordered, boxes, strict=True):
        slots = [i for i, (left, top, right, bottom) in enumerate(cells)
                 if left <= x0 and top <= y0 and x1 <= right and y1 <= bottom]
        if len(slots) != 1:
            return False
        received[slots[0]].extend(_normalized(line["text"]).split())
    return received == expected


def _protected_sequence(text):
    """Ordered list of protected numeric/sign/currency/%/‰ tokens in left-to-right reading order."""
    return _PROTECTED.findall(_normalized(text))


def _preserves_protected_order(source_texts, dest_text):
    """Protected tokens within any single source line must keep their left-to-right order in dest."""
    dest_seq = _protected_sequence(dest_text)
    for src in source_texts:
        seq = _protected_sequence(src)
        if len(seq) < 2:
            continue
        it = iter(dest_seq)
        if not all(any(tok == item for tok in it) for item in seq):
            return False
    return True


def _keeps_cell_protected_marks(source_lines, addition):
    """Ensure a single-row cell replacement never relocates or reorders protected marks across cells."""
    cell_boxes = addition.get("cell_boxes")
    if not cell_boxes:
        return True
    cell_texts = addition["text"].split("\t")
    if len(cell_texts) != len(cell_boxes):
        return True
    by_col = defaultdict(list)
    ordered_sources = []
    for src in source_lines:
        if _vertical_line(src) or src.get("confidence", 1.0) < .60:
            continue
        cleaned = _strip_border_pipes(src["text"])
        if cleaned:
            ordered_sources.append(cleaned)
        wboxes = src.get("word_boxes") or ()
        toks = src["text"].split()
        if not wboxes or len(wboxes) != len(toks):
            continue
        wconfs = src.get("word_confidences") or [src.get("confidence", 1.0)] * len(toks)
        if len(wconfs) != len(toks):
            wconfs = [src.get("confidence", 1.0)] * len(toks)
        for tok, wbox, wc in zip(toks, wboxes, wconfs, strict=True):
            clean = tok.strip("|")
            if not clean or wc < .60 or not _protected_marks([clean]):
                continue
            slots = [j for j, cb in enumerate(cell_boxes) if _center_inside(wbox, cb)]
            if len(slots) == 1:
                by_col[slots[0]].append(clean)
    if not all(_keeps_protected_marks([" ".join(toks)], [cell_texts[col]]) for col, toks in by_col.items()):
        return False
    return _preserves_protected_order(ordered_sources, addition["text"])


def _apply_repairs(page, repairs):
    # Keep unrelated lines in the OCR engine's reading order.
    if not repairs:
        return {}
    lines = page["lines"]
    order = {line["id"]: i for i, line in enumerate(lines)}
    insertions = {}
    removed = set()
    origins = {}
    by_id = {line["id"]: line for line in lines}
    for ids, additions in repairs:
        if ids & removed:
            continue
        # Every page line that reads as text (even with a stray border pipe like '| 500‰') is
        # evidence; sideways or ruled-over readings are stray glyphs left for cell OCR to replace.
        trusted = [text for i in ids if i in by_id and (text := _trusted_evidence_text(by_id[i])) is not None]
        if not _keeps_protected_marks(trusted, [line["text"] for line in additions]):
            continue
        if len(additions) == 1 and not _keeps_cell_protected_marks([by_id[i] for i in ids if i in by_id], additions[0]):
            continue
        removed.update(ids)
        insertions[min(ids, key=order.__getitem__)] = additions
        if len(additions) == 1:
            source_ids = tuple(sorted(ids, key=order.__getitem__))
            positions = [order[i] for i in source_ids]
            if len(source_ids) == 1 or (
                positions[-1] - positions[0] + 1 == len(positions)
                and _same_row_fragments([by_id[i] for i in source_ids], additions[0])
            ):
                origins[additions[0]["id"]] = source_ids
    updated = []
    for line in lines:
        if line["id"] in insertions:
            updated.extend(insertions[line["id"]])
        elif line["id"] not in removed:
            updated.append(line)
    page["lines"] = updated
    page["mean_confidence"] = round(sum(line["confidence"] for line in page["lines"]) / len(page["lines"]), 4)
    return origins


def _before_cell_repairs(original, repaired, origins):
    # An exact reconstruction of one physical row can replace out-of-order OCR fragments
    # in the evidence stream. Use its ID in both streams, keeping the raw owners for recovery.
    grouped, rest = {}, set()
    for line in repaired:
        source = origins.get(line["id"], ())
        if len(source) > 1:
            grouped[source[0]] = line
            rest.update(source[1:])
    return [grouped.get(i, line) for i, line in original.items() if i not in rest]


def _repair_pair(images, pages, locked, dpi, engine, value_engine, deadline):
    grids = [_projected_grid(image, dpi) for image in images]
    if not any(grid[1] for grid in grids):
        return
    # A dark or faint local grid can confirm a candidate when the full-page
    # projection is fragmented on one scan.
    grids = [grid if grid[1] else table_grid(image, dpi) for image, grid in zip(images, grids, strict=True)]
    updates = [[], []]
    next_ids = [
        max((int(line["id"].rsplit("-l", 1)[-1]) for line in page["lines"]), default=-1) + 1
        for page in pages
    ]
    for bands in _paired_bands(grids, dpi):
        for side, (rows, paired, complete) in enumerate(_project_pair(grids, bands, dpi)):
            if not paired:
                continue
            grid, page = grids[side], pages[side]
            # Reserve every detected slot before reading. Skipping a locked
            # line or rejecting another row must not change later OCR IDs.
            slots = {tuple(row): next_ids[side] + i for i, row in enumerate(rows)}
            next_ids[side] += len(rows)

            def row_id(row):
                return f'p{page["page_number"]}-l{slots[tuple(row)]}'

            def read_rows(candidates):
                result = _read_paired_rows(grid, candidates, dpi, engine, value_engine,
                                           min(deadline, time.monotonic() + 8))
                for i, (line, _) in result.items():
                    line["id"] = row_id(candidates[i])
                return result

            updates[side].extend(_repair_band(grid, rows, paired, complete, page, locked[side], dpi, read_rows, row_id))
    # A difference between the versions that both trusted page readings attest must survive the cell
    # readings: a misread cell crop can make the versions agree (a sign dropped in one row and added
    # in another, thuê/thuế). When it does not, the page lines carrying it are added back at the end
    # of the page on both versions, marked disputed, so the comparison still reports it.
    original = [{line["id"]: line for line in page["lines"]} for page in pages]
    origins = [_apply_repairs(page, repairs) for page, repairs in zip(pages, updates, strict=True)]
    if not any(updates):
        return

    def raw_owners(side, ids):
        return tuple(dict.fromkeys(source for i in ids for source in origins[side].get(i, (i,))))

    before = _attested_edits(*(
        _before_cell_repairs(lines, page["lines"], side_origins)
        for lines, page, side_origins in zip(original, pages, origins, strict=True)
    ))
    if before:
        after = Counter()
        for signature, old_ids, new_ids in _attested_edits(*(page["lines"] for page in pages)):
            after[signature, raw_owners(0, old_ids), raw_owners(1, new_ids)] += 1
        missing = []
        for signature, old_ids, new_ids in before:
            occurrence = signature, raw_owners(0, old_ids), raw_owners(1, new_ids)
            # One repaired occurrence can attest only its own original rows. Repairs with
            # ambiguous line provenance leave the original evidence available for review.
            if after[occurrence]:
                after[occurrence] -= 1
            else:
                missing.append(occurrence[1:])
        for side, page in enumerate(pages):
            ids = list(dict.fromkeys(i for owners in missing for i in owners[side]))
            if not ids:
                continue
            top = max(int(line["id"].rsplit("-l", 1)[-1]) for line in page["lines"])
            page["lines"] = page["lines"] + [
                dict(original[side][i], disputed=True, id=f'p{page["page_number"]}-l{top + k + 1}')
                for k, i in enumerate(ids)]


_ATTESTED_SPAN = 4


def _attested_edits(old_lines, new_lines):
    """Small edits of protected tokens between the trusted page lines of the two versions.

    The trusted lines of the two pages are diffed word by word in reading order. A small edit next to
    matching words (a sign, a digit, %, currency, a negation word or a tone mark changed) is attested
    by both readings; a row read on one page only (the other page garbled it) shows as a long
    one-sided run instead and attests nothing unless both boundaries are inside the same trusted
    line on each page. A two-sided replacement can contain several changed cells in a row.
    If each page has only one trusted reading, preserve its protected disagreement even
    without a matching word. There may be no other legible text around a faint amount.
    Returns (signature, old line ids, new line ids) per edit."""
    from difflib import SequenceMatcher

    def stream(lines):
        tokens, owners = [], []
        for line in lines:
            if _reads_as_text(line["text"], line.get("confidence", 1.0)):
                for token in _normalized(line["text"]).split():
                    tokens.append(token)
                    owners.append(line["id"])
        return tokens, owners

    def edit_owners(owners, start, stop, opposite, other_start, other_stop):
        if start < stop:
            return list(dict.fromkeys(owners[start:stop]))
        neighbors = list(dict.fromkeys(owners[max(0, start - 1):start + 1]))
        if len(neighbors) < 2:
            return neighbors
        # At a line boundary, use the neighbor on the side where the changed text
        # still shares a source line. If neither neighbor is unique, keep both.
        shares_left = other_start > 0 and opposite[other_start - 1] == opposite[other_start]
        shares_right = other_stop < len(opposite) and opposite[other_stop - 1] == opposite[other_stop]
        if shares_left != shares_right:
            return [neighbors[0 if shares_left else 1]]
        return neighbors

    (a, a_ids), (b, b_ids) = stream(old_lines), stream(new_lines)
    single_line_pair = len(set(a_ids)) == len(set(b_ids)) == 1
    edits = []
    opcodes = SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    for index, (tag, i1, i2, j1, j2) in enumerate(opcodes):
        if tag == "equal":
            continue
        before = index > 0 and opcodes[index - 1][0] == "equal"
        after = index + 1 < len(opcodes) and opcodes[index + 1][0] == "equal"
        if tag != "replace" and max(i2 - i1, j2 - j1) > _ATTESTED_SPAN:
            if not (before and after and a_ids[i1 - 1] == a_ids[i2] and b_ids[j1 - 1] == b_ids[j2]):
                continue
        if not (before or after or (tag == "replace" and single_line_pair)):
            continue
        old_marks, new_marks = _protected_marks([" ".join(a[i1:i2])]), _protected_marks([" ".join(b[j1:j2])])
        if old_marks == new_marks:
            continue
        signature = (frozenset((old_marks - new_marks).items()), frozenset((new_marks - old_marks).items()))
        edits.append((signature,
                      edit_owners(a_ids, i1, i2, b_ids, j1, j2),
                      edit_owners(b_ids, j1, j2, a_ids, i1, i2)))
    return edits


def _render_table_page(pdf, number, dpi):
    from contextlib import closing

    from app.extractors.ocr_lite.limits import render_scale

    with closing(pdf[number - 1]) as page:
        with closing(page.render(scale=render_scale(page, dpi), grayscale=True, may_draw_forms=True)) as bitmap:
            with bitmap.to_pil() as image:
                return image.copy()


def main():
    import argparse
    from contextlib import ExitStack
    import json

    from app.extractors.ocr_lite.engines import TesseractEngine, get_engine
    from app.extractors.ocr_lite.limits import RenderLimit, isolate_runner

    parser = argparse.ArgumentParser(description="Recover paired scan table geometry.")
    parser.add_argument("input", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--dpi", type=int, required=True)
    parser.add_argument("--timeout", type=float, required=True)
    args = parser.parse_args()
    isolate_runner()

    import pypdfium2

    request = json.loads(args.input.read_text(encoding="utf-8"))
    data, paths, locked = (request[key] for key in ("data", "paths", "locked"))
    engine = get_engine()
    cell_engine = TesseractEngine(engine.lang, 6, binary=engine.binary, tessdata_dir=engine.tessdata_dir)
    value_engine = TesseractEngine(engine.lang, 7, binary=engine.binary, tessdata_dir=engine.tessdata_dir)
    deadline = time.monotonic() + args.timeout
    updates = []
    with ExitStack() as documents:
        pdfs = [documents.enter_context(pypdfium2.PdfDocument(paths[side])) for side in ("old", "new")]
        for pages in paired_table_pages(data):
            if deadline - time.monotonic() < 1:
                break
            with ExitStack() as images:
                try:
                    rasters = [images.enter_context(_render_table_page(pdf, page["page_number"], args.dpi))
                               for pdf, page in zip(pdfs, pages, strict=True)]
                    before = [page["lines"] for page in pages]
                    _repair_pair(rasters, pages, locked, args.dpi, cell_engine, value_engine, deadline)
                    if any(page["lines"] is not lines for page, lines in zip(pages, before, strict=True)):
                        updates.append({"page_number": pages[0]["page_number"], "old": pages[0], "new": pages[1]})
                except (RenderLimit, TimeoutError):
                    continue
    args.output.write_text(json.dumps({"page_count": data["old"]["page_count"], "pages": updates},
                                      ensure_ascii=False), encoding="utf-8")


if __name__ == "__main__":
    main()
