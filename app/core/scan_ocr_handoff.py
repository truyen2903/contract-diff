"""Scoped scan -> AEDD parse helper (P5a).

Takes the physical page records of one scan side (the full physical count, with every page
marked INCLUDED, EXCLUDED or UNSELECTED) and returns the parsed document structure.  Excluded
and unselected pages are empty, non-evidence placeholders: they keep the physical count and
positions, never contribute text, and form a barrier that stops clause ownership, headings,
titles and tables from continuing across them.  An included page whose text is blank (a
confirmed blank page) is NOT a barrier.

Importing this module does not import the OCR engine: it only depends on the parser.
"""

from __future__ import annotations

from app.parsers.contract_parser import parse_contract_pages

INCLUDED = "INCLUDED"
EXCLUDED = "EXCLUDED"
UNSELECTED = "UNSELECTED"
_STATES = frozenset({INCLUDED, EXCLUDED, UNSELECTED})
MAX_PHYSICAL_PAGES = 100


class ScanHandoffError(ValueError):
    """The physical page records are not a valid, complete, consecutive list."""


def scan_pages_and_scope(physical_pages: list[dict]) -> tuple[list[dict], dict]:
    """Validate physical records and return (parser pages, parser scope)."""
    if not isinstance(physical_pages, list) or not 1 <= len(physical_pages) <= MAX_PHYSICAL_PAGES:
        raise ScanHandoffError("physical page count out of range")
    pages: list[dict] = []
    gap_pages: set[int] = set()
    for expected, record in enumerate(physical_pages, start=1):
        if not isinstance(record, dict):
            raise ScanHandoffError("invalid physical page record")
        number, state, text = record.get("physical_page"), record.get("state"), record.get("text", "")
        if type(number) is not int or type(state) is not str or type(text) is not str:
            raise ScanHandoffError("invalid physical page record")
        if number != expected:
            raise ScanHandoffError("physical pages must be consecutive from 1")
        if state not in _STATES:
            raise ScanHandoffError("invalid physical page record")
        if state == INCLUDED:
            pages.append({"page_number": expected, "text": text})
        else:
            gap_pages.add(expected)
            pages.append({"page_number": expected, "text": ""})
    if len(gap_pages) == len(pages):
        raise ScanHandoffError("no included page")
    return pages, {"gap_pages": frozenset(gap_pages), "scoped": True, "page_local_tables": True}


def parse_scan_side(physical_pages: list[dict]) -> dict:
    """Parse one scan side as scoped PLAIN_TEXT pages with layout cleaning off."""
    pages, scope = scan_pages_and_scope(physical_pages)
    structure = parse_contract_pages(pages, "PLAIN_TEXT", enable_layout_cleaning=False, scope=scope)
    structure["scan_scope"] = {
        "physical_count": len(pages),
        "included_pages": [p["page_number"] for p in pages if p["page_number"] not in scope["gap_pages"]],
        "excluded_pages": sorted(scope["gap_pages"]),
    }
    return structure
