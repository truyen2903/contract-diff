"""First-class OCR request boundary and streaming intake."""

from collections import deque
from collections.abc import AsyncIterator, Callable
from contextlib import ExitStack
from dataclasses import dataclass, field
import functools
import logging
import re
from typing import TYPE_CHECKING, Any, TypeVar
from urllib.parse import unquote_to_bytes

import anyio
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response, StreamingResponse
from pydantic import ValidationError
from python_multipart import MultipartParser
from python_multipart.exceptions import FormParserError
from starlette.datastructures import MutableHeaders
from starlette.exceptions import HTTPException
from starlette.requests import ClientDisconnect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.config import MAX_UPLOAD_FILE_BYTES
from app.core.scan_ocr_config import (
    SCAN_BODY_TIMEOUT_SECONDS,
    SCAN_JSON_MAX_BYTES,
    SCAN_STREAM_CHUNK_BYTES,
    SCAN_UPLOAD_MAX_BYTES,
    ScanOCRArtifactTooLargeError,
    ScanOCRCancelledError,
    ScanOCRContainmentUnavailableError,
    ScanOCRError,
    is_scan_loopback_authority,
    parse_strict_json_bytes,
    scan_ocr_opt_in_requested,
)
from app.schemas.scan_ocr import RecognizeRequest
from app.services.scan_ocr_service import ScanRegistry, operation_id
from app.services.scan_ocr_storage import Artifact, ScanStorage

if TYPE_CHECKING:
    from app.core.scan_ocr_worker import ScanCancelToken, ScanContainmentManager

_T = TypeVar("_T")
_MAX_STREAMS = 2
_MAX_CONTROLS = 8
# Separate OCR offloads from the legacy AnyIO limiter, including a thread per
# bounded bookkeeping handler when the ordinary control lanes are all occupied.
_SCAN_FACADE_LIMITER = anyio.CapacityLimiter(_MAX_STREAMS + 2 * _MAX_CONTROLS)

router = APIRouter(tags=["Experimental OCR"])
_NAMESPACE = "/api/v1/ocr"
_UPLOAD = _NAMESPACE + "/sessions"
_COMPARE = "/api/v1/comparisons/structured/ocr"
_IMAGE = re.compile(_NAMESPACE + r"/sessions/[^/]+/pages/[^/]+/image")
_DELETE = re.compile(_UPLOAD + r"/([^/]+)")
_CANCEL = re.compile(_UPLOAD + r"/([^/]+)/operations/([^/]+)/cancel")
_PAGE_NUMBER = re.compile(r"[1-9][0-9]{0,2}")
_RESPONSE_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}
_SCOPE_KEY = "scan_ocr.request"
_BODY_DEADLINE = "scan_ocr.body_deadline"
_ERROR_DETAILS = {
    "INVALID_OR_ENCRYPTED_PDF": "Tệp PDF không hợp lệ hoặc được mã hóa",
    "OCR_ORIGIN_NOT_ALLOWED": "Nguồn yêu cầu không được phép",
    "OCR_DISABLED": "Tính năng OCR chưa được bật",
    "OCR_SESSION_EXPIRED": "Phiên OCR đã hết hạn",
    "OCR_SELECTION_REQUIRED": "Hãy chọn phạm vi trang OCR",
    "OCR_SELECTION_LOCKED": "Phạm vi và cấu hình OCR đã được khóa",
    "OCR_PAGE_BUSY": "Trang OCR đang được xử lý",
    "OCR_SESSION_BUSY": "Phiên OCR đang được xử lý",
    "OCR_PAGE_ALREADY_COMPLETE": "Trang OCR đã nhận dạng xong",
    "OCR_PAGE_ALREADY_CONFIRMED": "Trang đã được xác nhận hoặc loại trừ, hãy khôi phục về chưa đối chiếu trước",
    "OCR_STALE_REVISION": "Phiên bản hiệu đính hoặc nhận dạng đã thay đổi",
    "OCR_PREVIEW_REQUIRED": "Cần có ảnh xem trước của trang trước khi xác nhận",
    "OCR_CONFIRMATION_REQUIRED": "Hãy đối chiếu ảnh hoặc loại trừ các trang còn thiếu trong phạm vi so sánh",
    "OCR_NO_COMPARABLE_TEXT": "Mỗi phiên bản cần có văn bản để so sánh",
    "TEXT_TOO_LONG": "Văn bản vượt quá giới hạn cho phép",
    "INVALID_TEXT_COMBINING_RUN": "Văn bản chứa chuỗi dấu tổ hợp không hợp lệ",
    "STRUCTURE_TOO_LARGE": "Tài liệu có quá nhiều mục cấu trúc vượt giới hạn xử lý",
    "ALIGNMENT_BUDGET_EXCEEDED": "Tài liệu vượt giới hạn phân tích cấu trúc",
    "RESULT_TOO_LARGE": "Kết quả so sánh vượt quá giới hạn kích thước cho phép",
    "OCR_ATTEMPT_SUPERSEDED": "Lượt OCR này đã được thay thế",
    "OCR_ATTEMPT_LIMIT": "Đã đạt giới hạn lượt xử lý trang",
    "OCR_INVALID_PAGE_RANGE": "Phạm vi trang không hợp lệ",
    "OCR_PAGE_LIMIT_EXCEEDED": "Phạm vi OCR vượt quá 20 trang",
    "OCR_UNRECOGNIZED_INK": "Không nhận dạng được chữ trên trang",
    "OCR_SESSION_NOT_FOUND": "Không tìm thấy phiên OCR",
    "OCR_PREVIEW_NOT_READY": "Ảnh xem trước của trang chưa sẵn sàng",
    "OCR_OPERATION_CANCELLED": "Thao tác OCR đã bị hủy",
    "OCR_INVALID_REQUEST": "Yêu cầu OCR không hợp lệ",
    "PAYLOAD_TOO_LARGE": "Kích thước hoặc khung dữ liệu yêu cầu không hợp lệ",
    "PDF_TOO_MANY_PAGES": "Tệp PDF vượt quá giới hạn 100 trang",
    "PDF_RESOURCE_LIMIT_EXCEEDED": "Tệp PDF vượt quá giới hạn tài nguyên",
    "OCR_ARTIFACT_TOO_LARGE": "Dữ liệu OCR vượt quá giới hạn",
    "OCR_SESSION_QUOTA": "Đã đạt giới hạn số phiên OCR",
    "OCR_STORAGE_QUOTA": "Đã đạt giới hạn lưu trữ tạm",
    "OCR_OPERATION_QUOTA": "Đã đạt giới hạn thao tác OCR",
    "PROCESSING_FAILED": "Xử lý tài liệu thất bại",
    "OCR_RENDER_FAILED": "Không thể tạo ảnh trang OCR",
    "SERVER_BUSY": "Máy chủ đang bận, vui lòng thử lại sau",
    "OCR_ENGINE_UNAVAILABLE": "Công cụ OCR chưa sẵn sàng",
    "OCR_CONTAINMENT_UNAVAILABLE": "Môi trường cách ly cho OCR chưa sẵn sàng",
    "PROCESSING_TIMEOUT": "Xử lý vượt quá thời gian cho phép",
}


