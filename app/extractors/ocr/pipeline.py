"""End-to-end Adaptive OCR pipeline over single-snapshot PDF bytes with zero cross-document state."""

from __future__ import annotations

from io import BytesIO
import json
import os
import tempfile

import pdfplumber
from pdfminer.pdfinterp import PDFResourceManager

from app.core.worker import PDFExtractionTimeoutError, PDFResourceLimitError
from app.extractors import pdf_extractor
from app.extractors.ocr.detect import extract_digital_page_visibility, inspect_page
from app.extractors.ocr.engine import ocr_full_page, ocr_mixed_page
from app.extractors.ocr.geometry import (
    bbox_iou,
    clamp_bbox,
    displayed_bbox_to_unrotated,
    get_unrotated_cropbox_info,
)
from app.extractors.ocr.limits import (
    DeadlineTracker,
    OCRInvalidPDFError,
    OCRLimits,
    OCRRenderError,
    OCRResourceLimitError,
    OCRTimeoutError,
    get_peak_rss_mb,
    read_validated_pdf_bytes,
)
from app.extractors.ocr.models import OCRDocumentResult, OCRPageResult
from app.extractors.ocr.render import (
    PDFBytesDocument,
    count_pdfminer_page_image_pixels,
    render_pdfium_page_gray,
)
from app.extractors.ocr.tesseract import is_tesseract_available, run_tesseract_tsv


def _atomic_write_json(out_path: str, data: dict) -> None:
    payload = json.dumps(data, ensure_ascii=False, indent=2)
    out_abs = os.path.abspath(out_path)
    out_dir = os.path.dirname(out_abs)
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)

    tmp_fd, tmp_name = tempfile.mkstemp(prefix=".ocr_out_", suffix=".tmp", dir=out_dir or None)
    try:
        with os.fdopen(tmp_fd, "w", encoding="utf-8") as handle:
            handle.write(payload)
            handle.write("\n")
        os.replace(tmp_name, out_abs)
    except BaseException:
        try:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
        except OSError:
            pass
        raise


