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

OCR_VERSION = "ocr-lite-3"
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


def postprocess() -> bool:
    """Heading-keyword repair and OCR-variant labelling (switch off only to measure the raw baseline)."""
    return os.environ.get("CONTRACTDIFF_OCR_POSTPROCESS", "1") not in ("0", "false", "off")


def ocr_enabled() -> bool:
    return os.environ.get("CONTRACTDIFF_OCR", "1") not in ("0", "false", "off")


def engine_name() -> str:
    return os.environ.get("CONTRACTDIFF_OCR_ENGINE", "tesseract-adaptive")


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
    if line.get("verified") is False:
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
            result[side][line_id] = unicodedata.normalize("NFC", " ".join(text.split()))
    if count > MAX_CORRECTIONS:
        raise ValueError("Quá nhiều dòng sửa")
    return result


HEADING_WORDS = {"dieu": "Điều", "khoan": "Khoản", "chuong": "Chương", "muc": "Mục", "phuluc": "Phụ lục"}
HEADING_START = re.compile(r"^(\S+(?: lục)?)(\s+)(\d+|[IVXLC]+)\b", re.IGNORECASE)


EDGE_SPECK = re.compile(r"^(?:[|_~=`'—]+\s+)+|(?:\s+[|_~=`'—-]+)+$")


def strip_specks(text: str) -> str:
    """Drop speck tokens that OCR reads at a line edge from scan dirt ("hàng. -", "lọc. |", "| Bên").

    Only whole tokens made of |_~=`'— (and "-" at the end) are removed; a leading "- " may be a list
    bullet and is kept. The raw reading stays in ``ocr_text``.
    """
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
            text = corrections[line["id"]] if corrected else (normalize_heading(strip_specks(raw)) if postprocess() else raw)
            entry = {
                "id": line["id"], "text": text, "bbox": line["bbox"],
                "confidence": float(line["confidence"]),
                "needs_review": False if corrected else review_flags(line),
                "corrected": corrected,
            }
            if corrected or text != raw:
                entry["ocr_text"] = line["text"]
            elif line.get("second_reading"):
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
        # Lines with no letter or digit ("|", "-", "_") are scan edges and specks: they stay in ocr_pages
        # (visible on the page) but are not compared, so they cannot break a heading or create a change.
        lines = [line for line in ocr_page["lines"] if has_content(line["text"])]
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


def _touched_lines(node: dict | None, span: dict | None, pages: dict[int, list[dict]]) -> tuple[list[dict], bool]:
    """OCR lines a change span lies on, and whether part of the span is on OCR text no line accounts for."""
    if node is None or not span:
        return [], False
    fragment = node["own_text"][span["start"]:span["end"]]
    pieces = [" ".join(piece.split()) for piece in fragment.split("\n")]
    pieces = [piece for piece in pieces if piece]
    if not pieces:
        return [], False
    on_pages = _span_pages(node, span["start"], span["end"])
    if node.get("source_segments"):
        candidates = [line for number in sorted(on_pages) for line in pages.get(number, [])]
        if not candidates:
            return [], False
    else:
        candidates = [line for lines in pages.values() for line in lines]
    found, unlocated = [], False
    for piece in pieces:
        hits = [line for line in candidates if piece in " ".join(line["text"].split())]
        if not hits:
            unlocated = unlocated or bool(node.get("source_segments"))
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
    variants = postprocess()
    critical_low = _float_env("CONTRACTDIFF_OCR_CRITICAL_CONF", 0.90)
    nodes = {side: {n["node_id"]: n for n in result[side + "_document"]["nodes"]} for side in ("old", "new")}
    review = []
    for row_index, row in enumerate(result["alignments"]):
        old = nodes["old"].get(row.get("old_node_id"))
        new = nodes["new"].get(row.get("new_node_id"))
        for change_index, change in enumerate(row.get("word_changes") or []):
            span_o, span_n = change.get("old_span"), change.get("new_span")
            lines_o, loose_o = _touched_lines(old, span_o, pages["old"])
            lines_n, loose_n = _touched_lines(new, span_n, pages["new"])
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
