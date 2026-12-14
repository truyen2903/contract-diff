"""Public B3 structured comparison operations for the local research UI."""

import functools

from fastapi import APIRouter, File, Request, Response, UploadFile
from pydantic import ValidationError
from starlette.requests import ClientDisconnect

from app.api.routes.scan_ocr import (
    ScanRequestError,
    _disconnect_aware,
    _one_header,
    _read_json,
    _registry,
    scan_error,
)
from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response
from app.schemas.comparison import StructuredTextRequest
from app.schemas.scan_ocr import CompareRequest
from app.services.document_service import safe_filename
from app.services.scan_ocr_service import operation_id
from app.services.structured_comparison_service import (
    compare_structured_document,
    compare_structured_ocr,
    compare_structured_text,
)


router = APIRouter()


@router.post("/text", response_model=StructuredComparisonResponse,
             summary="Compare two contract texts with structure and semantic signals")
def structured_text_endpoint(payload: StructuredTextRequest):
    result = compare_structured_text(payload.old_text, payload.new_text, return_model=True)
    return Response(content=serialize_structured_response(result), media_type="application/json")


@router.post("/pdf", response_model=StructuredComparisonResponse,
             summary="Compare two digital contract PDFs with structure and semantic signals")
def structured_pdf_endpoint(
    old_file: UploadFile = File(..., description="Old contract PDF"),
    new_file: UploadFile = File(..., description="New contract PDF"),
):
    result = compare_structured_document(
        safe_filename(old_file.filename, "old_document.pdf"), old_file.file,
        safe_filename(new_file.filename, "new_document.pdf"), new_file.file,
        return_model=True,
    )
    return Response(content=serialize_structured_response(result), media_type="application/json")


def _compare_token(request: Request, header_name: bytes) -> bytes:
    value = _one_header(request.scope, header_name, status=404, code="OCR_SESSION_NOT_FOUND")
    return b"" if value is None else value


@router.post("/ocr", summary="Compare reviewed first-class OCR/digital sessions (Experimental)")
async def structured_ocr_endpoint(request: Request) -> Response:
    from app.core.scan_ocr_worker import ScanCancelToken
    from app.core.worker import WorkerBusyError

    data = await _read_json(request)
    registry = _registry(request)
    try:
        payload = CompareRequest.model_validate(data)
    except ValidationError:
        raise ScanRequestError(422, "OCR_INVALID_REQUEST") from None
    operation_id(payload.operation_id)
    old_token = _compare_token(request, b"x-ocr-old-token")
    new_token = _compare_token(request, b"x-ocr-new-token")
    cancel_token = ScanCancelToken()
    if await request.is_disconnected():
        raise ClientDisconnect()
    try:
        raw = await _disconnect_aware(
            request,
            cancel_token,
            registry,
            functools.partial(compare_structured_ocr, registry, payload, old_token, new_token, cancel_token),
        )
    except WorkerBusyError:
        return scan_error(503, "SERVER_BUSY")
    return Response(content=raw, media_type="application/json")
