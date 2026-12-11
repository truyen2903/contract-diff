"""Bridge Adaptive OCR (app/extractors/ocr) and Option A + C visual scope notices into structured PDF diff.

Design (Option A + C):
1. ``extract_pdf_lines`` runs unchanged for every page, with zero extra PDF parsing on the digital path.
2. **Shared scan policy**:
   * A page is OCR-eligible if and only if the existing extractor reports an image (``has_images``, before area
     clipping) AND returns no non-whitespace text after stripping NULs.
   * Any extracted text wins (including short clauses and visible or hidden text layers over a full-page raster);
     those pages never run OCR.
3. **Option C + Option A notices**:
   * Every PDF structured result carries the fixed ``scope_notice`` (attached by ``build_result``).
   * Digital pages where the existing layout pass reports an image emit one request-level review warning
     (``DIGITAL_IMAGE_PAGES:old=...;new=...``) with sorted unique page numbers and ``needs_review=True``.
4. **Scanned pages**:
   * Count toward ``OCR_MAX_PAGES_PER_REQUEST`` (HTTP 422 ``OCR_PAGE_LIMIT_EXCEEDED``).
   * Static up-front selection from layout dimensions (pages + megapixels) against ``OCR_TOTAL_BUDGET_SECONDS``;
     unfitted pages are never sent to OCR and receive deterministic ``INCOMPLETE`` fallback.
   * Absolute deadline is checked before each side, immediately after every OCR return, and immediately before
     committing staged OCR text; any timeout or expiry discards the entire staged batch (``INCOMPLETE``).
"""

from __future__ import annotations

import math
import os
import re
import time

from app.core import config
from app.core.config import PDF_SCOPE_NOTICE
from app.core.worker import PDFExtractionTimeoutError
from app.extractors.pdf_extractor import PDFPageLimitError, page_line_words, text_warnings

SCANNED_PAGE_OCR = "SCANNED_PAGE_OCR"
SCANNED_PAGES_OCR = "SCANNED_PAGES_OCR"
OCR_CONTENT_UNVERIFIED = "OCR_CONTENT_UNVERIFIED"
OCR_CRITICAL_TOKEN_UNVERIFIED = "OCR_CRITICAL_TOKEN_UNVERIFIED"
OCR_INCOMPLETE = "OCR_INCOMPLETE"
OCR_FAILED = "OCR_FAILED"
OCR_ENGINE_UNAVAILABLE = "OCR_ENGINE_UNAVAILABLE"
OCR_LOW_QUALITY_PAGE = "OCR_LOW_QUALITY_PAGE"
DIGITAL_IMAGE_PAGES = "DIGITAL_IMAGE_PAGES"

_STATIC_DEFAULT_MAX_PAGE_PIXELS = 20_000_000

# Runtime wall-clock timeout markers: any occurrence triggers atomic discard of partial OCR text across the batch.
_RUNTIME_TIMEOUT_PREFIXES = (
    "OCR_DOCUMENT_TIMEOUT",
    "OCR_PAGE_TIMEOUT",
    "OCR_PASS_TIMEOUT",
    "VERIFICATION_PASS_DEGRADED",
    "VERIFICATION_TIMEOUT",
)
_RUNTIME_TIMEOUT_REASONS = (
    "verification_timeout",
    "verification_deadline_exceeded",
    "document_timeout_unprocessed_page",
    "page_preflight_timeout",
    "text_layer_cross_check_unavailable:timeout",
    "text_layer_cross_check_unavailable:time_budget",
    "text_layer_cross_check_unavailable:preview_timeout",
)

