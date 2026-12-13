"""Bounded descriptors, outcomes, and contained job adapters for Local Experimental scan OCR."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from io import BytesIO
import json
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import time
from typing import TYPE_CHECKING, Any

from app.core import config
from app.core.scan_ocr_config import (
    SCAN_JOB_ENVELOPES,
    ScanJobOutcome,
    ScanOCRArtifactTooLargeError,
    validate_ocr_page_payload,
)
from app.core.scan_ocr_worker import ScanCancelToken, ScanContainmentManager, get_default_manager
from app.core.worker import PDFExtractionTimeoutError, PDFResourceLimitError
from app.extractors.pdf_extractor import InvalidPDFError, PDFPageLimitError, count_pdf_pages

if TYPE_CHECKING:
    from app.extractors.ocr.models import OCRPageResult


@dataclass(frozen=True, slots=True)
class IntakeCountDescriptor:
    source_path: str
    kind: str = "intake_count"


@dataclass(frozen=True, slots=True)
class ForcedPageRecognizeDescriptor:
    source_path: str
    page: int
    lang: str = "eng"
    kind: str = "page_recognize_force"


@dataclass(frozen=True, slots=True)
class PagePreviewDescriptor:
    source_path: str
    page: int
    kind: str = "page_preview"


@dataclass(frozen=True, slots=True)
class PackProbeDescriptor:
    languages: tuple[str, ...]
    kind: str = "pack_probe"


@dataclass(frozen=True, slots=True)
class StructuredCompareDescriptor:
    old_path: str
    new_path: str
    kind: str = "structured_compare"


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


def _serialize_compact_json(obj: Any, cap_bytes: int) -> bytes:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(raw) > cap_bytes:
        raise ScanOCRArtifactTooLargeError("Scan worker JSON exceeds result cap")
    return raw


def execute_scan_worker_job(
    kind: str,
    payload: dict[str, Any],
    *,
    worker_deadline: float,
    result_cap_bytes: int,
    recognition_deadline: float | None = None,
    tesseract_binary: str | None = None,
) -> bytes:
    """Execute one allowlisted job inside the contained scan worker and return bounded bytes."""
    if time.monotonic() >= worker_deadline:
        raise PDFExtractionTimeoutError("Scan worker deadline expired")
    if kind == "intake_count":
        snapshot = _read_fixture(Path(str(payload["source_path"])))
        if time.monotonic() >= worker_deadline:
            raise PDFExtractionTimeoutError("Scan worker deadline expired")
        count = _count_snapshot(snapshot)
        if time.monotonic() >= worker_deadline:
            raise PDFExtractionTimeoutError("Scan worker deadline expired")
        return _serialize_compact_json({"page_count": count}, result_cap_bytes)
    if kind == "page_recognize_force":
        from app.extractors.ocr.limits import (
            DeadlineTracker,
            OCREngineUnavailableError,
            OCRLimits,
            OCRTimeoutError,
        )
        from app.extractors.ocr.pipeline import recognize_forced_page

        if not tesseract_binary:
            raise OCREngineUnavailableError("Pinned Tesseract executable is unavailable")
        page = payload["page"]
        if type(page) is not int or not 1 <= page <= config.MAX_PDF_PAGES:
            raise ValueError("Physical page must be a positive integer within the PDF page limit")
        eff_recog_dl = (
            float(recognition_deadline)
            if recognition_deadline is not None
            else min(time.monotonic() + config.OCR_TOTAL_BUDGET_SECONDS, worker_deadline - config.OCR_RESERVE_SECONDS)
        )
        rem_recog = eff_recog_dl - time.monotonic()
        if rem_recog <= 0.0:
            raise OCRTimeoutError("OCR recognition deadline exceeded before start")
        limits = OCRLimits(
            max_file_bytes=config.MAX_UPLOAD_FILE_BYTES,
            total_timeout_s=rem_recog,
            page_timeout_s=rem_recog,
            max_workers=1,
        )
        deadline = DeadlineTracker(rem_recog, page_timeout_s=rem_recog)
        deadline.total_deadline = eff_recog_dl
        deadline.check("fixture read")
        snapshot = _read_fixture(Path(str(payload["source_path"])))
        if page > _count_snapshot(snapshot):
            raise ValueError("Physical page is outside the PDF")
        result = recognize_forced_page(
            snapshot,
            page,
            limits=limits,
            deadline=deadline,
            lang=str(payload.get("lang", "eng")),
            tesseract_binary=tesseract_binary,
        )
        if (len(result.text) > 20_000 or len(result.lines) > 1024
                or sum(len(ln.words) for ln in result.lines) > 4096 or len(result.warnings) > 256):
            raise ScanOCRArtifactTooLargeError("OCR result exceeds bounded page limits")
        for ln in result.lines:
            for w in ln.words:
                if len(w.readings) > 3 or any(len(r.text) > 64 for r in w.readings):
                    raise ScanOCRArtifactTooLargeError("OCR word readings exceed bounded limits")
        return _serialize_compact_json(result.to_dict(), result_cap_bytes)
    raise ValueError(f"Scan worker job kind not implemented in P2a: {kind!r}")


def _descriptor_to_payload(descriptor: Any) -> dict[str, Any]:
    if isinstance(descriptor, IntakeCountDescriptor):
        return {"source_path": os.fspath(descriptor.source_path)}
    if isinstance(descriptor, ForcedPageRecognizeDescriptor):
        if type(descriptor.page) is not int or not 1 <= descriptor.page <= config.MAX_PDF_PAGES:
            raise ValueError("Physical page must be a positive integer within the PDF page limit")
        return {"source_path": os.fspath(descriptor.source_path), "page": descriptor.page, "lang": descriptor.lang}
    if isinstance(descriptor, PagePreviewDescriptor):
        return {"source_path": os.fspath(descriptor.source_path), "page": descriptor.page}
    if isinstance(descriptor, PackProbeDescriptor):
        return {"languages": list(descriptor.languages)}
    if isinstance(descriptor, StructuredCompareDescriptor):
        return {"old_path": os.fspath(descriptor.old_path), "new_path": os.fspath(descriptor.new_path)}
    raise TypeError(f"Unsupported scan job descriptor: {type(descriptor).__name__}")


def _ocr_page_result_from_dict(
    data: Any, *, expected_page: int | None = None, require_ocr_source: bool = False,
) -> "OCRPageResult":
    from app.extractors.ocr.models import OCRLine, OCRPageResult, OCRReading, OCRWord

    validated = validate_ocr_page_payload(data, expected_page=expected_page, require_ocr_source=require_ocr_source)
    lines: list[OCRLine] = []
    for ln in validated["lines"]:
        words: list[OCRWord] = []
        for w in ln["words"]:
            readings = [
                OCRReading(r["text"], None if r["conf"] is None else float(r["conf"]), r["config"])
                for r in w["readings"]
            ]
            words.append(
                OCRWord(
                    w["text"],
                    [float(v) for v in w["bbox"]],
                    None if w["conf"] is None else float(w["conf"]),
                    w["source"],
                    w["critical"],
                    False,
                    readings,
                )
            )
        lines.append(OCRLine(ln["text"], [float(v) for v in ln["bbox"]], words))
    return OCRPageResult(
        validated["page"],
        float(validated["width"]),
        float(validated["height"]),
        validated["rotation"],
        validated["source"],
        validated["text"],
        lines,
        list(validated["warnings"]),
    )


def run_scan_job(
    descriptor: Any,
    *,
    manager: ScanContainmentManager | None = None,
    cancel_token: ScanCancelToken | None = None,
    timeout_s: float | None = None,
    lease_ref: Any = None,
    candidate_reservation_ref: Any = None,
) -> ScanJobOutcome:
    if descriptor.kind not in SCAN_JOB_ENVELOPES:
        raise ValueError(f"Unknown scan job kind: {descriptor.kind!r}")
    mgr = get_default_manager() if manager is None else manager
    return mgr.run_job(
        descriptor.kind,
        _descriptor_to_payload(descriptor),
        cancel_token=cancel_token,
        timeout_s=timeout_s,
        lease_ref=lease_ref,
        candidate_reservation_ref=candidate_reservation_ref,
    )


def count_scan_ocr_fixture(
    source: Path, *, manager: ScanContainmentManager | None = None, cancel_token: ScanCancelToken | None = None,
) -> int:
    outcome = run_scan_job(IntakeCountDescriptor(os.fspath(source)), manager=manager, cancel_token=cancel_token)
    return int(outcome.payload["page_count"])


def recognize_scan_ocr_fixture(
    source: Path, page: int, *, manager: ScanContainmentManager | None = None, cancel_token: ScanCancelToken | None = None,
) -> "OCRPageResult":
    if type(page) is not int or not 1 <= page <= config.MAX_PDF_PAGES:
        raise ValueError("Physical page must be a positive integer within the PDF page limit")
    outcome = run_scan_job(ForcedPageRecognizeDescriptor(os.fspath(source), page, "eng"), manager=manager, cancel_token=cancel_token)
    return _ocr_page_result_from_dict(outcome.payload, expected_page=page, require_ocr_source=True)
