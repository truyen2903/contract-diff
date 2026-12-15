"""Job thuần chạy trong worker con: không import FastAPI, nhận đường dẫn và giới hạn tường minh."""

import json
import math
import pickle
import time

from app.core import config
from app.core.worker import _has_memory_error
from app.engines.alignment_budget import AlignmentResultTooLargeError, StructureTooLargeError
from app.engines.text_diff import diff_words, diff_words_with_meta
from app.engines.text_mapping import build_document_text, span_to_page_locations
from app.extractors.layout_cleaner import (
    TRAILING_PAGE_NUMBER, build_lines, check_combining_mark_runs, mask_layout_lines, recognition_text,
)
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


def _layout_noise(pages, page_ranges):
    lines, _, _ = build_lines(pages)
    page_starts = {page["page_number"]: page["start"] for page in page_ranges}
    for line in mask_layout_lines(lines, pages):
        if line["masked"]:
            reason = line["mask_reason"]
            label = TRAILING_PAGE_NUMBER.sub("", recognition_text(line["text"]))
            key = (reason, "" if reason == "PAGE_NUMBER" else label)
            offset = page_starts[line["page_number"]]
            yield key, offset + line["raw_start"], offset + line["raw_end"]


def _mask_diff_text(raw, noise, common):
    chunks = []
    cursor = 0
    seen = set(common)
    for key, start, end in noise:
        # Keep one occurrence of a label unique to this document so edits
        # to the running text still appear in the diff.
        if key in seen:
            chunks.extend((raw[cursor:start], " " * (end - start)))
            cursor = end
        seen.add(key)
    chunks.append(raw[cursor:])
    return "".join(chunks)


def compare_pdf_files_with_meta(old_path, new_path, max_pages, max_text_chars):
    deadline = _job_deadline()
    pages = {}
    data = {}
    noise = {}
    for side, path in (("old", old_path), ("new", new_path)):
        try:
            with open(path, "rb") as file_stream:
                extracted = extract_pdf(
                    file_stream, max_pages, max_text_chars=max_text_chars, deadline=deadline, include_layout=True,
                )
            pages[side] = [
                {"page_number": page["page_number"], "text": page["text"],
                 "warnings": [w for w in page["warnings"] if w != "LINE_GEOMETRY_UNAVAILABLE"]}
                for page in extracted
            ]
            data[side] = build_document_text(pages[side])
            if len(data[side]["fulltext"]) > max_text_chars:
                raise TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")
            check_combining_mark_runs(data[side]["fulltext"])
            noise[side] = list(_layout_noise(extracted, data[side]["page_ranges"]))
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

    common_noise = {key for key, _, _ in noise["old"]} & {key for key, _, _ in noise["new"]}
    old_text = _mask_diff_text(data["old"]["fulltext"], noise["old"], common_noise)
    new_text = _mask_diff_text(data["new"]["fulltext"], noise["new"], common_noise)
    changes, approximated = diff_words_with_meta(old_text, new_text)
    for change in changes:
        for side in ("old", "new"):
            span = change[f"{side}_span"]
            change[f"{side}_locations"] = span_to_page_locations(span, data[side]["page_ranges"])
            if span is not None:
                change[f"{side}_text"] = data[side]["fulltext"][span["start"]:span["end"]]
    return pages["old"], pages["new"], changes, approximated


def compare_pdf_files(old_path, new_path, max_pages, max_text_chars):
    old_pages, new_pages, changes, _ = compare_pdf_files_with_meta(old_path, new_path, max_pages, max_text_chars)
    return old_pages, new_pages, changes


def _structured_json_upper_bound(result: dict, raw_json_bytes: int) -> int:
    """Upper bound for callers comparing raw and validated JSON byte sizes."""
    from app.schemas.alignment import serialize_structured_response

    return max(raw_json_bytes, len(serialize_structured_response(result)))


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


def _page_dimensions(pages):
    dimensions = []
    for page in pages:
        width, height = page.get("width", 0), page.get("height", 0)
        rotation = page.get("rotation")
        x0, top = page.get("x0", 0), page.get("top", 0)
        if (not all(math.isfinite(v) for v in (width, height, x0, top))
                or min(width, height) <= 0 or rotation not in (0, 90, 180, 270)):
            return []
        entry = {"page_number": page["page_number"], "width": width, "height": height, "rotation": rotation}
        if x0:
            entry["x0"] = x0
        if top:
            entry["top"] = top
        dimensions.append(entry)
    return dimensions


def _add_pdf_overlay(document, dimensions, tree):
    if dimensions:
        document["page_dimensions"] = dimensions
    for node, parsed in zip(document["nodes"], tree["nodes"], strict=True):
        boxes = [span["bbox"] for span in parsed["source_spans"]]
        if (len(boxes) > 1 and node.get("layout_bbox") is not None
                and all(box and all(math.isfinite(box[k]) for k in ("x0", "top", "x1", "bottom")) for box in boxes)):
            node["layout_boxes"] = boxes