# All incomplete warnings (including deterministic non-timeout ones such as render/decode caps or call-count caps).
_INCOMPLETE_PREFIXES = (
    *_RUNTIME_TIMEOUT_PREFIXES,
    "OCR_INCOMPLETE",
    "OCR_IMAGE_DECODE_CAP",
    "OCR_RENDER_FAILED",
    "OCR_TIMEOUT_DEGRADED",
    "VERIFICATION_BUDGET_REACHED",
    "OCR_CROSS_CHECK_UNAVAILABLE",
)
_INCOMPLETE_REASONS = (
    *_RUNTIME_TIMEOUT_REASONS,
    "embedded_image_not_rendered_decode_cap",
    "ocr_time_budget_exhausted",
    "verification_budget_reached",
    "verification_error",
    "uninspected_image_region",
    "preview_unavailable",
    "render_failed",
    "cross_check_unavailable",
    "cli_timeout_degraded",
)
_LOW_QUALITY_CODES = ("LOW_CONFIDENCE", "DPI_CLAMPED_BY_PIXEL_CAP", "EMPTY_RESULT")
_WORD_WARNING = re.compile(r"^OCR_UNVERIFIED line=(\d+) word=(\d+) (.*)$")
_BBOX_WARNING = re.compile(r"^OCR_UNVERIFIED bbox=\[([^\]]*)\] ?(.*)$")
_LINE_BREAKS = re.compile(r"[\r\n\u0085\u2028\u2029\x0b\x0c]+")


class OCRPageLimitError(PDFPageLimitError):
    """More scanned pages than OCR_MAX_PAGES_PER_REQUEST (mapped to HTTP 422 OCR_PAGE_LIMIT_EXCEEDED)."""

    code = "OCR_PAGE_LIMIT_EXCEEDED"


def _content(page: dict) -> str:
    return (page.get("text") or "").replace("\x00", "").strip()


def _page_has_image(page: dict) -> bool:
    if "has_images" in page and page["has_images"] is not None:
        return bool(page["has_images"])
    return float(page.get("image_coverage") or 0.0) > 0.0


def scanned_page_candidates(pages: list[dict]) -> list[int]:
    """Pages where the extractor reports an image and returns no non-whitespace text after stripping NULs."""
    return [
        int(page["page_number"])
        for page in pages
        if _page_has_image(page) and not _content(page)
    ]


def digital_image_pages(pages: list[dict]) -> list[int]:
    """Sorted digital page numbers where the existing layout pass reports an image (extracted text wins over OCR)."""
    return sorted({
        int(page["page_number"])
        for page in pages
        if _page_has_image(page) and bool(_content(page))
    })


def page_needs_ocr(pages: list[dict]) -> bool:
    """Cheap check (no OCR import): does this document contain any OCR-eligible scanned pages?"""
    return bool(scanned_page_candidates(pages))


def format_digital_image_pages_warning(
    old_pages: list[int] | set[int] | tuple[int, ...],
    new_pages: list[int] | set[int] | tuple[int, ...],
) -> str | None:
    """Format deterministic request-level warning listing sorted old/new digital pages with reported images."""
    old_sorted = sorted({int(p) for p in old_pages if int(p) >= 1})
    new_sorted = sorted({int(p) for p in new_pages if int(p) >= 1})
    if not old_sorted and not new_sorted:
        return None
    parts: list[str] = []
    if old_sorted:
        parts.append(f"old={','.join(str(p) for p in old_sorted)}")
    if new_sorted:
        parts.append(f"new={','.join(str(p) for p in new_sorted)}")
    return f"{DIGITAL_IMAGE_PAGES}:{';'.join(parts)}"


def attach_digital_image_pages_warning(
    result: dict,
    digital_pages_by_side: dict[str, list[int]],
) -> dict:
    """Attach Option A's single request-level digital-image page warning (no extra PDF parsing)."""
    old_ocr = set(result.get("old_document", {}).get("ocr_pages") or ())
    new_ocr = set(result.get("new_document", {}).get("ocr_pages") or ())
    old_pages = [p for p in digital_pages_by_side.get("old", ()) if int(p) not in old_ocr]
    new_pages = [p for p in digital_pages_by_side.get("new", ()) if int(p) not in new_ocr]
    warning = format_digital_image_pages_warning(old_pages, new_pages)
    if warning is None:
        return result
    result["warnings"] = sorted(set(result["warnings"]) | {warning})
    result["needs_review"] = True
    return result


