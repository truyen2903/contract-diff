from contextlib import asynccontextmanager
from functools import partial
import logging
import os

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exception_handlers import http_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.middleware.body_limit import RequestBodyLimitMiddleware

from app.api.router import api_router
from app.api.routes.scan_ocr import (
    ScanIntake,
    ScanRequestGuard,
    is_scan_request,
    scan_error,
    scan_http_error,
)
from app.core.config import MAX_REQUEST_BODY_BYTES
from app.core.scan_ocr_config import (
    OCR_TMP_ROOT_ENV,
    ScanOCRContainmentUnavailableError,
    ScanOCRDisabledError,
    StartupGrant,
    configured_scan_origin,
    scan_ocr_opt_in_requested,
)
from app.services.scan_ocr_service import SWEEP_SECONDS, ScanRegistry
from app.services.scan_ocr_storage import ScanStorage
from app.core.worker import (
    WorkerBusyError,
    WorkerCrashedError,
    WorkerTimeoutError,
    sweep_stale_worker_temp_dirs,
)

_logger = logging.getLogger(__name__)
_SCAN_STORAGE_DRAIN_SECONDS = 5.0


def _lifespan_sync_start(grant: StartupGrant) -> None:
    from app.core.scan_ocr_worker import get_default_manager

    try:
        mgr = get_default_manager()
        mgr.startup(_grant=grant)
    except (ScanOCRContainmentUnavailableError, WorkerBusyError, ScanOCRDisabledError) as exc:
        try:
            _logger.warning("First-class OCR startup unavailable: %s", type(exc).__name__)
        except BaseException:
            pass


def _lifespan_sync_shutdown(grant: StartupGrant) -> bool:
    from app.core.scan_ocr_worker import get_default_manager

    mgr = get_default_manager()
    return mgr.shutdown(_grant=grant)


def _prepare_scan_storage(root: str) -> ScanStorage | None:
    try:
        return ScanStorage.open(root)
    except (ScanOCRContainmentUnavailableError, OSError):
        _logger.warning("First-class OCR storage unavailable")
        return None


def _open_scan_intake(origin: str, root: str, storage: ScanStorage) -> ScanIntake | None:
    from app.core.scan_ocr_worker import get_default_manager

    try:
        manager = get_default_manager()
        if not manager.is_open or root != os.environ.get(OCR_TMP_ROOT_ENV) or origin != configured_scan_origin():
            return None
        storage.verify_root()
        return ScanIntake(storage, origin, manager, ScanRegistry(storage, manager))
    except (ScanOCRContainmentUnavailableError, OSError):
        _logger.warning("First-class OCR storage unavailable")
        return None


