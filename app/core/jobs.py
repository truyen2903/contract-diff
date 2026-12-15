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


def structured_job(old_input, new_input, source_type, max_text_chars, max_pages=None):
    from app.engines.compact_alignment import build_result
    from app.extractors.pdf_extractor import extract_pdf_lines
    from app.parsers.contract_parser import parse_contract_pages

    deadline = _job_deadline()
    inputs = (("old", old_input), ("new", new_input))
    page_sets = {}
    dimensions = {}
    trees = {}
    ocr_meta = {}
    # Error precedence as on the candidate: old side (extract, length, parse, node cap) before anything of the new side.
    # Digital pages (even with embedded images) never run OCR and are parsed immediately.
    scans = {"old": [], "new": []}
    digital_images = {"old": [], "new": []}
    pending = []
    deferred = None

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
            if pending:
                deferred = (error, side)
                break
            _raise_side_error(error, side)
        if source_type == "PDF_DIGITAL":
            from app.extractors.ocr_bridge import digital_image_pages, scanned_page_candidates

            scans[side] = scanned_page_candidates(page_sets[side]) if config.ocr_enabled() else []
            digital_images[side] = digital_image_pages(page_sets[side])
            if side == "old":
                try:
                    _check_text_length("old")
                except Exception as error:
                    _raise_side_error(error, "old")
            if pending or scans[side]:
                pending.append(side)
                continue
        _parse(side)

    if pending:
        from app.extractors.ocr_bridge import apply_ocr, check_ocr_page_limit

        active_scans = {s: scans[s] for s in pending}
        if sum(len(v) for v in active_scans.values()) > config.OCR_MAX_PAGES_PER_REQUEST:
            if "old" in pending and any((p.get("text") or "").replace("\x00", "").strip() for p in page_sets["old"]):
                _parse("old")
            check_ocr_page_limit(active_scans)

        ocr_targets = {side: page_sets[side] for side in pending if scans[side]}
        if ocr_targets:
            try:
                ocr_meta = apply_ocr(ocr_targets, dict(inputs), deadline=deadline, max_pages=max_pages)
            except PDFResourceLimitError:
                raise
            except Exception as error:
                if _has_memory_error(error):
                    raise PDFResourceLimitError("Tệp PDF vượt quá giới hạn bộ nhớ xử lý") from None
                raise
        for side in pending:
            if side not in trees:
                _parse(side)
    if deferred is not None:
        _raise_side_error(*deferred)
    # Use the shared extraction clock for automatic tiers and reserve time for
    # response serialization and IPC before the outer worker timeout.
    result = build_result(trees["old"], trees["new"], tier_deadline=deadline - 3.0)
    documents = (result["old_document"], result["new_document"])
    for side, document in (("old", result["old_document"]), ("new", result["new_document"])):
        if side in dimensions:
            _add_pdf_overlay(document, dimensions[side], trees[side])
    if ocr_meta:
        from app.extractors.ocr_bridge import attach_ocr_review

        attach_ocr_review(result, ocr_meta)
    if source_type == "PDF_DIGITAL":
        from app.extractors.ocr_bridge import attach_digital_image_pages_warning

        attach_digital_image_pages_warning(result, digital_images)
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


def _raise_side_error(error, side):
    tagged = _tag_side_error(error, side)
    if tagged is not error:
        raise tagged from None
    raise error


def _tag_side_error(error, side):
    """Attach the failing side to input errors (same rules as before the OCR split into two loops)."""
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


def fit_scan_compare_size(result: dict) -> dict:
    """Enforce 8 MiB pickle & JSON limits for scan compare (F-12): drop overlay geometry, then scan edit excerpts."""
    try:
        check_compact_size(result)
        return result
    except AlignmentResultTooLargeError:
        pass

    documents = (result["old_document"], result["new_document"])
    had_overlay = any(
        "page_dimensions" in doc or any("layout_boxes" in node for node in doc["nodes"])
        for doc in documents
    )
    if had_overlay:
        for doc in documents:
            doc.pop("page_dimensions", None)
            for node in doc["nodes"]:
                node.pop("layout_boxes", None)
        try:
            check_compact_size(result)
            return result
        except AlignmentResultTooLargeError:
            pass

    scan_ocr = result.get("scan_ocr")
    shed_excerpts = False
    if isinstance(scan_ocr, dict):
        for side in ("old", "new"):
            side_scope = scan_ocr[side]
            if any(page["edits"] for page in side_scope["pages"]):
                for page in side_scope["pages"]:
                    page["edits"] = []
                side_scope["edits_truncated"] = True
                shed_excerpts = True
    if shed_excerpts:
        check_compact_size(result)
        return result
    raise AlignmentResultTooLargeError("compact result exceeds 8 MiB")


def compare_structured_texts(old_text, new_text, max_text_chars=config.MAX_TEXT_CHARS):
    return structured_job(old_text, new_text, "PLAIN_TEXT", max_text_chars)


def compare_structured_pdf_files(old_path, new_path, max_pages=config.MAX_PDF_PAGES,
                                 max_text_chars=config.MAX_TEXT_CHARS):
    return structured_job(old_path, new_path, "PDF_DIGITAL", max_text_chars, max_pages)