def structured_job(old_input, new_input, source_type, max_text_chars, max_pages=None, ocr=None):
    from app.engines.compact_alignment import build_result
    from app.extractors.ocr_lite.service import apply_ocr, unavailable_pages
    from app.extractors.pdf_extractor import extract_pdf_lines
    from app.extractors.pdf_scope import attach_digital_image_pages_warning, digital_image_pages
    from app.parsers.contract_parser import parse_contract_pages

    deadline = _job_deadline()
    if ocr:
        ocr = {**ocr, "unavailable": dict(ocr.get("unavailable") or {})}
    inputs = (("old", old_input), ("new", new_input))
    page_sets = {}
    dimensions = {}
    trees = {}
    digital_images = {"old": [], "new": []}

    def _check_text_length(side):
        pages = page_sets[side]
        length = sum(len(p["text"]) for p in pages) + 2 * max(0, len(pages) - 1)
        if length > max_text_chars:
            raise TextTooLongError(f"văn bản vượt quá {max_text_chars} ký tự")

    def _parse(side):
        try:
            _check_text_length(side)
            tree = parse_contract_pages(page_sets[side], source_type)
            if len(tree["nodes"]) > config.MAX_STRUCTURE_NODES:
                raise StructureTooLargeError(f"structure exceeds {config.MAX_STRUCTURE_NODES} nodes")
            trees[side] = tree
        except Exception as error:
            _raise_side_error(error, side)

    # Error precedence: old side (extract, length, parse, node cap) before anything of the new side.
    for side, value in inputs:
        try:
            if source_type == "PDF_DIGITAL":
                with open(value, "rb") as stream:
                    page_sets[side] = extract_pdf_lines(stream, max_pages, max_text_chars=max_text_chars,
                                                        deadline=deadline)
                dimensions[side] = _page_dimensions(page_sets[side])
            else:
                page_sets[side] = [{"page_number": 1, "text": value}]
        except Exception as error:
            _raise_side_error(error, side)
        if source_type == "PDF_DIGITAL":
            digital_images[side] = digital_image_pages(page_sets[side])
            if ocr and side in ocr["unavailable"]:
                # OCR could not run for this file: every page that needed it is reported as not read.
                ocr[side] = unavailable_pages(page_sets[side], ocr["unavailable"][side])
                if not ocr[side]:
                    del ocr["unavailable"][side]
            if ocr and ocr.get(side):
                apply_ocr(page_sets[side], ocr[side])
        _parse(side)

    # Use the shared extraction clock for automatic tiers and reserve time for
    # response serialization and IPC before the outer worker timeout.
    result = build_result(trees["old"], trees["new"], tier_deadline=deadline - 3.0)
    documents = (result["old_document"], result["new_document"])
    for side, document in (("old", result["old_document"]), ("new", result["new_document"])):
        if side in dimensions:
            _add_pdf_overlay(document, dimensions[side], trees[side])
    if source_type == "PDF_DIGITAL":
        attach_digital_image_pages_warning(result, digital_images)
        if ocr:
            _attach_ocr(result, ocr)
    try:
        check_compact_size(result)
    except AlignmentResultTooLargeError:
        if not dimensions:
            raise
        # Preserve the existing comparison when optional geometry crosses the wire cap.
        for document in documents:
            document.pop("page_dimensions", None)
            for node in document["nodes"]:
                node.pop("layout_boxes", None)
        check_compact_size(result)
    return result


def _attach_ocr(result, ocr):
    from app.extractors.ocr_lite.service import (
        classify_ocr_changes, mark_uncompared_rows, ocr_unavailable_warning, ocr_warnings,
    )

    unavailable = ocr.get("unavailable") or {}
    by_side = {side: ocr.get(side) or [] for side in ("old", "new")}
    if not any(by_side.values()):
        return
    for side, pages in by_side.items():
        if not pages:
            continue
        document = result[side + "_document"]
        document["ocr_pages"] = pages
        warnings = set(ocr_warnings({side: pages}))
        if side in unavailable:
            warnings.add(ocr_unavailable_warning(side))
            # OCR_UNAVAILABLE stays one code per side at the top level too.
            result["warnings"] = sorted(set(result["warnings"]) | {ocr_unavailable_warning(side)})
        document["warnings"] = sorted(set(document["warnings"]) | warnings)
        document["needs_review"] = True
    # Top level: one combined code per kind (OCR_PAGES:old=1,2;new=1), as DIGITAL_IMAGE_PAGES.
    result["warnings"] = sorted(set(result["warnings"]) | set(ocr_warnings(by_side)))
    result["needs_review"] = True
    row_warnings = mark_uncompared_rows(result, by_side)
    result["warnings"] = sorted(set(result["warnings"]) | row_warnings)
    review = classify_ocr_changes(result, by_side)
    if review:
        result["ocr_review"] = review


def _raise_side_error(error, side):
    tagged = _tag_side_error(error, side)
    if tagged is not error:
        raise tagged from None
    raise error


def _tag_side_error(error, side):
    """Attach the failing side to input errors."""
    if isinstance(error, PDFResourceLimitError):
        error.side = side
        return error
    if _has_memory_error(error):
        wrapped = PDFResourceLimitError("Tệp PDF vượt quá giới hạn bộ nhớ xử lý")
        wrapped.side = side
        return wrapped
    if isinstance(error, ValueError):
        error.side = side
    return error


def compare_structured_texts(old_text, new_text, max_text_chars=config.MAX_TEXT_CHARS):
    return structured_job(old_text, new_text, "PLAIN_TEXT", max_text_chars)


def compare_structured_pdf_files(old_path, new_path, max_pages=config.MAX_PDF_PAGES,
                                 max_text_chars=config.MAX_TEXT_CHARS, ocr=None):
    return structured_job(old_path, new_path, "PDF_DIGITAL", max_text_chars, max_pages, ocr=ocr)
