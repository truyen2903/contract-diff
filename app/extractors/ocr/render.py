"""Grayscale PDF page rendering via killable subprocess worker with zero cross-document state & complete pixel accounting."""

from __future__ import annotations

import atexit
from dataclasses import asdict, dataclass
import json
import os
import select
import struct
import subprocess
import sys
import threading
import time

import cv2
import numpy as np
from pdfminer.pdfinterp import PDFContentParser
from pdfminer.pdftypes import PDFStream, dict_value, int_value, list_value, resolve1, stream_value
from pdfminer.psparser import PSEOF, PSKeyword, PSLiteral, keyword_name, literal_name
import pypdfium2 as pdfium

from app.extractors.ocr import sandbox
from app.extractors.ocr.geometry import ScanCropFrame, rotate_image_cw, scan_crop_frame
from app.extractors.ocr.limits import (
    DEFAULT_MAX_PAGE_PIXELS,
    OCRInvalidPDFError,
    OCRRenderError,
    OCRResourceLimitError,
    OCRTimeoutError,
    clamp_dpi_for_pixel_cap,
)


@dataclass(slots=True)
class RenderedPage:
    gray: np.ndarray
    effective_dpi: int
    dpi_clamped: bool
    pdf_width: float
    pdf_height: float
    rotation: int


@dataclass(slots=True)
class PDFBytesDocument:
    """In-memory PDF byte snapshot — holds zero file-path references or cross-document state."""

    pdf_bytes: bytes
    scan_frame: ScanCropFrame | None = None

    def close(self) -> None:
        return None


def open_pdfium_document(pdf_source: str | os.PathLike | bytes) -> PDFBytesDocument:
    if isinstance(pdf_source, (bytes, bytearray)):
        data = bytes(pdf_source)
    else:
        try:
            with open(pdf_source, "rb") as fh:
                data = fh.read()
        except Exception as exc:
            raise OCRInvalidPDFError(f"Unable to read PDF bytes: {exc}") from exc
    if not data or b"%PDF-" not in data[:1024]:
        raise OCRInvalidPDFError("Invalid PDF header")
    return PDFBytesDocument(pdf_bytes=data)


def unregister_pdfium_document(_doc: object = None) -> None:
    return None


def _subtype_name(val) -> str:
    return literal_name(val) if isinstance(val, PSLiteral) else str(val or "")


def _attrs_pixel_area(attrs: dict) -> int:
    try:
        w = max(0, int_value(resolve1(attrs.get("Width", attrs.get("W", 0)))))
        h = max(0, int_value(resolve1(attrs.get("Height", attrs.get("H", 0)))))
        return w * h
    except Exception:
        return 0