def check_ocr_page_limit(scanned_by_side: dict[str, list[int]]) -> None:
    total_scanned = sum(len(v) for v in scanned_by_side.values())
    if total_scanned > config.OCR_MAX_PAGES_PER_REQUEST:
        detail = ", ".join(f"{side}: {len(v)}" for side, v in scanned_by_side.items() if v)
        raise OCRPageLimitError(
            f"cần OCR {total_scanned} trang scan ({detail}), vượt giới hạn {config.OCR_MAX_PAGES_PER_REQUEST} "
            f"trang OCR mỗi yêu cầu"
        )


def _to_displayed(bbox, width: float, height: float, rotation: int, off_x: float, off_y: float) -> list[float]:
    """Unrotated CropBox bbox (OCR module space) -> pdfplumber page space (digital line_boxes / chars frame)."""
    x0, y0, x1, y1 = (float(v) for v in bbox[:4])
    rot = int(rotation) % 360
    pts = []
    for ux, uy in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):
        if rot == 90:
            dx, dy = height - uy, ux
        elif rot == 180:
            dx, dy = width - ux, height - uy
        elif rot == 270:
            dx, dy = uy, width - ux
        else:
            dx, dy = ux, uy
        pts.append((dx + off_x, dy + off_y))
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return [round(min(xs), 2), round(min(ys), 2), round(max(xs), 2), round(max(ys), 2)]


def _conf(value) -> float | None:
    if value is None:
        return None
    return round(max(0.0, min(100.0, float(value))), 2)


def _dedupe(items: list[str]) -> list[str]:
    seen, out = set(), []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _is_runtime_timeout_warning(warning: str) -> bool:
    if warning.startswith(_RUNTIME_TIMEOUT_PREFIXES):
        return True
    return warning.startswith("OCR_UNVERIFIED ") and any(r in warning for r in _RUNTIME_TIMEOUT_REASONS)


def _is_incomplete_warning(warning: str) -> bool:
    if warning.startswith(_INCOMPLETE_PREFIXES):
        return True
    return warning.startswith("OCR_UNVERIFIED ") and any(r in warning for r in _INCOMPLETE_REASONS)


def _is_low_quality_warning(warning: str) -> bool:
    return warning in _LOW_QUALITY_CODES or warning.endswith("_DEGRADED")


def _transform(ocr_page) -> tuple:
    return (ocr_page.width, ocr_page.height, ocr_page.rotation, ocr_page.disp_offset_x, ocr_page.disp_offset_y)


def _bbox_evidence(ocr_page, page_no: int) -> list[dict]:
    """Located evidence for every ``OCR_UNVERIFIED bbox=[...]`` warning of a module page result."""
    out = []
    tr = _transform(ocr_page)
    for warning in ocr_page.warnings:
        match = _BBOX_WARNING.match(warning)
        if not match:
            continue
        try:
            raw = [float(v) for v in match.group(1).split(",")]
        except ValueError:
            continue
        if len(raw) != 4:
            continue
        x0, top, x1, bottom = _to_displayed(raw, *tr)
        out.append({"page": page_no, "x0": x0, "top": top, "x1": x1, "bottom": bottom,
                    "text": None, "critical": None, "conf": None, "warning": warning,
                    "line_index": None, "raw_start": None, "raw_end": None, "node_id": None})
    return out


