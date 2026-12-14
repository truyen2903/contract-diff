"""Unified PDF-point coordinate geometry in the unrotated CropBox space of OCR-INTERFACE.md.

Target coordinate space:
  - Units: PDF points (1 pt = 1/72 inch)
  - Space: Unrotated effective CropBox (intersected with MediaBox), width = cx1 - cx0, height = cy1 - cy0
  - Origin: top-left (0, 0) of the unrotated CropBox
  - Bounding box: [x0, top, x1, bottom] with 0 <= x0 <= x1 <= width, 0 <= top <= bottom <= height
  - `rotation` reports the PDF `/Rotate` metadata (0, 90, 180, 270).
  - Any recognition-time orientation (90/180/270 CW), deskew rotation, or crop/upscale/padding
    is inverted back to this unified unrotated CropBox space.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
import cv2
import numpy as np
from pdfminer.pdftypes import resolve1


@dataclass(frozen=True, slots=True)
class ScanCropFrame:
    """Effective PDF crop in canvas units and its physical point scale."""

    crop: tuple[float, float, float, float]
    rotation: int
    user_unit: float

    @property
    def width_pt(self) -> float:
        return (self.crop[2] - self.crop[0]) * self.user_unit

    @property
    def height_pt(self) -> float:
        return (self.crop[3] - self.crop[1]) * self.user_unit


def scan_crop_frame(selected) -> ScanCropFrame:
    """Validate the selected page's frame before any scan-only raster read."""
    from app.core.scan_ocr_config import MAX_OCR_GEOMETRY_EXTENT
    from app.extractors.ocr.limits import OCRRenderError, OCRResourceLimitError

    attrs = selected.page_obj.attrs

    def rectangle(value):
        rect = resolve1(value)
        if not isinstance(rect, (list, tuple)) or len(rect) != 4:
            raise OCRRenderError("Invalid PDF page box")
        coordinates = tuple(resolve1(item) for item in rect)
        if any(type(item) not in (float, int) or not math.isfinite(item) for item in coordinates):
            raise OCRRenderError("Invalid PDF page box")
        x0, y0, x1, y1 = coordinates
        return min(x0, x1), min(y0, y1), max(x0, x1), max(y0, y1)

    media = rectangle(attrs.get("MediaBox"))
    crop = rectangle(attrs.get("CropBox", media))
    effective = (
        max(media[0], crop[0]), max(media[1], crop[1]),
        min(media[2], crop[2]), min(media[3], crop[3]),
    )
    rotate = resolve1(attrs.get("Rotate", 0))
    unit = resolve1(attrs.get("UserUnit", 1))
    if (type(rotate) is not int or rotate % 90 or type(unit) not in (int, float)
            or not 0 < unit <= 75000):
        raise OCRRenderError("Invalid PDF page rotation or user unit")
    frame = ScanCropFrame(effective, rotate % 360, float(unit))
    if min(frame.width_pt, frame.height_pt) <= 0:
        raise OCRRenderError("Empty PDF page crop")
    if max(frame.width_pt, frame.height_pt) > MAX_OCR_GEOMETRY_EXTENT:
        raise OCRResourceLimitError("PDF page geometry exceeds the scan limit")
    return frame


def scan_displayed_box(box, width: float, height: float, rotation: int):
    """Rotate a bounded OCR box once, with zero display offset and full precision."""
    x0, y0, x1, y1 = clamp_bbox(box, width, height)
    if rotation == 90:
        return height - y1, x0, height - y0, x1
    if rotation == 180:
        return width - x1, height - y1, width - x0, height - y0
    if rotation == 270:
        return y0, width - x1, y1, width - x0
    return x0, y0, x1, y1


def clamp_bbox(
    bbox: tuple[float, float, float, float] | list[float],
    width: float,
    height: float,
) -> list[float]:
    x0, top, x1, bottom = (float(v) for v in bbox[:4])
    if x0 > x1:
        x0, x1 = x1, x0
    if top > bottom:
        top, bottom = bottom, top
    x0 = max(0.0, min(width, x0))
    x1 = max(x0, min(width, x1))
    top = max(0.0, min(height, top))
    bottom = max(top, min(height, bottom))
    return [x0, top, x1, bottom]


def union_bboxes(bboxes: list[list[float] | tuple[float, float, float, float]]) -> list[float]:
    if not bboxes:
        return [0.0, 0.0, 0.0, 0.0]
    x0 = min(float(b[0]) for b in bboxes)
    top = min(float(b[1]) for b in bboxes)
    x1 = max(float(b[2]) for b in bboxes)
    bottom = max(float(b[3]) for b in bboxes)
    return [x0, top, x1, bottom]


