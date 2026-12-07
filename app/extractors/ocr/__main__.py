"""CLI entrypoint: `python -m app.extractors.ocr --pdf FILE --out OUT.json`.

Always writes valid JSON conforming to the OCR interface contract even on degraded/timeout runs.
"""

from __future__ import annotations

import argparse
import sys
import time

from app.extractors.ocr.limits import (
    DEFAULT_MAX_PAGE_PIXELS,
    DEFAULT_MAX_PAGES,
    DEFAULT_PAGE_TIMEOUT_S,
    DEFAULT_TESSERACT_TIMEOUT_S,
    DEFAULT_TOTAL_TIMEOUT_S,
    OCREngineUnavailableError,
    OCRInvalidPDFError,
    OCRLimits,
    OCRResourceLimitError,
    OCRTimeoutError,
    get_peak_rss_mb,
)
from app.extractors.ocr.models import OCRDocumentResult, OCRPageResult
from app.extractors.ocr.pipeline import _atomic_write_json, process_pdf_to_json_file


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.extractors.ocr",
        description="Offline Adaptive OCR extractor for ContractDiff (Tesseract + OpenCV).",
    )
    parser.add_argument("--pdf", required=True, help="Path to input PDF file.")
    parser.add_argument("--out", required=True, help="Path to output JSON file.")
    parser.add_argument(
        "--lang",
        default="vie+eng",
        help="Tesseract language specification (default: vie+eng).",
    )
    parser.add_argument(
        "--max-pages",
        type=int,
        default=DEFAULT_MAX_PAGES,
        help=f"Maximum allowed PDF pages (default: {DEFAULT_MAX_PAGES}).",
    )
    parser.add_argument(
        "--max-pixels",
        type=int,
        default=DEFAULT_MAX_PAGE_PIXELS,
        help=f"Maximum rendered pixels per page (default: {DEFAULT_MAX_PAGE_PIXELS}).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_TOTAL_TIMEOUT_S,
        help=f"Total timeout in seconds (default: {DEFAULT_TOTAL_TIMEOUT_S}).",
    )
    parser.add_argument(
        "--page-timeout",
        type=float,
        default=DEFAULT_PAGE_TIMEOUT_S,
        help=f"Per-page timeout in seconds (default: {DEFAULT_PAGE_TIMEOUT_S}).",
    )
    parser.add_argument(
        "--tesseract-timeout",
        type=float,
        default=DEFAULT_TESSERACT_TIMEOUT_S,
        help=f"Per-Tesseract-call timeout in seconds (default: {DEFAULT_TESSERACT_TIMEOUT_S}).",
    )
    parser.add_argument(
        "--max-image-pixels",
        type=int,
        default=OCRLimits().max_image_pixels,
        help="Maximum declared embedded-image pixels per page; larger pages are not rendered (located warning).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    t0 = time.monotonic()
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    limits = OCRLimits(
        max_pages=args.max_pages,
        max_page_pixels=args.max_pixels,
        total_timeout_s=args.timeout,
        page_timeout_s=args.page_timeout,
        tesseract_timeout_s=args.tesseract_timeout,
        max_image_pixels=args.max_image_pixels,
    )
    try:
        process_pdf_to_json_file(
            args.pdf,
            args.out,
            limits=limits,
            lang=args.lang,
        )
        return 0
    except OCRTimeoutError as exc:
        # Degrade cleanly: CLI must always write valid JSON rather than aborting without output!
        fallback_doc = OCRDocumentResult(
            pages=[
                OCRPageResult(
                    page=1,
                    width=595.0,
                    height=842.0,
                    rotation=0,
                    source="OCR",
                    text="",
                    lines=[],
                    warnings=[
                        f"OCR_TIMEOUT_DEGRADED: {exc}",
                        "EMPTY_RESULT",
                        "OCR_UNVERIFIED bbox=[0.00,0.00,595.00,842.00] cli_timeout_degraded",
                    ],
                )
            ],
            timing_s=max(0.0, time.monotonic() - t0),
            peak_rss_mb=get_peak_rss_mb(),
        )
        _atomic_write_json(args.out, fallback_doc.to_dict())
        return 0
    except (OCRInvalidPDFError, OCRResourceLimitError, OCREngineUnavailableError) as exc:
        # Write valid degraded JSON even when PDF is unreadable/limit-exceeded so consumers always get valid JSON
        try:
            err_doc = OCRDocumentResult(
                pages=[],
                timing_s=max(0.0, time.monotonic() - t0),
                peak_rss_mb=get_peak_rss_mb(),
            )
            _atomic_write_json(args.out, err_doc.to_dict())
        except Exception:
            pass
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        try:
            err_doc = OCRDocumentResult(
                pages=[],
                timing_s=max(0.0, time.monotonic() - t0),
                peak_rss_mb=get_peak_rss_mb(),
            )
            _atomic_write_json(args.out, err_doc.to_dict())
        except Exception:
            pass
        print(f"INTERNAL ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
