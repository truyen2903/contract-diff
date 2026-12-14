"""Bounded descriptors, outcomes, and contained job adapters for Local Experimental scan OCR."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from io import BytesIO
import json
import math
import os
from pathlib import Path
import stat
import struct
from tempfile import TemporaryDirectory
import time
from typing import TYPE_CHECKING, Any
import zlib

from app.core import config
from app.core.scan_ocr_config import (
    SCAN_JOB_ENVELOPES,
    MAX_OCR_GEOMETRY_EXTENT,
    ScanJobOutcome,
    ScanOCRArtifactTooLargeError,
    ScanOCRContainmentUnavailableError,
    validate_ocr_page_payload,
)
from app.core.scan_ocr_worker import ScanCancelToken, ScanContainmentManager, get_default_manager
from app.core.worker import PDFExtractionTimeoutError, PDFResourceLimitError
from app.extractors.pdf_extractor import InvalidPDFError, PDFPageLimitError, count_pdf_pages
from app.schemas.scan_ocr import Preview
from app.services.scan_ocr_storage import FileIdentity, PinnedArtifact, StorageSession

if TYPE_CHECKING:
    from app.extractors.ocr.models import OCRPageResult

PREVIEW_BYTES = SCAN_JOB_ENVELOPES["page_preview"].result_cap_bytes
PREVIEW_SECONDS = 10
_PREVIEW_PIXELS = 2_000_000
_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# Private ancillary chunk keeps the receipt inside P2a's existing bounded PNG envelope.
_PREVIEW_FRAME = struct.Struct(">HddH")


@dataclass(frozen=True, slots=True)
class IntakeCountDescriptor:
    source_path: str
    kind: str = "intake_count"
    source_identity: FileIdentity | None = None


@dataclass(frozen=True, slots=True)
class ForcedPageRecognizeDescriptor:
    source_path: str
    page: int
    lang: str = "eng"
    kind: str = "page_recognize_force"
    source_identity: FileIdentity | None = None


@dataclass(frozen=True, slots=True)
class PagePreviewDescriptor:
    source_path: str
    page: int
    kind: str = "page_preview"
    source_identity: FileIdentity | None = None


@dataclass(frozen=True, slots=True)
class PackProbeDescriptor:
    languages: tuple[str, ...]
    kind: str = "pack_probe"


@dataclass(frozen=True, slots=True)
class StructuredCompareDescriptor:
    old_path: str
    new_path: str
    kind: str = "structured_compare"


@dataclass(frozen=True, slots=True)
class ScanCompareDescriptor:
    old: dict[str, Any]
    new: dict[str, Any]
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


def _open_source_path(path: str, flags: int) -> int:
    parts = Path(path).parts
    if len(parts) < 2 or parts[0] != "/" or ".." in parts:
        raise ScanOCRContainmentUnavailableError()
    directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    parent = os.open("/", directory_flags)
    try:
        for name in parts[1:-1]:
            child = os.open(name, directory_flags, dir_fd=parent)
            previous, parent = parent, child
            os.close(previous)
        return os.open(parts[-1], flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
    finally:
        os.close(parent)


@contextmanager
def _open_immutable_source(path: str | Path, expected: FileIdentity):
    try:
        with open(path, "rb", opener=_open_source_path) as stream:
            if FileIdentity.read(os.fstat(stream.fileno())) != expected:
                raise ScanOCRContainmentUnavailableError()
            yield stream
            if FileIdentity.read(os.fstat(stream.fileno())) != expected:
                raise ScanOCRContainmentUnavailableError()
    except OSError:
        raise ScanOCRContainmentUnavailableError() from None


def _read_fixture(source: Path, identity: FileIdentity | None = None) -> bytes:
    if identity is not None:
        with _open_immutable_source(source, identity) as stream:
            return _read_pdf_snapshot(stream)
    try:
        with open(source, "rb", opener=_open_fixture) as file:
            return _read_pdf_snapshot(file)
    except OSError as error:
        raise InvalidPDFError("Unable to read PDF fixture") from error


def _read_pdf_snapshot(file) -> bytes:
    info = os.fstat(file.fileno())
    if not stat.S_ISREG(info.st_mode) or info.st_size == 0:
        raise InvalidPDFError("Invalid PDF fixture")
    if info.st_size > config.MAX_UPLOAD_FILE_BYTES:
        raise PDFResourceLimitError("PDF fixture exceeds the upload limit")
    snapshot = file.read(config.MAX_UPLOAD_FILE_BYTES + 1)
    if len(snapshot) > config.MAX_UPLOAD_FILE_BYTES:
        raise PDFResourceLimitError("PDF fixture exceeds the upload limit")
    if b"%PDF-" not in snapshot[:1024]:
        raise InvalidPDFError("Invalid PDF fixture")
    return snapshot


def _count_source(stream) -> int:
    count = count_pdf_pages(stream, config.MAX_PDF_PAGES, reject_encrypted=True)
    if count == 0:
        raise InvalidPDFError("PDF fixture has no pages")
    if count > config.MAX_PDF_PAGES:
        raise PDFPageLimitError("PDF fixture exceeds the page limit")
    return count


def _count_snapshot(snapshot: bytes) -> int:
    return _count_source(BytesIO(snapshot))


def _count_immutable_source(path: str, expected: FileIdentity) -> int:
    """Open a leased inode by its private path. Read the source in place."""
    with _open_immutable_source(path, expected) as stream:
        if not 0 < expected.size <= config.MAX_UPLOAD_FILE_BYTES or b"%PDF-" not in stream.read(1024):
            raise InvalidPDFError("Invalid PDF")
        stream.seek(0)
        return _count_source(stream)


def _serialize_compact_json(obj: Any, cap_bytes: int) -> bytes:
    raw = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(raw) > cap_bytes:
        raise ScanOCRArtifactTooLargeError("Scan worker JSON exceeds result cap")
    return raw


def _png_chunk(kind: bytes, body: bytes) -> bytes:
    chunk = kind + body
    return struct.pack(">I", len(body)) + chunk + struct.pack(">I", zlib.crc32(chunk))


def _encode_preview_png(
    rgb: bytes, width: int, height: int, frame: tuple[float, float, int], page: int,
) -> bytes:
    import numpy as np

    stride = width * 3
    rows = np.zeros((height, stride + 1), dtype=np.uint8)
    rows[:, 1:] = np.frombuffer(rgb, dtype=np.uint8).reshape(height, stride)
    return b"".join((
        _PNG_SIGNATURE,
        _png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)),
        _png_chunk(b"scAN", _PREVIEW_FRAME.pack(page, *frame)),
        _png_chunk(b"IDAT", zlib.compress(rows, level=3)),
        _png_chunk(b"IEND", b""),
    ))


def preview_metadata(png: bytes, page: int) -> Preview:
    """Verify the exact bounded worker format before any artifact is published."""
    if type(png) is not bytes or not png.startswith(_PNG_SIGNATURE) or len(png) > PREVIEW_BYTES:
        raise ValueError("Invalid preview PNG")
    offset = len(_PNG_SIGNATURE)
    bodies = []
    for kind in (b"IHDR", b"scAN", b"IDAT", b"IEND"):
        if offset + 12 > len(png):
            raise ValueError("Truncated preview PNG")
        size = struct.unpack_from(">I", png, offset)[0]
        end = offset + 8 + size
        if (end + 4 > len(png) or png[offset + 4:offset + 8] != kind
                or zlib.crc32(png[offset + 4:end]) != struct.unpack_from(">I", png, end)[0]):
            raise ValueError("Invalid preview PNG chunk")
        bodies.append(png[offset + 8:end])
        offset = end + 4
    ihdr, frame, idat, iend = bodies
    if offset != len(png) or iend or len(ihdr) != 13 or len(frame) != _PREVIEW_FRAME.size:
        raise ValueError("Invalid preview PNG structure")
    width, height, depth, color, compression, filters, interlace = struct.unpack(">IIBBBBB", ihdr)
    if not 0 < width * height <= _PREVIEW_PIXELS or (depth, color, compression, filters, interlace) != (8, 2, 0, 0, 0):
        raise ValueError("Invalid preview PNG dimensions or encoding")
    physical_page, w, h, rotation = _PREVIEW_FRAME.unpack(frame)
    if (physical_page != page or rotation not in (0, 90, 180, 270)
            or not 0 < w <= MAX_OCR_GEOMETRY_EXTENT or not 0 < h <= MAX_OCR_GEOMETRY_EXTENT):
        raise ValueError("Invalid preview crop frame")
    if rotation in (90, 270):
        w, h = h, w
    sx, sy = width / w, height / h
    extent = max(w, h)
    if not all(map(math.isfinite, (sx, sy))) or abs(width / extent * h - height / extent * w) > 1:
        raise ValueError("Preview aspect disagrees with the crop frame")
    stride = width * 3 + 1
    expected_bytes = stride * height
    inflate = zlib.decompressobj()
    rows = inflate.decompress(idat, expected_bytes + 1)
    if len(rows) != expected_bytes or not inflate.eof or inflate.unused_data or any(rows[::stride]):
        raise ValueError("Invalid preview PNG raster")
    return Preview(page=page, width_px=width, height_px=height, width_pt=w, height_pt=h,
                   displayed_pt_to_px=(sx, 0, 0, sy, 0, 0))


def _render_preview(payload: dict[str, Any], worker_deadline: float, cap: int) -> bytes:
    from app.extractors.ocr.limits import DEFAULT_MAX_IMAGE_PIXELS
    from app.extractors.ocr.render import preflight_scan_raster, render_scan_preview

    deadline = min(worker_deadline, time.monotonic() + PREVIEW_SECONDS)
    page = payload["page"]
    if type(page) is not int or not 1 <= page <= config.MAX_PDF_PAGES:
        raise ValueError("Invalid physical page")
    if "source_identity" not in payload:
        raise ScanOCRContainmentUnavailableError()
    snapshot = _read_fixture(Path(payload["source_path"]), FileIdentity(**payload["source_identity"]))
    document = preflight_scan_raster(snapshot, page, deadline, DEFAULT_MAX_IMAGE_PIXELS)
    frame = document.scan_frame
    assert frame is not None
    # Retry once at a pixel budget that fits even when RGB compresses poorly.
    for pixels in (_PREVIEW_PIXELS, max(1, (cap - 4096) // 4)):
        image = render_scan_preview(document, page - 1, pixels, deadline - time.monotonic())
        height, width, _ = image.shape
        png = _encode_preview_png(image.tobytes(), width, height, (frame.width_pt, frame.height_pt, frame.rotation), page)
        if time.monotonic() >= deadline:
            raise PDFExtractionTimeoutError("Preview deadline exceeded")
        if len(png) <= cap:
            return png
    raise ScanOCRArtifactTooLargeError()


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
        source_path = payload["source_path"]
        if "source_identity" in payload:
            count = _count_immutable_source(source_path, FileIdentity(**payload["source_identity"]))
        else:
            snapshot = _read_fixture(Path(source_path))
            if time.monotonic() >= worker_deadline:
                raise PDFExtractionTimeoutError("Scan worker deadline expired")
            count = _count_snapshot(snapshot)
        if time.monotonic() >= worker_deadline:
            raise PDFExtractionTimeoutError("Scan worker deadline expired")
        return _serialize_compact_json({"page_count": count}, result_cap_bytes)
    if kind == "page_preview":
        return _render_preview(payload, worker_deadline, result_cap_bytes)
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
        deadline.check("source read")
        identity = FileIdentity(**payload["source_identity"]) if "source_identity" in payload else None
        snapshot = _read_fixture(Path(payload["source_path"]), identity)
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
    if kind == "structured_compare":
        from app.schemas.alignment import serialize_structured_response
        from app.services.scan_ocr_compare import CompareJobError, run_compare_job

        if not isinstance(payload, dict) or "old" not in payload or "new" not in payload:
            raise ValueError("Invalid structured_compare manifest")
        try:
            result = run_compare_job(payload, worker_deadline=worker_deadline)
        except CompareJobError as exc:
            err_body: dict[str, Any] = {"status": exc.status_code, "error_code": exc.error_code}
            if exc.side is not None:
                err_body["side"] = exc.side
            return _serialize_compact_json({"_compare_error": err_body}, result_cap_bytes)
        raw = serialize_structured_response(result)
        if len(raw) > result_cap_bytes:
            return _serialize_compact_json(
                {"_compare_error": {"status": 422, "error_code": "RESULT_TOO_LARGE"}},
                result_cap_bytes,
            )
        return raw
    raise ValueError(f"Scan worker job kind not implemented in P2a: {kind!r}")


def _source_fields(prefix: str, path: str, identity: FileIdentity | None) -> dict[str, Any]:
    fields: dict[str, Any] = {f"{prefix}_path": os.fspath(path)}
    if identity is not None:
        fields[f"{prefix}_identity"] = asdict(identity)
    return fields


def _descriptor_to_payload(descriptor: Any) -> dict[str, Any]:
    if isinstance(descriptor, IntakeCountDescriptor):
        return _source_fields("source", descriptor.source_path, descriptor.source_identity)
    if isinstance(descriptor, ForcedPageRecognizeDescriptor):
        if type(descriptor.page) is not int or not 1 <= descriptor.page <= config.MAX_PDF_PAGES:
            raise ValueError("Physical page must be a positive integer within the PDF page limit")
        return {
            **_source_fields("source", descriptor.source_path, descriptor.source_identity),
            "page": descriptor.page,
            "lang": descriptor.lang,
        }
    if isinstance(descriptor, PagePreviewDescriptor):
        return {**_source_fields("source", descriptor.source_path, descriptor.source_identity), "page": descriptor.page}
    if isinstance(descriptor, PackProbeDescriptor):
        return {"languages": list(descriptor.languages)}
    if isinstance(descriptor, StructuredCompareDescriptor):
        return {"old_path": os.fspath(descriptor.old_path), "new_path": os.fspath(descriptor.new_path)}
    if isinstance(descriptor, ScanCompareDescriptor):
        return {"old": descriptor.old, "new": descriptor.new}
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


def count_staged_scan(
    source: PinnedArtifact, session: StorageSession, *,
    manager: ScanContainmentManager, cancel_token: ScanCancelToken,
) -> int:
    """Charge P2a's full scratch envelope in the shared HTTP storage ledger during intake."""
    outcome = run_reserved_scan_job(
        IntakeCountDescriptor(os.fspath(source.path), source_identity=source.identity),
        session, manager=manager, cancel_token=cancel_token, lease_ref=source,
    )
    return int(outcome.payload["page_count"])


def run_reserved_scan_job(
    descriptor: Any, primary: StorageSession, *,
    manager: ScanContainmentManager, cancel_token: ScanCancelToken, lease_ref: Any,
) -> ScanJobOutcome:
    """Reserve worker scratch against the primary session and shared mount exactly once."""
    envelope = SCAN_JOB_ENVELOPES[descriptor.kind]
    with primary.reserve_scratch(envelope.scratch_reservation_bytes, envelope.scratch_reservation_inodes):
        try:
            return run_scan_job(descriptor, manager=manager, cancel_token=cancel_token, lease_ref=lease_ref)
        finally:
            verify_scan_job_custody(primary, manager)


def verify_scan_job_custody(primary: StorageSession, manager: ScanContainmentManager) -> None:
    """Fence storage before releasing scratch if P2a cannot verify terminal custody."""
    try:
        custody = manager.host_diagnostics
        settled = (
            not custody["is_latched"]
            and custody["quarantined_bytes"] == 0
            and custody["quarantined_inodes"] == 0
        )
    except BaseException:
        primary.quarantine()
        raise
    if not settled:
        primary.quarantine()
        raise ScanOCRContainmentUnavailableError()
