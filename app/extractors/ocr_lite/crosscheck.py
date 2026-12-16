"""Cross-version check of OCR disagreements (runs in its own isolated process).

Two scans of the same page are OCR'd independently, so the same ink can come back as two different
strings. For every pair of pages that were both OCR'd, this step:

1. registers the new page onto the old one from words that occur once on each page;
2. groups lines that occupy the same place on both pages and diffs their words;
3. for each disagreement, crops the same region from both page images and reads both crops again,
   in the same way, under three image variants;
4. treats a disagreement as a misreading only when the two crops read the same (majority), no ink
   component is present on one side and absent on the other, and, for numbers, signs, currency,
   percentages and meaning-changing words, all three variant readings agree.

A misread group gets one reading on both sides (the reading of the side the OCR was more confident
about); everything else stays as read and the text comparison reports it. Nothing is hidden: a
replaced line keeps its own reading in ``raw_text`` and is marked ``cross_checked``.
"""

from __future__ import annotations

import argparse
from collections import Counter
import copy
import difflib
import json
import os
import random
import re
import subprocess
import sys
import tempfile
import time
import unicodedata

import numpy as np
from PIL import Image

from app.extractors.ocr_lite import visual

DPI = visual.DPI
SCALE = DPI / 72.0
MAX_SPANS = 220          # per page pair
MAX_GROUP_LINES = 6
GAP = 36                 # px between stacked crops
# Ink identical within these limits settles a non-sign disagreement (see ``visual.same_region``).
STRICT_BLOB = 0.004
STRICT_RESIDUE = 0.01
# Off by default: independent probes found real edits the eroded binary ink test measures as
# identical even with ``_ink_decidable`` (1,500/1.500 next to OCR noise, số/sổ. with a trailing
# mark, mục i/mục l, a faint leading digit). Kept for experiments until a grey-level test is validated.
INK_STRICT = os.environ.get("CONTRACTDIFF_XCHECK_INK_STRICT") == "1"
_DEBUG = os.environ.get("CONTRACTDIFF_XCHECK_DEBUG") == "1"
CRITICAL_CHARS = re.compile(r"[0-9%$€£¥₫đĐ+\-−–,.]")
_EDGE = " \t|'\"`‘’“”[]{}_~*•·"


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", " ".join(text.split())).strip(_EDGE)


_SIGNIFICANT = re.compile(r"[%$€£¥₫+\-−–,.:/]")


_HARD = re.compile(r"[%$€£¥₫+\-−–()đĐ]")
_SEPARATORS = re.compile(r"[,.:/]")


def _changed_chars(a: str, b: str) -> str:
    changed = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            changed.append(a[i1:i2] + b[j1:j2])
    return "".join(changed)


def _hard(a: str, b: str) -> bool:
    """Sign, currency, percent, đ/d and meaning-word changes: a page OCR difference here is never
    overruled by re-reading, since a thin sign or bar can vanish in a crop on both sides alike."""
    from app.extractors.ocr_lite.service import DENY_WORDS

    from app.extractors.ocr_lite.critical import critical_tokens

    if _HARD.search(_changed_chars(a, b)):
        return True
    words = [[x for x in critical_tokens(text) if not x[0].isdigit()] for text in (a, b)]
    if words[0] != words[1]:
        return True
    def letters(text):
        return Counter(re.findall(r"[^\W\d_]+", unicodedata.normalize("NFC", text).casefold()))

    old_words, new_words = letters(a), letters(b)
    deny = lambda words: Counter({w: n for w, n in words.items() if w in DENY_WORDS})
    return deny(old_words) != deny(new_words) or (_critical_words(a + " " + b) and old_words != new_words)


_DIGITS = set("0123456789")
_DIGIT_LOOKALIKES = set("SsGgBbOoQqZzTAD")


_BAR_AS_ONE = str.maketrans("Il|!ij", "111111")
_NUMERIC_BARS = re.compile(r"(?<=\d)[Il|!ij]+|[Il|!ij]+(?=\d)|(?<![^\W\d_])[Il|!ij]+(?![^\W\d_])")


def _read_numeric_bars(text: str) -> str:
    return _NUMERIC_BARS.sub(lambda match: match[0].translate(_BAR_AS_ONE), text)


def _digit_content(text: str) -> str:
    """Keep token boundaries and read bars beside digits or in isolation as 1."""
    tokens = _read_numeric_bars(text).split()
    digits = ["".join(c for c in token if c in _DIGITS) for token in tokens]
    return " ".join(filter(None, digits))


def _different_digit_readings(a: str, b: str) -> bool:
    if _digit_content(a) != _digit_content(b):
        return True
    actual_a = "".join(c for c in a if c in _DIGITS)
    actual_b = "".join(c for c in b if c in _DIGITS)
    # A bar can account for a different digit only at the same position in the reading.
    return actual_a != actual_b and _read_numeric_bars(a) != _read_numeric_bars(b)