def count_pdfminer_page_image_pixels(pl_page) -> int:
    """Sum declared `Width * Height` across all reachable XObject images, masks, alternates, forms, patterns & inline images."""
    page_obj = getattr(pl_page, "page_obj", None)
    if page_obj is None:
        return 0

    visited_streams: set[int] = set()
    visited_dicts: set[int] = set()
    content_streams: list[PDFStream] = []
    seen_content_ids: set[int] = set()
    total_px = 0

    def _queue_content(obj) -> None:
        if obj is None:
            return
        raw = resolve1(obj)
        for item in (raw if isinstance(raw, (list, tuple)) else [raw]):
            try:
                st = stream_value(item)
            except Exception:
                continue
            cid = st.objid if st.objid is not None else id(st)
            if cid not in seen_content_ids:
                seen_content_ids.add(cid)
                content_streams.append(st)

    def _walk_image_stream(stream: PDFStream, depth: int) -> None:
        nonlocal total_px
        sid = stream.objid if stream.objid is not None else id(stream)
        if depth > 20 or sid in visited_streams:
            return
        visited_streams.add(sid)
        attrs = stream.attrs or {}
        total_px += _attrs_pixel_area(attrs)
        for mask_key in ("SMask", "Mask"):
            if mask_key in attrs:
                try:
                    m_obj = resolve1(attrs[mask_key])
                    if isinstance(m_obj, PDFStream):
                        _walk_image_stream(m_obj, depth + 1)
                except Exception:
                    pass
        if "Alternates" in attrs:
            try:
                for alt in list_value(attrs["Alternates"]):
                    im = resolve1(dict_value(alt).get("Image"))
                    if isinstance(im, PDFStream):
                        _walk_image_stream(im, depth + 1)
            except Exception:
                pass

    def _walk_resources(res_obj, depth: int) -> None:
        if res_obj is None or depth > 20:
            return
        try:
            res = dict_value(res_obj)
        except Exception:
            return
        if id(res) in visited_dicts:
            return
        visited_dicts.add(id(res))

        for xref in (dict_value(res["XObject"]).values() if "XObject" in res else ()):
            try:
                xstream = resolve1(xref)
                if not isinstance(xstream, PDFStream):
                    continue
                st = _subtype_name(resolve1(xstream.attrs.get("Subtype")))
                if st == "Image" or bool(resolve1(xstream.attrs.get("ImageMask"))):
                    _walk_image_stream(xstream, depth + 1)
                elif st == "Form":
                    _queue_content(xstream)
                    _walk_resources(xstream.attrs.get("Resources"), depth + 1)
            except Exception:
                continue

        for pref in (dict_value(res["Pattern"]).values() if "Pattern" in res else ()):
            try:
                pobj = resolve1(pref)
                if isinstance(pobj, PDFStream):
                    _queue_content(pobj)
                    _walk_resources(pobj.attrs.get("Resources"), depth + 1)
                elif isinstance(pobj, dict):
                    _walk_resources(pobj.get("Resources"), depth + 1)
            except Exception:
                continue

        for eref in (dict_value(res["ExtGState"]).values() if "ExtGState" in res else ()):
            try:
                sm = resolve1(dict_value(eref).get("SMask"))
                if isinstance(sm, dict):
                    g_form = resolve1(sm.get("G"))
                    if isinstance(g_form, PDFStream):
                        _queue_content(g_form)
                        _walk_resources(g_form.attrs.get("Resources"), depth + 1)
            except Exception:
                continue

    _queue_content(getattr(page_obj, "contents", None) or page_obj.attrs.get("Contents"))
    _walk_resources(getattr(page_obj, "resources", None) or page_obj.attrs.get("Resources"), 0)

    for c_stream in content_streams:
        try:
            parser = PDFContentParser([c_stream])
        except Exception:
            continue
        prev_obj = None
        while True:
            try:
                _, obj = parser.nextobject()
            except (PSEOF, Exception):
                break
            if isinstance(obj, PDFStream):
                _walk_image_stream(obj, 1)
            elif isinstance(obj, PSKeyword) and keyword_name(obj) == "EI":
                if isinstance(prev_obj, tuple) and prev_obj and isinstance(prev_obj[0], dict):
                    total_px += _attrs_pixel_area(prev_obj[0])
                elif isinstance(prev_obj, dict):
                    total_px += _attrs_pixel_area(prev_obj)
            prev_obj = obj

    return total_px


def _render_pdfium_in_process(
    pdf_doc: pdfium.PdfDocument,
    page_index: int,
    target_dpi: int = 300,
    max_pixels: int = DEFAULT_MAX_PAGE_PIXELS,
    expected_width_pt: float | None = None,
    expected_height_pt: float | None = None,
) -> RenderedPage:
    page = None
    bitmap = None
    try:
        try:
            page = pdf_doc[page_index]
        except Exception as exc:
            raise OCRRenderError(f"Failed to load PDF page {page_index + 1}: {exc}") from exc
        raw_rot = int(page.get_rotation() or 0) % 360
        if raw_rot not in (0, 90, 180, 270):
            raw_rot = (round(raw_rot / 90.0) * 90) % 360
        disp_w, disp_h = page.get_size()
        unrot_w = float(disp_h) if raw_rot in (90, 270) else float(disp_w)
        unrot_h = float(disp_w) if raw_rot in (90, 270) else float(disp_h)
        width_pt = float(expected_width_pt if expected_width_pt is not None else unrot_w)
        height_pt = float(expected_height_pt if expected_height_pt is not None else unrot_h)

        eff_dpi, clamped = clamp_dpi_for_pixel_cap(width_pt, height_pt, target_dpi, max_pixels=max_pixels)
        bitmap = page.render(scale=eff_dpi / 72.0, rotation=0, grayscale=True, fill_color=(255, 255, 255, 255))
        arr = bitmap.to_numpy()
        if arr.ndim == 3:
            gray = (
                np.ascontiguousarray(arr[:, :, 0], dtype=np.uint8)
                if arr.shape[2] == 1
                else cv2.cvtColor(arr, cv2.COLOR_BGRA2GRAY if arr.shape[2] == 4 else cv2.COLOR_BGR2GRAY)
            )
        else:
            gray = np.array(arr, dtype=np.uint8, copy=True)
        if raw_rot != 0:
            gray = rotate_image_cw(gray, (360 - raw_rot) % 360)
        return RenderedPage(gray=gray, effective_dpi=eff_dpi, dpi_clamped=clamped, pdf_width=width_pt, pdf_height=height_pt, rotation=raw_rot)
    finally:
        for handle in (bitmap, page):
            if handle is not None and hasattr(handle, "close"):
                try:
                    handle.close()
                except Exception:
                    pass


