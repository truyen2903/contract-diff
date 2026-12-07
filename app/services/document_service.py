import os
import re

from fastapi import HTTPException

from app.core.config import MAX_PDF_PAGES, MAX_TEXT_CHARS, MAX_UPLOAD_FILE_BYTES
from app.core.jobs import PDFResourceLimitError, TextTooLongError, extract_pdf_file
from app.core.worker import run_in_worker
from app.extractors.layout_cleaner import CombiningMarkRunError
from app.extractors.ocr_bridge import OCRPageLimitError
from app.extractors.pdf_extractor import InvalidPDFError, PDFPageLimitError

# Lỗi do input mà worker trả về; lỗi khác không bị dán nhãn thành lỗi của tệp.
DOCUMENT_ERRORS = (
    InvalidPDFError,
    PDFPageLimitError,
    TextTooLongError,
    PDFResourceLimitError,
    CombiningMarkRunError,
)


def safe_filename(filename: str | None, fallback: str) -> str:
    """F-18 / N4-9: Strip Unix & Windows path segments and control chars from uploaded filenames."""
    raw = filename or ""
    # Split on both '/' and '\\' so traversal on either OS collapses strictly to basename.
    parts = re.split(r"[/\\]+", raw)
    base = next((p for p in reversed(parts) if p), "")
    cleaned = re.sub(r"[\x00-\x1f\x7f]", "_", base).strip()
    if not cleaned or cleaned in (".", ".."):
        return fallback
    return cleaned[:128]


def http_error(status_code, error_code, detail, side=None):
    body = {"error_code": error_code, "detail": detail}
    if side in ("old", "new"):
        body["side"] = side
    return HTTPException(
        status_code=status_code,
        detail=body,
    )

def validate_pdf_stream(filename, file_stream, side=None):
    # Kiểm tra rẻ trước khi parse: kích thước bằng seek, không đọc toàn tệp.
    size = file_stream.seek(0, os.SEEK_END)
    file_stream.seek(0)
    if size > MAX_UPLOAD_FILE_BYTES:
        raise http_error(413, "PAYLOAD_TOO_LARGE", f"{filename}: tệp vượt quá {MAX_UPLOAD_FILE_BYTES} byte", side=side)
    header = file_stream.read(5)
    file_stream.seek(0)
    if header != b"%PDF-":
        raise http_error(400, "INVALID_OR_ENCRYPTED_PDF", f"{filename}: không phải tệp PDF", side=side)

def document_error(filename, error, side=None):
    prefix = f"{filename}: " if filename else ""
    if isinstance(error, OCRPageLimitError):
        return http_error(422, OCRPageLimitError.code, f"{prefix}{error}", side=side)
    if isinstance(error, InvalidPDFError):
        return http_error(400, "INVALID_OR_ENCRYPTED_PDF", f"{prefix}{error}", side=side)
    if isinstance(error, PDFPageLimitError):
        return http_error(422, "PDF_TOO_MANY_PAGES", f"{prefix}{error}", side=side)
    if isinstance(error, PDFResourceLimitError):
        return http_error(422, "PDF_RESOURCE_LIMIT_EXCEEDED", f"{prefix}{error}", side=side)
    if isinstance(error, CombiningMarkRunError):
        return http_error(422, "INVALID_TEXT_COMBINING_RUN", f"{prefix}{error}", side=side)
    return http_error(422, "TEXT_TOO_LONG", f"{prefix}{error}", side=side)

def extract_document(filename, file_stream):
    validate_pdf_stream(filename, file_stream)
    try:
        pages = run_in_worker(
            extract_pdf_file,
            MAX_PDF_PAGES,
            MAX_TEXT_CHARS,
            files=[file_stream],
            expected_errors=DOCUMENT_ERRORS,
        )
    except DOCUMENT_ERRORS as error:
        raise document_error(filename, error) from error
    page_count = len(pages)
    return {
    "filename":filename,
    "page_count":page_count,
    "pages":pages   
            }