def bbox_area(bbox: list[float] | tuple[float, float, float, float]) -> float:
    return max(0.0, float(bbox[2]) - float(bbox[0])) * max(0.0, float(bbox[3]) - float(bbox[1]))


def bbox_intersection_area(
    a: list[float] | tuple[float, float, float, float],
    b: list[float] | tuple[float, float, float, float],
) -> float:
    ix0 = max(float(a[0]), float(b[0]))
    itop = max(float(a[1]), float(b[1]))
    ix1 = min(float(a[2]), float(b[2]))
    ibottom = min(float(a[3]), float(b[3]))
    if ix1 <= ix0 or ibottom <= itop:
        return 0.0
    return (ix1 - ix0) * (ibottom - itop)


def bbox_iou(
    a: list[float] | tuple[float, float, float, float],
    b: list[float] | tuple[float, float, float, float],
) -> float:
    inter = bbox_intersection_area(a, b)
    if inter <= 0.0:
        return 0.0
    denom = bbox_area(a) + bbox_area(b) - inter
    return inter / denom if denom > 0.0 else 0.0


def horizontal_overlap_ratio(
    a: list[float] | tuple[float, float, float, float],
    b: list[float] | tuple[float, float, float, float],
) -> float:
    """Overlap width divided by min(width(a), width(b))."""
    ov = min(float(a[2]), float(b[2])) - max(float(a[0]), float(b[0]))
    if ov <= 0.0:
        return 0.0
    wa = max(1e-6, float(a[2]) - float(a[0]))
    wb = max(1e-6, float(b[2]) - float(b[0]))
    return ov / min(wa, wb)


def vertical_overlap_ratio(
    a: list[float] | tuple[float, float, float, float],
    b: list[float] | tuple[float, float, float, float],
) -> float:
    """Vertical overlap height divided by min(height(a), height(b))."""
    ov = min(float(a[3]), float(b[3])) - max(float(a[1]), float(b[1]))
    if ov <= 0.0:
        return 0.0
    ha = max(1e-6, float(a[3]) - float(a[1]))
    hb = max(1e-6, float(b[3]) - float(b[1]))
    return ov / min(ha, hb)


def plumber_point_from_user(pl_page, page_obj, x_user: float, y_user: float) -> tuple[float, float] | None:
    """Map a PDF user-space point to pdfplumber's (x, top) EXACTLY as pdfplumber does for its digital objects.

    pdfminer's ``PDFPageInterpreter.process_page`` applies the page CTM built from ``page.mediabox`` and
    ``page.rotate``; pdfplumber's ``Page.process_object`` then sets ``x = x_layout + mediabox[0]`` and
    ``top = (height - y_layout) + mediabox[1]`` (its own normalised, inverted MediaBox). Both steps are
    reproduced here, so OCR boxes land in the same frame as ``line_boxes`` / chars of the text layer,
    including nonzero MediaBox origins, CropBoxes and /Rotate.
    """
    try:
        x0, y0, x1, y1 = (float(v) for v in page_obj.mediabox[:4])
        rot = int(getattr(page_obj, "rotate", 0) or 0) % 360
        mb_x0, mb_top = float(pl_page.mediabox[0]), float(pl_page.mediabox[1])
        p_height = float(pl_page.height)
    except Exception:
        return None
    if rot == 90:
        a, b, c, d, e, f = 0.0, -1.0, 1.0, 0.0, -y0, x1
    elif rot == 180:
        a, b, c, d, e, f = -1.0, 0.0, 0.0, -1.0, x1, y1
    elif rot == 270:
        a, b, c, d, e, f = 0.0, 1.0, -1.0, 0.0, y1, -x0
    else:
        a, b, c, d, e, f = 1.0, 0.0, 0.0, 1.0, -x0, -y0
    x_layout = a * float(x_user) + c * float(y_user) + e
    y_layout = b * float(x_user) + d * float(y_user) + f
    return x_layout + mb_x0, (p_height - y_layout) + mb_top


def _unrotated_origin_in_displayed(unrot_w: float, unrot_h: float, rotation: int) -> tuple[float, float]:
    """Displayed (rotated) CropBox coordinates of the unrotated CropBox origin (inverse of displayed_point_to_unrotated)."""
    rot = int(rotation) % 360
    if rot == 90:
        return unrot_h, 0.0
    if rot == 180:
        return unrot_w, unrot_h
    if rot == 270:
        return 0.0, unrot_w
    return 0.0, 0.0


