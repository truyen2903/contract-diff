"""Job thuần chạy trong worker con: không import FastAPI, nhận đường dẫn và giới hạn tường minh."""

import json
import pickle
import time

from app.core import config
from app.core.worker import _has_memory_error
from app.engines.alignment_budget import AlignmentResultTooLargeError, StructureTooLargeError
from app.engines.text_diff import diff_words, diff_words_with_meta
from app.engines.text_mapping import build_document_text, span_to_page_locations
from app.extractors.layout_cleaner import check_combining_mark_runs
from app.extractors.pdf_extractor import PDFResourceLimitError, TextTooLongError, extract_pdf


def _job_deadline() -> float:
    return time.monotonic() + max(1.0, config.COMPARISON_TIMEOUT_SECONDS - 1.0)


def extract_pdf_file(path, max_pages, max_text_chars=None):
    deadline = _job_deadline()
    try:
        with open(path, "rb") as file_stream:
            return extract_pdf(file_stream, max_pages, max_text_chars=max_text_chars, deadline=deadline)
    except PDFResourceLimitError:
        raise
    except Exception as error:
        if _has_memory_error(error):
            raise PDFResourceLimitError("Tệp PDF vượt quá giới hạn bộ nhớ xử lý") from None
        raise


def compare_pdf_files_with_meta(old_path, new_path, max_pages, max_text_chars):
    deadline = _job_deadline()
    pages = {}
    data = {}
    for side, path in (("old", old_path), ("new", new_path)):
        try:
            with open(path, "rb") as file_stream:
                pages[side] = extract_pdf(file_stream, max_pages, max_text_chars=max_text_chars, deadline=deadline)
            data[side] = build_document_text(pages[side])
            if len(data[side]["fulltext"]) > max_text_chars:
                raise TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")
            check_combining_mark_runs(data[side]["fulltext"])
        except PDFResourceLimitError as error:
            error.side = side
            raise
        except Exception as error:
            if _has_memory_error(error):
                wrapped = PDFResourceLimitError("Tệp PDF vượt quá giới hạn bộ nhớ xử lý")
                wrapped.side = side
                raise wrapped from None
            if isinstance(error, ValueError):
                error.side = side
                raise
            raise

    changes, approximated = diff_words_with_meta(data["old"]["fulltext"], data["new"]["fulltext"])
    for change in changes:
        change["old_locations"] = span_to_page_locations(change["old_span"], data["old"]["page_ranges"])
        change["new_locations"] = span_to_page_locations(change["new_span"], data["new"]["page_ranges"])
    return pages["old"], pages["new"], changes, approximated


def compare_pdf_files(old_path, new_path, max_pages, max_text_chars):
    old_pages, new_pages, changes, _ = compare_pdf_files_with_meta(old_path, new_path, max_pages, max_text_chars)
    return old_pages, new_pages, changes


def check_compact_size(result):
    # Include the same envelope and default pickle protocol used by the multiprocessing pipe.
    if len(pickle.dumps(("ok", result))) > config.MAX_COMPACT_BYTES:
        raise AlignmentResultTooLargeError("compact pickle exceeds 8 MiB")
    if isinstance(result, dict) and "b3_schema_version" in result:
        from app.schemas.alignment import serialize_structured_response
        encoded_bytes = serialize_structured_response(result)
    else:
        encoded_bytes = json.dumps(result, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(encoded_bytes) > config.MAX_COMPACT_BYTES:
        raise AlignmentResultTooLargeError("compact JSON exceeds 8 MiB")


def structured_job(old_input, new_input, source_type, max_text_chars, max_pages=None):
    from app.engines.compact_alignment import build_result
    from app.extractors.pdf_extractor import extract_pdf_lines
    from app.parsers.contract_parser import parse_contract_pages

    deadline = _job_deadline()
    trees = []
    for side, value in (("old", old_input), ("new", new_input)):
        try:
            if source_type == "PDF_DIGITAL":
                with open(value, "rb") as stream:
                    pages = extract_pdf_lines(stream, max_pages, max_text_chars=max_text_chars, deadline=deadline)
            else:
                pages = [{"page_number": 1, "text": value}]
            length = sum(len(p["text"]) for p in pages) + 2 * max(0, len(pages) - 1)
            if length > max_text_chars:
                raise TextTooLongError(f"văn bản vượt quá {max_text_chars} ký tự")
            tree = parse_contract_pages(pages, source_type)
            if len(tree["nodes"]) > config.MAX_STRUCTURE_NODES:
                raise StructureTooLargeError(f"structure exceeds {config.MAX_STRUCTURE_NODES} nodes")
            trees.append(tree)
        except PDFResourceLimitError as error:
            error.side = side
            raise
        except Exception as error:
            if _has_memory_error(error):
                wrapped = PDFResourceLimitError("Tệp PDF vượt quá giới hạn bộ nhớ xử lý")
                wrapped.side = side
                raise wrapped from None
            if isinstance(error, ValueError):
                error.side = side
                raise
            raise
    result = build_result(*trees)
    check_compact_size(result)
    return result


def compare_structured_texts(old_text, new_text, max_text_chars=config.MAX_TEXT_CHARS):
    return structured_job(old_text, new_text, "PLAIN_TEXT", max_text_chars)


def compare_structured_pdf_files(old_path, new_path, max_pages=config.MAX_PDF_PAGES,
                                 max_text_chars=config.MAX_TEXT_CHARS):
    return structured_job(old_path, new_path, "PDF_DIGITAL", max_text_chars, max_pages)
