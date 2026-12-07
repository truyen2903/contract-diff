"""Adaptive OpenCV preprocessing: impulse/grain denoise, illumination normalization, contrast, thresholding, deskew, and blob-count guard."""

from __future__ import annotations

import math
import cv2
import numpy as np

from app.extractors.ocr.geometry import PageTransform, rotate_image_cw
from app.extractors.ocr.models import PreprocessPlan, QualityMetrics


def choose_preprocess_plan(metrics: QualityMetrics, *, lang: str = "vie+eng") -> PreprocessPlan:
    """Choose optimal DPI, preprocessing recipe, and Tesseract PSM from measured page quality."""
    target_dpi = metrics.dpi
    char_h_at_300 = metrics.median_char_height_px * (300.0 / max(72.0, float(metrics.dpi)))

    if metrics.speckle_ratio >= 0.008 and metrics.contrast_range >= 180.0:
        denoise_mode = "impulse_heavy"
    elif metrics.low_contrast_noise and metrics.contrast_range < 180.0:
        # Shifted-contrast / low-DPI / grainy scan: full-resolution bilateral + paper-haze suppression!
        denoise_mode = "grain_clean"
    elif metrics.speckle_ratio >= 0.008:
        denoise_mode = "impulse_heavy"
    elif metrics.speckle_ratio >= 0.0015 and not metrics.low_contrast_noise:
        denoise_mode = "impulse"
    elif metrics.low_contrast_noise:
        denoise_mode = "grain_clean"
    else:
        denoise_mode = "none"
        # Boost ruled tables, small fonts, or soft scans (<300 native DPI) to 400 DPI without over-scaling crisp 300-DPI prose
        if target_dpi < 400 and (
            metrics.has_table_grid or char_h_at_300 < 25.0 or metrics.laplacian_var < 1800.0
        ):
            target_dpi = 400

    if metrics.low_contrast_noise:
        contrast_mode = "bg_divide"
    elif metrics.bg_unevenness >= 22.0 or metrics.mean_luma < 205.0:
        contrast_mode = "bg_divide"
    elif metrics.contrast_range < 145.0 and metrics.contrast_range > 5.0:
        contrast_mode = "clahe_stretch"
    else:
        contrast_mode = "gentle_stretch"

    is_clean_faint = metrics.contrast_range < 30.0 and metrics.bg_unevenness < 5.0
    sharpen = bool(
        not metrics.low_contrast_noise
        and not is_clean_faint
        and (metrics.laplacian_var < 1400.0 or denoise_mode in ("impulse", "impulse_heavy"))
    )
    deskew_deg = metrics.skew_deg if abs(metrics.skew_deg) >= 0.35 else 0.0

    if metrics.has_multi_column and not metrics.has_table_grid:
        psm = 3
    else:
        psm = 6

    tags = []
    if denoise_mode != "none":
        tags.append(denoise_mode)
    tags.append(contrast_mode)
    if sharpen:
        tags.append("sharpen")
    recipe = "+".join(tags) if tags else "clean"

    return PreprocessPlan(
        dpi=target_dpi,
        recipe=recipe,
        deskew_deg=deskew_deg,
        orient_deg=0,
        denoise_mode=denoise_mode,
        contrast_mode=contrast_mode,
        threshold_mode="none",
        sharpen=sharpen,
        remove_grid_lines=False,
        psm=psm,
        lang=lang,
    )


