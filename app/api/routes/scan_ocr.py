"""Register first-class OCR routes while live containment is pending."""

from collections.abc import Callable
import functools
from typing import Any, TypeVar

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.scan_ocr_config import scan_ocr_opt_in_requested
from app.schemas.scan_ocr import ScanOCRUnavailable

_T = TypeVar("_T")

router = APIRouter(tags=["Experimental OCR"])


async def run_scan_facade(fn: Callable[..., _T], /, *args: Any, **kwargs: Any) -> _T:
    """Production async-to-sync offload seam for ScanContainmentManager facade calls."""
    import anyio

    if kwargs:
        return await anyio.to_thread.run_sync(functools.partial(fn, *args, **kwargs))
    return await anyio.to_thread.run_sync(fn, *args)


async def _unavailable() -> JSONResponse:
    if scan_ocr_opt_in_requested():
        status = 503
        error = ScanOCRUnavailable(
            error_code="OCR_CONTAINMENT_UNAVAILABLE",
            detail="Môi trường cách ly cho OCR chưa sẵn sàng",
        )
    else:
        status = 404
        error = ScanOCRUnavailable(error_code="OCR_DISABLED", detail="Tính năng OCR chưa được bật")
    return JSONResponse(
        error.model_dump(),
        status_code=status,
        headers={"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"},
    )


_SESSION = "/ocr/sessions/{id}"
_PAGE = _SESSION + "/pages/{page}"
for method, path in (
    ("POST", "/ocr/sessions"),
    ("GET", _SESSION),
    ("PUT", _SESSION + "/selection"),
    ("POST", _PAGE + "/preview"),
    ("GET", _PAGE + "/image"),
    ("POST", _PAGE + "/recognize"),
    ("GET", _PAGE),
    ("PUT", _PAGE + "/review"),
    ("POST", _SESSION + "/operations/{operation_id}/cancel"),
    ("POST", "/comparisons/structured/ocr"),
    ("DELETE", _SESSION),
):
    router.add_api_route(
        path,
        _unavailable,
        methods=[method],
        status_code=404,
        responses={
            404: {"model": ScanOCRUnavailable, "description": "OCR disabled"},
            503: {"model": ScanOCRUnavailable, "description": "OCR containment unavailable"},
        },
    )