def _ink_decidable(a: str, b: str) -> bool:
    """Whether identical ink can settle a disagreement between readings ``a`` and ``b``.

    Calibration on 2,016 minimal pairs (9-13 pt, 150-300 DPI, JPEG, skew, blur) shows the binary ink
    test cannot see an in-place tone-mark swap (số/sổ, đổi/đối, bảo/báo), d/đ, a comma turned into a
    point, or some digit swaps (6/8, 5/6): those real edits can measure as identical ink. So a pair of
    readings that differ only in such marks is never settled on ink; a real edit of the kind the two
    readings suggest (a letter for a digit, a bracket, a bar, a missing or extra letter) always leaves
    measurable ink."""
    def base(text):
        decomposed = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
        return "".join(c for c in decomposed if not unicodedata.combining(c))

    if _different_digit_readings(a, b):
        # A digit added, dropped or changed (88.000/188.000, a faint leading 1) can leave no
        # residue once binarised: only a bar read as 1 (I, l, |) may settle on ink.
        return False
    if (set(a) | set(b)) & _DIGITS:
        # Around numbers a real digit edit that both scans misread must not pass as a letter
        # misreading: letters that look like digits (S/5, G/6, B/8, O/0, Z/2, T/7, A/4, q/9) never
        # settle on ink, and neither does a digit read as another digit (checked below).
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
            if tag != "equal" and (set(a[i1:i2]) | set(b[j1:j2])) & _DIGIT_LOOKALIKES:
                return False
    if base(a) == base(b) or base(a).lower() == base(b).lower():
        return False  # only tone marks, hats, horns, breves or the bar of đ differ
    if a.replace(",", ".") == b.replace(",", "."):
        return False  # only the decimal separators differ
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        removed, added = set(a[i1:i2]), set(b[j1:j2])
        if (removed & _DIGITS) and (added & _DIGITS):
            return False  # one digit read as another
        if tag != "replace" and (removed | added) <= set(".,"):
            return False  # a separator added or dropped
        if tag == "replace" and base(a[i1:i2]) == base(b[j1:j2]):
            return False  # a diacritic swap inside a longer difference
    return True


def _critical(a: str, b: str) -> bool:
    """Numbers, signs, separators, currency and meaning-changing words need unanimous evidence."""
    from app.extractors.ocr_lite.service import DENY_WORDS

    if any(c.isdigit() for c in a + b):
        return True
    changed = []
    for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag != "equal":
            changed.append(a[i1:i2] + b[j1:j2])
    if _SIGNIFICANT.search("".join(changed)) or ("đ" in "".join(changed).lower()):
        return True
    words = {w.lower().strip(".,;:") for w in (a + " " + b).split()}
    return bool(words & DENY_WORDS)


# ---------------------------------------------------------------- page tokens

def _tokens(line: dict) -> list[dict]:
    """Content tokens of a line with a region (points) each; separators are kept for rebuilding."""
    text = line["text"]
    cells = line.get("cell_boxes")
    out = []
    if cells and len(cells) == text.count("\t") + 1 and "\n" not in text:
        for index, (cell, box) in enumerate(zip(text.split("\t"), cells)):
            if index:
                out.append({"sep": "\t"})
            for word in cell.split():
                out.append({"text": word, "box": list(box), "cell": index})
        return out
    words = text.split()
    boxes = line.get("word_boxes") or []
    if len(boxes) != len(words):
        boxes = [line["bbox"]] * len(words)
    return [{"text": w, "box": list(b)} for w, b in zip(words, boxes)]


def _content(tokens):
    return [t for t in tokens if "text" in t]


# ---------------------------------------------------------------- registration

def _fit(src, dst):
    """Least-squares similarity transform (a, b, tx, ty): x' = a x - b y + tx, y' = b x + a y + ty."""
    rows, rhs = [], []
    for (x, y), (u, v) in zip(src, dst):
        rows += [[x, -y, 1, 0], [y, x, 0, 1]]
        rhs += [u, v]
    sol, *_ = np.linalg.lstsq(np.asarray(rows, float), np.asarray(rhs, float), rcond=None)
    return tuple(sol)


def _apply(t, x, y):
    a, b, tx, ty = t
    return a * x - b * y + tx, b * x + a * y + ty


def map_box(t, box):
    xs, ys = [], []
    for x, y in ((box[0], box[1]), (box[2], box[1]), (box[0], box[3]), (box[2], box[3])):
        u, v = _apply(t, x, y)
        xs.append(u)
        ys.append(v)
    return [min(xs), min(ys), max(xs), max(ys)]


def invert(t):
    a, b, tx, ty = t
    det = a * a + b * b
    ia, ib = a / det, -b / det
    return (ia, ib, -(ia * tx - ib * ty), -(ib * tx + ia * ty))