class ScanRequestError(HTTPException):
    def __init__(self, status: int, code: str) -> None:
        super().__init__(status, code)


def scan_error(
    status: int,
    code: str,
    *,
    side: str | None = None,
    page: int | None = None,
    missing_pages: tuple[int, ...] | list[int] | None = None,
    missing_languages: tuple[str, ...] | list[str] | None = None,
) -> JSONResponse:
    headers = dict(_RESPONSE_HEADERS)
    if code == "SERVER_BUSY":
        headers["Retry-After"] = "5"
    body: dict[str, Any] = {"error_code": code, "detail": _ERROR_DETAILS[code]}
    if side is not None:
        body["side"] = side
    if page is not None:
        body["page"] = page
    if missing_pages is not None:
        body["missing_pages"] = list(missing_pages)
    if missing_languages is not None:
        body["missing_languages"] = list(missing_languages)
    return JSONResponse(body, status_code=status, headers=headers)


def scan_http_error(exc: HTTPException) -> JSONResponse:
    if isinstance(exc, ScanRequestError):
        return scan_error(exc.status_code, exc.detail)
    code = {403: "OCR_ORIGIN_NOT_ALLOWED", 404: "OCR_SESSION_NOT_FOUND", 413: "PAYLOAD_TOO_LARGE"}
    return scan_error(exc.status_code, code.get(exc.status_code, "OCR_INVALID_REQUEST"))


async def run_scan_facade(fn: Callable[..., _T], /, *args: Any, **kwargs: Any) -> _T:
    """Keep synchronous containment and filesystem calls off the ASGI loop."""
    if kwargs:
        return await anyio.to_thread.run_sync(functools.partial(fn, *args, **kwargs), limiter=_SCAN_FACADE_LIMITER)
    return await anyio.to_thread.run_sync(fn, *args, limiter=_SCAN_FACADE_LIMITER)


def _route_path(scope: Scope) -> str:
    path = scope["path"]
    root = scope.get("root_path", "")
    if root and (path == root or path.startswith(root + "/")):
        return path[len(root):]
    return path


