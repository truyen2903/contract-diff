from app.core.jobs import compare_structured_pdf_files, compare_structured_texts
from app.core.worker import run_in_worker
from app.engines.alignment_budget import AlignmentBudgetError, AlignmentResultTooLargeError, StructureTooLargeError
from app.extractors.layout_cleaner import CombiningMarkRunError, check_combining_mark_runs
from app.schemas.alignment import StructuredComparisonResponse
from app.schemas.comparison import TextComparisonRequest
from app.services.document_service import DOCUMENT_ERRORS, document_error, http_error, validate_pdf_stream
from pydantic import ValidationError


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


def compare_structured_document(old_filename, old_file_stream, new_filename, new_file_stream, *, return_model: bool = False):
    validate_pdf_stream(old_filename, old_file_stream, side="old")
    validate_pdf_stream(new_filename, new_file_stream, side="new")
    return run_structured(compare_structured_pdf_files, files=[old_file_stream, new_file_stream],
                          names={"old": old_filename, "new": new_filename}, sided=True, return_model=return_model)


def compare_structured_ocr(registry, payload, old_token: bytes, new_token: bytes, cancel_token) -> bytes:
    """Delegate dual-session OCR/digital comparison through the process-local scan registry."""
    return registry.compare(payload, old_token, new_token, cancel_token)
