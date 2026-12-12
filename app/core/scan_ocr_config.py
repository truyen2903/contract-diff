"""Opt-in intent for first-class OCR."""

import os


def scan_ocr_opt_in_requested() -> bool:
    return os.environ.get("OCR_FIRST_CLASS_ENABLED") == "1"