def _scan_path(path: str) -> bool:
    # Keep malformed trailing slash variants inside the scoped error boundary.
    return path == _NAMESPACE or path.startswith(_NAMESPACE + "/") or path.rstrip("/") == _COMPARE


def is_scan_request(scope: Scope) -> bool:
    return _SCOPE_KEY in scope


def _one_header(scope: Scope, name: bytes, *, status: int = 422, code: str = "OCR_INVALID_REQUEST") -> bytes | None:
    value = None
    for key, current in scope["headers"]:
        if key.lower() == name:
            if value is not None:
                raise ScanRequestError(status, code)
            value = current
    return value


def _check_access(scope: Scope, configured_origin: str) -> None:
    def header(name: bytes) -> bytes | None:
        return _one_header(scope, name, status=403, code="OCR_ORIGIN_NOT_ALLOWED")

    host = header(b"host")
    origin = header(b"origin")
    fetch_site = header(b"sec-fetch-site")
    if (
        host is None or len(host) > 32 or not is_scan_loopback_authority(host.decode("latin-1"))
        or fetch_site not in (None, b"same-origin")
        or (origin is None and scope["method"] != "GET")
        or (origin is not None and origin != configured_origin.encode("ascii"))
    ):
        raise ScanRequestError(403, "OCR_ORIGIN_NOT_ALLOWED")


def _bad_framing() -> ScanRequestError:
    return ScanRequestError(413, "PAYLOAD_TOO_LARGE")


def _declared_size(scope: Scope, limit: int) -> int | None:
    length = _one_header(scope, b"content-length", status=413, code="PAYLOAD_TOO_LARGE")
    transfer = _one_header(scope, b"transfer-encoding", status=413, code="PAYLOAD_TOO_LARGE")
    if transfer is not None and (transfer.lower() != b"chunked" or length is not None):
        raise _bad_framing()
    if length is None:
        return None
    if len(length) > 20 or not length.isdigit():
        raise _bad_framing()
    size = int(length)
    if size > limit:
        raise _bad_framing()
    return size


class BoundedScanReceive:
    """Validate whole ASGI messages before passing small slices to the application."""

    def __init__(self, receive: Receive, limit: int, declared: int | None) -> None:
        self._receive = receive
        self._limit = limit
        self._declared = declared
        self._total = 0
        self.deadline = anyio.current_time() + SCAN_BODY_TIMEOUT_SECONDS
        self._body = b""
        self._offset = 0
        self._more = True
        self.complete = False

    async def __call__(self) -> Message:
        if self.complete:
            return await self._receive()  # Disconnect observation after body intake.
        remaining = self.time_remaining()
        if self._offset == len(self._body):
            try:
                with anyio.fail_after(remaining):
                    message = await self._receive()
            except TimeoutError:
                raise ScanRequestError(504, "PROCESSING_TIMEOUT") from None
            if message["type"] != "http.request":
                return message
            body = message.get("body", b"")
            more_body = message.get("more_body", False)
            self._total += len(body)
            if self._total > self._limit or (
                self._declared is not None and (
                    self._total > self._declared or (not more_body and self._total != self._declared)
                )
            ):
                raise _bad_framing()
            self._body = body
            self._offset = 0
            self._more = more_body
        end = self._offset + SCAN_STREAM_CHUNK_BYTES
        chunk = self._body[self._offset:end]
        more = end < len(self._body) or self._more
        if end >= len(self._body):
            self._body = b""
            self._offset = 0
        else:
            self._offset = end
        self.complete = not more
        return {"type": "http.request", "body": chunk, "more_body": more}

    def time_remaining(self) -> float:
        remaining = self.deadline - anyio.current_time()
        if remaining <= 0:
            raise ScanRequestError(504, "PROCESSING_TIMEOUT")
        return remaining


@dataclass(slots=True)
class ScanIntake:
    storage: ScanStorage
    origin: str
    manager: ScanContainmentManager
    registry: ScanRegistry | None = None
    _attempts: deque[float] = field(default_factory=deque)

    def admit_upload(self) -> None:
        now = anyio.current_time()
        while self._attempts and self._attempts[0] <= now - 60:
            self._attempts.popleft()
        if len(self._attempts) >= 8:
            raise ScanRequestError(429, "OCR_OPERATION_QUOTA")
        self._attempts.append(now)

    def ready(self) -> bool:
        return self.storage.available and self.manager.is_open