def ocr_page_to_layout(ocr_page, digital_page: dict) -> tuple[dict, list[dict], list[dict], dict]:
    """Convert one OCRPageResult into the extract_pdf_lines page structure plus OCR lines/evidence."""
    page_no = int(digital_page["page_number"])
    tr = _transform(ocr_page)
    text_lines: list[str] = []
    boxes: list[dict] = []
    layout_words: list[dict] = []
    lines_out: list[dict] = []
    word_pos: dict[tuple[int, int], dict] = {}
    raw_offset = 0
    for li, line in enumerate(ocr_page.lines, start=1):
        parts, words_out, confs = [], [], []
        cursor = 0
        line_index = len(text_lines)
        for wi, word in enumerate(line.words, start=1):
            wtext = _LINE_BREAKS.sub(" ", word.text or "").strip()
            bbox = _to_displayed(word.bbox, *tr)
            info = {"word": word, "bbox": bbox, "raw_start": None, "raw_end": None, "line_index": line_index}
            word_pos[(li, wi)] = info
            if not wtext:
                continue
            if parts:
                cursor += 1
            info["raw_start"] = raw_offset + cursor
            info["raw_end"] = raw_offset + cursor + len(wtext)
            parts.append(wtext)
            cursor += len(wtext)
            conf = _conf(word.conf) if word.source == "OCR" else None
            if conf is not None:
                confs.append(conf)
            words_out.append({"text": wtext, "x0": bbox[0], "top": bbox[1], "x1": bbox[2], "bottom": bbox[3],
                              "conf": conf, "source": word.source, "critical": word.critical})
            layout_words.append({"text": wtext, "x0": bbox[0], "top": bbox[1], "x1": bbox[2], "bottom": bbox[3]})
        line_text = " ".join(parts)
        if not line_text.strip():
            continue
        lbox = _to_displayed(line.bbox, *tr)
        source = "OCR" if any(w.source == "OCR" for w in line.words) else "PDF_TEXT"
        text_lines.append(line_text)
        boxes.append({"x0": lbox[0], "top": lbox[1], "x1": lbox[2], "bottom": lbox[3]})
        lines_out.append({
            "page": page_no, "line_index": line_index, "text": line_text,
            "x0": lbox[0], "top": lbox[1], "x1": lbox[2], "bottom": lbox[3],
            "source": source,
            "conf": round(sum(confs) / len(confs), 2) if confs else None,
            "min_conf": min(confs) if confs else None,
            "words": words_out,
        })
        raw_offset += len(line_text) + 1

    text = "\n".join(text_lines)
    line_boxes = boxes if boxes else [None]
    page_warnings = [SCANNED_PAGE_OCR, OCR_CONTENT_UNVERIFIED] + list(ocr_page.warnings)
    incomplete = any(_is_incomplete_warning(w) for w in ocr_page.warnings)
    low_quality = incomplete or any(_is_low_quality_warning(w) for w in ocr_page.warnings)
    if low_quality:
        page_warnings.append(OCR_LOW_QUALITY_PAGE)
    if incomplete:
        page_warnings.append(OCR_INCOMPLETE)
    layout = {
        "page_number": page_no,
        "text": text,
        "width": digital_page.get("width"),
        "height": digital_page.get("height"),
        "rotation": digital_page.get("rotation"),
        "x0": digital_page.get("x0", 0.0),
        "top": digital_page.get("top", 0.0),
        "line_boxes": line_boxes,
        "line_words": page_line_words(line_boxes, layout_words),
        "image_coverage": digital_page.get("image_coverage", 0.0),
        "has_images": _page_has_image(digital_page),
        "warnings": _dedupe(text_warnings(text) + page_warnings),
    }

    evidence: list[dict] = []
    covered: set[tuple[int, int]] = set()

    def _word_evidence(key, warning):
        info = word_pos[key]
        word = info["word"]
        kind = word.critical or ("table_cell" if getattr(word, "in_table_cell", False) else None)
        x0, top, x1, bottom = info["bbox"]
        evidence.append({"page": page_no, "x0": x0, "top": top, "x1": x1, "bottom": bottom,
                         "text": word.text, "critical": kind, "conf": _conf(word.conf), "warning": warning,
                         "line_index": info["line_index"], "raw_start": info["raw_start"],
                         "raw_end": info["raw_end"], "node_id": None})
        covered.add(key)

    for warning in ocr_page.warnings:
        match = _WORD_WARNING.match(warning)
        if match:
            key = (int(match.group(1)), int(match.group(2)))
            if key in word_pos:
                _word_evidence(key, warning)
    evidence.extend(_bbox_evidence(ocr_page, page_no))
    for key, info in word_pos.items():
        word = info["word"]
        if key in covered or word.source != "OCR":
            continue
        if word.critical is not None or getattr(word, "in_table_cell", False):
            _word_evidence(key, f"OCR_UNVERIFIED line={key[0]} word={key[1]} ocr_needs_review single_reading")

    flags = {"incomplete": incomplete, "low_quality": low_quality}
    return layout, lines_out, evidence, flags


