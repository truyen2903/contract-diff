"""Resource caps, deadlines, and process memory accounting for Adaptive OCR."""

from __future__ import annotations

from dataclasses import dataclass
import math
import os
import stat
import sys
import time

import cv2
from PIL import Image

from app.core import config
from app.core.worker import PDFExtractionTimeoutError, PDFResourceLimitError


DEFAULT_MAX_PAGES = config.MAX_PDF_PAGES
DEFAULT_MAX_FILE_BYTES = 50 * 1024 * 1024
DEFAULT_MAX_PAGE_PIXELS = 20_000_000
DEFAULT_MAX_CROP_PIXELS = 4_000_000
DEFAULT_TESSERACT_TIMEOUT_S = 12.0
DEFAULT_PAGE_TIMEOUT_S = 30.0
DEFAULT_TOTAL_TIMEOUT_S = 180.0
DEFAULT_MAX_VERIFY_CALLS_PER_PAGE = 64
DEFAULT_MAX_WORKERS = 2
DEFAULT_MAX_IMAGE_PIXELS = 60_000_000

# Bound OpenCV thread pool and Pillow decompression-bomb ceiling for predictable RSS & CPU.
try:
    cv2.setNumThreads(1)  # single-threaded: thread stacks/arenas count against the worker RLIMIT_AS
except Exception:
    pass
Image.MAX_IMAGE_PIXELS = max(DEFAULT_MAX_PAGE_PIXELS * 2, 40_000_000)


class OCRResourceLimitError(PDFResourceLimitError):
    """Raised when page count, file size, or pixel limits are exceeded."""


class OCRTimeoutError(PDFExtractionTimeoutError):
    """Raised when per-call, per-page, or total OCR timeout expires."""


class OCRInvalidPDFError(ValueError):
    """Raised when input PDF is missing, unreadable, encrypted, or corrupt."""


class OCREngineUnavailableError(RuntimeError):
    """Raised when local Tesseract binary is unavailable."""


class OCRRenderError(RuntimeError):
    """Raised when PDFium render worker fails, crashes, or closes its pipe."""


@dataclass(slots=True)
class OCRLimits:
    max_pages: int = DEFAULT_MAX_PAGES
    max_file_bytes: int = DEFAULT_MAX_FILE_BYTES
    max_page_pixels: int = DEFAULT_MAX_PAGE_PIXELS
    max_crop_pixels: int = DEFAULT_MAX_CROP_PIXELS
    tesseract_timeout_s: float = DEFAULT_TESSERACT_TIMEOUT_S
    page_timeout_s: float = DEFAULT_PAGE_TIMEOUT_S
    total_timeout_s: float = DEFAULT_TOTAL_TIMEOUT_S
    max_verify_calls_per_page: int = DEFAULT_MAX_VERIFY_CALLS_PER_PAGE
    max_workers: int = DEFAULT_MAX_WORKERS
    # Declared pixel count of embedded image XObjects on one page; PDFium decodes them synchronously while
    # rendering, outside our deadline, so pages above this cap are never rendered.
    max_image_pixels: int = DEFAULT_MAX_IMAGE_PIXELS

    def call_timeout(self, deadline: "DeadlineTracker", path_cap_s: float | None = None) -> float:
        """Single source of truth for one Tesseract subprocess budget: never above `tesseract_timeout_s`."""
        cap = float(self.tesseract_timeout_s)
        if path_cap_s is not None:
            cap = min(cap, float(path_cap_s))
        return deadline.remaining(cap_s=cap)


class DeadlineTracker:
    """Monotonic deadline tracker enforcing both document and per-page timeouts."""

    def __init__(self, total_timeout_s: float, page_timeout_s: float | None = None) -> None:
        self.start_time = time.monotonic()
        self.total_deadline = self.start_time + max(0.0, float(total_timeout_s))
        self.default_page_timeout_s = page_timeout_s
        self.page_deadline: float | None = None

    def start_page(self, page_timeout_s: float | None = None) -> None:
        # The previous page's deadline must not leak into this page: only the document budget gates a new page.
        self.page_deadline = None
        if time.monotonic() >= self.total_deadline:
            raise OCRTimeoutError("OCR timeout exceeded during total")
        timeout = page_timeout_s if page_timeout_s is not None else self.default_page_timeout_s
        if timeout is not None:
            self.page_deadline = min(self.total_deadline, time.monotonic() + max(0.0, float(timeout)))
        else:
            self.page_deadline = self.total_deadline

    def effective_deadline(self) -> float:
        if self.page_deadline is not None:
            return min(self.total_deadline, self.page_deadline)
        return self.total_deadline

    def remaining(self, cap_s: float | None = None) -> float:
        rem = self.effective_deadline() - time.monotonic()
        if rem <= 0.0:
            raise OCRTimeoutError("OCR deadline exceeded")
        if cap_s is not None:
            cap_val = float(cap_s)
            if cap_val <= 0.0:
                raise OCRTimeoutError("OCR call timeout must be positive")
            return min(rem, cap_val)
        return rem

    def check(self, context: str = "ocr") -> None:
        if time.monotonic() >= self.effective_deadline():
            raise OCRTimeoutError(f"OCR timeout exceeded during {context}")

    def elapsed_s(self) -> float:
        return max(0.0, time.monotonic() - self.start_time)