class ScanRequestGuard:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app
        self._streams = anyio.CapacityLimiter(_MAX_STREAMS)
        self._controls = anyio.CapacityLimiter(_MAX_CONTROLS)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not _scan_path(path := _route_path(scope)):
            await self.app(scope, receive, send)
            return
        started = False

        async def send_scan(message: Message) -> None:
            nonlocal started
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in _RESPONSE_HEADERS.items():
                    headers[name] = value
                started = True
            await send(message)

        try:
            if not scan_ocr_opt_in_requested():
                raise ScanRequestError(404, "OCR_DISABLED")
            intake = getattr(scope["app"].state, "scan_intake", None)
            if intake is None:
                raise ScanRequestError(503, "OCR_CONTAINMENT_UNAVAILABLE")
            _check_access(scope, intake.origin)
            canonical = path.removesuffix("/")
            method = scope["method"]
            uploading = method == "POST" and canonical == _UPLOAD
            cancellation = _CANCEL.fullmatch(canonical) if method == "POST" else None
            deletion = _DELETE.fullmatch(canonical) if method == "DELETE" else None
            cancelling = cancellation is not None
            bodyless = method not in ("POST", "PUT") or cancelling
            limit = 0 if bodyless else SCAN_UPLOAD_MAX_BYTES if uploading else SCAN_JSON_MAX_BYTES
            declared = _declared_size(scope, limit)
            if path.endswith("//"):
                raise ScanRequestError(404, "OCR_SESSION_NOT_FOUND")
            bounded = BoundedScanReceive(receive, limit, declared)
            streaming = uploading or (method == "GET" and _IMAGE.fullmatch(canonical))
            limiter = self._streams if streaming else self._controls
            registry = intake.registry
            bookkeeping = None
            if registry is not None and (match := cancellation or deletion):
                ident, *op = match.groups()
                bookkeeping = registry.claim_bookkeeping(ident, _bearer(scope), op[0] if op else None)
            if bookkeeping is None:
                try:
                    limiter.acquire_nowait()
                except anyio.WouldBlock:
                    raise ScanRequestError(429, "OCR_OPERATION_QUOTA") from None
            try:
                if registry is not None:
                    await run_scan_facade(registry.sweep)
                if not await run_scan_facade(intake.ready):
                    raise ScanRequestError(503, "OCR_CONTAINMENT_UNAVAILABLE")
                scoped = dict(scope)
                scoped[_SCOPE_KEY] = intake
                scoped[_BODY_DEADLINE] = bounded.deadline
                if canonical != path:
                    scoped["path"] = scope["path"].removesuffix("/")
                if bodyless:
                    await self._bodyless(scoped, bounded, receive, send_scan)
                else:
                    if uploading:
                        intake.admit_upload()
                    else:
                        _require_utf8_media(_one_header(scope, b"content-type") or b"", b"application/json")
                    await self.app(scoped, bounded, send_scan)
            finally:
                if bookkeeping is None:
                    limiter.release()
                else:
                    registry.release_bookkeeping(bookkeeping)
        except ClientDisconnect:
            if not started:
                await scan_error(409, "OCR_OPERATION_CANCELLED")(scope, receive, send)
        except ScanRequestError as exc:
            if started:
                raise RuntimeError("First-class OCR response interrupted") from None
            await scan_http_error(exc)(scope, receive, send)
        except (ScanOCRError, ScanOCRArtifactTooLargeError) as exc:
            if started:
                raise RuntimeError("First-class OCR response interrupted") from None
            code = exc.error_code
            if code not in _ERROR_DETAILS:
                await scan_error(500, "PROCESSING_FAILED")(scope, receive, send)
            else:
                await scan_error(
                    exc.status_code,
                    code,
                    side=getattr(exc, "side", None),
                    page=getattr(exc, "page", None),
                    missing_pages=getattr(exc, "missing_pages", None),
                    missing_languages=getattr(exc, "missing_languages", None),
                )(scope, receive, send)
        except Exception:
            if not started:
                await scan_error(500, "PROCESSING_FAILED")(scope, receive, send)
            else:
                # Avoid exposing raw exception context through the server logger.
                raise RuntimeError("First-class OCR response interrupted") from None


    async def _bodyless(self, scope: Scope, bounded: BoundedScanReceive, receive: Receive, send: Send) -> None:
        # Check streamed framing before a bodyless handler can change state.
        while not bounded.complete:
            if (await bounded())["type"] == "http.disconnect":
                raise ClientDisconnect()
        replay = True

        async def empty_then_disconnect() -> Message:
            nonlocal replay
            if replay:
                replay = False
                return {"type": "http.request", "body": b"", "more_body": False}
            return await receive()

        await self.app(scope, empty_then_disconnect, send)


