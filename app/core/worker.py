"""Chạy job trong một process riêng để kill được khi quá hạn (R-LOOP, R-CPU, R-TIMEOUT)
và giới hạn bộ nhớ ở tầng hệ điều hành (SEC-F15.2-B Layer A).

Worker con import module này khi khởi động nên không import thư viện nặng ở top-level.
"""

import collections
import ctypes
from dataclasses import dataclass
import faulthandler
import gc
import json
import multiprocessing
import multiprocessing.connection
import multiprocessing.util as _mp_util
import os
import pickle
import secrets
import shutil
import stat
import sys
import tempfile
import threading
import time
import traceback
import weakref

from app.core.config import (
    COMPARISON_TIMEOUT_SECONDS,
    MAX_ACTIVE_WORKERS,
    MAX_WORKER_AS_BYTES,
    MAX_WORKER_MEMORY_BYTES,
    MAX_WORKER_RESULT_BYTES,
)

# Worker mồ côi (API bị kill đột ngột) tự thoát sau timeout + WATCHDOG_GRACE_SECONDS.
WATCHDOG_GRACE_SECONDS = 5
JOIN_TIMEOUT_SECONDS = 5
COPY_CHUNK_BYTES = 64 * 1024
READY_HANDSHAKE_TIMEOUT_SECONDS = 5.0
RSS_POLL_INTERVAL_SECONDS = 0.025
RSS_WATCHDOG_JOIN_TIMEOUT_SECONDS = 1.0
_RSS_ZERO_RETRY_DELAYS_SECONDS = (0.001, 0.002, 0.005, 0.01)
WORKER_TEMP_PREFIX = "contractdiff-"
WORKER_MARKER_FILENAME = ".contractdiff-worker.json"
_KNOWN_TEMP_FILES = frozenset({"0.pdf", "1.pdf", "job.pickle", WORKER_MARKER_FILENAME})
_PROCESS_START_TIME = time.time()
_FILE_ATTRIBUTE_REPARSE_POINT = 0x0400

spawn_context = multiprocessing.get_context("spawn")
worker_slots = threading.BoundedSemaphore(MAX_ACTIVE_WORKERS)


class WorkerBusyError(Exception):
    pass


class WorkerTimeoutError(Exception):
    # Không kế thừa TimeoutError vì TimeoutError là một OSError.
    pass


class WorkerCrashedError(Exception):
    pass


class PDFResourceLimitError(ValueError):
    """Tệp PDF hoặc job vượt giới hạn tài nguyên (bộ nhớ / stream / toán tử)."""
    pass


class PDFExtractionTimeoutError(Exception):
    """Quá thời gian tiền kiểm tra / trích xuất PDF (ánh xạ sang HTTP 504)."""
    pass


def _has_memory_error(error) -> bool:
    """Walk exception args/__cause__/__context__ for MemoryError (I-SB-1; stdlib-only)."""
    stack = [error]
    seen = set()
    while stack:
        current = stack.pop()
        obj_id = id(current)
        if obj_id in seen:
            continue
        seen.add(obj_id)
        if isinstance(current, MemoryError):
            return True
        if isinstance(current, BaseException):
            if current.__cause__ is not None:
                stack.append(current.__cause__)
            if current.__context__ is not None:
                stack.append(current.__context__)
            for arg in getattr(current, "args", ()):
                if isinstance(arg, BaseException):
                    stack.append(arg)
    return False


# ── Layer A: OS Process Memory Isolation (Windows Job Object / POSIX RLIMIT_AS + RSS) ──

if sys.platform == "win32":
    from ctypes import wintypes

    _JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
    _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
    _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS = 9
    _PROCESS_SET_QUOTA = 0x0100
    _PROCESS_TERMINATE = 0x0001

    class _IO_COUNTERS(ctypes.Structure):
        _fields_ = [
            ("ReadOperationCount", ctypes.c_uint64),
            ("WriteOperationCount", ctypes.c_uint64),
            ("OtherOperationCount", ctypes.c_uint64),
            ("ReadTransferCount", ctypes.c_uint64),
            ("WriteTransferCount", ctypes.c_uint64),
            ("OtherTransferCount", ctypes.c_uint64),
        ]

    class _JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("PerProcessUserTimeLimit", ctypes.c_int64),
            ("PerJobUserTimeLimit", ctypes.c_int64),
            ("LimitFlags", wintypes.DWORD),
            ("MinimumWorkingSetSize", ctypes.c_size_t),
            ("MaximumWorkingSetSize", ctypes.c_size_t),
            ("ActiveProcessLimit", wintypes.DWORD),
            ("Affinity", ctypes.c_size_t),
            ("PriorityClass", wintypes.DWORD),
            ("SchedulingClass", wintypes.DWORD),
        ]

    class _JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
        _fields_ = [
            ("BasicLimitInformation", _JOBOBJECT_BASIC_LIMIT_INFORMATION),
            ("IoInfo", _IO_COUNTERS),
            ("ProcessMemoryLimit", ctypes.c_size_t),
            ("JobMemoryLimit", ctypes.c_size_t),
            ("PeakProcessMemoryUsed", ctypes.c_size_t),
            ("PeakJobMemoryUsed", ctypes.c_size_t),
        ]

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _kernel32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    _kernel32.CreateJobObjectW.restype = wintypes.HANDLE
    _kernel32.SetInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
    ]
    _kernel32.SetInformationJobObject.restype = wintypes.BOOL
    _kernel32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    _kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE
    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL
    _kernel32.QueryInformationJobObject.argtypes = [
        wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.QueryInformationJobObject.restype = wintypes.BOOL
    _kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    _kernel32.GetExitCodeProcess.restype = wintypes.BOOL


def _create_windows_job(memory_limit_bytes: int):
    if sys.platform != "win32" or not memory_limit_bytes:
        return None
    handle = _kernel32.CreateJobObjectW(None, None)
    if not handle:
        return None
    info = _JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
    info.BasicLimitInformation.LimitFlags = (
        _JOB_OBJECT_LIMIT_PROCESS_MEMORY | _JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    )
    info.ProcessMemoryLimit = int(memory_limit_bytes)
    ok = _kernel32.SetInformationJobObject(
        handle,
        _JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
        ctypes.byref(info),
        ctypes.sizeof(info),
    )
    if not ok:
        _kernel32.CloseHandle(handle)
        return None
    return handle


def _assign_windows_job(job_handle, pid: int) -> bool:
    if sys.platform != "win32" or not job_handle or not pid:
        return False
    proc_handle = _kernel32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE, False, int(pid))
    if not proc_handle:
        return False
    try:
        return bool(_kernel32.AssignProcessToJobObject(job_handle, proc_handle))
    finally:
        _kernel32.CloseHandle(proc_handle)


def _close_windows_job(job_handle) -> None:
    if sys.platform == "win32" and job_handle:
        _kernel32.CloseHandle(job_handle)