def clamp_dpi_for_pixel_cap(
    width_pt: float,
    height_pt: float,
    target_dpi: int,
    max_pixels: int = DEFAULT_MAX_PAGE_PIXELS,
) -> tuple[int, bool]:
    """Return (effective_dpi, was_clamped) ensuring rendered pixels <= max_pixels."""
    if width_pt <= 0 or height_pt <= 0:
        raise OCRInvalidPDFError(f"Invalid PDF page dimensions: {width_pt}x{height_pt}")
    if max_pixels <= 0:
        raise OCRResourceLimitError("max_page_pixels must be positive")
    scale = target_dpi / 72.0
    est_w = max(1.0, math.ceil(width_pt * scale))
    est_h = max(1.0, math.ceil(height_pt * scale))
    if est_w * est_h <= max_pixels:
        return int(target_dpi), False
    max_scale = math.sqrt(max_pixels / (width_pt * height_pt))
    clamped_dpi = max(36, int(math.floor(max_scale * 72.0)))
    # Verify integer ceiling doesn't push over cap; step down if needed.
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


def read_validated_pdf_bytes(path: str, limits: OCRLimits) -> bytes:
    """Open `path` once, validate regular-file and byte-size limits on the open descriptor, and return snapshot bytes."""
    if not path:
        raise OCRInvalidPDFError(f"PDF file does not exist: {path}")
    try:
        with open(path, "rb") as fh:
            st = os.fstat(fh.fileno())
            if not stat.S_ISREG(st.st_mode):
                raise OCRInvalidPDFError(f"PDF path is not a regular file: {path}")
            if st.st_size <= 0:
                raise OCRInvalidPDFError("PDF file is empty")
            if st.st_size > limits.max_file_bytes:
                raise OCRResourceLimitError(
                    f"PDF file size {st.st_size} bytes exceeds limit {limits.max_file_bytes} bytes"
                )
            data = fh.read(limits.max_file_bytes + 1)
    except (OCRInvalidPDFError, OCRResourceLimitError):
        raise
    except IsADirectoryError as exc:
        raise OCRInvalidPDFError(f"PDF path is not a regular file: {path}") from exc
    except FileNotFoundError as exc:
        raise OCRInvalidPDFError(f"PDF file does not exist: {path}") from exc
    except OSError as exc:
        raise OCRInvalidPDFError(f"Unable to read PDF file {path}: {exc}") from exc

    if not data:
        raise OCRInvalidPDFError("PDF file is empty")
    if len(data) > limits.max_file_bytes:
        raise OCRResourceLimitError(
            f"PDF file size {len(data)} bytes exceeds limit {limits.max_file_bytes} bytes"
        )
    return data


def validate_pdf_file(path: str, limits: OCRLimits) -> int:
    """Validate path is an existing regular file within size cap; return byte size."""
    return len(read_validated_pdf_bytes(path, limits))


def get_peak_rss_mb() -> float:
    """Return peak resident memory in MiB across this process and completed child calls."""
    if sys.platform == "win32":
        return 0.0
    self_kb = 0
    child_kb = 0
    try:
        import resource

        ru_self = resource.getrusage(resource.RUSAGE_SELF)
        ru_children = resource.getrusage(resource.RUSAGE_CHILDREN)
        # Linux reports ru_maxrss in KiB; macOS reports bytes.
        divisor = 1024.0 if sys.platform != "darwin" else (1024.0 * 1024.0)
        self_mb = float(ru_self.ru_maxrss) / divisor
        child_mb = float(ru_children.ru_maxrss) / divisor
        return max(self_mb, self_mb + 0.0 * child_mb, max(self_mb, child_mb))
    except Exception:
        pass
    try:
        with open("/proc/self/status", "r", encoding="ascii") as f:
            for line in f:
                if line.startswith("VmHWM:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        self_kb = int(parts[1])
                        return self_kb / 1024.0
    except Exception:
        pass
    return float(self_kb + child_kb) / 1024.0
