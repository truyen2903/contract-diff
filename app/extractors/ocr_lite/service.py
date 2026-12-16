"""OCR stage of the structured PDF comparison.

``ocr_pdf`` runs the runner process on one uploaded PDF (with a disk cache keyed by the file's SHA-256,
the engine and the DPI, so a recomparison after a user correction does not OCR again).
``review_flags`` marks lines a person must check. ``apply_ocr`` puts OCR lines (with the user's
corrections) into the extracted pages before parsing, so OCR text flows through the unchanged parser,
aligner and diff, and ``public_ocr_pages`` is what the result carries for the Bản gốc view.
"""

from __future__ import annotations

import hashlib
from contextlib import contextmanager
from pathlib import Path
import functools
import json
import logging
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata

from app.core import config
from app.extractors.ocr_lite.critical import CRITICAL, critical_tokens
from app.extractors.ocr_lite.limits import run_isolated

OCR_VERSION = "ocr-lite-22"
MAX_CACHE_BYTES = 256 << 20
MAX_CACHE_ENTRIES = 512
_cache_lock = threading.Lock()
LINE_ID = re.compile(r"^p[1-9][0-9]{0,4}-l[1-9][0-9]{0,5}$")
MAX_CORRECTION_CHARS = 4_000
MAX_CORRECTIONS = 5_000


def _float_env(name, default):
    try:
        value = float(os.environ.get(name, default))
        maximum = 3600 if name.endswith("_TIMEOUT") else 1
        return value if math.isfinite(value) and 0 <= value <= maximum else default
    except ValueError:
        return default


def postprocess() -> bool:
    """Heading-keyword repair and OCR-variant labelling (switch off only to measure the raw baseline)."""
    return os.environ.get("CONTRACTDIFF_OCR_POSTPROCESS", "1") not in ("0", "false", "off")


def ocr_enabled() -> bool:
    return os.environ.get("CONTRACTDIFF_OCR", "1") not in ("0", "false", "off")


def engine_name() -> str:
    return os.environ.get("CONTRACTDIFF_OCR_ENGINE", "tesseract-adaptive")


def ocr_dpi() -> int:
    return config._bounded_int_env("CONTRACTDIFF_OCR_DPI", 300, 72, 600)


def cache_dir() -> str:
    base = os.environ.get("CONTRACTDIFF_OCR_CACHE") or os.path.join(os.path.expanduser("~"), ".cache")
    path = os.path.join(base, "contractdiff-ocr")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


_ocr_slots = threading.BoundedSemaphore(config._bounded_int_env("CONTRACTDIFF_OCR_WORKERS", 2, 1, 4))


class OcrUnavailableError(RuntimeError):
    """OCR could not run for a whole file (total timeout, runner crash, subprocess error).

    ``status`` is "timeout" or "failed"; ``message`` is the Vietnamese reason shown per page; ``pages`` is
    the runner's plan ([{page_number, width, height}] of every page that needed OCR) when the runner got
    that far, else None (the comparison job then finds those pages from the extracted text layer).
    """

    def __init__(self, message: str, status: str = "failed", pages: list[dict] | None = None, engine: str = ""):
        super().__init__(message)
        self.message = message
        self.status = status
        self.pages = pages
        self.engine = engine

    def marker(self) -> dict:
        return {"status": self.status, "message": self.message, "pages": self.pages, "engine": self.engine}


def _tesseract_version() -> str:
    """First line of ``tesseract --version`` (part of the cache key); "" when it cannot run."""
    from app.extractors.ocr_lite.engines import TesseractEngine

    binary = TesseractEngine().binary
    try:
        stamp = os.stat(shutil.which(binary) or binary).st_mtime_ns
    except (OSError, TypeError):
        return ""
    return _version_of(binary, stamp)


