"""OpenCV + NumPy page quality assessment: noise, grain, contrast, illumination, blur, skew, orientation, and columns."""

from __future__ import annotations

import math
import cv2
import numpy as np

from app.extractors.ocr.models import QualityMetrics


def estimate_skew_angle(gray: np.ndarray) -> tuple[float, float]:
    """Estimate page skew angle in degrees (to 0.1 deg) and confidence ratio."""
    h, w = gray.shape[:2]
    if h < 32 or w < 32:
        return 0.0, 1.0

    max_dim = 720.0
    scale = min(1.0, max_dim / float(max(h, w)))
    if scale < 1.0:
        sw = max(32, int(round(w * scale)))
        sh = max(32, int(round(h * scale)))
        small = cv2.resize(gray, (sw, sh), interpolation=cv2.INTER_AREA)
    else:
        small = gray
        sh, sw = h, w

    denoised = cv2.medianBlur(small, 3)
    _, bw = cv2.threshold(denoised, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    mx = max(2, sw // 20)
    my = max(2, sh // 20)
    roi = bw[my : sh - my, mx : sw - mx]
    rh, rw = roi.shape[:2]
    if rh < 24 or rw < 24:
        return 0.0, 1.0

    ink_px = int(np.count_nonzero(roi))
    if ink_px < 40 or ink_px > 0.65 * roi.size:
        return 0.0, 1.0

    close_w = max(7, rw // 35)
    horiz = cv2.morphologyEx(
        roi,
        cv2.MORPH_CLOSE,
        cv2.getStructuringElement(cv2.MORPH_RECT, (close_w, 1)),
    )
    work = (horiz > 0).astype(np.uint8)
    center = (rw / 2.0, rh / 2.0)

    def _proj_score(deg: float) -> float:
        if abs(deg) < 1e-6:
            warped = work
        else:
            mat = cv2.getRotationMatrix2D(center, deg, 1.0)
            warped = cv2.warpAffine(
                work,
                mat,
                (rw, rh),
                flags=cv2.INTER_NEAREST,
                borderMode=cv2.BORDER_CONSTANT,
                borderValue=0,
            )
        row_sums = warped.sum(axis=1, dtype=np.int64)
        diffs = np.diff(row_sums)
        return float(np.dot(diffs, diffs))

    zero_score = max(1.0, _proj_score(0.0))

    coarse_angles = [float(a) for a in range(-12, 13)]
    coarse_scores = [(a, _proj_score(a)) for a in coarse_angles]
    coarse_scores.sort(key=lambda item: item[1], reverse=True)

    candidates: set[float] = {0.0}
    for top_a, _ in coarse_scores[:2]:
        for k in range(-5, 6):
            a = round(top_a + 0.2 * k, 2)
            if -12.5 <= a <= 12.5:
                candidates.add(a)

    best_a = 0.0
    best_s = zero_score
    for a in sorted(candidates):
        s = _proj_score(a)
        if s > best_s:
            best_s = s
            best_a = a

    for delta in (-0.1, 0.1):
        a = round(best_a + delta, 2)
        if -12.5 <= a <= 12.5:
            s = _proj_score(a)
            if s > best_s:
                best_s = s
                best_a = a

    conf = best_s / zero_score
    if abs(best_a) < 0.35 or conf < 1.05:
        return 0.0, conf
    return round(best_a, 2), round(conf, 3)


def _detect_multi_column_gutter(bw_ink: np.ndarray, has_table_grid: bool) -> bool:
    """Detect two-column prose layout via clean central vertical whitespace gutter."""
    if has_table_grid:
        return False
    h, w = bw_ink.shape[:2]
    if h < 100 or w < 100:
        return False
    y0, y1 = int(0.22 * h), int(0.78 * h)
    x0, x1 = int(0.35 * w), int(0.65 * w)
    band = bw_ink[y0:y1, :]
    if band.size == 0:
        return False
    left_ink = float(np.count_nonzero(band[:, int(0.08 * w) : x0])) / max(1, (y1 - y0) * (x0 - int(0.08 * w)))
    right_ink = float(np.count_nonzero(band[:, x1 : int(0.92 * w)])) / max(1, (y1 - y0) * (int(0.92 * w) - x1))
    if left_ink < 0.015 or right_ink < 0.015:
        return False
    col_profile = (band[:, x0:x1] > 0).mean(axis=0)
    gutter_width = max(4, int(0.018 * w))
    if len(col_profile) < gutter_width:
        return False
    kernel = np.ones(gutter_width, dtype=np.float64) / gutter_width
    smoothed = np.convolve(col_profile, kernel, mode="valid")
    return bool(smoothed.min() < 0.004)


def _measure_noise_and_grain(gray: np.ndarray, dpi: int) -> tuple[float, float]:
    """Return (impulse_speckle_ratio, bg_grain_mad) at native pixel resolution."""
    h, w = gray.shape[:2]
    ch = min(h, 1100)
    cw = min(w, 1100)
    y0 = (h - ch) // 2
    x0 = (w - cw) // 2
    patch = gray[y0 : y0 + ch, x0 : x0 + cw]
    if patch.size == 0:
        return 0.0, 0.0

    p50, p90 = np.percentile(patch[::2, ::2], [50, 90])
    dark_thresh = min(205.0, max(75.0, p90 - 38.0))
    dark_bw = (patch < dark_thresh).astype(np.uint8)
    n_cc, _, stats, _ = cv2.connectedComponentsWithStats(dark_bw, connectivity=8)
    max_speck_area = max(3, int(round(6.0 * (dpi / 300.0) ** 2)))
    speck_pixels = 0
    if n_cc > 1:
        areas = stats[1:, cv2.CC_STAT_AREA]
        speck_pixels = int(areas[areas <= max_speck_area].sum())

    med5 = cv2.medianBlur(patch, 5)
    salt_spikes = int(np.count_nonzero((med5 < 80) & (patch > 170)))
    speckle_ratio = float(speck_pixels + salt_spikes) / float(patch.size)

    # Measure continuous/upsampled photocopy grain strictly on flat paper background
    # (dilating real glyph strokes out so clean anti-aliased glyph edges never inflate bg_grain_mad!)
    glyph_core = (med5 < max(85.0, p90 - 42.0)).astype(np.uint8)
    glyph_halo = cv2.dilate(glyph_core, np.ones((9, 9), dtype=np.uint8))
    smooth = cv2.GaussianBlur(patch, (5, 5), 0)
    residual = cv2.absdiff(patch, smooth)
    bg_mask = (glyph_halo == 0) & (patch >= max(100.0, p50 - 12.0))
    bg_grain_mad = float(residual[bg_mask].mean()) if np.count_nonzero(bg_mask) >= 64 else 0.0

    ds_low = max(2, int(round(dpi / 110.0)))
    if patch.shape[0] >= ds_low * 24 and patch.shape[1] >= ds_low * 24:
        low_p = cv2.resize(
            patch,
            (patch.shape[1] // ds_low, patch.shape[0] // ds_low),
            interpolation=cv2.INTER_AREA,
        )
        low_p50, low_p90 = np.percentile(low_p, [50, 90])
        low_med3 = cv2.medianBlur(low_p, 3)
        low_glyph = (low_med3 < max(85.0, float(low_p90) - 38.0)).astype(np.uint8)
        low_halo = cv2.dilate(low_glyph, np.ones((7, 7), dtype=np.uint8))
        low_smooth = cv2.GaussianBlur(low_p, (5, 5), 0)
        low_res = cv2.absdiff(low_p, low_smooth)
        low_bg = (low_halo == 0) & (low_p >= max(100.0, float(low_p50) - 12.0))
        low_grain_mad = float(low_res[low_bg].mean()) if np.count_nonzero(low_bg) >= 32 else 0.0
        bg_grain_mad = max(bg_grain_mad, low_grain_mad * 1.15)

    return speckle_ratio, bg_grain_mad


def _detect_sideways_word_bars(bw: np.ndarray) -> bool:
    """Detect 90/270 deg sideways text on both sparse and dense 40-line pages via short-gap word bar aspect ratio."""
    if np.count_nonzero(bw) < 12:
        return False
    # Kernel size 5 bridges 1-4px intra-word letter gaps at ~550px scale WITHOUT bridging 10-16px inter-line gaps!
    h_closed = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 1)))
    v_closed = cv2.morphologyEx(bw, cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 5)))

    nh, _, h_stats, _ = cv2.connectedComponentsWithStats(h_closed, connectivity=8)
    nv, _, v_stats, _ = cv2.connectedComponentsWithStats(v_closed, connectivity=8)

    h_ratios: list[float] = []
    for i in range(1, nh):
        a = int(h_stats[i, cv2.CC_STAT_AREA])
        cw = int(h_stats[i, cv2.CC_STAT_WIDTH])
        ch = int(h_stats[i, cv2.CC_STAT_HEIGHT])
        if a >= 6 and ch >= 2 and cw <= bw.shape[1] * 0.85:
            h_ratios.append(float(cw) / float(ch))

    v_ratios: list[float] = []
    for i in range(1, nv):
        a = int(v_stats[i, cv2.CC_STAT_AREA])
        cw = int(v_stats[i, cv2.CC_STAT_WIDTH])
        ch = int(v_stats[i, cv2.CC_STAT_HEIGHT])
        if a >= 6 and cw >= 2 and ch <= bw.shape[0] * 0.85:
            v_ratios.append(float(ch) / float(cw))

    if not v_ratios:
        return False
    med_h = float(np.median(h_ratios)) if h_ratios else 1.0
    med_v = float(np.median(v_ratios))
    p75_h = float(np.percentile(h_ratios, 75)) if h_ratios else 1.0
    p75_v = float(np.percentile(v_ratios, 75))
    return bool(med_v > max(1.45, 1.18 * med_h) or p75_v > max(2.1, 1.25 * p75_h))