def remove_salt_and_pepper(gray: np.ndarray, *, heavy: bool = False, dpi: int = 300) -> np.ndarray:
    """Restore strokes and background from salt-and-pepper noise while preserving '%', '$', 'Đ', '.', and diacritics."""
    scale_factor = float(dpi) / 300.0

    # Full-res 3x3 median removes 1-2px salt/pepper spikes cleanly (even after PDFium bilinear resampling)
    work = cv2.medianBlur(gray, 3)
    if heavy:
        med3_2 = cv2.medianBlur(work, 3)
        spikes2 = cv2.absdiff(work, med3_2) > 36
        work[spikes2] = med3_2[spikes2]
        if dpi >= 360:
            med5 = cv2.medianBlur(work, 5)
            extreme = cv2.absdiff(work, med5) > 75
            work[extreme] = med5[extreme]

    _, bw = cv2.threshold(work, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    body_min_area = max(14, int(round(26.0 * scale_factor * scale_factor)))
    speck_max_area = max(8, int(round((20.0 if heavy else 10.0) * scale_factor * scale_factor)))

    num_cc, labels, stats, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
    if num_cc > 1:
        areas = stats[:, cv2.CC_STAT_AREA]
        heights = stats[:, cv2.CC_STAT_HEIGHT]

        real_body = np.zeros(num_cc, dtype=np.uint8)
        real_body[1:] = (
            (areas[1:] >= body_min_area) | (heights[1:] >= int(round(11.0 * scale_factor)))
        ).astype(np.uint8) * 255
        body_mask = real_body[labels]

        hx = max(12, int(round(22.0 * scale_factor)))
        hy = max(8, int(round(16.0 * scale_factor)))
        protected_zone = cv2.dilate(
            body_mask,
            cv2.getStructuringElement(cv2.MORPH_RECT, (2 * hx + 1, 2 * hy + 1)),
        )

        ultra_tiny_area = max(2, int(round(3.0 * scale_factor * scale_factor)))
        is_small = np.zeros(num_cc, dtype=bool)
        is_small[1:] = areas[1:] <= speck_max_area
        is_ultra_tiny = np.zeros(num_cc, dtype=bool)
        is_ultra_tiny[1:] = areas[1:] <= ultra_tiny_area

        pepper_mask = (is_small[labels] & (protected_zone == 0)) | (is_ultra_tiny[labels] & (protected_zone == 0))
        bg_val = int(max(242, min(255, np.percentile(work[::4, ::4], 85))))
        work[pepper_mask] = bg_val

    # Only fill ultra-tiny 1-3px residual salt pinholes inside strokes — NEVER fill 2x2+ counters of '%', '$', '8', 'e'!
    _, bw_after = cv2.threshold(work, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    inv_bg = cv2.bitwise_not(bw_after)
    n_holes, h_labels, h_stats, _ = cv2.connectedComponentsWithStats(inv_bg, connectivity=4)
    if n_holes > 1:
        max_pinhole = max(2, int(round(3.0 * scale_factor * scale_factor)))
        h_areas = h_stats[:, cv2.CC_STAT_AREA]
        pinhole = np.zeros(n_holes, dtype=bool)
        pinhole[1:] = h_areas[1:] <= max_pinhole
        pinhole_mask = pinhole[h_labels]
        if np.any(pinhole_mask):
            ink_val = int(min(35, np.percentile(work[bw_after > 0], 25))) if np.any(bw_after > 0) else 20
            work[pinhole_mask] = ink_val

    return work


def remove_low_contrast_grain(gray: np.ndarray, dpi: int = 300) -> np.ndarray:
    """Suppress Gaussian/upsampled low-DPI photocopy grain & shifted-contrast speckles at full resolution (preserving '.' in numbers & diacritics)."""
    # 1. Keep full 300-DPI resolution so 120-DPI upsampled periods '.' (5x5 px) are NEVER erased by half-scale downsampling!
    med3 = cv2.medianBlur(gray, 3)
    otsu_raw, _ = cv2.threshold(med3, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)

    # Smooth non-core mid-gray speckles (luma > otsu_raw + 6) with 5x5 median while keeping dark glyph cores & '.' untouched!
    med5 = cv2.medianBlur(med3, 5)
    non_core = med3 > min(230, int(otsu_raw) + 6)
    pre_clean = np.where(non_core, med5, med3).astype(np.uint8)

    # Edge-preserving bilateral filter smooths continuous Gaussian grain without blurring character strokes or dots
    denoised = cv2.bilateralFilter(pre_clean, d=7, sigmaColor=28, sigmaSpace=28)

    # 2. Divide by local paper illumination so shifted/uneven gray paper maps near 255
    norm = normalize_background_illumination(denoised, dpi=dpi)

    # 3. Separate ink vs residual shifted-contrast paper haze using Otsu threshold
    otsu_t, _ = cv2.threshold(norm, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    paper_clip = min(240.0, float(otsu_t) + 14.0)
    ink_floor = float(np.percentile(norm[::4, ::4], 0.2))
    if paper_clip > ink_floor + 12.0:
        stretched = np.clip(
            (norm.astype(np.float32) - ink_floor) * (255.0 / (paper_clip - ink_floor)),
            0.0,
            255.0,
        ).astype(np.uint8)
    else:
        stretched = norm

    # Remove isolated residual micro-specks strictly outside text-line halos (dots inside numbers are protected by halo!)
    scale_f = float(dpi) / 300.0
    _, bw_s = cv2.threshold(stretched, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    n_cc, labels, stats, _ = cv2.connectedComponentsWithStats(bw_s, connectivity=8)
    if n_cc > 1:
        areas = stats[:, cv2.CC_STAT_AREA]
        heights = stats[:, cv2.CC_STAT_HEIGHT]
        body = np.zeros(n_cc, dtype=np.uint8)
        body[1:] = (
            (areas[1:] >= max(14, int(round(26.0 * scale_f * scale_f))))
            | (heights[1:] >= max(8, int(round(12.0 * scale_f))))
        ).astype(np.uint8) * 255
        halo = cv2.dilate(
            body[labels],
            cv2.getStructuringElement(
                cv2.MORPH_RECT,
                (2 * max(10, int(round(18.0 * scale_f))) + 1, 2 * max(8, int(round(15.0 * scale_f))) + 1),
            ),
        )
        speck_max = max(10, int(round(22.0 * scale_f * scale_f)))
        small_cc = np.zeros(n_cc, dtype=bool)
        small_cc[1:] = areas[1:] <= speck_max
        stretched[small_cc[labels] & (halo == 0)] = 255

    return stretched


def stabilize_blob_count_for_tesseract(gray: np.ndarray, dpi: int = 300, max_blobs: int = 3000) -> np.ndarray:
    """Guard against O(N^2) Tesseract PSM 6 layout hangs caused by >3000 background noise blobs."""
    _, bw = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    num_cc, labels, stats, _ = cv2.connectedComponentsWithStats(bw, connectivity=8)
    if num_cc <= max_blobs:
        return gray

    # Strip micro-blobs outside dense text-line bodies so component count drops safely under max_blobs
    scale_f = float(dpi) / 300.0
    min_glyph_area = max(8, int(round(16.0 * scale_f * scale_f)))
    areas = stats[:, cv2.CC_STAT_AREA]
    keep = np.zeros(num_cc, dtype=np.uint8)
    keep[1:] = (areas[1:] >= min_glyph_area).astype(np.uint8) * 255
    keep_mask = keep[labels]
    # Protect diacritics near real glyph bodies
    hx = max(6, int(round(12.0 * scale_f)))
    hy = max(6, int(round(12.0 * scale_f)))
    near_glyph = cv2.dilate(keep_mask, cv2.getStructuringElement(cv2.MORPH_RECT, (2 * hx + 1, 2 * hy + 1)))
    tiny_noise = (bw > 0) & (keep_mask == 0) & (near_glyph == 0)
    cleaned = gray.copy()
    cleaned[tiny_noise] = 255

    # If still excessive (e.g. dense noise inside lines), apply 3x3 median + clean Otsu ramp
    _, bw2 = cv2.threshold(cleaned, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    n2, _, _, _ = cv2.connectedComponentsWithStats(bw2, connectivity=8)
    if n2 > max_blobs:
        cleaned = cv2.medianBlur(cleaned, 3)
        t2, _ = cv2.threshold(cleaned, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
        cleaned = np.where(cleaned > min(240, int(t2) + 12), 255, cleaned).astype(np.uint8)
    return cleaned


def normalize_background_illumination(gray: np.ndarray, dpi: int = 300) -> np.ndarray:
    """Divide out uneven scanner lighting/shadows while keeping smooth anti-aliased glyph edges."""
    h, w = gray.shape[:2]
    ds = 8
    sw = max(8, w // ds)
    sh = max(8, h // ds)
    small = cv2.resize(gray, (sw, sh), interpolation=cv2.INTER_AREA)
    k = max(5, int(round((dpi / 45.0) / ds)) * 2 + 1)
    bg_small = cv2.dilate(small, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k)))
    bg_small = cv2.GaussianBlur(bg_small, (5, 5), 0)
    bg = cv2.resize(bg_small, (w, h), interpolation=cv2.INTER_LINEAR)
    bg = np.maximum(bg, 32)
    return cv2.divide(gray, bg, scale=255)


def apply_contrast(gray: np.ndarray, mode: str, dpi: int = 300) -> np.ndarray:
    if mode == "none":
        return gray
    # Sparse faint content on clean paper (<0.2% ink coverage): exact linear stretch reconstructs [0, 255] without tile halos.
    p02, p985 = (float(v) for v in np.percentile(gray[::2, ::2], [0.2, 98.5]))
    if p985 >= 235.0 and (p985 - p02) <= 8.0:
        g_min = float(gray.min())
        if g_min < p985 - 2.0:
            return np.clip((gray.astype(np.float32) - g_min) * (255.0 / (p985 - g_min)), 0, 255).astype(np.uint8)
    if mode == "bg_divide":
        norm = normalize_background_illumination(gray, dpi=dpi)
        lo = float(np.percentile(norm[::2, ::2], 0.1))
        hi = float(np.percentile(norm[::2, ::2], 98.5))
        if hi > lo + 10:
            norm = np.clip((norm.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)
        return norm
    if mode == "clahe_stretch":
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        enhanced = clahe.apply(gray)
        lo = float(np.percentile(enhanced[::2, ::2], 0.2))
        hi = float(np.percentile(enhanced[::2, ::2], 98.0))
        if hi > lo + 8:
            enhanced = np.clip((enhanced.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)
        return enhanced
    lo = float(np.percentile(gray[::2, ::2], 0.1))
    hi = float(np.percentile(gray[::2, ::2], 98.5))
    if hi - lo <= 5.0:
        g_min = float(gray.min())
        if g_min < hi - 2.0:
            lo = g_min
    if hi > lo + 2.0 and (lo > 15 or hi < 248):
        return np.clip((gray.astype(np.float32) - lo) * (255.0 / (hi - lo)), 0, 255).astype(np.uint8)
    return gray


def apply_hard_binarization(gray: np.ndarray, window_px: int = 35) -> np.ndarray:
    """True binary 0/255 thresholding combining Sauvola local adaptability with Otsu floor."""
    win = max(17, int(window_px) | 1)
    f = gray.astype(np.float32)
    mean = cv2.boxFilter(f, cv2.CV_32F, (win, win), normalize=True, borderType=cv2.BORDER_REPLICATE)
    sq_mean = cv2.boxFilter(f * f, cv2.CV_32F, (win, win), normalize=True, borderType=cv2.BORDER_REPLICATE)
    std = np.sqrt(np.maximum(0.0, sq_mean - mean * mean))
    sauvola_t = mean * (1.0 + 0.16 * ((std / 128.0) - 1.0))
    otsu_t, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    eff_t = np.minimum(sauvola_t, float(otsu_t) + 18.0)
    return np.where(f <= eff_t, 0, 255).astype(np.uint8)


def apply_unsharp_mask(gray: np.ndarray, amount: float = 0.45) -> np.ndarray:
    blurred = cv2.GaussianBlur(gray, (0, 0), sigmaX=1.1)
    return cv2.addWeighted(gray, 1.0 + amount, blurred, -amount, 0)


def pad_white_border(gray: np.ndarray, pad_px: int = 16) -> np.ndarray:
    if pad_px <= 0:
        return gray
    return cv2.copyMakeBorder(
        gray,
        pad_px,
        pad_px,
        pad_px,
        pad_px,
        borderType=cv2.BORDER_CONSTANT,
        value=255,
    )


def compute_capped_crop_geometry(
    sw: int,
    sh: int,
    desired_scale: float,
    border_px: int,
    max_crop_pixels: int,
) -> tuple[int, int, int]:
    """Return `(nw, nh, pad_px)` guaranteeing `(nw + 2 * pad_px) * (nh + 2 * pad_px) <= max_crop_pixels`."""
    cap = max(16, int(max_crop_pixels))
    max_side = max(4, int(math.isqrt(cap)))
    pad = max(0, min(int(border_px), (max_side - 4) // 2))
    nw = max(2, int(round(sw * desired_scale)))
    nh = max(2, int(round(sh * desired_scale)))
    if (nw + 2 * pad) * (nh + 2 * pad) > cap:
        a = float(max(1, sw * sh))
        b = 2.0 * float(pad) * float(sw + sh)
        c = float(4 * pad * pad - cap)
        s_max = (-b + math.sqrt(max(0.0, b * b - 4.0 * a * c))) / (2.0 * a)
        nw = max(2, int(math.floor(sw * max(0.01, s_max))))
        nh = max(2, int(math.floor(sh * max(0.01, s_max))))
        while (nw + 2 * pad) * (nh + 2 * pad) > cap and (nw > 2 or nh > 2 or pad > 0):
            if nw >= nh and nw > 2:
                nw -= 1
            elif nh > 2:
                nh -= 1
            elif pad > 0:
                pad -= 1
    return nw, nh, pad


def apply_preprocess(
    raw_gray: np.ndarray,
    plan: PreprocessPlan,
    base_transform: PageTransform,
) -> tuple[np.ndarray, PageTransform]:
    """Execute PreprocessPlan on raw_gray and return (preprocessed_image, exact_transform)."""
    work = raw_gray
    transform = PageTransform(
        pdf_width=base_transform.pdf_width,
        pdf_height=base_transform.pdf_height,
        raw_width_px=base_transform.raw_width_px,
        raw_height_px=base_transform.raw_height_px,
        orient_deg=plan.orient_deg % 360,
        region_offset_x_px=base_transform.region_offset_x_px,
        region_offset_y_px=base_transform.region_offset_y_px,
    )

    if transform.orient_deg != 0:
        work = rotate_image_cw(work, transform.orient_deg)

    if plan.denoise_mode == "grain_clean":
        work = remove_low_contrast_grain(work, dpi=plan.dpi)
    else:
        if plan.denoise_mode == "impulse":
            work = remove_salt_and_pepper(work, heavy=False, dpi=plan.dpi)
        elif plan.denoise_mode == "impulse_heavy":
            work = remove_salt_and_pepper(work, heavy=True, dpi=plan.dpi)
        work = apply_contrast(work, plan.contrast_mode, dpi=plan.dpi)

    if abs(plan.deskew_deg) >= 0.05:
        oh, ow = work.shape[:2]
        transform, mat = transform.with_deskew(plan.deskew_deg, ow, oh)
        work = cv2.warpAffine(
            work,
            mat,
            (ow, oh),
            flags=cv2.INTER_CUBIC,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=255,
        )

    if plan.sharpen:
        work = apply_unsharp_mask(work, amount=0.42)

    if plan.threshold_mode == "hard_binary":
        win = max(21, int(round(35 * (plan.dpi / 300.0))) | 1)
        work = apply_hard_binarization(work, window_px=win)

    if plan.stabilize_blobs:
        work = stabilize_blob_count_for_tesseract(work, dpi=plan.dpi)
    return work, transform
