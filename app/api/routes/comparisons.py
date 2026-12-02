from fastapi import APIRouter, UploadFile

from app.schemas.comparison import TextComparisonRequest, TextComparisonResponse, PDFComparisonResponse
from app.services.comparison_service import compare_text, compare_document
from app.services.document_service import safe_filename

router = APIRouter()


@router.post("/text", response_model=TextComparisonResponse)
def compare_text_endpoint(payload: TextComparisonRequest):
    result = compare_text(payload.old_text, payload.new_text)
    return result


@router.post("/pdf", response_model=PDFComparisonResponse)
def compare_document_endpoint(old_file: UploadFile, new_file: UploadFile):
    return compare_document(
        safe_filename(old_file.filename, "old_document.pdf"),
        old_file.file,
        safe_filename(new_file.filename, "new_document.pdf"),
        new_file.file,
    )