_TOKEN = rb"[!#$%&'*+.^_`|~0-9A-Za-z-]+"
_PARAMETER = re.compile(rb'[ \t]*;[ \t]*(' + _TOKEN + rb')=(?:(' + _TOKEN + rb')|"([^"\r\n]*)")')
_EXTENDED_FILENAME = re.compile(
    rb"(UTF-8|ISO-8859-1)'(?:[A-Za-z]{1,8}(?:-[A-Za-z0-9]{1,8})*)?'"
    rb"((?:[A-Za-z0-9!#$&+.^_`|~-]|%[0-9A-Fa-f]{2})+)", re.IGNORECASE,
)
_BOUNDARY = re.compile(rb"[0-9A-Za-z'()+_,./:=?-]{1,70}")
_BIDI = frozenset("\u061c\u200e\u200f\u202a\u202b\u202c\u202d\u202e\u2066\u2067\u2068\u2069")
_MAX_HEADER_BYTES = 4096
_MAX_FIELD_BYTES = 64


def _invalid_multipart() -> ScanRequestError:
    return ScanRequestError(422, "OCR_INVALID_REQUEST")


def _parameters(value: bytes, expected: bytes) -> dict[bytes, bytes]:
    if len(value) > _MAX_HEADER_BYTES or any(c < 32 and c != 9 or c == 127 for c in value):
        raise _invalid_multipart()
    head, sep, tail = value.strip(b" \t").partition(b";")
    if head.strip().lower() != expected:
        raise _invalid_multipart()
    params = {}
    pos = 0
    rest = sep + tail
    while pos < len(rest):
        match = _PARAMETER.match(rest, pos)
        if match is None or match[1].lower() in params:
            raise _invalid_multipart()
        name = match[1].lower()
        if name.endswith(b"*") and match[2] is None:
            raise _invalid_multipart()
        params[name] = match[2] if match[2] is not None else match[3]
        pos = match.end()
    return params


def _require_utf8_media(value: bytes, expected: bytes) -> None:
    params = _parameters(value, expected)
    if params and (params.keys() != {b"charset"} or params[b"charset"].lower() != b"utf-8"):
        raise _invalid_multipart()


def _extended_filename(raw: bytes) -> str:
    match = _EXTENDED_FILENAME.fullmatch(raw)
    if match is None:
        raise _invalid_multipart()
    try:
        value = unquote_to_bytes(match[2]).decode(match[1].decode("ascii"))
    except UnicodeDecodeError:
        raise _invalid_multipart() from None
    if any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value):
        raise _invalid_multipart()
    return _filename(value)


def _filename(value: str) -> str:
    value = value.replace("\\", "/").rsplit("/", 1)[-1]
    clean = "".join(c for c in value if ord(c) >= 32 and not 127 <= ord(c) <= 159 and c not in _BIDI).strip()
    if not clean.lower().endswith(".pdf"):
        raise _invalid_multipart()
    if len(clean) > 128:
        clean = clean[:124] + clean[-4:]
    return clean if clean[:-4].strip(". ") else "document.pdf"