@asynccontextmanager
async def _lifespan(_app: FastAPI):
    sweep_stale_worker_temp_dirs()
    if not scan_ocr_opt_in_requested():
        yield
        return

    import anyio

    origin = configured_scan_origin()
    root = os.environ.get(OCR_TMP_ROOT_ENV, "")
    intake = None
    storage = None
    grant = StartupGrant()
    limiter = anyio.CapacityLimiter(2)
    primary_exc: BaseException | None = None

    async def sweep_registry(registry: ScanRegistry) -> None:
        while True:
            await anyio.sleep(SWEEP_SECONDS)
            try:
                await anyio.to_thread.run_sync(registry.sweep, limiter=limiter)
            except ScanOCRContainmentUnavailableError:
                return

    try:
        try:
            with anyio.CancelScope(shield=True):
                if origin is not None:
                    storage = await anyio.to_thread.run_sync(_prepare_scan_storage, root, limiter=limiter)
                await anyio.to_thread.run_sync(
                    _lifespan_sync_start, grant, limiter=limiter, abandon_on_cancel=False,
                )
                if origin is not None and storage is not None:
                    intake = await anyio.to_thread.run_sync(_open_scan_intake, origin, root, storage, limiter=limiter)
                    _app.state.scan_intake = intake
            registry = intake.registry if intake is not None else None
            if registry is None:
                yield
            else:
                async with anyio.create_task_group() as tasks:
                    tasks.start_soon(sweep_registry, registry)
                    try:
                        yield
                    except BaseException as exc:
                        primary_exc = exc
                    finally:
                        tasks.cancel_scope.cancel()
                if primary_exc is not None:
                    raise primary_exc
        except BaseException as exc:
            primary_exc = exc
            raise
    finally:
        grant.revoked = True
        if intake is not None:
            _app.state.scan_intake = None
        cleanup_exc: BaseException | None = None
        shutdown_ok: bool | None = None
        try:
            with anyio.CancelScope(shield=True):
                registry = intake.registry if intake is not None else None
                registry_clean = True
                if registry is not None:
                    try:
                        await anyio.to_thread.run_sync(
                            partial(registry.sweep, shutdown=True), limiter=limiter,
                        )
                    except Exception:
                        registry_clean = False
                storage_clean = True
                try:
                    shutdown_ok = await anyio.to_thread.run_sync(
                        _lifespan_sync_shutdown, grant, limiter=limiter, abandon_on_cancel=False,
                    )
                finally:
                    deadline = anyio.current_time() + _SCAN_STORAGE_DRAIN_SECONDS
                    close_deferred = False
                    if registry is not None:
                        # A request can still own staged files after its P2a job has settled.
                        with anyio.move_on_after(_SCAN_STORAGE_DRAIN_SECONDS):
                            while not registry.drained():
                                await anyio.sleep(0.05)
                        close_deferred = registry.defer_storage_close()
                        registry_clean &= not close_deferred
                    if storage is not None and not close_deferred:
                        try:
                            storage_clean = await anyio.to_thread.run_sync(
                                partial(storage.close, timeout_s=max(0.0, deadline - anyio.current_time())),
                                limiter=limiter,
                            )
                        except Exception:
                            storage_clean = False
                if not registry_clean or not storage_clean:
                    shutdown_ok = False
        except BaseException as exc:
            cleanup_exc = exc
        if cleanup_exc is not None:
            try:
                _logger.warning("First-class OCR shutdown failed: %s", type(cleanup_exc).__name__)
            except BaseException:
                pass
            if primary_exc is None:
                raise cleanup_exc
        elif shutdown_ok is False:
            try:
                _logger.warning("First-class OCR shutdown could not be verified")
            except BaseException:
                pass
            if primary_exc is None:
                raise ScanOCRContainmentUnavailableError(
                    "First-class OCR shutdown could not be verified",
                    reason="shutdown_unverified",
                )


app = FastAPI(title="ContractDiff", lifespan=_lifespan)

app.add_middleware(RequestBodyLimitMiddleware, max_body_size=MAX_REQUEST_BODY_BYTES)
app.add_middleware(ScanRequestGuard)

@app.exception_handler(HTTPException)
async def error_code_exception_handler(request: Request, exc: HTTPException):
    if is_scan_request(request.scope):
        return scan_http_error(exc)
    # Lỗi nghiệp vụ có error_code trả body phẳng; lỗi khác giữ dạng mặc định.
    if isinstance(exc.detail, dict) and "error_code" in exc.detail:
        return JSONResponse(exc.detail, status_code=exc.status_code, headers=exc.headers)
    return await http_exception_handler(request, exc)

@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError):
    if is_scan_request(request.scope):
        return scan_error(422, "OCR_INVALID_REQUEST")
    # Giữ dạng 422 mặc định nhưng bỏ "input": không trả lại nguyên văn bản lớn
    # và tránh lỗi mã hóa UTF-8 khi input chứa surrogate lẻ (500 thay vì 422).
    errors = [
        {key: value for key, value in error.items() if key != "input"}
        for error in exc.errors()
    ]
    return JSONResponse({"detail": jsonable_encoder(errors)}, status_code=422)

# Lỗi của worker xử lý, cùng dạng body phẳng {"error_code", "detail"}.
@app.exception_handler(WorkerBusyError)
async def worker_busy_handler(request: Request, exc: WorkerBusyError):
    return JSONResponse(
        {"error_code": "SERVER_BUSY", "detail": "Máy chủ đang bận, vui lòng thử lại sau"},
        status_code=503,
        headers={"Retry-After": "5"},
    )

@app.exception_handler(WorkerTimeoutError)
async def worker_timeout_handler(request: Request, exc: WorkerTimeoutError):
    # Không kèm Retry-After: gửi lại cùng input sẽ lại quá hạn.
    return JSONResponse(
        {"error_code": "PROCESSING_TIMEOUT", "detail": "Xử lý vượt quá thời gian cho phép"},
        status_code=504,
    )

@app.exception_handler(WorkerCrashedError)
async def worker_crashed_handler(request: Request, exc: WorkerCrashedError):
    return JSONResponse(
        {"error_code": "PROCESSING_FAILED", "detail": "Xử lý tài liệu thất bại"},
        status_code=500,
    )

app.include_router(api_router, prefix="/api/v1")