def _plumber_offsets(pl_page, page_obj, cx0: float, cy1: float, unrot_w: float, unrot_h: float,
                     rotation: int) -> tuple[float, float] | None:
    """Offsets such that pdfplumber (x, top) == displayed CropBox point + offset, for the unrotated CropBox frame
    whose origin (0, 0) is the user-space point (cx0, cy1) (top-left of the PDFium raster of the CropBox)."""
    rot = int(getattr(page_obj, "rotate", 0) or 0) % 360
    if rot != int(rotation) % 360:
        return None
    origin = plumber_point_from_user(pl_page, page_obj, cx0, cy1)
    if origin is None:
        return None
    disp_x, disp_y = _unrotated_origin_in_displayed(unrot_w, unrot_h, rot)
    return float(origin[0] - disp_x), float(origin[1] - disp_y)


def get_unrotated_cropbox_info(pl_page) -> tuple[float, float, int, float, float]:
    """Return (unrotated_width_pt, unrotated_height_pt, rotation_deg, disp_offset_x, disp_offset_y).

    ``pdfplumber (x, top) = displayed CropBox point + (disp_offset_x, disp_offset_y)``, in pdfplumber's exact
    digital convention (see ``plumber_point_from_user``).
    """
    raw_rot = int(getattr(pl_page, "rotation", 0) or 0) % 360
    if raw_rot not in (0, 90, 180, 270):
        raw_rot = (round(raw_rot / 90.0) * 90) % 360

    page_obj = getattr(pl_page, "page_obj", None)
    if page_obj is not None:
        mb = getattr(page_obj, "mediabox", None)
        cb = getattr(page_obj, "cropbox", None) or mb
        if mb is not None and cb is not None and len(mb) >= 4 and len(cb) >= 4:
            mx0, mx1 = min(float(mb[0]), float(mb[2])), max(float(mb[0]), float(mb[2]))
            my0, my1 = min(float(mb[1]), float(mb[3])), max(float(mb[1]), float(mb[3]))
            cx0_r, cx1_r = min(float(cb[0]), float(cb[2])), max(float(cb[0]), float(cb[2]))
            cy0_r, cy1_r = min(float(cb[1]), float(cb[3])), max(float(cb[1]), float(cb[3]))
            cx0 = max(mx0, cx0_r)
            cx1 = min(mx1, cx1_r)
            cy0 = max(my0, cy0_r)
            cy1 = min(my1, cy1_r)
            if cx1 > cx0 and cy1 > cy0:
                unrot_w, unrot_h = float(cx1 - cx0), float(cy1 - cy0)
                exact = _plumber_offsets(pl_page, page_obj, cx0, cy1, unrot_w, unrot_h, raw_rot)
                if exact is not None:
                    return unrot_w, unrot_h, raw_rot, exact[0], exact[1]
                m_left = cx0 - mx0
                m_right = mx1 - cx1
                m_bottom = cy0 - my0
                m_top = my1 - cy1
                if raw_rot == 0:
                    d_off_x, d_off_y = m_left, m_top
                elif raw_rot == 90:
                    d_off_x, d_off_y = m_bottom, m_left
                elif raw_rot == 180:
                    d_off_x, d_off_y = m_right, m_bottom
                else:
                    d_off_x, d_off_y = m_top, m_right
                return unrot_w, unrot_h, raw_rot, float(d_off_x), float(d_off_y)

    disp_w = float(pl_page.width)
    disp_h = float(pl_page.height)
    cb_fallback = getattr(pl_page, "cropbox", None) or getattr(pl_page, "bbox", (0.0, 0.0, disp_w, disp_h))
    if raw_rot in (90, 270):
        return disp_h, disp_w, raw_rot, float(cb_fallback[0]), float(cb_fallback[1])
    return disp_w, disp_h, raw_rot, float(cb_fallback[0]), float(cb_fallback[1])


def displayed_point_to_unrotated(
    dx: float,
    dy: float,
    unrotated_w: float,
    unrotated_h: float,
    rotation: int,
) -> tuple[float, float]:
    """Map a point (dx, dy) from displayed (rotated-by-/Rotate) CropBox top-left space back to unrotated CropBox space."""
    rot = int(rotation) % 360
    if rot == 0:
        return dx, dy
    if rot == 90:
        return dy, unrotated_h - dx
    if rot == 180:
        return unrotated_w - dx, unrotated_h - dy
    if rot == 270:
        return unrotated_w - dy, dx
    return dx, dy