def _page_wide_warning(page: dict, reason: str) -> tuple[str, dict]:
    width = float(page.get("width") or 0.0)
    height = float(page.get("height") or 0.0)
    warning = f"OCR_UNVERIFIED bbox=[0.00,0.00,{width:.2f},{height:.2f}] {reason}"
    ev = {"page": int(page["page_number"]), "x0": 0.0, "top": 0.0, "x1": width, "bottom": height,
          "text": None, "critical": None, "conf": None, "warning": warning,
          "line_index": None, "raw_start": None, "raw_end": None, "node_id": None}
    return warning, ev


def _unprocessed_page(page: dict, codes: list[str], reason: str) -> tuple[dict, list[dict]]:
    """Keep the (empty) eligible page and attach located page-wide warnings instead of failing the request."""
    warning, ev = _page_wide_warning(page, reason)
    new_page = dict(page)
    new_page["warnings"] = _dedupe(list(page.get("warnings", [])) + [SCANNED_PAGE_OCR, OCR_CONTENT_UNVERIFIED,
                                                                     OCR_LOW_QUALITY_PAGE, *codes, warning])
    return new_page, [ev]


def _new_meta() -> dict:
    return {"pages": [], "low_quality_pages": [], "lines": [], "evidence": [], "incomplete": False, "failed": False}


def _import_ocr():
    """Import the OCR stack with single-threaded pools; any failure becomes an OCR warning (never a 500)."""
    for name, value in config.OCR_THREAD_ENV.items():
        os.environ[name] = value
    try:
        from app.extractors.ocr import OCRLimits, is_tesseract_available, process_pdf
        from app.extractors.ocr.limits import DEFAULT_PAGE_TIMEOUT_S

        return (OCRLimits, is_tesseract_available, process_pdf, DEFAULT_PAGE_TIMEOUT_S), None
    except Exception as error:
        return None, f"ocr_init_failed:{type(error).__name__}"


def _static_render_pixels(width_pt: float, height_pt: float, target_dpi: int = 300,
                          max_pixels: int = _STATIC_DEFAULT_MAX_PAGE_PIXELS) -> int:
    if width_pt <= 0.0 or height_pt <= 0.0:
        return 0
    scale = target_dpi / 72.0
    est = int(math.ceil(width_pt * scale)) * int(math.ceil(height_pt * scale))
    return min(max_pixels, max(1, est))


def _select_static_ocr_pages(
    scanned: dict[str, list[int]],
    pages_by_side: dict[str, list[dict]],
) -> dict[str, list[int]]:
    """Deterministically pick which scanned pages fit inside ``OCR_TOTAL_BUDGET_SECONDS`` from layout dimensions."""
    static_budget = max(0.0, float(config.OCR_TOTAL_BUDGET_SECONDS))
    base_cost = max(0.0, float(config.OCR_STATIC_BASE_SECONDS_PER_PAGE))
    mp_cost = max(0.0, float(config.OCR_STATIC_SECONDS_PER_MEGAPIXEL))
    page_lookup = {
        side: {int(p["page_number"]): p for p in pages}
        for side, pages in pages_by_side.items()
    }

    sides = [s for s in ("old", "new") if scanned.get(s)] + [
        s for s in scanned if s not in ("old", "new") and scanned.get(s)
    ]
    ordered_pairs: list[tuple[str, int]] = []
    max_len = max((len(scanned[s]) for s in sides), default=0)
    for i in range(max_len):
        for s in sides:
            if i < len(scanned[s]):
                ordered_pairs.append((s, scanned[s][i]))

    planned: dict[str, list[int]] = {s: [] for s in scanned}
    spent = 0.0
    for side, page_no in ordered_pairs:
        pdict = page_lookup[side][page_no]
        w_pt = float(pdict.get("width") or 0.0)
        h_pt = float(pdict.get("height") or 0.0)
        eff_mp = _static_render_pixels(w_pt, h_pt) / 1_000_000.0
        est_s = base_cost + mp_cost * eff_mp
        if spent + est_s <= static_budget + 1e-9 and static_budget >= float(config.OCR_MIN_SIDE_BUDGET_SECONDS):
            planned[side].append(page_no)
            spent += est_s
    for side in planned:
        planned[side].sort()
    return planned


