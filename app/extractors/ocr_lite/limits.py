"""Limits for the offline OCR process and its Tesseract children."""

import math
import os
import signal
import subprocess
import sys
import time

from app.core import config

MAX_EDGE = 12_000
MAX_PIXELS = 20_000_000  # includes A3 at 300 DPI


class RenderLimit(ValueError):
    pass


def render_scale(page, dpi: int) -> float:
    """Match PdfPage.render's rounding, including the possible 300 DPI fallback."""
    if not 72 <= dpi <= 600:
        raise RenderLimit
    scale = dpi / 72.0
    dimensions = page.get_size()
    # Check before multiplying so malformed finite dimensions cannot overflow
    # and bypass the dedicated oversized-page status.
    if any(not 0 < side <= MAX_EDGE / scale for side in dimensions):
        raise RenderLimit
    width, height = (math.ceil(side * scale) for side in dimensions)
    if dpi < 300:
        width, height = round(width * (300 / dpi)), round(height * (300 / dpi))
    if max(width, height) > MAX_EDGE or width * height > MAX_PIXELS:
        raise RenderLimit
    return scale


def isolate_runner():
    """Called in the CLI process before loading PDFium. Never change limits in the API."""
    if sys.platform == "win32":
        from app.core.worker import _create_windows_job, _assign_windows_job, _close_windows_job

        # This non-inheritable handle stays open for the process lifetime. On exit
        # (including TerminateProcess), job close also kills remaining OCR children.
        job = _create_windows_job(config.MAX_WORKER_AS_BYTES)
        if not job or not _assign_windows_job(job, os.getpid()):
            _close_windows_job(job)
            raise OSError("Could not isolate OCR runner")
    elif sys.platform.startswith("linux"):
        import resource

        soft, hard = resource.getrlimit(resource.RLIMIT_AS)
        limit = min(n for n in (soft, hard, config.MAX_WORKER_AS_BYTES) if n != resource.RLIM_INFINITY)
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))


def run_isolated(command, cwd, tmp, timeout):
    # Keep page crops under the parent's TemporaryDirectory even on a hard kill.
    env = dict(os.environ, TMPDIR=tmp, TEMP=tmp, TMP=tmp, OPENBLAS_NUM_THREADS="1", OMP_THREAD_LIMIT="1")
    with subprocess.Popen(command, cwd=cwd, env=env, start_new_session=os.name == "posix",
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as proc:
        try:
            return proc.wait(timeout=timeout)
        finally:
            if os.name == "posix":
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            elif proc.returncode is None:
                proc.kill()


def remaining(deadline: float) -> float:
    seconds = deadline - time.monotonic()
    if seconds <= 0:
        raise TimeoutError
    return seconds
