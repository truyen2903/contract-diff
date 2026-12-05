from app.core.config import MAX_PDF_PAGES, MAX_TEXT_CHARS
from app.core.jobs import compare_pdf_files, compare_pdf_files_with_meta
from app.core.worker import run_in_worker
from app.engines.text_diff import diff_words, diff_words_with_meta
from app.extractors.layout_cleaner import CombiningMarkRunError, check_combining_mark_runs
from app.services.document_service import DOCUMENT_ERRORS, document_error, http_error, validate_pdf_stream

_ORIG_DIFF_WORDS = diff_words
_ORIG_COMPARE_PDF_FILES = compare_pdf_files


def compare_text(old_text: str, new_text: str):
    try:
        check_combining_mark_runs(old_text)
        check_combining_mark_runs(new_text)
    except CombiningMarkRunError as error:
        raise http_error(422, error.code, str(error)) from error

    # Hai chuỗi giống hệt thì không có thay đổi: không cần tạo worker.
    approximated = False
    if old_text == new_text:
        changes = []
    elif diff_words is _ORIG_DIFF_WORDS:
        changes, approximated = run_in_worker(diff_words_with_meta, old_text, new_text)
    else:
        changes = run_in_worker(diff_words, old_text, new_text)

    response = {
        "is_identical": old_text == new_text,
        "is_token_identical": len(changes) == 0,
        "old_length": len(old_text),
        "new_length": len(new_text),
        "changes": changes,
    }
    if approximated:
        response["diff_approximated"] = True
    return response


def compare_document(old_filename, old_file_stream, new_filename, new_file_stream):
    # Kiểm tra rẻ cả hai tệp trước khi giao cho worker parse.
    validate_pdf_stream(old_filename, old_file_stream, side="old")
    validate_pdf_stream(new_filename, new_file_stream, side="new")

    approximated = False
    try:
        if compare_pdf_files is _ORIG_COMPARE_PDF_FILES:
            old_pages, new_pages, changes, approximated = run_in_worker(
                compare_pdf_files_with_meta, MAX_PDF_PAGES, MAX_TEXT_CHARS,
                files=[old_file_stream, new_file_stream],
                expected_errors=DOCUMENT_ERRORS,
            )
        else:
            old_pages, new_pages, changes = run_in_worker(
                compare_pdf_files, MAX_PDF_PAGES, MAX_TEXT_CHARS,
                files=[old_file_stream, new_file_stream],
                expected_errors=DOCUMENT_ERRORS,
            )
    except DOCUMENT_ERRORS as error:
        # Worker ghi side ("old"/"new") vào lỗi để biết tệp nào hỏng.
        side = getattr(error, "side", None)
        filename = old_filename if side == "old" else (new_filename if side == "new" else None)
        raise document_error(filename, error, side=side) from error

    old_document = {"filename": old_filename, "page_count": len(old_pages), "pages": old_pages}
    new_document = {"filename": new_filename, "page_count": len(new_pages), "pages": new_pages}

    needs_review = approximated or any(
        page["warnings"] for page in old_document["pages"] + new_document["pages"]
    )

    response = {
        "old_document": old_document,
        "new_document": new_document,
        "changes": changes,
        "needs_review": needs_review,
    }
    if approximated:
        response["diff_approximated"] = True
    return response