def apply_ocr(pages_by_side: dict, paths: dict, *, deadline: float, max_pages: int, run_ocr=None) -> dict:
    """OCR eligible scanned pages in place and return per-side OCR metadata.

    Digital pages are never touched here. Up-front page selection uses layout dimensions only; the absolute
    deadline is checked before each side, immediately after every OCR return, and immediately before committing
    staged text. Any runtime timeout or deadline expiry discards the entire staged batch (``INCOMPLETE``).
    """
    scanned = {side: scanned_page_candidates(pages) for side, pages in pages_by_side.items()}
    total_scanned = sum(len(v) for v in scanned.values())
    if total_scanned == 0:
        return {}
    check_ocr_page_limit(scanned)

    stack, init_failure = _import_ocr()
    engine_ok = False
    if stack is not None:
        OCRLimits, is_tesseract_available, process_pdf, default_page_timeout = stack
        run_ocr = run_ocr or process_pdf
        try:
            engine_ok = run_ocr is not process_pdf or bool(is_tesseract_available())
        except Exception as error:
            init_failure = f"ocr_init_failed:{type(error).__name__}"

    meta_by_side: dict = {}
    if init_failure is not None or not engine_ok:
        err_reason = init_failure if init_failure is not None else "ocr_engine_unavailable"
        err_failure = ([OCR_FAILED, OCR_ENGINE_UNAVAILABLE], err_reason)
        for side, cands in scanned.items():
            if not cands:
                continue
            meta = meta_by_side.setdefault(side, _new_meta())
            pages = pages_by_side[side]
            idx_map = {int(p["page_number"]): i for i, p in enumerate(pages)}
            for page_no in cands:
                _apply_scanned_fallback(meta, pages, idx_map[page_no], err_failure)
        return _prune_empty_meta(meta_by_side)

    planned = _select_static_ocr_pages(scanned, pages_by_side)
    total_planned = sum(len(v) for v in planned.values())
    timeout_fallback = ([OCR_INCOMPLETE], "ocr_time_budget_exhausted")
    if total_planned == 0:
        for side, cands in scanned.items():
            if not cands:
                continue
            meta = meta_by_side.setdefault(side, _new_meta())
            pages = pages_by_side[side]
            idx_map = {int(p["page_number"]): i for i, p in enumerate(pages)}
            for page_no in cands:
                _apply_scanned_fallback(meta, pages, idx_map[page_no], timeout_fallback)
        return _prune_empty_meta(meta_by_side)

    now = time.monotonic()
    budget_end = min(
        now + float(config.OCR_TOTAL_BUDGET_SECONDS),
        deadline - float(config.OCR_RESERVE_SECONDS),
        deadline,
    )
    staged_results: dict[str, dict[int, object]] = {}
    staged_failures: dict[str, tuple[list[str], str] | None] = {}
    runtime_timed_out = False
    pages_left = total_planned

    for side, plan_cands in planned.items():
        if not plan_cands:
            continue
        remaining = budget_end - time.monotonic()
        side_budget = max(0.0, remaining) * len(plan_cands) / pages_left
        pages_left -= len(plan_cands)
        if remaining <= 0.0 or side_budget < float(config.OCR_MIN_SIDE_BUDGET_SECONDS):
            runtime_timed_out = True
            break
        limits = OCRLimits(
            max_pages=max_pages,
            total_timeout_s=side_budget,
            page_timeout_s=min(default_page_timeout, side_budget),
            max_workers=1,
        )
        try:
            doc = run_ocr(paths[side], limits=limits, only_pages=set(plan_cands))
            side_map = {int(p.page): p for p in doc.pages}
        except MemoryError:
            raise
        except (PDFExtractionTimeoutError, TimeoutError):
            runtime_timed_out = True
            break
        except Exception as error:
            if time.monotonic() >= budget_end:
                runtime_timed_out = True
                break
            staged_results[side] = {}
            staged_failures[side] = ([OCR_FAILED], f"ocr_failed:{type(error).__name__}")
            continue

        # Check absolute deadline immediately after every OCR return.
        if time.monotonic() >= budget_end:
            runtime_timed_out = True
            break
        if any(_is_runtime_timeout_warning(w) for p in side_map.values() for w in p.warnings):
            runtime_timed_out = True
            break
        staged_results[side] = side_map
        staged_failures[side] = None

    # Check absolute deadline before staging converted layouts and evidence.
    if not runtime_timed_out and time.monotonic() >= budget_end:
        runtime_timed_out = True

    staged_pages: dict[str, list[dict]] = {}
    staged_meta: dict[str, dict] = {}
    if not runtime_timed_out:
        for side, cands in scanned.items():
            if not cands:
                continue
            meta = staged_meta.setdefault(side, _new_meta())
            pages_copy = list(pages_by_side[side])
            staged_pages[side] = pages_copy
            idx_map = {int(p["page_number"]): i for i, p in enumerate(pages_copy)}
            plan_set = set(planned.get(side, ()))
            side_res = staged_results.get(side, {})
            side_fail = staged_failures.get(side)
            for page_no in cands:
                if page_no not in plan_set:
                    _apply_scanned_fallback(meta, pages_copy, idx_map[page_no], timeout_fallback)
                else:
                    _apply_scanned_page(meta, pages_copy, idx_map[page_no], side_res.get(page_no), side_fail)
                if time.monotonic() >= budget_end:
                    runtime_timed_out = True
                    break
            if runtime_timed_out:
                break

    # Check absolute deadline after conversion and immediately before publishing staged batch.
    if not runtime_timed_out and time.monotonic() >= budget_end:
        runtime_timed_out = True

    if runtime_timed_out:
        # Discard all partial OCR text so timing variations never produce partial merges.
        for side, cands in scanned.items():
            if not cands:
                continue
            meta = meta_by_side.setdefault(side, _new_meta())
            pages = pages_by_side[side]
            idx_map = {int(p["page_number"]): i for i, p in enumerate(pages)}
            for page_no in cands:
                _apply_scanned_fallback(meta, pages, idx_map[page_no], timeout_fallback)
        return _prune_empty_meta(meta_by_side)

    for side, pages_copy in staged_pages.items():
        pages_by_side[side][:] = pages_copy
    return _prune_empty_meta(staged_meta)


