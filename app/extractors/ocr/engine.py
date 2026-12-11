"""Adaptive OCR engine with 90/180/270 orientation handling, crop pixel-cap enforcement, complete region coverage, and unverified OCR attribution."""

from __future__ import annotations

import re
import cv2
import numpy as np

from app.extractors.ocr.critical import classify_line_words
from app.extractors.ocr.geometry import (
    CropTransform,
    PageTransform,
    bbox_area,
    bbox_intersection_area,
    bbox_iou,
    clamp_bbox,
    rotate_image_cw,
    union_bboxes,
    vertical_overlap_ratio,
)
from app.extractors.ocr.limits import (
    DeadlineTracker,
    OCRInvalidPDFError,
    OCRLimits,
    OCRRenderError,
    OCRTimeoutError,
)
from app.extractors.ocr.models import OCRLine, OCRPageResult, OCRWord, PreprocessPlan
from app.extractors.ocr.preprocess import (
    apply_hard_binarization,
    apply_preprocess,
    choose_preprocess_plan,
    compute_capped_crop_geometry,
    pad_white_border,
)
from app.extractors.ocr.quality import assess_quality, estimate_skew_angle
from app.extractors.ocr.render import RenderedPage, render_pdfium_page_gray
from app.extractors.ocr.tables import detect_ruled_tables, mark_table_words, strip_crop_border_rules, strip_tables_on_page
from app.extractors.ocr.tesseract import TSVWord, run_tesseract_osd_orientation, run_tesseract_tsv, tsv_words_to_ocr_lines
from app.extractors.ocr.verify import verify_page_words


def _mask_digital_words_on_gray(gray: np.ndarray, digital_words: list[OCRWord], pdf_width: float, pdf_height: float, pad_pt: float = 1.0) -> np.ndarray:
    if not digital_words:
        return gray
    out = gray.copy()
    h_px, w_px = out.shape[:2]
    sx, sy = w_px / max(1e-6, pdf_width), h_px / max(1e-6, pdf_height)
    bg_fill = int(np.bincount(gray[::4, ::4].ravel()).argmax()) if gray.size else 255
    for dw in digital_words:
        out[max(0, int((dw.bbox[1] - pad_pt) * sy)) : min(h_px, int(np.ceil((dw.bbox[3] + pad_pt) * sy))), max(0, int((dw.bbox[0] - pad_pt) * sx)) : min(w_px, int(np.ceil((dw.bbox[2] + pad_pt) * sx)))] = bg_fill
    return out