def process_pdf(
    pdf_path: str,
    *,
    limits: OCRLimits | None = None,
    lang: str = "vie+eng",
    tesseract_binary: str = "tesseract",
) -> OCRDocumentResult:
    """Extract digital and scanned/mixed PDF pages from one immutable byte snapshot (zero path caching)."""
    eff_limits = limits or OCRLimits()
    deadline = DeadlineTracker(
        total_timeout_s=eff_limits.total_timeout_s,
        page_timeout_s=eff_limits.page_timeout_s,
    )
    pdf_bytes = read_validated_pdf_bytes(pdf_path, eff_limits)

    try:
        page_count = pdf_extractor.count_pdf_pages(BytesIO(pdf_bytes), eff_limits.max_pages)
    except PDFResourceLimitError as exc:
        raise OCRResourceLimitError(str(exc)) from exc
    except PDFExtractionTimeoutError as exc:
        raise OCRTimeoutError(str(exc)) from exc
    except Exception as exc:
        raise OCRInvalidPDFError(f"Invalid or password-protected PDF: {exc}") from exc

    if page_count <= 0:
        raise OCRInvalidPDFError("PDF contains zero pages")
    if page_count > eff_limits.max_pages:
        raise OCRResourceLimitError(f"PDF page count exceeds limit of {eff_limits.max_pages} pages")

    plumber_pdf = None
    pdf_doc = PDFBytesDocument(pdf_bytes=pdf_bytes)
    pages_out: list[OCRPageResult] = []

    try:
        try:
            plumber_pdf = pdfplumber.open(BytesIO(pdf_bytes))
        except Exception as exc:
            raise OCRInvalidPDFError(f"Failed to open PDF with pdfplumber: {exc}") from exc

        rsrcmgr = PDFResourceManager(caching=True)
        budget = pdf_extractor._PreflightBudget(deadline=deadline.total_deadline)

        for page_idx, pl_page in enumerate(plumber_pdf.pages):
            page_num = page_idx + 1
            width_pt, height_pt, rotation, disp_offset_x, disp_offset_y = get_unrotated_cropbox_info(pl_page)

            try:
                deadline.start_page(eff_limits.page_timeout_s)
            except OCRTimeoutError:
                pdf_extractor._close_page(pl_page)
                pages_out.append(
                    OCRPageResult(
                        page=page_num,
                        width=width_pt,
                        height=height_pt,
                        rotation=rotation,
                        source="OCR",
                        text="",
                        lines=[],
                        warnings=[
                            "OCR_CONTENT_UNVERIFIED",
                            "OCR_DOCUMENT_TIMEOUT_DEGRADED",
                            "EMPTY_RESULT",
                            f"OCR_UNVERIFIED bbox=[0.00,0.00,{width_pt:.2f},{height_pt:.2f}] document_timeout_unprocessed_page",
                        ],
                    )
                )
                continue

            budget.deadline = deadline.effective_deadline()

            preflight_timed_out = False
            extracted_digital = None
            decode_px = 0
            pl_image_boxes: list[list[float]] = []
            try:
                try:
                    pdf_extractor._preflight_page(pl_page, rsrcmgr, budget, None)
                    decode_px = count_pdfminer_page_image_pixels(pl_page)
                    extracted_digital = extract_digital_page_visibility(
                        pl_page,
                        width_pt,
                        height_pt,
                        rotation,
                        disp_offset_x,
                        disp_offset_y,
                        rsrcmgr=rsrcmgr,
                    )
                    if extracted_digital is None:
                        raw_text, text_lines, raw_words, images = pdf_extractor._extract_page_fast(
                            pl_page,
                            need_layout=True,
                            need_words=True,
                        )
                    else:
                        raw_text = extracted_digital.all_raw_text
                        text_lines, raw_words = None, None
                        images = pl_page.images
                    for im_d in images or ():
                        pl_image_boxes.append(
                            displayed_bbox_to_unrotated(
                                [
                                    float(im_d["x0"]) - disp_offset_x,
                                    float(im_d["top"]) - disp_offset_y,
                                    float(im_d["x1"]) - disp_offset_x,
                                    float(im_d["bottom"]) - disp_offset_y,
                                ],
                                width_pt,
                                height_pt,
                                rotation,
                            )
                        )
                except PDFResourceLimitError as exc:
                    raise OCRResourceLimitError(str(exc)) from exc
                except PDFExtractionTimeoutError:
                    preflight_timed_out = True
                    raw_text, text_lines, raw_words, images = "", None, None, None
                except Exception as exc:
                    raise OCRInvalidPDFError(f"Corrupt PDF stream on page {page_num}: {exc}") from exc
            finally:
                pdf_extractor._close_page(pl_page)

            if preflight_timed_out:
                pages_out.append(
                    OCRPageResult(
                        page=page_num,
                        width=width_pt,
                        height=height_pt,
                        rotation=rotation,
                        source="OCR",
                        text="",
                        lines=[],
                        warnings=[
                            "OCR_CONTENT_UNVERIFIED",
                            "OCR_PAGE_TIMEOUT_DEGRADED",
                            "EMPTY_RESULT",
                            f"OCR_UNVERIFIED bbox=[0.00,0.00,{width_pt:.2f},{height_pt:.2f}] page_preflight_timeout",
                        ],
                    )
                )
                continue

            render_allowed = decode_px <= eff_limits.max_image_pixels
            preview_cache: dict[str, object] = {}

            def _get_preview(idx: int = page_idx, w_pt: float = width_pt, h_pt: float = height_pt):
                if "img" not in preview_cache:
                    try:
                        rem = deadline.remaining()
                        rp = render_pdfium_page_gray(
                            pdf_doc,
                            idx,
                            target_dpi=144,
                            max_pixels=eff_limits.max_page_pixels,
                            expected_width_pt=w_pt,
                            expected_height_pt=h_pt,
                            timeout_s=rem,
                        )
                        preview_cache["img"] = rp.gray
                        preview_cache["err"] = None
                    except OCRTimeoutError:
                        preview_cache["img"] = None
                        preview_cache["err"] = "timeout"
                    except (OCRRenderError, OCRInvalidPDFError):
                        preview_cache["img"] = None
                        preview_cache["err"] = "render_failed"
                return preview_cache["img"], preview_cache["err"]

            inspection = inspect_page(
                page_number=page_num,
                width=width_pt,
                height=height_pt,
                rotation=rotation,
                raw_text=raw_text,
                text_lines=text_lines,
                raw_words=raw_words,
                images=images,
                disp_offset_x=disp_offset_x,
                disp_offset_y=disp_offset_y,
                preview_render_fn=_get_preview if render_allowed else None,
                extracted_digital=extracted_digital,
                extra_image_bboxes_unrot=pl_image_boxes,
            )
            inspection.rotation = rotation

            if not render_allowed:
                cap_warnings = list(inspection.warnings) + ["OCR_IMAGE_DECODE_CAP_DEGRADED"]
                if not inspection.digital_lines:
                    cap_warnings.append("OCR_CONTENT_UNVERIFIED")
                disclosed_boxes: list[list[float]] = []
                cand_boxes = list(pl_image_boxes) + (
                    list(extracted_digital.image_bboxes_unrot) if extracted_digital is not None else []
                )
                for bx in cand_boxes:
                    cbx = clamp_bbox(bx, width_pt, height_pt)
                    if not any(bbox_iou(cbx, ex) >= 0.85 for ex in disclosed_boxes):
                        disclosed_boxes.append(cbx)
                        cap_warnings.append(
                            f"OCR_UNVERIFIED bbox=[{cbx[0]:.2f},{cbx[1]:.2f},{cbx[2]:.2f},{cbx[3]:.2f}] "
                            f"embedded_image_not_rendered_decode_cap={decode_px}px"
                        )
                if not disclosed_boxes:
                    cap_warnings.append(
                        f"OCR_UNVERIFIED bbox=[0.00,0.00,{width_pt:.2f},{height_pt:.2f}] "
                        f"embedded_image_not_rendered_decode_cap={decode_px}px"
                    )
                if not inspection.digital_lines and "EMPTY_RESULT" not in cap_warnings:
                    cap_warnings.append("EMPTY_RESULT")
                pages_out.append(
                    OCRPageResult(
                        page=page_num,
                        width=width_pt,
                        height=height_pt,
                        rotation=rotation,
                        source="PDF_TEXT" if inspection.digital_lines else "OCR",
                        text=inspection.raw_text,
                        lines=inspection.digital_lines,
                        warnings=cap_warnings,
                    )
                )
                continue

            has_hiding = bool(extracted_digital is not None and extracted_digital.hiding_constructs)

            if inspection.decision in ("PDF_TEXT", "BLANK_DIGITAL"):
                page_warns = list(inspection.warnings)
                # Directive C: if hiding constructs exist and we can afford an OCR check, cross-check rendered page!
                if (
                    inspection.decision == "PDF_TEXT"
                    and has_hiding
                    and is_tesseract_available(tesseract_binary)
                ):
                    try:
                        rem_chk = eff_limits.call_timeout(deadline, 2.0)
                    except OCRTimeoutError:
                        rem_chk = 0.0
                    if rem_chk >= 0.5:
                        prev_img, _ = _get_preview()
                        if prev_img is not None:
                            try:
                                chk_tsv = run_tesseract_tsv(
                                    prev_img,
                                    lang=lang,
                                    psm=6,
                                    dpi=144,
                                    timeout_s=rem_chk,
                                    binary=tesseract_binary,
                                )
                                ocr_toks = {tw.text.strip(".,;:()[]{}").casefold() for tw in chk_tsv if tw.text.strip()}
                                for dln in inspection.digital_lines:
                                    for dw in dln.words:
                                        dt = dw.text.strip(".,;:()[]{}").casefold()
                                        if dt and dt not in ocr_toks:
                                            bx = dw.bbox
                                            page_warns.append(
                                                f"OCR_UNVERIFIED bbox=[{bx[0]:.2f},{bx[1]:.2f},{bx[2]:.2f},{bx[3]:.2f}] "
                                                f"digital_text_disagrees_with_ocr"
                                            )
                            except Exception:
                                pass
                pages_out.append(
                    OCRPageResult(
                        page=page_num,
                        width=width_pt,
                        height=height_pt,
                        rotation=rotation,
                        source="PDF_TEXT",
                        text=inspection.raw_text,
                        lines=inspection.digital_lines,
                        warnings=page_warns,
                    )
                )
            elif inspection.decision == "MIXED":
                pages_out.append(
                    ocr_mixed_page(
                        pdf_doc,
                        page_idx,
                        page_number=page_num,
                        width_pt=width_pt,
                        height_pt=height_pt,
                        rotation=rotation,
                        digital_raw_text=inspection.raw_text,
                        digital_lines=inspection.digital_lines,
                        untexted_image_bboxes=inspection.untexted_image_bboxes,
                        initial_warnings=inspection.warnings,
                        mask_digital_words=not has_hiding,
                        limits=eff_limits,
                        deadline=deadline,
                        lang=lang,
                        binary=tesseract_binary,
                    )
                )
            else:
                pages_out.append(
                    ocr_full_page(
                        pdf_doc,
                        page_idx,
                        page_number=page_num,
                        width_pt=width_pt,
                        height_pt=height_pt,
                        rotation=rotation,
                        initial_warnings=inspection.warnings,
                        limits=eff_limits,
                        deadline=deadline,
                        lang=lang,
                        binary=tesseract_binary,
                    )
                )

    finally:
        pdf_doc.close()
        if plumber_pdf is not None:
            try:
                plumber_pdf.close()
            except Exception:
                pass

    return OCRDocumentResult(
        pages=pages_out,
        timing_s=deadline.elapsed_s(),
        peak_rss_mb=get_peak_rss_mb(),
    )


def process_pdf_to_json_file(
    pdf_path: str,
    out_path: str,
    *,
    limits: OCRLimits | None = None,
    lang: str = "vie+eng",
    tesseract_binary: str = "tesseract",
) -> OCRDocumentResult:
    result = process_pdf(
        pdf_path,
        limits=limits,
        lang=lang,
        tesseract_binary=tesseract_binary,
    )
    _atomic_write_json(out_path, result.to_dict())
    return result