def _prune_empty_meta(meta_by_side: dict) -> dict:
    for side in [s for s, m in meta_by_side.items() if not m["pages"]]:
        del meta_by_side[side]
    return meta_by_side


def _flag(meta: dict, codes: list[str]) -> None:
    meta["incomplete"] |= OCR_INCOMPLETE in codes
    meta["failed"] |= OCR_FAILED in codes


def _replace_with_ocr(meta: dict, pages: list[dict], i: int, ocr_page) -> tuple[list[str], str] | None:
    digital = pages[i]
    page_no = int(digital["page_number"])
    try:
        layout, lines_out, evidence, flags = ocr_page_to_layout(ocr_page, digital)
    except MemoryError:
        raise
    except Exception as error:
        return [OCR_FAILED], f"ocr_conversion_failed:{type(error).__name__}"
    meta["pages"].append(page_no)
    pages[i] = layout
    meta["lines"].extend(lines_out)
    meta["evidence"].extend(evidence)
    meta["incomplete"] |= flags["incomplete"]
    if flags["low_quality"]:
        meta["low_quality_pages"].append(page_no)
    return None


def _apply_scanned_fallback(meta: dict, pages: list[dict], i: int, failure: tuple[list[str], str]) -> None:
    codes, reason = failure
    page_no = int(pages[i]["page_number"])
    meta["pages"].append(page_no)
    pages[i], evidence = _unprocessed_page(pages[i], codes, reason)
    meta["evidence"].extend(evidence)
    meta["low_quality_pages"].append(page_no)
    _flag(meta, codes)