_RENDER_CHILD_SCRIPT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "_render_child.py")


class _RenderWorkerClient:
    """One-shot killable PDFium child per render call (document open, page load, render) under hard deadlines.

    The child is contained by ``sandbox``: it holds the single OCR child slot for its whole life, runs under its
    own RLIMIT_AS (worker RSS + transfer reserve + cap <= worker budget), RLIMIT_CPU and PR_SET_PDEATHSIG, and is
    killed and reaped when the call ends -- no idle render process outlives a call.
    """

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._proc: subprocess.Popen | None = None
        self._spawn_limits: tuple[int | None, int | None, int, int] = (None, None, 0, 0)

    def _ensure_started(self) -> subprocess.Popen:
        if self._proc is not None and self._proc.poll() is None:
            return self._proc
        as_bytes, cpu_s, rss, reserve = self._spawn_limits
        self._proc = sandbox.contained_popen(
            [sys.executable, "-I", _RENDER_CHILD_SCRIPT],
            as_bytes=as_bytes, cpu_seconds=cpu_s, rss_at_spawn=rss, reserve_bytes=reserve,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        )
        if self._proc.stdin is not None and hasattr(os, "set_blocking"):
            try:
                os.set_blocking(self._proc.stdin.fileno(), False)
            except OSError:
                pass
        return self._proc

    def kill(self) -> None:
        proc, self._proc = self._proc, None
        sandbox.kill_and_reap(proc, wait_s=1.0)

    def _write_all(self, fd: int, data: bytes, deadline: float) -> None:
        view, sent, total = memoryview(data), 0, len(data)
        while sent < total:
            rem = deadline - time.monotonic()
            if rem <= 0.0 or not select.select([], [fd], [], rem)[1]:
                self.kill()
                raise OCRTimeoutError("PDFium render pipe write exceeded deadline")
            try:
                n = os.write(fd, view[sent : min(total, sent + 65536)])
            except BlockingIOError:
                continue
            except OSError as exc:
                self.kill()
                raise OCRRenderError(f"PDFium render worker pipe write failed: {exc}") from exc
            if n <= 0:
                self.kill()
                raise OCRRenderError("PDFium render worker closed stdin")
            sent += n

    def _read_exact(self, fd: int, n_bytes: int, deadline: float) -> bytes:
        buf = bytearray()
        while len(buf) < n_bytes:
            rem = deadline - time.monotonic()
            if rem <= 0.0 or not select.select([fd], [], [], rem)[0]:
                self.kill()
                raise OCRTimeoutError("PDFium render exceeded deadline")
            try:
                chunk = os.read(fd, n_bytes - len(buf))
            except OSError as exc:
                self.kill()
                raise OCRRenderError(f"PDFium render worker read failed: {exc}") from exc
            if not chunk:
                self.kill()
                raise OCRRenderError("PDFium render worker exited unexpectedly")
            buf.extend(chunk)
        return bytes(buf)

    def render(
        self,
        pdf_source: bytes | PDFBytesDocument | str | os.PathLike,
        page_index: int,
        target_dpi: int,
        max_pixels: int,
        expected_width_pt: float | None,
        expected_height_pt: float | None,
        timeout_s: float,
        *,
        preview: bool = False,
    ) -> RenderedPage | np.ndarray:
        deadline = time.monotonic() + float(timeout_s)
        if time.monotonic() >= deadline:
            raise OCRTimeoutError("PDFium render budget exhausted")
        if isinstance(pdf_source, PDFBytesDocument):
            pdf_bytes = pdf_source.pdf_bytes
        elif isinstance(pdf_source, (bytes, bytearray)):
            pdf_bytes = bytes(pdf_source)
        else:
            try:
                with open(pdf_source, "rb") as fh:
                    pdf_bytes = fh.read()
            except OSError as exc:
                raise OCRRenderError(f"Unable to read PDF for rendering: {exc}") from exc

        request = {
            "page_index": int(page_index), "target_dpi": int(target_dpi), "max_pixels": int(max_pixels),
            "expected_width_pt": expected_width_pt, "expected_height_pt": expected_height_pt,
        }
        if isinstance(pdf_source, PDFBytesDocument) and pdf_source.scan_frame is not None:
            request["scan_frame"] = asdict(pdf_source.scan_frame)
            request["preview"] = preview
        req_bytes = json.dumps(request).encode("utf-8")
        frame = struct.pack(">I", len(req_bytes)) + req_bytes + struct.pack(">I", len(pdf_bytes)) + pdf_bytes

        rem_lock = deadline - time.monotonic()
        if rem_lock <= 0.0 or not self._lock.acquire(timeout=rem_lock):
            raise OCRTimeoutError("PDFium render lock acquisition exceeded deadline")
        try:
            if time.monotonic() >= deadline:
                raise OCRTimeoutError("PDFium render deadline expired after lock")
            with sandbox.child_slot(deadline - time.monotonic()):
                try:
                    return self._render_in_child(frame, deadline, int(max_pixels), float(timeout_s), preview=preview)
                finally:
                    self.kill()  # one child at a time: never leave an idle render process behind
        finally:
            self._lock.release()

    def _render_in_child(
        self, frame: bytes, deadline: float, max_pixels: int, timeout_s: float, *, preview: bool = False,
    ) -> RenderedPage | np.ndarray:
        # Response buffers held by this process while the child is alive: read buffer, bytes copy, array copy.
        channels = 3 if preview else 1
        reserve = 3 * channels * max(0, max_pixels) + (16 << 20)
        try:
            as_bytes, rss = sandbox.child_as_limit(reserve)
        except sandbox.OCRChildBudgetError as exc:
            raise OCRRenderError(str(exc)) from exc
        self._spawn_limits = (as_bytes, sandbox.cpu_seconds_for(timeout_s), rss, reserve)
        if time.monotonic() >= deadline:
            raise OCRTimeoutError("PDFium render deadline expired before child start")
        proc = self._ensure_started()
        assert proc.stdin is not None and proc.stdout is not None
        try:
            self._write_all(proc.stdin.fileno(), frame, deadline)
        except OCRRenderError:
            if time.monotonic() >= deadline:
                raise OCRTimeoutError("PDFium render deadline expired on worker restart")
            proc = self._ensure_started()
            assert proc.stdin is not None and proc.stdout is not None
            self._write_all(proc.stdin.fileno(), frame, deadline)

        out_fd = proc.stdout.fileno()
        hdr_len = struct.unpack(">I", self._read_exact(out_fd, 4, deadline))[0]
        if not 0 < hdr_len <= 4096:
            raise OCRRenderError("Invalid PDFium response header")
        meta = json.loads(self._read_exact(out_fd, hdr_len, deadline).decode("utf-8"))
        if not meta.get("ok"):
            if meta.get("err_type") == "OCRResourceLimitError":
                raise OCRResourceLimitError(meta.get("msg", "PDFium limit exceeded"))
            raise OCRRenderError(meta.get("msg", "PDFium render failed"))
        h, w = int(meta["h"]), int(meta["w"])
        if h <= 0 or w <= 0 or h * w > max(1, max_pixels):
            raise OCRRenderError(f"PDFium render child returned an out-of-cap bitmap {w}x{h}")
        shape = (h, w, channels) if preview else (h, w)
        pixels = np.frombuffer(self._read_exact(out_fd, h * w * channels, deadline), dtype=np.uint8)
        if preview:
            return pixels.reshape(shape)
        gray = pixels.reshape(shape).copy()
        return RenderedPage(
            gray=gray, effective_dpi=int(meta["effective_dpi"]), dpi_clamped=bool(meta["dpi_clamped"]),
            pdf_width=float(meta["pdf_width"]), pdf_height=float(meta["pdf_height"]), rotation=int(meta["rotation"]),
        )


