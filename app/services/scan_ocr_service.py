"""Process-local authority for scan session lifetimes and page publication."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
import hashlib
import hmac
import logging
import re
import secrets
from threading import Lock
import time
from typing import TYPE_CHECKING, Any
from uuid import UUID
import zlib

from pydantic import ValidationError

from app.core.config import COMPARISON_TIMEOUT_SECONDS, MAX_COMPACT_BYTES, MAX_PDF_PAGES
from app.core.scan_ocr_config import (
    SCAN_JOB_ENVELOPES,
    ScanOCRArtifactTooLargeError,
    ScanOCRCancelledError,
    ScanOCRContainmentUnavailableError,
    ScanOCRDisabledError,
    ScanOCRError,
    ScanOCRStorageQuotaError,
    validate_ocr_page_payload,
)
from app.core.worker import PDFResourceLimitError, WorkerBusyError, WorkerTimeoutError
from app.schemas.scan_ocr import (
    Attempt, CompareRequest, CreatedSession, Disposition, Line, Operation, PageRange, PageState, Preview,
    Recognition, RecognitionStatus, Review, ReviewResult, ReviewWrite, ScanSelection, Session, SessionKind,
    Warning, Word,
)
from app.services.scan_ocr_review import (
    REVIEW_BYTES, build_review, validate_review_write_static, write_fingerprint,
)
from app.services.scan_ocr_storage import Artifact, ScanStorage, StorageSession

if TYPE_CHECKING:
    from app.core.scan_ocr_worker import ScanCancelToken, ScanContainmentManager

SWEEP_SECONDS = 30
UNCONFIRMED_IDLE = 5 * 60
CONFIRMED_IDLE = 15 * 60
ABSOLUTE_TTL = 30 * 60
SESSION_TOMBSTONE_TTL = 5 * 60
CANCEL_TTL = 60
SESSION_TOMBSTONE_LIMIT = 64
CANCEL_LIMIT = 16
OPERATION_LIMIT = 256
ATTEMPT_LIMIT = 3
COMPARE_ATTEMPT_LIMIT = 12
COMPARE_SCAN_PAGE_LIMIT = 20
RECOGNITION_BYTES = 1024 * 1024
RATE_BURST = 20
RATE_PER_SECOND = 2
_ID = re.compile(r"[A-Za-z0-9_-]{16,64}")
_TOKEN = re.compile(rb"[A-Za-z0-9_-]{43}")
_OPERATION = re.compile(r"[0-9a-f-]{36}")
_DUMMY_DIGEST = bytes(32)
_CANCELLED = (409, "OCR_OPERATION_CANCELLED")
_DISPATCH_REFUSALS = (
    WorkerBusyError, ScanOCRStorageQuotaError,
    ScanOCRDisabledError, ScanOCRContainmentUnavailableError,
)
_logger = logging.getLogger(__name__)


class LifecycleError(ScanOCRError):
    def __init__(
        self,
        status: int,
        code: str,
        *,
        side: str | None = None,
        page: int | None = None,
        missing_pages: tuple[int, ...] | None = None,
        missing_languages: tuple[str, ...] | None = None,
    ) -> None:
        self.status_code, self.error_code = status, code
        self.side = side
        self.page = page
        self.missing_pages = missing_pages
        self.missing_languages = missing_languages
        super().__init__()


def operation_id(value: str) -> str:
    if _OPERATION.fullmatch(value):
        try:
            parsed = UUID(value)
            if parsed.version == 4 and str(parsed) == value:
                return value
        except ValueError:
            pass
    raise LifecycleError(422, "OCR_INVALID_REQUEST")


def _digest(token: bytes) -> bytes:
    return hashlib.sha256(token).digest() if _TOKEN.fullmatch(token) else _DUMMY_DIGEST


def _revision() -> str:
    return secrets.token_urlsafe(18)


@dataclass(slots=True)
class _Record:
    revision: str
    status: RecognitionStatus
    artifact: Artifact | None
    warning_codes: tuple[str, ...] = ()
    warning_details: tuple[Warning, ...] = ()
    readers: int = 0
    retired: bool = False


@dataclass(slots=True)
class _PreviewRecord:
    metadata: Preview
    artifact: Artifact
    readers: int = 0
    retired: bool = False


@dataclass(slots=True)
class _ReviewRecord:
    revision: str
    recognition_revision: str | None
    disposition: Disposition
    artifact: Artifact
    warning_codes: tuple[str, ...] = ()
    last_write_digest: bytes | None = field(default=None, repr=False)
    last_session_revision: str | None = None
    readers: int = 0
    retired: bool = False


@dataclass(slots=True)
class _PreviewState:
    attempts: int = 0
    latest: str | None = None
    attempt: Attempt = field(default_factory=Attempt)
    retained: _PreviewRecord | None = None


@dataclass(slots=True)
class _Page:
    preview: _PreviewState = field(default_factory=_PreviewState)
    attempts: int = 0
    latest: str | None = None
    attempt: Attempt = field(default_factory=Attempt)
    retained: _Record | None = None
    review: _ReviewRecord | None = None
    failures: set[str] = field(default_factory=set)

    def retire_preview(self) -> _PreviewRecord | None:
        record = self.preview.retained
        self.preview = _PreviewState(attempts=self.preview.attempts)
        return record

    def retire_review(self) -> _ReviewRecord | None:
        record = self.review
        self.review = None
        return record


@dataclass(slots=True)
class _Operation:
    view: Operation
    token: ScanCancelToken
    revision: str | None = None
    dispatched_at: float | None = None
    cancelable: bool = True


@dataclass(frozen=True, slots=True)
class _PinnedComparePage:
    page: int
    review: _ReviewRecord
    retained: _Record | None
    failed_codes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class _PinnedCompareSide:
    side: str
    session: _Session
    revision: str
    selection: ScanSelection | PageRange
    projected: PageRange
    pages: tuple[_PinnedComparePage, ...]


@dataclass(frozen=True, slots=True)
class _Terminal:
    view: Operation
    error: tuple[int, str] | None
    refused_until: float | None = None
    preview_id: str | None = None


@dataclass(slots=True)
class _Session:
    ident: str
    digest: bytes = field(repr=False)
    storage: StorageSession
    source: Artifact
    kind: SessionKind
    filename: str
    page_count: int
    revision: str
    created: float
    activity: float
    rate_at: float
    selection: ScanSelection | PageRange | None
    pages: dict[int, _Page] = field(default_factory=dict)
    operations: dict[str, _Terminal] = field(default_factory=dict)
    intents: dict[str, float] = field(default_factory=dict)
    confirmed: bool = False
    locked: bool = False
    compare_attempts: int = 0
    active: _Operation | None = None
    mutation: bool = False
    mutation_page: int | None = None
    readers: int = 0
    rate: float = RATE_BURST
    closing: bool = False
    cleaning: bool = False
    bookkeeping: bool = False

    def expiry(self) -> float:
        idle = CONFIRMED_IDLE if self.confirmed else UNCONFIRMED_IDLE
        active_at = self.active.dispatched_at if self.active else None
        return min(max(self.activity, active_at or self.activity) + idle, self.created + ABSOLUTE_TTL)


@dataclass(frozen=True, slots=True)
class _Tombstone:
    digest: bytes = field(repr=False)
    expiry: float
    expired: bool


def _prune(entries: dict, now: float, deadline: Callable[[Any], float]) -> None:
    for key in tuple(entries):
        if deadline(entries[key]) <= now:
            del entries[key]


class ScanRegistry:
    """Keep authority and intent under one lock, with filesystem custody outside it."""

    def __init__(
        self, storage: ScanStorage, manager: ScanContainmentManager, *,
        clock: Callable[[], float] = time.monotonic,
        wall_clock: Callable[[], float] = time.time,
    ) -> None:
        self.storage = storage
        self.manager = manager
        self._clock = clock
        self._utc_origin = wall_clock() - clock()
        self._lock = Lock()
        self._sessions: dict[str, _Session] = {}
        self._tombstones: dict[str, _Tombstone] = {}
        self._uploads: set[ScanCancelToken] = set()
        self._stopping = False
        self._deferred_storage_close = False

    def begin_upload(self, token: ScanCancelToken) -> None:
        with self._lock:
            if self._stopping:
                raise ScanOCRContainmentUnavailableError()
            self._uploads.add(token)

    def end_upload(self, token: ScanCancelToken) -> None:
        with self._lock:
            self._uploads.remove(token)
        self._close_deferred_storage()

    def defer_storage_close(self) -> bool:
        """Hand off storage close to the last request owner after a drain timeout."""
        with self._lock:
            if not self._uploads and not self._sessions:
                return False
            self._deferred_storage_close = True
            return True

    def _close_deferred_storage(self) -> None:
        with self._lock:
            if not self._deferred_storage_close or self._uploads or self._sessions:
                return
            self._deferred_storage_close = False
        self.storage.close()

    def publish_upload(
        self, storage: StorageSession, source: Artifact, kind: SessionKind, filename: str,
        page_count: int, token: ScanCancelToken,
    ) -> CreatedSession:
        if type(page_count) is not int or not 1 <= page_count <= MAX_PDF_PAGES:
            raise LifecycleError(500, "PROCESSING_FAILED")
        secret = secrets.token_urlsafe(32)
        selection = None
        if kind == "SCAN" and page_count <= 20:
            selection = ScanSelection(first_page=1, last_page=page_count, language="vie+eng", policy="FORCE_OCR")
        self.check_health()
        with self._lock:
            if self._stopping:
                raise ScanOCRContainmentUnavailableError()
            if token.is_cancelled():
                raise ScanOCRCancelledError()
            ident = secrets.token_urlsafe(24)
            while ident in self._sessions or ident in self._tombstones:
                ident = secrets.token_urlsafe(24)
            now = self._clock()
            session = _Session(
                ident, _digest(secret.encode("ascii")), storage, source, kind, filename,
                page_count, _revision(), now, now, now, selection,
            )
            response = CreatedSession(session_token=secret, session=self._view(session))
            self._sessions[ident] = session
            return response

    def check_health(self) -> None:
        if not self.storage.available or not self.manager.is_open:
            raise ScanOCRContainmentUnavailableError()

    def _match(self, ident: str, token: bytes) -> tuple[_Session | None, _Tombstone | None]:
        valid_id = _ID.fullmatch(ident) is not None
        session = self._sessions.get(ident) if valid_id else None
        tombstone = self._tombstones.get(ident) if valid_id else None
        expected = session.digest if session else tombstone.digest if tombstone else _DUMMY_DIGEST
        supplied = _digest(token)
        if hmac.compare_digest(expected, supplied) and supplied != _DUMMY_DIGEST:
            return session, tombstone
        return None, None

    def _authorized(self, ident: str, token: bytes, now: float) -> _Session:
        session, tombstone = self._match(ident, token)
        if session is not None and not session.closing:
            if now >= session.expiry():
                raise LifecycleError(410, "OCR_SESSION_EXPIRED")
            return session
        if tombstone and tombstone.expired and now < tombstone.expiry:
            raise LifecycleError(410, "OCR_SESSION_EXPIRED")
        raise LifecycleError(404, "OCR_SESSION_NOT_FOUND")

    def _rate(self, session: _Session, now: float) -> None:
        session.rate = min(RATE_BURST, session.rate + (now - session.rate_at) * RATE_PER_SECOND)
        session.rate_at = now
        if session.rate < 1:
            raise LifecycleError(429, "OCR_OPERATION_QUOTA")
        session.rate -= 1

    def claim_bookkeeping(self, ident: str, token: bytes, op_id: str | None) -> _Session | None:
        """One bypass handler per live entry. Ordinary traffic cannot occupy it."""
        with self._lock:
            session, _ = self._match(ident, token)
            if session is None or session.closing or session.bookkeeping or self._clock() >= session.expiry():
                return None
            active = session.active
            if op_id is not None and (
                active is None or active.revision is None or not active.cancelable or active.view.operation_id != op_id
            ):
                return None
            session.bookkeeping = True
            return session

    def release_bookkeeping(self, session: _Session) -> None:
        with self._lock:
            session.bookkeeping = False

    def interrupt(self, token: ScanCancelToken) -> None:
        with self._lock:
            token.cancel()

    def _revoke(self, session: _Session, now: float, *, expired: bool) -> None:
        session.closing = True
        if session.active is not None:
            session.active.token.cancel()
        # Whole-session disposal owns the artifacts once mutation and reader leases settle.
        for state in session.pages.values():
            state.retire_preview()
            state.retire_review()
        _prune(self._tombstones, now, lambda tombstone: tombstone.expiry)
        if len(self._tombstones) == SESSION_TOMBSTONE_LIMIT:
            del self._tombstones[next(iter(self._tombstones))]
        self._tombstones[session.ident] = _Tombstone(session.digest, now + SESSION_TOMBSTONE_TTL, expired)

    def _claim_cleanup(self, session: _Session) -> bool:
        if session.closing and not session.mutation and not session.readers and not session.cleaning:
            session.cleaning = True
            return True
        return False

    def _dispose(self, session: _Session) -> None:
        try:
            session.storage.close()
            if not self.storage.available:
                raise ScanOCRContainmentUnavailableError()
        except BaseException:
            session.storage.quarantine()
            _logger.warning("First-class OCR session cleanup could not be verified")
            raise ScanOCRContainmentUnavailableError() from None
        finally:
            with self._lock:
                del self._sessions[session.ident]
            self._close_deferred_storage()

    def sweep(self, *, shutdown: bool = False) -> None:
        with self._lock:
            self._stopping |= shutdown
            if shutdown:
                for token in self._uploads:
                    token.cancel()
            now = self._clock()
            _prune(self._tombstones, now, lambda tombstone: tombstone.expiry)
            ready = []
            for session in self._sessions.values():
                if not session.closing and (self._stopping or now >= session.expiry()):
                    self._revoke(session, now, expired=not self._stopping)
                if self._claim_cleanup(session):
                    ready.append(session)
        clean = True
        for session in ready:
            try:
                self._dispose(session)
            except ScanOCRContainmentUnavailableError:
                clean = False
        if not clean:
            raise ScanOCRContainmentUnavailableError()

    def drained(self) -> bool:
        with self._lock:
            return not self._sessions and not self._uploads

    def delete(self, ident: str, token: bytes) -> None:
        with self._lock:
            now = self._clock()
            session, tombstone = self._match(ident, token)
            if tombstone is not None and now < tombstone.expiry:
                if tombstone.expired:
                    raise LifecycleError(410, "OCR_SESSION_EXPIRED")
                return
            if session is None or session.closing:
                raise LifecycleError(404, "OCR_SESSION_NOT_FOUND")
            if now >= session.expiry():
                raise LifecycleError(410, "OCR_SESSION_EXPIRED")
            self._revoke(session, now, expired=False)
            clean = self._claim_cleanup(session)
        if clean:
            self._dispose(session)

    def _view(self, session: _Session) -> Session:
        selection = session.selection
        scan_pages = range(selection.first_page, selection.last_page + 1) if isinstance(selection, ScanSelection) else ()
        deadline = self._utc_origin + session.expiry()
        running = session.active
        return Session(
            session_id=session.ident, kind=session.kind, filename=session.filename,
            page_count=session.page_count, selection=selection,
            revision=(running.revision if running and running.revision is not None else session.revision),
            expires_at=datetime.fromtimestamp(deadline, UTC).isoformat().replace("+00:00", "Z"),
            active=running.view if running and running.revision is not None else None,
            pages=[self._page_view(session, page) for page in scan_pages],
        )

    def _page_view(self, session: _Session, page: int) -> PageState:
        state = session.pages.get(page) or _Page()
        active = session.active
        attempt = state.attempt
        count = state.attempts
        preview_attempt = state.preview.attempt
        preview_count = state.preview.attempts
        if active is not None and active.revision is not None and active.view.page == page:
            if active.view.stage == "PREVIEW":
                preview_attempt = Attempt(status="RUNNING")
                preview_count += 1
            elif active.view.stage == "RECOGNIZE":
                attempt = Attempt(status="RUNNING")
                count += 1
        retained = state.retained
        review = state.review
        warning_codes = (
            list(review.warning_codes) if review is not None
            else list(retained.warning_codes) if retained is not None
            else []
        )
        return PageState(
            preview_ready=state.preview.retained is not None,
            preview_attempts=preview_count, last_preview_attempt=preview_attempt,
            page=page, recognition_attempts=count, last_recognition_attempt=attempt,
            recognition_status=retained.status if retained else None,
            recognition_revision=retained.revision if retained else None,
            review_revision=review.revision if review else None,
            review_status=review.disposition if review else "UNREVIEWED",
            warning_codes=warning_codes,
            failed_attempt_warning_codes=sorted(state.failures),
        )

    def status(self, ident: str, token: bytes) -> Session:
        with self._lock:
            now = self._clock()
            session = self._authorized(ident, token, now)
            self._rate(session, now)
            return self._view(session)

    def select(self, ident: str, token: bytes, data: Any) -> Session:
        retired = []
        with self._lock:
            now = self._clock()
            session = self._authorized(ident, token, now)
            self._rate(session, now)
            try:
                if session.kind == "SCAN":
                    selection = ScanSelection.model_validate(data)
                else:
                    selection = None if data is None else PageRange.model_validate(data)
            except ValidationError:
                raise LifecycleError(422, "OCR_INVALID_REQUEST") from None
            if selection is not None:
                if not 1 <= selection.first_page <= selection.last_page <= session.page_count:
                    raise LifecycleError(422, "OCR_INVALID_PAGE_RANGE")
                if session.kind == "SCAN" and selection.last_page - selection.first_page >= 20:
                    raise LifecycleError(422, "OCR_PAGE_LIMIT_EXCEEDED")
            if selection == session.selection:
                session.activity = now
                return self._view(session)
            if session.mutation:
                raise LifecycleError(409, "OCR_SESSION_BUSY")
            if session.locked:
                raise LifecycleError(409, "OCR_SELECTION_LOCKED")
            if isinstance(selection, ScanSelection) and selection.policy != "FORCE_OCR":
                raise LifecycleError(503, "OCR_ENGINE_UNAVAILABLE")
            if isinstance(selection, ScanSelection):
                for page, state in session.pages.items():
                    if selection.first_page <= page <= selection.last_page:
                        continue
                    if state.review is not None and state.review.disposition == "EXCLUDED":
                        raise LifecycleError(409, "OCR_PAGE_ALREADY_CONFIRMED")
                for page, state in session.pages.items():
                    if selection.first_page <= page <= selection.last_page:
                        continue
                    record = state.retire_preview()
                    if record is not None:
                        self._hold_record(session, record)
                        record.retired = True
                        retired.append(record)
                    rev_record = state.retire_review()
                    if rev_record is not None:
                        self._hold_record(session, rev_record)
                        rev_record.retired = True
                        retired.append(rev_record)
            session.selection = selection
            session.revision = _revision()
            session.activity = now
            view = self._view(session)
        with ExitStack() as cleanup:
            for record in retired:
                cleanup.callback(self._release_record, session, record)
        if not self.storage.available:
            raise ScanOCRContainmentUnavailableError()
        return view

    def cancel(self, ident: str, token: bytes, op_id: str) -> str:
        with self._lock:
            now = self._clock()
            session = self._authorized(ident, token, now)
            active = session.active
            if active is not None and active.revision is not None and active.cancelable and active.view.operation_id == op_id:
                active.token.cancel()
                return "CANCEL_REQUESTED"
            self._rate(session, now)
            prior = self._terminal(session, op_id, now)
            if prior is not None:
                return "TERMINAL" if prior.refused_until is None else "CANCEL_REQUESTED"
            self._reserve_intent(session, op_id, now)
            if active is not None and active.cancelable and active.view.operation_id == op_id:
                active.token.cancel()
            return "CANCEL_REQUESTED"

    def _reserve_intent(self, session: _Session, op_id: str, now: float) -> None:
        _prune(session.intents, now, float)
        if op_id not in session.intents:
            if len(session.intents) >= CANCEL_LIMIT:
                raise LifecycleError(429, "OCR_OPERATION_QUOTA")
            session.intents[op_id] = now + CANCEL_TTL

    def _terminal(self, session: _Session, op_id: str, now: float) -> _Terminal | None:
        prior = session.operations.get(op_id)
        if prior and prior.refused_until is not None and prior.refused_until <= now:
            del session.operations[op_id]
            return None
        return prior

    def _selected(self, session: _Session, page: int) -> ScanSelection:
        selection = session.selection
        if session.kind != "SCAN":
            raise LifecycleError(422, "OCR_INVALID_REQUEST")
        if not isinstance(selection, ScanSelection):
            raise LifecycleError(409, "OCR_SELECTION_REQUIRED")
        if not selection.first_page <= page <= selection.last_page:
            raise LifecycleError(422, "OCR_INVALID_PAGE_RANGE")
        return selection

    def _begin(
        self, ident: str, token: bytes, page: int, op_id: str, cancel: ScanCancelToken,
        *, stage: str = "RECOGNIZE",
    ) -> tuple[_Session, _Page, ScanSelection | None, _Operation | _Record | Preview]:
        with self._lock:
            now = self._clock()
            session = self._authorized(ident, token, now)
            self._rate(session, now)
            state = session.pages.get(page) or _Page()
            attempt = state.preview if stage == "PREVIEW" else state
            prior = self._terminal(session, op_id, now)
            if prior is not None:
                if prior.view.page != page or prior.view.stage != stage:
                    raise LifecycleError(422, "OCR_INVALID_REQUEST")
                if prior.refused_until is not None:
                    raise ScanOCRCancelledError()
                active = session.active
                current = prior.preview_id or op_id
                if attempt.latest != current or (
                    active and active.revision is not None and active.view.page == page and active.view.stage == stage
                ):
                    raise LifecycleError(409, "OCR_ATTEMPT_SUPERSEDED")
                if prior.error:
                    raise LifecycleError(*prior.error)
                if stage == "PREVIEW":
                    assert state.preview.retained is not None
                    return session, state, None, state.preview.retained.metadata
                assert state.retained is not None and isinstance(session.selection, ScanSelection)
                self._hold_record(session, state.retained)
                return session, state, session.selection, state.retained
            selection = self._selected(session, page)
            _prune(session.intents, now, float)
            if op_id in session.intents or cancel.is_cancelled():
                raise ScanOCRCancelledError()
            if session.mutation:
                active = session.active
                collision = (active is not None and active.view.page == page) or session.mutation_page == page
                if active is not None and active.cancelable and active.view.operation_id == op_id and (
                    not collision or active.view.stage != stage
                ):
                    raise LifecycleError(422, "OCR_INVALID_REQUEST")
                raise LifecycleError(409, "OCR_PAGE_BUSY" if collision else "OCR_SESSION_BUSY")
            if len(session.operations) >= OPERATION_LIMIT:
                for known in tuple(session.operations):
                    self._terminal(session, known, now)
                if len(session.operations) >= OPERATION_LIMIT:
                    raise LifecycleError(429, "OCR_OPERATION_QUOTA")
            if stage == "PREVIEW" and state.preview.retained is not None:
                assert state.preview.latest is not None
                view = Operation(operation_id=op_id, stage="PREVIEW", page=page)
                session.operations[op_id] = _Terminal(view, None, preview_id=state.preview.latest)
                session.activity = now
                return session, state, None, state.preview.retained.metadata
            if stage == "RECOGNIZE" and state.retained and state.retained.status == "COMPLETE":
                raise LifecycleError(409, "OCR_PAGE_ALREADY_COMPLETE")
            if stage == "RECOGNIZE" and state.review is not None and state.review.disposition != "UNREVIEWED":
                raise LifecycleError(409, "OCR_PAGE_ALREADY_CONFIRMED")
            if attempt.attempts >= ATTEMPT_LIMIT:
                raise LifecycleError(422, "OCR_ATTEMPT_LIMIT")
            active = _Operation(Operation(operation_id=op_id, stage=stage, page=page), cancel)
            session.active = active
            session.mutation = True
            session.mutation_page = page
            return session, state, selection, active

    def _dispatch(self, session: _Session, operation: _Operation, deadline: float) -> tuple[str, float]:
        with self._lock:
            now = self._clock()
            self._check_live(session, now)
            if operation.token.is_cancelled():
                raise ScanOCRCancelledError()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LifecycleError(504, "PROCESSING_TIMEOUT")
            operation.revision = _revision()
            operation.dispatched_at = now
            return _revision(), remaining

    def _check_live(self, session: _Session, now: float) -> None:
        if not session.closing and now >= session.expiry():
            self._revoke(session, now, expired=True)
        if self._stopping or session.closing:
            raise ScanOCRCancelledError()

    def _refused_dispatch(self, session: _Session, work: _Operation) -> None:
        with self._lock:
            if session.closing:
                session.active = None
                raise ScanOCRCancelledError()
            if work.token.is_cancelled():
                op_id = work.view.operation_id
                now = self._clock()
                try:
                    self._reserve_intent(session, op_id, now)
                except LifecycleError:
                    # A cancel may already have been acknowledged while P2a decided
                    # the permit. Keep that dispatched ID in its reserved receipt slot.
                    session.operations[op_id] = _Terminal(work.view, _CANCELLED, now + CANCEL_TTL)
                session.active = None
                raise ScanOCRCancelledError()
            session.active = None

    def _finish(
        self, session: _Session, state: _Page, operation: _Operation, recognition_revision: str,
        record: _Record | None, error: tuple[int, str] | None, warnings: tuple[str, ...],
        details: tuple[Warning, ...], deadline: float,
    ) -> tuple[tuple[int, str] | None, list[Artifact]]:
        with self._lock:
            now = self._clock()
            self._check_live(session, now)
            if operation.token.is_cancelled():
                error = _CANCELLED
                warnings, details = (), ()
            elif time.monotonic() >= deadline:
                error = (504, "PROCESSING_TIMEOUT")
            if error is not None:
                status = "CANCELLED" if error == _CANCELLED else "FAILED"
                state.attempt = Attempt(status=status, error_code=error[1], warning_codes=list(warnings))
                state.failures.add(error[1])
                state.failures.update(warnings)
                record = _Record(recognition_revision, status, None, warnings, details)
            else:
                assert record is not None and record.status in ("COMPLETE", "PARTIAL")
                state.attempt = Attempt(status=record.status, warning_codes=list(record.warning_codes))
            previous = state.retained
            replaced: list[Artifact] = []
            if error is None or previous is None or previous.status != "PARTIAL":
                state.retained = record
                if previous is not None:
                    previous.retired = True
                    if not previous.readers and previous.artifact is not None:
                        replaced.append(previous.artifact)
                old_review = state.retire_review()
                if old_review is not None:
                    old_review.retired = True
                    if not old_review.readers:
                        replaced.append(old_review.artifact)
            state.latest = operation.view.operation_id
            session.operations[state.latest] = _Terminal(operation.view, error)
            state.attempts += 1
            page = operation.view.page
            assert page is not None
            session.pages[page] = state
            session.locked = True
            session.activity = now
            session.revision = _revision()
            session.active = None
            return error, replaced

    def preview(
        self, ident: str, token: bytes, page: int, op_id: str, cancel: ScanCancelToken,
    ) -> Preview:
        from app.core import scan_ocr_jobs

        deadline = time.monotonic() + scan_ocr_jobs.PREVIEW_SECONDS
        session, state, _, work = self._begin(ident, token, page, op_id, cancel, stage="PREVIEW")
        if isinstance(work, Preview):
            return work
        assert isinstance(work, _Operation)

        candidate = None
        published = False
        metadata = None
        error = None
        try:
            candidate = session.storage.stage(scan_ocr_jobs.PREVIEW_BYTES)
            envelope = SCAN_JOB_ENVELOPES["page_preview"]
            with (
                session.source.lease() as source,
                session.storage.reserve_scratch(envelope.scratch_reservation_bytes, envelope.scratch_reservation_inodes),
            ):
                descriptor = scan_ocr_jobs.PagePreviewDescriptor(str(source.path), page, source_identity=source.identity)
                _, remaining = self._dispatch(session, work, deadline)
                try:
                    outcome = scan_ocr_jobs.run_scan_job(
                        descriptor, manager=self.manager, cancel_token=cancel, lease_ref=source,
                        candidate_reservation_ref=candidate, timeout_s=remaining,
                    )
                except _DISPATCH_REFUSALS:
                    self._refused_dispatch(session, work)
                    raise
                except Exception as exc:
                    error = _recognition_error(exc)
                finally:
                    scan_ocr_jobs.verify_scan_job_custody(session.storage, self.manager)
            if error is None:
                with self._lock:
                    self._check_live(session, self._clock())
                try:
                    if type(outcome.payload) is bytes and len(outcome.payload) > scan_ocr_jobs.PREVIEW_BYTES:
                        raise ScanOCRArtifactTooLargeError()
                    metadata = scan_ocr_jobs.preview_metadata(outcome.payload, page)
                    candidate.write(outcome.payload)
                    candidate.promote()
                except ScanOCRArtifactTooLargeError:
                    error = (422, "OCR_ARTIFACT_TOO_LARGE")
                except (AttributeError, ValueError, zlib.error):
                    error = (500, "OCR_RENDER_FAILED")
            self.check_health()
            with self._lock:
                now = self._clock()
                self._check_live(session, now)
                if cancel.is_cancelled():
                    error = _CANCELLED
                elif time.monotonic() >= deadline:
                    error = (504, "PROCESSING_TIMEOUT")
                preview = state.preview
                if error is None:
                    assert metadata is not None
                    preview.retained = _PreviewRecord(metadata, candidate)
                    preview.attempt = Attempt(status="COMPLETE")
                    published = True
                else:
                    status = "CANCELLED" if error == _CANCELLED else "FAILED"
                    preview.attempt = Attempt(status=status, error_code=error[1])
                preview.latest = op_id
                preview.attempts += 1
                session.pages[page] = state
                session.operations[op_id] = _Terminal(work.view, error)
                session.activity = now
                session.revision = _revision()
                session.active = None
            if error is not None:
                raise LifecycleError(*error)
            return metadata
        finally:
            try:
                if candidate is not None and not published:
                    candidate.close()
                if not self.storage.available:
                    raise ScanOCRContainmentUnavailableError()
            finally:
                self._release_mutation(session)

    def recognize(
        self, ident: str, token: bytes, page: int, op_id: str, cancel: ScanCancelToken,
    ) -> bytes:
        from app.core import scan_ocr_jobs

        deadline = time.monotonic() + COMPARISON_TIMEOUT_SECONDS
        session, state, selection, work = self._begin(ident, token, page, op_id, cancel)
        if isinstance(work, _Record):
            return self._read_held(session, work)
        assert isinstance(work, _Operation) and selection is not None

        candidate = None
        replaced: list[Artifact] = []
        published = False
        try:
            # Reserve the replacement before exposing an active operation. P2a still
            # owns the nonqueued shared permit and reports a refusal as WorkerBusyError.
            candidate = session.storage.stage(RECOGNITION_BYTES)
            envelope = SCAN_JOB_ENVELOPES["page_recognize_force"]
            with (
                session.source.lease() as source,
                session.storage.reserve_scratch(envelope.scratch_reservation_bytes, envelope.scratch_reservation_inodes),
            ):
                descriptor = scan_ocr_jobs.ForcedPageRecognizeDescriptor(
                    str(source.path), page, selection.language, source_identity=source.identity,
                )
                revision, remaining = self._dispatch(session, work, deadline)
                try:
                    outcome = scan_ocr_jobs.run_scan_job(
                        descriptor, manager=self.manager, cancel_token=cancel, lease_ref=source,
                        candidate_reservation_ref=candidate, timeout_s=remaining,
                    )
                except _DISPATCH_REFUSALS:
                    self._refused_dispatch(session, work)
                    raise
                except Exception as exc:
                    error, warnings, details = _recognition_error(exc), (), ()
                    result = None
                else:
                    try:
                        result, warnings, details = _adapt_recognition(outcome, page, selection, revision)
                        error = None if result is not None else _empty_recognition_error(warnings)
                    except (TypeError, ValueError, AttributeError):
                        error, warnings, details, result = (500, "PROCESSING_FAILED"), (), (), None
                finally:
                    scan_ocr_jobs.verify_scan_job_custody(session.storage, self.manager)
            with self._lock:
                self._check_live(session, self._clock())
            record = None
            raw = b""
            if result is not None:
                try:
                    raw = result.model_dump_json(exclude_none=False).encode("utf-8")
                    candidate.write(raw)
                    candidate.promote()
                except ScanOCRArtifactTooLargeError:
                    error = (422, "OCR_ARTIFACT_TOO_LARGE")
                else:
                    record = _Record(revision, result.status, candidate, warnings)
            self.check_health()
            error, replaced = self._finish(
                session, state, work, revision, record, error, warnings, details, deadline,
            )
            if error is not None:
                raise LifecycleError(*error)
            published = True
            return raw
        finally:
            try:
                if candidate is not None and not published:
                    candidate.close()
                for obsolete in replaced:
                    obsolete.close()
                if not self.storage.available:
                    raise ScanOCRContainmentUnavailableError()
            finally:
                self._release_mutation(session)

    def _release_mutation(self, session: _Session) -> None:
        with self._lock:
            session.active = None
            session.mutation = False
            session.mutation_page = None
            clean = self._claim_cleanup(session)
        if clean:
            self._dispose(session)

    def _hold_record(self, session: _Session, record: _Record | _PreviewRecord | _ReviewRecord) -> None:
        record.readers += 1
        session.readers += 1

    def _release_record(self, session: _Session, record: _Record | _PreviewRecord | _ReviewRecord) -> None:
        with self._lock:
            record.readers -= 1
            retire = record.retired and record.readers == 0
        try:
            if retire:
                record.artifact.close()
        finally:
            with self._lock:
                session.readers -= 1
                clean = self._claim_cleanup(session)
            if clean:
                self._dispose(session)

    @contextmanager
    def image(self, ident: str, token: bytes, page: int):
        from app.core.scan_ocr_jobs import PREVIEW_BYTES, _open_immutable_source

        with self._lock:
            now = self._clock()
            session = self._authorized(ident, token, now)
            self._rate(session, now)
            self._selected(session, page)
            stored = session.pages.get(page)
            record = stored.preview.retained if stored else None
            if record is None:
                raise LifecycleError(404, "OCR_PREVIEW_NOT_READY")
            self._hold_record(session, record)
        try:
            with record.artifact.lease() as pin, _open_immutable_source(pin.path, pin.identity) as stream:
                if not 0 < pin.identity.size <= PREVIEW_BYTES:
                    raise ScanOCRContainmentUnavailableError()

                def read(size: int) -> bytes:
                    try:
                        data = stream.read(size)
                        if len(data) != size:
                            raise ScanOCRContainmentUnavailableError()
                        return data
                    except (OSError, ScanOCRContainmentUnavailableError):
                        session.storage.quarantine()
                        raise ScanOCRContainmentUnavailableError() from None

                yield read, pin.identity.size
        except (OSError, ScanOCRContainmentUnavailableError):
            session.storage.quarantine()
            raise ScanOCRContainmentUnavailableError() from None
        finally:
            self._release_record(session, record)

    def _read_artifact_bytes(
        self, session: _Session, artifact: Artifact, max_bytes: int,
    ) -> bytes:
        from app.core.scan_ocr_jobs import _open_immutable_source

        try:
            with artifact.lease() as pin, _open_immutable_source(pin.path, pin.identity) as stream:
                data = stream.read(max_bytes + 1)
                if len(data) != pin.identity.size or not 0 < len(data) <= max_bytes:
                    raise ScanOCRContainmentUnavailableError()
            return data
        except (OSError, ScanOCRContainmentUnavailableError):
            session.storage.quarantine()
            raise ScanOCRContainmentUnavailableError() from None

    def _read_held(self, session: _Session, record: _Record) -> bytes:
        try:
            assert record.artifact is not None
            return self._read_artifact_bytes(session, record.artifact, RECOGNITION_BYTES)
        finally:
            self._release_record(session, record)

    def _read_review_held(self, session: _Session, record: _ReviewRecord) -> bytes:
        try:
            return self._read_artifact_bytes(session, record.artifact, REVIEW_BYTES)
        finally:
            self._release_record(session, record)

    def page(self, ident: str, token: bytes, page: int) -> dict:
        with self._lock:
            now = self._clock()
            session = self._authorized(ident, token, now)
            self._rate(session, now)
            selection = self._selected(session, page)
            state = self._page_view(session, page)
            stored = session.pages.get(page)
            preview = stored.preview.retained.metadata if stored and stored.preview.retained else None
            record = stored.retained if stored else None
            rev_record = stored.review if stored else None
            failures = set(stored.failures) if stored else set()
            if record and record.artifact:
                self._hold_record(session, record)
            if rev_record is not None:
                self._hold_record(session, rev_record)
        recognition = None
        review = None
        with ExitStack() as leases:
            if record and record.artifact:
                leases.callback(self._release_record, session, record)
            if rev_record is not None:
                leases.callback(self._release_record, session, rev_record)
            if record is not None:
                if record.artifact is not None:
                    recognition = Recognition.model_validate_json(
                        self._read_artifact_bytes(session, record.artifact, RECOGNITION_BYTES),
                    )
                else:
                    recognition = Recognition(
                        page=page, recognition_revision=record.revision, status=record.status,
                        requested_language=selection.language, effective_language=None, source=None,
                        text="", lines=[], tables=[], warnings=list(record.warning_details),
                        blank_suggested=False, wall_ms=0,
                    )
            if rev_record is not None:
                review = Review.model_validate_json(
                    self._read_artifact_bytes(session, rev_record.artifact, REVIEW_BYTES),
                )
                merged_failures = sorted(set(review.failed_attempt_warning_codes) | failures)
                if merged_failures != review.failed_attempt_warning_codes:
                    review = review.model_copy(update={"failed_attempt_warning_codes": merged_failures})
        return {"state": state, "preview": preview, "recognition": recognition, "review": review}

    def review(
        self, ident: str, token: bytes, page: int, data: Any, cancel: ScanCancelToken | None = None,
    ) -> ReviewResult:
        try:
            write = ReviewWrite.model_validate(data)
        except ValidationError:
            raise LifecycleError(422, "OCR_INVALID_REQUEST") from None
        validate_review_write_static(write)
        digest = write_fingerprint(write)

        replay_record: _ReviewRecord | None = None
        replay_revision = ""
        replay_failures: set[str] = set()
        current_rec: _Record | None = None
        rec_held = False
        with self._lock:
            now = self._clock()
            session = self._authorized(ident, token, now)
            self._rate(session, now)
            selection = self._selected(session, page)
            if session.mutation:
                active = session.active
                collision = (active is not None and active.view.page == page) or session.mutation_page == page
                raise LifecycleError(409, "OCR_PAGE_BUSY" if collision else "OCR_SESSION_BUSY")
            state = session.pages.get(page) or _Page()
            current_review = state.review
            if (
                current_review is not None
                and current_review.last_write_digest is not None
                and current_review.last_session_revision == session.revision
                and hmac.compare_digest(current_review.last_write_digest, digest)
            ):
                self._hold_record(session, current_review)
                replay_record = current_review
                replay_revision = session.revision
                replay_failures = set(state.failures)
            else:
                current_rev_rev = current_review.revision if current_review is not None else None
                if write.expected_review_revision != current_rev_rev:
                    raise LifecycleError(409, "OCR_STALE_REVISION")
                current_rec = state.retained
                current_rec_rev = current_rec.revision if current_rec is not None else None
                if write.recognition_revision != current_rec_rev:
                    raise LifecycleError(409, "OCR_STALE_REVISION")
                if write.disposition in ("CHECKED_AGAINST_IMAGE", "CONFIRMED_BLANK"):
                    if current_review is not None and current_review.disposition == "EXCLUDED":
                        # Khôi phục trang đã loại phải đi qua UNREVIEWED (SPEC §2.2).
                        raise LifecycleError(422, "OCR_INVALID_REQUEST")
                    if state.preview.retained is None:
                        raise LifecycleError(409, "OCR_PREVIEW_REQUIRED")
                    if current_rec is None:
                        raise LifecycleError(422, "OCR_INVALID_REQUEST")
                session.mutation = True
                session.mutation_page = page
                if current_rec is not None and current_rec.artifact is not None:
                    self._hold_record(session, current_rec)
                    rec_held = True
                failures = sorted(state.failures)
                retained_codes = current_rec.warning_codes if current_rec is not None else ()
                retained_details = current_rec.warning_details if current_rec is not None else ()

        if replay_record is not None:
            replayed = Review.model_validate_json(self._read_review_held(session, replay_record))
            merged = sorted(set(replayed.failed_attempt_warning_codes) | replay_failures)
            if merged != replayed.failed_attempt_warning_codes:
                replayed = replayed.model_copy(update={"failed_attempt_warning_codes": merged})
            return ReviewResult(review=replayed, revision=replay_revision)

        candidate: Artifact | None = None
        replaced: Artifact | None = None
        published = False
        try:
            recognition = None
            if current_rec is not None:
                if rec_held:
                    try:
                        assert current_rec.artifact is not None
                        raw_rec = self._read_artifact_bytes(session, current_rec.artifact, RECOGNITION_BYTES)
                    finally:
                        self._release_record(session, current_rec)
                        rec_held = False
                    recognition = Recognition.model_validate_json(raw_rec)
                else:
                    recognition = Recognition(
                        page=page, recognition_revision=current_rec.revision, status=current_rec.status,
                        requested_language=selection.language, effective_language=None, source=None,
                        text="", lines=[], tables=[], warnings=list(retained_details),
                        blank_suggested=False, wall_ms=0,
                    )
            review_rev = _revision()
            built_review, raw = build_review(
                write,
                review_revision=review_rev,
                recognition=recognition,
                retained_warning_codes=retained_codes,
                failed_attempt_warning_codes=failures,
            )
            with self._lock:
                self._check_live(session, self._clock())
            candidate = session.storage.stage(REVIEW_BYTES)
            candidate.write(raw)
            candidate.promote()
            self.check_health()
            with self._lock:
                now = self._clock()
                self._check_live(session, now)
                if cancel is not None and cancel.is_cancelled():
                    # Client đã ngắt kết nối trước khi công bố: không đổi trạng thái hay gia hạn TTL.
                    raise ScanOCRCancelledError()
                new_session_rev = _revision()
                new_record = _ReviewRecord(
                    revision=review_rev,
                    recognition_revision=built_review.recognition_revision,
                    disposition=built_review.disposition,
                    artifact=candidate,
                    warning_codes=tuple(built_review.warning_codes),
                    last_write_digest=digest,
                    last_session_revision=new_session_rev,
                )
                previous = state.review
                state.review = new_record
                if previous is not None:
                    previous.retired = True
                    if not previous.readers:
                        replaced = previous.artifact
                session.pages[page] = state
                session.activity = now
                session.revision = new_session_rev
                if built_review.disposition in ("CHECKED_AGAINST_IMAGE", "CONFIRMED_BLANK"):
                    session.confirmed = True
                published = True
            return ReviewResult(review=built_review, revision=new_session_rev)
        finally:
            try:
                if rec_held and current_rec is not None:
                    self._release_record(session, current_rec)
                if candidate is not None and not published:
                    candidate.close()
                if replaced is not None:
                    replaced.close()
                if not self.storage.available:
                    raise ScanOCRContainmentUnavailableError()
            finally:
                self._release_mutation(session)

    def _begin_compare(
        self,
        req: CompareRequest,
        old_token: bytes,
        new_token: bytes,
        cancel: ScanCancelToken,
    ) -> tuple[_PinnedCompareSide, _PinnedCompareSide, _Operation, _Operation]:
        op_id = operation_id(req.operation_id)
        with self._lock:
            now = self._clock()
            # Authenticate BOTH capabilities before returning any side-specific error.
            auth_results: list[tuple[_Session | None, bool]] = []
            for ident, tok in ((req.old.session_id, old_token), (req.new.session_id, new_token)):
                sess, tomb = self._match(ident, tok)
                if sess is not None and not sess.closing:
                    if now >= sess.expiry():
                        auth_results.append((None, True))
                    else:
                        auth_results.append((sess, False))
                elif tomb is not None and tomb.expired and now < tomb.expiry:
                    auth_results.append((None, True))
                else:
                    auth_results.append((None, False))

            (old_sess, old_expired), (new_sess, new_expired) = auth_results
            if (old_sess is None and not old_expired) or (new_sess is None and not new_expired):
                raise LifecycleError(404, "OCR_SESSION_NOT_FOUND")
            if old_expired:
                raise LifecycleError(410, "OCR_SESSION_EXPIRED", side="old")
            if new_expired:
                raise LifecycleError(410, "OCR_SESSION_EXPIRED", side="new")
            assert old_sess is not None and new_sess is not None

            if old_sess.ident == new_sess.ident:
                raise LifecycleError(422, "OCR_INVALID_REQUEST")
            if old_sess.kind == "DIGITAL" and new_sess.kind == "DIGITAL":
                raise LifecycleError(422, "OCR_INVALID_REQUEST")

            # Refill and check both rate buckets atomically before decrementing either.
            for sess in (old_sess, new_sess):
                sess.rate = min(RATE_BURST, sess.rate + (now - sess.rate_at) * RATE_PER_SECOND)
                sess.rate_at = now
            if old_sess.rate < 1 or new_sess.rate < 1:
                raise LifecycleError(429, "OCR_OPERATION_QUOTA")
            old_sess.rate -= 1
            new_sess.rate -= 1

            # Primary (old) owns the operation_id lifecycle.
            prior = self._terminal(old_sess, op_id, now)
            if prior is not None:
                if prior.view.stage != "COMPARE":
                    raise LifecycleError(422, "OCR_INVALID_REQUEST")
                if prior.refused_until is not None:
                    raise ScanOCRCancelledError()
                raise LifecycleError(409, "OCR_ATTEMPT_SUPERSEDED")

            old_active = old_sess.active
            if old_active is not None and old_active.cancelable and old_active.view.operation_id == op_id:
                if old_active.view.stage != "COMPARE":
                    raise LifecycleError(422, "OCR_INVALID_REQUEST")
                raise LifecycleError(409, "OCR_SESSION_BUSY", side="old")

            # Validate selection, range projection, and 20-page combined scan ceiling.
            resolved_scopes: list[tuple[str, _Session, ScanSelection | PageRange, PageRange]] = []
            projected_scan_pages = 0
            for side_name, sess, ref in (("old", old_sess, req.old), ("new", new_sess, req.new)):
                if sess.kind == "SCAN":
                    if not isinstance(sess.selection, ScanSelection):
                        raise LifecycleError(409, "OCR_SELECTION_REQUIRED", side=side_name)
                    eff_sel: ScanSelection | PageRange = sess.selection
                else:
                    eff_sel = (
                        sess.selection
                        if isinstance(sess.selection, PageRange)
                        else PageRange(first_page=1, last_page=sess.page_count)
                    )
                if ref.range is None:
                    proj = PageRange(first_page=eff_sel.first_page, last_page=eff_sel.last_page)
                else:
                    if not (
                        eff_sel.first_page <= ref.range.first_page <= ref.range.last_page <= eff_sel.last_page
                    ):
                        raise LifecycleError(422, "OCR_INVALID_PAGE_RANGE", side=side_name)
                    proj = ref.range
                if sess.kind == "SCAN":
                    projected_scan_pages += proj.last_page - proj.first_page + 1
                resolved_scopes.append((side_name, sess, eff_sel, proj))
            if projected_scan_pages > COMPARE_SCAN_PAGE_LIMIT:
                raise LifecycleError(422, "OCR_PAGE_LIMIT_EXCEEDED")

            # Pre-admission cancel intent on primary consumes zero compare attempts.
            _prune(old_sess.intents, now, float)
            if op_id in old_sess.intents or cancel.is_cancelled():
                raise ScanOCRCancelledError()

            # Check busy BEFORE revision/confirmation to report concurrent mutation cleanly.
            if old_sess.mutation:
                raise LifecycleError(409, "OCR_SESSION_BUSY", side="old")
            if new_sess.mutation:
                raise LifecycleError(409, "OCR_SESSION_BUSY", side="new")

            # Pin revisions atomically on both sides.
            if req.old.revision != old_sess.revision:
                raise LifecycleError(409, "OCR_STALE_REVISION", side="old")
            if req.new.revision != new_sess.revision:
                raise LifecycleError(409, "OCR_STALE_REVISION", side="new")

            # Verify SCAN confirmation and nonblank comparable pages.
            pinned_pages_by_side: dict[str, tuple[_PinnedComparePage, ...]] = {}
            for side_name, sess, _, proj in resolved_scopes:
                if sess.kind != "SCAN":
                    pinned_pages_by_side[side_name] = ()
                    continue
                missing: list[int] = []
                has_checked = False
                side_pages: list[_PinnedComparePage] = []
                for p in range(proj.first_page, proj.last_page + 1):
                    st = sess.pages.get(p)
                    rev = st.review if st is not None else None
                    rec = st.retained if st is not None else None
                    if rev is None or rev.disposition not in ("CHECKED_AGAINST_IMAGE", "CONFIRMED_BLANK", "EXCLUDED"):
                        missing.append(p)
                        continue
                    if rev.disposition in ("CHECKED_AGAINST_IMAGE", "CONFIRMED_BLANK"):
                        if rec is None or rev.recognition_revision != rec.revision:
                            missing.append(p)
                            continue
                    if rev.disposition == "CHECKED_AGAINST_IMAGE":
                        has_checked = True
                    side_pages.append(_PinnedComparePage(p, rev, rec, tuple(sorted(st.failures)) if st else ()))
                if missing:
                    raise LifecycleError(
                        409, "OCR_CONFIRMATION_REQUIRED", side=side_name, missing_pages=tuple(missing[:20]),
                    )
                if not has_checked:
                    raise LifecycleError(409, "OCR_NO_COMPARABLE_TEXT", side=side_name)
                pinned_pages_by_side[side_name] = tuple(side_pages)

            # Operation ID and 12-compare-per-session quotas.
            if len(old_sess.operations) >= OPERATION_LIMIT:
                for known in tuple(old_sess.operations):
                    self._terminal(old_sess, known, now)
                if len(old_sess.operations) >= OPERATION_LIMIT:
                    raise LifecycleError(429, "OCR_OPERATION_QUOTA")
            if old_sess.compare_attempts >= COMPARE_ATTEMPT_LIMIT:
                raise LifecycleError(429, "OCR_OPERATION_QUOTA", side="old")
            if new_sess.compare_attempts >= COMPARE_ATTEMPT_LIMIT:
                raise LifecycleError(429, "OCR_OPERATION_QUOTA", side="new")

            # Atomically lease BOTH sessions and hold all pinned records under the single lock.
            view = Operation(operation_id=op_id, stage="COMPARE", page=None)
            old_op = _Operation(view, cancel, cancelable=True)
            new_op = _Operation(view, cancel, cancelable=False)
            old_sess.active = old_op
            old_sess.mutation = True
            old_sess.mutation_page = None
            new_sess.active = new_op
            new_sess.mutation = True
            new_sess.mutation_page = None

            pinned_sides: list[_PinnedCompareSide] = []
            for side_name, sess, eff_sel, proj in resolved_scopes:
                p_pages = pinned_pages_by_side[side_name]
                for pp in p_pages:
                    self._hold_record(sess, pp.review)
                    if pp.retained is not None and pp.retained.artifact is not None:
                        self._hold_record(sess, pp.retained)
                pinned_sides.append(_PinnedCompareSide(side_name, sess, sess.revision, eff_sel, proj, p_pages))
            return pinned_sides[0], pinned_sides[1], old_op, new_op

    def _dispatch_compare(
        self,
        old_sess: _Session,
        new_sess: _Session,
        old_op: _Operation,
        new_op: _Operation,
        deadline: float,
    ) -> float:
        with self._lock:
            now = self._clock()
            self._check_live(old_sess, now)
            self._check_live(new_sess, now)
            if old_op.token.is_cancelled():
                raise ScanOCRCancelledError()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise LifecycleError(504, "PROCESSING_TIMEOUT")
            # Expose active COMPARE on both sessions WITHOUT mutating either session revision.
            old_op.revision = old_sess.revision
            old_op.dispatched_at = now
            new_op.revision = new_sess.revision
            new_op.dispatched_at = now
            return remaining

    def _refused_compare_dispatch(
        self, old_sess: _Session, new_sess: _Session, old_op: _Operation,
    ) -> None:
        with self._lock:
            old_sess.active = None
            new_sess.active = None
            if old_sess.closing or new_sess.closing:
                raise ScanOCRCancelledError()
            if old_op.token.is_cancelled():
                op_id = old_op.view.operation_id
                now = self._clock()
                try:
                    self._reserve_intent(old_sess, op_id, now)
                except LifecycleError:
                    old_sess.operations[op_id] = _Terminal(old_op.view, _CANCELLED, now + CANCEL_TTL)
                raise ScanOCRCancelledError()

    def _finish_compare(
        self,
        old_sess: _Session,
        new_sess: _Session,
        old_op: _Operation,
        error: tuple[int, str, str | None] | None,
        deadline: float,
    ) -> tuple[int, str, str | None] | None:
        with self._lock:
            now = self._clock()
            for sess in (old_sess, new_sess):
                if not sess.closing and now >= sess.expiry():
                    self._revoke(sess, now, expired=True)
            op_id = old_op.view.operation_id
            if self._stopping or old_sess.closing or new_sess.closing:
                if not self._stopping:
                    if not old_sess.closing:
                        old_sess.operations[op_id] = _Terminal(old_op.view, _CANCELLED)
                        old_sess.compare_attempts += 1
                        old_sess.activity = now
                    if not new_sess.closing:
                        new_sess.compare_attempts += 1
                        new_sess.activity = now
                old_sess.active = None
                new_sess.active = None
                raise ScanOCRCancelledError()
            if old_op.token.is_cancelled():
                error = (409, "OCR_OPERATION_CANCELLED", None)
            elif error is None and time.monotonic() >= deadline:
                error = (504, "PROCESSING_TIMEOUT", None)
            old_sess.operations[op_id] = _Terminal(
                old_op.view, None if error is None else (error[0], error[1]),
            )
            old_sess.compare_attempts += 1
            new_sess.compare_attempts += 1
            old_sess.activity = now
            new_sess.activity = now
            old_sess.active = None
            new_sess.active = None
            return error

    def _release_compare_mutations(self, old_sess: _Session, new_sess: _Session) -> None:
        ready: list[_Session] = []
        with self._lock:
            for sess in (old_sess, new_sess):
                sess.active = None
                sess.mutation = False
                sess.mutation_page = None
                if self._claim_cleanup(sess):
                    ready.append(sess)
        clean = True
        for sess in ready:
            try:
                self._dispose(sess)
            except ScanOCRContainmentUnavailableError:
                clean = False
        if not clean:
            raise ScanOCRContainmentUnavailableError()

    def compare(
        self,
        req: CompareRequest,
        old_token: bytes,
        new_token: bytes,
        cancel: ScanCancelToken,
    ) -> bytes:
        from app.core import scan_ocr_jobs
        from app.schemas.alignment import StructuredComparisonResponse, serialize_structured_response

        deadline = time.monotonic() + COMPARISON_TIMEOUT_SECONDS
        old_pin, new_pin, old_op, new_op = self._begin_compare(req, old_token, new_token, cancel)
        old_sess, new_sess = old_pin.session, new_pin.session
        try:
            with ExitStack() as stack:
                # Release all registry-held record counts before releasing mutation leases.
                for side_pin in (old_pin, new_pin):
                    for pp in side_pin.pages:
                        stack.callback(self._release_record, side_pin.session, pp.review)
                        if pp.retained is not None and pp.retained.artifact is not None:
                            stack.callback(self._release_record, side_pin.session, pp.retained)

                lease_refs: list[Any] = []
                side_specs: dict[str, dict[str, Any]] = {}
                for side_pin in (old_pin, new_pin):
                    sess = side_pin.session
                    if sess.kind == "DIGITAL":
                        src = stack.enter_context(sess.source.lease())
                        lease_refs.append(src)
                        ident = src.identity
                        side_specs[side_pin.side] = {
                            "kind": "DIGITAL",
                            "physical_page_count": sess.page_count,
                            "revision": side_pin.revision,
                            "selection": side_pin.selection.model_dump(mode="json"),
                            "range": side_pin.projected.model_dump(mode="json"),
                            "source_path": str(src.path),
                            "source_identity": [
                                ident.device, ident.inode, ident.size, ident.mtime_ns, ident.ctime_ns,
                            ],
                        }
                    else:
                        session_dir: str | None = None
                        page_entries: list[dict[str, Any]] = []
                        for pp in side_pin.pages:
                            rev_pin = stack.enter_context(pp.review.artifact.lease())
                            lease_refs.append(rev_pin)
                            if session_dir is None:
                                session_dir = str(rev_pin.path.parent)
                            ri = rev_pin.identity
                            entry: dict[str, Any] = {
                                "p": pp.page,
                                "rev": [
                                    rev_pin.path.name, ri.device, ri.inode, ri.size, ri.mtime_ns, ri.ctime_ns,
                                ],
                            }
                            if pp.retained is not None:
                                if pp.retained.artifact is not None:
                                    rec_pin = stack.enter_context(pp.retained.artifact.lease())
                                    lease_refs.append(rec_pin)
                                    ci = rec_pin.identity
                                    entry["rec"] = [
                                        rec_pin.path.name, ci.device, ci.inode, ci.size, ci.mtime_ns, ci.ctime_ns,
                                    ]
                                else:
                                    entry["rec"] = {
                                        "rev": pp.retained.revision,
                                        "st": pp.retained.status,
                                        "wc": list(pp.retained.warning_codes),
                                    }
                            if pp.failed_codes:
                                entry["fw"] = list(pp.failed_codes)
                            page_entries.append(entry)
                        assert session_dir is not None
                        side_specs[side_pin.side] = {
                            "kind": "SCAN",
                            "physical_page_count": sess.page_count,
                            "revision": side_pin.revision,
                            "selection": side_pin.selection.model_dump(mode="json"),
                            "range": side_pin.projected.model_dump(mode="json"),
                            "session_dir": session_dir,
                            "pages": page_entries,
                        }

                envelope = SCAN_JOB_ENVELOPES["structured_compare"]
                # Reserve shared compare scratch once, charged to primary plus instance cap (§3.1).
                stack.enter_context(
                    old_sess.storage.reserve_scratch(
                        envelope.scratch_reservation_bytes, envelope.scratch_reservation_inodes,
                    )
                )
                descriptor = scan_ocr_jobs.ScanCompareDescriptor(side_specs["old"], side_specs["new"])
                remaining = self._dispatch_compare(old_sess, new_sess, old_op, new_op, deadline)
                error: tuple[int, str, str | None] | None = None
                outcome = None
                try:
                    outcome = scan_ocr_jobs.run_scan_job(
                        descriptor,
                        manager=self.manager,
                        cancel_token=cancel,
                        lease_ref=tuple(lease_refs),
                        timeout_s=remaining,
                    )
                except _DISPATCH_REFUSALS:
                    self._refused_compare_dispatch(old_sess, new_sess, old_op)
                    raise
                except ScanOCRArtifactTooLargeError:
                    error = (422, "RESULT_TOO_LARGE", None)
                except Exception as exc:
                    st, code = _recognition_error(exc)
                    error = (st, code, None)
                finally:
                    scan_ocr_jobs.verify_scan_job_custody(old_sess.storage, self.manager)

            raw_bytes = b""
            if error is None and outcome is not None:
                payload = outcome.payload
                if isinstance(payload, dict) and "_compare_error" in payload and len(payload) == 1:
                    err = payload["_compare_error"]
                    if (
                        isinstance(err, dict)
                        and type(err.get("status")) is int
                        and type(err.get("error_code")) is str
                        and err.get("side") in (None, "old", "new")
                    ):
                        error = (err["status"], err["error_code"], err.get("side"))
                    else:
                        error = (500, "PROCESSING_FAILED", None)
                else:
                    try:
                        # Single parent-side trust-boundary validation, binding check, and wire-exact encoding.
                        model = StructuredComparisonResponse.model_validate(payload)
                        if model.scan_ocr is None:
                            raise ValueError("Missing scan_ocr in compare result")
                        _verify_compare_binding(model, old_pin, new_pin)
                        raw_bytes = serialize_structured_response(model)
                        if len(raw_bytes) > MAX_COMPACT_BYTES:
                            error = (422, "RESULT_TOO_LARGE", None)
                    except (ValidationError, ValueError, TypeError):
                        error = (500, "PROCESSING_FAILED", None)

            self.check_health()
            settled_error = self._finish_compare(old_sess, new_sess, old_op, error, deadline)
            if settled_error is not None:
                raise LifecycleError(settled_error[0], settled_error[1], side=settled_error[2])
            return raw_bytes
        finally:
            try:
                if not self.storage.available:
                    raise ScanOCRContainmentUnavailableError()
            finally:
                self._release_compare_mutations(old_sess, new_sess)


def _verify_compare_binding(
    model: Any, old_pin: _PinnedCompareSide, new_pin: _PinnedCompareSide,
) -> None:
    """Verify the worker's validated compare response matches the parent's pinned sessions & revisions."""
    scan_ocr = model.scan_ocr
    for scope, doc, pin in (
        (scan_ocr.old, model.old_document, old_pin),
        (scan_ocr.new, model.new_document, new_pin),
    ):
        if (
            scope.kind != pin.session.kind
            or scope.physical_page_count != pin.session.page_count
            or scope.revision != pin.revision
            or scope.selection != pin.selection
            or scope.range != pin.projected
        ):
            raise ValueError("Worker compare scope disagrees with pinned session")
        if not any(node.own_text.strip() for node in doc.nodes):
            raise ValueError("Worker compare document has no comparable text")
        if pin.session.kind == "SCAN":
            if len(scope.pages) != len(pin.pages):
                raise ValueError("Worker compare scan page count mismatch")
            for cp, pp in zip(scope.pages, pin.pages):
                exp_rec_rev = pp.retained.revision if pp.retained is not None else None
                exp_rec_st = pp.retained.status if pp.retained is not None else None
                if (
                    cp.page != pp.page
                    or cp.review_status != pp.review.disposition
                    or cp.review_revision != pp.review.revision
                    or cp.recognition_revision != exp_rec_rev
                    or cp.recognition_status != exp_rec_st
                ):
                    raise ValueError("Worker compare page state disagrees with pinned review")


_WARNING_DETAILS = {
    "DPI_CLAMPED_BY_PIXEL_CAP": "Độ phân giải ảnh bị giới hạn",
    "LOW_CONFIDENCE": "Một số từ có độ tin cậy thấp",
    "OCR_CONTENT_UNVERIFIED": "Nội dung OCR cần được đối chiếu với ảnh",
    "OCR_CRITICAL_TOKEN_UNVERIFIED": "Số tiền, ngày tháng hoặc con số quan trọng từ OCR cần đối chiếu bản gốc",
    "OCR_PAGE_TIMEOUT_DEGRADED": "Đã hết thời gian xử lý một phần của trang",
    "OCR_PASS_TIMEOUT_DEGRADED": "Đã hết thời gian cho một lượt nhận dạng",
    "OCR_RENDER_FAILED_DEGRADED": "Không thể tạo ảnh ở chất lượng yêu cầu",
    "OCR_UNVERIFIED": "Một vùng hoặc từ chưa được xác minh",
    "OCR_UNRECOGNIZED_INK": "Không nhận dạng được chữ trong một vùng",
    "EMPTY_RESULT": "OCR không nhận dạng được nội dung",
}
_REGION = re.compile(
    r"OCR_UNVERIFIED bbox=\[([0-9.]{1,12}),([0-9.]{1,12}),([0-9.]{1,12}),([0-9.]{1,12})\] "
    r"(?:page_ink_without_recognized_text|ink_without_recognized_text|text_seen_by_verification_missing_from_output)"
)


def _warnings(codes: tuple[str, ...]) -> list[Warning]:
    return [Warning(code=code, detail=_WARNING_DETAILS[code]) for code in codes]


def _recognition_error(exc: Exception) -> tuple[int, str]:
    from app.extractors.pdf_extractor import InvalidPDFError

    if isinstance(exc, InvalidPDFError):
        return 400, "INVALID_OR_ENCRYPTED_PDF"
    if isinstance(exc, WorkerTimeoutError):
        return 504, "PROCESSING_TIMEOUT"
    if isinstance(exc, ScanOCRError):
        return exc.status_code, exc.error_code
    if isinstance(exc, ScanOCRArtifactTooLargeError):
        return 422, "OCR_ARTIFACT_TOO_LARGE"
    if isinstance(exc, PDFResourceLimitError):
        return 422, "PDF_RESOURCE_LIMIT_EXCEEDED"
    return 500, "PROCESSING_FAILED"


def _empty_recognition_error(warnings: tuple[str, ...]) -> tuple[int, str]:
    if "OCR_RENDER_FAILED_DEGRADED" in warnings:
        return 500, "OCR_RENDER_FAILED"
    if {"OCR_PAGE_TIMEOUT_DEGRADED", "OCR_PASS_TIMEOUT_DEGRADED"}.intersection(warnings):
        return 504, "PROCESSING_TIMEOUT"
    return 422, "OCR_UNRECOGNIZED_INK"


def _adapt_recognition(
    outcome: Any, page: int, selection: ScanSelection, revision: str,
) -> tuple[Recognition | None, tuple[str, ...], tuple[Warning, ...]]:
    # P2a's bounded FORCE payload uses unrotated CropBox-local coordinates.
    from app.extractors.ocr.geometry import scan_displayed_box

    data = validate_ocr_page_payload(outcome.payload, expected_page=page, require_ocr_source=True)
    width, height = data["width"], data["height"]
    rotation = data["rotation"]

    def display(box):
        return scan_displayed_box(box, width, height, rotation)

    codes = {entry.partition(" ")[0] for entry in data["warnings"]} & _WARNING_DETAILS.keys()
    regions = []
    for entry in data["warnings"]:
        match = _REGION.fullmatch(entry)
        if match is not None:
            box = tuple(map(float, match.groups()))
            if 0 <= box[0] <= box[2] <= width + .01 and 0 <= box[1] <= box[3] <= height + .01:
                regions.append(Warning(
                    code="OCR_UNRECOGNIZED_INK", detail=_WARNING_DETAILS["OCR_UNRECOGNIZED_INK"],
                    box=display(box),
                ))
            codes.add("OCR_UNRECOGNIZED_INK")
    text = data["text"]
    has_text = bool(text.strip())
    if not has_text:
        codes.add("OCR_UNRECOGNIZED_INK")
    warning_codes = tuple(sorted(codes))
    summaries = _warnings(warning_codes)
    warnings = regions[:256 - len(summaries)] + summaries
    if not has_text:
        return None, warning_codes, tuple(warnings)
    if text != "\n".join(line["text"] for line in data["lines"]):
        raise ValueError("Inconsistent OCR transcript")
    lines = []
    line_start = 0
    for line_number, entry in enumerate(data["lines"], 1):
        line_text = entry["text"]
        word_end = 0
        words = []
        for word_number, word in enumerate(entry["words"], 1):
            word_text = word["text"]
            start = line_text.find(word_text, word_end)
            if not word_text or start < 0 or word["source"] != "OCR":
                raise ValueError("Inconsistent OCR word span")
            word_end = start + len(word_text)
            words.append(Word(
                word_id=f"{line_number}.{word_number}", span=(line_start + start, line_start + word_end),
                box=display(word["bbox"]), confidence=word["conf"], critical=word["critical"],
                readings=[reading["text"] for reading in word["readings"]],
            ))
        line_end = line_start + len(line_text)
        lines.append(Line(
            line_id=str(line_number), span=(line_start, line_end), source="OCR",
            box=display(entry["bbox"]), words=words,
        ))
        line_start = line_end + 1
    gaps = {"OCR_PAGE_TIMEOUT_DEGRADED", "OCR_PASS_TIMEOUT_DEGRADED",
            "OCR_RENDER_FAILED_DEGRADED", "OCR_UNRECOGNIZED_INK"}
    recognition = Recognition(
        page=page, recognition_revision=revision, status="PARTIAL" if codes & gaps else "COMPLETE",
        requested_language=selection.language, effective_language=selection.language, source="OCR",
        text=text, lines=lines, tables=[], warnings=warnings,
        blank_suggested=False, wall_ms=max(0, round(outcome.duration_s * 1000)),
    )
    return recognition, warning_codes, tuple(recognition.warnings)
