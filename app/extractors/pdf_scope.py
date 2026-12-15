"""Visual scope notice for digital PDFs.

Every structured PDF result carries the fixed ``scope_notice`` (attached by ``build_result``). Digital pages where
the layout pass reports an image emit one request-level review warning (``DIGITAL_IMAGE_PAGES:old=...;new=...``)
with sorted unique page numbers and ``needs_review=True``. Pages with an image and no extracted text keep the
page-level ``EMPTY_OR_SCANNED_PAGE`` warning from the layout cleaner; scanned PDFs are not supported.
"""

from __future__ import annotations

DIGITAL_IMAGE_PAGES = "DIGITAL_IMAGE_PAGES"


def _content(page: dict) -> str:
    return (page.get("text") or "").replace("\x00", "").strip()


def _page_has_image(page: dict) -> bool:
    if "has_images" in page and page["has_images"] is not None:
        return bool(page["has_images"])
    return float(page.get("image_coverage") or 0.0) > 0.0


def digital_image_pages(pages: list[dict]) -> list[int]:
    """Sorted page numbers where the layout pass reports an image and the page has extracted text."""
    return sorted({
        int(page["page_number"])
        for page in pages
        if _page_has_image(page) and bool(_content(page))
    })


def format_digital_image_pages_warning(
    old_pages: list[int] | set[int] | tuple[int, ...],
    new_pages: list[int] | set[int] | tuple[int, ...],
) -> str | None:
    """Format the deterministic request-level warning listing sorted old/new pages with reported images."""
    old_sorted = sorted({int(p) for p in old_pages if int(p) >= 1})
    new_sorted = sorted({int(p) for p in new_pages if int(p) >= 1})
    if not old_sorted and not new_sorted:
        return None
    parts: list[str] = []
    if old_sorted:
        parts.append(f"old={','.join(str(p) for p in old_sorted)}")
    if new_sorted:
        parts.append(f"new={','.join(str(p) for p in new_sorted)}")
    return f"{DIGITAL_IMAGE_PAGES}:{';'.join(parts)}"


def attach_digital_image_pages_warning(result: dict, digital_pages_by_side: dict[str, list[int]]) -> dict:
    """Attach the single request-level digital-image page warning (no extra PDF parsing)."""
    warning = format_digital_image_pages_warning(digital_pages_by_side.get("old", ()),
                                                 digital_pages_by_side.get("new", ()))
    if warning is None:
        return result
    result["warnings"] = sorted(set(result["warnings"]) | {warning})
    result["needs_review"] = True
    return result
