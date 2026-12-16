from app.core.jobs import compare_structured_pdf_files, compare_structured_texts
from app.core.worker import run_in_worker
from app.engines.alignment_budget import AlignmentBudgetError, AlignmentResultTooLargeError, StructureTooLargeError
from app.extractors.layout_cleaner import CombiningMarkRunError, check_combining_mark_runs
from app.schemas.alignment import StructuredComparisonResponse
from app.schemas.comparison import TextComparisonRequest
from app.services.document_service import DOCUMENT_ERRORS, document_error, http_error, validate_pdf_stream
from pydantic import ValidationError

import functools
from concurrent.futures import ThreadPoolExecutor
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

from app.extractors.ocr_lite.limits import run_isolated
from app.extractors.ocr_lite.service import (
    OcrUnavailableError, _read_result, _runner_slot, cross_check, engine_name, ocr_dpi, ocr_enabled,
    ocr_pdf, parse_corrections, public_ocr_pages,
)


ALIGNMENT_ERRORS = (AlignmentBudgetError, AlignmentResultTooLargeError, StructureTooLargeError)


def run_structured(job, *args, names, sided: bool = True, return_model: bool = False, **kwargs):
    try:
        result = run_in_worker(job, *args, expected_errors=DOCUMENT_ERRORS + ALIGNMENT_ERRORS, **kwargs)
    except DOCUMENT_ERRORS as error:
        side = getattr(error, "side", None)
        known_side = side if (sided and side in names) else None
        raise document_error(names.get(side) if side in names else None, error, side=known_side) from error
    except ALIGNMENT_ERRORS as error:
        side = getattr(error, "side", None)
        detail = f"{names[side]}: {error}" if side in names else str(error)
        known_side = side if (sided and side in names) else None
        raise http_error(422, error.code, detail, side=known_side) from error
    try:
        # F-23.3: Single parent-side trust-boundary validation (returned directly to serializer when return_model=True).
        model = StructuredComparisonResponse.model_validate(result)
    except ValidationError as error:
        raise http_error(500, "PROCESSING_FAILED", "Kết quả structured không hợp lệ") from error
    return model if return_model else result


def compare_structured_text(old_text: str, new_text: str, *, return_model: bool = False):
    try:
        check_combining_mark_runs(old_text)
        check_combining_mark_runs(new_text)
    except CombiningMarkRunError as error:
        raise http_error(422, error.code, str(error)) from error
    request = TextComparisonRequest(old_text=old_text, new_text=new_text)
    return run_structured(compare_structured_texts, request.old_text, request.new_text,
                          names={"old": "old", "new": "new"}, sided=False, return_model=return_model)


def compare_structured_document(old_filename, old_file_stream, new_filename, new_file_stream, *,
                                return_model: bool = False, ocr_corrections: str | None = None):
    validate_pdf_stream(old_filename, old_file_stream, side="old")
    validate_pdf_stream(new_filename, new_file_stream, side="new")
    ocr = run_ocr_stage({"old": old_file_stream, "new": new_file_stream}, ocr_corrections)
    job = functools.partial(compare_structured_pdf_files, ocr=ocr) if ocr else compare_structured_pdf_files
    return run_structured(job, files=[old_file_stream, new_file_stream],
                          names={"old": old_filename, "new": new_filename}, sided=True, return_model=return_model)


def run_ocr_stage(streams, raw_corrections):
    """OCR pages without a text layer on both sides, before the bounded comparison worker runs."""
    try:
        corrections = parse_corrections(raw_corrections)
    except (ValueError, TypeError) as error:
        raise http_error(400, "INVALID_OCR_CORRECTIONS", str(error)) from error
    if not ocr_enabled():
        return None
    result = {}
    with tempfile.TemporaryDirectory(prefix="cdocr-in-") as tmp:
        paths = {}
        for side, stream in streams.items():
            paths[side] = os.path.join(tmp, side + ".pdf")
            stream.seek(0)
            with open(paths[side], "wb") as handle:
                shutil.copyfileobj(stream, handle)
            stream.seek(0)

        def run(side):
            try:
                return ocr_pdf(paths[side])
            except OcrUnavailableError as error:
                logging.getLogger(__name__).warning("OCR stage failed for %s: %s", side, error)
                return error

        # Both sides OCR at the same time; each runner is its own process.
        with ThreadPoolExecutor(max_workers=2) as pool:
            data = dict(zip(paths, pool.map(run, paths)))
        if all(isinstance(data[side], dict) for side in paths):
            locked = {side: set(corrections[side]) for side in paths}
            data = _pair_scan_tables(paths, data, locked)
            data = cross_check(paths, data, locked)
        unavailable = {}
        for side in paths:
            if isinstance(data[side], OcrUnavailableError):
                marker = data[side].marker()
                result[side] = []
                # The runner's plan says no page needed OCR: nothing was lost, the result stays as it is.
                if marker["pages"] != []:
                    unavailable[side] = marker
            else:
                result[side] = public_ocr_pages(data[side], corrections[side])
    # A side whose OCR could not run is carried as a marker: the comparison job reports every page that
    # needed OCR as failed (OCR_UNAVAILABLE) instead of returning a clean comparison.
    if unavailable:
        result["unavailable"] = unavailable
    return result if any(result.values()) else None


def _pair_scan_tables(paths, data, locked):
    """Re-read cells on registered tables before text cross-checking and user corrections."""
    dpi = ocr_dpi()
    if not 240 <= dpi <= 360 or engine_name() not in ("tesseract-adaptive", "tesseract-best-adaptive"):
        return data
    from app.extractors.ocr_lite.cells import paired_table_pages

    if not paired_table_pages(data):
        return data
    try:
        with tempfile.TemporaryDirectory(prefix="cd-ocr-table-pair-") as tmp:
            directory = Path(tmp)
            source, output = directory / "input.json", directory / "output.json"
            request = {"paths": paths, "data": data, "locked": [sorted(locked[side]) for side in ("old", "new")]}
            source.write_text(json.dumps(request, ensure_ascii=False), encoding="utf-8")
            with _runner_slot(20, "table registration") as timeout:
                if timeout <= 2:
                    return data
                command = [sys.executable, "-m", "app.extractors.ocr_lite.cells", str(source), str(output),
                           "--dpi", str(dpi), "--timeout", str(timeout - 1)]
                if run_isolated(command, Path(__file__).resolve().parents[2], tmp, timeout):
                    raise RuntimeError("table registration runner failed")
            result = _read_result(output)
    except (OSError, ValueError, RuntimeError, RecursionError, subprocess.SubprocessError,
            OcrUnavailableError) as error:
        logging.getLogger(__name__).warning("OCR table registration skipped: %s", error)
        return data
    if not result["pages"]:
        return data
    updated = {page["page_number"]: page for page in result["pages"]}
    return {
        side: {**doc, "pages": [updated[page["page_number"]][side] if page["page_number"] in updated else page
                               for page in doc["pages"]]}
        for side, doc in data.items()
    }
