"""Spawned count and recognition jobs for trusted, synthetic P1 fixtures."""

from collections.abc import Iterator
from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
import pickle
import stat
from tempfile import TemporaryDirectory
import time
from typing import TYPE_CHECKING

from app.core import config
from app.core.worker import PDFResourceLimitError, run_in_worker
from app.extractors.pdf_extractor import InvalidPDFError, PDFPageLimitError, count_pdf_pages

if TYPE_CHECKING:
    from app.extractors.ocr.models import OCRPageResult


_PDF_ERRORS = (InvalidPDFError, PDFPageLimitError, PDFResourceLimitError)
_RECOGNITION_JSON_BYTES = 1024 * 1024
_RECOGNITION_PICKLE_BYTES = 8 * 1024 * 1024


@contextmanager
def stage_scan_ocr_fixture(parent: Path, pdf_bytes: bytes) -> Iterator[Path]:
    """Stage one synthetic fixture under a caller-owned test directory."""
    if not 0 < len(pdf_bytes) <= config.MAX_UPLOAD_FILE_BYTES:
        raise ValueError("Fixture size is outside the PDF upload limit")
    with TemporaryDirectory(dir=parent, prefix="scan-ocr-fixture-") as directory:
        source = Path(directory) / "source.pdf"
        with os.fdopen(os.open(source, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as sink:
            sink.write(pdf_bytes)
        yield source


def _open_fixture(path: str, flags: int) -> int:
    return os.open(path, flags | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))


def _read_fixture(source: Path) -> bytes:
    try:
        with open(source, "rb", opener=_open_fixture) as file:
            info = os.fstat(file.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
                raise InvalidPDFError("Invalid PDF fixture")
            if info.st_size > config.MAX_UPLOAD_FILE_BYTES:
                raise PDFResourceLimitError("PDF fixture exceeds the upload limit")
            snapshot = file.read(config.MAX_UPLOAD_FILE_BYTES + 1)
    except OSError as error:
        raise InvalidPDFError("Unable to read PDF fixture") from error
    if len(snapshot) > config.MAX_UPLOAD_FILE_BYTES:
        raise PDFResourceLimitError("PDF fixture exceeds the upload limit")
    if b"%PDF-" not in snapshot[:1024]:
        raise InvalidPDFError("Invalid PDF fixture")
    return snapshot


def _count_snapshot(snapshot: bytes) -> int:
    count = count_pdf_pages(BytesIO(snapshot), config.MAX_PDF_PAGES, reject_encrypted=True)
    if count == 0:
        raise InvalidPDFError("PDF fixture has no pages")
    if count > config.MAX_PDF_PAGES:
        raise PDFPageLimitError("PDF fixture exceeds the page limit")
    return count


def _count_fixture_job(source: Path) -> int:
    return _count_snapshot(_read_fixture(source))


def count_scan_ocr_fixture(source: Path) -> int:
    """Count the staged fixture using the shared worker admission and limits."""
    return run_in_worker(_count_fixture_job, source, expected_errors=_PDF_ERRORS)


def _recognize_fixture_job(source: Path, page: int, worker_deadline: float) -> "OCRPageResult":
    os.environ.update(config.OCR_THREAD_ENV)
    for key in ("TMPDIR", "TEMP", "TMP"):
        os.environ[key] = os.fspath(source.parent)

    from app.extractors.ocr.limits import DeadlineTracker, OCRLimits
    from app.extractors.ocr.pipeline import recognize_forced_page

    limits = OCRLimits(
        max_file_bytes=config.MAX_UPLOAD_FILE_BYTES,
        total_timeout_s=min(
            config.OCR_TOTAL_BUDGET_SECONDS,
            worker_deadline - config.OCR_RESERVE_SECONDS - time.monotonic(),
        ),
        max_workers=1,
    )
    deadline = DeadlineTracker(limits.total_timeout_s)
    deadline.check("fixture read")
    snapshot = _read_fixture(source)
    if page > _count_snapshot(snapshot):
        raise ValueError("Physical page is outside the PDF")

    result = recognize_forced_page(snapshot, page, limits=limits, deadline=deadline, lang="eng")
    if len(result.text) > 20_000 or len(result.lines) > 1024:
        raise PDFResourceLimitError("OCR fixture result exceeds the text or line limit")
    if sum(len(line.words) for line in result.lines) > 4096 or len(result.warnings) > 256:
        raise PDFResourceLimitError("OCR fixture result exceeds the word or warning limit")
    compact_json = json.dumps(result.to_dict(), ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    if len(compact_json.encode("utf-8")) > _RECOGNITION_JSON_BYTES:
        raise PDFResourceLimitError("OCR fixture result exceeds the JSON limit")
    if len(pickle.dumps(result)) > _RECOGNITION_PICKLE_BYTES:
        raise PDFResourceLimitError("OCR fixture result exceeds the worker transfer limit")
    return result


def recognize_scan_ocr_fixture(source: Path, page: int) -> "OCRPageResult":
    """Run forced raster OCR for one physical page of a staged English fixture."""
    if type(page) is not int or not 1 <= page <= config.MAX_PDF_PAGES:
        raise ValueError("Physical page must be a positive integer within the PDF page limit")
    return run_in_worker(
        _recognize_fixture_job,
        source,
        page,
        time.monotonic() + config.COMPARISON_TIMEOUT_SECONDS,
        expected_errors=(*_PDF_ERRORS, ValueError),
    )