_RENDER_WORKER = _RenderWorkerClient()
atexit.register(_RENDER_WORKER.kill)


def render_scan_preview(pdf_doc: PDFBytesDocument, page_index: int, max_pixels: int, timeout_s: float) -> np.ndarray:
    if pdf_doc.scan_frame is None:
        raise OCRRenderError("Missing scan page frame")
    pixels = _RENDER_WORKER.render(pdf_doc, page_index, 144, max_pixels, None, None, timeout_s, preview=True)
    assert isinstance(pixels, np.ndarray)
    return pixels


def preflight_scan_raster(pdf_bytes: bytes, page: int, deadline: float, max_image_pixels: int) -> PDFBytesDocument:
    from io import BytesIO
    from app.extractors.pdf_extractor import open_preflighted_pdf_page

    with open_preflighted_pdf_page(BytesIO(pdf_bytes), page, deadline=deadline) as selected:
        frame = scan_crop_frame(selected)
        if count_pdfminer_page_image_pixels(selected) > max_image_pixels:
            raise OCRResourceLimitError("Embedded image pixels exceed the OCR limit")
    return PDFBytesDocument(pdf_bytes, frame)


def render_pdfium_page_gray(
    pdf_doc: bytes | PDFBytesDocument | pdfium.PdfDocument,
    page_index: int,
    target_dpi: int = 300,
    max_pixels: int = DEFAULT_MAX_PAGE_PIXELS,
    expected_width_pt: float | None = None,
    expected_height_pt: float | None = None,
    *,
    timeout_s: float | None = None,
) -> RenderedPage:
    if timeout_s is not None and float(timeout_s) <= 0.0:
        raise OCRTimeoutError("PDFium render deadline expired before render")
    if isinstance(pdf_doc, (bytes, bytearray, PDFBytesDocument)):
        if sys.platform != "win32" or (isinstance(pdf_doc, PDFBytesDocument) and pdf_doc.scan_frame is not None):
            rendered = _RENDER_WORKER.render(
                pdf_doc, page_index, target_dpi, max_pixels, expected_width_pt,
                expected_height_pt, 30.0 if timeout_s is None else float(timeout_s),
            )
            assert isinstance(rendered, RenderedPage)
            return rendered
        tmp_doc = pdfium.PdfDocument(pdf_doc.pdf_bytes if isinstance(pdf_doc, PDFBytesDocument) else bytes(pdf_doc))
        try:
            return _render_pdfium_in_process(tmp_doc, page_index, target_dpi, max_pixels, expected_width_pt, expected_height_pt)
        finally:
            tmp_doc.close()
    return _render_pdfium_in_process(pdf_doc, page_index, target_dpi, max_pixels, expected_width_pt, expected_height_pt)


