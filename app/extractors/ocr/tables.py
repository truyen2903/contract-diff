"""Table grid and borderless multi-column table detection + non-destructive border rule removal."""

from __future__ import annotations

from dataclasses import dataclass
import cv2
import numpy as np

from app.extractors.ocr.geometry import (
    PageTransform,
    bbox_area,
    bbox_intersection_area,
    clamp_bbox,
)
from app.extractors.ocr.models import OCRLine


_TABLE_HEADER_TOKENS = frozenset({
    "stt", "tt", "mã", "tên", "hạng", "mục", "mô", "tả", "đơn", "vị", "đvt",
    "số", "lượng", "sl", "giá", "thành", "tiền", "trị", "ghi", "chú", "tổng",
    "item", "code", "description", "unit", "qty", "quantity", "price", "amount", "total", "notes",
})


@dataclass(slots=True)
class DetectedTableGrid:
    table_bboxes_pdf: list[list[float]]
    cell_bboxes_pdf: list[tuple[float, float, float, float]]


def detect_ruled_tables(
    prep_gray: np.ndarray,
    transform: PageTransform,
    dpi: int = 300,
) -> DetectedTableGrid:
    """Detect ruled table grids and interior cell bounding boxes in PDF points using OpenCV morphology."""
    h, w = prep_gray.shape[:2]
    if h < 40 or w < 40:
        return DetectedTableGrid(table_bboxes_pdf=[], cell_bboxes_pdf=[])

    # Work at <=1200px height for <8ms speed while keeping 1px rules intact via INTER_MIN-like threshold
    scale = min(1.0, 1400.0 / float(max(h, w)))
    if scale < 1.0:
        sw = max(40, int(round(w * scale)))
        sh = max(40, int(round(h * scale)))
        # Invert BEFORE area resize so thin 1px dark lines survive downsampling!
        inv_full = cv2.adaptiveThreshold(
            prep_gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 10
        )
        bw = cv2.resize(inv_full, (sw, sh), interpolation=cv2.INTER_AREA)
        _, bw = cv2.threshold(bw, 48, 255, cv2.THRESH_BINARY)
    else:
        sw, sh = w, h
        bw = cv2.adaptiveThreshold(
            prep_gray, 255, cv2.ADAPTIVE_THRESH_MEAN_C, cv2.THRESH_BINARY_INV, 25, 10
        )

    h_len = max(25, sw // 12)
    v_len = max(18, sh // 28)
    h_lines = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (h_len, 1)))
    v_lines = cv2.morphologyEx(bw, cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_RECT, (1, v_len)))

    # Require genuine intersections of horizontal and vertical rules
    joints = cv2.bitwise_and(
        cv2.dilate(h_lines, np.ones((3, 3), np.uint8)),
        cv2.dilate(v_lines, np.ones((3, 3), np.uint8)),
    )
    if int(np.count_nonzero(joints)) < 4:
        return DetectedTableGrid(table_bboxes_pdf=[], cell_bboxes_pdf=[])

    grid = cv2.bitwise_or(h_lines, v_lines)
    grid_closed = cv2.dilate(grid, np.ones((3, 3), np.uint8))

    num_t, t_labels, t_stats, _ = cv2.connectedComponentsWithStats(grid_closed, connectivity=8)
    table_boxes_pdf: list[list[float]] = []
    cell_boxes_pdf: list[tuple[float, float, float, float]] = []
    inv_scale_x = w / float(sw)
    inv_scale_y = h / float(sh)

    for tid in range(1, num_t):
        tx = int(t_stats[tid, cv2.CC_STAT_LEFT])
        ty = int(t_stats[tid, cv2.CC_STAT_TOP])
        tw = int(t_stats[tid, cv2.CC_STAT_WIDTH])
        th = int(t_stats[tid, cv2.CC_STAT_HEIGHT])
        if tw < int(0.18 * sw) or th < int(0.025 * sh):
            continue
        sub_joints = joints[ty : ty + th, tx : tx + tw]
        if int(np.count_nonzero(sub_joints)) < 4:
            continue

        t_pdf = transform.prep_bbox_to_pdf(
            tx * inv_scale_x,
            ty * inv_scale_y,
            (tx + tw) * inv_scale_x,
            (ty + th) * inv_scale_y,
        )
        table_boxes_pdf.append(t_pdf)

        # Extract interior cells inside this table grid
        sub_grid = (t_labels[ty : ty + th, tx : tx + tw] == tid).astype(np.uint8) * 255
        interior = cv2.bitwise_not(sub_grid)
        nc, _, c_stats, _ = cv2.connectedComponentsWithStats(interior, connectivity=4)
        for cid in range(1, nc):
            cx = int(c_stats[cid, cv2.CC_STAT_LEFT])
            cy = int(c_stats[cid, cv2.CC_STAT_TOP])
            cw = int(c_stats[cid, cv2.CC_STAT_WIDTH])
            ch = int(c_stats[cid, cv2.CC_STAT_HEIGHT])
            # Ignore outer frame background touching all 4 sides or tiny 2px artifacts
            if cw < 10 or ch < 6:
                continue
            if cx == 0 and cy == 0 and cw == tw and ch == th:
                continue
            if cw > int(0.98 * tw) and ch > int(0.95 * th):
                continue
            c_pdf = transform.prep_bbox_to_pdf(
                (tx + cx) * inv_scale_x,
                (ty + cy) * inv_scale_y,
                (tx + cx + cw) * inv_scale_x,
                (ty + cy + ch) * inv_scale_y,
            )
            cell_boxes_pdf.append((c_pdf[0], c_pdf[1], c_pdf[2], c_pdf[3]))

    return DetectedTableGrid(table_bboxes_pdf=table_boxes_pdf, cell_bboxes_pdf=cell_boxes_pdf)


