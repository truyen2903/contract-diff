"""Lean PDFium render child (run as ``python -I <this file>``; imports only numpy and pypdfium2).

Started by ``render._RenderWorkerClient`` for ONE request at a time under the containment of
``app/extractors/ocr/sandbox.py`` (RLIMIT_AS / RLIMIT_CPU / PR_SET_PDEATHSIG). It deliberately does not import
the ``app`` package (no OpenCV, no pdfminer), which keeps its address space small enough to fit the per-child cap.

Frame protocol (same as ``render._worker_main``):
  request : >I len, JSON {page_index, target_dpi, max_pixels, expected_width_pt, expected_height_pt,
                          optional scan_frame and preview},
            >I len, PDF bytes
  response: >I len, JSON {ok, h, w, effective_dpi, dpi_clamped, pdf_width, pdf_height, rotation},
            h*w gray bytes or h*w*3 RGB bytes for preview
            or >I len, JSON {ok: false, err_type, msg}
"""

import json
import math
import struct
import sys

import numpy as np
import pypdfium2 as pdfium


class OCRResourceLimitError(Exception):
    pass


def clamp_dpi_for_pixel_cap(width_pt, height_pt, target_dpi, max_pixels):
    """Identical arithmetic to app.extractors.ocr.limits.clamp_dpi_for_pixel_cap."""
    if width_pt <= 0 or height_pt <= 0:
        raise ValueError(f"Invalid PDF page dimensions: {width_pt}x{height_pt}")
    if max_pixels <= 0:
        raise OCRResourceLimitError("max_page_pixels must be positive")
    scale = target_dpi / 72.0
    est_w = max(1.0, math.ceil(width_pt * scale))
    est_h = max(1.0, math.ceil(height_pt * scale))
    if est_w * est_h <= max_pixels:
        return int(target_dpi), False
    max_scale = math.sqrt(max_pixels / (width_pt * height_pt))
    clamped_dpi = max(36, int(math.floor(max_scale * 72.0)))
    while clamped_dpi > 36:
        s = clamped_dpi / 72.0
        if math.ceil(width_pt * s) * math.ceil(height_pt * s) <= max_pixels:
            break
        clamped_dpi -= 1
    if math.ceil(width_pt * (clamped_dpi / 72.0)) * math.ceil(height_pt * (clamped_dpi / 72.0)) > max_pixels:
        raise OCRResourceLimitError(
            f"Page {width_pt:.1f}x{height_pt:.1f} pt exceeds pixel cap {max_pixels} even at minimum DPI"
        )
    return clamped_dpi, True


def _to_gray(arr):
    if arr.ndim == 2:
        return np.array(arr, dtype=np.uint8, copy=True)
    if arr.shape[2] == 1:
        return np.ascontiguousarray(arr[:, :, 0], dtype=np.uint8)
    # BGR(A) -> gray with OpenCV's integer weights (0.114 B + 0.587 G + 0.299 R, rounded)
    b = arr[:, :, 0].astype(np.uint32)
    g = arr[:, :, 1].astype(np.uint32)
    r = arr[:, :, 2].astype(np.uint32)
    return ((b * 1868 + g * 9617 + r * 4899 + 8192) >> 14).astype(np.uint8)


def _scan_scale(page, req, rotation, width, height):
    frame = req["scan_frame"]
    # PDFium stores page box coordinates as float32. Round the preflight
    # endpoints before taking their difference, including for offset crops.
    crop = struct.unpack(">4f", struct.pack(">4f", *frame["crop"]))
    canvas_w, canvas_h = crop[2] - crop[0], crop[3] - crop[1]
    unit = frame["user_unit"]
    if rotation != frame["rotation"] or any(
        not math.isclose(actual, expected, rel_tol=0, abs_tol=.001)
        for actual, expected in zip(page.get_bbox(), crop)
    ) or any(
        not math.isclose(actual, expected, rel_tol=1e-6, abs_tol=.001)
        for actual, expected in ((width, canvas_w), (height, canvas_h))
    ):
        raise ValueError("PDF renderer disagrees with the preflighted crop frame")
    dpi = req["target_dpi"]
    cap = req["max_pixels"]
    if req.get("preview"):
        # Fit the full page, including extreme aspect ratios, before allocating a bitmap.
        scale = min(dpi * unit / 72, math.sqrt(cap / (width * height)), cap / max(width, height))
        while math.ceil(width * scale) * math.ceil(height * scale) > cap:
            scale *= .95
        return scale, dpi, scale < dpi * unit / 72
    effective, clamped = clamp_dpi_for_pixel_cap(width * unit, height * unit, dpi, cap)
    scale = effective * unit / 72
    if math.ceil(width * scale) * math.ceil(height * scale) > cap:
        raise OCRResourceLimitError("PDF renderer would exceed the pixel limit")
    return scale, effective, clamped