def displayed_bbox_to_unrotated(
    disp_bbox: list[float] | tuple[float, float, float, float],
    unrotated_w: float,
    unrotated_h: float,
    rotation: int,
) -> list[float]:
    """Map [dx0, dtop, dx1, dbottom] from displayed CropBox space back to unrotated CropBox space."""
    rot = int(rotation) % 360
    if rot == 0:
        return clamp_bbox(disp_bbox, unrotated_w, unrotated_h)
    dx0, dy0, dx1, dy1 = (float(v) for v in disp_bbox[:4])
    pts = (
        displayed_point_to_unrotated(dx0, dy0, unrotated_w, unrotated_h, rot),
        displayed_point_to_unrotated(dx1, dy0, unrotated_w, unrotated_h, rot),
        displayed_point_to_unrotated(dx1, dy1, unrotated_w, unrotated_h, rot),
        displayed_point_to_unrotated(dx0, dy1, unrotated_w, unrotated_h, rot),
    )
    xs = [p[0] for p in pts]
    ys = [p[1] for p in pts]
    return clamp_bbox([min(xs), min(ys), max(xs), max(ys)], unrotated_w, unrotated_h)


def rotate_image_cw(img: np.ndarray, orient_deg: int) -> np.ndarray:
    """Rotate image clockwise by 0, 90, 180, or 270 degrees."""
    deg = int(orient_deg) % 360
    if deg == 0:
        return img
    if deg == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if deg == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if deg == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    raise ValueError(f"orient_deg must be a multiple of 90, got {orient_deg}")


def _forward_orient_point(x: float, y: float, raw_w: int, raw_h: int, orient_deg: int) -> tuple[float, float]:
    """Map continuous pixel coordinate (x, y) in raw (raw_w, raw_h) through CW rotation."""
    deg = int(orient_deg) % 360
    if deg == 0:
        return x, y
    if deg == 90:
        return float(raw_h) - y, x
    if deg == 180:
        return float(raw_w) - x, float(raw_h) - y
    if deg == 270:
        return y, float(raw_w) - x
    raise ValueError(f"Unsupported orient_deg={orient_deg}")


def _inverse_orient_point(x: float, y: float, raw_w: int, raw_h: int, orient_deg: int) -> tuple[float, float]:
    """Invert CW rotation back to continuous pixel coordinate in raw (raw_w, raw_h)."""
    deg = int(orient_deg) % 360
    if deg == 0:
        return x, y
    if deg == 90:
        return y, float(raw_h) - x
    if deg == 180:
        return float(raw_w) - x, float(raw_h) - y
    if deg == 270:
        return float(raw_w) - y, x
    raise ValueError(f"Unsupported orient_deg={orient_deg}")