def mark_table_words(
    lines: list[OCRLine],
    grid: DetectedTableGrid,
    page_width: float,
) -> int:
    """Tag words located inside ruled table cells or borderless columnar table rows.

    Returns total count of words marked with in_table_cell=True.
    """
    marked = 0

    # 1. Ruled table cells & ruled table bboxes
    for line in lines:
        for w in line.words:
            wa = max(1e-6, bbox_area(w.bbox))
            best_cell = None
            best_cov = 0.0
            for cb in grid.cell_bboxes_pdf:
                cov = bbox_intersection_area(w.bbox, cb) / wa
                if cov > best_cov:
                    best_cov = cov
                    best_cell = cb
            if best_cell is not None and best_cov >= 0.45:
                w.in_table_cell = True
                w.table_cell_bbox = best_cell
                marked += 1
                continue
            for tb in grid.table_bboxes_pdf:
                if bbox_intersection_area(w.bbox, tb) / wa >= 0.55:
                    w.in_table_cell = True
                    marked += 1
                    break

    # 2. Borderless multi-column table detection via aligned wide horizontal word gaps
    # Collect word-to-word horizontal gaps across the page to calibrate normal word spacing
    all_gaps: list[float] = []
    for line in lines:
        if len(line.words) >= 2:
            for a, b in zip(line.words, line.words[1:]):
                g = b.bbox[0] - a.bbox[2]
                if 0.3 <= g <= 40.0:
                    all_gaps.append(g)
    med_gap = float(np.median(all_gaps)) if all_gaps else 4.0
    col_gap_thresh = max(14.0, 2.6 * med_gap, 0.025 * max(100.0, page_width))

    line_col_gaps: list[list[tuple[float, float]]] = []
    header_like: list[bool] = []
    for line in lines:
        gaps_here: list[tuple[float, float]] = []
        if len(line.words) >= 2:
            for a, b in zip(line.words, line.words[1:]):
                if (b.bbox[0] - a.bbox[2]) >= col_gap_thresh:
                    gaps_here.append((a.bbox[2], b.bbox[0]))
        line_col_gaps.append(gaps_here)
        toks = [w.text.strip(".,:;()[]{}").casefold() for w in line.words if w.text.strip()]
        hdr_hits = sum(1 for t in toks if t in _TABLE_HEADER_TOKENS)
        header_like.append(len(gaps_here) >= 1 and hdr_hits >= 2)

    n = len(lines)
    borderless_row = [False] * n
    for i in range(n):
        if header_like[i]:
            borderless_row[i] = True
        if not line_col_gaps[i]:
            continue
        # Check adjacent lines (within +-2 lines and reasonable vertical distance) for vertically aligned column gaps
        for j in range(max(0, i - 2), min(n, i + 3)):
            if i == j or not line_col_gaps[j]:
                continue
            if abs(lines[i].bbox[1] - lines[j].bbox[1]) > 55.0:
                continue
            aligned = any(
                min(g1[1], g2[1]) - max(g1[0], g2[0]) >= 2.0
                for g1 in line_col_gaps[i]
                for g2 in line_col_gaps[j]
            )
            if aligned and (len(line_col_gaps[i]) >= 2 or len(line_col_gaps[j]) >= 2 or header_like[i] or header_like[j]):
                borderless_row[i] = True
                borderless_row[j] = True

    for idx, is_tbl in enumerate(borderless_row):
        if not is_tbl:
            continue
        for w in lines[idx].words:
            if not w.in_table_cell:
                w.in_table_cell = True
                marked += 1

    return marked