def _read_posix_rss_bytes(pid: int) -> int | None:
    try:
        with open(f"/proc/{pid}/statm", "r", encoding="ascii") as statm:
            parts = statm.read().split()
        if len(parts) >= 2:
            return int(parts[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError):
        return None
    return None


def _read_posix_peak_rss_bytes(pid: int | str, *, require_hwm: bool = False) -> int | None:
    """Read max(VmRSS, VmHWM) from /proc/<pid>/status (per-mm_struct Linux peak, not inherited across exec)."""
    vm_hwm: int | None = None
    vm_rss: int | None = None
    try:
        with open(f"/proc/{pid}/status", "r", encoding="ascii", errors="ignore") as status_file:
            for line in status_file:
                if line.startswith("VmHWM:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        vm_hwm = int(parts[1]) * 1024
                elif line.startswith("VmRSS:"):
                    parts = line.split()
                    if len(parts) >= 2:
                        vm_rss = int(parts[1]) * 1024
    except (OSError, ValueError):
        vm_hwm = None
        vm_rss = None
    if require_hwm:
        if vm_hwm is None or vm_hwm <= 0:
            return None
        return max(vm_hwm, vm_rss) if vm_rss is not None else vm_hwm
    if vm_hwm is not None and vm_rss is not None:
        return max(vm_hwm, vm_rss)
    if vm_hwm is not None:
        return vm_hwm
    if vm_rss is not None:
        return vm_rss
    if isinstance(pid, int):
        return _read_posix_rss_bytes(pid)
    return None


_STDLIB_CLOSE_FDS = _mp_util.close_fds
if sys.platform == "win32":
    import multiprocessing.popen_spawn_win32 as _mp_popen_win32

    _STDLIB_WIN_CLOSE_HANDLES = getattr(_mp_popen_win32, "_close_handles", None)
else:
    _mp_popen_win32 = None
    _STDLIB_WIN_CLOSE_HANDLES = None

_MAX_FAILED_PROCESS_CLOSE_RECORDS = 64


@dataclass(frozen=True, slots=True)
class _ExceptionSnapshot:
    """Immutable, frame-free diagnostic summary of an exception chain."""

    exc_type: type[BaseException]
    message: str
    errno: int | None = None
    strerror: str | None = None
    filename: str | None = None
    filename2: str | None = None
    winerror: int | None = None
    cause: "_ExceptionSnapshot | None" = None
    context: "_ExceptionSnapshot | None" = None
    suppress_context: bool = False


@dataclass(frozen=True, slots=True)
class _CloseFailureRecord:
    """Immutable, frame-free record of a failed process.close() attempt."""

    error: _ExceptionSnapshot
    pid: int | None = None
    failed_fd_count: int = 0
    closed_fd_count: int = 0
    recorded_at: float = 0.0


_FALLBACK_CLOSE_FAILURE_RECORD = _CloseFailureRecord(
    error=_ExceptionSnapshot(
        exc_type=RuntimeError,
        message="<process close failed: diagnostic snapshot unavailable>",
    ),
)


def _safe_type_name(exc_type: type[BaseException]) -> str:
    try:
        name = getattr(exc_type, "__name__", None)
        if isinstance(name, str) and name:
            return name if type(name) is str else str.__str__(name)
    except Exception:
        pass
    return "BaseException"


def _safe_getattr(obj, name: str, default=None):
    try:
        return getattr(obj, name, default)
    except Exception:
        return default


def _safe_text(value, *, fallback: str | None = None, allow_path: bool = False) -> str | None:
    try:
        text = os.fsdecode(value) if (allow_path and isinstance(value, (bytes, os.PathLike))) else str(value)
        if isinstance(text, str):
            return text if type(text) is str else str.__str__(text)
    except Exception:
        pass
    try:
        text = repr(value)
        if isinstance(text, str):
            return text if type(text) is str else str.__str__(text)
    except Exception:
        pass
    return fallback


def _minimal_exception_snapshot(err: BaseException) -> _ExceptionSnapshot:
    try:
        exc_type = type(err)
        return _ExceptionSnapshot(exc_type=exc_type, message=f"<{_safe_type_name(exc_type)}: unformattable>")
    except Exception:
        return _FALLBACK_CLOSE_FAILURE_RECORD.error


def _snapshot_exception(
    err: BaseException,
    *,
    max_depth: int = 8,
    _seen: set[int] | None = None,
) -> _ExceptionSnapshot:
    exc_type = type(err)
    fallback_msg = f"<{_safe_type_name(exc_type)}: unformattable>"
    seen = set() if _seen is None else _seen
    raw_message = _safe_text(err, fallback=fallback_msg)
    message = fallback_msg if raw_message is None else raw_message
    errno_val = None
    strerror_val = None
    filename_val = None
    filename2_val = None
    winerror_val = None
    if isinstance(err, OSError):
        raw_errno = _safe_getattr(err, "errno", None)
        if isinstance(raw_errno, int) and not isinstance(raw_errno, bool):
            errno_val = int.__int__(raw_errno) if type(raw_errno) is not int else raw_errno
        raw_strerror = _safe_getattr(err, "strerror", None)
        if raw_strerror is not None:
            strerror_val = _safe_text(raw_strerror, fallback=None)
        raw_filename = _safe_getattr(err, "filename", None)
        if raw_filename is not None:
            filename_val = _safe_text(raw_filename, fallback=None, allow_path=True)
        raw_filename2 = _safe_getattr(err, "filename2", None)
        if raw_filename2 is not None:
            filename2_val = _safe_text(raw_filename2, fallback=None, allow_path=True)
        raw_winerror = _safe_getattr(err, "winerror", None)
        if isinstance(raw_winerror, int) and not isinstance(raw_winerror, bool):
            winerror_val = int.__int__(raw_winerror) if type(raw_winerror) is not int else raw_winerror
    cause_snap = None
    context_snap = None
    if max_depth > 0:
        next_seen = seen | {id(err)}
        try:
            cause = BaseException.__cause__.__get__(err)
        except Exception:
            cause = None
        if isinstance(cause, BaseException) and id(cause) not in next_seen:
            try:
                cause_snap = _snapshot_exception(cause, max_depth=max_depth - 1, _seen=next_seen)
            except Exception:
                cause_snap = _minimal_exception_snapshot(cause)
        try:
            context = BaseException.__context__.__get__(err)
        except Exception:
            context = None
        if isinstance(context, BaseException) and id(context) not in next_seen:
            try:
                context_snap = _snapshot_exception(context, max_depth=max_depth - 1, _seen=next_seen)
            except Exception:
                context_snap = _minimal_exception_snapshot(context)
    try:
        suppress_context = bool(BaseException.__suppress_context__.__get__(err))
    except Exception:
        suppress_context = False
    return _ExceptionSnapshot(
        exc_type=exc_type,
        message=message,
        errno=errno_val,
        strerror=strerror_val,
        filename=filename_val,
        filename2=filename2_val,
        winerror=winerror_val,
        cause=cause_snap,
        context=context_snap,
        suppress_context=suppress_context,
    )


def _build_close_failure_record(
    err: BaseException,
    pid,
    fd_stats: dict[str, int],
) -> _CloseFailureRecord:
    try:
        error_snap = _snapshot_exception(err)
    except Exception:
        error_snap = _minimal_exception_snapshot(err)
    try:
        recorded_at = time.monotonic()
    except Exception:
        recorded_at = 0.0
    try:
        safe_pid = pid if (isinstance(pid, int) and not isinstance(pid, bool)) else None
        if safe_pid is not None and type(safe_pid) is not int:
            safe_pid = int.__int__(safe_pid)
        return _CloseFailureRecord(
            error=error_snap,
            pid=safe_pid,
            failed_fd_count=fd_stats.get("failed", 0),
            closed_fd_count=fd_stats.get("closed", 0),
            recorded_at=recorded_at,
        )
    except Exception:
        return _FALLBACK_CLOSE_FAILURE_RECORD


def _materialize_exception(snap: _ExceptionSnapshot) -> BaseException:
    exc_type = snap.exc_type
    try:
        if issubclass(exc_type, OSError) and (snap.errno is not None or snap.strerror is not None):
            if snap.filename2 is not None:
                exc = exc_type(snap.errno, snap.strerror, snap.filename, snap.winerror, snap.filename2)
            elif snap.winerror is not None:
                exc = exc_type(snap.errno, snap.strerror, snap.filename, snap.winerror)
            elif snap.filename is not None:
                exc = exc_type(snap.errno, snap.strerror, snap.filename)
            else:
                exc = exc_type(snap.errno, snap.strerror)
        elif snap.message == "":
            exc = exc_type()
        else:
            exc = exc_type(snap.message)
        if not isinstance(exc, BaseException):
            raise TypeError("materialized object is not a BaseException")
    except Exception:
        exc = RuntimeError(f"{_safe_type_name(exc_type)}: {snap.message}")
    origin = snap.cause if snap.cause is not None else (None if snap.suppress_context else snap.context)
    if origin is not None:
        origin_exc = _materialize_exception(origin)
        try:
            BaseException.__cause__.__set__(exc, origin_exc)
        except Exception:
            exc = RuntimeError(f"{_safe_type_name(exc_type)}: {snap.message}")
            BaseException.__cause__.__set__(exc, origin_exc)
    return exc


def _raise_from_failure_record(record: _CloseFailureRecord) -> None:
    fresh = _materialize_exception(record.error)
    try:
        cause = BaseException.__cause__.__get__(fresh)
    except Exception:
        cause = None
    if cause is not None:
        raise fresh from cause
    raise fresh from None


def _is_wrappable_close_callback(callback) -> bool:
    if callback is None:
        return False
    if callback is _STDLIB_CLOSE_FDS or callback is getattr(_mp_util, "close_fds", None):
        return True
    if sys.platform == "win32":
        live_win_cb = getattr(_mp_popen_win32, "_close_handles", None) if _mp_popen_win32 is not None else None
        if callback is _STDLIB_WIN_CLOSE_HANDLES or (live_win_cb is not None and callback is live_win_cb):
            return True
    return False


def _close_process_resilient(process, fd_stats: dict[str, int] | None = None) -> None:
    """Close process while isolating per-FD/per-handle failures inside stdlib Popen finalizers.

    Ensures each owned descriptor is attempted strictly once (never re-closing a failed FD)
    so remaining still-owned FDs are released even when an earlier close raises OSError,
    while still propagating the first genuine error so process._closed stays False.
    """
    popen = getattr(process, "_popen", None)
    finalizer = getattr(popen, "finalizer", None)
    orig_cb = None
    wrapped_cb = None
    if (
        finalizer is not None
        and callable(getattr(finalizer, "still_active", None))
        and finalizer.still_active()
        and not getattr(finalizer, "_kwargs", None)
        and _is_wrappable_close_callback(getattr(finalizer, "_callback", None))
    ):
        orig_cb = finalizer._callback

        def _resilient_close(*resources):
            first_error: BaseException | None = None
            for res in resources:
                try:
                    orig_cb(res)
                except BaseException as exc:
                    if fd_stats is not None:
                        fd_stats["failed"] += 1
                    if first_error is None:
                        first_error = exc
                else:
                    if fd_stats is not None:
                        fd_stats["closed"] += 1
            if first_error is not None:
                raise first_error

        wrapped_cb = _resilient_close
        finalizer._callback = wrapped_cb
    try:
        process.close()
    finally:
        if wrapped_cb is not None and getattr(finalizer, "_callback", None) is wrapped_cb:
            finalizer._callback = orig_cb


_DEFERRED_CLOSE_ERROR_TLS = threading.local()


def _consume_deferred_close_error(process, error: BaseException) -> bool:
    if getattr(_DEFERRED_CLOSE_ERROR_TLS, "marker", None) == (id(process), id(error)):
        _DEFERRED_CLOSE_ERROR_TLS.marker = None
        return True
    return False


def _attach_close_error_context(interrupt: BaseException, close_err: BaseException) -> None:
    if interrupt is close_err or getattr(interrupt, "__context__", None) is close_err:
        return
    cur: BaseException | None = close_err
    seen: set[int] = set()
    while cur is not None and id(cur) not in seen:
        if cur is interrupt:
            return
        seen.add(id(cur))
        try:
            cur = BaseException.__context__.__get__(cur)
        except Exception:
            break
    try:
        BaseException.__context__.__set__(interrupt, close_err)
    except Exception:
        pass


class _ProcessCloseGuard:
    """Non-blocking operation-refcount gate coordinating process.close() with concurrent watchdog ops.

    Close-failure propagation contract (R8):
    - Standard `Exception`s (including `MemoryError` and hostile formatter/property errors) inside
      diagnostic snapshot or registry bookkeeping are absorbed so the original close error object
      propagates unchanged (identity preserved).
    - Non-`Exception` `BaseException`s (e.g. `KeyboardInterrupt`, `SystemExit`) inside bookkeeping
      are never swallowed; they propagate with the exact original close error attached as
      `__context__`, while the guard's terminal failed state is already published in place in its
      preallocated `_TERMINAL_CLOSE_GUARD_SLOTS` slot so subsequent `release_worker()` lookups
      always discover the failure without re-calling `process.close()` or pinning the process.
    """

    __slots__ = (
        "_process",
        "_proc_id",
        "_process_weakref",
        "_failed_pid",
        "_lock",
        "_active_ops",
        "_close_requested",
        "_closing",
        "_closed",
        "_close_failure",
        "__weakref__",
    )

    def __init__(self, process):
        self._process = process
        self._proc_id = id(process)
        self._process_weakref: weakref.ref | None = None
        self._failed_pid: int | None = None
        self._lock = threading.Lock()
        self._active_ops = 0
        self._close_requested = False
        self._closing = False
        self._closed = False
        self._close_failure: _CloseFailureRecord | None = None

    @property
    def close_failure(self) -> _CloseFailureRecord | None:
        with self._lock:
            return self._close_failure

    def try_enter(self) -> bool:
        with self._lock:
            if self._close_requested or self._closing or self._closed or self._close_failure is not None:
                return False
            self._active_ops += 1
            return True

    def exit(self) -> None:
        should_close = False
        with self._lock:
            self._active_ops -= 1
            if (
                self._close_requested
                and not self._closed
                and not self._closing
                and self._close_failure is None
                and self._active_ops == 0
            ):
                self._closing = True
                should_close = True
        if should_close:
            try:
                self._close_process()
            except BaseException as err:
                _DEFERRED_CLOSE_ERROR_TLS.marker = (self._proc_id, id(err))
                raise

    def request_close(self) -> None:
        should_close = False
        failure_record: _CloseFailureRecord | None = None
        with self._lock:
            self._close_requested = True
            if self._close_failure is not None:
                failure_record = self._close_failure
            elif not self._closed and not self._closing and self._active_ops == 0:
                self._closing = True
                should_close = True
        if failure_record is not None:
            _raise_from_failure_record(failure_record)
        if should_close:
            self._close_process()

    def _close_process(self) -> None:
        process = self._process
        fd_stats = {"failed": 0, "closed": 0}
        pid = None
        try:
            if process is not None and not (
                getattr(process, "_closed", False) or getattr(process, "closed", False)
            ):
                try:
                    pid = process.pid
                except ValueError:
                    if getattr(process, "_closed", False) or getattr(process, "closed", False):
                        pid = None
                    else:
                        raise
                if pid is not None:
                    try:
                        _close_process_resilient(process, fd_stats=fd_stats)
                    except ValueError:
                        if not (getattr(process, "_closed", False) or getattr(process, "closed", False)):
                            raise
        except BaseException as err:
            safe_pid = pid if (isinstance(pid, int) and not isinstance(pid, bool)) else None
            if safe_pid is not None and type(safe_pid) is not int:
                try:
                    safe_pid = int.__int__(safe_pid)
                except Exception:
                    safe_pid = None
            # Publish terminal failed state in place on preallocated slots BEFORE diagnostic or
            # registry allocations so no MemoryError or BaseException can lose terminal state.
            with self._lock:
                self._closing = False
                self._closed = False
                self._close_failure = _FALLBACK_CLOSE_FAILURE_RECORD
                self._failed_pid = safe_pid
            record = _FALLBACK_CLOSE_FAILURE_RECORD
            try:
                built = _build_close_failure_record(err, safe_pid, fd_stats)
                if isinstance(built, _CloseFailureRecord):
                    record = built
            except Exception:
                pass
            except BaseException as snap_err:
                _attach_close_error_context(snap_err, err)
                raise
            finally:
                if record is not _FALLBACK_CLOSE_FAILURE_RECORD:
                    with self._lock:
                        self._close_failure = record
                try:
                    _transition_guard_to_failed(self, process, record)
                except BaseException as bookkeeping_err:
                    _attach_close_error_context(bookkeeping_err, err)
                    raise
            raise
        else:
            with self._lock:
                self._closing = False
                self._closed = True
                self._close_failure = None
            _unregister_active_guard(self)


_PROCESS_CLOSE_GUARDS_LOCK = threading.RLock()
_PROCESS_CLOSE_GUARDS: dict[int, _ProcessCloseGuard] = {}
_FAILED_PROCESS_CLOSE_GUARDS: dict[int, tuple[weakref.ref, _ProcessCloseGuard]] = {}
_FAILED_PROCESS_CLOSE_GUARDS_FALLBACK: collections.OrderedDict[int, tuple[object, _ProcessCloseGuard]] = (
    collections.OrderedDict()
)
# Preallocated per-guard lookup slot inserted at registration time (holding zero strong reference to
# `process` once `guard._process` is cleared). Removed when close succeeds or when weak/fallback
# failed-registry recording succeeds; retained (bounded to 64 terminal entries) if recording fails.
_TERMINAL_CLOSE_GUARD_SLOTS: collections.OrderedDict[int, _ProcessCloseGuard] = collections.OrderedDict()
_FAILED_PROCESS_CLOSES: collections.deque[_CloseFailureRecord] = collections.deque(
    maxlen=_MAX_FAILED_PROCESS_CLOSE_RECORDS
)
_FAILED_PROCESS_CLOSE_TOTAL = 0


def _prune_terminal_close_guard_slots(keep_guard: _ProcessCloseGuard | None = None) -> None:
    terminal_count = 0
    for slot_guard in _TERMINAL_CLOSE_GUARD_SLOTS.values():
        if slot_guard._close_failure is not None:
            terminal_count += 1
    while terminal_count > _MAX_FAILED_PROCESS_CLOSE_RECORDS:
        victim_id = None
        for cand_id, cand_guard in _TERMINAL_CLOSE_GUARD_SLOTS.items():
            if cand_guard is not keep_guard and cand_guard._close_failure is not None:
                victim_id = cand_id
                break
        if victim_id is None:
            break
        _TERMINAL_CLOSE_GUARD_SLOTS.pop(victim_id, None)
        terminal_count -= 1


def _unregister_active_guard(guard: _ProcessCloseGuard) -> None:
    with _PROCESS_CLOSE_GUARDS_LOCK:
        proc_id = guard._proc_id
        if _PROCESS_CLOSE_GUARDS.get(proc_id) is guard:
            _PROCESS_CLOSE_GUARDS.pop(proc_id, None)
        if _TERMINAL_CLOSE_GUARD_SLOTS.get(proc_id) is guard:
            _TERMINAL_CLOSE_GUARD_SLOTS.pop(proc_id, None)
        guard._process = None
        guard._process_weakref = None


def _transition_guard_to_failed(
    guard: _ProcessCloseGuard,
    process,
    record: _CloseFailureRecord,
) -> None:
    global _FAILED_PROCESS_CLOSE_TOTAL
    with _PROCESS_CLOSE_GUARDS_LOCK:
        proc_id = guard._proc_id
        # Step 1 (allocation-free): Detach active registry entry and release strong process ref.
        # `guard` is already marked failed in-place and pre-indexed in `_TERMINAL_CLOSE_GUARD_SLOTS`
        # without any strong reference to `process`, so terminal state is immediately discoverable.
        if _PROCESS_CLOSE_GUARDS.get(proc_id) is guard:
            _PROCESS_CLOSE_GUARDS.pop(proc_id, None)
        guard._process = None
        try:
            if _TERMINAL_CLOSE_GUARD_SLOTS.get(proc_id) is guard:
                _TERMINAL_CLOSE_GUARD_SLOTS.move_to_end(proc_id)
            _prune_terminal_close_guard_slots(keep_guard=guard)
        except Exception:
            pass
        try:
            _FAILED_PROCESS_CLOSES.append(record)
            _FAILED_PROCESS_CLOSE_TOTAL += 1
        except Exception:
            pass
        if process is not None:
            try:
                def _evict(
                    _ref,
                    _lock=_PROCESS_CLOSE_GUARDS_LOCK,
                    _table=_FAILED_PROCESS_CLOSE_GUARDS,
                    _slots=_TERMINAL_CLOSE_GUARD_SLOTS,
                    _pid=proc_id,
                    _guard=guard,
                ):
                    with _lock:
                        entry = _table.get(_pid)
                        if entry is not None and entry[1] is _guard:
                            _table.pop(_pid, None)
                        if _slots.get(_pid) is _guard:
                            _slots.pop(_pid, None)

                wref = weakref.ref(process, _evict)
            except TypeError:
                # Strong fallback is strictly reserved for objects that genuinely do not support
                # weakrefs (TypeError), bounded to _MAX_FAILED_PROCESS_CLOSE_RECORDS (64).
                try:
                    _FAILED_PROCESS_CLOSE_GUARDS.pop(proc_id, None)
                    while (
                        len(_FAILED_PROCESS_CLOSE_GUARDS_FALLBACK) >= _MAX_FAILED_PROCESS_CLOSE_RECORDS
                        and proc_id not in _FAILED_PROCESS_CLOSE_GUARDS_FALLBACK
                    ):
                        _FAILED_PROCESS_CLOSE_GUARDS_FALLBACK.popitem(last=False)
                    _FAILED_PROCESS_CLOSE_GUARDS_FALLBACK[proc_id] = (process, guard)
                    _FAILED_PROCESS_CLOSE_GUARDS_FALLBACK.move_to_end(proc_id)
                    if _TERMINAL_CLOSE_GUARD_SLOTS.get(proc_id) is guard:
                        _TERMINAL_CLOSE_GUARD_SLOTS.pop(proc_id, None)
                except Exception:
                    pass
            except Exception:
                # Never strongly retain a weakref-capable process on allocation/runtime failure;
                # retain preallocated unpinned slot in `_TERMINAL_CLOSE_GUARD_SLOTS`.
                pass
            else:
                guard._process_weakref = wref
                try:
                    _FAILED_PROCESS_CLOSE_GUARDS[proc_id] = (wref, guard)
                    _FAILED_PROCESS_CLOSE_GUARDS_FALLBACK.pop(proc_id, None)
                    if _TERMINAL_CLOSE_GUARD_SLOTS.get(proc_id) is guard:
                        _TERMINAL_CLOSE_GUARD_SLOTS.pop(proc_id, None)
                except Exception:
                    pass


def _register_process_close_guard(process) -> _ProcessCloseGuard:
    guard = _ProcessCloseGuard(process)
    proc_id = id(process)
    with _PROCESS_CLOSE_GUARDS_LOCK:
        _PROCESS_CLOSE_GUARDS[proc_id] = guard
        _TERMINAL_CLOSE_GUARD_SLOTS[proc_id] = guard
        _TERMINAL_CLOSE_GUARD_SLOTS.move_to_end(proc_id)
        _prune_terminal_close_guard_slots(keep_guard=guard)
        _FAILED_PROCESS_CLOSE_GUARDS.pop(proc_id, None)
        _FAILED_PROCESS_CLOSE_GUARDS_FALLBACK.pop(proc_id, None)
    return guard


def _get_process_close_guard(process) -> _ProcessCloseGuard | None:
    if process is None:
        return None
    proc_id = id(process)
    with _PROCESS_CLOSE_GUARDS_LOCK:
        active = _PROCESS_CLOSE_GUARDS.get(proc_id)
        if active is not None and active._process is process:
            return active
        failed_entry = _FAILED_PROCESS_CLOSE_GUARDS.get(proc_id)
        if failed_entry is not None:
            ref, guard = failed_entry
            target = ref()
            if target is process:
                return guard
            if target is None:
                _FAILED_PROCESS_CLOSE_GUARDS.pop(proc_id, None)
        fallback_entry = _FAILED_PROCESS_CLOSE_GUARDS_FALLBACK.get(proc_id)
        if fallback_entry is not None and fallback_entry[0] is process:
            return fallback_entry[1]
        slot_guard = _TERMINAL_CLOSE_GUARD_SLOTS.get(proc_id)
        if slot_guard is not None and slot_guard._close_failure is not None:
            wref = slot_guard._process_weakref
            if wref is not None:
                target = wref()
                if target is process:
                    return slot_guard
                if target is None:
                    _TERMINAL_CLOSE_GUARD_SLOTS.pop(proc_id, None)
                return None
            if slot_guard._failed_pid is not None:
                try:
                    live_pid = process.pid
                    if (
                        isinstance(live_pid, int)
                        and not isinstance(live_pid, bool)
                        and int.__int__(live_pid) != slot_guard._failed_pid
                    ):
                        return None
                except Exception:
                    pass
            return slot_guard
        return None


def _safe_process_pid(process):
    guard = _get_process_close_guard(process)
    if guard is not None:
        if not guard.try_enter():
            return None
        try:
            return process.pid
        except (OSError, ValueError, AttributeError):
            return None
        finally:
            guard.exit()
    try:
        return process.pid
    except (OSError, ValueError, AttributeError):
        return None


def _safe_process_is_alive(process) -> bool:
    guard = _get_process_close_guard(process)
    if guard is not None:
        if not guard.try_enter():
            return False
        try:
            return bool(process.is_alive())
        except (OSError, ValueError, AttributeError):
            return False
        finally:
            guard.exit()
    try:
        return bool(process.is_alive())
    except (OSError, ValueError, AttributeError):
        return False


def _start_posix_rss_watchdog(
    process,
    memory_limit_bytes: int,
    stop_event: threading.Event,
    oom_killed: threading.Event,
    telemetry_failed: threading.Event | None = None,
    abort_event: threading.Event | None = None,
):
    if sys.platform == "win32" or not memory_limit_bytes:
        return None
    require_linux_telemetry = sys.platform.startswith("linux")
    abort_signal = abort_event if abort_event is not None else threading.Event()
    initial_done = threading.Event()
    initial_ok = False

    def _retry_zero_rss(pid: int, rss: int, *, stop_on_stop_event: bool):
        for delay in _RSS_ZERO_RETRY_DELAYS_SECONDS:
            if abort_signal.wait(delay):
                return None, True
            if stop_on_stop_event and stop_event.is_set():
                return None, True
            if not _safe_process_is_alive(process):
                return None, True
            rss = _read_posix_peak_rss_bytes(pid)
            if abort_signal.is_set() or (stop_on_stop_event and stop_event.is_set()):
                return None, True
            if rss is None or rss > 0:
                break
        return rss, False

    def _watch():
        nonlocal initial_ok
        try:
            # Step 1 (SEC-B1): Verify initial RSS telemetry BEFORE releasing worker via READY.
            if abort_signal.is_set() or stop_event.is_set():
                return
            pid = _safe_process_pid(process)
            if not pid or not _safe_process_is_alive(process):
                return
            rss = _read_posix_peak_rss_bytes(pid)
            if abort_signal.is_set() or stop_event.is_set():
                return
            if require_linux_telemetry and rss == 0:
                rss, done = _retry_zero_rss(pid, rss, stop_on_stop_event=True)
                if done:
                    return
            if require_linux_telemetry and (rss is None or rss <= 0):
                if abort_signal.is_set() or stop_event.is_set():
                    return
                if telemetry_failed is not None:
                    telemetry_failed.set()
                kill_worker(process)
                return
            if rss is not None and rss > memory_limit_bytes:
                if abort_signal.is_set() or stop_event.is_set():
                    return
                oom_killed.set()
                kill_worker(process)
                return
            initial_ok = True
            initial_done.set()

            # Step 2: Mid-run polling loop. On Linux, finish classifying any in-flight sample even if
            # stop_event is set during shutdown (abort immediately only on abort_signal).
            # Non-Linux POSIX preserves R2 shutdown behavior (exit promptly once stop_event is set).
            while not stop_event.wait(RSS_POLL_INTERVAL_SECONDS):
                if abort_signal.is_set() or (not require_linux_telemetry and stop_event.is_set()):
                    return
                pid = _safe_process_pid(process)
                if not pid or not _safe_process_is_alive(process):
                    return
                rss = _read_posix_peak_rss_bytes(pid)
                if abort_signal.is_set() or (not require_linux_telemetry and stop_event.is_set()):
                    return
                if require_linux_telemetry and rss == 0:
                    rss, done = _retry_zero_rss(pid, rss, stop_on_stop_event=False)
                    if done:
                        return
                if rss is None or (require_linux_telemetry and rss <= 0):
                    if require_linux_telemetry:
                        if abort_signal.is_set() or not _safe_process_is_alive(process):
                            return
                        if telemetry_failed is not None:
                            telemetry_failed.set()
                        kill_worker(process)
                        return
                    if stop_event.is_set():
                        return
                    continue
                if rss > memory_limit_bytes:
                    if abort_signal.is_set() or (not require_linux_telemetry and stop_event.is_set()):
                        return
                    oom_killed.set()
                    kill_worker(process)
                    return
                if stop_event.is_set():
                    return
        except Exception as exc:
            if _consume_deferred_close_error(process, exc):
                raise
            if require_linux_telemetry and not abort_signal.is_set():
                if telemetry_failed is not None:
                    telemetry_failed.set()
                try:
                    kill_worker(process)
                except Exception as kill_exc:
                    if _consume_deferred_close_error(process, kill_exc):
                        raise
        finally:
            _DEFERRED_CLOSE_ERROR_TLS.marker = None
            initial_done.set()

    thread = threading.Thread(target=_watch, daemon=True)
    thread.start()
    ready_before_deadline = initial_done.wait(timeout=RSS_WATCHDOG_JOIN_TIMEOUT_SECONDS)
    if not ready_before_deadline or not initial_ok:
        stop_event.set()
        abort_signal.set()
        if not ready_before_deadline:
            kill_worker(process)
            thread.join(timeout=0.05)
        else:
            thread.join(timeout=RSS_WATCHDOG_JOIN_TIMEOUT_SECONDS)
        raise RuntimeError("Failed to initialize POSIX RSS watchdog telemetry")
    return thread


def worker_main(
    connection,
    job_path,
    timeout,
    ready_conn=None,
    as_limit_bytes=None,
    memory_limit_bytes=None,
):
    faulthandler.dump_traceback_later(timeout + WATCHDOG_GRACE_SECONDS, exit=True)
    try:
        # Startup handshake (N-B3): chờ parent gắn OS Job Object / khởi chạy RSS watchdog xong trước khi mở job/PDF.
        if ready_conn is not None:
            try:
                ready = multiprocessing.connection.wait([ready_conn], READY_HANDSHAKE_TIMEOUT_SECONDS)
                if not ready:
                    os._exit(2)
                ready_conn.recv_bytes(16)
            except Exception:
                os._exit(2)
            finally:
                try:
                    ready_conn.close()
                except OSError:
                    pass

        if sys.platform != "win32" and as_limit_bytes:
            try:
                import resource
                soft, hard = resource.getrlimit(resource.RLIMIT_AS)
                limit = int(as_limit_bytes)
                if limit <= 0:
                    raise ValueError("as_limit_bytes must be positive")
                if hard != resource.RLIM_INFINITY:
                    limit = min(limit, hard)
                resource.setrlimit(resource.RLIMIT_AS, (limit, hard))
            except (OSError, ValueError, ImportError):
                # SEC-B1: Fail closed — never open job/PDF if required OS AS limit setup fails.
                traceback.print_exc()
                try:
                    connection.send(("failed", None))
                except OSError:
                    pass
                return

        if sys.platform.startswith("linux") and memory_limit_bytes:
            try:
                import resource
                soft, hard = resource.getrlimit(resource.RLIMIT_DATA)
                limit = int(memory_limit_bytes)
                if limit <= 0:
                    raise ValueError("memory_limit_bytes must be positive")
                if hard != resource.RLIM_INFINITY:
                    limit = min(limit, hard)
                resource.setrlimit(resource.RLIMIT_DATA, (limit, hard))
            except (OSError, ValueError, ImportError, AttributeError):
                # SEC-B1: Fail closed — never open job/PDF if required Linux data-segment limit setup fails.
                traceback.print_exc()
                try:
                    connection.send(("failed", None))
                except OSError:
                    pass
                return

        job = args = output = None
        oom_fallback = False
        oom_side = None
        result = ("failed", None)
        try:
            with open(job_path, "rb") as job_file:
                job, args = pickle.load(job_file)
            output = job(*args)
            job = None
            args = None
            if sys.platform.startswith("linux") and memory_limit_bytes:
                peak_rss = _read_posix_peak_rss_bytes("self", require_hwm=True)
                if peak_rss is None or peak_rss <= 0:
                    # SEC-B1: Fail closed — never return ("ok", output) without verified Linux VmHWM telemetry.
                    output = None
                    result = ("failed", None)
                elif peak_rss > memory_limit_bytes:
                    output = None
                    result = ("invalid", PDFResourceLimitError("Tệp PDF vượt quá giới hạn bộ nhớ xử lý"))
                else:
                    result = ("ok", output)
                    output = None
            else:
                result = ("ok", output)
                output = None
        except MemoryError as error:
            oom_fallback = True
            oom_side = getattr(error, "side", None)
        except PDFExtractionTimeoutError:
            result = ("timeout", None)
        except PDFResourceLimitError as error:
            result = ("invalid", error)
        except Exception as error:
            if _has_memory_error(error):
                oom_fallback = True
                oom_side = getattr(error, "side", None)
            elif isinstance(error, ValueError):
                # Có thể là lỗi do input; parent quyết định dựa trên expected_errors.
                result = ("invalid", error)
            else:
                traceback.print_exc()
                result = ("failed", None)

        job = None
        args = None
        output = None
        if oom_fallback:
            gc.collect()
            wrapped = PDFResourceLimitError("Tệp PDF vượt quá giới hạn bộ nhớ xử lý")
            if oom_side is not None:
                wrapped.side = oom_side
            result = ("invalid", wrapped)

        send_oom = False
        send_oom_side = None
        try:
            connection.send(result)
        except MemoryError:
            send_oom = True
            send_oom_side = (
                getattr(result[1], "side", None)
                if isinstance(result, tuple) and len(result) == 2
                else None
            )
        if send_oom:
            result = None
            gc.collect()
            fallback = PDFResourceLimitError("Tệp PDF vượt quá giới hạn bộ nhớ xử lý")
            if send_oom_side is not None:
                fallback.side = send_oom_side
            connection.send(("invalid", fallback))
    finally:
        faulthandler.cancel_dump_traceback_later()


def remaining(deadline):
    return max(0.0, deadline - time.monotonic())


def copy_to_temp(file_stream, directory, index):
    path = os.path.join(directory, f"{index}.pdf")
    file_stream.seek(0)
    with open(path, "wb") as temp_file:
        shutil.copyfileobj(file_stream, temp_file, COPY_CHUNK_BYTES)
    return path


def kill_worker(process):
    # kill() có thể ném lỗi (vd. process vừa thoát, đã đóng hoặc _popen đã bị xóa);
    # join phía sau mới quyết định worker đã chết chưa.
    guard = _get_process_close_guard(process)
    if guard is not None:
        if not guard.try_enter():
            return
        try:
            process.kill()
        except (OSError, ValueError, AttributeError):
            pass
        finally:
            guard.exit()
        return
    try:
        process.kill()
    except (OSError, ValueError, AttributeError):
        pass


def kill_on_timeout(process, timed_out):
    # Gán cờ trước khi kill: phía chờ thấy worker chết sẽ biết đó là timeout, không phải crash.
    timed_out.set()
    kill_worker(process)


def wait_for_result(process, connection, deadline):
    # Chờ cả sentinel: worker chết trước khi nhận đầu pipe thì pipe không báo EOF
    # (trên Windows parent giữ bản sao đầu pipe phía con tới khi con nhận nó).
    ready = multiprocessing.connection.wait([connection, process.sentinel], remaining(deadline))
    # Kiểm cả đồng hồ: wait trả ngay khi có dữ liệu dù đã quá hạn, và Timer có thể chạy trễ.
    if not ready or time.monotonic() > deadline:
        return "timeout", None
    if connection in ready or connection.poll():
        # Pickle đến từ worker do chính ta tạo (cùng quyền), không phải từ client.
        result = pickle.loads(connection.recv_bytes(MAX_WORKER_RESULT_BYTES))
        if time.monotonic() > deadline:
            # Decode giữ GIL nên Timer có thể không kịp chạy: kết quả sau deadline vẫn là timeout.
            return "timeout", None
        return result
    return "failed", None


def _is_reparse_or_symlink(path: str) -> bool:
    """F-17: Refuse symlinks and Windows junctions/reparse points before any deletion."""
    try:
        st = os.lstat(path)
    except OSError:
        return True
    if stat.S_ISLNK(st.st_mode):
        return True
    attrs = getattr(st, "st_file_attributes", 0)
    if attrs & _FILE_ATTRIBUTE_REPARSE_POINT:
        return True
    return False


def _is_pid_alive(pid: int) -> bool:
    if not isinstance(pid, int) or pid <= 0:
        return False
    if pid == os.getpid():
        return True
    if sys.platform == "win32":
        _PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        _STILL_ACTIVE = 259
        handle = _kernel32.OpenProcess(_PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            err = ctypes.get_last_error()
            # Access denied (5) means process exists under another token; treat as alive!
            return err == 5
        try:
            exit_code = wintypes.DWORD(0)
            ok = _kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
            return bool(ok and exit_code.value == _STILL_ACTIVE)
        finally:
            _kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False


def _write_worker_marker(temp_dir: str) -> None:
    marker_path = os.path.join(temp_dir, WORKER_MARKER_FILENAME)
    payload = {
        "owner_pid": os.getpid(),
        "owner_start_time": _PROCESS_START_TIME,
        "created_at": time.time(),
        "nonce": secrets.token_hex(8),
    }
    with open(marker_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, separators=(",", ":"))


def _remove_worker_temp_dir_safe(temp_dir: str) -> bool:
    """F-17: Delete ONLY known worker files (refusing symlinks/reparse points) + rmdir with 3x retry."""
    if not temp_dir or not os.path.exists(temp_dir):
        return True
    if _is_reparse_or_symlink(temp_dir) or not os.path.isdir(temp_dir):
        return False
    try:
        entries = os.listdir(temp_dir)
    except OSError:
        return False
    for name in entries:
        if name not in _KNOWN_TEMP_FILES:
            return False
        entry_path = os.path.join(temp_dir, name)
        if _is_reparse_or_symlink(entry_path) or os.path.isdir(entry_path):
            return False
    for name in entries:
        entry_path = os.path.join(temp_dir, name)
        for attempt in range(3):
            try:
                os.unlink(entry_path)
                break
            except FileNotFoundError:
                break
            except OSError:
                if attempt < 2:
                    time.sleep(0.05)
                else:
                    return False
    for attempt in range(3):
        try:
            os.rmdir(temp_dir)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if attempt < 2:
                time.sleep(0.05)
    return False


def sweep_stale_worker_temp_dirs(base_dir: str | None = None) -> dict[str, int]:
    """F-17: Safe startup sweep of orphaned contractdiff-* dirs owned by dead processes."""
    root = base_dir or tempfile.gettempdir()
    stats = {"removed": 0, "skipped_foreign": 0, "skipped_symlink": 0, "skipped_live": 0}
    try:
        names = os.listdir(root)
    except OSError:
        return stats
    for name in names:
        if not name.startswith(WORKER_TEMP_PREFIX):
            continue
        full_path = os.path.join(root, name)
        if _is_reparse_or_symlink(full_path):
            stats["skipped_symlink"] += 1
            continue
        if not os.path.isdir(full_path):
            stats["skipped_foreign"] += 1
            continue
        marker_path = os.path.join(full_path, WORKER_MARKER_FILENAME)
        if not os.path.isfile(marker_path) or _is_reparse_or_symlink(marker_path):
            stats["skipped_foreign"] += 1
            continue
        try:
            with open(marker_path, "r", encoding="utf-8") as handle:
                marker = json.load(handle)
            owner_pid = marker.get("owner_pid")
            if not isinstance(owner_pid, int) or "nonce" not in marker:
                stats["skipped_foreign"] += 1
                continue
        except (OSError, ValueError, TypeError):
            stats["skipped_foreign"] += 1
            continue
        if _is_pid_alive(owner_pid):
            stats["skipped_live"] += 1
            continue
        if _remove_worker_temp_dir_safe(full_path):
            stats["removed"] += 1
        else:
            stats["skipped_foreign"] += 1
    return stats


def release_worker(process, connection, temp_dir, slots, job_handle=None):
    # Chỉ gọi khi worker đã chết (hoặc chưa từng chạy).
    try:
        try:
            if job_handle is not None:
                _close_windows_job(job_handle)
        finally:
            try:
                if temp_dir is not None:
                    # Windows khóa file tới khi worker thoát nên chỉ xóa sau join.
                    # Xóa trước tiên: file tạm chứa nội dung hợp đồng (F-17 3x retry safe cleanup).
                    if not _remove_worker_temp_dir_safe(temp_dir):
                        shutil.rmtree(temp_dir, ignore_errors=True)
            finally:
                try:
                    if connection is not None:
                        connection.close()
                finally:
                    if process is not None:
                        guard = _get_process_close_guard(process)
                        if guard is not None:
                            guard.request_close()
                        elif not (getattr(process, "_closed", False) or getattr(process, "closed", False)):
                            try:
                                if process.pid is not None:
                                    _close_process_resilient(process)
                            except ValueError:
                                if not (getattr(process, "_closed", False) or getattr(process, "closed", False)):
                                    raise
    finally:
        slots.release()


def reap_worker(process, connection, temp_dir, slots, job_handle=None):
    process.join()
    release_worker(process, connection, temp_dir, slots, job_handle=job_handle)


def stop_worker(process, connection, temp_dir, slots, job_handle=None):
    if (
        process is not None
        and not (getattr(process, "_closed", False) or getattr(process, "closed", False))
        and process.pid is not None
    ):
        kill_worker(process)
        process.join(JOIN_TIMEOUT_SECONDS)
        if process.exitcode is None:
            # Chưa thu hồi được: giữ slot, job handle và file tạm cho tới khi worker thật sự chết.
            threading.Thread(
                target=reap_worker,
                args=(process, connection, temp_dir, slots, job_handle),
                daemon=True,
            ).start()
            return
    release_worker(process, connection, temp_dir, slots, job_handle=job_handle)


def run_in_worker(
    job,
    *args,
    files=(),
    expected_errors=(),
    memory_limit_bytes=None,
    as_limit_bytes=None,
):
    """Chạy job(*đường dẫn của files, *args) trong process mới và trả kết quả.

    Một ngân sách COMPARISON_TIMEOUT_SECONDS cho cả lần gọi, tính từ lúc nhận slot.
    Layer A giới hạn bộ nhớ tầng OS (Windows Job Object / POSIX RLIMIT_AS + RSS watchdog)
    trước khi worker mở tệp đầu vào.
    Lỗi thuộc expected_errors (lỗi do input) được ném lại nguyên vẹn; lỗi khác là WorkerCrashedError.
    """
    slots = worker_slots
    process = connection = temp_dir = timer = job_handle = None
    ready_write = None
    rss_stop = threading.Event()
    rss_abort = threading.Event()
    rss_thread = None
    timed_out = threading.Event()
    oom_killed = threading.Event()
    telemetry_failed = threading.Event()
    effective_mem_limit = MAX_WORKER_MEMORY_BYTES if memory_limit_bytes is None else memory_limit_bytes
    effective_as_limit = MAX_WORKER_AS_BYTES if as_limit_bytes is None else as_limit_bytes
    if not slots.acquire(blocking=False):
        raise WorkerBusyError()
    try:
        deadline = time.monotonic() + COMPARISON_TIMEOUT_SECONDS
        try:
            if (effective_mem_limit is not None and effective_mem_limit < 0) or (
                effective_as_limit is not None and effective_as_limit < 0
            ):
                raise RuntimeError("Worker memory limits must be non-negative")
            temp_dir = tempfile.mkdtemp(prefix=WORKER_TEMP_PREFIX)
            _write_worker_marker(temp_dir)
            paths = [copy_to_temp(stream, temp_dir, index) for index, stream in enumerate(files)]
            # Job đi qua file, không qua args của Process hay Pipe: payload lớn trong args làm
            # start() chặn khi worker kẹt lúc khởi động (chưa có handle để kill); send qua Pipe
            # chặn mãi vì parent còn giữ bản sao đầu pipe phía con (xem wait_for_result).
            job_path = os.path.join(temp_dir, "job.pickle")
            with open(job_path, "wb") as job_file:
                pickle.dump((job, (*paths, *args)), job_file)
            if remaining(deadline) > 0:
                connection, child_connection = spawn_context.Pipe(duplex=False)
                ready_read, ready_write = spawn_context.Pipe(duplex=False)
                require_win_job = sys.platform == "win32" and bool(effective_mem_limit)
                if require_win_job:
                    job_handle = _create_windows_job(effective_mem_limit)
                    if job_handle is None:
                        # SEC-B1: Fail closed — never start worker without verified Windows Job Object cap.
                        child_connection.close()
                        ready_read.close()
                        raise RuntimeError("Failed to create or configure Windows Job Object memory cap")
                process = spawn_context.Process(
                    target=worker_main,
                    args=(
                        child_connection,
                        job_path,
                        COMPARISON_TIMEOUT_SECONDS,
                        ready_read,
                        effective_as_limit if sys.platform != "win32" else None,
                        effective_mem_limit if sys.platform != "win32" else None,
                    ),
                    daemon=True,
                )
                _register_process_close_guard(process)
                try:
                    process.start()
                finally:
                    # Nếu parent giữ đầu pipe phía con, recv_bytes đang đọc dở không thấy EOF
                    # khi worker bị kill giữa lúc gửi kết quả.
                    child_connection.close()
                    ready_read.close()
                if require_win_job:
                    assigned = process.pid is not None and _assign_windows_job(job_handle, process.pid)
                    if not assigned:
                        # SEC-B1: Fail closed — never send READY if Job Object attachment fails.
                        ready_write.close()
                        ready_write = None
                        raise RuntimeError("Failed to assign worker process to Windows Job Object")
                # N-B3 / SEC-B1: Start POSIX RSS watchdog BEFORE releasing worker via READY handshake.
                rss_thread = _start_posix_rss_watchdog(
                    process,
                    effective_mem_limit,
                    rss_stop,
                    oom_killed,
                    telemetry_failed,
                    abort_event=rss_abort,
                )
                try:
                    ready_write.send_bytes(b"1")
                except OSError:
                    # Worker có thể đã thoát sớm (vd. startup crash); wait_for_result sẽ báo failed.
                    pass
                finally:
                    ready_write.close()
                    ready_write = None
                started_timer = threading.Timer(remaining(deadline), kill_on_timeout, (process, timed_out))
                started_timer.start()
                # Chỉ gán sau khi start thành công: finally không join được thread chưa chạy.
                timer = started_timer
                status, value = wait_for_result(process, connection, deadline)
            else:
                # Hết ngân sách ngay khi chép file: không tạo worker nữa.
                status, value = "timeout", None
        except Exception as error:
            # EOFError khi worker chết, OSError khi kết quả vượt trần.
            status, value = "failed", error

        rss_stop.set()
        if rss_thread is not None:
            rss_thread.join(timeout=RSS_WATCHDOG_JOIN_TIMEOUT_SECONDS)
            if rss_thread.is_alive():
                rss_abort.set()
                if sys.platform.startswith("linux") and effective_mem_limit:
                    telemetry_failed.set()
                    kill_worker(process)

        if oom_killed.is_set():
            if status == "invalid" and isinstance(value, PDFResourceLimitError):
                oom_err = value
            else:
                oom_err = PDFResourceLimitError("Tệp PDF vượt quá giới hạn bộ nhớ xử lý")
            if isinstance(oom_err, expected_errors):
                raise oom_err
            raise WorkerCrashedError() from oom_err
        if status == "timeout" or timed_out.is_set():
            raise WorkerTimeoutError()
        if telemetry_failed.is_set():
            raise WorkerCrashedError("Linux worker RSS telemetry unavailable")
        if status == "invalid" and isinstance(value, expected_errors):
            raise value
        if status != "ok":
            raise WorkerCrashedError() from value
        return value
    finally:
        rss_stop.set()
        already_aborted = rss_abort.is_set()
        rss_abort.set()
        if rss_thread is not None and rss_thread.is_alive() and not already_aborted:
            rss_thread.join(timeout=RSS_WATCHDOG_JOIN_TIMEOUT_SECONDS)
        if ready_write is not None:
            try:
                ready_write.close()
            except OSError:
                pass
        if timer is not None:
            timer.cancel()
            # Đợi callback kill (nếu đang chạy) xong trước khi join và đóng handle của process.
            timer.join()
        stop_worker(process, connection, temp_dir, slots, job_handle=job_handle)