def assess_quality(gray: np.ndarray, dpi: int) -> QualityMetrics:
    """Compute fast multi-signal quality diagnostics on a rendered grayscale page."""
    h, w = gray.shape[:2]
    if gray.size == 0:
        return QualityMetrics(
            dpi=dpi,
            width_px=w,
            height_px=h,
            contrast_range=0.0,
            mean_luma=255.0,
            ink_ratio=0.0,
            speckle_ratio=0.0,
            laplacian_var=0.0,
            bg_unevenness=0.0,
            skew_deg=0.0,
            skew_confidence=1.0,
            median_char_height_px=0.0,
        )

    scale = min(1.0, math.sqrt(300_000.0 / float(max(1, gray.size))))
    if scale < 1.0:
        sw_s = max(32, int(round(w * scale)))
        sh_s = max(32, int(round(h * scale)))
        sample = cv2.resize(gray, (sw_s, sh_s), interpolation=cv2.INTER_AREA)
        inv_sample_scale = float(h) / float(sh_s)
    else:
        sample = gray
        inv_sample_scale = 1.0

    # Use 0.2th percentile for ink luma because contract pages typically have 0.5%-4% ink coverage (<5%!)
    p_dark, p96 = np.percentile(sample, [0.2, 96.0])
    contrast_range = float(p96 - p_dark)
    if contrast_range < 12.0 and int(np.count_nonzero(sample < p96 - 40.0)) >= 12:
        contrast_range = float(p96 - float(sample.min()))
    mean_luma = float(sample.mean())

    speckle_ratio, bg_grain_mad = _measure_noise_and_grain(gray, dpi=dpi)
    low_contrast_noise = bool(
        bg_grain_mad >= 2.6 or (speckle_ratio >= 0.0012 and contrast_range < 165.0)
    )

    sample_clean = cv2.medianBlur(sample, 3) if low_contrast_noise else sample
    _, bw_otsu = cv2.threshold(sample_clean, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    fixed_cut = min(246, max(115, int(p96) - 10))
    _, bw_fixed = cv2.threshold(sample_clean, fixed_cut, 255, cv2.THRESH_BINARY_INV)
    bw = bw_fixed if contrast_range < 10.0 else bw_otsu
    ink_ratio = float(np.count_nonzero(bw)) / float(bw.size)

    # Background illumination unevenness
    bg_scale = max(16, min(96, w // 16))
    bg_small = cv2.resize(
        gray,
        (bg_scale, max(16, int(round(h * bg_scale / max(1, w))))),
        interpolation=cv2.INTER_AREA,
    )
    bg_dil = cv2.dilate(bg_small, np.ones((5, 5), dtype=np.uint8))
    bg_blur = cv2.GaussianBlur(bg_dil, (5, 5), 0)
    bg_p5, bg_p95 = np.percentile(bg_blur, [5, 95])
    bg_unevenness = float(bg_p95 - bg_p5)

    # Glyph edge sharpness near ink
    lap_map = cv2.Laplacian(sample, cv2.CV_64F)
    ink_dil = cv2.dilate(bw, np.ones((5, 5), dtype=np.uint8)) > 0
    lap_var = float(lap_map[ink_dil].var()) if np.any(ink_dil) else float(lap_map.var())

    num_labels, _, stats, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
    char_heights: list[float] = []
    min_h = max(2, int(round(6.0 * (dpi / 300.0) / inv_sample_scale)))
    max_h = max(min_h + 4, int(round(90.0 * (dpi / 300.0) / inv_sample_scale)))
    for i in range(1, num_labels):
        cw = int(stats[i, cv2.CC_STAT_WIDTH])
        ch = int(stats[i, cv2.CC_STAT_HEIGHT])
        area = int(stats[i, cv2.CC_STAT_AREA])
        if min_h <= ch <= max_h and 1 <= cw <= max_h * 4 and area >= 2:
            char_heights.append(float(ch * inv_sample_scale))
    median_char_h = float(np.median(char_heights)) if char_heights else 28.0 * (dpi / 300.0)

    sh, sw = bw.shape[:2]
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, sw // 12), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(18, sh // 20)))
    h_rules = cv2.morphologyEx(bw, cv2.MORPH_OPEN, hk)
    v_rules = cv2.morphologyEx(bw, cv2.MORPH_OPEN, vk)
    has_table_grid = bool(
        np.count_nonzero(h_rules) > (sw * 0.35) and np.count_nonzero(v_rules) > (sh * 0.08)
    )

    is_sideways_suspect = _detect_sideways_word_bars(bw)
    has_multi_col = _detect_multi_column_gutter(bw, has_table_grid)
    skew_deg, skew_conf = (0.0, 1.0) if is_sideways_suspect else estimate_skew_angle(gray)

    return QualityMetrics(
        dpi=dpi,
        width_px=w,
        height_px=h,
        contrast_range=round(contrast_range, 2),
        mean_luma=round(mean_luma, 2),
        ink_ratio=round(ink_ratio, 6),
        speckle_ratio=round(speckle_ratio, 6),
        laplacian_var=round(lap_var, 2),
        bg_unevenness=round(bg_unevenness, 2),
        skew_deg=skew_deg,
        skew_confidence=skew_conf,
        median_char_height_px=round(median_char_h, 2),
        has_multi_column=has_multi_col,
        has_table_grid=has_table_grid,
        is_sideways_suspect=is_sideways_suspect,
        low_contrast_noise=low_contrast_noise,
    )