def strip_tables_on_page(
    prep_gray: np.ndarray,
    grid: DetectedTableGrid,
    transform: PageTransform,
) -> np.ndarray:
    """Strip long horizontal/vertical border rules inside detected ruled table regions before full-page OCR."""
    if not grid.table_bboxes_pdf:
        return prep_gray
    out = prep_gray.copy()
    ih, iw = out.shape[:2]
    for tb in grid.table_bboxes_pdf:
        x0, y0, x1, y1 = transform.pdf_bbox_to_prep_px(tb, iw, ih, pad_px=4)
        if x1 - x0 >= 16 and y1 - y0 >= 12:
            out[y0:y1, x0:x1] = strip_crop_border_rules(out[y0:y1, x0:x1])
    return out


def _rule_components_with_structure(
    rule_mask: np.ndarray,
    joints: np.ndarray,
    *,
    horizontal: bool,
) -> np.ndarray:
    """Keep only rule components that behave like table rules: they meet a perpendicular rule (a grid joint)
    or run into the crop edge along their own axis. An isolated straight glyph stroke (a minus sign, a digit
    '1', an 'l') does neither and is therefore never treated as a rule, whatever its length."""
    n_cc, labels, stats, _ = cv2.connectedComponentsWithStats(rule_mask, connectivity=8)
    if n_cc <= 1:
        return rule_mask
    h, w = rule_mask.shape[:2]
    keep = np.zeros(n_cc, dtype=bool)
    joint_labels = np.unique(labels[(joints > 0) & (rule_mask > 0)])
    keep[joint_labels[joint_labels > 0]] = True
    for cid in range(1, n_cc):
        if keep[cid]:
            continue
        x = int(stats[cid, cv2.CC_STAT_LEFT])
        y = int(stats[cid, cv2.CC_STAT_TOP])
        cw = int(stats[cid, cv2.CC_STAT_WIDTH])
        ch = int(stats[cid, cv2.CC_STAT_HEIGHT])
        # Without a perpendicular joint, a component is a border rule ONLY if it spans the crop from edge to edge;
        # a minus sign or '1' touching or near one crop edge stops well short of the opposite edge!
        if horizontal:
            keep[cid] = x <= 3 and (x + cw) >= w - 3 and cw >= int(0.88 * w)
        else:
            keep[cid] = y <= 3 and (y + ch) >= h - 3 and ch >= int(0.88 * h)
    return (keep[labels] * 255).astype(np.uint8)


def strip_crop_border_rules(crop_gray: np.ndarray, *, min_span_ratio: float = 0.45) -> np.ndarray:
    """Remove long horizontal/vertical cell border lines from a crop without erasing intersecting glyph strokes."""
    h, w = crop_gray.shape[:2]
    if h < 12 or w < 16:
        return crop_gray

    _, bw = cv2.threshold(crop_gray, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    hk = cv2.getStructuringElement(cv2.MORPH_RECT, (max(18, int(min_span_ratio * w)), 1))
    vk = cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(16, int(min_span_ratio * h))))
    h_rules = cv2.morphologyEx(bw, cv2.MORPH_OPEN, hk)
    v_rules = cv2.morphologyEx(bw, cv2.MORPH_OPEN, vk)

    if np.count_nonzero(h_rules) == 0 and np.count_nonzero(v_rules) == 0:
        return crop_gray

    # A grid joint is a pixel where a horizontal and a vertical rule really cross or meet (1 px tolerance),
    # so two neighbouring glyph strokes a few pixels apart ("-1") never form a joint.
    joints = cv2.dilate(
        cv2.bitwise_and(h_rules, cv2.dilate(v_rules, np.ones((3, 3), np.uint8))),
        np.ones((3, 3), np.uint8),
    )
    h_rules = _rule_components_with_structure(h_rules, joints, horizontal=True)
    v_rules = _rule_components_with_structure(v_rules, joints, horizontal=False)
    if np.count_nonzero(h_rules) == 0 and np.count_nonzero(v_rules) == 0:
        return crop_gray

    rules = cv2.bitwise_or(
        cv2.dilate(h_rules, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 3))),
        cv2.dilate(v_rules, cv2.getStructuringElement(cv2.MORPH_RECT, (3, 1))),
    )
    # Protect character strokes and nearby diacritic dots crossing or grazing a rule line
    non_rule_ink = cv2.bitwise_and(bw, cv2.bitwise_not(rules))
    bridge_v = cv2.dilate(non_rule_ink, cv2.getStructuringElement(cv2.MORPH_RECT, (1, 5)))
    bridge_h = cv2.dilate(non_rule_ink, cv2.getStructuringElement(cv2.MORPH_RECT, (5, 1)))
    erase_mask = (rules > 0) & ~(
        ((h_rules > 0) & (bridge_v > 0)) | ((v_rules > 0) & (bridge_h > 0))
    )
    out = crop_gray.copy()
    bg_val = int(np.percentile(crop_gray, 90))
    out[erase_mask] = max(242, bg_val)
    return out