def _read_pipe_exact(stream, n: int) -> bytes | None:
    buf = bytearray()
    while len(buf) < n:
        chunk = stream.read(n - len(buf))
        if not chunk:
            return None
        buf.extend(chunk)
    return bytes(buf)


def _worker_main() -> int:
    in_buf, out_buf = sys.stdin.buffer, sys.stdout.buffer
    while True:
        lb = _read_pipe_exact(in_buf, 4)
        if lb is None:
            break
        payload = _read_pipe_exact(in_buf, struct.unpack(">I", lb)[0])
        plb = _read_pipe_exact(in_buf, 4) if payload is not None else None
        pdf_bytes = _read_pipe_exact(in_buf, struct.unpack(">I", plb)[0]) if plb is not None else None
        if payload is None or pdf_bytes is None:
            break
        req = json.loads(payload.decode("utf-8"))
        doc = None
        try:
            doc = pdfium.PdfDocument(pdf_bytes)
            rp = _render_pdfium_in_process(doc, int(req["page_index"]), int(req["target_dpi"]), int(req["max_pixels"]), req.get("expected_width_pt"), req.get("expected_height_pt"))
            gray_c = np.ascontiguousarray(rp.gray, dtype=np.uint8)
            meta_bytes = json.dumps({"ok": True, "h": int(gray_c.shape[0]), "w": int(gray_c.shape[1]), "effective_dpi": rp.effective_dpi, "dpi_clamped": rp.dpi_clamped, "pdf_width": rp.pdf_width, "pdf_height": rp.pdf_height, "rotation": rp.rotation}).encode("utf-8")
            out_buf.write(struct.pack(">I", len(meta_bytes)) + meta_bytes + gray_c.tobytes())
            out_buf.flush()
        except Exception as exc:
            meta_bytes = json.dumps({"ok": False, "err_type": type(exc).__name__, "msg": str(exc)}).encode("utf-8")
            out_buf.write(struct.pack(">I", len(meta_bytes)) + meta_bytes)
            out_buf.flush()
        finally:
            if doc is not None and hasattr(doc, "close"):
                try:
                    doc.close()
                except Exception:
                    pass
    return 0


if __name__ == "__main__":
    if "--worker" in sys.argv:
        raise SystemExit(_worker_main())
