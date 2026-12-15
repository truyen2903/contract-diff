"""Public B3 structured comparison operations for the local research UI."""

from fastapi import APIRouter, File, Form, Response, UploadFile

from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response
from app.schemas.comparison import StructuredTextRequest
from app.services.document_service import safe_filename
from app.services.structured_comparison_service import (
    compare_structured_document,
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
    ocr_corrections: str | None = Form(None, description="JSON {old: {line_id: text}, new: {...}}"),
):
    result = compare_structured_document(
        safe_filename(old_file.filename, "old_document.pdf"), old_file.file,
        safe_filename(new_file.filename, "new_document.pdf"), new_file.file,
        return_model=True, ocr_corrections=ocr_corrections,
    )
    return Response(content=serialize_structured_response(result), media_type="application/json")