def _apply_scanned_page(meta: dict, pages: list[dict], i: int, ocr_page, failure) -> None:
    if failure is None and ocr_page is None:
        failure = ([OCR_FAILED], "ocr_page_missing")
    if failure is not None:
        _apply_scanned_fallback(meta, pages, i, failure)
        return
    conv_failure = _replace_with_ocr(meta, pages, i, ocr_page)
    if conv_failure is not None:
        _apply_scanned_fallback(meta, pages, i, conv_failure)


def _node_pages(node: dict) -> set[int]:
    return {int(s["page"]) for s in node.get("source_segments", [])}


def _owner(nodes: list[dict], page: int, raw_start: int) -> str | None:
    for node in nodes:
        for seg in node.get("source_segments", []):
            if int(seg["page"]) == page and seg["raw_start"] <= raw_start < seg["raw_end"]:
                return node["node_id"]
    return None


def attach_ocr_review(result: dict, meta_by_side: dict) -> dict:
    """Add OCR review data to a structured result (additive fields; existing meanings unchanged)."""
    if not meta_by_side:
        return result
    added: set[str] = set()
    critical_nodes: dict[str, set[str]] = {"old": set(), "new": set()}
    ocr_nodes: dict[str, set[str]] = {"old": set(), "new": set()}
    for side, meta in meta_by_side.items():
        doc = result[f"{side}_document"]
        nodes = doc["nodes"]
        ocr_pages = set(meta["pages"])
        for ev in meta["evidence"]:
            if ev["raw_start"] is not None and ev["page"] in ocr_pages:
                ev["node_id"] = _owner(nodes, ev["page"], ev["raw_start"])
            if ev["critical"] is not None and ev["node_id"] is not None:
                critical_nodes[side].add(ev["node_id"])
        ocr_nodes[side] = {n["node_id"] for n in nodes if _node_pages(n) & ocr_pages}
        warnings = {SCANNED_PAGES_OCR}
        if any(ev["critical"] is not None for ev in meta["evidence"]):
            warnings.add(OCR_CRITICAL_TOKEN_UNVERIFIED)
        if meta["incomplete"]:
            warnings.add(OCR_INCOMPLETE)
        if meta["failed"]:
            warnings.add(OCR_FAILED)
        if meta["low_quality_pages"]:
            warnings.add(OCR_LOW_QUALITY_PAGE)
        doc["warnings"] = sorted(set(doc["warnings"]) | warnings)
        doc["needs_review"] = True
        doc["ocr_pages"] = sorted(ocr_pages)
        doc["ocr_lines"] = meta["lines"]
        doc["ocr_evidence"] = meta["evidence"]
        added |= warnings

    for row in result.get("alignments", []):
        row_warnings = set()
        for side in ("old", "new"):
            node_id = row.get(f"{side}_node_id")
            if node_id is None:
                continue
            if node_id in ocr_nodes[side]:
                row_warnings.add(OCR_CONTENT_UNVERIFIED)
            if node_id in critical_nodes[side]:
                row_warnings.add(OCR_CRITICAL_TOKEN_UNVERIFIED)
        if row_warnings:
            row["warnings"] = sorted(set(row["warnings"]) | row_warnings)
            row["needs_review"] = True
            added |= row_warnings

    status = "COMPLETE"
    if any(m["incomplete"] for m in meta_by_side.values()):
        status = "INCOMPLETE"
    if any(m["failed"] for m in meta_by_side.values()):
        status = "FAILED"
    result["warnings"] = sorted(set(result["warnings"]) | added)
    result["needs_review"] = True
    result["ocr"] = {
        "processing_status": status,
        "old_pages": sorted(meta_by_side.get("old", {}).get("pages", [])),
        "new_pages": sorted(meta_by_side.get("new", {}).get("pages", [])),
        "old_low_quality_pages": sorted(set(meta_by_side.get("old", {}).get("low_quality_pages", []))),
        "new_low_quality_pages": sorted(set(meta_by_side.get("new", {}).get("low_quality_pages", []))),
        "review_required": True,
    }
    return result
