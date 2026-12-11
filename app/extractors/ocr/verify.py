"""Selective multi-configuration re-OCR reading collection without certification (Directive A)."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
import math
import re
import unicodedata

import cv2
import numpy as np

from app.extractors.ocr.critical import has_ambiguous_currency, has_mixed_glyph_confusable
from app.extractors.ocr.geometry import (
    CropTransform,
    PageTransform,
    bbox_area,
    bbox_intersection_area,
    bbox_iou,
    horizontal_overlap_ratio,
    vertical_overlap_ratio,
)
from app.extractors.ocr.limits import DeadlineTracker, OCRLimits, OCRTimeoutError
from app.extractors.ocr.models import OCRLine, OCRReading, OCRWord, PreprocessPlan
from app.extractors.ocr.preprocess import (
    apply_preprocess,
    compute_capped_crop_geometry,
    normalize_background_illumination,
    pad_white_border,
)
from app.extractors.ocr.tables import strip_crop_border_rules
from app.extractors.ocr.tesseract import (
    TSVWord,
    get_available_languages,
    run_tesseract_tsv,
    tsv_words_to_ocr_lines,
)

_ATTACHED_PUNCT = frozenset({",", ".", ";", ":", ")", "]", "}", "%", "‰"})
_LEADING_PUNCT = frozenset({"(", "[", "{", "$", "€", "£", "¥", "₫", "-", "+", "−", "–"})
_PURE_ONES_RE = re.compile(r"^[1Il|]{2,5}$")


def normalize_for_agreement(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).strip().split())


def evaluate_readings_agreement(readings: list[OCRReading], *, min_conf: float = 0.0) -> bool:
    if len(readings) < 2 or len({r.config for r in readings if r.config}) < 2:
        return False
    norm_texts = {normalize_for_agreement(r.text) for r in readings}
    if "" in norm_texts or len(norm_texts) != 1:
        return False
    if min_conf > 0.0 and min(float(r.conf or 0.0) for r in readings) < min_conf:
        return False
    return True


def audit_word_verification(word: OCRWord, **_: object) -> tuple[bool, str | None]:
    """Directive A: OCR tokens are NEVER certified (`verified=False` always); return `(False, review_reason)`."""
    if word.source != "OCR":
        return False, None
    prior_reason = word.doubt_reason
    conf_glyph = has_mixed_glyph_confusable(word.text)
    amb_curr = has_ambiguous_currency(word.text, word.critical)
    ones_doubt = "confusable_11_I1_vertical_bars" if _PURE_ONES_RE.match(word.text.strip(".,;:()[]{}")) else None

    if len(word.readings) >= 2:
        norm_texts: list[str] = []
        for r in word.readings:
            t = normalize_for_agreement(r.text)
            if t not in norm_texts:
                norm_texts.append(t)
        if "" in norm_texts or len(norm_texts) > 1:
            extra = f";{prior_reason}" if prior_reason else ""
            return False, f"ocr_needs_review readings_disagree({'|'.join(norm_texts[:3])}){extra}"

    if amb_curr:
        return False, amb_curr
    if conf_glyph:
        return False, conf_glyph
    if ones_doubt:
        return False, ones_doubt
    if prior_reason:
        return False, prior_reason if prior_reason.startswith("ocr_needs_review") else f"ocr_needs_review {prior_reason}"
    if len(word.readings) < 2 or len({r.config for r in word.readings if r.config}) < 2:
        return False, "ocr_needs_review single_reading"
    has_lossless = any(
        "surface=lossless" in (r.config or "") and "bin=" not in (r.config or "") and "strip_rules" not in (r.config or "")
        for r in word.readings
    )
    if word.critical is not None and not has_lossless:
        return False, "missing_lossless_surface_reading"
    return False, "ocr_needs_review readings_agree"


def _crop_word_match_score(target_word: OCRWord, cw: OCRWord) -> float:
    tx0, ty0, tx1, ty1 = target_word.bbox
    tw, th = max(1.0, tx1 - tx0), max(1.0, ty1 - ty0)
    cx0, cy0, cx1, cy1 = cw.bbox
    c_mid_x, c_mid_y = 0.5 * (cx0 + cx1), 0.5 * (cy0 + cy1)
    h_ov = horizontal_overlap_ratio(target_word.bbox, cw.bbox)
    v_ov = vertical_overlap_ratio(target_word.bbox, cw.bbox)
    iou = bbox_iou(target_word.bbox, cw.bbox)
    center_in = (
        (tx0 - 1.2) <= c_mid_x <= (tx1 + 1.2)
        and (ty0 - 1.5) <= c_mid_y <= (ty1 + 1.5)
        and max(1.0, cx1 - cx0) <= 2.2 * tw
        and max(1.0, cy1 - cy0) <= 2.2 * th
    )
    if not (iou >= 0.30 or (h_ov >= 0.45 and v_ov >= 0.45) or center_in):
        return 0.0
    return 1.0 + iou + 0.5 * min(h_ov, v_ov) - 0.01 * (abs(c_mid_x - 0.5 * (tx0 + tx1)) / tw)


def assign_crop_words(universe: list[OCRWord], candidate_words: list[OCRWord]) -> tuple[dict[int, list[OCRWord]], list[OCRWord]]:
    assigned: dict[int, list[OCRWord]] = {}
    unassigned: list[OCRWord] = []
    for cw in candidate_words:
        best_word = max(universe, key=lambda uw: _crop_word_match_score(uw, cw), default=None)
        if best_word is None or _crop_word_match_score(best_word, cw) <= 0.0:
            unassigned.append(cw)
        else:
            assigned.setdefault(id(best_word), []).append(cw)
    return assigned, unassigned


def _reading_from_assigned(matched: list[OCRWord], config_tag: str) -> OCRReading | None:
    if not matched:
        return None
    if len(matched) == 1:
        return OCRReading(text=matched[0].text, conf=matched[0].conf, config=config_tag)
    parts = [matched[0].text]
    for prev_w, cur_w in zip(matched, matched[1:]):
        gap = max(cur_w.bbox[0] - prev_w.bbox[2], prev_w.bbox[0] - cur_w.bbox[2])
        sep = "" if (gap <= 2.2 or cur_w.text in _ATTACHED_PUNCT or prev_w.text in _LEADING_PUNCT) else " "
        parts.append(sep + cur_w.text)
    confs = [float(w.conf) for w in matched if w.conf is not None]
    return OCRReading(text="".join(parts), conf=min(confs) if confs else 0.0, config=config_tag)


@dataclass(slots=True)
class _CropJob:
    crop_img: np.ndarray
    crop_transform: CropTransform
    psm: int
    dpi: int
    lang: str
    config_tag: str
    target_words: list[OCRWord]
    universe_words: list[OCRWord]
    cell_bbox: tuple[float, float, float, float] | None = None


def _flag_text_missing_from_output(job: _CropJob, unassigned: list[OCRWord]) -> list[str]:
    warns: list[str] = []
    if not unassigned or not job.target_words:
        return warns
    non_targets = [uw for uw in job.universe_words if all(uw is not tw for tw in job.target_words)]
    for cw in unassigned:
        raw_t = cw.text.strip()
        if not raw_t:
            continue
        if not any(ch.isalnum() or ch in "$€£¥₫%‰+-−–().,/\\" for ch in raw_t) and (cw.conf or 0.0) < 25.0:
            continue
        c_area = max(1e-6, bbox_area(cw.bbox))
        if job.cell_bbox is not None:
            if bbox_intersection_area(cw.bbox, job.cell_bbox) / c_area < 0.25:
                continue
        else:
            if not any(vertical_overlap_ratio(cw.bbox, uw.bbox) >= 0.25 for uw in job.universe_words):
                continue
            if non_targets and not any(bbox_intersection_area(cw.bbox, tw.bbox) > 0.0 for tw in job.target_words):
                if sum(bbox_intersection_area(cw.bbox, nw.bbox) for nw in non_targets) / c_area >= 0.80:
                    continue
        cx, cy = 0.5 * (cw.bbox[0] + cw.bbox[2]), 0.5 * (cw.bbox[1] + cw.bbox[3])
        nearest = min(job.target_words, key=lambda tw: math.hypot(0.5 * (tw.bbox[0] + tw.bbox[2]) - cx, 0.5 * (tw.bbox[1] + tw.bbox[3]) - cy))
        nearest.doubt_reason = f"ocr_needs_review adjacent_text_missing_from_output({raw_t})"
        x0, top, x1, bottom = cw.bbox
        warns.append(f"OCR_UNVERIFIED bbox=[{x0:.2f},{top:.2f},{x1:.2f},{bottom:.2f}] text_seen_by_verification_missing_from_output")
    return warns


def _prepare_crop_from_prep(
    prep_img: np.ndarray,
    transform: PageTransform,
    pdf_bbox: list[float] | tuple[float, float, float, float] | None,
    *,
    line_words: list[OCRWord] | None = None,
    pad_src_px: int,
    border_px: int,
    min_height_px: int,
    max_crop_pixels: int,
    strip_rules: bool,
    binarize_mode: str = "none",
) -> tuple[np.ndarray, CropTransform, float] | None:
    ih, iw = prep_img.shape[:2]
    eff_src_pad = max(0, int(pad_src_px))
    if line_words:
        pts = [
            transform.pdf_point_to_prep(px, py)
            for w in line_words
            for px, py in ((w.bbox[0], w.bbox[1]), (w.bbox[2], w.bbox[1]), (w.bbox[2], w.bbox[3]), (w.bbox[0], w.bbox[3]))
        ]
        cx0 = max(0, int(math.floor(min(p[0] for p in pts))) - eff_src_pad)
        cy0 = max(0, int(math.floor(min(p[1] for p in pts))) - eff_src_pad)
        cx1 = min(iw, int(math.ceil(max(p[0] for p in pts))) + eff_src_pad)
        cy1 = min(ih, int(math.ceil(max(p[1] for p in pts))) + eff_src_pad)
    elif pdf_bbox is not None:
        cx0, cy0, cx1, cy1 = transform.pdf_bbox_to_prep_px(pdf_bbox, iw, ih, pad_px=eff_src_pad)
    else:
        return None
    if cx1 - cx0 < 3 or cy1 - cy0 < 3:
        return None

    sub = strip_crop_border_rules(prep_img[cy0:cy1, cx0:cx1].copy()) if strip_rules else prep_img[cy0:cy1, cx0:cx1].copy()
    sh, sw = sub.shape[:2]
    desired_scale = min(2.8, float(min_height_px) / float(max(1, sh))) if sh < min_height_px else 1.0
    nw, nh, eff_border = compute_capped_crop_geometry(sw, sh, desired_scale, border_px, max_crop_pixels)
    if (nw, nh) != (sw, sh):
        sub = cv2.resize(sub, (nw, nh), interpolation=cv2.INTER_AREA if (nw < sw or nh < sh) else cv2.INTER_CUBIC)
        sx, sy = nw / float(sw), nh / float(sh)
    else:
        sx, sy = 1.0, 1.0
    if binarize_mode == "otsu_2x":
        _, sub = cv2.threshold(sub, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    ct = CropTransform(parent=transform, crop_x0_px=float(cx0), crop_y0_px=float(cy0), scale_x=sx, scale_y=sy, pad_left_px=eff_border, pad_top_px=eff_border)
    return pad_white_border(sub, pad_px=eff_border), ct, sx


def _choose_single_lang_for_word(word: OCRWord, avail_langs: frozenset[str]) -> str:
    has_non_ascii = any(ord(ch) > 127 for ch in word.text)
    cleaned_num = word.text.strip(".,;:()[]{}")
    low_clean = cleaned_num.casefold()
    if low_clean in ("vnd", "vnđ", "vnð", "dong", "đồng", "đ", "d"):
        return "vie" if (not avail_langs or "vie" in avail_langs) else "eng"
    has_vi_num = not word.text.strip().startswith(("$", "USD", "usd", "€")) and (
        ("," in cleaned_num and "." not in cleaned_num and bool(re.search(r",\d{1,2}(?:[%‰]|$)", cleaned_num)))
        or bool(re.search(r"\.\d{3}(?:\.\d{3})+(?:,\d+)?[%‰]?$", cleaned_num))
    )
    if has_vi_num and (not avail_langs or "vie" in avail_langs):
        return "vie"
    if not has_non_ascii and word.critical in ("number", "date", "percent", "money"):
        return "eng" if (not avail_langs or "eng" in avail_langs) else "vie"
    if has_non_ascii or word.critical == "negation":
        if low_clean in ("not", "never", "neither", "nor", "none", "without", "unless", "void", "no"):
            return "eng" if (not avail_langs or "eng" in avail_langs) else "vie"
        return "vie" if (not avail_langs or "vie" in avail_langs) else "eng"
    return "eng" if (not avail_langs or "eng" in avail_langs) else "vie"


def build_verification_surfaces(
    raw_gray_hi: np.ndarray,
    pdf_width: float,
    pdf_height: float,
    primary_plan: PreprocessPlan,
    hi_dpi: int,
) -> tuple[np.ndarray, np.ndarray, PageTransform, str]:
    alt_contrast = "clahe_stretch" if primary_plan.contrast_mode == "bg_divide" else "bg_divide"
    alt_recipe = f"{alt_contrast}+sharpen,surface=lossless"
    alt_plan = PreprocessPlan(
        dpi=hi_dpi, recipe=alt_recipe, deskew_deg=primary_plan.deskew_deg, orient_deg=primary_plan.orient_deg,
        denoise_mode="none", contrast_mode=alt_contrast, threshold_mode="none", sharpen=True, psm=7,
        lang=primary_plan.lang, stabilize_blobs=False,
    )
    raw_plan = PreprocessPlan(
        dpi=hi_dpi, recipe="raw", deskew_deg=primary_plan.deskew_deg, orient_deg=primary_plan.orient_deg,
        denoise_mode="none", contrast_mode="none", threshold_mode="none", sharpen=False, psm=7,
        lang=primary_plan.lang, stabilize_blobs=False,
    )
    base_tf = PageTransform(pdf_width=pdf_width, pdf_height=pdf_height, raw_width_px=raw_gray_hi.shape[1], raw_height_px=raw_gray_hi.shape[0], orient_deg=alt_plan.orient_deg)
    hi_prep, hi_tf = apply_preprocess(raw_gray_hi, alt_plan, base_tf)
    raw_oriented, _ = apply_preprocess(raw_gray_hi, raw_plan, base_tf)
    return hi_prep, raw_oriented, hi_tf, alt_recipe


def _cell_psm(words: list[OCRWord]) -> int:
    y_span = max(w.bbox[3] for w in words) - min(w.bbox[1] for w in words)
    med_h = float(np.median([max(1.0, w.bbox[3] - w.bbox[1]) for w in words]))
    return 6 if y_span > 1.85 * med_h else 7


def verify_page_words(
    lines: list[OCRLine],
    *,
    raw_gray_hi: np.ndarray,
    hi_dpi: int,
    pdf_width: float,
    pdf_height: float,
    primary_plan: PreprocessPlan,
    limits: OCRLimits,
    deadline: DeadlineTracker,
    binary: str = "tesseract",
) -> list[str]:
    extra_warnings: list[str] = []
    target_lines = [(ln, [w for w in ln.words if w.source == "OCR" and (w.critical is not None or w.in_table_cell)]) for ln in lines]
    target_lines = [(ln, tgts) for ln, tgts in target_lines if tgts]
    if not target_lines:
        return extra_warnings

    def _abort_timeout() -> list[str]:
        for _, targets in target_lines:
            for w in targets:
                w.verified = False
                w.doubt_reason = w.doubt_reason or "ocr_needs_review verification_deadline_exceeded"
        extra_warnings.append("VERIFICATION_TIMEOUT_DEGRADED")
        return extra_warnings

    try:
        deadline.check("verify_setup")
    except OCRTimeoutError:
        return _abort_timeout()

    hi_prep, raw_oriented_hi, hi_tf, alt_recipe = build_verification_surfaces(raw_gray_hi, pdf_width, pdf_height, primary_plan, hi_dpi)
    try:
        lang_probe_to = limits.call_timeout(deadline)
        avail_langs = get_available_languages(binary, timeout_s=lang_probe_to)
        deadline.check("verify_lang_probe")
    except OCRTimeoutError:
        return _abort_timeout()

    calls_used = 0
    budget_exhausted = False
    timed_out_any = False
    pad_line_px = max(4, int(round(5.0 * (hi_dpi / 300.0))))
    lossy_alt = alt_recipe.replace(",surface=lossless", "")
    all_page_words = [w for ln in lines for w in ln.words]

    def _add_job(
        jobs: list[_CropJob],
        surf: np.ndarray,
        *,
        cell_bbox: tuple[float, float, float, float] | None,
        line_words: list[OCRWord] | None,
        target_words: list[OCRWord],
        universe_words: list[OCRWord],
        pad_src: int,
        min_h: int,
        strip_rules: bool,
        bin_mode: str,
        psm: int,
        lang_use: str,
        cfg_fmt: str,
        mark_budget_on_targets: bool = False,
    ) -> bool:
        nonlocal calls_used, budget_exhausted
        if calls_used >= limits.max_verify_calls_per_page:
            budget_exhausted = True
            if mark_budget_on_targets:
                for tw in target_words:
                    if len(tw.readings) < 2:
                        tw.doubt_reason = tw.doubt_reason or "ocr_needs_review verification_budget_reached"
            return False
        prep = _prepare_crop_from_prep(
            surf, hi_tf, list(cell_bbox) if cell_bbox is not None else None,
            line_words=line_words, pad_src_px=pad_src, border_px=16, min_height_px=min_h,
            max_crop_pixels=limits.max_crop_pixels, strip_rules=strip_rules, binarize_mode=bin_mode,
        )
        if prep is None:
            return True
        crop_img, ct, scale_used = prep
        eff_dpi = int(round(hi_dpi * scale_used))
        jobs.append(_CropJob(crop_img, ct, psm, eff_dpi, lang_use, cfg_fmt.format(dpi=eff_dpi), target_words, universe_words, cell_bbox))
        calls_used += 1
        return True

    def _run_and_absorb(jobs: list[_CropJob]) -> None:
        nonlocal timed_out_any
        if not jobs:
            return

        def _one(j: _CropJob) -> tuple[_CropJob, list[TSVWord] | None, str | None]:
            try:
                rem = limits.call_timeout(deadline, 4.5)
                return j, run_tesseract_tsv(j.crop_img, lang=j.lang, psm=j.psm, dpi=j.dpi, timeout_s=rem, binary=binary), None
            except OCRTimeoutError:
                return j, None, "verification_timeout"
            except Exception as exc:
                return j, None, f"verification_error:{type(exc).__name__}"

        max_w = max(1, min(limits.max_workers, len(jobs)))
        if max_w == 1:
            outputs = [_one(j) for j in jobs]
        else:
            with ThreadPoolExecutor(max_workers=max_w) as pool:
                outputs = [f.result() for f in (pool.submit(_one, j) for j in jobs)]

        for job, tsv, err in outputs:
            if err is not None:
                timed_out_any = True
                for tw in job.target_words:
                    tw.doubt_reason = tw.doubt_reason or f"ocr_needs_review {err}"
                continue
            if not tsv:
                continue
            crop_lines = tsv_words_to_ocr_lines(tsv, job.crop_transform, job.config_tag, pdf_width=pdf_width, pdf_height=pdf_height, merge_horizontal_segments=True)
            assigned, unassigned = assign_crop_words(all_page_words, [cw for cl in crop_lines for cw in cl.words])
            for tw in job.target_words:
                reading = _reading_from_assigned(assigned.get(id(tw), []), job.config_tag)
                if reading is not None:
                    tw.readings.append(reading)
            extra_warnings.extend(_flag_text_missing_from_output(job, unassigned))

    cell_groups: dict[tuple[float, float, float, float], list[OCRWord]] = {}
    line_groups: list[tuple[OCRLine, list[OCRWord]]] = []
    for ln, targets in target_lines:
        non_cell = [w for w in targets if w.table_cell_bbox is None]
        for w in targets:
            if w.table_cell_bbox is not None:
                cell_groups.setdefault(w.table_cell_bbox, []).append(w)
        if non_cell:
            line_groups.append((ln, non_cell))

    pass2_jobs: list[_CropJob] = []
    for cb, c_words in cell_groups.items():
        psm = _cell_psm(c_words)
        if not _add_job(pass2_jobs, hi_prep, cell_bbox=cb, line_words=None, target_words=c_words, universe_words=c_words, pad_src=2, min_h=84, strip_rules=True, bin_mode="otsu_2x", psm=psm, lang_use=primary_plan.lang, cfg_fmt=f"dpi={{dpi}},prep={lossy_alt}+strip_rules,bin=otsu_2x,psm={psm},lang={primary_plan.lang}"):
            break
    for ln, l_words in line_groups:
        any_tbl = any(w.in_table_cell for w in l_words)
        rtag = "+strip_rules" if any_tbl else ""
        if not _add_job(pass2_jobs, hi_prep, cell_bbox=None, line_words=ln.words, target_words=l_words, universe_words=list(ln.words), pad_src=pad_line_px, min_h=88, strip_rules=any_tbl, bin_mode="otsu_2x", psm=7, lang_use=primary_plan.lang, cfg_fmt=f"dpi={{dpi}},prep={lossy_alt}{rtag},bin=otsu_2x,psm=7,lang={primary_plan.lang}"):
            break
    _run_and_absorb(pass2_jobs)

    pass3_surface = normalize_background_illumination(raw_oriented_hi, dpi=hi_dpi)
    p3_cells: dict[tuple[tuple[float, float, float, float], str], list[OCRWord]] = {}
    p3_lines: list[tuple[OCRLine, str, list[OCRWord]]] = []
    for ln, l_targets in target_lines:
        by_lang: dict[str, list[OCRWord]] = {}
        for tw in (w for w in l_targets if w.critical is not None or len(w.readings) < 2):
            sl = _choose_single_lang_for_word(tw, avail_langs)
            if tw.table_cell_bbox is not None:
                p3_cells.setdefault((tw.table_cell_bbox, sl), []).append(tw)
            else:
                by_lang.setdefault(sl, []).append(tw)
        for sl, lw_list in by_lang.items():
            p3_lines.append((ln, sl, lw_list))

    pass3_jobs: list[_CropJob] = []
    for (cb, sl), c_words in p3_cells.items():
        psm = _cell_psm(c_words)
        all_cw = [w for ln_c in lines for w in ln_c.words if w.table_cell_bbox == cb] or c_words
        _add_job(pass3_jobs, pass3_surface, cell_bbox=cb, line_words=None, target_words=c_words, universe_words=all_cw, pad_src=2, min_h=68, strip_rules=False, bin_mode="none", psm=psm, lang_use=sl, cfg_fmt=f"dpi={{dpi}},prep=raw_bg_norm,surface=lossless,psm={psm},lang={sl}", mark_budget_on_targets=True)
    for ln, sl, lang_words in p3_lines:
        _add_job(pass3_jobs, pass3_surface, cell_bbox=None, line_words=ln.words, target_words=lang_words, universe_words=list(ln.words), pad_src=pad_line_px, min_h=68, strip_rules=False, bin_mode="none", psm=7, lang_use=sl, cfg_fmt=f"dpi={{dpi}},prep=raw_bg_norm,surface=lossless,psm=7,lang={sl}", mark_budget_on_targets=True)
    _run_and_absorb(pass3_jobs)
    try:
        deadline.check("verify_complete")
    except OCRTimeoutError:
        timed_out_any = True
        for _, targets in target_lines:
            for tw in targets:
                if len(tw.readings) < 2:
                    tw.doubt_reason = tw.doubt_reason or "ocr_needs_review verification_deadline_exceeded"

    for _, targets in target_lines:
        for w in targets:
            _, reason = audit_word_verification(w)
            w.verified = False
            w.doubt_reason = (f"ocr_needs_review {reason}" if (reason and not reason.startswith("ocr_needs_review")) else (reason or "ocr_needs_review single_reading"))

    if budget_exhausted:
        extra_warnings.append("VERIFICATION_BUDGET_REACHED")
    if timed_out_any:
        extra_warnings.append("VERIFICATION_PASS_DEGRADED")
    return extra_warnings