def register(old_lines, new_lines, seed=7):
    """Similarity transform old -> new from words that occur exactly once on each page."""
    def anchors(lines):
        seen = Counter()
        where = {}
        for line in lines:
            for tok in _content(_tokens(line)):
                key = tok["text"].lower()
                if sum(c.isalnum() for c in key) < 3 or tok.get("cell") is not None:
                    continue
                seen[key] += 1
                b = tok["box"]
                where[key] = ((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)
        return {k: where[k] for k, n in seen.items() if n == 1}

    a, b = anchors(old_lines), anchors(new_lines)
    keys = sorted(set(a) & set(b))
    if len(keys) < 6:
        return None
    src = [a[k] for k in keys]
    dst = [b[k] for k in keys]
    rng = random.Random(seed)
    best, best_in = None, []
    for _ in range(min(400, len(keys) * len(keys))):
        i, j = rng.sample(range(len(keys)), 2)
        if abs(src[i][0] - src[j][0]) + abs(src[i][1] - src[j][1]) < 50:
            continue
        t = _fit([src[i], src[j]], [dst[i], dst[j]])
        scale = (t[0] ** 2 + t[1] ** 2) ** 0.5
        if not 0.9 < scale < 1.1:
            continue
        inliers = [k for k in range(len(keys)) if
                   abs(_apply(t, *src[k])[0] - dst[k][0]) + abs(_apply(t, *src[k])[1] - dst[k][1]) < 4.0]
        if len(inliers) > len(best_in):
            best, best_in = t, inliers
    if best is None or len(best_in) < max(6, 0.35 * len(keys)):
        return None
    return _fit([src[k] for k in best_in], [dst[k] for k in best_in])


# ---------------------------------------------------------------- grouping

def _overlap(a, b):
    v = min(a[3], b[3]) - max(a[1], b[1])
    h = min(a[2], b[2]) - max(a[0], b[0])
    hv = min(a[3] - a[1], b[3] - b[1])
    hw = min(a[2] - a[0], b[2] - b[0])
    return v > 0.5 * hv and h > 0.25 * hw


def groups(old_lines, new_lines, t):
    mapped = [map_box(t, line["bbox"]) for line in old_lines]
    parent = list(range(len(old_lines) + len(new_lines)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for i, box in enumerate(mapped):
        for j, line in enumerate(new_lines):
            if _overlap(box, line["bbox"]):
                parent[find(i)] = find(len(old_lines) + j)
    out = {}
    for i in range(len(old_lines)):
        out.setdefault(find(i), ([], []))[0].append(i)
    for j in range(len(new_lines)):
        out.setdefault(find(len(old_lines) + j), ([], []))[1].append(j)
    return list(out.values())


# ---------------------------------------------------------------- images

def render(path, numbers):
    import pypdfium2 as pdfium
    from app.extractors.ocr_lite.limits import render_scale

    pdf = pdfium.PdfDocument(path)
    out = {}
    try:
        for number in numbers:
            page = pdf[number - 1]
            try:
                if page.get_rotation() % 360:
                    continue
                render_scale(page, DPI)
                bitmap = page.render(scale=SCALE, grayscale=True)
                out[number] = np.asarray(bitmap.to_pil().convert("L")).copy()
                bitmap.close()
            finally:
                page.close()
    finally:
        pdf.close()
    return out


def _px(box):
    return [v * SCALE for v in box]


def _union(boxes):
    return [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]


def orphan_ink(a: np.ndarray, b: np.ndarray, height: float) -> bool:
    """True when an ink component of one crop has no counterpart in the other (a lost comma, sign…)."""
    A, B = visual.ink(a, height), visual.ink(b, height)
    if A.sum() == 0 and B.sum() == 0:
        return False
    if A.sum() == 0 or B.sum() == 0:
        return True
    reach = max(3, int(round(0.25 * height)))
    best, shift = -1, (0, 0)
    near = visual.dilate(A, 1)
    for dy in range(-reach, reach + 1):
        for dx in range(-reach, reach + 1):
            score = int((near & visual._shifted(B, dy, dx)).sum())
            if score > best:
                best, shift = score, (dy, dx)
    B = visual._shifted(B, *shift)
    tol = max(1, int(round(0.08 * height)))
    floor = 0.01 * height * height
    for own, other in ((A, B), (B, A)):
        cover = visual.dilate(other, tol)
        for pixels in _component_pixels(own):
            if len(pixels) < floor:
                continue
            ys, xs = zip(*pixels)
            hit = cover[list(ys), list(xs)].sum()
            if hit < 0.25 * len(pixels):
                return True
    return False


def _safe_orphan(a, b, height):
    try:
        return orphan_ink(a, b, height)
    except (ValueError, IndexError):
        return True


def _component_pixels(mask):
    ys, xs = np.nonzero(mask)
    points = set(zip(ys.tolist(), xs.tolist()))
    seen = set()
    for start in list(points):
        if start in seen:
            continue
        stack, comp = [start], []
        seen.add(start)
        while stack:
            y, x = stack.pop()
            comp.append((y, x))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    n = (y + dy, x + dx)
                    if n in points and n not in seen:
                        seen.add(n)
                        stack.append(n)
        yield comp


# ---------------------------------------------------------------- batch reading

def _without_rules(gray: np.ndarray) -> np.ndarray:
    """Paint table rules white so a cell crop reads as text only."""
    height = max(12.0, min(gray.shape[0], 60) * 0.6)
    full = gray < visual._otsu(gray)
    text = visual.ink(gray, height)
    out = gray.copy()
    out[visual.dilate(full & ~text, 1) & ~text] = 255
    return out


def _variants(gray: np.ndarray):
    gray = _without_rules(gray)
    image = Image.fromarray(gray)
    if image.height < 56:
        factor = 56 / image.height
        image = image.resize((max(1, round(image.width * factor)), 56), Image.BICUBIC)
        gray = np.asarray(image)
    binary = Image.fromarray(np.where(gray < visual._otsu(gray), 0, 255).astype(np.uint8))
    up = image.resize((image.width * 3 // 2, image.height * 3 // 2), Image.BICUBIC)
    return [(image, 1.0), (binary, 1.0), (up, 1.5)]


SHEET_MAX_HEIGHT = 12000
SHEET_MAX_PIXELS = 12_000_000


def _read_sheet(items, index, tesseract, lang, tmp, deadline) -> list[str]:
    width = min(30000, max(img.width for img, _ in items) + 2 * GAP)
    height = sum(img.height + GAP for img, _ in items) + GAP
    sheet = Image.new("L", (width, height), 255)
    bands, y = [], GAP
    for img, _ in items:
        sheet.paste(img, (GAP, y))
        bands.append((y, y + img.height))
        y += img.height + GAP
    path = os.path.join(tmp, f"sheet-{index}.png")
    sheet.save(path)
    budget = deadline - time.monotonic()
    if budget <= 1:
        raise TimeoutError
    proc = subprocess.run([tesseract, path, "-", "-l", lang, "--psm", "6", "--dpi", str(int(DPI * items[0][1])),
                           "-c", "tessedit_create_tsv=1"], capture_output=True, timeout=budget,
                          env=dict(os.environ, OMP_THREAD_LIMIT="1"))
    if proc.returncode != 0:
        return [""] * len(items)
    words = [[] for _ in items]
    for row in proc.stdout.decode("utf-8", "replace").splitlines()[1:]:
        parts = row.split("\t")
        if len(parts) < 12 or parts[0] != "5" or not parts[11].strip():
            continue
        top, h = int(parts[7]), int(parts[9])
        centre = top + h / 2
        for k, (b0, b1) in enumerate(bands):
            if b0 - GAP / 2 <= centre < b1 + GAP / 2:
                words[k].append((int(parts[2]), int(parts[3]), int(parts[4]), int(parts[6]), parts[11]))
                break
    out = []
    for ws in words:
        ws.sort()
        out.append(_norm(" ".join(w[-1] for w in ws)))
    return out


def read_batch(crops: list[np.ndarray], tesseract: str, lang: str, tmp: str, deadline: float) -> list[list[str]]:
    """Read every crop under three variants; returns per crop a list of three strings."""
    readings = [[] for _ in crops]
    if not crops:
        return readings
    per_variant = [[] for _ in range(3)]
    for gray in crops:
        for index, (image, factor) in enumerate(_variants(gray)):
            per_variant[index].append((image, factor))
    for index, items in enumerate(per_variant):
        # Sheets stay well inside Tesseract's image limits; a failed sheet leaves its readings empty
        # (an empty reading never counts as agreement).
        start = 0
        while start < len(items):
            stop, height = start, GAP
            while stop < len(items) and (stop == start or (
                    height + items[stop][0].height + GAP <= SHEET_MAX_HEIGHT
                    and (height + items[stop][0].height) * max(i.width for i, _ in items[start:stop + 1])
                    <= SHEET_MAX_PIXELS)):
                height += items[stop][0].height + GAP
                stop += 1
            for k, text in enumerate(_read_sheet(items[start:stop], index, tesseract, lang, tmp, deadline)):
                readings[start + k].append(text)
            start = stop
    return readings


# ---------------------------------------------------------------- decisions

def _mode(values):
    value, count = Counter(values).most_common(1)[0]
    return value if count >= 2 else None


_EDGE_MARKS = re.compile(r"^[^\w%$€£¥₫+\-−–(]+|[^\w%$€£¥₫\-−–)]+$")


def _core(text: str) -> str:
    return _EDGE_MARKS.sub("", text)


_NUMBER = re.compile(r"^[-+−–(]?[$€£¥₫]?\d[\d.,/:]*%?[)]?$")
_JUNK_CHARS = set("|[]{}<>‹›^~_¬⁄“”„`¡¿‡*•")


def _lexical(token: str) -> bool:
    """A plausible word or number (as opposed to a reading of a stamp, a rule or noise)."""
    core = token.strip(".,;:!?()\"'")
    if not core or any(c in _JUNK_CHARS for c in core):
        return False
    if _NUMBER.match(core):
        return True
    if not core.isalpha() or len(core) > 8:
        return False
    if any(c.islower() for c in core[1:]) and any(c.isupper() for c in core[1:]):
        return False
    bases = unicodedata.normalize("NFD", core.lower())
    return any(c in "aeiouy" for c in bases)


def _critical_words(text: str) -> bool:
    from app.extractors.ocr_lite.service import DENY_WORDS
    words = {w.lower().strip(".,;:()[]|") for w in text.split()}
    return bool(words & DENY_WORDS) or bool(re.search(r"(?i)jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|not|non|void", text))


def junk(text: str) -> bool:
    tokens = text.split()
    if not tokens:
        return True
    return sum(_lexical(t) for t in tokens) < 0.5 * len(tokens)


def _contains(read: str, phrase: list[str]) -> bool:
    words = [_core(w) for w in read.split()]
    words = [w for w in words if w]
    n = len(phrase)
    return n > 0 and any(words[i:i + n] == phrase for i in range(len(words) - n + 1))


def _agrees_with_page(reading: str, old_text: str, new_text: str) -> bool:
    """The agreed re-reading contains one of the two page readings (not a third reading)."""
    for text in (old_text, new_text):
        phrase = [w for w in (_core(x) for x in text.split()) if w]
        if phrase and _contains(reading, phrase):
            return True
    return False


def distinguishes(old_reads, new_reads, old_text: str, new_text: str) -> bool:
    """The re-reads tell the two sides apart the way the page OCR did."""
    phrases = [[w for w in (_core(x) for x in text.split()) if w] for text in (old_text, new_text)]
    if not phrases[0] or not phrases[1] or phrases[0] == phrases[1]:
        return False
    own_old = sum(_contains(r, phrases[0]) and not _contains(r, phrases[1]) for r in old_reads)
    own_new = sum(_contains(r, phrases[1]) and not _contains(r, phrases[0]) for r in new_reads)
    return own_old >= 2 and own_new >= 2


def misreading(old_reads, new_reads, orphan: bool, critical: bool, old_text: str = "", new_text: str = "") -> bool:
    """True when re-reading both crops supports one of the two page readings on both sides alike.
    Every vote must be present: a missing or failed re-read keeps the change."""
    if orphan or len(old_reads) < 3 or len(new_reads) < 3:
        return False
    whole_old, whole_new = [_core(r) for r in old_reads], [_core(r) for r in new_reads]
    if not all(whole_old) or not all(whole_new):
        return False
    phrases = [[w for w in (_core(x) for x in text.split()) if w] for text in (old_text, new_text)]
    readings = [" ".join(p) for p in phrases]
    if critical:
        # Numbers: all six re-reads identical and equal to one of the two page readings.
        agreed = set(whole_old) | set(whole_new)
        return len(agreed) == 1 and _agrees_with_page(agreed.pop(), old_text, new_text)
    mode_old, mode_new = _mode(whole_old), _mode(whole_new)
    if mode_old is not None and mode_old == mode_new and _agrees_with_page(mode_old, old_text, new_text):
        return True
    if phrases[0] == phrases[1]:
        return False
    counts = [(sum(_contains(r, p) for r in old_reads), sum(_contains(r, p) for r in new_reads)) for p in phrases]
    for k, phrase in enumerate(phrases):
        other = counts[1 - k]
        if phrase and counts[k][0] >= 2 and counts[k][1] >= 2 and abs(other[0] - other[1]) <= 1:
            return True
    return False


def _confidence(lines):
    values = [line.get("confidence", 0.0) for line in lines]
    return sum(values) / len(values) if values else 0.0


def _line_tokens(lines):
    """Per line token lists (separators included) and the flat content list with back references."""
    per_line, flat = [], []
    for li, line in enumerate(lines):
        toks = _tokens(line)
        for pos, tok in enumerate(toks):
            if "text" in tok:
                tok["line"], tok["pos"] = li, pos
                flat.append(tok)
        per_line.append(toks)
    return per_line, flat


def _rebuild_line(line, toks):
    """Write edited tokens back into a copy of ``line`` (text, word boxes)."""
    out = dict(line)
    if line.get("cell_boxes") and any("sep" in t for t in toks) or (line.get("cell_boxes") and "\t" not in line["text"]
                                                                    and len(line["cell_boxes"]) == 1):
        cells, current = [], []
        for tok in toks:
            if "sep" in tok:
                cells.append(current)
                current = []
            elif not tok.get("dropped"):
                current.append(tok["text"])
        cells.append(current)
        out["text"] = "\t".join(" ".join(c) for c in cells)
        if len(out["text"].split()) != len(line["text"].split()):
            out.pop("word_confidences", None)
        return out
    words, boxes = [], []
    for tok in toks:
        if "text" not in tok or tok.get("dropped"):
            continue
        for word in tok["text"].split():
            words.append(word)
            boxes.append(tok["box"])
    out["text"] = " ".join(words)
    shared = len({tuple(b) for b in boxes}) != len(boxes)
    if line.get("word_boxes") and not shared:
        out["word_boxes"] = [[round(v, 2) for v in box] for box in boxes]
    else:
        out.pop("word_boxes", None)
    if len(words) != len(line["text"].split()):
        out.pop("word_confidences", None)
    return out


def _translation(old_img, new_img):
    """Fallback transform: translation from phase correlation of the two pages (same size only)."""
    if old_img.shape != new_img.shape:
        return None
    f = 4
    a = (255 - old_img[::f, ::f].astype(np.float32))
    b = (255 - new_img[::f, ::f].astype(np.float32))
    fa, fb = np.fft.rfft2(a), np.fft.rfft2(b)
    cross = fb * np.conj(fa)
    cross /= np.maximum(np.abs(cross), 1e-9)
    corr = np.fft.irfft2(cross, s=a.shape)
    peak = np.unravel_index(int(np.argmax(corr)), corr.shape)
    if corr[peak] < 0.05:
        return None
    dy, dx = (p if p <= n // 2 else p - n for p, n in zip(peak, corr.shape))
    return (1.0, 0.0, dx * f / SCALE, dy * f / SCALE)


def check_pair(old_page, new_page, old_img, new_img, tesseract, lang, tmp, deadline):
    """Returns (new old_lines, new new_lines, stats) for one page pair."""
    old_lines, new_lines = old_page["lines"], new_page["lines"]
    t = register(old_lines, new_lines) or _translation(old_img, new_img)
    stats = {"page": old_page["page_number"], "registered": t is not None, "groups": 0, "spans": 0,
             "misread_spans": 0, "unified_groups": 0, "patched_spans": 0, "tall_spans": 0}
    if t is None:
        return old_lines, new_lines, stats
    ti = invert(t)
    old_per_line, _ = _line_tokens(old_lines)
    new_per_line, _ = _line_tokens(new_lines)
    work = []
    crops_old, crops_new, meta = [], [], []
    for old_idx, new_idx in groups(old_lines, new_lines, t):
        if not old_idx or not new_idx or len(old_idx) + len(new_idx) > MAX_GROUP_LINES:
            continue
        if any(old_lines[i].get("locked") for i in old_idx) or any(new_lines[j].get("locked") for j in new_idx):
            continue
        o_lines = [old_lines[i] for i in old_idx]
        n_lines = [new_lines[j] for j in new_idx]
        o_tok = [tok for i in old_idx for tok in old_per_line[i] if "text" in tok]
        n_tok = [tok for j in new_idx for tok in new_per_line[j] if "text" in tok]
        o_words = [tok["text"] for tok in o_tok]
        n_words = [tok["text"] for tok in n_tok]
        o_keys = [(tok.get("cell"), tok["text"]) for tok in o_tok]
        n_keys = [(tok.get("cell"), tok["text"]) for tok in n_tok]
        structure_same = ([bool(l.get("cell_boxes")) for l in o_lines] == [bool(l.get("cell_boxes")) for l in n_lines]
                          and [l["text"].count("\t") for l in o_lines] == [l["text"].count("\t") for l in n_lines])
        if o_keys == n_keys and structure_same:
            continue
        stats["groups"] += 1
        line_h = sorted(l["bbox"][3] - l["bbox"][1] for l in o_lines + n_lines)[len(o_lines + n_lines) // 2]
        entry = {"old": old_idx, "new": new_idx, "spans": [], "complete": True}
        for tag, i1, i2, j1, j2 in difflib.SequenceMatcher(None, o_keys, n_keys, autojunk=False).get_opcodes():
            if tag == "equal":
                continue
            boxes = [tok["box"] for tok in o_tok[i1:i2]] + [map_box(ti, tok["box"]) for tok in n_tok[j1:j2]]
            region = _union(boxes)
            if region[3] - region[1] > 2.6 * line_h or stats["spans"] >= MAX_SPANS:
                stats["tall_spans"] += 1
                entry["complete"] = False
                continue
            if deadline - time.monotonic() < 5:
                raise TimeoutError
            stats["spans"] += 1
            pad = 0.3 * line_h
            box = [region[0] - 0.1 * line_h, region[1] - pad, region[2] + 0.1 * line_h, region[3] + pad]
            a = visual.crop(old_img, _px(box), 0)
            b = visual.resize_to(visual.crop(new_img, _px(map_box(t, box)), 0), visual.crop(old_img, _px(box), 0).shape)
            span = {"old": " ".join(o_words[i1:i2]), "new": " ".join(n_words[j1:j2]),
                    "old_tokens": o_tok[i1:i2], "new_tokens": n_tok[j1:j2],
                    "orphan": _safe_orphan(a, b, line_h * SCALE)}
            span["moved"] = o_words[i1:i2] == n_words[j1:j2]
            span["hard"] = _hard(span["old"], span["new"]) or span["moved"]
            span["critical"] = _critical(span["old"], span["new"])
            span["separator"] = (span["critical"] and not span["hard"]
                                 and bool(_SEPARATORS.search(_changed_chars(span["old"], span["new"]))))
            bars = {"I", "|", "l", "!", "ı", "¦"}
            inked = visual.ink(a, line_h * SCALE).any() and visual.ink(b, line_h * SCALE).any()
            if not inked or span["orphan"] or span["critical"]:
                pass
            elif {span["old"], span["new"]} <= bars:
                # A lone vertical stroke read as I, | or l: the same mark unless the ink differs.
                span["ink_same"] = visual.same_region(a, b, line_h * SCALE).same
            elif (span["old"] and span["new"] and junk(span["old"]) and junk(span["new"])
                    and all(any(not c.isalnum() and not c.isspace() for c in text)
                            for text in (span["old"], span["new"]))
                    and not re.search(r"[$€£¥₫%+\-−–]|\d\D?\d", span["old"] + span["new"])
                    and not _critical_words(span["old"] + " " + span["new"])):
                # Both readings are noise (stamp, rule, garbled header): decide on the ink itself.
                match = visual.same_region(a, b, line_h * SCALE)
                strict = any(c.isdigit() for c in span["old"] + span["new"])
                span["ink_same"] = match.same and (not strict or match.blob < 0.6 * visual.BLOB_LIMIT)
            if (INK_STRICT and inked and not span["orphan"] and not span["hard"] and not span["critical"]
                    and _ink_decidable(span["old"], span["new"])):
                # Identical ink on both scans (measured against the glyph height, tight limits): the two
                # readings are one text read twice. Signs, currency, percent, đ/d and meaning words are
                # never settled on ink alone (``hard``); re-reads that tell the sides apart still win.
                strict = visual.same_region(a, b, line_h * SCALE)
                span["ink_strict"] = (strict.same and strict.blob <= STRICT_BLOB
                                      and strict.residue <= STRICT_RESIDUE)
            if span["separator"]:
                span["_a"], span["_b"], span["_h"] = a, b, line_h * SCALE
            if _DEBUG:
                m = visual.same_region(a, b, line_h * SCALE) if inked else None
                span["ink"] = None if m is None else [m.same, m.blob, m.residue, round(line_h * SCALE, 1)]
                dump = os.environ.get("CONTRACTDIFF_XCHECK_DUMP")
                if dump:
                    tag = f"{len(os.listdir(dump)) // 2:04d}"
                    Image.fromarray(a).save(os.path.join(dump, tag + "-a.png"))
                    Image.fromarray(b).save(os.path.join(dump, tag + "-b.png"))
                    span["dump"] = tag
            entry["spans"].append(span)
            meta.append(span)
            crops_old.append(a)
            crops_new.append(b)
        if entry["spans"]:
            work.append(entry)
    if not work:
        return old_lines, new_lines, stats
    reads_old = read_batch(crops_old, tesseract, lang, tmp, deadline)
    reads_new = read_batch(crops_new, tesseract, lang, tmp, deadline)
    for span, ro, rn in zip(meta, reads_old, reads_new):
        span["old_reads"], span["new_reads"] = ro, rn
        if span["hard"] or distinguishes(ro, rn, span["old"], span["new"]):
            span["misread"] = False
        elif not span["orphan"] and _different_digit_readings(span["old"], span["new"]):
            # The page readings differ in their digits (88.000/188.000). Re-reads that all miss a
            # faint digit agree with each other, not with the page: the difference stays for review.
            span["misread"] = False
        elif span.get("ink_same") or span.get("ink_strict"):
            span["misread"] = True
        else:
            span["misread"] = misreading(ro, rn, span["orphan"], span["critical"], span["old"], span["new"])
            if span["misread"] and span["separator"]:
                # A comma/point difference also needs the two regions to carry the same ink.
                span["misread"] = visual.same_region(span.pop("_a"), span.pop("_b"), span["_h"]).same
        for key in ("_a", "_b", "_h"):
            span.pop(key, None)
        stats["misread_spans"] += span["misread"]

    def evidence(spans):
        return [{k: s[k] for k in ("old", "new", "old_reads", "new_reads")} for s in spans]

    replace_old, replace_new = {}, {}
    touched_old, touched_new = {}, {}
    for entry in work:
        o_lines = [old_lines[i] for i in entry["old"]]
        n_lines = [new_lines[j] for j in entry["new"]]
        old_wins = _confidence(o_lines) >= _confidence(n_lines)
        if (entry["complete"] and all(span["misread"] for span in entry["spans"])
                and len(o_lines) == len(n_lines)
                and all(x["text"].count("\t") == y["text"].count("\t") for x, y in zip(o_lines, n_lines))):
            stats["unified_groups"] += 1
            sources, targets, indices, replace, frm = (
                (o_lines, n_lines, entry["new"], replace_new, "old") if old_wins
                else (n_lines, o_lines, entry["old"], replace_old, "new"))
            copies = []
            for source, target in zip(sources, targets):
                item = dict(target)
                item["raw_text"] = target.get("raw_text", target["text"])
                item["text"] = source["text"]
                if len(source["text"].split()) != len(target["text"].split()):
                    item.pop("word_boxes", None)
                    item.pop("word_confidences", None)
                item.pop("second_reading", None)
                item["cross_checked"] = {"from": frm, "evidence": evidence(entry["spans"])}
                copies.append(item)
            replace[indices[0]] = (indices, copies)
            continue
        # Partial: patch each misread span inside one line (and one cell) of the less confident side.
        for span in entry["spans"]:
            if not span["misread"] or not span["old_tokens"] or not span["new_tokens"]:
                continue
            for target, source, per_line, touched, side in (
                    (span["new_tokens"], span["old_tokens"], new_per_line, touched_new, "old"),
                    (span["old_tokens"], span["new_tokens"], old_per_line, touched_old, "new"))[::1 if old_wins else -1]:
                lines_hit = {tok["line"] for tok in target}
                cells_hit = {tok.get("cell") for tok in target}
                if len(lines_hit) != 1 or len(cells_hit) != 1:
                    continue
                li = lines_hit.pop()
                first = target[0]
                region = _union([tok["box"] for tok in target])
                first["text"] = " ".join(tok["text"] for tok in source)
                first["box"] = region
                for tok in target[1:]:
                    tok["dropped"] = True
                touched.setdefault(li, []).append({"old": span["old"], "new": span["new"],
                                                    "old_reads": span["old_reads"], "new_reads": span["new_reads"],
                                                    "from": side})
                stats["patched_spans"] += 1
                break

    def patched(lines, per_line, touched, replacements):
        out = []
        drop = {i for idx, _ in replacements.values() for i in idx}
        for i, line in enumerate(lines):
            if i in replacements:
                out.extend(replacements[i][1])
                continue
            if i in drop:
                continue
            if i in touched:
                item = _rebuild_line(line, per_line[i])
                item["raw_text"] = line.get("raw_text", line["text"])
                item["cross_checked"] = {"from": "patch", "evidence": touched[i]}
                out.append(item)
            else:
                out.append(line)
        return out

    keys = ("old", "new", "old_reads", "new_reads", "misread", "orphan")
    if _DEBUG:
        keys += ("hard", "critical", "separator", "ink_same", "ink_strict", "ink", "moved", "dump")
    stats["evidence"] = [{k: s.get(k) for k in keys}
                         for entry in work for s in entry["spans"]][:400]
    return (patched(old_lines, old_per_line, touched_old, replace_old),
            patched(new_lines, new_per_line, touched_new, replace_new), stats)


def same_content(old_page, new_page, threshold=0.5) -> bool:
    """Pages compared by number must carry mostly the same words (an inserted page shifts the rest)."""
    words = [Counter(w.lower() for l in page["lines"] for w in l["text"].split() if len(w) > 2)
             for page in (old_page, new_page)]
    total = sum((words[0] | words[1]).values())
    return total > 0 and sum((words[0] & words[1]).values()) / total >= threshold


_LINE_ID = re.compile(r"^p[1-9][0-9]{0,4}-l[1-9][0-9]{0,5}$")


def _renumber(lines, page_number):
    """Line ids stay as OCR gave them unless copying lines broke the p<page>-l<n> scheme or made duplicates."""
    ids = [line.get("id", "") for line in lines]
    if all(_LINE_ID.match(i) for i in ids) and len(set(ids)) == len(ids):
        return lines
    for k, line in enumerate(lines, 1):
        line["id"] = f"p{page_number}-l{k}"
    return lines


def run(old_pdf, new_pdf, old_ocr, new_ocr, tesseract, lang, timeout):
    deadline = time.monotonic() + timeout
    old_pages = {p["page_number"]: p for p in old_ocr.get("pages", []) if p.get("status") == "ok" and p.get("lines")}
    new_pages = {p["page_number"]: p for p in new_ocr.get("pages", []) if p.get("status") == "ok" and p.get("lines")}
    numbers = sorted(set(old_pages) & set(new_pages))
    result = {"pages": [], "page_count": max([0, *numbers])}
    if not numbers or len(old_ocr.get("pages", [])) != len(new_ocr.get("pages", [])):
        # Pages are paired by number: with a page inserted or removed that pairing cannot be trusted.
        return result
    with tempfile.TemporaryDirectory(prefix="cd-xcheck-") as tmp:
        for number in numbers:
            if any(line.get("ocr_turn") for page in (old_pages[number], new_pages[number])
                   for line in page["lines"]):
                continue  # read sideways: the boxes are not in the image's reading direction
            if not same_content(old_pages[number], new_pages[number]):
                continue
            old_imgs = render(old_pdf, [number])
            new_imgs = render(new_pdf, [number])
            if number not in old_imgs or number not in new_imgs:
                continue
            if deadline - time.monotonic() < 3:
                break
            try:
                old_lines, new_lines, stats = check_pair(old_pages[number], new_pages[number], old_imgs[number],
                                                         new_imgs[number], tesseract, lang, tmp, deadline)
            except (TimeoutError, subprocess.TimeoutExpired):
                break
            old_lines, new_lines = _renumber(old_lines, number), _renumber(new_lines, number)
            result["pages"].append({"page_number": number, "old_lines": old_lines, "new_lines": new_lines,
                                    "stats": stats})
    return result


def main(argv=None) -> int:
    from app.extractors.ocr_lite.limits import isolate_runner

    parser = argparse.ArgumentParser()
    parser.add_argument("--old", required=True)
    parser.add_argument("--new", required=True)
    parser.add_argument("--ocr", required=True, help="JSON {old: ocr, new: ocr}")
    parser.add_argument("--out", required=True)
    parser.add_argument("--tesseract", default="tesseract")
    parser.add_argument("--lang", default="vie")
    parser.add_argument("--timeout", type=float, default=60.0)
    args = parser.parse_args(argv)
    isolate_runner()
    with open(args.ocr, encoding="utf-8") as handle:
        data = json.load(handle)
    result = run(args.old, args.new, data["old"], data["new"], args.tesseract, args.lang, args.timeout)
    with open(args.out, "w", encoding="utf-8") as handle:
        json.dump(result, handle, ensure_ascii=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