def _stretch_faint_crop(crop_gray: np.ndarray) -> np.ndarray:
    if crop_gray.size == 0:
        return crop_gray
    lo, hi = float(crop_gray.min()), float(np.percentile(crop_gray, 95))
    if hi > lo + 1.0 and (lo > 30.0 or (hi - lo) < 120.0):
        return np.clip((crop_gray.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0.0, 255.0).astype(np.uint8)
    return crop_gray


def _resize_and_pad_capped(sub: np.ndarray, *, min_height_px: int, max_scale: float, border_px: int, max_crop_pixels: int) -> tuple[np.ndarray, float, float, int]:
    sh, sw = sub.shape[:2]
    desired = min(max_scale, float(min_height_px) / float(max(1, sh))) if sh < min_height_px else 1.0
    nw, nh, eff_pad = compute_capped_crop_geometry(sw, sh, desired_scale=desired, border_px=border_px, max_crop_pixels=max_crop_pixels)
    if (nw, nh) != (sw, sh):
        resized = cv2.resize(sub, (nw, nh), interpolation=cv2.INTER_AREA if (nw < sw or nh < sh) else cv2.INTER_CUBIC)
        sx, sy = nw / float(sw), nh / float(sh)
    else:
        resized, sx, sy = sub, 1.0, 1.0
    return pad_white_border(resized, pad_px=eff_pad), sx, sy, eff_pad


def _dedupe_warnings(warnings: list[str]) -> list[str]:
    seen: set[str] = set()
    return [w for w in warnings if w and not (w in seen or seen.add(w))]


def _tsv_quality_score(words: list[TSVWord]) -> float:
    total = 0.0
    for w in words:
        if w.conf >= 58.0:
            alnum_n = sum(1 for ch in w.text if ch.isalnum())
            if alnum_n:
                total += (0.30 if alnum_n == 1 else float(alnum_n)) * ((w.conf / 100.0) ** 2) * 100.0
    return total


def _build_attributed_page_warnings(
    lines: list[OCRLine],
    base_warnings: list[str],
    unrecognized_ink_bboxes: list[list[float]],
    *,
    width_pt: float,
    height_pt: float,
    had_page_ink: bool,
    include_page_unverified: bool = True,
) -> list[str]:
    warnings = list(base_warnings)
    if include_page_unverified and "OCR_CONTENT_UNVERIFIED" not in warnings:
        warnings.append("OCR_CONTENT_UNVERIFIED")

    all_words = [w for ln in lines for w in ln.words]
    ocr_words = [w for w in all_words if w.source == "OCR"]
    if not any(w.text.strip() for w in all_words):
        warnings.append("EMPTY_RESULT")
        if had_page_ink and not unrecognized_ink_bboxes:
            warnings.append(f"OCR_UNVERIFIED bbox=[0.00,0.00,{width_pt:.2f},{height_pt:.2f}] page_ink_without_recognized_text")

    confs = [float(w.conf) for w in ocr_words if w.conf is not None]
    if confs and (sum(confs) / len(confs) < 75.0 or sum(1 for c in confs if c < 60.0) / len(confs) >= 0.20 or min(confs) < 40.0):
        warnings.append("LOW_CONFIDENCE")

    for line_idx, ln in enumerate(lines, start=1):
        for word_idx, w in enumerate(ln.words, start=1):
            w.verified = False
            if w.source != "OCR":
                # A kept text-layer word that conflicted with an overlapping OCR reading of the raster (MIXED page
                # dedup kept the digital token) must stay visible: the text layer may hide a different raster value.
                if w.doubt_reason and w.doubt_reason.startswith("overlapping_conflicting_candidates"):
                    warnings.append(f"OCR_UNVERIFIED line={line_idx} word={word_idx} text_layer_disagrees_with_raster {w.doubt_reason}")
                continue
            if w.critical is not None:
                warnings.append(f"OCR_UNVERIFIED line={line_idx} word={word_idx} {w.doubt_reason or 'ocr_needs_review single_reading'}")
            elif w.in_table_cell:
                warnings.append(f"OCR_UNVERIFIED line={line_idx} word={word_idx} table_cell:{w.doubt_reason or 'ocr_needs_review single_reading'}")
            elif w.doubt_reason is not None:
                warnings.append(f"OCR_UNVERIFIED line={line_idx} word={word_idx} {w.doubt_reason}")
            elif w.conf is not None and w.conf < 60.0:
                warnings.append(f"OCR_UNVERIFIED line={line_idx} word={word_idx} low_confidence={w.conf:.1f}")

    for ib in unrecognized_ink_bboxes:
        x0, top, x1, bot = (float(v) for v in ib[:4])
        warnings.append(f"OCR_UNVERIFIED bbox=[{x0:.2f},{top:.2f},{x1:.2f},{bot:.2f}] ink_without_recognized_text")
    return _dedupe_warnings(warnings)


_ORIENT_TAG_RE = re.compile(r"(?:^|,)orient=(\d+)(?:,|$)")


def _recognition_pass(word: OCRWord) -> str | None:
    return (word.readings[0].config or None) if word.readings else None


def _word_orient_deg(word: OCRWord) -> int:
    if word.source != "OCR":
        return 0
    m = _ORIENT_TAG_RE.search(_recognition_pass(word) or "")
    return (int(m.group(1)) % 360) if m else 0


def deduplicate_lines_and_words(
    lines: list[OCRLine],
    prep_tf: PageTransform | None,
    width_pt: float,
    height_pt: float,
    *,
    allow_colinear_merge: bool = True,
) -> list[OCRLine]:
    if not lines:
        return []
    flat_words = [(li, wi, w) for li, ln in enumerate(lines) for wi, w in enumerate(ln.words) if w.text and w.text.strip()]
    if not flat_words:
        return []

    kept_words: list[tuple[int, int, OCRWord]] = []
    for li, wi, cand in flat_words:
        merged = False
        cand_area = max(1e-6, bbox_area(cand.bbox))
        cand_pass = _recognition_pass(cand)
        norm_cand = " ".join(cand.text.strip().split())

        for k_idx, (kli, kwi, existing) in enumerate(kept_words):
            iou = bbox_iou(existing.bbox, cand.bbox)
            containment = bbox_intersection_area(existing.bbox, cand.bbox) / min(max(1e-6, bbox_area(existing.bbox)), cand_area)
            if not (iou >= 0.30 or (containment >= 0.68 and vertical_overlap_ratio(existing.bbox, cand.bbox) >= 0.55)):
                continue
            norm_ex = " ".join(existing.text.strip().split())
            same_pass = cand_pass is not None and cand_pass == _recognition_pass(existing) and "prep=rescue_crop" not in cand_pass and "prep=table_cell_rescue" not in cand_pass
            if same_pass and norm_cand != norm_ex:
                existing.verified = cand.verified = False
                existing.doubt_reason = existing.doubt_reason or f"overlapping_same_pass_tokens({norm_ex}|{norm_cand})"
                cand.doubt_reason = cand.doubt_reason or f"overlapping_same_pass_tokens({norm_ex}|{norm_cand})"
                continue

            cand_better = (
                (cand.source == "PDF_TEXT" and existing.source != "PDF_TEXT")
                or (cand.source == existing.source == "OCR" and existing.doubt_reason == "rescued_sparse_ink_region" and cand.doubt_reason != "rescued_sparse_ink_region")
                or (cand.source == existing.source == "OCR" and (cand.conf or 0.0) > (existing.conf or 0.0) + 12.0 and len(cand.text) >= len(existing.text))
            )
            primary_w, secondary_w = (cand, existing) if cand_better else (existing, cand)
            seen_r = {(r.text, r.config) for r in primary_w.readings}
            for r in secondary_w.readings:
                if (r.text, r.config) not in seen_r:
                    primary_w.readings.append(r)
                    seen_r.add((r.text, r.config))

            primary_w.critical = primary_w.critical or secondary_w.critical
            primary_w.in_table_cell = primary_w.in_table_cell or secondary_w.in_table_cell
            primary_w.table_cell_bbox = primary_w.table_cell_bbox or secondary_w.table_cell_bbox
            primary_w.verified = False
            norm_a, norm_b = " ".join(primary_w.text.strip().split()), " ".join(secondary_w.text.strip().split())
            if norm_a != norm_b:
                primary_w.doubt_reason = f"overlapping_conflicting_candidates({norm_a}|{norm_b})"
            elif same_pass:
                primary_w.doubt_reason = primary_w.doubt_reason or "duplicate_same_pass_observation"
            elif secondary_w.doubt_reason and not primary_w.doubt_reason and secondary_w.doubt_reason != "rescued_sparse_ink_region":
                primary_w.doubt_reason = secondary_w.doubt_reason

            kept_words[k_idx] = (li, wi, primary_w) if cand_better else (kli, kwi, primary_w)
            merged = True
            break
        if not merged:
            kept_words.append((li, wi, cand))

    by_line: dict[int, list[tuple[int, OCRWord]]] = {}
    for li, wi, w in kept_words:
        by_line.setdefault(li, []).append((wi, w))

    rebuilt: list[OCRLine] = []
    for li in sorted(by_line.keys()):
        w_list = [item[1] for item in sorted(by_line[li], key=lambda it: it[0])]
        if w_list:
            rebuilt.append(OCRLine(text=" ".join(w.text for w in w_list), bbox=clamp_bbox(union_bboxes([w.bbox for w in w_list]), width_pt, height_pt), words=w_list))
    if not allow_colinear_merge:
        return rebuilt

    def _line_orient(ln: OCRLine) -> int:
        return (prep_tf.orient_deg % 360) if prep_tf is not None else (_word_orient_deg(ln.words[0]) if ln.words else 0)

    if prep_tf is not None:
        rebuilt.sort(key=lambda ln: (round(prep_tf.pdf_point_to_prep(ln.bbox[0], ln.bbox[1])[1] / 4.0) * 4.0, prep_tf.pdf_point_to_prep(ln.bbox[0], ln.bbox[1])[0]))
    else:
        orient_anchors: dict[int, float] = {}
        for ln in rebuilt:
            ori = _line_orient(ln)
            if ori != 0:
                orient_anchors[ori] = min(orient_anchors.get(ori, ln.bbox[1]), ln.bbox[1])

        def _mixed_order_key(ln: OCRLine) -> tuple[float, float, float]:
            ori = _line_orient(ln)
            if ori == 180:
                return (round(orient_anchors[180], 1), round(height_pt - ln.bbox[3], 1), -ln.bbox[2])
            if ori == 90:
                return (round(orient_anchors[90], 1), round(ln.bbox[0], 1), -ln.bbox[3])
            if ori == 270:
                return (round(orient_anchors[270], 1), round(width_pt - ln.bbox[2], 1), ln.bbox[1])
            return (round(ln.bbox[1], 1), 0.0, ln.bbox[0])

        rebuilt.sort(key=_mixed_order_key)

    def _reading_x(w: OCRWord) -> float:
        if prep_tf is not None and w.source == "OCR":
            return prep_tf.pdf_point_to_prep(0.5 * (w.bbox[0] + w.bbox[2]), 0.5 * (w.bbox[1] + w.bbox[3]))[0]
        mid_x = 0.5 * (w.bbox[0] + w.bbox[2])
        return -mid_x if _word_orient_deg(w) == 180 else mid_x

    merged_lines: list[OCRLine] = []
    for ln in rebuilt:
        if merged_lines:
            prev = merged_lines[-1]
            cur_or = _line_orient(ln)
            if _line_orient(prev) == cur_or and cur_or in (0, 180) and vertical_overlap_ratio(prev.bbox, ln.bbox) >= 0.60:
                if not any(bbox_iou(wa.bbox, wb.bbox) >= 0.20 for wa in prev.words for wb in ln.words):
                    comb = sorted(prev.words + ln.words, key=_reading_x)
                    merged_lines[-1] = OCRLine(text=" ".join(w.text for w in comb), bbox=clamp_bbox(union_bboxes([w.bbox for w in comb]), width_pt, height_pt), words=comb)
                    continue
        merged_lines.append(ln)
    return merged_lines


def _detect_and_rescue_unrecognized_ink(
    tess_gray: np.ndarray,
    prep_tf: PageTransform,
    lines: list[OCRLine],
    *,
    dpi: int,
    lang: str,
    width_pt: float,
    height_pt: float,
    limits: OCRLimits,
    deadline: DeadlineTracker,
    binary: str,
    warnings: list[str] | None = None,
) -> tuple[list[OCRLine], list[list[float]]]:
    h_px, w_px = tess_gray.shape[:2]
    if h_px < 32 or w_px < 32:
        return lines, []

    otsu_t, _ = cv2.threshold(tess_gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    p15, p90 = np.percentile(tess_gray[::4, ::4], [15, 90])
    dark_cut = min(205, max(110, int(p90) - 45)) if p15 >= 245.0 else min(172, int(otsu_t) - 8, max(85, int(p15) - 25))
    bw = ((tess_gray < dark_cut) * 255).astype(np.uint8)

    mx, my = max(3, int(0.015 * w_px)), max(3, int(0.015 * h_px))
    bw[:my, :] = bw[h_px - my :, :] = bw[:, :mx] = bw[:, w_px - mx :] = 0

    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(24, int(0.22 * w_px)), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, int(0.12 * h_px))))
    bw[cv2.bitwise_or(cv2.dilate(cv2.morphologyEx(bw, cv2.MORPH_OPEN, hk), np.ones((5, 5), np.uint8)), cv2.dilate(cv2.morphologyEx(bw, cv2.MORPH_OPEN, vk), np.ones((5, 5), np.uint8))) > 0] = 0

    scale_f = float(dpi) / 300.0
    pad_w = max(6, int(round(9.0 * scale_f)))
    masked_tess = tess_gray.copy()
    existing_word_boxes = [w.bbox for ln in lines for w in ln.words]
    for wb in existing_word_boxes:
        cx0, cy0, cx1, cy1 = prep_tf.pdf_bbox_to_prep_px(wb, w_px, h_px, pad_px=pad_w)
        bw[cy0:cy1, cx0:cx1] = 0
        mx0, my0, mx1, my1 = prep_tf.pdf_bbox_to_prep_px(wb, w_px, h_px, pad_px=max(2, pad_w // 2))
        masked_tess[my0:my1, mx0:mx1] = 255

    if int(np.count_nonzero(bw)) < max(35, int(round(60.0 * scale_f * scale_f))):
        return lines, []

    grouped = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (max(12, int(round(24.0 * scale_f))), max(4, int(round(7.0 * scale_f))))))
    n_cc, _, stats, _ = cv2.connectedComponentsWithStats(grouped, connectivity=8)
    min_ink_px = max(35, int(round(65.0 * scale_f * scale_f)))
    min_w_px, min_h_px = max(10, int(round(16.0 * scale_f))), max(7, int(round(11.0 * scale_f)))

    candidates: list[tuple[int, int, int, int, int]] = []
    for cid in range(1, n_cc):
        rx, ry, rw, rh = (int(stats[cid, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
        if rw < min_w_px or rh < min_h_px:
            continue
        ink_count = int(np.count_nonzero(bw[ry : ry + rh, rx : rx + rw]))
        fill_density = float(ink_count) / float(max(1, rw * rh))
        if ink_count >= min_ink_px and 0.035 <= fill_density <= 0.82 and not (existing_word_boxes and rh > int(0.35 * h_px) and rw > int(0.45 * w_px)):
            candidates.append((ink_count, rx, ry, rw, rh))

    if not candidates:
        return lines, []
    candidates.sort(key=lambda item: item[0], reverse=True)
    rescued_lines: list[OCRLine] = []
    unresolved_bboxes: list[list[float]] = []
    orient_suffix = f",orient={prep_tf.orient_deg % 360}" if (prep_tf.orient_deg % 360) else ""

    for idx, (_, rx, ry, rw, rh) in enumerate(candidates):
        rescued_ok = False
        if idx < 5:
            try:
                rem = limits.call_timeout(deadline, 2.0)
            except OCRTimeoutError:
                rem = 0.0
                if warnings is not None and "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
                    warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")
            if rem > 0.0:
                pad_c = max(4, int(round(6.0 * scale_f)))
                x0, y0, x1, y1 = max(0, rx - pad_c), max(0, ry - pad_c), min(w_px, rx + rw + pad_c), min(h_px, ry + rh + pad_c)
                sub = _stretch_faint_crop(strip_crop_border_rules(masked_tess[y0:y1, x0:x1].copy()))
                padded, sx_r, sy_r, border = _resize_and_pad_capped(sub, min_height_px=0, max_scale=1.0, border_px=16, max_crop_pixels=limits.max_crop_pixels)
                ct = CropTransform(parent=prep_tf, crop_x0_px=float(x0), crop_y0_px=float(y0), scale_x=sx_r, scale_y=sy_r, pad_left_px=border, pad_top_px=border)
                eff_r_dpi = max(70, int(round(dpi * sx_r)))
                try:
                    r_tsv = run_tesseract_tsv(padded, lang=lang, psm=6, dpi=eff_r_dpi, timeout_s=rem, binary=binary)
                except OCRTimeoutError:
                    if warnings is not None and "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
                        warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")
                    r_tsv = []
                except Exception:
                    r_tsv = []
                valid_r = [tw for tw in r_tsv if tw.conf >= 50.0 and any(c.isalnum() for c in tw.text)]
                if valid_r:
                    r_lines = tsv_words_to_ocr_lines(valid_r, ct, f"dpi={eff_r_dpi},prep=rescue_crop,psm=6,lang={lang}{orient_suffix}", pdf_width=width_pt, pdf_height=height_pt, merge_horizontal_segments=True)
                    for rl in r_lines:
                        classify_line_words(rl.words)
                        for rw_word in rl.words:
                            rw_word.verified = False
                            rw_word.doubt_reason = rw_word.doubt_reason or "rescued_sparse_ink_region"
                    rescued_lines.extend(r_lines)
                    rescued_ok = True
        if not rescued_ok:
            unresolved_bboxes.append(prep_tf.prep_bbox_to_pdf(float(rx), float(ry), float(rx + rw), float(ry + rh)))

    if rescued_lines:
        combined = list(lines) + rescued_lines
        combined.sort(key=lambda ln: (round(prep_tf.pdf_point_to_prep(ln.bbox[0], ln.bbox[1])[1] / 4.0) * 4.0, prep_tf.pdf_point_to_prep(ln.bbox[0], ln.bbox[1])[0]))
        return combined, unresolved_bboxes
    return lines, unresolved_bboxes


def _run_cheap_degraded_fallback(raw_gray: np.ndarray, *, raw_dpi: int, orient_deg: int, width_pt: float, height_pt: float, lang: str, timeout_s: float, binary: str) -> tuple[list[OCRLine], PageTransform, np.ndarray, int]:
    target_dpi = min(160, raw_dpi)
    scale = float(target_dpi) / float(max(72, raw_dpi))
    if scale < 0.92:
        small = cv2.resize(raw_gray, (max(32, int(round(raw_gray.shape[1] * scale))), max(32, int(round(raw_gray.shape[0] * scale)))), interpolation=cv2.INTER_AREA)
    else:
        small, target_dpi = raw_gray.copy(), raw_dpi
    base_tf = PageTransform(pdf_width=width_pt, pdf_height=height_pt, raw_width_px=small.shape[1], raw_height_px=small.shape[0], orient_deg=orient_deg % 360)
    work = rotate_image_cw(small, orient_deg) if (orient_deg % 360) != 0 else small
    work = apply_hard_binarization(cv2.medianBlur(_stretch_faint_crop(work), 3), window_px=25)
    cfg_tag = f"dpi={target_dpi},prep=degraded_fast_binary,psm=6,lang={lang}" + (f",orient={orient_deg}" if orient_deg else "")
    tsv = run_tesseract_tsv(work, lang=lang, psm=6, dpi=target_dpi, timeout_s=timeout_s, binary=binary)
    lines = tsv_words_to_ocr_lines(tsv, base_tf, cfg_tag, pdf_width=width_pt, pdf_height=height_pt, merge_horizontal_segments=True)
    for ln in lines:
        classify_line_words(ln.words)
        for w in ln.words:
            w.verified = False
            w.doubt_reason = w.doubt_reason or "degraded_fallback_single_pass"
    return lines, base_tf, work, target_dpi


def _record_timeout(warnings: list[str] | None) -> None:
    if warnings is not None and "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
        warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")


def _check_page_deadline(deadline: DeadlineTracker, warnings: list[str] | None) -> None:
    try:
        deadline.check("page_complete")
    except OCRTimeoutError:
        _record_timeout(warnings)


def _detect_best_orientation(raw_300: np.ndarray, dpi_300: int, is_sideways_suspect: bool, *, lang: str, deadline: DeadlineTracker, limits: OCRLimits, binary: str, warnings: list[str] | None = None) -> int:
    h, w = raw_300.shape[:2]
    scale_150 = min(1.0, 150.0 / float(max(72, dpi_300)))
    osd_gray = cv2.resize(raw_300, (max(32, int(round(w * scale_150))), max(32, int(round(h * scale_150)))), interpolation=cv2.INTER_AREA) if scale_150 < 0.9 else raw_300
    osd_dpi = int(round(dpi_300 * scale_150)) if scale_150 < 0.9 else dpi_300
    try:
        osd_to = limits.call_timeout(deadline, 2.5)
    except OCRTimeoutError:
        _record_timeout(warnings)
        return 0
    try:
        osd_rot, osd_conf = run_tesseract_osd_orientation(osd_gray, dpi=osd_dpi, timeout_s=osd_to, binary=binary)
    except OCRTimeoutError:
        _record_timeout(warnings)
        return 0
    try:
        deadline.check("osd_orientation")
    except OCRTimeoutError:
        _record_timeout(warnings)
        return 0

    cand_degs: list[int] = []
    if osd_rot in (90, 270) and osd_conf >= 0.35:
        cand_degs.extend([osd_rot, (osd_rot + 180) % 360])
    elif osd_rot == 180 and osd_conf >= 0.8:
        cand_degs.append(180)
    if is_sideways_suspect:
        for d in (90, 270):
            if d not in cand_degs:
                cand_degs.append(d)
    if not cand_degs:
        return 0

    best_deg, best_score, zero_score = 0, -1.0, 0.0
    prep_probe = cv2.medianBlur(osd_gray, 3) if np.std(osd_gray) > 5 else osd_gray
    for deg in [0] + [d for d in cand_degs if d != 0]:
        try:
            probe_to = limits.call_timeout(deadline, 2.5)
        except OCRTimeoutError:
            _record_timeout(warnings)
            break
        try:
            p_tsv = run_tesseract_tsv(rotate_image_cw(prep_probe, deg) if deg != 0 else prep_probe, lang=lang, psm=6, dpi=osd_dpi, timeout_s=probe_to, binary=binary)
        except OCRTimeoutError:
            _record_timeout(warnings)
            break
        except Exception:
            continue
        sc = _tsv_quality_score(p_tsv)
        if deg == 0:
            zero_score = best_score = sc
        elif sc > max(best_score * 1.20, zero_score + 35.0):
            best_score, best_deg = sc, deg
    return best_deg


def _run_adaptive_recognition(pdf_doc, page_index: int, *, width_pt: float, height_pt: float, mask_words: list[OCRWord] | None, limits: OCRLimits, deadline: DeadlineTracker, lang: str, binary: str) -> tuple[list[OCRLine], list[str], list[list[float]], bool]:
    warnings: list[str] = []
    try:
        rendered_300 = render_pdfium_page_gray(pdf_doc, page_index, target_dpi=300, max_pixels=limits.max_page_pixels, expected_width_pt=width_pt, expected_height_pt=height_pt, timeout_s=deadline.remaining())
    except OCRTimeoutError:
        return [], ["OCR_PAGE_TIMEOUT_DEGRADED"], [[0.0, 0.0, width_pt, height_pt]], True
    except (OCRRenderError, OCRInvalidPDFError):
        return [], ["OCR_RENDER_FAILED_DEGRADED"], [[0.0, 0.0, width_pt, height_pt]], True
    if rendered_300.dpi_clamped:
        warnings.append("DPI_CLAMPED_BY_PIXEL_CAP")

    raw_300 = _mask_digital_words_on_gray(rendered_300.gray, mask_words, width_pt, height_pt) if mask_words else rendered_300.gray
    metrics = assess_quality(raw_300, dpi=rendered_300.effective_dpi)
    bg_mode = int(np.bincount(raw_300[::4, ::4].ravel()).argmax()) if raw_300.size else 255
    est_dark_pixels = max(int(round(metrics.ink_ratio * raw_300.size)), int(np.count_nonzero(np.abs(raw_300.astype(np.int16) - bg_mode) >= 2)))
    had_page_ink = est_dark_pixels >= 25
    if not had_page_ink:
        _check_page_deadline(deadline, warnings)
        return [], warnings, [], False

    orient_deg = _detect_best_orientation(raw_300, rendered_300.effective_dpi, metrics.is_sideways_suspect, lang=lang, deadline=deadline, limits=limits, binary=binary, warnings=warnings)
    if orient_deg != 0:
        metrics = assess_quality(rotate_image_cw(raw_300, orient_deg), dpi=rendered_300.effective_dpi)
    plan = choose_preprocess_plan(metrics, lang=lang)
    plan.orient_deg = orient_deg

    rendered_400: RenderedPage | None = None
    raw_primary = raw_300
    if plan.dpi > rendered_300.effective_dpi and not rendered_300.dpi_clamped:
        try:
            rem_check = deadline.remaining()
        except OCRTimeoutError:
            rem_check = 0.0
            _record_timeout(warnings)
        if rem_check >= 3.0:
            try:
                rendered_400 = render_pdfium_page_gray(pdf_doc, page_index, target_dpi=plan.dpi, max_pixels=limits.max_page_pixels, expected_width_pt=width_pt, expected_height_pt=height_pt, timeout_s=rem_check)
            except OCRTimeoutError:
                rendered_400 = None
                _record_timeout(warnings)
            except (OCRRenderError, OCRInvalidPDFError):
                rendered_400 = None
        if rendered_400 is not None and not (rendered_400.dpi_clamped and rendered_400.effective_dpi <= rendered_300.effective_dpi):
            if rendered_400.dpi_clamped:
                warnings.append("DPI_CLAMPED_BY_PIXEL_CAP")
            plan.dpi = rendered_400.effective_dpi
            raw_primary = _mask_digital_words_on_gray(rendered_400.gray, mask_words, width_pt, height_pt) if mask_words else rendered_400.gray
        else:
            plan.dpi, rendered_400 = rendered_300.effective_dpi, None
    else:
        plan.dpi = rendered_300.effective_dpi

    def _prep_and_strip(src: np.ndarray, pl: PreprocessPlan):
        btf = PageTransform(pdf_width=width_pt, pdf_height=height_pt, raw_width_px=src.shape[1], raw_height_px=src.shape[0])
        pg, ptf = apply_preprocess(src, pl, btf)
        gr = detect_ruled_tables(pg, ptf, dpi=pl.dpi)
        tg = strip_tables_on_page(pg, gr, ptf) if gr.table_bboxes_pdf else pg
        return pg, ptf, gr, tg

    prep_gray, prep_tf, grid, tess_gray = _prep_and_strip(raw_primary, plan)
    tsv_words: list[TSVWord] = []
    primary_degraded = False
    try:
        prim_timeout = min(limits.call_timeout(deadline, 6.5), max(0.001, 0.55 * deadline.remaining()))
        tsv_words = run_tesseract_tsv(tess_gray, lang=plan.lang, psm=plan.psm, dpi=plan.dpi, timeout_s=prim_timeout, binary=binary)
    except (OCRTimeoutError, RuntimeError, OSError) as exc:
        primary_degraded = True
        warnings.append(f"OCR_PASS_TIMEOUT_DEGRADED primary_{type(exc).__name__}")

    if primary_degraded:
        try:
            fb_lines, fb_tf, fb_gray, fb_dpi = _run_cheap_degraded_fallback(raw_300, raw_dpi=rendered_300.effective_dpi, orient_deg=orient_deg, width_pt=width_pt, height_pt=height_pt, lang=lang, timeout_s=limits.call_timeout(deadline, 4.5), binary=binary)
            fb_lines, fb_ink_boxes = _detect_and_rescue_unrecognized_ink(fb_gray, fb_tf, fb_lines, dpi=fb_dpi, lang=lang, width_pt=width_pt, height_pt=height_pt, limits=limits, deadline=deadline, binary=binary, warnings=warnings)
            _check_page_deadline(deadline, warnings)
            return fb_lines, warnings, fb_ink_boxes, had_page_ink
        except Exception:
            _record_timeout(warnings)
            return [], warnings, [[0.0, 0.0, width_pt, height_pt]], had_page_ink

    avg_alnum = (sum(sum(1 for c in w.text if c.isalnum()) for w in tsv_words) / float(len(tsv_words))) if tsv_words else 0.0
    mean_conf = (sum(w.conf for w in tsv_words) / len(tsv_words)) if tsv_words else 0.0
    if orient_deg == 0 and est_dark_pixels >= 250 and (not tsv_words or mean_conf < 58.0 or avg_alnum < 2.0):
        best_sc = _tsv_quality_score(tsv_words)
        for cand_deg in (90, 270, 180):
            try:
                rem_rot = limits.call_timeout(deadline, 3.5)
                if deadline.remaining() < 0.5:
                    if "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
                        warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")
                    break
            except OCRTimeoutError:
                if "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
                    warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")
                break
            rot_skew, _ = estimate_skew_angle(rotate_image_cw(raw_300, cand_deg))
            rot_plan = PreprocessPlan(dpi=rendered_300.effective_dpi, recipe=plan.recipe, deskew_deg=rot_skew, orient_deg=cand_deg, denoise_mode=plan.denoise_mode, contrast_mode=plan.contrast_mode, threshold_mode=plan.threshold_mode, sharpen=plan.sharpen, psm=plan.psm, lang=plan.lang)
            rot_prep, rot_tf, rot_grid, rot_tess = _prep_and_strip(raw_300, rot_plan)
            try:
                rot_tsv = run_tesseract_tsv(rot_tess, lang=rot_plan.lang, psm=rot_plan.psm, dpi=rot_plan.dpi, timeout_s=rem_rot, binary=binary)
            except OCRTimeoutError:
                if "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
                    warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")
                break
            except Exception:
                continue
            cand_sc = _tsv_quality_score(rot_tsv)
            if cand_sc > max(best_sc * 1.25, best_sc + 40.0):
                best_sc, plan, prep_gray, prep_tf, grid, tess_gray, tsv_words = cand_sc, rot_plan, rot_prep, rot_tf, rot_grid, rot_tess, rot_tsv

    if est_dark_pixels >= 80 and not tsv_words and plan.psm != 11:
        try:
            if deadline.remaining() >= 0.4:
                sp_rem = limits.call_timeout(deadline, 4.0)
            else:
                sp_rem = 0.0
                if "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
                    warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")
        except OCRTimeoutError:
            sp_rem = 0.0
            if "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
                warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")
        if sp_rem > 0.0:
            sparse_plan = PreprocessPlan(dpi=plan.dpi, recipe=plan.recipe, deskew_deg=plan.deskew_deg, orient_deg=plan.orient_deg, denoise_mode=plan.denoise_mode, contrast_mode="bg_divide", threshold_mode="none", sharpen=True, psm=11, lang=plan.lang)
            sp_prep, sp_tf, sp_grid, sp_tess = _prep_and_strip(raw_primary, sparse_plan)
            try:
                sp_tsv = run_tesseract_tsv(sp_tess, lang=sparse_plan.lang, psm=11, dpi=sparse_plan.dpi, timeout_s=sp_rem, binary=binary)
            except OCRTimeoutError:
                if "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
                    warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")
                sp_tsv = []
            except Exception:
                sp_tsv = []
            if sp_tsv:
                plan, prep_gray, prep_tf, grid, tess_gray, tsv_words = sparse_plan, sp_prep, sp_tf, sp_grid, sp_tess, sp_tsv

    lines = tsv_words_to_ocr_lines(tsv_words, prep_tf, plan.config_tag(), pdf_width=width_pt, pdf_height=height_pt, merge_horizontal_segments=not metrics.has_multi_column and plan.orient_deg in (0, 180))
    lines, unrecognized_ink_boxes = _detect_and_rescue_unrecognized_ink(prep_gray, prep_tf, lines, dpi=plan.dpi, lang=plan.lang, width_pt=width_pt, height_pt=height_pt, limits=limits, deadline=deadline, binary=binary, warnings=warnings)

    if grid.cell_bboxes_pdf:
        ih_t, iw_t = prep_gray.shape[:2]
        cell_rescues = 0
        min_cell_ink = max(8, int(round(10.0 * (plan.dpi / 300.0) ** 2)))
        pad_cell_mask = max(3, int(round(4.0 * (plan.dpi / 300.0))))
        for cb_pdf in grid.cell_bboxes_pdf:
            cx0, cy0, cx1, cy1 = prep_tf.pdf_bbox_to_prep_px(cb_pdf, iw_t, ih_t, pad_px=0)
            if cx1 - cx0 < 6 or cy1 - cy0 < 6:
                continue
            cell_sub = strip_crop_border_rules(prep_gray[cy0:cy1, cx0:cx1].copy())
            inner = cell_sub[2:-2, 2:-2] if (cell_sub.shape[0] > 6 and cell_sub.shape[1] > 6) else cell_sub
            if inner.size == 0 or int(inner.max()) == int(inner.min()):
                continue
            bg_c = int(np.percentile(inner, 92))

            def _uncovered_cell_ink(cur_lines: list[OCRLine]) -> int:
                unmasked = np.ones(cell_sub.shape, dtype=bool)
                if cell_sub.shape[0] > 6 and cell_sub.shape[1] > 6:
                    unmasked[:2, :] = unmasked[-2:, :] = unmasked[:, :2] = unmasked[:, -2:] = False
                for ln_c in cur_lines:
                    for w_c in ln_c.words:
                        if bbox_intersection_area(w_c.bbox, cb_pdf) > 0.0:
                            wx0, wy0, wx1, wy1 = prep_tf.pdf_bbox_to_prep_px(w_c.bbox, iw_t, ih_t, pad_px=pad_cell_mask)
                            unmasked[max(0, wy0 - cy0) : min(cell_sub.shape[0], wy1 - cy0), max(0, wx0 - cx0) : min(cell_sub.shape[1], wx1 - cx0)] = False
                vals_c = cell_sub[unmasked]
                return int(np.count_nonzero(vals_c <= bg_c - 4)) if vals_c.size else 0

            if _uncovered_cell_ink(lines) < min_cell_ink:
                continue
            has_any_cell_word = any(bbox_intersection_area(w.bbox, cb_pdf) / max(1e-6, bbox_area(w.bbox)) >= 0.35 for ln in lines for w in ln.words)
            if not has_any_cell_word and cell_rescues < 24:
                padded_c, sx_c, sy_c, eff_c_pad = _resize_and_pad_capped(_stretch_faint_crop(cell_sub), min_height_px=68, max_scale=2.2, border_px=16, max_crop_pixels=limits.max_crop_pixels)
                eff_c_dpi = max(70, int(round(plan.dpi * sx_c)))
                valid_c: list[TSVWord] = []
                used_psm = 7
                for try_psm in (7, 8):
                    try:
                        rem_try = limits.call_timeout(deadline, 1.2)
                    except OCRTimeoutError:
                        if "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
                            warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")
                        break
                    try:
                        c_tsv = run_tesseract_tsv(padded_c, lang=plan.lang, psm=try_psm, dpi=eff_c_dpi, timeout_s=rem_try, binary=binary)
                    except OCRTimeoutError:
                        if "OCR_PAGE_TIMEOUT_DEGRADED" not in warnings:
                            warnings.append("OCR_PAGE_TIMEOUT_DEGRADED")
                        break
                    except Exception:
                        c_tsv = []
                    valid_c = [tw for tw in c_tsv if tw.conf >= 42.0 and tw.text.strip()]
                    if valid_c:
                        used_psm = try_psm
                        break
                if valid_c:
                    ct_c = CropTransform(parent=prep_tf, crop_x0_px=float(cx0), crop_y0_px=float(cy0), scale_x=sx_c, scale_y=sy_c, pad_left_px=eff_c_pad, pad_top_px=eff_c_pad)
                    orient_cell_tag = f",orient={plan.orient_deg % 360}" if (plan.orient_deg % 360) else ""
                    lines.extend(tsv_words_to_ocr_lines(valid_c, ct_c, f"dpi={eff_c_dpi},prep=table_cell_rescue,psm={used_psm},lang={plan.lang}{orient_cell_tag}", pdf_width=width_pt, pdf_height=height_pt, merge_horizontal_segments=True))
                    cell_rescues += 1
            if _uncovered_cell_ink(lines) >= min_cell_ink:
                unrecognized_ink_boxes.append(list(cb_pdf))

    allow_merge = not metrics.has_multi_column and plan.orient_deg in (0, 180)
    lines = deduplicate_lines_and_words(lines, prep_tf, width_pt, height_pt, allow_colinear_merge=allow_merge)
    if not lines:
        _check_page_deadline(deadline, warnings)
        return [], warnings, unrecognized_ink_boxes, had_page_ink

    mark_table_words(lines, grid, width_pt)
    for ln in lines:
        classify_line_words(ln.words)

    if any(w.source == "OCR" and (w.critical is not None or w.in_table_cell) for ln in lines for w in ln.words):
        hi_raw, hi_dpi = raw_300, rendered_300.effective_dpi
        if rendered_400 is not None:
            hi_raw = _mask_digital_words_on_gray(rendered_400.gray, mask_words, width_pt, height_pt) if mask_words else rendered_400.gray
            hi_dpi = rendered_400.effective_dpi
        elif not rendered_300.dpi_clamped:
            try:
                rem_v = deadline.remaining()
            except OCRTimeoutError:
                rem_v = 0.0
                _record_timeout(warnings)
            if rem_v >= 2.0:
                try:
                    rendered_hi = render_pdfium_page_gray(pdf_doc, page_index, target_dpi=400, max_pixels=limits.max_page_pixels, expected_width_pt=width_pt, expected_height_pt=height_pt, timeout_s=rem_v)
                except OCRTimeoutError:
                    rendered_hi = None
                    _record_timeout(warnings)
                except (OCRRenderError, OCRInvalidPDFError):
                    rendered_hi = None
                if rendered_hi is not None:
                    if rendered_hi.dpi_clamped and rendered_hi.effective_dpi < 400:
                        warnings.append("DPI_CLAMPED_BY_PIXEL_CAP")
                    hi_raw = _mask_digital_words_on_gray(rendered_hi.gray, mask_words, width_pt, height_pt) if mask_words else rendered_hi.gray
                    hi_dpi = rendered_hi.effective_dpi

        warnings.extend(verify_page_words(lines, raw_gray_hi=hi_raw, hi_dpi=hi_dpi, pdf_width=width_pt, pdf_height=height_pt, primary_plan=plan, limits=limits, deadline=deadline, binary=binary))

    lines = deduplicate_lines_and_words(lines, prep_tf, width_pt, height_pt, allow_colinear_merge=allow_merge)
    _check_page_deadline(deadline, warnings)
    return lines, warnings, unrecognized_ink_boxes, had_page_ink


def ocr_full_page(pdf_doc, page_index: int, *, page_number: int, width_pt: float, height_pt: float, rotation: int, initial_warnings: list[str] | None = None, limits: OCRLimits, deadline: DeadlineTracker, lang: str = "vie+eng", binary: str = "tesseract") -> OCRPageResult:
    lines, engine_warns, unrec_ink_boxes, had_ink = _run_adaptive_recognition(pdf_doc, page_index, width_pt=width_pt, height_pt=height_pt, mask_words=None, limits=limits, deadline=deadline, lang=lang, binary=binary)
    final_warns = _build_attributed_page_warnings(lines, (list(initial_warnings) if initial_warnings else []) + engine_warns, unrec_ink_boxes, width_pt=width_pt, height_pt=height_pt, had_page_ink=had_ink, include_page_unverified=True)
    return OCRPageResult(page=page_number, width=width_pt, height=height_pt, rotation=rotation, source="OCR", text="\n".join(ln.text for ln in lines), lines=lines, warnings=final_warns)


def ocr_mixed_page(
    pdf_doc,
    page_index: int,
    *,
    page_number: int,
    width_pt: float,
    height_pt: float,
    rotation: int,
    digital_raw_text: str,
    digital_lines: list[OCRLine],
    untexted_image_bboxes: list[list[float]] | None = None,
    initial_warnings: list[str] | None = None,
    mask_digital_words: bool = True,
    limits: OCRLimits,
    deadline: DeadlineTracker,
    lang: str = "vie+eng",
    binary: str = "tesseract",
) -> OCRPageResult:
    digital_words = [w for ln in digital_lines for w in ln.words]
    ocr_lines, engine_warns, unrec_ink_boxes, _ = _run_adaptive_recognition(pdf_doc, page_index, width_pt=width_pt, height_pt=height_pt, mask_words=digital_words if mask_digital_words else None, limits=limits, deadline=deadline, lang=lang, binary=binary)

    def _filter_against_digital(cand_lines: list[OCRLine]) -> list[OCRLine]:
        if not mask_digital_words:
            return cand_lines
        out_l: list[OCRLine] = []
        for ln in cand_lines:
            kept = [ow for ow in ln.words if not any((bbox_intersection_area(ow.bbox, dw.bbox) / max(1e-6, bbox_area(ow.bbox))) >= 0.35 for dw in digital_words)]
            if kept:
                out_l.append(OCRLine(text=" ".join(w.text for w in kept), bbox=clamp_bbox(union_bboxes([w.bbox for w in kept]), width_pt, height_pt), words=kept))
        return out_l

    filtered_ocr_lines = _filter_against_digital(ocr_lines)

    if untexted_image_bboxes:
        rp_mix: RenderedPage | None = None
        if pdf_doc is not None:
            try:
                rp_mix = render_pdfium_page_gray(pdf_doc, page_index, target_dpi=300, max_pixels=limits.max_page_pixels, expected_width_pt=width_pt, expected_height_pt=height_pt, timeout_s=deadline.remaining())
            except OCRTimeoutError:
                if "OCR_PAGE_TIMEOUT_DEGRADED" not in engine_warns:
                    engine_warns.append("OCR_PAGE_TIMEOUT_DEGRADED")
            except (OCRRenderError, OCRInvalidPDFError):
                if "OCR_RENDER_FAILED_DEGRADED" not in engine_warns:
                    engine_warns.append("OCR_RENDER_FAILED_DEGRADED")

        if rp_mix is not None:
            masked_mix = _mask_digital_words_on_gray(rp_mix.gray, digital_words, width_pt, height_pt) if mask_digital_words else rp_mix.gray.copy()
            mix_tf = PageTransform(pdf_width=width_pt, pdf_height=height_pt, raw_width_px=masked_mix.shape[1], raw_height_px=masked_mix.shape[0])
            ih_m, iw_m = masked_mix.shape[:2]
            pad_ocr_px = max(4, int(round(6.0 * (rp_mix.effective_dpi / 300.0))))

            def _find_uncovered_subboxes_px(ib_pdf: list[float], cur_ocr_lines: list[OCRLine]) -> list[tuple[int, int, int, int]]:
                ix0, iy0, ix1, iy1 = mix_tf.pdf_bbox_to_prep_px(ib_pdf, iw_m, ih_m, pad_px=0)
                if ix1 - ix0 < 4 or iy1 - iy0 < 4:
                    return []
                roi = masked_mix[iy0:iy1, ix0:ix1]
                if roi.size == 0 or int(roi.max()) == int(roi.min()):
                    return []
                bg_ib = int(np.bincount(roi[::2, ::2].ravel()).argmax())
                unmasked = np.ones(roi.shape, dtype=bool)
                for ln_o in cur_ocr_lines:
                    for w_o in ln_o.words:
                        if bbox_intersection_area(w_o.bbox, ib_pdf) > 0.0:
                            wx0, wy0, wx1, wy1 = mix_tf.pdf_bbox_to_prep_px(w_o.bbox, iw_m, ih_m, pad_px=pad_ocr_px)
                            unmasked[max(0, wy0 - iy0) : min(roi.shape[0], wy1 - iy0), max(0, wx0 - ix0) : min(roi.shape[1], wx1 - ix0)] = False
                ink_bw = ((np.abs(roi.astype(np.int16) - bg_ib) >= 2) & unmasked).astype(np.uint8) * 255
                if int(np.count_nonzero(ink_bw)) < 8:
                    return []
                grouped_ib = cv2.morphologyEx(ink_bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (18, 6)))
                n_c, _, st_c, _ = cv2.connectedComponentsWithStats(grouped_ib, connectivity=8)
                out_px: list[tuple[int, int, int, int]] = []
                for cid in range(1, n_c):
                    bx, by, bw_c, bh_c = (int(st_c[cid, k]) for k in (cv2.CC_STAT_LEFT, cv2.CC_STAT_TOP, cv2.CC_STAT_WIDTH, cv2.CC_STAT_HEIGHT))
                    if bw_c >= 4 and bh_c >= 4 and int(np.count_nonzero(ink_bw[by : by + bh_c, bx : bx + bw_c])) >= 8:
                        out_px.append((ix0 + bx, iy0 + by, ix0 + bx + bw_c, iy0 + by + bh_c))
                return out_px

            for ib in untexted_image_bboxes:
                for ux0, uy0, ux1, uy1 in _find_uncovered_subboxes_px(ib, filtered_ocr_lines)[:6]:
                    cx0, cy0, cx1, cy1 = max(0, ux0 - 4), max(0, uy0 - 4), min(iw_m, ux1 + 4), min(ih_m, uy1 + 4)
                    if cx1 - cx0 < 4 or cy1 - cy0 < 4:
                        continue
                    padded_m, sx_m, sy_m, eff_m_pad = _resize_and_pad_capped(_stretch_faint_crop(masked_mix[cy0:cy1, cx0:cx1].copy()), min_height_px=76, max_scale=2.5, border_px=16, max_crop_pixels=limits.max_crop_pixels)
                    eff_m_dpi = max(70, int(round(rp_mix.effective_dpi * sx_m)))
                    ct_m = CropTransform(parent=mix_tf, crop_x0_px=float(cx0), crop_y0_px=float(cy0), scale_x=sx_m, scale_y=sy_m, pad_left_px=eff_m_pad, pad_top_px=eff_m_pad)
                    rescued_m_lines: list[OCRLine] = []
                    for try_psm in (6, 7):
                        try:
                            rem_m = limits.call_timeout(deadline, 2.0)
                        except OCRTimeoutError:
                            if "OCR_PAGE_TIMEOUT_DEGRADED" not in engine_warns:
                                engine_warns.append("OCR_PAGE_TIMEOUT_DEGRADED")
                            break
                        try:
                            m_tsv = run_tesseract_tsv(padded_m, lang=lang, psm=try_psm, dpi=eff_m_dpi, timeout_s=rem_m, binary=binary)
                        except OCRTimeoutError:
                            if "OCR_PAGE_TIMEOUT_DEGRADED" not in engine_warns:
                                engine_warns.append("OCR_PAGE_TIMEOUT_DEGRADED")
                            break
                        except Exception:
                            m_tsv = []
                        valid_m = [tw for tw in m_tsv if tw.text.strip()]
                        if valid_m:
                            rescued_m_lines = _filter_against_digital(tsv_words_to_ocr_lines(valid_m, ct_m, f"dpi={eff_m_dpi},prep=mixed_image_crop,psm={try_psm},lang={lang}", pdf_width=width_pt, pdf_height=height_pt, merge_horizontal_segments=True))
                            if rescued_m_lines:
                                break
                    for rl in rescued_m_lines:
                        classify_line_words(rl.words)
                        for rw in rl.words:
                            rw.verified = False
                            rw.doubt_reason = rw.doubt_reason or "rescued_mixed_image_region"
                    filtered_ocr_lines.extend(rescued_m_lines)

                for ux0, uy0, ux1, uy1 in _find_uncovered_subboxes_px(ib, filtered_ocr_lines):
                    u_pdf = mix_tf.prep_bbox_to_pdf(float(ux0), float(uy0), float(ux1), float(uy1))
                    if not any(bbox_iou(u_pdf, wb) >= 0.65 for wb in unrec_ink_boxes):
                        unrec_ink_boxes.append(u_pdf)
        else:
            for ib in untexted_image_bboxes:
                if not any(bbox_iou(ib, wb) >= 0.65 for wb in unrec_ink_boxes):
                    unrec_ink_boxes.append(list(ib))

    _check_page_deadline(deadline, engine_warns)
    if not filtered_ocr_lines and not unrec_ink_boxes:
        base_w = _dedupe_warnings((list(initial_warnings) if initial_warnings else []) + engine_warns)
        if not digital_raw_text.strip() and "EMPTY_RESULT" not in base_w:
            base_w.append("EMPTY_RESULT")
        return OCRPageResult(page=page_number, width=width_pt, height=height_pt, rotation=rotation, source="PDF_TEXT", text=digital_raw_text, lines=digital_lines, warnings=base_w)

    merged_lines = deduplicate_lines_and_words(list(digital_lines) + filtered_ocr_lines, None, width_pt, height_pt)
    for ln in merged_lines:
        classify_line_words(ln.words)
    if any(_word_orient_deg(w) != 0 for ln in merged_lines for w in ln.words):
        engine_warns.append("MIXED_PAGE_ROTATED_OCR_ORDER_UNCONFIRMED")

    combined_warns = (list(initial_warnings) if initial_warnings else []) + ["MIXED_PAGE_PARTIAL_OCR"] + engine_warns
    final_warns = _build_attributed_page_warnings(merged_lines, combined_warns, unrec_ink_boxes, width_pt=width_pt, height_pt=height_pt, had_page_ink=True, include_page_unverified=True)
    return OCRPageResult(page=page_number, width=width_pt, height=height_pt, rotation=rotation, source="OCR", text="\n".join(ln.text for ln in merged_lines), lines=merged_lines, warnings=final_warns)