class ScanMultipart:
    def __init__(self, boundary: bytes, artifact: Artifact) -> None:
        self.artifact = artifact
        self.filename: str | None = None
        self.kind: str | None = None
        self._seen: set[bytes] = set()
        self._part = b""
        self._parts = 0
        self._headers: dict[bytes, bytes] = {}
        self._field = bytearray()
        self._value = bytearray()
        self._header_bytes = 0
        self._kind_data = bytearray()
        self._file_bytes = 0
        self._body_bytes = 0
        self._prefix = b"--" + boundary + b"\r\n"
        self._closing = b"\r\n--" + boundary + b"--"
        self._tail = b""
        self._epilogue = b""
        self._started = self._ended = False
        self._parser = MultipartParser(
            boundary, {
                "on_part_begin": self._part_begin,
                "on_header_field": functools.partial(self._append_header, self._field),
                "on_header_value": functools.partial(self._append_header, self._value),
                "on_header_end": self._header_end,
                "on_headers_finished": self._headers_finished,
                "on_part_data": self._data,
                "on_part_end": self._part_end,
                "on_end": self._end,
            }, max_size=SCAN_UPLOAD_MAX_BYTES, max_header_count=2, max_header_size=_MAX_HEADER_BYTES,
        )
        self._parser.logger = logging.Logger("scan_ocr.multipart", logging.CRITICAL + 1)

    def _part_begin(self) -> None:
        self._parts += 1
        if self._parts > 2:
            raise _invalid_multipart()
        self._headers.clear()
        self._header_bytes = 0

    def _append_header(self, target: bytearray, data: bytes, start: int, end: int) -> None:
        self._header_bytes += end - start
        if self._header_bytes > _MAX_HEADER_BYTES:
            raise _invalid_multipart()
        target.extend(data[start:end])

    def _header_end(self) -> None:
        name = bytes(self._field).lower()
        if name not in (b"content-disposition", b"content-type") or name in self._headers:
            raise _invalid_multipart()
        self._headers[name] = bytes(self._value).strip()
        self._field.clear()
        self._value.clear()

    def _headers_finished(self) -> None:
        disposition = _parameters(self._headers.get(b"content-disposition", b""), b"form-data")
        name = disposition.get(b"name")
        if name not in (b"file", b"kind") or name in self._seen:
            raise _invalid_multipart()
        self._part = name
        self._seen.add(name)
        media = self._headers.get(b"content-type")
        if name == b"file":
            if media is not None and media.lower() not in (b"application/pdf", b"application/octet-stream"):
                raise _invalid_multipart()
            names = disposition.keys() - {b"name"}
            if not names or names - {b"filename", b"filename*"}:
                raise _invalid_multipart()
            if b"filename" in names:
                self.filename = _filename(disposition[b"filename"].decode("utf-8", errors="replace"))
            if b"filename*" in names:
                self.filename = _extended_filename(disposition[b"filename*"])
        else:
            if disposition.keys() != {b"name"}:
                raise _invalid_multipart()
            if media is not None:
                _require_utf8_media(media, b"text/plain")

    def _data(self, data: bytes, start: int, end: int) -> None:
        if self._part == b"file":
            self._file_bytes += end - start
            if self._file_bytes > MAX_UPLOAD_FILE_BYTES:
                raise _bad_framing()
            self.artifact.write(memoryview(data)[start:end])
        else:
            if len(self._kind_data) + end - start > _MAX_FIELD_BYTES:
                raise _invalid_multipart()
            self._kind_data.extend(data[start:end])

    def _part_end(self) -> None:
        if self._part == b"kind":
            if self._kind_data not in (b"SCAN", b"DIGITAL"):
                raise _invalid_multipart()
            self.kind = self._kind_data.decode("ascii")
        elif not self._file_bytes:
            raise ScanRequestError(400, "INVALID_OR_ENCRYPTED_PDF")

    def _end(self) -> None:
        self._ended = True

    def feed(self, chunk: bytes) -> None:
        self._body_bytes += len(chunk)
        if self._ended:
            self._read_epilogue(chunk)
            return
        data = self._tail + chunk
        if not self._started:
            if not data.startswith(self._prefix[:len(data)]):
                raise _invalid_multipart()
            if len(data) < len(self._prefix):
                self._tail = data
                return
            self._started = True

        end = data.find(self._closing)
        if end >= 0:
            end += len(self._closing)
            self._write(data[:end])
            if not self._ended:
                raise _invalid_multipart()
            self._read_epilogue(data[end:])
            self._tail = b""
        else:
            cutoff = max(0, len(data) - len(self._closing) + 1)
            self._write(data[:cutoff])
            self._tail = data[cutoff:]

    def _read_epilogue(self, tail: bytes) -> None:
        if len(tail) + len(self._epilogue) > 2:
            raise _invalid_multipart()
        self._epilogue += tail
        if not b"\r\n".startswith(self._epilogue):
            raise _invalid_multipart()

    def _write(self, data: bytes) -> None:
        try:
            self._parser.write(data)
        except FormParserError:
            raise _invalid_multipart() from None

    def finish(self) -> tuple[str, str]:
        if (
            not self._ended or self._epilogue not in (b"", b"\r\n")
            or self.kind is None or self.filename is None
        ):
            raise _invalid_multipart()
        if self._body_bytes - self._file_bytes > SCAN_JSON_MAX_BYTES:
            raise _bad_framing()
        return self.kind, self.filename


def _bearer(scope: Scope) -> bytes:
    value = _one_header(scope, b"authorization", status=404, code="OCR_SESSION_NOT_FOUND")
    if value is None or len(value) != 50 or value[:7].lower() != b"bearer ":
        return b""
    return value[7:]


def _registry(request: Request) -> ScanRegistry:
    registry = request.scope[_SCOPE_KEY].registry
    if registry is None:
        raise ScanOCRContainmentUnavailableError()
    return registry


def _page_number(request: Request) -> int:
    page = request.path_params["page"]
    if not _PAGE_NUMBER.fullmatch(page):
        raise ScanRequestError(422, "OCR_INVALID_PAGE_RANGE")
    return int(page)


async def _read_json(request: Request) -> Any:
    try:
        return parse_strict_json_bytes(await request.body())
    except ValueError:
        raise ScanRequestError(422, "OCR_INVALID_REQUEST") from None


