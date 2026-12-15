"""OCR stage of the structured PDF comparison.

``ocr_pdf`` runs the runner process on one uploaded PDF (with a disk cache keyed by the file's SHA-256,
the engine and the DPI, so a recomparison after a user correction does not OCR again).
``review_flags`` marks lines a person must check. ``apply_ocr`` puts OCR lines (with the user's
corrections) into the extracted pages before parsing, so OCR text flows through the unchanged parser,
aligner and diff, and ``public_ocr_pages`` is what the result carries for the Bản gốc view.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata

OCR_VERSION = "ocr-lite-1"
LINE_ID = re.compile(r"^p[1-9][0-9]{0,4}-l[1-9][0-9]{0,5}$")
MAX_CORRECTION_CHARS = 4_000
MAX_CORRECTIONS = 5_000

# Tokens whose misreading changes the meaning of a contract: amounts, dates, rates, negation.
CRITICAL = re.compile(
    r"\d|%|\b(?:không|chưa|chẳng|trừ|ngoại trừ|cấm|đồng|vnđ|vnd|usd|ngày|tháng|năm)\b",
    re.IGNORECASE,
)


def _float_env(name, default):
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


def ocr_enabled() -> bool:
    return os.environ.get("CONTRACTDIFF_OCR", "1") not in ("0", "false", "off")


def engine_name() -> str:
    return os.environ.get("CONTRACTDIFF_OCR_ENGINE", "tesseract")


def ocr_dpi() -> int:
    return int(_float_env("CONTRACTDIFF_OCR_DPI", 300))


def cache_dir() -> str:
    path = os.environ.get("CONTRACTDIFF_OCR_CACHE") or os.path.join(tempfile.gettempdir(), "contractdiff-ocr-cache")
    os.makedirs(path, mode=0o700, exist_ok=True)
    return path


_ocr_slots = threading.BoundedSemaphore(max(1, int(_float_env("CONTRACTDIFF_OCR_WORKERS", 2))))


class OcrUnavailableError(RuntimeError):
    pass


def ocr_pdf(path: str) -> dict:
    """OCR every page of ``path`` that has no text layer. Returns {"page_count", "pages": [...]}."""
    with open(path, "rb") as handle:
        digest = hashlib.sha256(handle.read()).hexdigest()
    engine, dpi = engine_name(), ocr_dpi()
    key = hashlib.sha256(f"{OCR_VERSION}|{engine}|{dpi}|{digest}".encode()).hexdigest()
    cached = os.path.join(cache_dir(), key + ".json")
    if os.path.exists(cached):
        with open(cached, encoding="utf-8") as handle:
            data = json.load(handle)
        data["cached"] = True
        return data
    page_timeout = _float_env("CONTRACTDIFF_OCR_PAGE_TIMEOUT", 60.0)
    max_pages = int(_float_env("CONTRACTDIFF_OCR_MAX_PAGES", 30))
    total_timeout = _float_env("CONTRACTDIFF_OCR_TOTAL_TIMEOUT", 600.0)
    with _ocr_slots, tempfile.TemporaryDirectory(prefix="cdocr-run-") as tmp:
        out = os.path.join(tmp, "ocr.json")
        command = [sys.executable, "-m", "app.extractors.ocr_lite.runner", "--pdf", path, "--out", out,
                   "--dpi", str(dpi), "--engine", engine, "--page-timeout", str(page_timeout),
                   "--max-pages", str(max_pages)]
        started = time.monotonic()
        try:
            proc = subprocess.run(command, capture_output=True, timeout=total_timeout,
                                  cwd=os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
                                      os.path.abspath(__file__))))))
        except subprocess.TimeoutExpired:
            raise OcrUnavailableError("OCR quá thời gian cho cả tài liệu") from None
        if proc.returncode != 0 or not os.path.exists(out):
            raise OcrUnavailableError("OCR không chạy được: " + proc.stderr.decode("utf-8", "replace")[-200:])
        with open(out, encoding="utf-8") as handle:
            data = json.load(handle)
        data["seconds"] = round(time.monotonic() - started, 3)
    # Only cache complete runs: a timed-out page may succeed on the next attempt.
    if all(page.get("status") == "ok" for page in data["pages"]):
        tmp_path = cached + f".{os.getpid()}.tmp"
        with open(tmp_path, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False)
        os.replace(tmp_path, cached)
    data["cached"] = False
    return data


def review_flags(line: dict) -> bool:
    """A line needs a person when it reads poorly, or when a critical token reads less than surely."""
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
        entries = data.get(side) or {}
        if not isinstance(entries, dict):
            raise ValueError("ocr_corrections không hợp lệ")
        for line_id, text in entries.items():
            if not isinstance(line_id, str) or not LINE_ID.match(line_id) or not isinstance(text, str):
                raise ValueError("ocr_corrections không hợp lệ")
            if len(text) > MAX_CORRECTION_CHARS:
                raise ValueError("Dòng sửa quá dài")
            count += 1
            result[side][line_id] = unicodedata.normalize("NFC", " ".join(text.split()))
    if count > MAX_CORRECTIONS:
        raise ValueError("Quá nhiều dòng sửa")
    return result


def public_ocr_pages(ocr: dict | None, corrections: dict[str, str]) -> list[dict]:
    """OCR pages as the result carries them (corrections applied, review flags set)."""
    if not ocr:
        return []
    pages = []
    for page in ocr.get("pages", []):
        lines = []
        for line in page["lines"]:
            corrected = line["id"] in corrections
            text = corrections[line["id"]] if corrected else unicodedata.normalize("NFC", line["text"])
            entry = {
                "id": line["id"], "text": text, "bbox": line["bbox"],
                "confidence": float(line["confidence"]),
                "needs_review": False if corrected else review_flags(line),
                "corrected": corrected,
            }
            if corrected:
                entry["ocr_text"] = line["text"]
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
        lines = [line for line in ocr_page["lines"] if line["text"].strip()]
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
        page["warnings"] = [w for w in page.get("warnings", []) if w != "LINE_GEOMETRY_UNAVAILABLE"]


def ocr_warnings(ocr_pages: list[dict]) -> list[str]:
    def pages_with(predicate):
        return ",".join(str(p["page_number"]) for p in ocr_pages if predicate(p))

    warnings = []
    if ocr_pages:
        warnings.append("OCR_PAGES:" + pages_with(lambda p: True))
    failed = pages_with(lambda p: p["status"] in ("failed", "timeout"))
    if failed:
        warnings.append("OCR_FAILED_PAGES:" + failed)
    low = pages_with(lambda p: any(line["needs_review"] for line in p["lines"]))
    if low:
        warnings.append("OCR_LOW_CONFIDENCE:" + low)
    return warnings
