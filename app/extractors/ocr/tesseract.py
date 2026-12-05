"""Offline local Tesseract wrapper: stdin PNG -> stdout TSV, shell=False, zero temp files."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import os
import shutil
import subprocess
import time

import cv2
import numpy as np

from app.extractors.ocr.geometry import (
    CropTransform,
    PageTransform,
    clamp_bbox,
    union_bboxes,
    vertical_overlap_ratio,
)
from app.extractors.ocr.limits import OCREngineUnavailableError, OCRTimeoutError
from app.extractors.ocr.models import OCRLine, OCRReading, OCRWord


@dataclass(slots=True)
class TSVWord:
    block_num: int
    par_num: int
    line_num: int
    word_num: int
    left: int
    top: int
    width: int
    height: int
    conf: float
    text: str


@lru_cache(maxsize=8)
def resolve_tesseract_binary(binary: str = "tesseract") -> str | None:
    if os.path.isabs(binary):
        return binary if (os.path.isfile(binary) and os.access(binary, os.X_OK)) else None
    return shutil.which(binary)


def is_tesseract_available(binary: str = "tesseract") -> bool:
    return resolve_tesseract_binary(binary) is not None


_LANG_CACHE: dict[str, frozenset[str]] = {}


def get_available_languages(binary: str = "tesseract", timeout_s: float = 5.0) -> frozenset[str]:
    """List installed models within `timeout_s`; only successful probes are cached (a timed-out probe is retried)."""
    cached = _LANG_CACHE.get(binary)
    if cached is not None:
        return cached
    exe = resolve_tesseract_binary(binary)
    if exe is None:
        return frozenset()
    budget = float(timeout_s)
    if budget <= 0.0:
        return frozenset()
    try:
        proc = subprocess.run(
            [exe, "--list-langs"],
            capture_output=True,
            text=True,
            timeout=budget,
            check=False,
            shell=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return frozenset()
    if proc.returncode != 0:
        return frozenset()
    langs: set[str] = set()
    for line in proc.stdout.splitlines():
        s = line.strip()
        if not s or s.lower().startswith("list of available"):
            continue
        langs.add(s)
    result = frozenset(langs)
    _LANG_CACHE[binary] = result
    return result


def select_supported_lang(requested: str = "vie+eng", binary: str = "tesseract", timeout_s: float = 5.0) -> str:
    avail = get_available_languages(binary, timeout_s=timeout_s)
    if not avail:
        return requested
    parts = [p.strip() for p in requested.split("+") if p.strip()]
    supported = [p for p in parts if p in avail]
    if supported:
        return "+".join(supported)
    if "eng" in avail:
        return "eng"
    return sorted(avail)[0]


def encode_png_bytes(gray: np.ndarray) -> bytes:
    if gray.ndim != 2 or gray.dtype != np.uint8:
        gray = np.asarray(gray, dtype=np.uint8)
    ok, buf = cv2.imencode(".png", gray, [cv2.IMWRITE_PNG_COMPRESSION, 1])
    if not ok:
        raise RuntimeError("Failed to encode grayscale image to PNG buffer")
    return buf.tobytes()


def parse_tesseract_tsv(tsv_text: str) -> list[TSVWord]:
    """Parse Tesseract TSV output without csv quote-swallowing, keeping ALL non-empty words."""
    words: list[TSVWord] = []
    lines = tsv_text.splitlines()
    if len(lines) <= 1:
        return words

    for raw_line in lines[1:]:
        if not raw_line:
            continue
        # Tesseract TSV has exactly 12 columns; text is column 11 and may contain quotes.
        cols = raw_line.split("\t", 11)
        if len(cols) < 12:
            continue
        try:
            level = int(cols[0])
        except ValueError:
            continue
        if level != 5:
            continue
        text = cols[11].strip()
        if not text:
            continue
        try:
            block_num = int(cols[2])
            par_num = int(cols[3])
            line_num = int(cols[4])
            word_num = int(cols[5])
            left = int(cols[6])
            top = int(cols[7])
            width = max(1, int(cols[8]))
            height = max(1, int(cols[9]))
            raw_conf = float(cols[10])
        except ValueError:
            continue
        # Never drop low-confidence words (even conf <= 0); clamp to [0.0, 100.0].
        conf = max(0.0, min(100.0, raw_conf))
        words.append(
            TSVWord(
                block_num=block_num,
                par_num=par_num,
                line_num=line_num,
                word_num=word_num,
                left=left,
                top=top,
                width=width,
                height=height,
                conf=conf,
                text=text,
            )
        )
    return words


def run_tesseract_tsv(
    gray_img: np.ndarray,
    *,
    lang: str = "vie+eng",
    psm: int = 6,
    oem: int = 1,
    dpi: int = 300,
    timeout_s: float = 12.0,
    extra_config: tuple[str, ...] = (),
    binary: str = "tesseract",
) -> list[TSVWord]:
    """Run local Tesseract on in-memory PNG via stdin/stdout with OMP_THREAD_LIMIT=1.

    `timeout_s` bounds the WHOLE call, including a first-time language probe.
    """
    exe = resolve_tesseract_binary(binary)
    if exe is None:
        raise OCREngineUnavailableError(f"Tesseract executable not found: {binary}")

    t_start = time.monotonic()
    budget = float(timeout_s)
    if budget <= 0.0:
        raise OCRTimeoutError(f"Non-positive Tesseract budget {timeout_s:.3f}s (psm={psm})")
    eff_lang = select_supported_lang(lang, binary=binary, timeout_s=budget)
    if budget - (time.monotonic() - t_start) <= 0.0:
        raise OCRTimeoutError(f"Tesseract budget {timeout_s:.3f}s spent before encoding (psm={psm})")
    png_bytes = encode_png_bytes(gray_img)
    remaining = budget - (time.monotonic() - t_start)
    if remaining <= 0.0:
        raise OCRTimeoutError(f"Tesseract budget {timeout_s:.3f}s spent before recognition (psm={psm})")

    cmd: list[str] = [
        exe,
        "stdin",
        "stdout",
        "-l",
        eff_lang,
        "--oem",
        str(int(oem)),
        "--psm",
        str(int(psm)),
        "--dpi",
        str(max(70, int(dpi))),
        *extra_config,
        "tsv",
    ]
    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "1"

    try:
        proc = subprocess.run(
            cmd,
            input=png_bytes,
            capture_output=True,
            timeout=remaining,
            check=False,
            shell=False,
            env=env,
        )
    except subprocess.TimeoutExpired as exc:
        raise OCRTimeoutError(f"Tesseract timed out after {timeout_s:.2f}s (psm={psm})") from exc
    except OSError as exc:
        raise OCREngineUnavailableError(f"Failed to execute Tesseract: {exc}") from exc

    if proc.returncode != 0:
        stderr_msg = proc.stderr.decode("utf-8", errors="replace").strip()
        raise RuntimeError(f"Tesseract exited with code {proc.returncode}: {stderr_msg[:240]}")

    tsv_str = proc.stdout.decode("utf-8", errors="replace")
    return parse_tesseract_tsv(tsv_str)


def run_tesseract_osd_orientation(
    gray_img: np.ndarray,
    *,
    dpi: int = 300,
    timeout_s: float = 8.0,
    binary: str = "tesseract",
) -> tuple[int, float]:
    """Detect 0/90/180/270 CW rotation needed to make text upright via --psm 0 OSD.

    Returns (cw_rotate_deg, osd_confidence). Returns (0, 0.0) if OSD unavailable or inconclusive.
    """
    exe = resolve_tesseract_binary(binary)
    if exe is None:
        return 0, 0.0
    t_start = time.monotonic()
    budget = float(timeout_s)
    if budget <= 0.0:
        return 0, 0.0
    avail = get_available_languages(binary, timeout_s=budget)
    if avail and "osd" not in avail:
        return 0, 0.0
    if budget - (time.monotonic() - t_start) <= 0.0:
        return 0, 0.0

    png_bytes = encode_png_bytes(gray_img)
    remaining = budget - (time.monotonic() - t_start)
    if remaining <= 0.0:
        return 0, 0.0
    cmd = [exe, "stdin", "stdout", "--psm", "0", "--dpi", str(max(70, int(dpi)))]
    env = os.environ.copy()
    env["OMP_THREAD_LIMIT"] = "1"
    try:
        proc = subprocess.run(
            cmd,
            input=png_bytes,
            capture_output=True,
            timeout=remaining,
            check=False,
            shell=False,
            env=env,
        )
    except (OSError, subprocess.TimeoutExpired):
        return 0, 0.0
    if proc.returncode != 0:
        return 0, 0.0

    out = proc.stdout.decode("utf-8", errors="replace")
    rotate_cw = 0
    orient_conf = 0.0
    for line in out.splitlines():
        if line.startswith("Rotate:"):
            try:
                # Tesseract "Rotate:" reports degrees clockwise needed to correct orientation!
                rotate_cw = int(line.split(":", 1)[1].strip()) % 360
            except ValueError:
                pass
        elif line.startswith("Orientation confidence:"):
            try:
                orient_conf = float(line.split(":", 1)[1].strip())
            except ValueError:
                pass
    return rotate_cw, orient_conf


def tsv_words_to_ocr_lines(
    tsv_words: list[TSVWord],
    transform: PageTransform | CropTransform,
    config_tag: str,
    *,
    pdf_width: float,
    pdf_height: float,
    merge_horizontal_segments: bool = True,
) -> list[OCRLine]:
    """Convert parsed TSVWord entries into OCRLine/OCRWord objects in PDF point space."""
    if not tsv_words:
        return []

    def _map_box(tw: TSVWord) -> list[float]:
        x0 = float(tw.left)
        y0 = float(tw.top)
        x1 = float(tw.left + tw.width)
        y1 = float(tw.top + tw.height)
        if isinstance(transform, CropTransform):
            return transform.crop_bbox_to_pdf(x0, y0, x1, y1)
        return transform.prep_bbox_to_pdf(x0, y0, x1, y1)

    grouped: dict[tuple[int, int, int], list[tuple[int, int, int, OCRWord]]] = {}
    # Recognition-space x of every word: reading order is defined in the upright image Tesseract read,
    # NOT by PDF x (which runs backwards on a page recognised after a 180-degree correction).
    rec_x: dict[int, float] = {}
    for tw in tsv_words:
        pdf_bbox = _map_box(tw)
        reading = OCRReading(text=tw.text, conf=tw.conf, config=config_tag)
        word = OCRWord(
            text=tw.text,
            bbox=pdf_bbox,
            conf=tw.conf,
            source="OCR",
            critical=None,
            verified=False,
            readings=[reading],
        )
        key = (tw.block_num, tw.par_num, tw.line_num)
        rec_x[id(word)] = float(tw.left)
        grouped.setdefault(key, []).append((tw.left, tw.top, tw.word_num, word))

    raw_lines_with_order: list[tuple[float, float, OCRLine]] = []
    for entries in grouped.values():
        entries.sort(key=lambda item: (item[0], item[2]))
        words = [item[3] for item in entries]
        lb = clamp_bbox(union_bboxes([w.bbox for w in words]), pdf_width, pdf_height)
        # Sort lines by upright recognition-space (top_px, left_px) so 90/180/270 scans preserve true reading order!
        rec_top = min(float(item[1]) for item in entries)
        rec_left = min(float(item[0]) for item in entries)
        raw_lines_with_order.append(
            (round(rec_top / 4.0) * 4.0, rec_left, OCRLine(text=" ".join(w.text for w in words), bbox=lb, words=words))
        )

    raw_lines_with_order.sort(key=lambda item: (item[0], item[1]))
    raw_lines: list[OCRLine] = [item[2] for item in raw_lines_with_order]

    if not merge_horizontal_segments or len(raw_lines) <= 1:
        return raw_lines

    # Merge horizontally disjoint segments sitting on the same visual row (e.g. table cells split into blocks)
    merged: list[OCRLine] = []
    for ln in raw_lines:
        if not merged:
            merged.append(ln)
            continue
        prev = merged[-1]
        v_ov = vertical_overlap_ratio(prev.bbox, ln.bbox)
        # Ensure segments don't horizontally collide
        disjoint_x = ln.bbox[0] >= prev.bbox[2] - 2.0 or prev.bbox[0] >= ln.bbox[2] - 2.0
        if v_ov >= 0.62 and disjoint_x:
            combined_words = sorted(prev.words + ln.words, key=lambda w: rec_x[id(w)])
            cb = clamp_bbox(union_bboxes([w.bbox for w in combined_words]), pdf_width, pdf_height)
            merged[-1] = OCRLine(
                text=" ".join(w.text for w in combined_words),
                bbox=cb,
                words=combined_words,
            )
        else:
            merged.append(ln)

    return merged