def render(pdf_bytes, req):
    doc = pdfium.PdfDocument(pdf_bytes)
    page = bitmap = None
    try:
        page = doc[int(req["page_index"])]
        raw_rot = int(page.get_rotation() or 0) % 360
        if raw_rot not in (0, 90, 180, 270):
            raw_rot = (round(raw_rot / 90.0) * 90) % 360
        disp_w, disp_h = page.get_size()
        unrot_w = float(disp_h) if raw_rot in (90, 270) else float(disp_w)
        unrot_h = float(disp_w) if raw_rot in (90, 270) else float(disp_h)
        exp_w, exp_h = req.get("expected_width_pt"), req.get("expected_height_pt")
        width_pt = float(exp_w if exp_w is not None else unrot_w)
        height_pt = float(exp_h if exp_h is not None else unrot_h)
        preview = req.get("preview", False)
        if "scan_frame" in req:
            if min(unrot_w, unrot_h) <= 0 or not all(map(math.isfinite, (unrot_w, unrot_h))):
                raise ValueError("Invalid PDFium page size")
            scale, eff_dpi, clamped = _scan_scale(page, req, raw_rot, unrot_w, unrot_h)
        else:
            eff_dpi, clamped = clamp_dpi_for_pixel_cap(width_pt, height_pt, int(req["target_dpi"]), int(req["max_pixels"]))
            scale = eff_dpi / 72.0
        bitmap = page.render(scale=scale, rotation=0, grayscale=not preview, rev_byteorder=preview,
                             fill_color=(255, 255, 255, 255))
        pixels = np.array(bitmap.to_numpy()[:, :, :3], copy=True, order="C") if preview else _to_gray(bitmap.to_numpy())
        if raw_rot and not preview:
            # back to the unrotated page: rotate clockwise by (360 - raw_rot) == np.rot90 with k = raw_rot / 90
            pixels = np.ascontiguousarray(np.rot90(pixels, k=raw_rot // 90))
        meta = {"ok": True, "h": int(pixels.shape[0]), "w": int(pixels.shape[1]), "effective_dpi": int(eff_dpi),
                "dpi_clamped": bool(clamped), "pdf_width": width_pt, "pdf_height": height_pt, "rotation": raw_rot}
        return meta, pixels
    finally:
        for handle in (bitmap, page, doc):
            if handle is not None and hasattr(handle, "close"):
                try:
                    handle.close()
                except Exception:
                    pass


def _read_exact(stream, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def main():
    in_buf, out_buf = sys.stdin.buffer, sys.stdout.buffer
    while True:
        lb = _read_exact(in_buf, 4)
        if lb is None:
            return 0
        payload = _read_exact(in_buf, struct.unpack(">I", lb)[0])
        plb = _read_exact(in_buf, 4) if payload is not None else None
        pdf_bytes = _read_exact(in_buf, struct.unpack(">I", plb)[0]) if plb is not None else None
        if payload is None or pdf_bytes is None:
            return 0
        try:
            meta, gray = render(pdf_bytes, json.loads(payload.decode("utf-8")))
            meta_bytes = json.dumps(meta).encode("utf-8")
            out_buf.write(struct.pack(">I", len(meta_bytes)) + meta_bytes)
            out_buf.write(memoryview(gray).cast("B"))
        except Exception as exc:  # MemoryError inside RLIMIT_AS included
            meta_bytes = json.dumps({"ok": False, "err_type": type(exc).__name__, "msg": str(exc)[:400]}).encode("utf-8")
            out_buf.write(struct.pack(">I", len(meta_bytes)) + meta_bytes)
        out_buf.flush()


if __name__ == "__main__":
    raise SystemExit(main())