async def _disconnect_aware(
    request: Request, token: ScanCancelToken, registry: ScanRegistry | None, action: Callable[[], _T],
) -> _T:
    done = anyio.Event()
    failure = None

    def interrupt() -> None:
        if registry is None:
            token.cancel()
        else:
            registry.interrupt(token)

    async def watch() -> None:
        try:
            while (await request.receive())["type"] != "http.disconnect":
                pass
        except Exception:
            interrupt()
            return
        interrupt()

    async def execute() -> None:
        nonlocal result, failure
        try:
            result = await run_scan_facade(action)
        except Exception as exc:
            failure = exc
        finally:
            done.set()

    # The child task keeps custody when delivery is cancelled while the facade is running.
    result: _T
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(watch)
        tasks.start_soon(execute)
        try:
            await done.wait()
        except BaseException:
            interrupt()
            raise
        finally:
            tasks.cancel_scope.cancel()
    if failure is not None:
        raise failure
    return result


async def _create_session(request: Request) -> JSONResponse:
    from app.core.scan_ocr_jobs import count_staged_scan
    from app.core.scan_ocr_worker import ScanCancelToken
    from app.core.worker import PDFResourceLimitError, WorkerBusyError, WorkerTimeoutError
    from app.extractors.pdf_extractor import InvalidPDFError, PDFPageLimitError

    intake = request.scope[_SCOPE_KEY]
    media = _one_header(request.scope, b"content-type")
    params = _parameters(media or b"", b"multipart/form-data")
    boundary = params.get(b"boundary", b"")
    if params.keys() != {b"boundary"} or not _BOUNDARY.fullmatch(boundary):
        raise _invalid_multipart()
    session = None
    transferred = False
    token = ScanCancelToken()
    registry = intake.registry

    def check_cancelled() -> None:
        if token.is_cancelled():
            raise ScanOCRCancelledError()

    def while_uploading(action: Callable[..., _T], *args: Any) -> _T:
        # Check inside the offload so queued work also observes shutdown.
        check_cancelled()
        return action(*args)

    def validate_and_publish():
        nonlocal transferred
        check_cancelled()
        with artifact.lease() as source:
            pages = count_staged_scan(source, session, manager=intake.manager, cancel_token=token)
        check_cancelled()
        artifact.promote()
        if registry is None:
            raise ScanOCRContainmentUnavailableError()
        result = registry.publish_upload(session, artifact, kind, filename, pages, token)
        transferred = True
        return result

    if registry is not None:
        registry.begin_upload(token)
    try:
        try:
            with anyio.fail_after(max(0, request.scope[_BODY_DEADLINE] - anyio.current_time())):
                with anyio.CancelScope(shield=True):
                    session = await run_scan_facade(while_uploading, intake.storage.session)
                artifact = await run_scan_facade(while_uploading, session.stage, MAX_UPLOAD_FILE_BYTES)
                parser = ScanMultipart(boundary, artifact)
                async for chunk in request.stream():
                    if chunk:
                        await run_scan_facade(while_uploading, parser.feed, chunk)
                check_cancelled()
                kind, filename = parser.finish()
                await anyio.lowlevel.checkpoint()
        except TimeoutError:
            raise ScanRequestError(504, "PROCESSING_TIMEOUT") from None
        if await request.is_disconnected():
            raise ClientDisconnect()
        result = await _disconnect_aware(request, token, registry, validate_and_publish)
        return JSONResponse(result.model_dump(mode="json"), status_code=201)
    except InvalidPDFError:
        return scan_error(400, "INVALID_OR_ENCRYPTED_PDF")
    except PDFPageLimitError:
        return scan_error(422, "PDF_TOO_MANY_PAGES")
    except ScanOCRArtifactTooLargeError:
        raise  # The scoped guard maps this before generic PDF resource failures.
    except PDFResourceLimitError:
        return scan_error(422, "PDF_RESOURCE_LIMIT_EXCEEDED")
    except WorkerBusyError:
        return scan_error(503, "SERVER_BUSY")
    except WorkerTimeoutError:
        return scan_error(504, "PROCESSING_TIMEOUT")
    finally:
        try:
            token.cancel()
            if session is not None and not transferred:
                with anyio.CancelScope(shield=True):
                    await run_scan_facade(session.close)
                    if not intake.storage.available:
                        raise ScanOCRContainmentUnavailableError()
        finally:
            if registry is not None:
                with anyio.CancelScope(shield=True):
                    await run_scan_facade(registry.end_upload, token)


async def _status_session(request: Request):
    registry = _registry(request)
    return await run_scan_facade(registry.status, request.path_params["id"], _bearer(request.scope))


async def _select_session(request: Request):
    registry = _registry(request)
    data = await _read_json(request)
    return await run_scan_facade(registry.select, request.path_params["id"], _bearer(request.scope), data)


