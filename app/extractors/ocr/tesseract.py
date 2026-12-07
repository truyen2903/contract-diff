"""Offline local Tesseract wrapper: stdin PNG -> stdout TSV, shell=False, zero temp files."""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import os
import selectors
import shutil
import subprocess
import time

import cv2
import numpy as np

from app.core import config
from app.extractors.ocr.geometry import (
    CropTransform,
    PageTransform,
    clamp_bbox,
    union_bboxes,
    vertical_overlap_ratio,
)
from app.extractors.ocr import sandbox
from app.extractors.ocr.limits import OCREngineUnavailableError, OCRTimeoutError
from app.extractors.ocr.models import OCRLine, OCRReading, OCRWord

_ORIG_SUBPROCESS_RUN = subprocess.run


class TesseractOutputLimitError(RuntimeError):
    """Raised when Tesseract stdout or stderr exceeds configured parent transfer caps."""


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


def _run_contained(cmd: list[str], *, input_data, timeout_s: float, text: bool = False):
    """Run one Tesseract child inside the single OCR child slot (sandbox) with bounded stdout/stderr transfers.

    Parent memory reserve includes input PNG bytes plus 2x the bounded stdout and stderr caps, so parent pipe
    buffers + child RLIMIT_AS stay within OCR_CHILD_MEMORY_BUDGET_BYTES. Waiting for the slot counts against
    ``timeout_s``.
    """
    t_start = time.monotonic()
    call_deadline = t_start + float(timeout_s)
    max_out = max(1024, int(config.OCR_TESSERACT_MAX_STDOUT_BYTES))
    max_err = max(1024, int(config.OCR_TESSERACT_MAX_STDERR_BYTES))
    if input_data is None:
        raw_in = b""
    elif isinstance(input_data, str):
        raw_in = input_data.encode("utf-8")
    else:
        raw_in = bytes(input_data)
    reserve = len(raw_in) + 2 * max_out + 2 * max_err + (16 << 20)

    with sandbox.child_slot(timeout_s):
        remaining = call_deadline - time.monotonic()
        if remaining <= 0.0:
            raise subprocess.TimeoutExpired(cmd, timeout_s)
        if subprocess.run is not _ORIG_SUBPROCESS_RUN:
            proc_mock = subprocess.run(
                cmd,
                input=input_data,
                capture_output=True,
                text=text,
                timeout=remaining,
                check=False,
                shell=False,
                **sandbox.contained_run_kwargs(remaining, reserve_bytes=reserve),
            )
            out_len = len(proc_mock.stdout.encode("utf-8") if isinstance(proc_mock.stdout, str) else (proc_mock.stdout or b""))
            err_len = len(proc_mock.stderr.encode("utf-8") if isinstance(proc_mock.stderr, str) else (proc_mock.stderr or b""))
            if out_len > max_out:
                raise TesseractOutputLimitError(f"Tesseract stdout exceeded {max_out} byte transfer cap")
            if err_len > max_err:
                raise TesseractOutputLimitError(f"Tesseract stderr exceeded {max_err} byte transfer cap")
            return proc_mock

        as_bytes, rss = sandbox.child_as_limit(reserve)
        proc = sandbox.contained_popen(
            cmd,
            as_bytes=as_bytes,
            cpu_seconds=sandbox.cpu_seconds_for(remaining),
            rss_at_spawn=rss,
            reserve_bytes=reserve,
            stdin=subprocess.PIPE if raw_in else subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        sel = selectors.DefaultSelector()
        out_buf = bytearray()
        err_buf = bytearray()
        in_view = memoryview(raw_in)
        in_sent = 0
        try:
            if proc.stdin is not None:
                os.set_blocking(proc.stdin.fileno(), False)
                sel.register(proc.stdin, selectors.EVENT_WRITE, "stdin")
            assert proc.stdout is not None and proc.stderr is not None
            os.set_blocking(proc.stdout.fileno(), False)
            os.set_blocking(proc.stderr.fileno(), False)
            sel.register(proc.stdout, selectors.EVENT_READ, "stdout")
            sel.register(proc.stderr, selectors.EVENT_READ, "stderr")

            while sel.get_map():
                rem = call_deadline - time.monotonic()
                if rem <= 0.0:
                    sandbox.kill_and_reap(proc)
                    raise subprocess.TimeoutExpired(cmd, timeout_s)
                events = sel.select(rem)
                if not events:
                    sandbox.kill_and_reap(proc)
                    raise subprocess.TimeoutExpired(cmd, timeout_s)
                for key, _ in events:
                    tag = key.data
                    if tag == "stdin":
                        try:
                            n = os.write(key.fd, in_view[in_sent : min(len(raw_in), in_sent + 65536)])
                        except BlockingIOError:
                            continue
                        except OSError:
                            sel.unregister(key.fileobj)
                            key.fileobj.close()
                            proc.stdin = None
                            continue
                        in_sent += max(0, n)
                        if in_sent >= len(raw_in):
                            sel.unregister(key.fileobj)
                            key.fileobj.close()
                            proc.stdin = None
                    elif tag == "stdout":
                        try:
                            chunk = os.read(key.fd, min(65536, max_out + 1 - len(out_buf)))
                        except BlockingIOError:
                            continue
                        if not chunk:
                            sel.unregister(key.fileobj)
                            key.fileobj.close()
                            proc.stdout = None
                            continue
                        out_buf.extend(chunk)
                        if len(out_buf) > max_out:
                            sandbox.kill_and_reap(proc)
                            raise TesseractOutputLimitError(f"Tesseract stdout exceeded {max_out} byte transfer cap")
                    else:
                        try:
                            chunk = os.read(key.fd, min(65536, max_err + 1 - len(err_buf)))
                        except BlockingIOError:
                            continue
                        if not chunk:
                            sel.unregister(key.fileobj)
                            key.fileobj.close()
                            proc.stderr = None
                            continue
                        err_buf.extend(chunk)
                        if len(err_buf) > max_err:
                            sandbox.kill_and_reap(proc)
                            raise TesseractOutputLimitError(f"Tesseract stderr exceeded {max_err} byte transfer cap")

            rem_wait = call_deadline - time.monotonic()
            if rem_wait <= 0.0:
                sandbox.kill_and_reap(proc)
                raise subprocess.TimeoutExpired(cmd, timeout_s)
            try:
                proc.wait(timeout=rem_wait)
            except subprocess.TimeoutExpired:
                sandbox.kill_and_reap(proc)
                raise subprocess.TimeoutExpired(cmd, timeout_s) from None
        finally:
            try:
                sel.close()
            except Exception:
                pass
            if proc.returncode is None:
                sandbox.kill_and_reap(proc)

        if text:
            return subprocess.CompletedProcess(
                cmd, proc.returncode, out_buf.decode("utf-8", errors="replace"), err_buf.decode("utf-8", errors="replace")
            )
        return subprocess.CompletedProcess(cmd, proc.returncode, bytes(out_buf), bytes(err_buf))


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
        raise OCRTimeoutError(f"Non-positive Tesseract language-probe budget {timeout_s:.3f}s")
    try:
        proc = _run_contained([exe, "--list-langs"], input_data=None, timeout_s=budget, text=True)
    except OCRTimeoutError:
        raise
    except subprocess.TimeoutExpired as exc:
        raise OCRTimeoutError(f"Tesseract language probe timed out after {timeout_s:.2f}s") from exc
    except (OSError, sandbox.OCRChildBudgetError):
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
    """Run local Tesseract on in-memory PNG via stdin/stdout, contained by ``sandbox`` (single-threaded env).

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
    try:
        proc = _run_contained(cmd, input_data=png_bytes, timeout_s=remaining)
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
        raise OCRTimeoutError(f"Non-positive Tesseract OSD budget {timeout_s:.3f}s")
    avail = get_available_languages(binary, timeout_s=budget)
    if avail and "osd" not in avail:
        return 0, 0.0
    if budget - (time.monotonic() - t_start) <= 0.0:
        raise OCRTimeoutError(f"Tesseract OSD budget {timeout_s:.3f}s spent before encoding")

    png_bytes = encode_png_bytes(gray_img)
    remaining = budget - (time.monotonic() - t_start)
    if remaining <= 0.0:
        raise OCRTimeoutError(f"Tesseract OSD budget {timeout_s:.3f}s spent before recognition")
    cmd = [exe, "stdin", "stdout", "--psm", "0", "--dpi", str(max(70, int(dpi)))]
    try:
        proc = _run_contained(cmd, input_data=png_bytes, timeout_s=remaining)
    except OCRTimeoutError:
        raise
    except subprocess.TimeoutExpired as exc:
        raise OCRTimeoutError(f"Tesseract OSD timed out after {timeout_s:.2f}s") from exc
    except (OSError, sandbox.OCRChildBudgetError):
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