@functools.lru_cache(maxsize=8)
def _version_of(binary: str, _stamp: int) -> str:
    try:
        out = subprocess.run([binary, "--version"], capture_output=True, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ""
    text = (out.stdout or out.stderr or b"").decode("utf-8", "replace").strip()
    return text.splitlines()[0] if text else ""


def _engine_label(name: str) -> str:
    from app.extractors.ocr_lite.engines import OcrEngineError, get_engine

    try:
        return get_engine(name).name
    except OcrEngineError:
        return name


def _file_digest(path: str) -> str:
    try:
        with open(path, "rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest()
    except OSError:
        return "missing"


def _model_digest(directory: str | None) -> str:
    if not directory:
        return ""
    vie = _file_digest(os.path.join(directory, "vie.traineddata"))
    eng = _file_digest(os.path.join(directory, "eng.traineddata"))
    return f"{directory}:vie={vie}:eng={eng}"


_DEFAULT_TESSDATA_CACHE: dict[tuple[str, int], str] = {}


def _default_tessdata_dir(binary: str, stamp: int) -> str:
    key = (binary, stamp)
    if key in _DEFAULT_TESSDATA_CACHE:
        return _DEFAULT_TESSDATA_CACHE[key]
    try:
        out = subprocess.run([binary, "--list-langs"], capture_output=True, timeout=10)
    except subprocess.TimeoutExpired:
        # Never cache a transient timeout as an empty system tessdata directory.
        return ""
    except (OSError, subprocess.SubprocessError):
        _DEFAULT_TESSDATA_CACHE[key] = ""
        return ""
    text = (out.stdout or out.stderr or b"").decode("utf-8", "replace")
    first = text.splitlines()[0] if text else ""
    match = re.search(r'"([^"]+)"', first)
    result = match.group(1) if match else ""
    _DEFAULT_TESSDATA_CACHE[key] = result
    return result


def _system_model_digest() -> str:
    from app.extractors.ocr_lite.engines import TesseractEngine

    binary = TesseractEngine().binary
    try:
        stamp = os.stat(shutil.which(binary) or binary).st_mtime_ns
    except (OSError, TypeError):
        return ""
    directory = _default_tessdata_dir(binary, stamp)
    return _model_digest(directory) if directory else ""


def cache_key(digest: str, engine: str, dpi: int, max_pages: int) -> str:
    """Everything that changes the cached runner output (CONTRACT §6).

    The LOW_CONF / CRITICAL_CONF thresholds are not part of it: they are applied after the cache, in
    ``review_flags`` and ``public_ocr_pages``, so cached data does not depend on them.
    """
    verify = os.environ.get("CONTRACTDIFF_OCR_VERIFY", "1") not in ("0", "false", "off")
    best = os.environ.get("CONTRACTDIFF_TESSDATA_BEST") or ""
    prefix = os.environ.get("TESSDATA_PREFIX")
    parts = [OCR_VERSION, engine, str(dpi), digest, f"verify={int(verify)}", f"best={_model_digest(best)}",
             f"tesseract={_tesseract_version()}", f"max_pages={max_pages}"]
    parts += [
        os.environ.get("CONTRACTDIFF_TESSERACT", ""),
        _model_digest(prefix) if prefix else _system_model_digest(),
    ]
    return hashlib.sha256("|".join(parts).encode()).hexdigest()


def _read_plan(path: str) -> list[dict] | None:
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)["pages"]
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _read_result(path):
    with open(path, "rb") as handle:
        if os.fstat(handle.fileno()).st_size > config.MAX_WORKER_RESULT_BYTES:
            raise ValueError("OCR output too large")
        data = json.load(handle)
    if (not isinstance(data, dict) or not isinstance(data.get("pages"), list)
            or not isinstance(data.get("page_count"), int)
            or not len(data["pages"]) <= data["page_count"] <= config.MAX_PDF_PAGES):
        raise ValueError("Invalid OCR result")
    return data


def _publish(key, data):
    """Concurrent sides can have identical input. A unique sibling avoids sharing a writer."""
    directory = cache_dir()
    fd, tmp = tempfile.mkstemp(dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as output:
            json.dump(data, output, ensure_ascii=False)
        with _cache_lock:
            os.replace(tmp, os.path.join(directory, key + ".json"))
            entries = []
            with os.scandir(directory) as files:
                for item in files:
                    if re.fullmatch(r"[0-9a-f]{64}\.json", item.name) and item.is_file(follow_symlinks=False):
                        stat = item.stat()
                        entries.append((stat.st_mtime_ns, item.path, stat.st_size))
            total = 0
            for index, (_, path, size) in enumerate(sorted(entries, reverse=True)):
                total += size
                if index >= MAX_CACHE_ENTRIES or total > MAX_CACHE_BYTES:
                    os.remove(path)
    finally:
        Path(tmp).unlink(missing_ok=True)


@contextmanager
def _runner_slot(timeout, engine):
    started = time.monotonic()
    if not _ocr_slots.acquire(timeout=timeout):
        raise OcrUnavailableError("Hết thời gian chờ bộ nhận dạng chữ", "timeout", None, _engine_label(engine))
    try:
        yield max(0, timeout - (time.monotonic() - started))
    finally:
        _ocr_slots.release()


def _recognize_pages(command, root, tmp, plan, engine, page_timeout, max_pages, deadline, total_timeout):
    """Render each selected page in its own process so a stuck native call is interruptible."""
    from app.extractors.ocr_lite.runner import wait_limit

    pages = []
    total_message = f"Hết thời gian nhận dạng chữ cho cả tệp ({wait_limit(total_timeout)})"
    page_message = f"Hết thời gian nhận dạng chữ trang này ({wait_limit(page_timeout)})"
    limit = config.MAX_WORKER_RESULT_BYTES
    for index, geometry in enumerate(plan["pages"]):
        page_no = geometry["page_number"]
        entry = dict(geometry, engine=engine, status="failed", lines=[], mean_confidence=None)
        pages.append(entry)
        if index >= max_pages:
            entry["message"] = f"Vượt giới hạn {max_pages} trang OCR, trang này chưa được nhận dạng"
            continue
        out = os.path.join(tmp, f"page-{page_no}.json")
        budget = deadline - time.monotonic()
        try:
            if budget <= 0:
                raise subprocess.TimeoutExpired(command, total_timeout)
            code = run_isolated(command + ["--pages", str(page_no), "--out", out],
                                root, tmp, min(page_timeout, budget))
            if code:
                entry["message"] = "Bộ nhận dạng chữ dừng bất thường"
                continue
            limit -= os.stat(out).st_size
            if limit < 0:
                raise ValueError("Aggregate OCR output too large")
            page, = _read_result(out)["pages"]
            if page["page_number"] != page_no:
                raise ValueError("Unexpected OCR page")
            pages[-1] = page
        except subprocess.TimeoutExpired:
            if budget <= page_timeout:
                if not any(p["status"] == "ok" for p in pages):
                    raise OcrUnavailableError(total_message, "timeout", plan["pages"], engine) from None
                entry.update(status="timeout", message=total_message)
            else:
                entry.update(status="timeout", message=page_message)
        except (OSError, ValueError, RecursionError, KeyError, TypeError, subprocess.SubprocessError):
            entry["message"] = "Kết quả OCR vượt giới hạn hoặc không hợp lệ"
    return {"pages": pages, "page_count": plan["page_count"]}


def ocr_pdf(path: str) -> dict:
    """OCR every page of ``path`` that has no text layer. Returns {"page_count", "pages": [...]}.

    Raises ``OcrUnavailableError`` when the runner cannot finish for the whole file.
    """
    from app.extractors.ocr_lite.runner import wait_limit

    with open(path, "rb") as handle:
        digest = hashlib.file_digest(handle, "sha256").hexdigest()
    engine, dpi = engine_name(), ocr_dpi()
    page_timeout = _float_env("CONTRACTDIFF_OCR_PAGE_TIMEOUT", 60.0)
    max_pages = config._bounded_int_env("CONTRACTDIFF_OCR_MAX_PAGES", 30, 0, config.MAX_PDF_PAGES)
    total_timeout = _float_env("CONTRACTDIFF_OCR_TOTAL_TIMEOUT", 600.0)
    key = cache_key(digest, engine, dpi, max_pages)
    try:
        data = _read_result(os.path.join(cache_dir(), key + ".json"))
    except (OSError, ValueError, RecursionError):
        pass  # cache unavailable, evicted, or corrupt
    else:
        data["cached"] = True
        return data
    with _runner_slot(total_timeout, engine) as budget, tempfile.TemporaryDirectory(prefix="cdocr-run-") as tmp:
        out = os.path.join(tmp, "ocr.json")
        plan = os.path.join(tmp, "plan.json")
        command = [sys.executable, "-m", "app.extractors.ocr_lite.runner", "--pdf", os.path.abspath(path),
                   "--dpi", str(dpi), "--engine", engine, "--page-timeout", str(page_timeout)]
        started = time.monotonic()
        try:
            root = Path(__file__).resolve().parents[3]
            # A zero-page run writes the plan without allocating any raster.
            code = run_isolated(command + ["--max-pages", "0", "--plan", plan, "--out", out],
                                root, tmp, budget)
        except subprocess.TimeoutExpired:
            raise OcrUnavailableError(f"Hết thời gian nhận dạng chữ cho cả tệp ({wait_limit(total_timeout)})",
                                      "timeout", _read_plan(plan), _engine_label(engine)) from None
        except (OSError, subprocess.SubprocessError) as error:
            raise OcrUnavailableError("Không chạy được bộ nhận dạng chữ", "failed", None, _engine_label(engine)) from error
        if code != 0 or not os.path.exists(out):
            logging.getLogger(__name__).warning(
                "OCR runner exited with %s", code)
            raise OcrUnavailableError("Bộ nhận dạng chữ dừng bất thường", "failed", _read_plan(plan), _engine_label(engine))
        try:
            geometry = _read_result(plan)
            data = _recognize_pages(command, root, tmp, geometry, _engine_label(engine),
                                    page_timeout, max_pages, started + budget, total_timeout)
        except (OSError, ValueError, RecursionError) as error:
            raise OcrUnavailableError("Kết quả OCR vượt giới hạn hoặc không hợp lệ", "failed",
                                      _read_plan(plan), _engine_label(engine)) from error
        data["seconds"] = round(time.monotonic() - started, 3)
    # Only cache complete runs: a timed-out page may succeed on the next attempt.
    if all(page.get("status") == "ok" for page in data["pages"]):
        try:
            _publish(key, data)
        except OSError:
            logging.getLogger(__name__).warning("Cannot update OCR cache")
    data["cached"] = False
    return data


def review_flags(line: dict) -> bool:
    """A line needs a person when it reads poorly, or when a critical token reads less than surely."""
    if line.get("disputed") or line.get("verified") is False:
        return True
    low = _float_env("CONTRACTDIFF_OCR_LOW_CONF", 0.70)
    critical_low = _float_env("CONTRACTDIFF_OCR_CRITICAL_CONF", 0.90)
    if line["confidence"] < low:
        return True
    words = line["text"].split()
    confidences = line.get("word_confidences") or []
    if len(confidences) != len(words):
        return bool(CRITICAL.search(line["text"])) and line["confidence"] < critical_low
    return any(CRITICAL.search(word) and conf < critical_low for word, conf in zip(words, confidences))


def parse_corrections(raw: str | None) -> dict[str, dict[str, str]]:
    if not raw:
        return {"old": {}, "new": {}}
    data = json.loads(raw)
    if not isinstance(data, dict) or set(data) - {"old", "new"}:
        raise ValueError("ocr_corrections phải là {old: {...}, new: {...}}")
    result = {"old": {}, "new": {}}
    count = 0
    for side in ("old", "new"):
        entries = data.get(side, {})
        if not isinstance(entries, dict):
            raise ValueError("ocr_corrections không hợp lệ")
        for line_id, text in entries.items():
            if not isinstance(line_id, str) or not LINE_ID.match(line_id) or not isinstance(text, str):
                raise ValueError("ocr_corrections không hợp lệ")
            if len(text) > MAX_CORRECTION_CHARS:
                raise ValueError("Dòng sửa quá dài")
            count += 1
            result[side][line_id] = unicodedata.normalize("NFC", "\t".join(" ".join(cell.split()) for cell in text.split("\t")))
    if count > MAX_CORRECTIONS:
        raise ValueError("Quá nhiều dòng sửa")
    return result


HEADING_WORDS = {"dieu": "Điều", "khoan": "Khoản", "chuong": "Chương", "muc": "Mục", "phuluc": "Phụ lục"}
HEADING_START = re.compile(r"^(\S+(?: lục)?)(\s+)(\d+|[IVXLC]+)\b", re.IGNORECASE)


EDGE_SPECK = re.compile(r"^(?:[|_~`']+\s+)+|(?:\s+[|_~`'-]+)+$")


def strip_specks(text: str) -> str:
    """Drop speck tokens that OCR reads at a line edge from scan dirt ("hàng. -", "lọc. |", "| Bên").

    Keep signed values and operators. A leading "- " may be a list
    bullet and is kept. The raw reading stays in ``ocr_text``.
    """
    if any(c.isdigit() for c in text) and any(ch in text for ch in "-—=~"):
        return text
    return EDGE_SPECK.sub("", text)


def _heading_keyword(word: str) -> str | None:
    """Canonical structure keyword for an OCR reading of it, or None.

    Exact match on the de-accented form, or (for keywords of 4+ letters) one letter off with the same
    first letter: "ĐIỀỂU" -> "dieeu" -> Điều, "KHOẢNN" -> Khoản. "Mục" needs an exact match ("Mua 2" stays).
    """
    form = skeleton(word)
    if form in HEADING_WORDS:
        return HEADING_WORDS[form]
    if not form:
        return None
    candidates = [canonical for key, canonical in HEADING_WORDS.items()
                  if len(key) >= 4 and key[0] == form[0] and _distance_at_most_one(form, key)]
    return candidates[0] if len(candidates) == 1 else None


def normalize_heading(text: str) -> str:
    """Restore a structure keyword at line start ("ĐIỂU 1." / "ĐIỀỂU 1." -> "ĐIỀU 1.").

    Only a keyword followed by a number is touched, so the parser recognizes clause headings that OCR
    misread by one accent or one letter. Body text is never changed.
    """
    match = HEADING_START.match(text)
    if not match:
        return text
    word = match.group(1)
    canonical = _heading_keyword(word)
    if canonical is None or word in (canonical, canonical.upper()):
        return text
    replacement = canonical.upper() if word.isupper() else canonical
    return replacement + text[len(word):]


def public_ocr_pages(ocr: dict | None, corrections: dict[str, str]) -> list[dict]:
    """OCR pages as the result carries them (corrections applied, review flags set)."""
    if not ocr:
        return []
    pages = []
    for page in ocr.get("pages", []):
        lines = []
        for line in page["lines"]:
            corrected = line["id"] in corrections
            raw = unicodedata.normalize("NFC", line["text"])
            cell_boxes = line.get("cell_boxes")
            text = corrections[line["id"]] if corrected else (
                normalize_heading(strip_specks(raw)) if postprocess() and not cell_boxes else raw
            )
            entry = {
                "id": line["id"], "text": text, "bbox": line["bbox"],
                "confidence": float(line["confidence"]),
                "needs_review": False if corrected else bool(
                    review_flags(line) or (line.get("cross_checked") and line.get("needs_review"))),
                "corrected": corrected,
            }
            if line.get("cross_checked") and not corrected:
                entry["cross_checked"] = True
            cell_layout = cell_boxes and len(cell_boxes) == text.count("\t") + 1 and "\n" not in text
            if corrected and not cell_layout:
                text = " ".join(text.split())
                entry["text"] = text
            if cell_layout:
                entry["cell_boxes"] = cell_boxes
            if corrected or text != raw or line.get("raw_text"):
                entry["ocr_text"] = line.get("raw_text", line["text"])
            if not corrected and line.get("second_reading"):
                entry["second_reading"] = line["second_reading"]
            lines.append(entry)
        status = page["status"]
        if status == "ok":
            flagged = sum(line["needs_review"] for line in lines)
            mean = page.get("mean_confidence")
            if flagged or (mean is not None and mean < _float_env("CONTRACTDIFF_OCR_LOW_CONF", 0.70)):
                status = "low_confidence"
        out = {
            "page_number": page["page_number"], "status": status, "engine": page["engine"],
            "mean_confidence": page.get("mean_confidence"), "width": page["width"], "height": page["height"],
            "lines": lines,
        }
        if page.get("message"):
            out["message"] = page["message"]
        pages.append(out)
    return pages


def apply_ocr(pages: list[dict], ocr_pages: list[dict]) -> None:
    """Replace the empty text of scanned pages with OCR lines, in the extractor's coordinate frame."""
    by_number = {page["page_number"]: page for page in ocr_pages}
    for page in pages:
        ocr_page = by_number.get(page["page_number"])
        if ocr_page is None or page.get("scoped_placeholder"):
            continue
        # Retain meaningful isolated symbols (e.g. a currency in a table cell).
        lines = [line for line in ocr_page["lines"]
                 if has_content(line["text"]) or CRITICAL.fullmatch(line["text"].strip())]
        if not lines:
            continue
        x_off, y_off = float(page.get("x0", 0.0)), float(page.get("top", 0.0))
        page["text"] = "\n".join(line["text"] for line in lines)
        page["line_boxes"] = [
            {"x0": line["bbox"][0] + x_off, "top": line["bbox"][1] + y_off,
             "x1": line["bbox"][2] + x_off, "bottom": line["bbox"][3] + y_off}
            for line in lines
        ]
        page["line_words"] = None
        page["_ocr_cell_rows"] = [line.get("cell_boxes") for line in lines]
        page["_ocr_text_layer"] = True
        page["warnings"] = [w for w in page.get("warnings", []) if w != "LINE_GEOMETRY_UNAVAILABLE"]


def ocr_page_lists(ocr_pages: list[dict]) -> dict[str, str]:
    """Warning kind -> comma-separated page numbers, for one side."""
    def pages_with(predicate):
        return ",".join(str(p["page_number"]) for p in ocr_pages if predicate(p))

    lists = {"OCR_PAGES": pages_with(lambda p: True),
             "OCR_FAILED_PAGES": pages_with(lambda p: p["status"] in ("failed", "timeout")),
             "OCR_LOW_CONFIDENCE": pages_with(lambda p: any(line["needs_review"] for line in p["lines"]))}
    return {kind: pages for kind, pages in lists.items() if pages}


def ocr_warnings(by_side: dict[str, list[dict]]) -> list[str]:
    """Sided warnings in the DIGITAL_IMAGE_PAGES style: ``OCR_PAGES:old=1,2;new=1``."""
    lists = {side: ocr_page_lists(pages or []) for side, pages in by_side.items()}
    warnings = []
    for kind in ("OCR_PAGES", "OCR_FAILED_PAGES", "OCR_LOW_CONFIDENCE"):
        parts = [f"{side}={lists[side][kind]}" for side in ("old", "new") if kind in lists.get(side, {})]
        if parts:
            warnings.append(f"{kind}:{';'.join(parts)}")
    return warnings


OCR_UNAVAILABLE = "OCR_UNAVAILABLE"
OCR_PAGE_UNCOMPARED = "OCR_PAGE_UNCOMPARED"
FAILED_STATUSES = ("failed", "timeout")
TEXT_LAYER_MIN_CHARS = 20  # same rule as the runner's _page_needs_ocr


def ocr_unavailable_warning(side: str) -> str:
    return f"{OCR_UNAVAILABLE}:{side}"


def unavailable_pages(pages: list[dict], marker: dict) -> list[dict]:
    """One failed/timeout OCR page per page that needed OCR, when OCR could not run for the whole file.

    Pages come from the runner's plan when it was written; otherwise from the extracted text layer
    (an image and fewer than 20 non-space characters, the runner's own rule).
    """
    by_number = {int(page["page_number"]): page for page in pages if not page.get("scoped_placeholder")}
    if marker.get("pages") is not None:
        planned = [(int(p["page_number"]), p.get("width"), p.get("height")) for p in marker["pages"]
                   if int(p["page_number"]) in by_number]
    else:
        planned = []
        for number, page in sorted(by_number.items()):
            text = "".join((page.get("text") or "").replace("\x00", "").split())
            has_image = (bool(page["has_images"]) if page.get("has_images") is not None
                         else float(page.get("image_coverage") or 0.0) > 0.0)
            if has_image and len(text) < TEXT_LAYER_MIN_CHARS:
                planned.append((number, page.get("width"), page.get("height")))
    result = []
    for number, width, height in planned:
        page = by_number[number]
        width = width if _positive(width) else page.get("width")
        height = height if _positive(height) else page.get("height")
        result.append({
            "page_number": number, "status": marker.get("status") or "failed",
            "engine": marker.get("engine") or engine_name(), "mean_confidence": None,
            "width": float(width) if _positive(width) else 595.0,
            "height": float(height) if _positive(height) else 842.0,
            "lines": [], "message": marker.get("message") or "Bộ nhận dạng chữ dừng bất thường",
        })
    return result


def _positive(value) -> bool:
    try:
        return float(value) > 0 and float(value) < float("inf")
    except (TypeError, ValueError):
        return False


def _node_pages(node: dict) -> list[int]:
    return sorted({int(seg["page"]) for seg in node.get("source_segments") or []})


def mark_uncompared_rows(result: dict, by_side: dict[str, list[dict]]) -> set[str]:
    """ADDED/DELETED rows whose counterpart may sit on a page OCR could not read become UNCOMPARED.

    A row is one-sided because its node has no match; when the other side has failed/timeout OCR pages
    in the stretch of the document where the match would be, "added"/"deleted" is not known. That
    stretch runs from the counterpart page of the nearest matched node before this one to the
    counterpart page of the nearest matched node after it (the start/end of the other document when
    there is none). A row is UNCOMPARED when a failed page lies in it; ``pages`` lists those pages.
    Rows tied to a relation or a text move keep their category (they were matched elsewhere).
    Returns the row warning codes added.
    """
    failed = {side: sorted(p["page_number"] for p in by_side.get(side) or [] if p["status"] in FAILED_STATUSES)
              for side in ("old", "new")}
    if not failed["old"] and not failed["new"]:
        return set()
    docs = {side: result[side + "_document"] for side in ("old", "new")}
    nodes = {side: {n["node_id"]: n for n in docs[side]["nodes"]} for side in docs}
    partner = {"old": {}, "new": {}}
    for row in result["alignments"]:
        if row.get("old_node_id") is not None and row.get("new_node_id") is not None:
            partner["old"][row["old_node_id"]] = row["new_node_id"]
            partner["new"][row["new_node_id"]] = row["old_node_id"]
    order = {side: [n["node_id"] for n in docs[side]["nodes"]] for side in docs}
    position = {side: {node_id: i for i, node_id in enumerate(order[side])} for side in docs}

    def window(own_side, node_id, other_side):
        index = position[own_side][node_id]
        low, high = 1, max(1, int(docs[other_side].get("page_count") or 1))
        for previous in reversed(order[own_side][:index]):
            match = partner[own_side].get(previous)
            pages = _node_pages(nodes[other_side][match]) if match is not None else []
            if pages:
                low = pages[-1]
                break
        for following in order[own_side][index + 1:]:
            match = partner[own_side].get(following)
            pages = _node_pages(nodes[other_side][match]) if match is not None else []
            if pages:
                high = pages[0]
                break
        return low, high

    added = set()
    for row in result["alignments"]:
        if row.get("moved_text") or row.get("relation_ids"):
            continue
        if row["category"] == "ADDED" and row.get("old_node_id") is None:
            own_side, other_side, node_id = "new", "old", row.get("new_node_id")
        elif row["category"] == "DELETED" and row.get("new_node_id") is None:
            own_side, other_side, node_id = "old", "new", row.get("old_node_id")
        else:
            continue
        if not failed[other_side] or node_id not in position[own_side]:
            continue
        low, high = window(own_side, node_id, other_side)
        pages = [p for p in failed[other_side] if low <= p <= high]
        if not pages:
            continue
        row["category"] = "UNCOMPARED"
        row["uncompared"] = {"failed_side": other_side, "pages": pages}
        row["word_changes"] = []
        row["change_types"] = []
        row["entity_deltas"] = []
        row["semantic_signals"] = []
        row["warnings"] = sorted(set(row.get("warnings") or []) | {OCR_PAGE_UNCOMPARED})
        reasons = list(row.get("review_reasons") or [])
        if OCR_PAGE_UNCOMPARED not in reasons:
            reasons.append(OCR_PAGE_UNCOMPARED)
        row["review_reasons"] = reasons
        row["needs_review"] = True
        added.add(OCR_PAGE_UNCOMPARED)
    return added


def skeleton(text: str) -> str:
    """Accent-, case- and punctuation-insensitive form, used only to classify a difference as an OCR variant."""
    decomposed = unicodedata.normalize("NFD", text.replace("đ", "d").replace("Đ", "D"))
    letters = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return "".join(ch for ch in letters.casefold() if ch.isalnum())


def has_content(text: str) -> bool:
    return any(ch.isalnum() for ch in text)


def _distance_at_most_one(a: str, b: str) -> bool:
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i + 1:] == b[i + 1:] if len(a) == len(b) else a[i:] == b[i + 1:]


NUMBER = re.compile(r"\d[\d.,/:%]*")

# Words whose misreading flips the meaning of a contract clause. A difference that adds, drops or changes
# one of them is never an OCR variant, however OCR-like it looks. Pairs: thuê (rent) / thuế (tax),
# cấm (forbid) / cầm (hold), trừ (except) / từ (from), lãi (interest) / lại (again), không (not) /
# khống (blank), phạt (penalty) / phát (issue), tăng (increase) / tầng (floor), bán (sell) / bàn (table),
# năm (year, five) / nằm (lie). Single words: negation, permission and obligation (được, phải, chưa,
# chẳng, cấm, miễn) and the words that bound an amount or a period (tối đa / tối thiểu, trước / sau,
# giảm, mua, nợ, hạn, ngày, tháng).
DENY_PAIRS = (("thuê", "thuế"), ("cấm", "cầm"), ("trừ", "từ"), ("lãi", "lại"), ("không", "khống"),
              ("phạt", "phát"), ("tăng", "tầng"), ("bán", "bàn"), ("năm", "nằm"), ("giảm", "giam"),
              ("mua", "mùa"), ("nợ", "nở"), ("hạn", "hàn"), ("trước", "trược"), ("sau", "sáu"))
DENY_WORDS = frozenset(word for pair in DENY_PAIRS for word in pair) | frozenset((
    "được", "phải", "chưa", "chẳng", "miễn", "tối", "đa", "thiểu", "ngày", "tháng", "đã", "sẽ", "chỉ"))


def _numbers(text: str) -> list[str]:
    """Digit runs with their separators ("1,5%", "3/4", "10.000"), trailing sentence punctuation dropped."""
    return [token.rstrip(".,:/") for token in NUMBER.findall(unicodedata.normalize("NFC", text))]


def _words(text: str) -> list[str]:
    words = []
    for token in unicodedata.normalize("NFC", text).casefold().split():
        word = "".join(ch for ch in token if ch.isalnum())
        if word:
            words.append(word)
    return words


def _touches_deny_word(removed: str, added: str) -> bool:
    from collections import Counter

    old, new = Counter(_words(removed)), Counter(_words(added))
    changed = (old - new) + (new - old)
    return any(word in DENY_WORDS for word in changed)


def _accented(text: str) -> str:
    """Case- and punctuation-insensitive form that keeps every accent."""
    return "".join(ch for ch in unicodedata.normalize("NFC", text).casefold() if ch.isalnum())


def looks_like_misreading(removed: str, added: str, uncertain: bool = False) -> bool:
    """True when a difference may be an OCR misreading rather than an edit (reason ``ocr_variant``).

    - Changes to signed values, currencies, dates, units or negation: never a variant.
    - No letter or digit on either side (specks, punctuation): variant.
    - Any digit: the sequence of numbers with their separators (digits and . , / : %) must be identical
      on both sides, so 1,5% / 15%, 10,5 / 105, 3/4 / 34 and l / 1 are never variants.
    - A word of the deny-list changed, added or dropped (thuê/thuế, cấm/cầm, trừ/từ, lãi/lại, được, ...):
      never a variant.
    - Case or punctuation only: variant.
    - Accents only ("giãy"/"giấy"), or one letter off in a word of 3+ letters ("phận"/"ph tận"): variant
      only when the OCR line is ``uncertain`` (flagged for review or read with low confidence); on a
      line read surely such a difference is treated as a real edit.
    """
    # Two nonempty divider runs may differ only in typography. Never
    # apply this to an insertion/deletion or to a span containing a value.
    if all(re.fullmatch(r"[_—―]+", part.strip()) for part in (removed, added)):
        return True
    if critical_tokens(removed) != critical_tokens(added):
        return False
    if not has_content(removed) and not has_content(added):
        return True
    if not removed or not added:
        return False
    if any(ch.isdigit() for ch in removed + added) and _numbers(removed) != _numbers(added):
        return False
    if _touches_deny_word(removed, added):
        return False
    if _accented(removed) == _accented(added):
        return True
    if not uncertain:
        return False
    a, b = skeleton(removed), skeleton(added)
    if a == b:
        return True
    if not _distance_at_most_one(a, b):
        return False
    # The differing position must sit in a word of 3+ letters: "bên A" -> "bên B" is a real edit.
    first = next((i for i, (x, y) in enumerate(zip(a, b)) if x != y), min(len(a), len(b)))
    position = 0
    for word in (skeleton(token) for token in removed.split()):
        if position <= first < position + len(word) or (word and first == len(a) == position + len(word)):
            if sum(not ch.isdigit() for ch in word) >= 3:
                return True
        position += len(word)
    return False


def _span_pages(node: dict, start: int, end: int) -> set[int]:
    pages = set()
    for seg in node.get("source_segments") or []:
        if seg["own_start"] < end and start < seg["own_end"]:
            pages.add(int(seg["page"]))
    return pages


def _line_intervals(page_lines: list[dict]) -> list[tuple[int, int, dict]]:
    """Page-local [start, end) raw character intervals matching ``apply_ocr``."""
    intervals = []
    pos = 0
    for line in page_lines:
        if not (has_content(line["text"]) or CRITICAL.fullmatch(line["text"].strip())):
            continue
        end = pos + len(line["text"])
        intervals.append((pos, end, line))
        pos = end + 1
    return intervals


def _touched_lines(
    node: dict | None,
    span: dict | None,
    pages: dict[int, list[dict]],
    intervals_by_page: dict[int, list[tuple[int, int, dict]]] | None = None,
) -> tuple[list[dict], bool]:
    """OCR lines a change span lies on, and whether part of the span is on OCR text no line accounts for."""
    if node is None or not span:
        return [], False
    start, end = span["start"], span["end"]
    fragment = node["own_text"][start:end]
    pieces = [" ".join(piece.split()) for piece in fragment.split("\n")]
    pieces = [piece for piece in pieces if piece]
    if not pieces:
        return [], False
    segments = node.get("source_segments") or []
    if segments:
        overlapping = [seg for seg in segments if seg["own_start"] < end and start < seg["own_end"]]
        ocr_segs = [seg for seg in overlapping if int(seg["page"]) in pages]
        if not ocr_segs:
            return [], False
        # Prefer exact raw_start..raw_end interval provenance when available so short spans
        # ("1", "đ", repeated phrases) cannot inherit review/correction status from unrelated lines.
        if all(seg.get("raw_exact") and "raw_start" in seg and "raw_end" in seg for seg in ocr_segs):
            found, unlocated = [], False
            for seg in ocr_segs:
                page_no = int(seg["page"])
                intervals = (
                    intervals_by_page[page_no]
                    if intervals_by_page is not None and page_no in intervals_by_page
                    else _line_intervals(pages[page_no])
                )
                lo = max(seg["own_start"], start) - seg["own_start"]
                hi = min(seg["own_end"], end) - seg["own_start"]
                if lo >= hi:
                    continue
                r_start = seg["raw_start"] + lo
                r_end = seg["raw_start"] + hi
                hits = [line for l_start, l_end, line in intervals if l_start < r_end and r_start < l_end]
                if not hits:
                    unlocated = True
                found.extend(line for line in hits if line not in found)
            if found or unlocated:
                return found, unlocated
        candidates = [line for number in sorted({int(seg["page"]) for seg in ocr_segs}) for line in pages[number]]
    else:
        candidates = [line for lines in pages.values() for line in lines]
    found, unlocated = [], False
    for piece in pieces:
        hits = [line for line in candidates if piece in " ".join(line["text"].split())]
        if not hits:
            unlocated = unlocated or bool(segments)
        found.extend(line for line in hits if line not in found)
    return found, unlocated


def classify_ocr_changes(result: dict, ocr: dict) -> list[dict]:
    """One ``ocr_review`` item for every word change that touches OCR text (CONTRACT §4).

    ``ocr_variant``: the difference may be a misreading (``looks_like_misreading``).
    ``ocr_low_confidence``: the changed text lies on a line flagged ``needs_review``.
    ``ocr_source``: any other change on OCR text: the text was read by OCR and must be checked against
    the image. Changes only on lines the user corrected or confirmed are not listed.
    Nothing is hidden: the change stays in the result.
    """
    pages = {side: {page["page_number"]: [line for line in page["lines"]]
                    for page in (ocr.get(side) or []) if page["lines"]}
             for side in ("old", "new")}
    if not pages["old"] and not pages["new"]:
        return []
    intervals = {
        side: {page_no: _line_intervals(lines) for page_no, lines in side_pages.items()}
        for side, side_pages in pages.items()
    }
    variants = postprocess()
    critical_low = _float_env("CONTRACTDIFF_OCR_CRITICAL_CONF", 0.90)
    nodes = {side: {n["node_id"]: n for n in result[side + "_document"]["nodes"]} for side in ("old", "new")}
    review = []
    for row_index, row in enumerate(result["alignments"]):
        old = nodes["old"].get(row.get("old_node_id"))
        new = nodes["new"].get(row.get("new_node_id"))
        for change_index, change in enumerate(row.get("word_changes") or []):
            span_o, span_n = change.get("old_span"), change.get("new_span")
            lines_o, loose_o = _touched_lines(old, span_o, pages["old"], intervals["old"])
            lines_n, loose_n = _touched_lines(new, span_n, pages["new"], intervals["new"])
            touched = lines_o + lines_n
            open_lines = [line for line in touched if not line.get("corrected")]
            if not open_lines and not loose_o and not loose_n:
                continue
            removed = old["own_text"][span_o["start"]:span_o["end"]] if span_o and old else ""
            added = new["own_text"][span_n["start"]:span_n["end"]] if span_n and new else ""
            flagged = any(line["needs_review"] for line in open_lines)
            uncertain = flagged or any(line["confidence"] < critical_low for line in open_lines)
            if variants and looks_like_misreading(removed, added, uncertain):
                reason = "ocr_variant"
            elif flagged:
                reason = "ocr_low_confidence"
            else:
                reason = "ocr_source"
            review.append({"row": row_index, "change": change_index, "reason": reason})
    return review


def crosscheck_enabled() -> bool:
    return os.environ.get("CONTRACTDIFF_OCR_CROSSCHECK", "1").strip().lower() not in ("0", "false", "no", "off")


def cross_check(paths: dict[str, str], data: dict[str, dict],
                locked: dict[str, set[str]] | None = None) -> dict[str, dict]:
    """Give misread regions one reading on both sides (see ``crosscheck``). Never fails the comparison:
    on any error, timeout or missing input both OCR results are returned unchanged. Lines in ``locked``
    (ids the user corrected) are left exactly as OCR read them so their corrections still apply."""
    if not crosscheck_enabled() or not all(isinstance(data.get(s), dict) for s in ("old", "new")):
        return data
    locked = locked or {}
    if any(locked.get(side) for side in ("old", "new")):
        data = {**data, **{side: {**data[side], "pages": [
            {**page, "lines": [dict(line, locked=True) if line.get("id") in locked.get(side, ()) else line
                               for line in page.get("lines", [])]}
            for page in data[side].get("pages", [])]} for side in ("old", "new")}}
    from app.extractors.ocr_lite.engines import TesseractEngine

    timeout = _float_env("CONTRACTDIFF_OCR_CROSSCHECK_TIMEOUT", 60.0)
    started = time.monotonic()
    try:
        with tempfile.TemporaryDirectory(prefix="cdxc-") as tmp:
            source = os.path.join(tmp, "ocr.json")
            out = os.path.join(tmp, "out.json")
            with open(source, "w", encoding="utf-8") as handle:
                json.dump({"old": data["old"], "new": data["new"]}, handle, ensure_ascii=False)
            command = [sys.executable, "-m", "app.extractors.ocr_lite.crosscheck",
                       "--old", os.path.abspath(paths["old"]), "--new", os.path.abspath(paths["new"]),
                       "--ocr", source, "--out", out, "--tesseract", TesseractEngine().binary,
                       "--timeout", str(max(1.0, timeout - 5))]
            with _runner_slot(timeout, "crosscheck"):
                code = run_isolated(command, Path(__file__).resolve().parents[3], tmp, timeout)
            if code != 0:
                raise RuntimeError(f"cross-check exited with {code}")
            result = _read_result(out)
    except (OSError, ValueError, RecursionError, RuntimeError, subprocess.SubprocessError, OcrUnavailableError) as error:
        logging.getLogger(__name__).warning("OCR cross-check skipped: %s", error)
        return data
    by_side = {side: {p["page_number"]: p for p in data[side]["pages"]} for side in ("old", "new")}
    updated = {side: dict(data[side], pages=[dict(p) for p in data[side]["pages"]]) for side in ("old", "new")}
    index = {side: {p["page_number"]: p for p in updated[side]["pages"]} for side in ("old", "new")}
    stats = []
    for page in result.get("pages", []):
        number = page["page_number"]
        if number not in by_side["old"] or number not in by_side["new"]:
            continue
        index["old"][number]["lines"] = [{k: v for k, v in l.items() if k != "locked"} for l in page["old_lines"]]
        index["new"][number]["lines"] = [{k: v for k, v in l.items() if k != "locked"} for l in page["new_lines"]]
        stats.append({k: v for k, v in page.get("stats", {}).items() if k != "evidence"})
    for side in ("old", "new"):
        updated[side]["cross_check"] = {"seconds": round(time.monotonic() - started, 3), "pages": stats}
    return updated