async def _delete_session(request: Request) -> Response:
    registry = _registry(request)
    await run_scan_facade(registry.delete, request.path_params["id"], _bearer(request.scope))
    return Response(status_code=204)


async def _cancel_operation(request: Request):
    registry = _registry(request)
    op_id = operation_id(request.path_params["operation_id"])
    status = await run_scan_facade(
        registry.cancel, request.path_params["id"], _bearer(request.scope), op_id,
    )
    return {"status": status}


async def _get_page(request: Request):
    registry = _registry(request)
    return await run_scan_facade(
        registry.page, request.path_params["id"], _bearer(request.scope), _page_number(request),
    )


async def _review_page(request: Request):
    from app.core.scan_ocr_worker import ScanCancelToken

    registry = _registry(request)
    data = await _read_json(request)
    token = ScanCancelToken()
    if await request.is_disconnected():
        raise ClientDisconnect()
    return await _disconnect_aware(
        request, token, registry,
        functools.partial(
            registry.review, request.path_params["id"], _bearer(request.scope), _page_number(request), data, token,
        ),
    )


async def _run_page_stage(request: Request, *, preview: bool = False) -> Response:
    from app.core.scan_ocr_worker import ScanCancelToken
    from app.core.worker import WorkerBusyError

    registry = _registry(request)
    data = await _read_json(request)
    try:
        payload = RecognizeRequest.model_validate(data)
    except ValidationError:
        raise ScanRequestError(422, "OCR_INVALID_REQUEST") from None
    ident, bearer = request.path_params["id"], _bearer(request.scope)
    page, op_id = _page_number(request), operation_id(payload.operation_id)
    token = ScanCancelToken()
    if await request.is_disconnected():
        raise ClientDisconnect()
    stage = registry.preview if preview else registry.recognize
    try:
        result = await _disconnect_aware(
            request, token, registry, functools.partial(stage, ident, bearer, page, op_id, token),
        )
    except WorkerBusyError:
        return scan_error(503, "SERVER_BUSY")
    return Response(result.model_dump_json() if preview else result, media_type="application/json")


async def _recognize_page(request: Request) -> Response:
    return await _run_page_stage(request)


async def _preview_page(request: Request) -> Response:
    return await _run_page_stage(request, preview=True)


class _ImageResponse(Response):
    """Own the immutable read lease through ASGI delivery, including backpressure."""

    def __init__(self, registry: ScanRegistry, ident: str, bearer: bytes, page: int) -> None:
        super().__init__(media_type="image/png")
        self._lease = registry.image(ident, bearer, page)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        stack = ExitStack()
        try:
            with anyio.CancelScope(shield=True):
                read, length = await run_scan_facade(stack.enter_context, self._lease)

            async def chunks():
                remaining = length
                while remaining:
                    size = min(remaining, SCAN_STREAM_CHUNK_BYTES)
                    yield await run_scan_facade(read, size)
                    remaining -= size

            with anyio.fail_after(SCAN_BODY_TIMEOUT_SECONDS):
                response = StreamingResponse(chunks(), media_type="image/png", headers={"Content-Length": str(length)})
                # Always watch for disconnect, including while a server send is pending.
                async with anyio.create_task_group() as tasks:
                    async def disconnected():
                        await response.listen_for_disconnect(receive)
                        tasks.cancel_scope.cancel()

                    tasks.start_soon(disconnected)
                    try:
                        await response.stream_response(send)
                    finally:
                        tasks.cancel_scope.cancel()
        finally:
            with anyio.CancelScope(shield=True):
                await run_scan_facade(stack.close)


async def _get_image(request: Request) -> Response:
    return _ImageResponse(_registry(request), request.path_params["id"], _bearer(request.scope), _page_number(request))


async def _unavailable(request: Request) -> JSONResponse:
    async for _ in request.stream():
        pass
    return scan_error(503, "OCR_CONTAINMENT_UNAVAILABLE")


_SESSION = "/ocr/sessions/{id}"
_PAGE = _SESSION + "/pages/{page}"
for method, path, endpoint in (
    ("POST", "/ocr/sessions", _create_session),
    ("GET", _SESSION, _status_session),
    ("PUT", _SESSION + "/selection", _select_session),
    ("POST", _PAGE + "/preview", _preview_page),
    ("GET", _PAGE + "/image", _get_image),
    ("POST", _PAGE + "/recognize", _recognize_page),
    ("GET", _PAGE, _get_page),
    ("PUT", _PAGE + "/review", _review_page),
    ("POST", _SESSION + "/operations/{operation_id}/cancel", _cancel_operation),
    ("DELETE", _SESSION, _delete_session),
):
    router.add_api_route(path, endpoint, methods=[method])