@dataclass
class PageTransform:
    """Tracks exact invertible geometry from rendered/preprocessed pixels to unrotated CropBox PDF points."""

    pdf_width: float
    pdf_height: float
    raw_width_px: int
    raw_height_px: int
    orient_deg: int = 0
    deskew_matrix: np.ndarray | None = None
    deskew_inv_matrix: np.ndarray | None = None
    region_offset_x_px: float = 0.0
    region_offset_y_px: float = 0.0

    @property
    def oriented_size_px(self) -> tuple[int, int]:
        deg = int(self.orient_deg) % 360
        if deg in (90, 270):
            return self.raw_height_px, self.raw_width_px
        return self.raw_width_px, self.raw_height_px

    def with_deskew(self, angle_deg: float, width_px: int, height_px: int) -> tuple["PageTransform", np.ndarray]:
        """Build child transform + 2x3 affine matrix for cv2.warpAffine."""
        center = (width_px / 2.0, height_px / 2.0)
        mat = cv2.getRotationMatrix2D(center, float(angle_deg), 1.0)
        inv = cv2.invertAffineTransform(mat)
        updated = PageTransform(
            pdf_width=self.pdf_width,
            pdf_height=self.pdf_height,
            raw_width_px=self.raw_width_px,
            raw_height_px=self.raw_height_px,
            orient_deg=self.orient_deg,
            deskew_matrix=mat,
            deskew_inv_matrix=inv,
            region_offset_x_px=self.region_offset_x_px,
            region_offset_y_px=self.region_offset_y_px,
        )
        return updated, mat

    def prep_point_to_pdf(self, x_px: float, y_px: float) -> tuple[float, float]:
        """Map a pixel point in preprocessed image space back to unrotated CropBox PDF points."""
        x, y = float(x_px), float(y_px)
        if self.deskew_inv_matrix is not None:
            m = self.deskew_inv_matrix
            x, y = (
                float(m[0, 0]) * x + float(m[0, 1]) * y + float(m[0, 2]),
                float(m[1, 0]) * x + float(m[1, 1]) * y + float(m[1, 2]),
            )
        if self.orient_deg % 360 != 0:
            x, y = _inverse_orient_point(x, y, self.raw_width_px, self.raw_height_px, self.orient_deg)
        x += self.region_offset_x_px
        y += self.region_offset_y_px
        pdf_x = x * (self.pdf_width / max(1, self.raw_width_px))
        pdf_y = y * (self.pdf_height / max(1, self.raw_height_px))
        return pdf_x, pdf_y

    def pdf_point_to_prep(self, pdf_x: float, pdf_y: float) -> tuple[float, float]:
        """Forward map an unrotated CropBox PDF point into preprocessed image pixel coordinates."""
        rx = (float(pdf_x) / max(1e-6, self.pdf_width)) * self.raw_width_px - self.region_offset_x_px
        ry = (float(pdf_y) / max(1e-6, self.pdf_height)) * self.raw_height_px - self.region_offset_y_px
        x, y = _forward_orient_point(rx, ry, self.raw_width_px, self.raw_height_px, self.orient_deg)
        if self.deskew_matrix is not None:
            m = self.deskew_matrix
            x, y = (
                float(m[0, 0]) * x + float(m[0, 1]) * y + float(m[0, 2]),
                float(m[1, 0]) * x + float(m[1, 1]) * y + float(m[1, 2]),
            )
        return x, y

    def prep_bbox_to_pdf(
        self,
        left_px: float,
        top_px: float,
        right_px: float,
        bottom_px: float,
    ) -> list[float]:
        """Map an axis-aligned pixel box in preprocessed image space back to unrotated CropBox PDF points."""
        corners = (
            self.prep_point_to_pdf(left_px, top_px),
            self.prep_point_to_pdf(right_px, top_px),
            self.prep_point_to_pdf(right_px, bottom_px),
            self.prep_point_to_pdf(left_px, bottom_px),
        )
        xs = [pt[0] for pt in corners]
        ys = [pt[1] for pt in corners]
        return clamp_bbox([min(xs), min(ys), max(xs), max(ys)], self.pdf_width, self.pdf_height)

    def pdf_bbox_to_prep_px(
        self,
        pdf_bbox: list[float] | tuple[float, float, float, float],
        img_w: int,
        img_h: int,
        pad_px: int = 0,
    ) -> tuple[int, int, int, int]:
        """Forward map a PDF bbox to integer pixel crop bounds [x0, y0, x1, y1] in preprocessed image."""
        x0, top, x1, bottom = (float(v) for v in pdf_bbox[:4])
        corners = (
            self.pdf_point_to_prep(x0, top),
            self.pdf_point_to_prep(x1, top),
            self.pdf_point_to_prep(x1, bottom),
            self.pdf_point_to_prep(x0, bottom),
        )
        xs = [pt[0] for pt in corners]
        ys = [pt[1] for pt in corners]
        cx0 = max(0, int(math.floor(min(xs))) - pad_px)
        cy0 = max(0, int(math.floor(min(ys))) - pad_px)
        cx1 = min(img_w, int(math.ceil(max(xs))) + pad_px)
        cy1 = min(img_h, int(math.ceil(max(ys))) + pad_px)
        if cx1 <= cx0:
            cx1 = min(img_w, cx0 + 1)
        if cy1 <= cy0:
            cy1 = min(img_h, cy0 + 1)
        return cx0, cy0, cx1, cy1


@dataclass(slots=True)
class CropTransform:
    """Maps coordinates from a padded, scaled sub-crop back through parent PageTransform to PDF points."""

    parent: PageTransform
    crop_x0_px: float
    crop_y0_px: float
    scale_x: float = 1.0
    scale_y: float = 1.0
    pad_left_px: int = 0
    pad_top_px: int = 0

    def crop_bbox_to_pdf(
        self,
        left_px: float,
        top_px: float,
        right_px: float,
        bottom_px: float,
    ) -> list[float]:
        px0 = self.crop_x0_px + (float(left_px) - self.pad_left_px) / max(1e-6, self.scale_x)
        py0 = self.crop_y0_px + (float(top_px) - self.pad_top_px) / max(1e-6, self.scale_y)
        px1 = self.crop_x0_px + (float(right_px) - self.pad_left_px) / max(1e-6, self.scale_x)
        py1 = self.crop_y0_px + (float(bottom_px) - self.pad_top_px) / max(1e-6, self.scale_y)
        return self.parent.prep_bbox_to_pdf(px0, py0, px1, py1)
