"""Local Experimental scan OCR persistent owner thread, synchronized facade, flat scratch, and worker entry."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
import errno
import json
import math
import os
import secrets
import select
import signal
import stat
import subprocess
import sys
import threading
import time
from typing import Any

_THIS_FILE = os.path.abspath(__file__)
_REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(_THIS_FILE)))
if __name__ == "__main__" and _REPO_ROOT not in sys.path:
    sys.path.insert(0, _REPO_ROOT)

from app.core import config, worker as _worker_mod
from app.core.scan_ocr_config import (
    SCAN_INSTANCE_MAX_BYTES,
    SCAN_INSTANCE_MAX_INODES,
    SCAN_JOB_ENVELOPES,
    SCAN_STATUS_MAX_BYTES,
    FdSlot,
    HostPreflightResult,
    QualificationFdSlots,
    ScanJobEnvelope,
    ScanJobOutcome,
    ScanOCRArtifactTooLargeError,
    ScanOCRCancelledError,
    ScanOCRContainmentUnavailableError,
    ScanOCRDisabledError,
    ScanOCREngineUnavailableError,
    ScanOCRRenderFailedError,
    ScanOCRStorageQuotaError,
    StartupGrant,
    apply_temp_root_env,
    check_cpython_thread_start_qualified,
    check_linux_primitives,
    check_sigchld_disposition,
    disable_process_dumps,
    parse_strict_json_bytes,
    open_fd_into_slot,
    retire_fd_slot,
    revalidate_pinned_procfs,
    revalidate_pinned_root,
    scan_ocr_opt_in_requested,
    set_parent_death_sigkill,
    validate_probe_status_payload,
    validate_scan_result_payload,
    validate_status_payload,
    verify_local_host_contract,
)
from app.core.worker import (
    COMPARISON_TIMEOUT_SECONDS,
    MAX_WORKER_AS_BYTES,
    MAX_WORKER_MEMORY_BYTES,
    READY_HANDSHAKE_TIMEOUT_SECONDS,
    RSS_POLL_INTERVAL_SECONDS,
    PDFExtractionTimeoutError,
    PDFResourceLimitError,
    WorkerBusyError,
    WorkerCrashedError,
    WorkerTimeoutError,
    _RSS_ZERO_RETRY_DELAYS_SECONDS,
    _has_memory_error,
    _read_posix_peak_rss_bytes,
    _read_posix_rss_bytes,
    worker_slots,
)
from app.extractors.pdf_extractor import InvalidPDFError, PDFPageLimitError

try:
    import fcntl
    import resource
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None
    resource = None

STOP_VERIFY_TIMEOUT_SECONDS = 1.0
LATE_F13_PHYSICAL_WINDOW_SECONDS = 1.0
STARTUP_JOIN_BUDGET_SECONDS = 5.0
_WAIT_SLICE_SECONDS = 0.025
_RETRY_SLICE_SECONDS = 0.010
_UNRESOLVED_PARK_FALLBACK_SECONDS = 0.250
_MAX_KNOWN_MEMBERS = 512

_ROOT_LOCK_NAME = ".scan_ocr_root.lock"
_BOOT_ACK_FD, _READY_FD, _CLOSEFROM_FD = 3, 4, 5
_BOOT_ACK_BYTES, _READY_BYTE = b"BOOT\n", b"R"

EXIT_OK = 0
EXIT_JOB_ERROR = 10
EXIT_ARTIFACT_TOO_LARGE = 11
EXIT_STORAGE_QUOTA = 12
EXIT_F09_SETUP_FAULT = 90
EXIT_F13_NATIVE_REAP_FAULT = 91
EXIT_F09_TELEMETRY_FAULT = 92
EXIT_MEMORY_LIMIT = 93

# Compatibility alias retained for existing imports.
ScanRunResult = ScanJobOutcome

# Versioned fault-injection transition inventory (design v3.1: every site runs outside M and never in syscall-to-slot gap).
TRANSITION_INVENTORY_VERSION = 1
TRANSITION_INVENTORY: Mapping[str, tuple[str, str, tuple[str, ...], str]] = {
    # site_name: (area, slot_or_receipt, fault_classes, expected_reference)
    "startup_post_anchor_preconstruct": ("bootstrap", "anchor_key", ("MemoryError", "RuntimeError"), "A/A08: unpublished anchor dropped"),
    "startup_before_reserve": ("bootstrap", "generation_ticket", ("barrier", "MemoryError"), "A2/A05: revoke vs reserve race"),
    "startup_before_thread_start": ("bootstrap", "ticket.launch_invoked", ("MemoryError", "RuntimeError"), "A1/A06: certified pre-invocation no-launch"),
    "startup_after_thread_start_return": ("bootstrap", "ticket.start_returned", ("barrier", "MemoryError"), "A1/A06: start acknowledgment"),
    "startup_before_sigaction_check": ("startup", "gen.sigchld_qualified", ("RuntimeError",), "D: pre-qualification sigaction check"),
    "startup_before_proc_open": ("startup", "gen.fd_slots.proc_fd", ("OSError", "MemoryError"), "C/H1: clean preflight failure"),
    "startup_after_proc_open": ("startup", "gen.fd_slots.proc_fd", ("MemoryError",), "C/H1: proc_fd retired cleanly"),
    "startup_before_root_open": ("startup", "gen.fd_slots.root_fd", ("OSError", "MemoryError"), "C/H1: clean preflight failure"),
    "startup_after_root_open": ("startup", "gen.fd_slots.root_fd", ("MemoryError",), "C/H1: trav_a retired cleanly"),
    "startup_before_lock_open": ("startup", "gen.fd_slots.lock_fd", ("OSError", "MemoryError"), "C/H1: clean lock refusal"),
    "startup_after_lock_open": ("startup", "gen.fd_slots.lock_fd", ("MemoryError", "OSError"), "C/H1: lock_fd retired before flock"),
    "startup_after_flock": ("startup", "gen.flock_acquired", ("MemoryError", "barrier"), "C/H1: flock retired on failure"),
    "startup_before_open_commit": ("startup", "gen.phase=OPEN", ("barrier", "MemoryError"), "H: shutdown suppresses Open"),
    "job_before_sem_acquire": ("admission", "job.sem_acquire_attempted", ("MemoryError", "barrier"), "B: certified no-effect acquire"),
    "job_after_sem_acquire": ("admission", "job.sem_acquired", ("MemoryError", "barrier"), "B/R2.2: unwind releases known permit"),
    "job_before_mkdir": ("scratch", "job.mkdir_attempted", ("OSError", "MemoryError"), "C/R2.3: certified no-dir failure"),
    "job_after_mkdir": ("scratch", "job.dir_name", ("MemoryError", "OSError"), "C/R2.3: retains full charge on unverified dir"),
    "job_after_dir_open": ("scratch", "job.dir_fd_slot", ("MemoryError",), "C/G: dir_fd tracked and audited"),
    "job_before_file_create": ("scratch", "entry.create_attempted", ("OSError", "MemoryError"), "C/R1.4: prefix audit on ENOSPC"),
    "job_after_file_open": ("scratch", "entry.wfd_slot", ("MemoryError", "OSError"), "C/R2.7: wfd tracked before fstat"),
    "job_after_file_pin_open": ("scratch", "entry.rfd_slot", ("MemoryError", "OSError"), "C/R2.7: rfd tracked before fstat"),
    "job_after_manifest_write": ("scratch", "entry.write_attempted", ("OSError", "MemoryError"), "C/R1.4: partial write audited/quarantined"),
    "job_after_pipe_create": ("dispatch", "job.pipe_pair_slot", ("MemoryError",), "C: pipe FDs retired on unwind"),
    "job_after_dup_create": ("dispatch", "job.dup_slots", ("MemoryError",), "C: dup FDs retired on unwind"),
    "job_before_dispatch_decision": ("dispatch", "job.dispatch_declared", ("barrier", "MemoryError"), "D/E: pre-dispatch SIGCHLD & intent"),
    "job_after_spawn_store": ("dispatch", "job.pid", ("MemoryError", "SystemExit", "barrier"), "D/F/R1.1: rooted PID survives unwind"),
    "job_before_ready_decision": ("runtime", "job.ready_decided", ("barrier", "MemoryError", "SystemExit"), "E/A10: owner death before READY"),
    "job_after_ready_write": ("runtime", "job.ready_written", ("MemoryError", "SystemExit", "barrier"), "E/A10: PDEATHSIG after READY"),
    "job_before_stop_verify": ("stop", "job.stop_origin_ts", ("MemoryError",), "F: stop/census/reap entry"),
    "job_after_waitpid_store": ("stop", "job.waitpid_result", ("MemoryError",), "F/H2: consuming receipt stored first"),
    "job_before_artifact_decode": ("artifact", "job.outcome", ("MemoryError",), "I: single strict artifact boundary"),
    "job_before_scratch_cleanup": ("cleanup", "job.scratch_disposed", ("MemoryError",), "G: audit and pinned unlink/rmdir"),
    "job_before_sem_release": ("cleanup", "job.sem_release_attempted", ("MemoryError",), "B: retryable pre-call sem release"),
    "job_before_terminal_commit": ("commit", "job.done", ("barrier", "MemoryError"), "E/H: final intent & clock check"),
    "retire_before_root_close": ("shutdown", "gen.fd_slots.root_fd", ("MemoryError", "SystemExit", "barrier"), "H2/A10: retryable pre-close / mid-claimant"),
    "retire_before_proc_close": ("shutdown", "gen.fd_slots.proc_fd", ("MemoryError", "barrier"), "H2: proc close receipt"),
    "retire_before_lock_close": ("shutdown", "gen.fd_slots.lock_fd", ("MemoryError", "SystemExit", "barrier"), "H2/R2.4: flock held until closed"),
    "retire_after_closed_commit": ("shutdown", "ticket.expected_exit", ("RuntimeError", "MemoryError"), "A1/A07: post-Closed exception != owner_dead"),
    "accounting_before_snapshot": ("diagnostics", "accounting_snapshot", ("MemoryError",), "H3/A11: stale accounting on tuple alloc failure"),
}

_STDLIB_THREAD_START = threading.Thread.start
_REGISTRY_LOCK = threading.Lock()
_DEFAULT_MANAGER: ScanContainmentManager | None = None
_PROCESS_ANCHORS: dict[object, ScanContainmentManager] = {}


def _reserve_anchor(key: object, mgr: "ScanContainmentManager") -> None:
    _REGISTRY_LOCK.acquire()
    try:
        _PROCESS_ANCHORS[key] = mgr
    finally:
        _REGISTRY_LOCK.release()


def _drop_anchor(key: object | None) -> None:
    if key is None:
        return
    _REGISTRY_LOCK.acquire()
    try:
        _PROCESS_ANCHORS.pop(key, None)
    finally:
        _REGISTRY_LOCK.release()


def _anchor_count() -> int:
    _REGISTRY_LOCK.acquire()
    try:
        return len(_PROCESS_ANCHORS)
    finally:
        _REGISTRY_LOCK.release()


def _assert_non_main_thread() -> None:
    if threading.current_thread() is threading.main_thread():
        raise ScanOCRContainmentUnavailableError(
            "Synchronous scan containment facade cannot be called from the main thread",
            reason="main_thread_facade",
        )


def _validate_timeout_s(timeout_s: Any) -> float:
    if type(timeout_s) is bool or type(timeout_s) not in (int, float):
        raise ValueError("timeout_s must be a finite non-negative number")
    try:
        val = float(timeout_s)
    except OverflowError as exc:
        raise ValueError("timeout_s overflows float") from exc
    if not math.isfinite(val) or val < 0.0:
        raise ValueError("timeout_s must be a finite non-negative number")
    return min(val, float(threading.TIMEOUT_MAX))


def _notify_all_safe(cond: threading.Condition) -> None:
    try:
        cond.notify_all()
    except MemoryError:
        pass


def _close_fds(*fds: int | None) -> None:
    for fd in fds:
        if fd is not None and fd >= 0:
            try:
                os.close(fd)
            except OSError:
                pass


def _write_all_fd(fd: int, data: bytes) -> None:
    view, sent = memoryview(data), 0
    while sent < len(data):
        n = os.write(fd, view[sent:])
        if n <= 0:
            raise OSError(errno.EIO, "short write")
        sent += n


def _poll_fds(fds: Sequence[int], timeout_s: float) -> list[tuple[int, int]]:
    poller = select.poll()
    for fd in fds:
        poller.register(fd, select.POLLIN)
    return poller.poll(max(0.0, float(timeout_s)) * 1000.0)


def _sleep_poll(timeout_s: float) -> None:
    if timeout_s > 0.0:
        try:
            select.poll().poll(float(timeout_s) * 1000.0)
        except MemoryError:
            try:
                time.sleep(timeout_s)
            except MemoryError:
                pass
        except OSError as exc:
            if exc.errno != errno.EINTR:
                raise


def _default_list_proc() -> list[str]:
    return os.listdir("/proc")


def _default_read_proc_stat(pid: int) -> str:
    with open(f"/proc/{pid}/stat", "r", encoding="ascii", errors="replace") as fh:
        return fh.read()


def _default_stat_proc_pid(pid: int) -> os.stat_result:
    return os.stat(f"/proc/{pid}")


def _read_pinned_proc(
    proc_fd: int, proc_dev: int | None, path: str, slot: FdSlot, close_fn: Callable[[int], None],
    *, single_read: bool = False,
) -> bytes:
    if slot.custody_fault() is not None:
        raise OSError(errno.EIO, "proc read pin is faulted")
    open_fd_into_slot(slot, path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=proc_fd)
    try:
        if proc_dev is not None and os.fstat(slot.fd).st_dev != proc_dev:
            raise OSError(errno.EXDEV, "proc read device mismatch")
        if single_read:
            return os.read(slot.fd, 4096)
        chunks = bytearray()
        while chunk := os.read(slot.fd, 4096):
            chunks.extend(chunk)
        return bytes(chunks)
    finally:
        closed, _ = retire_fd_slot(slot, close_fn=close_fn)
        if not closed and sys.exc_info()[0] is None:
            raise OSError(errno.EIO, "proc read pin close failed")


def _read_proc_stat_via_fd(
    proc_fd: int, proc_dev: int | None, pid: int, slot: FdSlot, close_fn: Callable[[int], None],
) -> str:
    return _read_pinned_proc(proc_fd, proc_dev, f"{pid}/stat", slot, close_fn).decode("ascii", errors="replace")


def _read_rss_via_fd(
    proc_fd: int, proc_dev: int | None, pid: int, slot: FdSlot, close_fn: Callable[[int], None],
) -> int | None:
    try:
        raw = _read_pinned_proc(proc_fd, proc_dev, f"{pid}/statm", slot, close_fn, single_read=True)
        parts = raw.split()
        if len(parts) >= 2:
            return int(parts[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError):
        pass
    return None


def _pipe_into_slots(read: FdSlot, write: FdSlot) -> None:
    read.acquire_pending = write.acquire_pending = True
    try:
        # Adopt both ends before passing control to another function.
        pair = os.pipe2(os.O_CLOEXEC)
        read.fd, write.fd = pair
    except OSError:
        read.acquire_pending = write.acquire_pending = False
        raise
    read.acquire_pending = write.acquire_pending = False


def _duplicate_into_slot(slot: FdSlot, source: int) -> None:
    slot.acquire_pending = True
    try:
        slot.fd = fcntl.fcntl(source, fcntl.F_DUPFD_CLOEXEC, _CLOSEFROM_FD)
    except OSError:
        slot.acquire_pending = False
        raise
    slot.acquire_pending = False


@dataclass(slots=True)
class OsOps:
    monotonic: Callable[[], float] = time.monotonic
    posix_spawn: Callable[..., int] = field(default_factory=lambda: getattr(os, "posix_spawn", None))
    killpg: Callable[[int, int], None] = field(default_factory=lambda: getattr(os, "killpg", None))
    kill: Callable[[int, int], None] = os.kill
    waitid: Callable[..., Any] = field(default_factory=lambda: getattr(os, "waitid", None))
    waitpid: Callable[[int, int], tuple[int, int]] = os.waitpid
    list_proc: Callable[[], list[str]] = _default_list_proc
    read_proc_stat: Callable[[int], str] = _default_read_proc_stat
    stat_proc_pid: Callable[[int], os.stat_result] = _default_stat_proc_pid
    read_rss: Callable[[int], int | None] = _read_posix_rss_bytes
    unlink: Callable[..., None] = os.unlink
    rmdir: Callable[..., None] = os.rmdir
    census_group: Callable[..., "GroupCensus"] | None = None
    close: Callable[[int], None] = os.close
    sigaction_check: Callable[[], tuple[bool, str | None]] | None = None
    fault_hook: Callable[[str], None] | None = None
    thread_start: Callable[[threading.Thread], None] | None = None


class ScanCancelToken:
    """Main-thread-callable sticky slotted boolean token (no Event, no lock, no wake FD, zero __del__)."""

    __slots__ = ("_cancelled",)

    def __init__(self) -> None:
        self._cancelled: bool = False

    def cancel(self) -> None:
        self._cancelled = True

    def is_cancelled(self) -> bool:
        return self._cancelled


@dataclass(slots=True)
class _MonotoneFlagTracker:
    """Owner-side conservative stop-origin tracker for a lockless sticky boolean."""

    last_clear_ts: float | None = None
    observed_set: bool = False
    origin_ts: float | None = None

    def observe(self, flag_val: bool, pre_sample_ts: float, fallback_ts: float) -> bool:
        if self.observed_set:
            return True
        if flag_val:
            self.observed_set = True
            self.origin_ts = self.last_clear_ts if self.last_clear_ts is not None else fallback_ts
            return True
        self.last_clear_ts = pre_sample_ts
        return False


@dataclass(frozen=True, slots=True)
class QuarantineRecord:
    unit_id: str
    reason: str
    reserved_bytes: int
    reserved_inodes: int
    last_disposition: str


@dataclass(frozen=True, slots=True)
class GroupCensus:
    ok: bool
    live_members: tuple[int, ...] = ()
    all_members: tuple[int, ...] = ()
    error: str | None = None
    member_identities: tuple[tuple[int, int], ...] = ()
    member_sessions: tuple[tuple[int, int], ...] = ()


def parse_proc_stat_full(data: str) -> tuple[str, int, int, int, int]:
    """Parse (state, pgrp, session, num_threads, starttime) from /proc/<pid>/stat past final ')'."""
    rparen = data.rfind(")")
    if rparen < 0:
        raise ValueError("malformed proc stat")
    fields = data[rparen + 1 :].split()
    if len(fields) < 20 or len(fields[0]) != 1:
        raise ValueError("truncated proc stat")
    num_threads = int(fields[17])
    if num_threads < 1:
        raise ValueError("invalid num_threads")
    return fields[0], int(fields[2]), int(fields[3]), num_threads, int(fields[19])


def parse_proc_stat(data: str) -> tuple[str, int, int]:
    """Parse (state, pgrp, num_threads) from /proc/<pid>/stat past the final ')' of comm."""
    rparen = data.rfind(")")
    if rparen < 0:
        raise ValueError("malformed proc stat")
    fields = data[rparen + 1 :].split()
    if len(fields) < 18 or len(fields[0]) != 1:
        raise ValueError("truncated proc stat")
    num_threads = int(fields[17])
    if num_threads < 1:
        raise ValueError("invalid num_threads")
    return fields[0], int(fields[2]), num_threads


def _is_dead_member(state: str, num_threads: int) -> bool:
    return state == "X" or (state == "Z" and num_threads == 1)


def census_process_group(
    pgid: int,
    leader_pid: int,
    *,
    leader_terminal: bool,
    ops: OsOps,
    known_members: Mapping[int, int | None] | Collection[int] = (),
) -> GroupCensus:
    """Enumerate all numeric /proc entries without UID filtering and verify leader/member identities."""
    del leader_terminal  # leader remains unreaped through active and terminal censuses
    known_map: dict[int, int | None] = (
        dict(known_members) if isinstance(known_members, Mapping) else {int(p): None for p in known_members}
    )
    if len(known_map) > _MAX_KNOWN_MEMBERS:
        return GroupCensus(ok=False, error="known_member_capacity_exceeded")
    try:
        names = ops.list_proc()
    except OSError:
        return GroupCensus(ok=False, error="proc_list_failed")

    live: list[int] = []
    members: list[int] = []
    identities: list[tuple[int, int]] = []
    sessions: list[tuple[int, int]] = []
    seen_pids: set[int] = set()
    leader_seen_in_group = False

    for name in names:
        if not name.isdigit():
            continue
        pid = int(name)
        seen_pids.add(pid)
        try:
            raw = ops.read_proc_stat(pid)
        except (FileNotFoundError, ProcessLookupError):
            try:
                ops.stat_proc_pid(pid)
            except (FileNotFoundError, ProcessLookupError):
                continue
            except OSError:
                return GroupCensus(ok=False, error="ambiguous_disappearance")
            return GroupCensus(ok=False, error="ambiguous_disappearance")
        except OSError:
            return GroupCensus(ok=False, error="unreadable_proc_entry")
        try:
            state, pgrp, session, num_threads, starttime = parse_proc_stat_full(raw)
        except ValueError:
            return GroupCensus(ok=False, error="malformed_stat")
        if pid in known_map:
            exp_st = known_map[pid]
            if exp_st is not None and starttime != exp_st:
                return GroupCensus(
                    ok=False,
                    error="leader_identity_drift" if pid == leader_pid else "known_member_identity_drift",
                )
            if pgrp != pgid:
                return GroupCensus(ok=False, error="known_member_group_drift")
        if pgrp != pgid:
            continue
        if pid == leader_pid:
            leader_seen_in_group = True
        members.append(pid)
        identities.append((pid, starttime))
        sessions.append((pid, session))
        if len(members) > _MAX_KNOWN_MEMBERS:
            return GroupCensus(ok=False, error="known_member_capacity_exceeded")
        if not _is_dead_member(state, num_threads):
            live.append(pid)

    if not leader_seen_in_group:
        return GroupCensus(ok=False, error="unreaped_leader_missing")

    for kpid, exp_st in known_map.items():
        if kpid == leader_pid or kpid in seen_pids:
            continue
        try:
            raw = ops.read_proc_stat(kpid)
        except (FileNotFoundError, ProcessLookupError):
            try:
                ops.stat_proc_pid(kpid)
            except (FileNotFoundError, ProcessLookupError):
                continue
            except OSError:
                return GroupCensus(ok=False, error="known_member_disappearance_ambiguous")
            return GroupCensus(ok=False, error="known_member_disappearance_ambiguous")
        except OSError:
            return GroupCensus(ok=False, error="known_member_unreadable")
        try:
            _, k_pgrp, _, _, k_st = parse_proc_stat_full(raw)
        except ValueError:
            return GroupCensus(ok=False, error="known_member_malformed_stat")
        if exp_st is not None and k_st != exp_st:
            return GroupCensus(ok=False, error="known_member_identity_drift")
        if k_pgrp == pgid:
            return GroupCensus(ok=False, error="census_omitted_group_member")
        return GroupCensus(ok=False, error="census_incomplete_view")

    return GroupCensus(
        ok=True,
        live_members=tuple(live),
        all_members=tuple(members),
        member_identities=tuple(identities),
        member_sessions=tuple(sessions),
    )


# ── Slotted scratch, accounting, generation, ticket, and job records ────────


@dataclass(slots=True)
class _ScratchEntry:
    name: str
    target_mode: int
    current_mode: int
    wfd_slot: FdSlot
    rfd_slot: FdSlot
    create_attempted: bool = False
    create_certified_failed: bool = False
    write_attempted: bool = False
    chmod_attempted: bool = False
    dev: int = -1
    ino: int = -1
    identity_verified: bool = False
    unlink_attempted: bool = False
    unlink_returned: bool = False
    unlink_failed: bool = False
    unlink_verified: bool = False


@dataclass(slots=True)
class FlatJobScratch:
    """Slotted fixed-layout scratch custody record (zero __del__)."""

    unit_id: str
    dir_name: str
    dir_path: str
    dir_fd_slot: FdSlot
    dir_dev: int
    dir_ino: int
    dir_mode: int
    entries: tuple[_ScratchEntry, ...]
    reserved_bytes: int
    reserved_inodes: int
    mkdir_attempted: bool = False
    mkdir_returned: bool = False
    mkdir_failed: bool = False
    mkdir_certified_failed: bool = False
    dir_unlink_attempted: bool = False
    dir_unlink_returned: bool = False
    dir_unlink_failed: bool = False
    dir_removed_verified: bool = False
    pin_slots: tuple[FdSlot, ...] = field(init=False)

    def mutation_unverified(self) -> bool:
        if self.mkdir_attempted and not (self.mkdir_returned or self.mkdir_failed):
            return True
        if self.dir_unlink_attempted and not (self.dir_unlink_returned or self.dir_unlink_failed):
            return True
        for entry in self.entries:
            if entry.unlink_attempted and not (entry.unlink_returned or entry.unlink_failed):
                return True
        return False

    def entry_by_name(self, name: str) -> _ScratchEntry | None:
        for e in self.entries:
            if e.name == name:
                return e
        return None

    def __post_init__(self) -> None:
        self.pin_slots = (
            *(slot for entry in self.entries for slot in (entry.wfd_slot, entry.rfd_slot)),
            self.dir_fd_slot,
        )


def _stat_ok(
    st: os.stat_result,
    *,
    is_dir: bool,
    uid: int,
    mode: int,
    dev: int,
    ino: int | None = None,
    nlink: int | None = None,
) -> bool:
    if (stat.S_ISDIR(st.st_mode) if is_dir else stat.S_ISREG(st.st_mode)) is False:
        return False
    if st.st_uid != uid or stat.S_IMODE(st.st_mode) != mode or st.st_dev != dev:
        return False
    if ino is not None and st.st_ino != ino:
        return False
    return nlink is None or st.st_nlink == nlink


def _read_pinned_bounded(scratch: FlatJobScratch, name: str, cap: int) -> tuple[bytes | None, str | None]:
    entry = scratch.entry_by_name(name)
    if entry is None or not entry.identity_verified or entry.rfd_slot.fd < 0 or scratch.dir_fd_slot.fd < 0:
        return None, "missing_pin"
    try:
        est = os.lstat(name, dir_fd=scratch.dir_fd_slot.fd)
        fst = os.fstat(entry.rfd_slot.fd)
    except OSError:
        return None, "entry_stat_failed"
    uid = os.geteuid()
    if (
        not _stat_ok(est, is_dir=False, uid=uid, mode=entry.current_mode, dev=entry.dev, ino=entry.ino, nlink=1)
        or (fst.st_dev, fst.st_ino) != (entry.dev, entry.ino)
    ):
        return None, "entry_identity_mismatch"
    try:
        os.lseek(entry.rfd_slot.fd, 0, os.SEEK_SET)
        buf, want = bytearray(), cap + 1
        while len(buf) < want:
            chunk = os.read(entry.rfd_slot.fd, min(65536, want - len(buf)))
            if not chunk:
                break
            buf.extend(chunk)
        return bytes(buf), None
    except OSError:
        return None, "entry_read_failed"


def _prebuild_flat_scratch(root_path: str, root_dev: int, envelope: ScanJobEnvelope) -> FlatJobScratch:
    unit_id = secrets.token_hex(8)
    dir_name = f"job-{unit_id}"
    entries = (
        _ScratchEntry("manifest.json", 0o400, 0o600, FdSlot(), FdSlot()),
        _ScratchEntry("status.json", 0o600, 0o600, FdSlot(), FdSlot()),
        _ScratchEntry(envelope.result_filename, 0o600, 0o600, FdSlot(), FdSlot()),
    )
    return FlatJobScratch(
        unit_id=unit_id,
        dir_name=dir_name,
        dir_path=os.path.join(root_path, dir_name),
        dir_fd_slot=FdSlot(),
        dir_dev=root_dev,
        dir_ino=-1,
        dir_mode=0o700,
        entries=entries,
        reserved_bytes=envelope.scratch_reservation_bytes,
        reserved_inodes=envelope.scratch_reservation_inodes,
    )


def _populate_flat_job_scratch(
    root_fd: int,
    root_dev: int,
    scratch: FlatJobScratch,
    manifest_bytes: bytes,
    *,
    close_fn: Callable[[int], None] = os.close,
    fault_hook: Callable[[str], None] | None = None,
) -> None:
    uid = os.geteuid()
    if fault_hook is not None:
        fault_hook("job_before_mkdir")
    scratch.mkdir_attempted = True
    try:
        os.mkdir(scratch.dir_name, 0o700, dir_fd=root_fd)
        scratch.mkdir_returned = True
    except OSError as exc:
        scratch.mkdir_failed = True
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            scratch.mkdir_certified_failed = True
        raise
    if fault_hook is not None:
        fault_hook("job_after_mkdir")

    open_fd_into_slot(
        scratch.dir_fd_slot,
        scratch.dir_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=root_fd,
    )
    if fault_hook is not None:
        fault_hook("job_after_dir_open")
    dst = os.fstat(scratch.dir_fd_slot.fd)
    lst = os.lstat(scratch.dir_name, dir_fd=root_fd)
    if (
        not _stat_ok(dst, is_dir=True, uid=uid, mode=0o700, dev=root_dev, nlink=2)
        or (lst.st_dev, lst.st_ino) != (dst.st_dev, dst.st_ino)
    ):
        raise ScanOCRContainmentUnavailableError("Job dir identity mismatch", reason="scratch_create_mismatch")
    scratch.dir_dev = int(dst.st_dev)
    scratch.dir_ino = int(dst.st_ino)

    for entry in scratch.entries:
        if fault_hook is not None:
            fault_hook("job_before_file_create")
        entry.create_attempted = True
        try:
            open_fd_into_slot(
                entry.wfd_slot,
                entry.name,
                os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
                dir_fd=scratch.dir_fd_slot.fd,
            )
        except OSError as exc:
            if exc.errno in (errno.ENOSPC, errno.EDQUOT):
                entry.create_certified_failed = True
            raise
        if fault_hook is not None:
            fault_hook("job_after_file_open")

        fst = os.fstat(entry.wfd_slot.fd)
        if not _stat_ok(fst, is_dir=False, uid=uid, mode=0o600, dev=root_dev, nlink=1):
            raise ScanOCRContainmentUnavailableError("Scratch file mismatch", reason="scratch_create_mismatch")
        entry.dev = int(fst.st_dev)
        entry.ino = int(fst.st_ino)
        entry.current_mode = 0o600

        # Store read-only pin directly into preallocated rfd_slot BEFORE first fstat (R2.7).
        open_fd_into_slot(
            entry.rfd_slot,
            entry.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=scratch.dir_fd_slot.fd,
        )
        if fault_hook is not None:
            fault_hook("job_after_file_pin_open")
        rst = os.fstat(entry.rfd_slot.fd)
        if (rst.st_dev, rst.st_ino) != (entry.dev, entry.ino):
            raise ScanOCRContainmentUnavailableError("Scratch pin mismatch", reason="scratch_create_mismatch")
        entry.identity_verified = True

        if entry.name == "manifest.json" and manifest_bytes:
            entry.write_attempted = True
            _write_all_fd(entry.wfd_slot.fd, manifest_bytes)
            if fault_hook is not None:
                fault_hook("job_after_manifest_write")
        if entry.target_mode != 0o600:
            entry.chmod_attempted = True
            os.fchmod(entry.wfd_slot.fd, entry.target_mode)
            fst2 = os.fstat(entry.wfd_slot.fd)
            if not _stat_ok(fst2, is_dir=False, uid=uid, mode=entry.target_mode, dev=root_dev, ino=entry.ino, nlink=1):
                raise ScanOCRContainmentUnavailableError("Scratch chmod mismatch", reason="scratch_create_mismatch")
            entry.current_mode = entry.target_mode

        ok_wclose, wclose_err = retire_fd_slot(entry.wfd_slot, close_fn=close_fn)
        if not ok_wclose:
            raise ScanOCRContainmentUnavailableError("Writable scratch FD close failed", reason=wclose_err)

    os.fchmod(scratch.dir_fd_slot.fd, 0o500)
    if stat.S_IMODE(os.fstat(scratch.dir_fd_slot.fd).st_mode) != 0o500:
        raise ScanOCRContainmentUnavailableError("Failed to set 0500 job dir", reason="scratch_chmod_failed")
    scratch.dir_mode = 0o500


def _verify_removed_pin(parent_fd: int, name: str, pin: FdSlot, dev: int, ino: int) -> str | None:
    st = os.fstat(pin.fd)
    if (st.st_dev, st.st_ino, st.st_nlink) != (dev, ino, 0):
        return "link_survived"
    try:
        os.lstat(name, dir_fd=parent_fd)
    except FileNotFoundError:
        return None
    return "name_present"


def _validate_and_cleanup_flat_scratch(
    root_fd: int, root_dev: int, scratch: FlatJobScratch, ops: OsOps,
) -> tuple[bool, str | None]:
    """Resume verified flat disposal from mutation and absence receipts."""
    uid = os.geteuid()
    dir_fd = scratch.dir_fd_slot.fd
    try:
        if scratch.mkdir_certified_failed or not scratch.mkdir_attempted or scratch.dir_removed_verified:
            return True, None
        if dir_fd < 0 or scratch.dir_ino < 0:
            return False, "dir_identity_unverified"

        # Resume verification of returned effects before auditing the surviving layout.
        for entry in scratch.entries:
            if not entry.unlink_attempted or entry.unlink_verified:
                continue
            if not entry.unlink_returned:
                return False, "ambiguous_prior_unlink"
            reason = _verify_removed_pin(dir_fd, entry.name, entry.rfd_slot, entry.dev, entry.ino)
            if reason is not None:
                return False, "post_unlink_link_survived" if reason == "link_survived" else "entry_present_after_unlink"
            entry.unlink_verified = True

        if not scratch.dir_unlink_attempted:
            for entry in scratch.entries:
                if entry.wfd_slot.fd >= 0:
                    ok, reason = retire_fd_slot(entry.wfd_slot, close_fn=ops.close)
                    if not ok:
                        return False, reason or "wfd_close_failed"

            rst = os.lstat(scratch.dir_name, dir_fd=root_fd)
            dst = os.fstat(dir_fd)
            if not (
                _stat_ok(rst, is_dir=True, uid=uid, mode=scratch.dir_mode, dev=root_dev, ino=scratch.dir_ino, nlink=2)
                and _stat_ok(dst, is_dir=True, uid=uid, mode=scratch.dir_mode, dev=root_dev, ino=scratch.dir_ino, nlink=2)
            ):
                return False, "job_dir_layout_mismatch"

            present_entries = [
                entry for entry in scratch.entries
                if entry.create_attempted and not entry.create_certified_failed and not entry.unlink_verified
            ]
            if set(os.listdir(dir_fd)) != {entry.name for entry in present_entries}:
                return False, "unexpected_or_missing_entries"
            for entry in present_entries:
                if not entry.identity_verified or entry.rfd_slot.fd < 0:
                    return False, "unverified_partial_entry"
                est = os.lstat(entry.name, dir_fd=dir_fd)
                fst = os.fstat(entry.rfd_slot.fd)
                if not (
                    _stat_ok(est, is_dir=False, uid=uid, mode=entry.current_mode, dev=root_dev, ino=entry.ino, nlink=1)
                    and (fst.st_dev, fst.st_ino, fst.st_nlink) == (entry.dev, entry.ino, 1)
                ):
                    return False, "file_identity_mismatch"

            if scratch.dir_mode != 0o700:
                os.fchmod(dir_fd, 0o700)
                scratch.dir_mode = 0o700
                if stat.S_IMODE(os.fstat(dir_fd).st_mode) != 0o700:
                    return False, "dir_chmod_restore_failed"

            for entry in sorted(present_entries, key=lambda e: e.name):
                est = os.lstat(entry.name, dir_fd=dir_fd)
                if not _stat_ok(est, is_dir=False, uid=uid, mode=entry.current_mode, dev=root_dev, ino=entry.ino, nlink=1):
                    return False, "pre_unlink_identity_mismatch"
                entry.unlink_attempted = True
                try:
                    ops.unlink(entry.name, dir_fd=dir_fd)
                    entry.unlink_returned = True
                except OSError:
                    entry.unlink_failed = True
                    raise
                reason = _verify_removed_pin(dir_fd, entry.name, entry.rfd_slot, entry.dev, entry.ino)
                if reason is not None:
                    return False, "post_unlink_link_survived" if reason == "link_survived" else "entry_present_after_unlink"
                entry.unlink_verified = True
                ok, reason = retire_fd_slot(entry.rfd_slot, close_fn=ops.close)
                if not ok:
                    return False, reason or "rfd_close_failed"

            if os.listdir(dir_fd):
                return False, "dir_not_empty_after_unlink"
            rst = os.lstat(scratch.dir_name, dir_fd=root_fd)
            if not _stat_ok(rst, is_dir=True, uid=uid, mode=0o700, dev=root_dev, ino=scratch.dir_ino, nlink=2):
                return False, "pre_rmdir_identity_mismatch"
            scratch.dir_unlink_attempted = True
            try:
                ops.rmdir(scratch.dir_name, dir_fd=root_fd)
                scratch.dir_unlink_returned = True
            except OSError:
                scratch.dir_unlink_failed = True
                raise

        if not scratch.dir_unlink_returned:
            return False, "ambiguous_prior_rmdir"
        reason = _verify_removed_pin(root_fd, scratch.dir_name, scratch.dir_fd_slot, root_dev, scratch.dir_ino)
        if reason is not None:
            return False, "post_rmdir_link_survived" if reason == "link_survived" else "dir_present_after_rmdir"
        scratch.dir_removed_verified = True
        return True, None
    except OSError:
        return False, "cleanup_os_error"


@dataclass(frozen=True, slots=True)
class _AccountingSnapshot:
    version: int
    reserved_bytes: int
    reserved_inodes: int
    quarantined_bytes: int
    quarantined_inodes: int
    quarantine_records: tuple[QuarantineRecord, ...]


@dataclass(slots=True)
class _StartupRequest:
    done: bool = False
    ok: bool = False
    error: BaseException | None = None
    prebuilt_owner_dead: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Containment owner exited unexpectedly", reason="owner_dead")
    )
    prebuilt_revoked: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Startup grant revoked", reason="startup_revoked")
    )
    prebuilt_shutdown: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Containment shutdown in progress", reason="shutdown_pending")
    )
    prebuilt_oom: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Parent allocation failure during startup", reason="startup_memory_error")
    )

    prebuilt_no_launch: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Owner thread did not launch", reason="bootstrap_no_launch")
    )
    prebuilt_ambiguous: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Ambiguous owner bootstrap failure", reason="bootstrap_ambiguous")
    )
    prebuilt_fd_ambiguous: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Unverified FD acquisition", reason="fd_acquire_ambiguous")
    )


@dataclass(slots=True)
class _OwnerTicket:
    anchor_key: object
    generation: "_GenerationRecord"
    thread: threading.Thread | None = None
    owner_ident: int | None = None
    launch_invoked: bool = False
    start_returned: bool = False
    entry_acked: bool = False
    authorized: bool = False
    denied: bool = False
    denied_exited: bool = False
    no_launch_certified: bool = False
    expected_exit: bool = False
    joined: bool = False
    anchor_dropped: bool = False


@dataclass(slots=True)
class _GenerationRecord:
    epoch: int
    environ_snapshot: dict[str, str]
    run_probe: bool
    grant: StartupGrant | None
    startup_req: _StartupRequest
    fd_slots: QualificationFdSlots
    phase: str = "START"  # START, OPEN, CLOSING, CLOSED, START_FAILED
    shutdown_intent: bool = False
    shutdown_intent_ts: float | None = None
    revocation_tracker: _MonotoneFlagTracker = field(default_factory=_MonotoneFlagTracker)
    root_path: str = ""
    root_dev: int | None = None
    root_ino: int | None = None
    root_mnt_id: int | None = None
    proc_dev: int | None = None
    proc_mnt_id: int | None = None
    active_swap: bool | None = None
    core_pattern_external: bool | None = None
    pdfium_python: str | None = None
    tesseract_binary: str | None = None
    tessdata_prefix: str | None = None
    sigchld_qualified: bool = False
    flock_acquired: bool = False
    retirement_claiming: bool = False
    unresolved_custody: bool = False
    active_job: "_JobRecord | None" = None
    retained_job: "_JobRecord | None" = None


@dataclass(slots=True)
class _JobRecord:
    generation: _GenerationRecord | None
    kind: str
    payload: dict[str, Any]
    envelope: ScanJobEnvelope
    token: ScanCancelToken
    timeout_s: float
    eff_mem: int
    submission_ts: float
    worker_entry: str | None = None
    on_poll: Callable[[int, GroupCensus], None] | None = None
    probe_observer: Callable[[int, GroupCensus, FlatJobScratch, dict[int, int | None]], None] | None = None
    is_probe: bool = False
    probe_stop_requested: bool = False
    probe_stop_ts: float | None = None
    lease_ref: Any = None
    candidate_reservation_ref: Any = None
    phase: str = "PREPARED"  # PREPARED, QUEUED, ADMITTING, ACTIVE, FINISHING, COMMITTED
    token_tracker: _MonotoneFlagTracker = field(default_factory=_MonotoneFlagTracker)
    admission_ts: float | None = None
    deadline: float = 0.0
    abs_deadline: float = 0.0
    recog_deadline: float = 0.0
    hs_deadline: float = 0.0
    semaphore_ref: Any = None
    sem_acquire_attempted: bool = False
    sem_acquired: bool = False
    sem_acquire_ambiguous: bool = False
    sem_release_attempted: bool = False
    sem_released: bool = False
    sem_release_ambiguous: bool = False
    charge_reserved: bool = False
    charge_settled: bool = False
    scratch: FlatJobScratch | None = None
    scratch_disposed: bool = False
    quarantine_reason: str | None = None
    cleanup_finished: bool = False
    settlement_fault: str | None = None
    settlement_oom: bool = False
    boot_r: FdSlot = field(default_factory=FdSlot)
    boot_w: FdSlot = field(default_factory=FdSlot)
    ready_r: FdSlot = field(default_factory=FdSlot)
    ready_w: FdSlot = field(default_factory=FdSlot)
    dn_r: FdSlot = field(default_factory=FdSlot)
    dn_w: FdSlot = field(default_factory=FdSlot)
    dup_slots: tuple[FdSlot, FdSlot, FdSlot, FdSlot, FdSlot] = field(
        default_factory=lambda: (FdSlot(), FdSlot(), FdSlot(), FdSlot(), FdSlot())
    )
    dispatch_declared: bool = False
    spawn_attempted: bool = False
    spawn_no_child_certified: bool = False
    spawn_ambiguous: bool = False
    pid: int | None = None
    ready_decided: bool = False
    ready_written: bool = False
    ready_ambiguous: bool = False
    waitid_result: Any = None
    waitid_status: tuple[str, int] | None = None
    clean_exit_observed: bool = False
    terminal_census_verified: bool = False
    wait_lost: bool = False
    waitpid_attempted: bool = False
    waitpid_result: tuple[int, int] | None = None
    waitpid_ambiguous: bool = False
    exact_reap_verified: bool = False
    verified_dead: bool = False
    stop_finished: bool = False
    stop_signals_required: bool = False
    group_signal_attempted: bool = False
    group_signal_result: str | None = None
    leader_signal_attempted: bool = False
    leader_signal_result: str | None = None
    stop_reason: str | None = None
    stop_origin_ts: float | None = None
    fault: str | None = None
    keep_slot: bool = False
    f13_latched: bool = False
    late_window_deadline: float | None = None
    max_group_rss: int = 0
    api_rss: int | None = None
    known_members: dict[int, int | None] = field(default_factory=dict)
    done: bool = False
    outcome: ScanJobOutcome | None = None
    error: BaseException | None = None
    prebuilt_unavailable: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Scan containment unavailable", reason="containment_fault")
    )
    prebuilt_shutdown: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Containment shutdown in progress", reason="shutdown_pending")
    )
    prebuilt_owner_dead: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Containment owner exited unexpectedly", reason="owner_dead")
    )
    prebuilt_oom: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Parent allocation failure", reason="parent_memory_error")
    )

    prebuilt_cancelled: ScanOCRCancelledError = field(
        default_factory=lambda: ScanOCRCancelledError("Scan operation cancelled")
    )
    prebuilt_timeout: WorkerTimeoutError = field(
        default_factory=lambda: WorkerTimeoutError("Scan operation timed out")
    )
    prebuilt_fd_ambiguous: ScanOCRContainmentUnavailableError = field(
        default_factory=lambda: ScanOCRContainmentUnavailableError("Unverified FD acquisition", reason="fd_acquire_ambiguous")
    )

    ipc_slots: tuple[FdSlot, ...] = field(init=False)

    def __post_init__(self) -> None:
        self.ipc_slots = self.ready_w, self.boot_r, self.boot_w, self.ready_r, self.dn_r, self.dn_w, *self.dup_slots


def _decode_waitid(info: Any) -> tuple[str, int] | None:
    if info is None:
        return None
    if info.si_code == os.CLD_EXITED:
        return ("exited", int(info.si_status))
    if info.si_code in (os.CLD_KILLED, os.CLD_DUMPED):
        return ("signaled", int(info.si_status))
    return ("other", int(info.si_status))


def _decode_waitpid(status: int) -> tuple[str, int]:
    if os.WIFEXITED(status):
        return ("exited", int(os.WEXITSTATUS(status)))
    if os.WIFSIGNALED(status):
        return ("signaled", int(os.WTERMSIG(status)))
    return ("other", int(status))


_JOB_ERROR_TABLE: Mapping[str, Callable[[str], Exception]] = {
    "INVALID_OR_ENCRYPTED_PDF": lambda d: InvalidPDFError(d or "Invalid or encrypted PDF"),
    "PDF_TOO_MANY_PAGES": lambda d: PDFPageLimitError(d or "PDF exceeds page limit"),
    "PDF_RESOURCE_LIMIT_EXCEEDED": lambda d: PDFResourceLimitError(d or "PDF resource limit exceeded"),
    "OCR_ARTIFACT_TOO_LARGE": lambda d: ScanOCRArtifactTooLargeError(d or "OCR artifact too large"),
    "OCR_STORAGE_QUOTA": lambda d: ScanOCRStorageQuotaError(d or "OCR storage quota exceeded"),
    "OCR_ENGINE_UNAVAILABLE": lambda d: ScanOCREngineUnavailableError(d or "OCR engine unavailable"),
    "OCR_RENDER_FAILED": lambda d: ScanOCRRenderFailedError(d or "OCR render failed"),
    "PROCESSING_TIMEOUT": lambda d: WorkerTimeoutError(d or "Processing timeout"),
    "INVALID_PAGE": lambda d: ValueError(d or "Invalid physical page"),
}


class ScanContainmentManager:
    """Variant-6 persistent non-main owner lifecycle, synchronized facade, and tear-free diagnostics."""

    __slots__ = (
        "_explicit_environ",
        "_ops",
        "_mountinfo_path",
        "_swaps_path",
        "_core_pattern_path",
        "_lock",
        "_cond",
        "_epoch",
        "_current_generation",
        "_current_ticket",
        "_first_fault",
        "_owner_dead",
        "_request_slot",
        "_owner_reserved_bytes",
        "_owner_reserved_inodes",
        "_owner_quarantine_list",
        "_quarantine_projection_missing",
        "_accounting_snapshot",
        "_diagnostics_stale",
        "_prebuilt_diag_unavailable",
        "_prebuilt_diag_stale",
        "_prebuilt_owner_dead",
        "_suppress_owner_finally_for_test",
        "_suppress_owner_notify_for_test",
        "_certify_thread_start_for_test",
    )

    def __init__(
        self,
        *,
        environ: Mapping[str, str] | None = None,
        ops: OsOps | None = None,
        mountinfo_path: str = "/proc/self/mountinfo",
        swaps_path: str = "/proc/swaps",
        core_pattern_path: str = "/proc/sys/kernel/core_pattern",
    ) -> None:
        # Allowed on the main thread: initializes private state only, zero locks/threads/publications.
        self._explicit_environ: dict[str, str] | None = None if environ is None else dict(environ)
        self._ops: OsOps = ops or OsOps()
        self._mountinfo_path: str = mountinfo_path
        self._swaps_path: str = swaps_path
        self._core_pattern_path: str = core_pattern_path
        self._lock: threading.Lock = threading.Lock()
        self._cond: threading.Condition = threading.Condition(self._lock)
        self._epoch: int = 0
        self._current_generation: _GenerationRecord | None = None
        self._current_ticket: _OwnerTicket | None = None
        self._first_fault: str | None = None
        self._owner_dead: bool = False
        self._request_slot: _JobRecord | None = None
        self._owner_reserved_bytes: int = 0
        self._owner_reserved_inodes: int = 0
        self._owner_quarantine_list: list[QuarantineRecord] = []
        self._quarantine_projection_missing = False
        self._accounting_snapshot: _AccountingSnapshot = _AccountingSnapshot(0, 0, 0, 0, 0, ())
        self._diagnostics_stale: bool = False
        self._prebuilt_diag_unavailable: ScanOCRContainmentUnavailableError = ScanOCRContainmentUnavailableError(
            "Diagnostics unavailable", reason="diagnostics_projection_failed",
        )
        self._prebuilt_diag_stale: ScanOCRContainmentUnavailableError = ScanOCRContainmentUnavailableError(
            "Accounting diagnostics stale", reason="diagnostics_stale",
        )
        self._prebuilt_owner_dead: ScanOCRContainmentUnavailableError = ScanOCRContainmentUnavailableError(
            "Containment owner exited unexpectedly", reason="owner_dead",
        )
        self._suppress_owner_finally_for_test: bool = False
        self._suppress_owner_notify_for_test: bool = False
        self._certify_thread_start_for_test: bool = False

    # ── Guards & low-level M helpers ────────────────────────────────────────

    def _facade_guard(self) -> None:
        _assert_non_main_thread()
        ticket = self._current_ticket
        if ticket is not None:
            cur_t = threading.current_thread()
            t_ref = ticket.thread
            if t_ref is cur_t or (
                ticket.owner_ident is not None
                and ticket.owner_ident == threading.get_ident()
                and t_ref is not None
                and t_ref.is_alive()
            ):
                raise ScanOCRContainmentUnavailableError(
                    "Owner thread cannot reenter manager facade", reason="owner_reentrant",
                )

    def _fire_site(self, site: str) -> None:
        hook = self._ops.fault_hook
        if hook is not None:
            hook(site)

    def _notify_locked(self) -> None:
        if not self._suppress_owner_notify_for_test:
            _notify_all_safe(self._cond)

    @staticmethod
    def _has_shutdown_or_revocation_locked(gen: _GenerationRecord | None) -> bool:
        if gen is None:
            return False
        if gen.shutdown_intent:
            return True
        return gen.grant is not None and gen.grant.revoked

    def _projected_lifecycle_locked(self, gen: _GenerationRecord | None) -> str:
        if gen is None:
            return "Idle"
        if gen.phase == "OPEN" and self._has_shutdown_or_revocation_locked(gen):
            return "Closing"
        if gen.phase == "START" and self._has_shutdown_or_revocation_locked(gen):
            return "Closing"
        mapping = {
            "START": "Start",
            "OPEN": "Open",
            "CLOSING": "Closing",
            "CLOSED": "Closed",
            "START_FAILED": "START_FAILED",
        }
        return mapping.get(gen.phase, gen.phase)

    def _is_latched_locked(self, gen: _GenerationRecord | None) -> bool:
        if self._first_fault is not None or self._owner_dead:
            return True
        return gen is not None and gen.phase == "START_FAILED"

    def _is_open_locked(self, gen: _GenerationRecord | None) -> bool:
        if self._is_latched_locked(gen) or gen is None:
            return False
        return gen.phase == "OPEN" and not self._has_shutdown_or_revocation_locked(gen)

    def _shutdown_pending_locked(self, gen: _GenerationRecord | None) -> bool:
        # Pass-4 MINOR 1: outstanding shutdown intent or revocation while physical retirement (Closed) is incomplete.
        if gen is None:
            return False
        if gen.phase in ("CLOSED", "START_FAILED"):
            return False
        return self._has_shutdown_or_revocation_locked(gen)

    def _owner_join_pending_locked(self, gen: _GenerationRecord | None, ticket: _OwnerTicket | None) -> bool:
        if ticket is None or gen is None:
            return False
        if ticket.no_launch_certified or ticket.joined:
            return False
        if gen.phase == "START_FAILED":
            return True
        if gen.phase == "CLOSED" and ticket.expected_exit:
            return True
        if self._owner_dead:
            return True
        return False

    def _bootstrap_state_locked(self, gen: _GenerationRecord | None, ticket: _OwnerTicket | None) -> str:
        if gen is None or ticket is None:
            return "idle"
        if self._owner_dead and not ticket.expected_exit:
            return "dead"
        if ticket.no_launch_certified:
            return "no_launch"
        if gen.phase == "START_FAILED":
            return "denied_exited" if ticket.denied_exited else "denied_pending"
        if ticket.expected_exit:
            return "joined" if ticket.joined else "exited"
        if ticket.authorized:
            return "authorized"
        return "starting"

    def _latch_reason_locked(self, gen: _GenerationRecord | None) -> str | None:
        if self._first_fault is not None:
            return self._first_fault
        if gen is not None and gen.phase == "START_FAILED":
            return "bootstrap_ambiguous"
        if self._owner_dead:
            return "owner_dead"
        return None

    def _sample_owner_liveness_fallback(self, target_ticket: _OwnerTicket | None = None) -> bool:
        """Sample exact ticket liveness outside M and revalidate under M to detect silent owner death."""
        self._lock.acquire()
        try:
            ticket = self._current_ticket if target_ticket is None else target_ticket
            if ticket is None or not ticket.start_returned or ticket.expected_exit or ticket.no_launch_certified:
                return False
            thread = ticket.thread
        finally:
            self._lock.release()

        if thread is None:
            return False
        alive = thread.is_alive()
        if alive:
            return True

        self._lock.acquire()
        try:
            if (
                self._current_ticket is ticket
                and ticket.start_returned
                and not ticket.expected_exit
                and not ticket.no_launch_certified
            ):
                self._publish_owner_dead_locked(ticket.generation)
        finally:
            self._lock.release()
        return False

    def _publish_owner_dead_locked(self, gen: _GenerationRecord | None) -> None:
        self._owner_dead = True
        if gen is not None:
            if not gen.startup_req.done:
                gen.startup_req.ok = False
                gen.startup_req.error = gen.startup_req.prebuilt_owner_dead
                gen.startup_req.done = True
            if gen.active_job is not None and not gen.active_job.done:
                gen.active_job.phase = "COMMITTED"
                gen.active_job.error = gen.active_job.prebuilt_owner_dead
                gen.active_job.done = True
        if self._request_slot is not None and not self._request_slot.done:
            req = self._request_slot
            req.phase = "COMMITTED"
            req.error = req.prebuilt_owner_dead
            req.done = True
            self._request_slot = None
        self._notify_locked()

    def _publish_accounting_owner(self) -> bool:
        """Sole owner builds immutable _AccountingSnapshot outside M and publishes atomically under M."""
        try:
            if self._quarantine_projection_missing:
                self._mark_accounting_stale()
                return False
            self._fire_site("accounting_before_snapshot")
            records_tuple = tuple(self._owner_quarantine_list)
            q_bytes = sum(r.reserved_bytes for r in records_tuple)
            q_inodes = sum(r.reserved_inodes for r in records_tuple)
            next_snap = _AccountingSnapshot(
                version=self._accounting_snapshot.version + 1,
                reserved_bytes=self._owner_reserved_bytes,
                reserved_inodes=self._owner_reserved_inodes,
                quarantined_bytes=q_bytes,
                quarantined_inodes=q_inodes,
                quarantine_records=records_tuple,
            )
        except Exception:
            self._mark_accounting_stale()
            return False

        self._lock.acquire()
        try:
            self._accounting_snapshot = next_snap
            self._diagnostics_stale = False
        finally:
            self._lock.release()
        return True

    def _mark_accounting_stale(self) -> None:
        self._lock.acquire()
        try:
            self._diagnostics_stale = True
        finally:
            self._lock.release()

    def _project_quarantine_owner(
        self, unit_id: str, reason: str, reserved_bytes: int, reserved_inodes: int, disposition: str,
    ) -> None:
        # Custody and first fault were recorded before this optional projection.
        self._quarantine_projection_missing = True
        record = None
        for _ in range(2):
            try:
                if record is None:
                    record = QuarantineRecord(unit_id, reason, reserved_bytes, reserved_inodes, disposition)
                self._owner_quarantine_list.append(record)
                break
            except MemoryError:
                # An append wrapper can fail after inserting the actual record.
                if record is not None and self._owner_quarantine_list and self._owner_quarantine_list[-1] is record:
                    break
        else:
            self._mark_accounting_stale()
            return
        self._quarantine_projection_missing = False
        self._publish_accounting_owner()

    def _record_first_fault_owner(self, reason: str) -> None:
        self._lock.acquire()
        try:
            if self._first_fault is None:
                self._first_fault = reason
            gen = self._current_generation
            # Pass-4 MINOR 3: on sticky first_fault during Open, transition immediately to Closing.
            if gen is not None and gen.phase == "OPEN":
                gen.phase = "CLOSING"
            self._notify_locked()
        finally:
            self._lock.release()

    # ── Tear-free diagnostics facade properties (Section H3) ────────────────

    @property
    def is_open(self) -> bool:
        self._facade_guard()
        self._sample_owner_liveness_fallback()
        self._lock.acquire()
        try:
            return self._is_open_locked(self._current_generation)
        finally:
            self._lock.release()

    @property
    def is_latched(self) -> bool:
        self._facade_guard()
        self._sample_owner_liveness_fallback()
        self._lock.acquire()
        try:
            return self._is_latched_locked(self._current_generation)
        finally:
            self._lock.release()

    @property
    def shutdown_pending(self) -> bool:
        self._facade_guard()
        self._lock.acquire()
        try:
            return self._shutdown_pending_locked(self._current_generation)
        finally:
            self._lock.release()

    @property
    def latch_reason(self) -> str | None:
        self._facade_guard()
        self._sample_owner_liveness_fallback()
        self._lock.acquire()
        try:
            return self._latch_reason_locked(self._current_generation)
        finally:
            self._lock.release()

    @property
    def state(self) -> str:
        self._facade_guard()
        self._sample_owner_liveness_fallback()
        self._lock.acquire()
        try:
            if self._is_latched_locked(self._current_generation):
                return "LATCHED"
            return self._projected_lifecycle_locked(self._current_generation).upper()
        finally:
            self._lock.release()

    def _capture_accounting_or_raise_stale(self) -> _AccountingSnapshot:
        self._facade_guard()
        self._lock.acquire()
        try:
            if self._diagnostics_stale:
                raise self._prebuilt_diag_stale
            return self._accounting_snapshot
        finally:
            self._lock.release()

    @property
    def reserved_bytes(self) -> int:
        return self._capture_accounting_or_raise_stale().reserved_bytes

    @property
    def reserved_inodes(self) -> int:
        return self._capture_accounting_or_raise_stale().reserved_inodes

    @property
    def quarantined_bytes(self) -> int:
        return self._capture_accounting_or_raise_stale().quarantined_bytes

    @property
    def quarantined_inodes(self) -> int:
        return self._capture_accounting_or_raise_stale().quarantined_inodes

    @property
    def quarantine_records(self) -> tuple[QuarantineRecord, ...]:
        return self._capture_accounting_or_raise_stale().quarantine_records

    @property
    def host_diagnostics(self) -> dict[str, Any]:
        self._facade_guard()
        alive_sample = self._sample_owner_liveness_fallback()
        self._lock.acquire()
        try:
            gen = self._current_generation
            ticket = self._current_ticket
            lifecycle = self._projected_lifecycle_locked(gen)
            is_open = self._is_open_locked(gen)
            is_latched = self._is_latched_locked(gen)
            shutdown_pending = self._shutdown_pending_locked(gen)
            latch_reason = self._latch_reason_locked(gen)
            first_fault = self._first_fault
            owner_dead = self._owner_dead
            epoch = self._epoch
            bootstrap_state = self._bootstrap_state_locked(gen, ticket)
            owner_join_pending = self._owner_join_pending_locked(gen, ticket)
            stale = self._diagnostics_stale
            snap = self._accounting_snapshot
            active_swap = gen.active_swap if gen is not None else None
            core_ext = gen.core_pattern_external if gen is not None else None
        finally:
            self._lock.release()

        try:
            return {
                "state": "LATCHED" if is_latched else lifecycle.upper(),
                "lifecycle": lifecycle,
                "epoch": epoch,
                "bootstrap_state": bootstrap_state,
                "is_open": is_open,
                "is_latched": is_latched,
                "latch_reason": latch_reason,
                "first_fault": first_fault,
                "owner_dead": owner_dead,
                "owner_alive": alive_sample,
                "owner_join_pending": owner_join_pending,
                "shutdown_pending": shutdown_pending,
                "diagnostics_stale": stale,
                "active_swap": active_swap,
                "core_pattern_external": core_ext,
                "reserved_bytes": None if stale else snap.reserved_bytes,
                "reserved_inodes": None if stale else snap.reserved_inodes,
                "quarantined_bytes": None if stale else snap.quarantined_bytes,
                "quarantined_inodes": None if stale else snap.quarantined_inodes,
                "quarantine_count": None if stale else len(snap.quarantine_records),
                "quarantine_records": None if stale else snap.quarantine_records,
            }
        except Exception:
            raise self._prebuilt_diag_unavailable from None

    # ── Bounded join helper (Section A1) ────────────────────────────────────

    def _try_join_ticket(
        self,
        prior_ticket: _OwnerTicket,
        *,
        deadline: float,
        zero_budget: bool,
        reconcile_denied: bool,
    ) -> tuple[str, object | None]:
        """Attempt bounded join outside M and revalidate identity under M.

        Returns (status, anchor_key_to_drop):
            status in ("joined", "timeout", "error", "identity_changed")
        """
        thread = prior_ticket.thread
        if thread is None:
            return "error", None
        if thread is threading.current_thread():
            return "error", None

        rem = 0.0 if zero_budget else max(0.0, deadline - self._ops.monotonic())
        try:
            thread.join(timeout=rem)
            still_alive = thread.is_alive()
        except Exception:
            return "error", None

        if still_alive:
            return "timeout", None

        drop_key: object | None = None
        self._lock.acquire()
        try:
            if self._current_ticket is not prior_ticket:
                return "identity_changed", None
            if not prior_ticket.joined:
                prior_ticket.joined = True
                if reconcile_denied and prior_ticket.generation.phase == "START_FAILED":
                    prior_ticket.generation.phase = "CLOSED"
                if not prior_ticket.anchor_dropped:
                    prior_ticket.anchor_dropped = True
                    drop_key = prior_ticket.anchor_key
                self._notify_locked()
            return "joined", drop_key
        finally:
            self._lock.release()

    # ── Facade: startup (Sections A1, A2, H, H1) ────────────────────────────

    def startup(self, _grant: StartupGrant | None = None) -> None:
        """Verify Local host contract, acquire root lock, check residue, and run live startup probe."""
        self._startup_facade(run_probe=True, grant=_grant)

    def _startup_for_test(self, *, run_probe: bool = True, _grant: StartupGrant | None = None) -> None:
        """Private test harness seam allowing synthetic tests to skip the live probe when needed."""
        self._startup_facade(run_probe=run_probe, grant=_grant)

    def _startup_facade(self, *, run_probe: bool, grant: StartupGrant | None) -> None:
        self._facade_guard()
        env_snapshot = dict(os.environ) if self._explicit_environ is None else dict(self._explicit_environ)
        if not scan_ocr_opt_in_requested(env_snapshot):
            raise ScanOCRDisabledError("First-class OCR is disabled", reason="opt_in_absent")
        ok_rt, rt_reason = check_linux_primitives()
        if not ok_rt:
            raise ScanOCRContainmentUnavailableError("Host runtime unsupported", reason=rt_reason)

        join_deadline: float | None = None

        while True:
            self._sample_owner_liveness_fallback()

            # Inspect existing state under M before allocating an anchor or owner candidate.
            need_join_ticket: _OwnerTicket | None = None
            need_reconcile_denied = False
            self._lock.acquire()
            try:
                cur_gen = self._current_generation
                cur_ticket = self._current_ticket
                if self._owner_dead:
                    raise self._prebuilt_owner_dead
                if self._first_fault is not None:
                    raise ScanOCRContainmentUnavailableError("Containment latched", reason=self._first_fault)
                if cur_gen is not None and cur_ticket is not None:
                    if cur_gen.phase == "START_FAILED":
                        if not cur_ticket.denied_exited:
                            raise ScanOCRContainmentUnavailableError(
                                "Ambiguous bootstrap pending owner exit", reason="bootstrap_ambiguous",
                            )
                        need_join_ticket = cur_ticket
                        need_reconcile_denied = True
                    elif cur_gen.phase == "OPEN" and not self._has_shutdown_or_revocation_locked(cur_gen):
                        return  # Idempotent success; grant remains unbound.
                    elif cur_gen.phase in ("OPEN", "CLOSING"):
                        raise ScanOCRContainmentUnavailableError("Containment shutdown in progress", reason="shutdown_pending")
                    elif cur_gen.phase == "START":
                        if self._has_shutdown_or_revocation_locked(cur_gen):
                            raise ScanOCRContainmentUnavailableError("Containment shutdown in progress", reason="shutdown_pending")
                        raise ScanOCRContainmentUnavailableError("Startup already in progress", reason="startup_in_progress")
                    elif cur_gen.phase == "CLOSED":
                        if not cur_ticket.no_launch_certified and not cur_ticket.joined:
                            need_join_ticket = cur_ticket
                            need_reconcile_denied = False
            finally:
                self._lock.release()

            if need_join_ticket is not None:
                if join_deadline is None:
                    join_deadline = self._ops.monotonic() + STARTUP_JOIN_BUDGET_SECONDS
                status, drop_key = self._try_join_ticket(
                    need_join_ticket,
                    deadline=join_deadline,
                    zero_budget=False,
                    reconcile_denied=need_reconcile_denied,
                )
                if drop_key is not None:
                    _drop_anchor(drop_key)
                if need_reconcile_denied:
                    # A1: a startup call performing/attempting denied reconciliation returns U("bootstrap_ambiguous").
                    raise ScanOCRContainmentUnavailableError(
                        "Bootstrap ambiguity reconciled; retry startup", reason="bootstrap_ambiguous",
                    )
                if status == "error":
                    raise ScanOCRContainmentUnavailableError("Prior owner join unverified", reason="owner_join_unverified")
                if status == "timeout":
                    raise ScanOCRContainmentUnavailableError("Prior owner join timed out", reason="owner_join_timeout")
                # status == "joined" or "identity_changed": loop to recheck state and grant under M.
                continue

            # Candidate fresh Start: arm unpublished-candidate unwind BEFORE anchor reservation (A / A08).
            anchor_key: object | None = None
            published = False
            gen: _GenerationRecord | None = None
            ticket: _OwnerTicket | None = None
            reloop = False
            try:
                anchor_key = object()
                _reserve_anchor(anchor_key, self)
                self._fire_site("startup_post_anchor_preconstruct")
                startup_req = _StartupRequest()
                fd_slots = QualificationFdSlots.create()
                gen = _GenerationRecord(
                    epoch=0,
                    environ_snapshot=env_snapshot,
                    run_probe=run_probe,
                    grant=grant,
                    startup_req=startup_req,
                    fd_slots=fd_slots,
                )
                ticket = _OwnerTicket(anchor_key=anchor_key, generation=gen)
                thread = threading.Thread(
                    target=self._owner_thread_entry,
                    args=(ticket,),
                    name="scan-ocr-owner",
                    daemon=True,
                )
                ticket.thread = thread
                self._fire_site("startup_before_reserve")

                self._lock.acquire()
                try:
                    if self._owner_dead:
                        raise self._prebuilt_owner_dead
                    if self._first_fault is not None:
                        raise ScanOCRContainmentUnavailableError("Containment latched", reason=self._first_fault)
                    if grant is not None and (grant.revoked or grant.bound):
                        raise ScanOCRContainmentUnavailableError("Startup grant revoked", reason="startup_revoked")

                    cur_gen = self._current_generation
                    cur_ticket = self._current_ticket
                    if cur_gen is not None and cur_ticket is not None:
                        if cur_gen.phase == "OPEN" and not self._has_shutdown_or_revocation_locked(cur_gen):
                            return  # Lost race to healthy Open -> idempotent success, unpublished anchor dropped in finally.
                        if cur_gen.phase == "START_FAILED":
                            if cur_ticket.denied_exited:
                                reloop = True
                            else:
                                raise ScanOCRContainmentUnavailableError("Ambiguous bootstrap", reason="bootstrap_ambiguous")
                        elif cur_gen.phase == "START":
                            if self._has_shutdown_or_revocation_locked(cur_gen):
                                raise ScanOCRContainmentUnavailableError("Shutdown in progress", reason="shutdown_pending")
                            raise ScanOCRContainmentUnavailableError("Startup in progress", reason="startup_in_progress")
                        elif cur_gen.phase in ("OPEN", "CLOSING"):
                            raise ScanOCRContainmentUnavailableError("Shutdown in progress", reason="shutdown_pending")
                        elif cur_gen.phase == "CLOSED" and not cur_ticket.no_launch_certified and not cur_ticket.joined:
                            reloop = True

                    if not reloop:
                        self._epoch += 1
                        gen.epoch = self._epoch
                        self._current_generation = gen
                        self._current_ticket = ticket
                        if grant is not None:
                            grant.bound = True
                            grant.bound_generation = gen
                            grant.bound_ticket = ticket
                        published = True
                        self._notify_locked()
                finally:
                    self._lock.release()
            finally:
                if not published and anchor_key is not None:
                    _drop_anchor(anchor_key)

            if reloop:
                continue
            break

        assert gen is not None and ticket is not None and ticket.thread is not None

        # Winning launcher launches the exact Thread outside M and handles A1 bootstrap outcomes.
        self._launch_owner_ticket(gen, ticket)
        self._observe_startup_req(gen, ticket)

    def _publish_failed_launch(
        self, gen: _GenerationRecord, ticket: _OwnerTicket, native_refusal: bool,
    ) -> BaseException:
        drop_key = None
        request = gen.startup_req
        self._lock.acquire()
        try:
            if not ticket.launch_invoked or (native_refusal and not ticket.entry_acked):
                ticket.no_launch_certified = True
                gen.phase = "CLOSED"
                request.error = request.prebuilt_no_launch
                if not ticket.anchor_dropped:
                    ticket.anchor_dropped = True
                    drop_key = ticket.anchor_key
            else:
                ticket.denied = True
                gen.phase = "START_FAILED"
                request.error = request.prebuilt_ambiguous
            request.ok = False
            request.done = True
            self._notify_locked()
        finally:
            self._lock.release()
        _drop_anchor(drop_key)
        return request.error

    def _launch_owner_ticket(self, gen: _GenerationRecord, ticket: _OwnerTicket) -> None:
        thread = ticket.thread
        assert thread is not None
        qualified_start = False
        try:
            self._fire_site("startup_before_thread_start")
            start_fn = self._ops.thread_start if self._ops.thread_start is not None else threading.Thread.start
            qualified_start = (
                type(thread) is threading.Thread
                and (
                    (start_fn is _STDLIB_THREAD_START and check_cpython_thread_start_qualified())
                    or self._certify_thread_start_for_test
                )
                and not getattr(thread, "_started").is_set()
            )
            ticket.launch_invoked = True
            start_fn(thread)
        except BaseException as exc:
            native_refusal = qualified_start and type(exc) is RuntimeError and exc.args == ("can't start new thread",)
            raise self._publish_failed_launch(gen, ticket, native_refusal)

        try:
            self._fire_site("startup_after_thread_start_return")
        except BaseException:
            pass

        self._lock.acquire()
        try:
            ticket.start_returned = True
            if ticket.entry_acked and not ticket.denied:
                ticket.authorized = True
            self._notify_locked()
        finally:
            self._lock.release()

    def _observe_startup_req(self, gen: _GenerationRecord, ticket: _OwnerTicket) -> None:
        while True:
            self._sample_owner_liveness_fallback(ticket)
            need_sleep = False
            self._lock.acquire()
            try:
                if gen.startup_req.done:
                    if gen.startup_req.ok:
                        return
                    raise gen.startup_req.error or gen.startup_req.prebuilt_owner_dead
                try:
                    self._cond.wait(timeout=_WAIT_SLICE_SECONDS)
                except MemoryError:
                    if gen.startup_req.done:
                        if gen.startup_req.ok:
                            return
                        raise gen.startup_req.error or gen.startup_req.prebuilt_owner_dead
                    need_sleep = True
            finally:
                self._lock.release()
            if need_sleep:
                _sleep_poll(_WAIT_SLICE_SECONDS)

    # ── Facade: shutdown (Sections A, A1, A2, H) ────────────────────────────

    def shutdown(self, *, timeout_s: float = 5.0, _grant: StartupGrant | None = None) -> bool:
        """Close admission, publish generation-scoped shutdown intent, and wait for Closed + join."""
        self._facade_guard()
        eff_timeout = _validate_timeout_s(timeout_s)
        zero_budget = eff_timeout == 0.0
        start_ts = self._ops.monotonic()
        deadline = start_ts + eff_timeout

        # Acquire M BEFORE reading _grant.bound (A2 / MAJOR 1(a) / A05).
        self._lock.acquire()
        try:
            if _grant is not None:
                if not _grant.bound:
                    return True
                target_gen: _GenerationRecord | None = _grant.bound_generation
                target_ticket: _OwnerTicket | None = _grant.bound_ticket
            else:
                target_gen = self._current_generation
                target_ticket = self._current_ticket
            if target_gen is None or target_ticket is None:
                return True

            # Only publish intent onto target_gen when it is still the active/current generation.
            if target_gen is self._current_generation and target_gen.phase in ("START", "OPEN", "CLOSING"):
                if not target_gen.shutdown_intent:
                    target_gen.shutdown_intent = True
                    target_gen.shutdown_intent_ts = start_ts
                if target_gen.phase == "OPEN":
                    target_gen.phase = "CLOSING"
                self._notify_locked()
        finally:
            self._lock.release()

        while True:
            self._sample_owner_liveness_fallback(target_ticket)
            action = "wait"
            need_sleep = False
            sleep_s = _WAIT_SLICE_SECONDS

            self._lock.acquire()
            try:
                if target_gen.phase == "CLOSED":
                    if target_ticket.no_launch_certified or target_ticket.joined:
                        return True
                    action = "join_closed"
                elif target_gen.phase == "START_FAILED":
                    if not target_ticket.denied_exited:
                        return False
                    action = "join_denied"
                elif self._owner_dead and target_ticket is self._current_ticket and not target_ticket.expected_exit:
                    return False
                elif target_gen.unresolved_custody:
                    return False
                elif zero_budget:
                    return False
                else:
                    action = "wait"
            finally:
                self._lock.release()

            if action in ("join_closed", "join_denied"):
                status, drop_key = self._try_join_ticket(
                    target_ticket,
                    deadline=deadline,
                    zero_budget=zero_budget,
                    reconcile_denied=(action == "join_denied"),
                )
                if drop_key is not None:
                    _drop_anchor(drop_key)
                if status == "joined":
                    return True
                if status == "identity_changed":
                    self._lock.acquire()
                    try:
                        return bool(target_ticket.joined or target_ticket.no_launch_certified)
                    finally:
                        self._lock.release()
                if status in ("error", "timeout"):
                    return False
                if zero_budget or self._ops.monotonic() >= deadline:
                    return False
                continue

            now = self._ops.monotonic()
            rem = deadline - now
            if rem <= 0.0:
                return False
            wait_s = min(_WAIT_SLICE_SECONDS, rem)
            self._lock.acquire()
            try:
                if (
                    target_gen.phase in ("CLOSED", "START_FAILED")
                    or target_gen.unresolved_custody
                    or (self._owner_dead and target_ticket is self._current_ticket and not target_ticket.expected_exit)
                ):
                    continue
                try:
                    self._cond.wait(timeout=wait_s)
                except MemoryError:
                    need_sleep = True
                    sleep_s = wait_s
            finally:
                self._lock.release()
            if need_sleep:
                _sleep_poll(sleep_s)

    # ── Facade: run_job (Sections B, H) ─────────────────────────────────────

    def run_job(
        self,
        kind: str,
        payload: dict[str, Any],
        *,
        cancel_token: ScanCancelToken | None = None,
        timeout_s: float | None = None,
        lease_ref: Any = None,
        candidate_reservation_ref: Any = None,
    ) -> ScanJobOutcome:
        """Run one allowlisted scan job through the persistent owner thread."""
        return self._run_job_facade(
            kind,
            payload,
            cancel_token=cancel_token,
            timeout_s=timeout_s,
            memory_limit_bytes=None,
            worker_entry=None,
            on_poll=None,
            lease_ref=lease_ref,
            candidate_reservation_ref=candidate_reservation_ref,
        )

    def _run_job_for_test(
        self,
        kind: str,
        payload: dict[str, Any],
        *,
        cancel_token: ScanCancelToken | None = None,
        timeout_s: float | None = None,
        memory_limit_bytes: int | None = None,
        worker_entry: str | None = None,
        on_poll: Callable[[int, GroupCensus], None] | None = None,
    ) -> ScanJobOutcome:
        """Private test harness seam exposing synthetic entry/poll/limit overrides."""
        return self._run_job_facade(
            kind,
            payload,
            cancel_token=cancel_token,
            timeout_s=timeout_s,
            memory_limit_bytes=memory_limit_bytes,
            worker_entry=worker_entry,
            on_poll=on_poll,
            lease_ref=None,
            candidate_reservation_ref=None,
        )

    def _run_job_facade(
        self,
        kind: str,
        payload: dict[str, Any],
        *,
        cancel_token: ScanCancelToken | None,
        timeout_s: float | None,
        memory_limit_bytes: int | None,
        worker_entry: str | None,
        on_poll: Callable[[int, GroupCensus], None] | None,
        lease_ref: Any,
        candidate_reservation_ref: Any,
    ) -> ScanJobOutcome:
        self._facade_guard()
        env_check = os.environ if self._explicit_environ is None else self._explicit_environ
        if not scan_ocr_opt_in_requested(env_check):
            raise ScanOCRDisabledError("First-class OCR is disabled", reason="opt_in_absent")
        envelope = SCAN_JOB_ENVELOPES.get(kind)
        if envelope is None:
            raise ValueError(f"Unsupported scan job kind: {kind!r}")
        eff_timeout_s = COMPARISON_TIMEOUT_SECONDS if timeout_s is None else _validate_timeout_s(timeout_s)
        if memory_limit_bytes is None:
            eff_mem = MAX_WORKER_MEMORY_BYTES
        else:
            if type(memory_limit_bytes) is bool or type(memory_limit_bytes) is not int or memory_limit_bytes <= 0:
                raise ValueError("memory_limit_bytes must be a positive integer")
            eff_mem = memory_limit_bytes
        token = cancel_token or ScanCancelToken()
        if token.is_cancelled():
            raise ScanOCRCancelledError("Cancelled before admission")

        sub_ts = self._ops.monotonic()
        job = _JobRecord(
            generation=None,
            kind=kind,
            payload=dict(payload),
            envelope=envelope,
            token=token,
            timeout_s=eff_timeout_s,
            eff_mem=eff_mem,
            submission_ts=sub_ts,
            worker_entry=worker_entry,
            on_poll=on_poll,
            lease_ref=lease_ref,
            candidate_reservation_ref=candidate_reservation_ref,
        )

        self._sample_owner_liveness_fallback()
        target_ticket: _OwnerTicket | None = None

        self._lock.acquire()
        try:
            if self._owner_dead:
                raise self._prebuilt_owner_dead
            if self._first_fault is not None:
                raise ScanOCRContainmentUnavailableError("Containment latched", reason=self._first_fault)
            cur_gen = self._current_generation
            cur_ticket = self._current_ticket
            if cur_gen is None or cur_ticket is None or cur_gen.phase == "CLOSED":
                raise ScanOCRContainmentUnavailableError("Containment unavailable", reason="not_ready")
            if cur_gen.phase == "START_FAILED":
                raise ScanOCRContainmentUnavailableError("Ambiguous bootstrap", reason="bootstrap_ambiguous")
            if cur_gen.phase == "START":
                if self._has_shutdown_or_revocation_locked(cur_gen):
                    raise ScanOCRContainmentUnavailableError("Shutdown in progress", reason="shutdown_pending")
                raise ScanOCRContainmentUnavailableError("Containment starting", reason="not_ready")
            if cur_gen.phase == "CLOSING" or self._has_shutdown_or_revocation_locked(cur_gen):
                raise ScanOCRContainmentUnavailableError("Shutdown in progress", reason="shutdown_pending")
            if cur_gen.phase != "OPEN":
                raise ScanOCRContainmentUnavailableError("Containment unavailable", reason="not_ready")
            if self._request_slot is not None:
                raise WorkerBusyError()
            job.generation = cur_gen
            job.phase = "QUEUED"
            self._request_slot = job
            target_ticket = cur_ticket
            self._notify_locked()
        finally:
            self._lock.release()

        while True:
            self._sample_owner_liveness_fallback(target_ticket)
            need_sleep = False
            self._lock.acquire()
            try:
                if job.done:
                    if job.error is not None:
                        raise job.error
                    assert job.outcome is not None
                    return job.outcome
                try:
                    self._cond.wait(timeout=_WAIT_SLICE_SECONDS)
                except MemoryError:
                    if job.done:
                        if job.error is not None:
                            raise job.error
                        assert job.outcome is not None
                        return job.outcome
                    need_sleep = True
            finally:
                self._lock.release()
            if need_sleep:
                _sleep_poll(_WAIT_SLICE_SECONDS)

    # ── Owner thread entry, bootstrap handshake, idle loop, and retirement ──

    def _owner_thread_entry(self, ticket: _OwnerTicket) -> None:
        ticket.owner_ident = threading.get_ident()
        self._lock.acquire()
        try:
            ticket.entry_acked = True
            if ticket.start_returned and not ticket.denied:
                ticket.authorized = True
            self._notify_locked()
        finally:
            self._lock.release()

        # Wait in 25ms slices for start_returned authorization or denial.
        while True:
            need_sleep = False
            self._lock.acquire()
            try:
                if ticket.denied:
                    ticket.owner_ident = None
                    ticket.denied_exited = True
                    self._notify_locked()
                    return
                if ticket.authorized:
                    break
                try:
                    self._cond.wait(timeout=_WAIT_SLICE_SECONDS)
                except MemoryError:
                    if ticket.denied:
                        ticket.owner_ident = None
                        ticket.denied_exited = True
                        self._notify_locked()
                        return
                    if ticket.authorized:
                        break
                    need_sleep = True
            finally:
                self._lock.release()
            if need_sleep:
                _sleep_poll(_WAIT_SLICE_SECONDS)

        gen = ticket.generation
        try:
            opened = self._owner_run_startup(gen, ticket)
            if not opened:
                return
            self._owner_serve_loop(gen, ticket)
            if not ticket.expected_exit:
                self._owner_retire_generation(gen, ticket)
        except BaseException:
            # Abnormal owner exit: fall through to finally (publishes owner_dead unless expected_exit),
            # then terminate the thread cleanly so kernel PR_SET_PDEATHSIG fires without excepthook noise.
            pass
        finally:
            # Clear live owner_ident so OS pthread-id reuse after thread exit can never false-match owner_reentrant.
            ticket.owner_ident = None
            # A1: once expected_exit is committed atomically with Closed, skip M completely.
            if not ticket.expected_exit and not self._suppress_owner_finally_for_test:
                self._lock.acquire()
                try:
                    self._publish_owner_dead_locked(gen)
                finally:
                    self._lock.release()

    def _owner_check_stop_intent(self, gen: _GenerationRecord, pre_ts: float) -> tuple[bool, str | None, float | None]:
        revoked = False
        if gen.grant is not None:
            revoked = gen.revocation_tracker.observe(gen.grant.revoked, pre_ts, pre_ts)
        self._lock.acquire()
        try:
            shut = gen.shutdown_intent
            shut_ts = gen.shutdown_intent_ts
        finally:
            self._lock.release()
        if shut and revoked:
            r_ts = gen.revocation_tracker.origin_ts
            if shut_ts is not None and (r_ts is None or shut_ts <= r_ts):
                return True, "shutdown_pending", shut_ts
            return True, "startup_revoked", r_ts
        if shut:
            return True, "shutdown_pending", shut_ts
        if revoked:
            return True, "startup_revoked", gen.revocation_tracker.origin_ts
        return False, None, None

    def _owner_run_startup(self, gen: _GenerationRecord, ticket: _OwnerTicket) -> bool:
        startup_err: BaseException | None = None
        ops = self._ops
        try:
            stopped, stop_reason, _ = self._owner_check_stop_intent(gen, ops.monotonic())
            if stopped:
                startup_err = gen.startup_req.prebuilt_revoked if stop_reason == "startup_revoked" else gen.startup_req.prebuilt_shutdown
                self._owner_retire_generation(gen, ticket, startup_error=startup_err)
                return False

            pf = verify_local_host_contract(
                environ=gen.environ_snapshot,
                mountinfo_path=self._mountinfo_path,
                swaps_path=self._swaps_path,
                core_pattern_path=self._core_pattern_path,
                slots=gen.fd_slots,
                close_fn=ops.close,
                sigaction_check=ops.sigaction_check,
                fault_hook=self._fire_site,
            )
            gen.active_swap = pf.active_swap
            gen.core_pattern_external = pf.core_pattern_external
            if not pf.ok or gen.fd_slots.root_fd.fd < 0 or gen.fd_slots.proc_fd.fd < 0:
                startup_err = ScanOCRContainmentUnavailableError("Host contract failed", reason=pf.reason)
                self._owner_retire_generation(gen, ticket, startup_error=startup_err)
                return False

            gen.sigchld_qualified = True
            gen.root_path = gen.environ_snapshot["OCR_FIRST_CLASS_TMP_ROOT"]
            gen.root_dev = pf.root_dev
            gen.root_ino = pf.root_ino
            gen.root_mnt_id = pf.root_mnt_id
            gen.proc_dev = pf.proc_dev
            gen.proc_mnt_id = pf.proc_mnt_id
            gen.pdfium_python = pf.pdfium_python
            gen.tesseract_binary = pf.tesseract_binary
            gen.tessdata_prefix = pf.tessdata_prefix

            stopped, stop_reason, _ = self._owner_check_stop_intent(gen, ops.monotonic())
            if stopped:
                startup_err = gen.startup_req.prebuilt_revoked if stop_reason == "startup_revoked" else gen.startup_req.prebuilt_shutdown
                self._owner_retire_generation(gen, ticket, startup_error=startup_err)
                return False

            self._owner_acquire_root_lock(gen)

            stopped, stop_reason, _ = self._owner_check_stop_intent(gen, ops.monotonic())
            if stopped:
                startup_err = gen.startup_req.prebuilt_revoked if stop_reason == "startup_revoked" else gen.startup_req.prebuilt_shutdown
                self._owner_retire_generation(gen, ticket, startup_error=startup_err)
                return False

            residue = [e for e in os.listdir(gen.fd_slots.root_fd.fd) if e != _ROOT_LOCK_NAME]
            if residue:
                self._record_first_fault_owner("startup_residue")
                self._project_quarantine_owner("startup-residue", "startup_residue", 0, len(residue), "startup_blocked")
                startup_err = self._fault_error("startup_residue", gen.startup_req.prebuilt_oom)
                self._owner_retire_generation(gen, ticket, startup_error=startup_err)
                return False

            if gen.run_probe:
                probe_err = self._owner_run_startup_probe(gen, ticket)
                if probe_err is not None:
                    self._owner_retire_generation(gen, ticket, startup_error=probe_err)
                    return False

            self._fire_site("startup_before_open_commit")
            fd_fault = gen.fd_slots.custody_fault()
            if fd_fault is not None:
                self._record_first_fault_owner(fd_fault)

            # Commit Open atomically under M only if healthy and all intent/revocation flags are clear.
            now_open = ops.monotonic()
            revoked_now = gen.grant is not None and gen.revocation_tracker.observe(gen.grant.revoked, now_open, now_open)
            self._lock.acquire()
            try:
                if self._first_fault is not None:
                    startup_err = self._fault_error(self._first_fault, gen.startup_req.prebuilt_oom)
                    gen.phase = "CLOSING"
                elif gen.shutdown_intent:
                    startup_err = gen.startup_req.prebuilt_shutdown
                    gen.phase = "CLOSING"
                elif revoked_now or (gen.grant is not None and gen.grant.revoked):
                    startup_err = gen.startup_req.prebuilt_revoked
                    gen.phase = "CLOSING"
                else:
                    gen.phase = "OPEN"
                    gen.startup_req.ok = True
                    gen.startup_req.done = True
                    self._notify_locked()
                    return True
            finally:
                self._lock.release()
            self._owner_retire_generation(gen, ticket, startup_error=startup_err)
            return False
        except ScanOCRContainmentUnavailableError as exc:
            self._owner_retire_generation(gen, ticket, startup_error=exc)
            return False
        except WorkerBusyError as exc:
            self._owner_retire_generation(gen, ticket, startup_error=exc)
            return False
        except MemoryError:
            self._owner_retire_generation(gen, ticket, startup_error=gen.startup_req.prebuilt_oom)
            return False
        except Exception as exc:
            startup_err = gen.startup_req.prebuilt_oom
            reason = "startup_exception"
            try:
                reason = f"startup_exception:{type(exc).__name__}"
                startup_err = self._fault_error(reason, startup_err)
            except MemoryError:
                pass
            if gen.sigchld_qualified and gen.flock_acquired:
                self._record_first_fault_owner(reason)
            self._owner_retire_generation(gen, ticket, startup_error=startup_err)
            return False

    def _owner_acquire_root_lock(self, gen: _GenerationRecord) -> None:
        assert gen.fd_slots.root_fd.fd >= 0 and gen.root_dev is not None
        uid = os.geteuid()
        lock_slot = gen.fd_slots.lock_fd
        self._fire_site("startup_before_lock_open")
        try:
            open_fd_into_slot(
                lock_slot,
                _ROOT_LOCK_NAME,
                os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC,
                0o600,
                dir_fd=gen.fd_slots.root_fd.fd,
            )
        except OSError as exc:
            raise ScanOCRContainmentUnavailableError("Unable to open root lock", reason="root_lock_open_failed") from exc
        self._fire_site("startup_after_lock_open")
        lst = os.fstat(lock_slot.fd)
        if not _stat_ok(lst, is_dir=False, uid=uid, mode=0o600, dev=gen.root_dev, nlink=1):
            raise ScanOCRContainmentUnavailableError("Root lock identity invalid", reason="root_lock_invalid")
        try:
            fcntl.flock(lock_slot.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as exc:
            raise ScanOCRContainmentUnavailableError("Root lock contended", reason="root_lock_contention") from exc
        gen.flock_acquired = True
        self._fire_site("startup_after_flock")
        chk = os.lstat(_ROOT_LOCK_NAME, dir_fd=gen.fd_slots.root_fd.fd)
        if (chk.st_dev, chk.st_ino) != (lst.st_dev, lst.st_ino):
            raise ScanOCRContainmentUnavailableError("Root lock replaced", reason="root_lock_replaced")

    def _owner_run_startup_probe(self, gen: _GenerationRecord, ticket: _OwnerTicket) -> BaseException | None:
        seen: dict[str, Any] = {"both": False, "child_pid": None}
        probe_job = _JobRecord(
            generation=gen,
            kind="startup_probe",
            payload={},
            envelope=SCAN_JOB_ENVELOPES["startup_probe"],
            token=ScanCancelToken(),
            timeout_s=min(5.0, COMPARISON_TIMEOUT_SECONDS),
            eff_mem=MAX_WORKER_MEMORY_BYTES,
            submission_ts=self._ops.monotonic(),
            is_probe=True,
        )

        def _probe_poll(wpid: int, census: GroupCensus, scratch: FlatJobScratch, known_members: dict[int, int | None]) -> None:
            if seen["child_pid"] is None:
                st_bytes, st_err = _read_pinned_bounded(scratch, "status.json", SCAN_STATUS_MAX_BYTES)
                if st_err is None and st_bytes:
                    try:
                        parsed = parse_strict_json_bytes(st_bytes)
                        cpid = validate_probe_status_payload(parsed, leader_pid=wpid)
                        seen["child_pid"] = cpid
                        known_members.setdefault(cpid, None)
                    except (UnicodeDecodeError, UnicodeEncodeError, ValueError):
                        # Incomplete snapshot remains pending within probe budget; final invalid evidence fails startup.
                        pass
            target_cpid = seen["child_pid"]
            if target_cpid is not None and wpid in census.live_members and target_cpid in census.live_members:
                # Verify child is in the leader's expected session when session evidence is available.
                sess_map = dict(census.member_sessions)
                if (not sess_map) or (sess_map.get(wpid) == wpid and sess_map.get(target_cpid) == wpid):
                    seen["both"] = True
                    probe_job.probe_stop_requested = True
                    if probe_job.probe_stop_ts is None:
                        probe_job.probe_stop_ts = self._ops.monotonic()

        probe_job.probe_observer = _probe_poll
        gen.active_job = probe_job
        self._owner_execute_job(gen, ticket, probe_job, commit_to_facade=False)
        gen.active_job = None

        # Check H1 startup probe disposition precedence.
        if self._first_fault is not None:
            return ScanOCRContainmentUnavailableError("Startup probe fault", reason=self._first_fault)
        if isinstance(probe_job.error, WorkerBusyError):
            return probe_job.error
        if probe_job.error is not None:
            if isinstance(probe_job.error, ScanOCRCancelledError):
                stopped, stop_reason, _ = self._owner_check_stop_intent(gen, self._ops.monotonic())
                if stopped and not seen["both"]:
                    return gen.startup_req.prebuilt_revoked if stop_reason == "startup_revoked" else gen.startup_req.prebuilt_shutdown
                if seen["both"]:
                    return None
                self._record_first_fault_owner("startup_probe_incomplete")
                return ScanOCRContainmentUnavailableError("Startup probe incomplete", reason="startup_probe_incomplete")
            if isinstance(probe_job.error, ScanOCRContainmentUnavailableError):
                if probe_job.error.reason in ("startup_revoked", "shutdown_pending", "parent_memory_error"):
                    return probe_job.error
                self._record_first_fault_owner(probe_job.error.reason or "startup_probe_failed")
                return probe_job.error
            self._record_first_fault_owner("startup_probe_failed")
            return ScanOCRContainmentUnavailableError("Startup probe failed", reason="startup_probe_failed")
        self._record_first_fault_owner("startup_probe_unexpected_success")
        return ScanOCRContainmentUnavailableError("Startup probe exited unexpectedly", reason="startup_probe_unexpected_success")

    def _owner_serve_loop(self, gen: _GenerationRecord, ticket: _OwnerTicket) -> None:
        while True:
            try:
                pre_ts = self._ops.monotonic()
                if gen.grant is not None:
                    gen.revocation_tracker.observe(gen.grant.revoked, pre_ts, pre_ts)
            except MemoryError:
                pass
            job_to_run: _JobRecord | None = None
            need_sleep = False

            self._lock.acquire()
            try:
                closing = (
                    self._first_fault is not None
                    or gen.phase != "OPEN"
                    or gen.shutdown_intent
                    or (gen.grant is not None and gen.grant.revoked)
                )
                if closing:
                    if gen.phase == "OPEN":
                        gen.phase = "CLOSING"
                    # Reject any still-Queued job under M BEFORE touching shared permit, quota, or scratch (H).
                    if self._request_slot is not None and self._request_slot.phase == "QUEUED":
                        qjob = self._request_slot
                        qjob.phase = "COMMITTED"
                        if self._first_fault is not None:
                            qjob.error = qjob.prebuilt_unavailable
                        else:
                            qjob.error = qjob.prebuilt_shutdown
                        qjob.done = True
                        self._request_slot = None
                        self._notify_locked()
                    return

                if self._request_slot is not None and self._request_slot.phase == "QUEUED":
                    qjob = self._request_slot
                    # Shutdown wins against still-Queued cancel; here closing is False, so check token cancel.
                    if qjob.token.is_cancelled():
                        qjob.phase = "COMMITTED"
                        qjob.error = qjob.prebuilt_cancelled
                        qjob.done = True
                        self._request_slot = None
                        self._notify_locked()
                        continue
                    qjob.phase = "ADMITTING"
                    gen.active_job = qjob
                    job_to_run = qjob
                else:
                    try:
                        self._cond.wait(timeout=_WAIT_SLICE_SECONDS)
                    except MemoryError:
                        need_sleep = True
            finally:
                self._lock.release()

            if need_sleep:
                _sleep_poll(_WAIT_SLICE_SECONDS)
                continue

            if job_to_run is not None:
                self._owner_execute_job(gen, ticket, job_to_run, commit_to_facade=True)
                if ticket.expected_exit or gen.phase in ("CLOSED", "CLOSING"):
                    return

    # ── Owner: job execution & single settlement unwind (Sections B–I) ──────

    def _effective_ops(self, gen: _GenerationRecord) -> OsOps:
        base = self._ops
        pfd = gen.fd_slots.proc_fd.fd
        pdev = gen.proc_dev
        if pfd < 0:
            return base
        close_fn = base.close

        def proc_read_pin() -> FdSlot:
            pin = gen.fd_slots.proc_read_fd
            # A late Linux errno retires the original FD. Preserve its receipt
            # while using a separate slot to obtain any remaining process proof.
            if pin.custody_fault() is not None and pin.unresolved_custody_fault() is None:
                return gen.fd_slots.proc_read_recovery_fd
            return pin

        return OsOps(
            monotonic=base.monotonic,
            posix_spawn=base.posix_spawn,
            killpg=base.killpg,
            kill=base.kill,
            waitid=base.waitid,
            waitpid=base.waitpid,
            list_proc=(lambda fd=pfd: os.listdir(fd)) if base.list_proc is _default_list_proc else base.list_proc,
            read_proc_stat=(
                (lambda pid, fd=pfd, dv=pdev, cf=close_fn: _read_proc_stat_via_fd(fd, dv, pid, proc_read_pin(), cf))
                if base.read_proc_stat is _default_read_proc_stat
                else base.read_proc_stat
            ),
            stat_proc_pid=(
                (lambda pid, fd=pfd: os.stat(str(pid), dir_fd=fd, follow_symlinks=False))
                if base.stat_proc_pid is _default_stat_proc_pid
                else base.stat_proc_pid
            ),
            read_rss=(
                (lambda pid, fd=pfd, dv=pdev, cf=close_fn: _read_rss_via_fd(fd, dv, pid, proc_read_pin(), cf))
                if base.read_rss is _read_posix_rss_bytes
                else base.read_rss
            ),
            unlink=base.unlink,
            rmdir=base.rmdir,
            census_group=base.census_group,
            close=close_fn,
            sigaction_check=base.sigaction_check,
            fault_hook=base.fault_hook,
            thread_start=base.thread_start,
        )

    def _acquire_with_clock(self, ops: OsOps) -> float:
        """Return with M held and a sample taken immediately before an uncontended acquisition."""
        while True:
            now = ops.monotonic()
            if self._lock.acquire(blocking=False):
                return now
            self._lock.acquire()
            self._lock.release()

    def _job_block_reason_locked(
        self, gen: _GenerationRecord, job: _JobRecord, deadline: float | None, now: float,
    ) -> str | None:
        expired = deadline is not None and now >= deadline
        if expired:
            self._update_stop_origin(job, deadline)
        if gen.shutdown_intent:
            self._update_stop_origin(job, gen.shutdown_intent_ts)
        revoked = gen.grant is not None and gen.revocation_tracker.observe(gen.grant.revoked, now, job.submission_ts)
        if revoked:
            self._update_stop_origin(job, gen.revocation_tracker.origin_ts)
        cancelled = job.token_tracker.observe(job.token.is_cancelled(), now, job.submission_ts)
        if cancelled:
            self._update_stop_origin(job, job.token_tracker.origin_ts)
        if job.probe_stop_requested:
            self._update_stop_origin(job, job.probe_stop_ts)
        if self._first_fault is not None or self._owner_dead:
            return "fault"
        if self._current_generation is not gen:
            return "shutdown_pending"
        if gen.shutdown_intent or revoked or cancelled or job.probe_stop_requested:
            return "cancelled"
        return "timeout" if expired else None

    def _checkpoint_decision(
        self, gen: _GenerationRecord, job: _JobRecord, deadline: float | None, ops: OsOps,
    ) -> tuple[bool, str | None, float]:
        now = self._acquire_with_clock(ops)
        try:
            reason = self._job_block_reason_locked(gen, job, deadline, now)
        finally:
            self._lock.release()
        return reason is None, reason, now

    @staticmethod
    def _update_stop_origin(job: _JobRecord, ts: float | None) -> None:
        if ts is None:
            return
        if job.stop_origin_ts is None or ts < job.stop_origin_ts:
            job.stop_origin_ts = ts

    def _owner_execute_job(
        self,
        gen: _GenerationRecord,
        ticket: _OwnerTicket,
        job: _JobRecord,
        *,
        commit_to_facade: bool,
    ) -> None:
        ops = self._ops
        envelope = job.envelope
        provisional_outcome: ScanJobOutcome | None = None
        provisional_error: BaseException | None = None
        latch_this_job = False
        latch_reason: str | None = None

        try:
            ops = self._effective_ops(gen)
            # 1. Shared SEC15B semaphore acquisition via public API only (Section B / R2.2).
            sem = _worker_mod.worker_slots
            job.semaphore_ref = sem
            self._fire_site("job_before_sem_acquire")
            job.sem_acquire_attempted = True
            try:
                got_slot = bool(sem.acquire(blocking=False))
            except BaseException as exc:
                job.sem_acquire_ambiguous = True
                job.keep_slot = True
                latch_this_job = True
                latch_reason = "semaphore_acquire_ambiguous"
                provisional_error = ScanOCRContainmentUnavailableError("Shared permit acquire ambiguous", reason=latch_reason)
                if not isinstance(exc, Exception):
                    raise
                return
            job.sem_acquired = got_slot
            if not got_slot:
                provisional_error = WorkerBusyError()
                return

            # Record admission time and compute absolute deadlines once (Section B / R1.7).
            t_start = ops.monotonic()
            job.admission_ts = t_start
            job.deadline = t_start + job.timeout_s
            job.hs_deadline = min(t_start + READY_HANDSHAKE_TIMEOUT_SECONDS, job.deadline)
            real_clock = ops.monotonic is time.monotonic
            real_anchor = t_start if real_clock else time.monotonic()
            job.abs_deadline = job.deadline if real_clock else (real_anchor + job.timeout_s)
            job.recog_deadline = min(
                real_anchor + config.OCR_TOTAL_BUDGET_SECONDS,
                job.abs_deadline - config.OCR_RESERVE_SECONDS,
            )
            job.phase = "ACTIVE"
            self._fire_site("job_after_sem_acquire")

            # Recheck intent after acquire before staging.
            allowed, blk_reason, _ = self._checkpoint_decision(gen, job, job.deadline, ops)
            if not allowed:
                provisional_error = self._error_for_block(blk_reason)
                return

            # 2. Revalidate pinned procfs and root before quota & staging.
            assert (
                gen.fd_slots.root_fd.fd >= 0
                and gen.fd_slots.proc_fd.fd >= 0
                and gen.root_dev is not None
                and gen.root_ino is not None
                and gen.root_mnt_id is not None
                and gen.proc_dev is not None
                and gen.proc_mnt_id is not None
            )
            try:
                revalidate_pinned_procfs(
                    gen.fd_slots.proc_fd.fd,
                    gen.proc_dev,
                    gen.proc_mnt_id,
                    mountinfo_path=self._mountinfo_path,
                    text_slot=gen.fd_slots.text_fd,
                    close_fn=ops.close,
                )
                revalidate_pinned_root(
                    gen.fd_slots.root_fd.fd,
                    gen.root_dev,
                    gen.root_ino,
                    gen.root_mnt_id,
                    envelope.scratch_reservation_bytes,
                    envelope.scratch_reservation_inodes,
                    mountinfo_path=self._mountinfo_path,
                    proc_fd=gen.fd_slots.proc_fd.fd,
                    text_slot=gen.fd_slots.text_fd,
                    close_fn=ops.close,
                )
            except ScanOCRContainmentUnavailableError as exc:
                latch_this_job = True
                latch_reason = exc.reason or "root_revalidation_failed"
                provisional_error = exc
                return

            # 3. Recheck SIGCHLD disposition before dispatch/staging (Section D post-qualification drift latches).
            sig_fn = check_sigchld_disposition if ops.sigaction_check is None else ops.sigaction_check
            ok_sig, sig_reason = sig_fn()
            if not ok_sig:
                latch_this_job = True
                latch_reason = sig_reason or "sigchld_drift"
                provisional_error = ScanOCRContainmentUnavailableError("SIGCHLD disposition drifted", reason=latch_reason)
                return

            # 4. Reserve full quota BEFORE any scratch creation (Section B / R1.4 / R2.3).
            if (
                self._owner_reserved_bytes + envelope.scratch_reservation_bytes > SCAN_INSTANCE_MAX_BYTES
                or self._owner_reserved_inodes + envelope.scratch_reservation_inodes > SCAN_INSTANCE_MAX_INODES
            ):
                provisional_error = ScanOCRStorageQuotaError("Instance scratch quota exhausted")
                return
            next_bytes = self._owner_reserved_bytes + envelope.scratch_reservation_bytes
            next_inodes = self._owner_reserved_inodes + envelope.scratch_reservation_inodes
            self._owner_reserved_bytes = next_bytes
            self._owner_reserved_inodes = next_inodes
            job.charge_reserved = True
            self._publish_accounting_owner()

            # Prebuild manifest & fixed flat scratch record BEFORE mkdir (Section C / R2.3).
            manifest = {
                "kind": job.kind,
                "payload": job.payload,
                "deadline_monotonic": job.abs_deadline,
                "recognition_deadline_monotonic": job.recog_deadline,
                "memory_limit_bytes": job.eff_mem,
                "pdfium_python": gen.pdfium_python,
                "tesseract_binary": gen.tesseract_binary,
                "tessdata_prefix": gen.tessdata_prefix,
            }
            manifest_bytes = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
            if len(manifest_bytes) > envelope.manifest_cap_bytes:
                provisional_error = ValueError("manifest exceeds cap")
                return
            job.scratch = _prebuild_flat_scratch(gen.root_path, gen.root_dev, envelope)

            try:
                _populate_flat_job_scratch(
                    gen.fd_slots.root_fd.fd,
                    gen.root_dev,
                    job.scratch,
                    manifest_bytes,
                    close_fn=ops.close,
                    fault_hook=self._fire_site,
                )
            except ScanOCRContainmentUnavailableError as exc:
                latch_this_job = True
                latch_reason = exc.reason or "scratch_create_failed"
                provisional_error = exc
                return
            except OSError as exc:
                if exc.errno in (errno.ENOSPC, errno.EDQUOT):
                    provisional_error = ScanOCRStorageQuotaError("Scratch tmpfs exhausted")
                    return
                latch_this_job = True
                latch_reason = "scratch_create_os_error"
                provisional_error = ScanOCRContainmentUnavailableError("Scratch creation failed", reason=latch_reason)
                return

            # 5. Allocate IPC pipes & spawn FDs directly into preallocated slots (Section C / no wake FD).
            _pipe_into_slots(job.boot_r, job.boot_w)
            self._fire_site("job_after_pipe_create")

            _pipe_into_slots(job.ready_r, job.ready_w)
            os.set_blocking(job.ready_w.fd, False)

            open_fd_into_slot(job.dn_r, os.devnull, os.O_RDONLY | os.O_CLOEXEC)
            open_fd_into_slot(job.dn_w, os.devnull, os.O_WRONLY | os.O_CLOEXEC)
            src_fds = (job.dn_r.fd, job.dn_w.fd, job.dn_w.fd, job.boot_w.fd, job.ready_r.fd)
            for slot, src_fd in zip(job.dup_slots, src_fds):
                _duplicate_into_slot(slot, src_fd)
            self._fire_site("job_after_dup_create")

            actions: list[tuple[Any, ...]] = (
                [(os.POSIX_SPAWN_DUP2, job.dup_slots[dst].fd, dst) for dst in range(5)]
                + [(os.POSIX_SPAWN_CLOSEFROM, _CLOSEFROM_FD)]
            )
            child_env = {
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "LANG": "C.UTF-8",
                "LC_ALL": "C.UTF-8",
                "PYTHONNOUSERSITE": "1",
                "MALLOC_ARENA_MAX": "2",
                "TMPDIR": job.scratch.dir_path,
                "TEMP": job.scratch.dir_path,
                "TMP": job.scratch.dir_path,
                **config.OCR_THREAD_ENV,
            }
            if gen.tessdata_prefix:
                child_env["TESSDATA_PREFIX"] = gen.tessdata_prefix
            argv = [
                sys.executable,
                "-I",
                _THIS_FILE if job.worker_entry is None else job.worker_entry,
                str(os.getpid()),
                job.scratch.dir_path,
                job.kind,
            ]

            # 6. Pre-dispatch decision checkpoint & direct os.posix_spawn from owner thread (Sections D & E).
            self._fire_site("job_before_dispatch_decision")
            allowed, blk_reason, _ = self._checkpoint_decision(gen, job, job.hs_deadline, ops)
            if not allowed:
                provisional_error = self._error_for_block(blk_reason)
                return

            job.dispatch_declared = True
            job.spawn_attempted = True
            try:
                job.pid = ops.posix_spawn(sys.executable, argv, child_env, file_actions=actions, setsid=True)
            except OSError as exc:
                # Qualified glibc >= 2.34 guarantees no surviving child on posix_spawn OSError.
                job.spawn_no_child_certified = True
                provisional_error = WorkerCrashedError("Failed to spawn scan worker")
                return
            except BaseException as exc:
                # Indeterminate launch (Regime 2B.1 or unexpected BaseException) -> F13 unresolved custody.
                job.spawn_ambiguous = True
                job.keep_slot = True
                job.f13_latched = True
                job.fault = job.fault or f"spawn_ambiguous:{type(exc).__name__}"
                latch_this_job = True
                latch_reason = job.fault
                provisional_error = ScanOCRContainmentUnavailableError("Ambiguous spawn failure", reason=latch_reason)
                if not isinstance(exc, Exception):
                    self._record_first_fault_owner(latch_reason)
                    gen.unresolved_custody = True
                    raise
                return

            # Store PID immediately into known_members and retire child-side launch FDs.
            job.known_members[job.pid] = None
            self._fire_site("job_after_spawn_store")
            for slot in (*job.dup_slots, job.dn_r, job.dn_w, job.boot_w, job.ready_r):
                ok_c, err_c = retire_fd_slot(slot, close_fn=ops.close)
                if not ok_c and job.fault is None:
                    job.fault = err_c or "launch_fd_close_failed"

            # 7. Handshake (BOOT -> group/session/RSS -> READY) & active monitoring poll loop.
            self._owner_handshake_and_poll(gen, job, ops)

            # Close READY & boot_r before stop verification (Section F).
            for slot in (job.ready_w, job.boot_r):
                ok_c, err_c = retire_fd_slot(slot, close_fn=ops.close)
                if not ok_c and job.fault is None:
                    job.fault = err_c or "ipc_fd_close_failed"

            # 8. Sole stop, census, and exact reap policy (Section F & H2).
            self._fire_site("job_before_stop_verify")
            self._owner_stop_and_verify(gen, job, ops)
            job.stop_finished = True

            if job.fault is not None or not job.verified_dead or job.f13_latched:
                latch_this_job = True
                latch_reason = job.fault or "unverified_process_death"
                provisional_error = ScanOCRContainmentUnavailableError("Scan containment fault", reason=latch_reason)
                return

            # 9. Single strict exit-aware artifact boundary (Section I).
            self._fire_site("job_before_artifact_decode")
            dec_outcome, dec_err, dec_fault = self._decode_and_classify_artifacts(
                job, envelope, ops, t_start,
            )
            if dec_fault is not None:
                latch_this_job = True
                latch_reason = dec_fault
                provisional_error = ScanOCRContainmentUnavailableError("Artifact identity fault", reason=dec_fault)
                return
            provisional_outcome = dec_outcome
            provisional_error = dec_err
        except MemoryError:
            provisional_outcome = None
            provisional_error = job.prebuilt_oom
        except Exception as exc:
            provisional_outcome = None
            if job.pid is not None:
                job.fault = job.fault or f"owner_exception:{type(exc).__name__}"
                latch_this_job = True
                latch_reason = job.fault
                provisional_error = self._fault_error(latch_reason, job.prebuilt_unavailable)
            else:
                latch_this_job = True
                latch_reason = "owner_job_exception"
                provisional_error = self._fault_error(latch_reason, job.prebuilt_unavailable)
        finally:
            # Single unified settlement & unwind path (Section G).
            # If a BaseException (e.g. simulated owner death via SystemExit in A10) is unwinding,
            # preserve custody rooted and let the owner thread die so PDEATHSIG fires as designed!
            exc_type = sys.exc_info()[0]
            if exc_type is not None and not issubclass(exc_type, Exception):
                if job.pid is not None or job.spawn_ambiguous:
                    gen.unresolved_custody = True
                    gen.retained_job = job
                if job.fault is not None:
                    self._record_first_fault_owner(job.fault)
            else:
                self._owner_settle_job(
                    gen,
                    ticket,
                    job,
                    ops,
                    provisional_outcome=provisional_outcome,
                    provisional_error=provisional_error,
                    latch_this_job=latch_this_job,
                    latch_reason=latch_reason,
                    commit_to_facade=commit_to_facade,
                )

    def _error_for_block(self, reason: str | None) -> BaseException:
        if reason == "cancelled":
            return ScanOCRCancelledError("Scan operation cancelled")
        if reason == "timeout":
            return WorkerTimeoutError("Scan operation timed out")
        if reason == "fault":
            return ScanOCRContainmentUnavailableError("Containment latched", reason=self._first_fault or "owner_dead")
        return ScanOCRContainmentUnavailableError("Containment unavailable", reason=reason or "containment_unavailable")

    def _owner_poll_waitid_once(self, job: _JobRecord, ops: OsOps) -> bool:
        if job.waitid_status is not None or job.wait_lost or job.pid is None:
            return job.waitid_status is not None or job.wait_lost
        if job.waitid_result is None:
            try:
                job.waitid_result = ops.waitid(os.P_PID, job.pid, os.WEXITED | os.WNOWAIT | os.WNOHANG)
            except ChildProcessError:
                job.wait_lost = True
                job.fault = job.fault or "wait_ownership_lost"
                job.keep_slot = True
                return True
            except OSError:
                job.wait_lost = True
                job.fault = job.fault or "waitid_failed"
                job.keep_slot = True
                return True
        if job.waitid_result is None:
            return False
        self._update_stop_origin(job, ops.monotonic())
        job.waitid_status = _decode_waitid(job.waitid_result)
        return job.waitid_status is not None

    def _owner_check_runtime_stop(self, gen: _GenerationRecord, job: _JobRecord, dl: float, ops: OsOps) -> bool:
        now = self._acquire_with_clock(ops)
        try:
            reason = self._job_block_reason_locked(gen, job, dl, now)
            if reason == "fault":
                job.fault = job.fault or self._first_fault or "owner_dead"
            elif reason is not None:
                job.stop_reason = job.stop_reason or reason
            return reason is not None
        finally:
            self._lock.release()

    def _owner_retry_zero_rss(
        self,
        gen: _GenerationRecord,
        job: _JobRecord,
        mpid: int,
        limit_dl: float,
        ops: OsOps,
        stop_check: Callable[[], bool],
    ) -> int | None:
        rss: int | None = 0
        for delay in _RSS_ZERO_RETRY_DELAYS_SECONDS:
            if self._owner_check_runtime_stop(gen, job, limit_dl, ops) or stop_check():
                break
            rem = limit_dl - ops.monotonic()
            if rem <= 0.0:
                break
            _sleep_poll(min(delay, _WAIT_SLICE_SECONDS, rem))
            if self._owner_check_runtime_stop(gen, job, limit_dl, ops) or stop_check():
                break
            rss = ops.read_rss(mpid)
            if rss is None or rss > 0:
                break
        return rss

    def _owner_run_census(self, pid: int, *, leader_terminal: bool, ops: OsOps, known_members: dict[int, int | None]) -> GroupCensus:
        if ops.census_group is not None:
            res = ops.census_group(pid, pid, leader_terminal=leader_terminal, ops=ops)
            if res.ok and pid not in res.all_members:
                return GroupCensus(ok=False, error="unreaped_leader_missing")
            return res
        return census_process_group(pid, pid, leader_terminal=leader_terminal, ops=ops, known_members=known_members)

    @staticmethod
    def _confirm_gone_or_dead(mpid: int, ops: OsOps) -> bool:
        try:
            raw = ops.read_proc_stat(mpid)
        except (FileNotFoundError, ProcessLookupError):
            try:
                ops.stat_proc_pid(mpid)
            except (FileNotFoundError, ProcessLookupError):
                return True
            except OSError:
                return False
            return False
        except OSError:
            return False
        try:
            state, _, threads = parse_proc_stat(raw)
        except ValueError:
            return False
        return _is_dead_member(state, threads)

    def _owner_handshake_and_poll(self, gen: _GenerationRecord, job: _JobRecord, ops: OsOps) -> None:
        assert job.pid is not None and job.scratch is not None
        pid = job.pid
        if job.fault is not None:
            return

        boot_buf = bytearray()
        boot_acked = False

        while not boot_acked:
            if self._owner_check_runtime_stop(gen, job, job.hs_deadline, ops) or self._owner_poll_waitid_once(job, ops):
                return
            rem = job.hs_deadline - ops.monotonic()
            events = _poll_fds((job.boot_r.fd,), min(_WAIT_SLICE_SECONDS, max(0.0, rem)))
            for fd, ev in events:
                if ev & select.POLLNVAL:
                    job.fault = "boot_poll_invalid_fd"
                    return
                if fd == job.boot_r.fd:
                    chunk = os.read(job.boot_r.fd, len(_BOOT_ACK_BYTES) + 1 - len(boot_buf))
                    if not chunk:
                        self._owner_poll_waitid_once(job, ops)
                        return
                    boot_buf.extend(chunk)
                    if bytes(boot_buf) == _BOOT_ACK_BYTES:
                        boot_acked = True
                    elif len(boot_buf) > len(_BOOT_ACK_BYTES):
                        job.fault = "malformed_boot_ack"
                        return

        try:
            _, pgrp, session, _, starttime = parse_proc_stat_full(ops.read_proc_stat(pid))
            if pgrp != pid or session != pid:
                job.fault = "unexpected_worker_pgid"
                return
            job.known_members[pid] = starttime
        except (OSError, ValueError):
            if not self._owner_poll_waitid_once(job, ops):
                job.fault = "worker_stat_unreadable"
            return

        init_rss = ops.read_rss(pid)
        if init_rss == 0 and not self._owner_poll_waitid_once(job, ops):
            init_rss = self._owner_retry_zero_rss(
                gen, job, pid, job.hs_deadline, ops, lambda: self._owner_poll_waitid_once(job, ops),
            )
        if job.waitid_status is not None or job.wait_lost or self._owner_check_runtime_stop(gen, job, job.hs_deadline, ops):
            return
        if init_rss is None or init_rss <= 0:
            if not self._owner_poll_waitid_once(job, ops):
                job.fault = "initial_rss_unreadable"
            return
        if init_rss > job.eff_mem:
            job.stop_reason = "memory_limit"
            self._update_stop_origin(job, ops.monotonic())
            return
        job.max_group_rss = init_rss

        # READY decision checkpoint (Section E): no fallible work or hooks between decision and write!
        self._fire_site("job_before_ready_decision")
        allowed, blk_reason, _ = self._checkpoint_decision(gen, job, job.hs_deadline, ops)
        if not allowed:
            if blk_reason == "cancelled":
                job.stop_reason = "cancelled"
            elif blk_reason == "timeout":
                job.stop_reason = "timeout"
            elif blk_reason == "fault":
                job.fault = job.fault or self._first_fault or "owner_dead"
            retire_fd_slot(job.ready_w, close_fn=ops.close)
            return

        job.ready_decided = True
        try:
            written = os.write(job.ready_w.fd, _READY_BYTE)
            job.ready_written = (written == 1)
        except OSError:
            job.ready_written = False
        except BaseException:
            job.ready_ambiguous = True
            raise
        finally:
            ok_rc, err_rc = retire_fd_slot(job.ready_w, close_fn=ops.close)
            if not ok_rc and job.fault is None:
                job.fault = err_rc or "ready_fd_close_failed"

        if not job.ready_written:
            self._owner_poll_waitid_once(job, ops)
            return
        self._fire_site("job_after_ready_write")

        # Active monitoring & RSS cadence loop (Section F).
        while True:
            if self._owner_poll_waitid_once(job, ops) or self._owner_check_runtime_stop(gen, job, job.deadline, ops):
                return
            census = self._owner_run_census(pid, leader_terminal=False, ops=ops, known_members=job.known_members)
            if not census.ok:
                job.fault, job.keep_slot = census.error or "census_failed", True
                return
            self._record_known_identities(job, census)
            if len(job.known_members) > _MAX_KNOWN_MEMBERS:
                job.fault, job.keep_slot = "known_member_capacity_exceeded", True
                return

            if job.probe_observer is not None:
                job.probe_observer(pid, census, job.scratch, job.known_members)
                if self._owner_check_runtime_stop(gen, job, job.deadline, ops):
                    return
            if job.on_poll is not None:
                job.on_poll(pid, census)
                if self._owner_check_runtime_stop(gen, job, job.deadline, ops):
                    return

            group_rss = 0
            sampled: set[int] = set()
            queue_pids = list(census.live_members)
            idx = 0
            while idx < len(queue_pids):
                mpid = queue_pids[idx]
                idx += 1
                if mpid in sampled:
                    continue
                mrss = ops.read_rss(mpid)
                if mrss == 0:
                    if mpid == pid:
                        if self._owner_poll_waitid_once(job, ops):
                            return
                        mrss = self._owner_retry_zero_rss(
                            gen, job, mpid, job.deadline, ops, lambda: self._owner_poll_waitid_once(job, ops),
                        )
                    elif not self._confirm_gone_or_dead(mpid, ops):
                        mrss = self._owner_retry_zero_rss(
                            gen, job, mpid, job.deadline, ops, lambda m=mpid: self._confirm_gone_or_dead(m, ops),
                        )
                if self._owner_check_runtime_stop(gen, job, job.deadline, ops) or job.waitid_status is not None or job.wait_lost:
                    return
                if mrss is None or mrss <= 0:
                    if mpid == pid:
                        if not self._owner_poll_waitid_once(job, ops):
                            job.fault = "unverified_worker_rss"
                        return
                    if self._confirm_gone_or_dead(mpid, ops):
                        refreshed = self._owner_run_census(pid, leader_terminal=False, ops=ops, known_members=job.known_members)
                        if not refreshed.ok:
                            job.fault, job.keep_slot = refreshed.error or "census_refresh_failed", True
                            return
                        self._record_known_identities(job, refreshed)
                        for nm in refreshed.live_members:
                            if nm not in sampled and nm not in queue_pids:
                                queue_pids.append(nm)
                        continue
                    job.fault = "unverified_native_rss"
                    return
                sampled.add(mpid)
                group_rss += mrss

            job.api_rss = ops.read_rss(os.getpid())
            fd_fault = gen.fd_slots.custody_fault()
            if fd_fault is not None:
                job.fault = job.fault or fd_fault
                return
            job.max_group_rss = max(job.max_group_rss, group_rss)
            if group_rss > job.eff_mem:
                job.stop_reason = "memory_limit"
                self._update_stop_origin(job, ops.monotonic())
                return
            if self._owner_check_runtime_stop(gen, job, job.deadline, ops):
                return
            rem = max(0.0, job.deadline - ops.monotonic())
            _sleep_poll(min(RSS_POLL_INTERVAL_SECONDS, rem))

    @staticmethod
    def _record_known_identities(job: _JobRecord, census: GroupCensus) -> None:
        id_map = dict(census.member_identities)
        for mpid in census.all_members:
            if mpid not in job.known_members or job.known_members[mpid] is None:
                job.known_members[mpid] = id_map.get(mpid)

    # ── Sole stop, census, exact reap & 1.0s late F13 window (Sections F & H2) ─

    def _stop_budget(
        self, gen: _GenerationRecord, job: _JobRecord, ops: OsOps, timeout_reason: str,
    ) -> float | None:
        now = self._acquire_with_clock(ops)
        try:
            deadline = job.deadline if job.ready_written else job.hs_deadline
            reason = self._job_block_reason_locked(gen, job, deadline, now)
            if reason == "fault":
                job.fault = job.fault or self._first_fault or "owner_dead"
            elif reason is not None:
                job.stop_reason = job.stop_reason or reason
            self._update_stop_origin(job, now)
        finally:
            self._lock.release()

        timely_deadline = job.stop_origin_ts + STOP_VERIFY_TIMEOUT_SECONDS
        if job.late_window_deadline is None:
            if now < timely_deadline:
                return timely_deadline
            job.f13_latched = job.keep_slot = True
            job.fault = job.fault or timeout_reason
            job.late_window_deadline = now + LATE_F13_PHYSICAL_WINDOW_SECONDS
        return job.late_window_deadline if now < job.late_window_deadline else None

    def _signal_owned_group(self, gen: _GenerationRecord, job: _JobRecord, ops: OsOps) -> None:
        if job.wait_lost or job.waitpid_attempted:
            return
        if not job.group_signal_attempted:
            job.group_signal_attempted = True
            try:
                ops.killpg(job.pid, signal.SIGKILL)
                job.group_signal_result = "sent"
            except OSError:
                job.group_signal_result = "killpg_failed"
                job.fault, job.keep_slot = job.fault or job.group_signal_result, True
        if not job.leader_signal_attempted and self._stop_budget(gen, job, ops, "stop_signal_timeout") is not None:
            job.leader_signal_attempted = True
            try:
                ops.kill(job.pid, signal.SIGKILL)
                job.leader_signal_result = "sent"
            except OSError:
                job.leader_signal_result = "kill_failed"
                job.fault, job.keep_slot = job.fault or job.leader_signal_result, True

    def _promote_waitpid_receipt(self, gen: _GenerationRecord, job: _JobRecord, ops: OsOps) -> None:
        if not job.exact_reap_verified:
            if job.waitpid_result is None or not job.terminal_census_verified or job.waitid_status is None:
                return
            pid, status = job.waitpid_result
            if pid != job.pid or _decode_waitpid(status) != job.waitid_status:
                job.fault, job.keep_slot = job.fault or "waitpid_status_mismatch", True
                return
            job.exact_reap_verified = True
        self._stop_budget(gen, job, ops, "stop_reap_timeout")
        job.verified_dead = not job.f13_latched

    def _owner_stop_and_verify(self, gen: _GenerationRecord, job: _JobRecord, ops: OsOps) -> None:
        assert job.pid is not None
        if job.waitpid_attempted:
            self._promote_waitpid_receipt(gen, job, ops)
            return

        if job.ready_w.fd >= 0:
            _, err = retire_fd_slot(job.ready_w, close_fn=ops.close)
            job.fault = job.fault or err

        budget = self._stop_budget(gen, job, ops, "stop_leader_timeout")
        if budget is None:
            return
        self._owner_poll_waitid_once(job, ops)
        if self._stop_budget(gen, job, ops, "stop_leader_timeout") is None:
            return
        # Sample stop intents before classifying the exit. Once the owner
        # starts clean-exit proof, retries must still census before signalling.
        if not job.clean_exit_observed and not job.stop_signals_required:
            job.clean_exit_observed = (
                job.waitid_status == ("exited", EXIT_OK) and job.stop_reason is None and job.fault is None
            )
            job.stop_signals_required = not job.clean_exit_observed
        if job.stop_signals_required:
            self._signal_owned_group(gen, job, ops)

        while job.waitid_status is None and not job.wait_lost:
            budget = self._stop_budget(gen, job, ops, "stop_leader_timeout")
            if budget is None:
                return
            self._owner_poll_waitid_once(job, ops)
            budget = self._stop_budget(gen, job, ops, "stop_leader_timeout")
            if budget is None:
                return
            if job.waitid_status is None and not job.wait_lost and ops.monotonic is time.monotonic:
                _sleep_poll(min(_RETRY_SLICE_SECONDS, max(0.0, budget - ops.monotonic())))

        if job.wait_lost or job.waitid_status is None:
            return
        if job.waitid_status[0] == "exited":
            code = job.waitid_status[1]
            if code == EXIT_F13_NATIVE_REAP_FAULT:
                job.fault, job.keep_slot = "native_reap_fault", True
            elif code == EXIT_F09_SETUP_FAULT:
                job.fault = job.fault or "worker_setup_fault"
            elif code == EXIT_F09_TELEMETRY_FAULT:
                job.fault = job.fault or "worker_peak_telemetry_fault"

        if not job.terminal_census_verified and (
            gen.fd_slots.proc_fd.fd >= 0
            and gen.proc_dev is not None
            and gen.proc_mnt_id is not None
            and ops.census_group is None
            and self._ops.list_proc is _default_list_proc
        ):
            if self._stop_budget(gen, job, ops, "stop_census_timeout") is None:
                return
            try:
                revalidate_pinned_procfs(
                    gen.fd_slots.proc_fd.fd, gen.proc_dev, gen.proc_mnt_id,
                    mountinfo_path=self._mountinfo_path, text_slot=gen.fd_slots.text_fd, close_fn=ops.close,
                )
            except ScanOCRContainmentUnavailableError as exc:
                job.fault = job.fault or exc.reason or "procfs_revalidation_failed"
                job.keep_slot = True
                return

        while not job.terminal_census_verified:
            if self._stop_budget(gen, job, ops, "stop_census_timeout") is None:
                return
            census = self._owner_run_census(job.pid, leader_terminal=True, ops=ops, known_members=job.known_members)
            if census.ok and not census.live_members:
                job.terminal_census_verified = True
                break
            if not census.ok:
                job.fault, job.keep_slot = job.fault or census.error or "stop_census_failed", True
            elif job.clean_exit_observed:
                job.fault = job.fault or "live_member_after_clean_exit"
                job.f13_latched = job.keep_slot = True
            job.stop_signals_required = True
            budget = self._stop_budget(gen, job, ops, "stop_census_timeout")
            if budget is None:
                return
            self._signal_owned_group(gen, job, ops)
            if not census.ok:
                return
            self._record_known_identities(job, census)
            if ops.monotonic is time.monotonic:
                _sleep_poll(min(_RETRY_SLICE_SECONDS, max(0.0, budget - ops.monotonic())))

        if self._stop_budget(gen, job, ops, "stop_reap_timeout") is None:
            return
        job.waitpid_attempted = True
        try:
            job.waitpid_result = ops.waitpid(job.pid, os.WNOHANG)
        except OSError:
            job.fault, job.keep_slot = job.fault or "waitpid_failed", True
            return
        except BaseException:
            job.waitpid_ambiguous = True
            job.fault, job.keep_slot = job.fault or "waitpid_ambiguous", True
            raise
        self._fire_site("job_after_waitpid_store")
        self._promote_waitpid_receipt(gen, job, ops)

    # ── Single strict exit-aware artifact boundary (Section I) ──────────────

    def _decode_and_classify_artifacts(
        self,
        job: _JobRecord,
        envelope: ScanJobEnvelope,
        ops: OsOps,
        t_start: float,
    ) -> tuple[ScanJobOutcome | None, BaseException | None, str | None]:
        """Single exit-aware artifact boundary. Returns (outcome, job_error, containment_fault)."""
        assert job.scratch is not None
        waitid_st = job.waitid_status
        stop_reason = job.stop_reason

        # 1. Trusted stop & reserved exit precedence BEFORE touching any worker files.
        if stop_reason == "cancelled":
            return None, ScanOCRCancelledError("Scan operation cancelled"), None
        if stop_reason == "timeout":
            return None, WorkerTimeoutError("Scan operation timed out"), None
        if stop_reason == "memory_limit" or waitid_st == ("exited", EXIT_MEMORY_LIMIT):
            return None, PDFResourceLimitError("Scan operation exceeded memory limit"), None
        if waitid_st == ("exited", EXIT_ARTIFACT_TOO_LARGE):
            return None, ScanOCRArtifactTooLargeError("Scan artifact exceeds size limit"), None
        if waitid_st == ("exited", EXIT_STORAGE_QUOTA):
            return None, ScanOCRStorageQuotaError("Scan scratch storage exhausted"), None

        # 2. Exit 10 (EXIT_JOB_ERROR): decode ONLY status.json with strict error schema.
        if waitid_st == ("exited", EXIT_JOB_ERROR):
            st_bytes, st_err = _read_pinned_bounded(job.scratch, "status.json", envelope.status_cap_bytes)
            if st_err is not None:
                return None, None, f"status_read_fault:{st_err}"
            assert st_bytes is not None
            if not st_bytes or len(st_bytes) > envelope.status_cap_bytes:
                return None, WorkerCrashedError("Scan worker status missing or oversized"), None
            try:
                parsed_st = parse_strict_json_bytes(st_bytes)
                status_obj = validate_status_payload(parsed_st, exit_code=EXIT_JOB_ERROR)
            except (UnicodeDecodeError, UnicodeEncodeError, ValueError):
                return None, WorkerCrashedError("Scan worker status malformed"), None
            code = status_obj["error_code"]
            detail = status_obj.get("detail", "")[:256]
            builder = _JOB_ERROR_TABLE.get(code)
            return None, (builder(detail) if builder is not None else WorkerCrashedError(detail or "Scan worker failed")), None

        # 3. Any other non-0 exit -> abnormal crash without trusting files.
        if waitid_st != ("exited", EXIT_OK):
            return None, WorkerCrashedError("Scan worker terminated abnormally"), None

        # 4. Exit 0 (EXIT_OK): require strict status.json agreement AND strict typed result validation.
        st_bytes, st_err = _read_pinned_bounded(job.scratch, "status.json", envelope.status_cap_bytes)
        if st_err is not None:
            return None, None, f"status_read_fault:{st_err}"
        assert st_bytes is not None
        if not st_bytes or len(st_bytes) > envelope.status_cap_bytes:
            return None, WorkerCrashedError("Scan worker exit-0 status missing or oversized"), None
        try:
            parsed_st = parse_strict_json_bytes(st_bytes)
            status_obj = validate_status_payload(parsed_st, exit_code=EXIT_OK)
        except (UnicodeDecodeError, UnicodeEncodeError, ValueError):
            return None, WorkerCrashedError("Scan worker exit-0 status malformed"), None

        w_peak: int | None = status_obj.get("peak_rss_bytes")
        if w_peak is not None and w_peak > job.eff_mem:
            return None, PDFResourceLimitError("Scan operation exceeded memory limit"), None

        res_bytes, res_err = _read_pinned_bounded(job.scratch, envelope.result_filename, envelope.result_cap_bytes)
        if res_err is not None:
            return None, None, f"result_read_fault:{res_err}"
        assert res_bytes is not None
        if len(res_bytes) > envelope.result_cap_bytes:
            return None, ScanOCRArtifactTooLargeError("Scan artifact exceeds size limit"), None
        if not res_bytes:
            return None, WorkerCrashedError("Scan worker produced empty result"), None

        try:
            if envelope.result_format == "json":
                parsed_res = parse_strict_json_bytes(res_bytes)
                decoded = validate_scan_result_payload(job.kind, job.payload, parsed_res)
            else:
                decoded = validate_scan_result_payload(job.kind, job.payload, res_bytes)
        except (UnicodeDecodeError, UnicodeEncodeError, ValueError):
            return None, WorkerCrashedError("Scan worker produced malformed result"), None

        duration_s = max(0.0, ops.monotonic() - t_start)
        peak_rss = max(job.max_group_rss, w_peak or 0) or None
        return ScanJobOutcome(job.kind, decoded, peak_rss, job.api_rss, duration_s, res_bytes), None, None

    # ── Single settlement & commit (Section G, H, H2) ───────────────────────

    @staticmethod
    def _fault_error(reason: str, fallback: BaseException) -> BaseException:
        try:
            return ScanOCRContainmentUnavailableError("Scan containment fault", reason=reason)
        except MemoryError:
            return fallback

    @staticmethod
    def _settle_job_pins(gen: _GenerationRecord, job: _JobRecord, pins: tuple[FdSlot, ...], ops: OsOps) -> None:
        for slot in pins:
            for attempt in range(2):
                try:
                    _, close_fault = retire_fd_slot(slot, close_fn=ops.close)
                    job.settlement_fault = job.settlement_fault or close_fault
                    break
                except MemoryError:
                    job.settlement_oom = True
                    if attempt == 1:
                        job.settlement_fault = job.settlement_fault or "fd_close_unverified"
                        gen.unresolved_custody = True
            if slot.unresolved_custody_fault() is not None or slot.fd >= 0:
                gen.unresolved_custody = True

    def _settle_process(self, gen: _GenerationRecord, job: _JobRecord, ops: OsOps) -> bool:
        if not job.spawn_attempted or job.spawn_no_child_certified:
            return True
        if job.pid is not None and not job.stop_finished and not job.wait_lost and not job.waitpid_ambiguous:
            for _ in range(2):
                try:
                    self._owner_stop_and_verify(gen, job, ops)
                    job.stop_finished = True
                    break
                except MemoryError:
                    job.settlement_oom = True
                except Exception:
                    job.fault = job.fault or "unwind_stop_error"
                    break
            if not job.stop_finished:
                # Retry exhaustion cannot certify timeliness. A matched reap
                # permits physical retirement even though F13 forbids disposal.
                job.f13_latched = job.keep_slot = True
                job.fault = job.fault or ("stop_reap_timeout" if job.exact_reap_verified else "unverified_process_death")
        return job.exact_reap_verified and (job.stop_finished or job.f13_latched) and not job.spawn_ambiguous

    def _settle_scratch(self, gen: _GenerationRecord, job: _JobRecord, ops: OsOps, can_dispose: bool) -> None:
        scratch = job.scratch
        if scratch is None:
            job.scratch_disposed = job.cleanup_finished = True
            return
        if not job.cleanup_finished:
            if not scratch.mkdir_attempted or scratch.mkdir_certified_failed:
                job.scratch_disposed = True
            elif can_dispose:
                for _ in range(2):
                    try:
                        ok, reason = _validate_and_cleanup_flat_scratch(
                            gen.fd_slots.root_fd.fd, gen.root_dev, scratch, ops,
                        )
                        job.scratch_disposed = ok
                        job.settlement_fault = job.settlement_fault or reason
                        break
                    except MemoryError:
                        job.settlement_oom = True
                    except Exception:
                        job.settlement_fault = job.settlement_fault or "cleanup_exception"
                        break
                else:
                    job.settlement_fault = job.settlement_fault or "cleanup_memory_error"
            job.cleanup_finished = True
        if scratch.mutation_unverified() or job.settlement_fault == "cleanup_memory_error":
            job.settlement_fault = job.settlement_fault or "scratch_mutation_unverified"
            gen.unresolved_custody = True
        else:
            self._settle_job_pins(gen, job, scratch.pin_slots, ops)

    def _settle_quota(self, gen: _GenerationRecord, job: _JobRecord, *, no_child_or_dead: bool) -> None:
        if not job.charge_reserved or job.charge_settled:
            return
        envelope = job.envelope
        if job.quarantine_reason is not None:
            gen.retained_job = job
            job.charge_settled = True
            self._project_quarantine_owner(
                job.scratch.unit_id if job.scratch is not None else "job-quarantine",
                job.quarantine_reason, envelope.scratch_reservation_bytes, envelope.scratch_reservation_inodes,
                "quarantined" if no_child_or_dead else "unverified_death_quarantined",
            )
        else:
            # Prepare both counter values before publishing either mutation.
            next_bytes = self._owner_reserved_bytes - envelope.scratch_reservation_bytes
            next_inodes = self._owner_reserved_inodes - envelope.scratch_reservation_inodes
            self._owner_reserved_bytes = next_bytes
            self._owner_reserved_inodes = next_inodes
            job.charge_settled = True
            self._publish_accounting_owner()

    def _settle_permit(self, job: _JobRecord, *, no_child_or_dead: bool) -> None:
        if not (
            no_child_or_dead and job.sem_acquired and not job.sem_acquire_ambiguous
            and not job.sem_release_attempted and not job.keep_slot and not job.f13_latched
        ):
            return
        try:
            self._fire_site("job_before_sem_release")
        except MemoryError:
            job.settlement_oom = True
        except Exception:
            pass  # The hook failed before invocation, so release is still due.
        job.sem_release_attempted = True
        try:
            job.semaphore_ref.release()
            job.sem_released = True
        except Exception:
            job.sem_release_ambiguous = True
            job.keep_slot = True
            job.settlement_fault = job.settlement_fault or "semaphore_release_ambiguous"
            self._record_first_fault_owner(job.settlement_fault)

    def _owner_settle_job(
        self, gen: _GenerationRecord, ticket: _OwnerTicket, job: _JobRecord, ops: OsOps, *,
        provisional_outcome: ScanJobOutcome | None, provisional_error: BaseException | None,
        latch_this_job: bool, latch_reason: str | None, commit_to_facade: bool,
    ) -> None:
        job.phase = "FINISHING"
        job.settlement_fault = (latch_reason or "containment_fault") if latch_this_job else None

        # Capture FD receipts before stop can report their consequences.
        fd_fault = gen.fd_slots.custody_fault()
        for pin in job.ipc_slots:
            fd_fault = fd_fault or pin.custody_fault()
        if job.scratch is not None:
            for pin in job.scratch.pin_slots:
                fd_fault = fd_fault or pin.custody_fault()
        job.settlement_fault = job.settlement_fault or fd_fault or job.fault

        # Finish the work from receipts even when its provisional result has already failed.
        self._settle_job_pins(gen, job, job.ipc_slots, ops)
        no_child_or_dead = self._settle_process(gen, job, ops)
        fd_fault = fd_fault or gen.fd_slots.custody_fault()
        job.settlement_fault = job.settlement_fault or fd_fault or job.fault
        if not no_child_or_dead:
            gen.unresolved_custody = True
            job.keep_slot = True
            job.settlement_fault = job.settlement_fault or "unverified_process_death"

        try:
            if job.scratch is not None and no_child_or_dead and job.settlement_fault is None:
                self._fire_site("job_before_scratch_cleanup")
        except MemoryError:
            job.settlement_oom = True
        except Exception:
            job.settlement_fault = job.settlement_fault or "cleanup_exception"
        self._settle_scratch(
            gen, job, ops, no_child_or_dead and (job.pid is None or job.verified_dead)
            and not job.f13_latched and job.settlement_fault is None,
        )
        fd_fault = fd_fault or gen.fd_slots.custody_fault()
        if gen.fd_slots.unresolved_custody_fault() is not None:
            gen.unresolved_custody = True
        if fd_fault is not None:
            job.settlement_fault = job.settlement_fault or fd_fault
        if not job.scratch_disposed or gen.unresolved_custody:
            job.settlement_fault = job.settlement_fault or "scratch_quarantined"
            job.quarantine_reason = job.settlement_fault

        if job.settlement_fault is not None:
            self._record_first_fault_owner(job.settlement_fault)
        # The permit follows process proof independently of scratch diagnostics.
        self._settle_permit(job, no_child_or_dead=no_child_or_dead)
        if gen.unresolved_custody or job.keep_slot:
            gen.retained_job = job
        for _ in range(2):
            try:
                self._settle_quota(gen, job, no_child_or_dead=no_child_or_dead)
                break
            except MemoryError:
                job.settlement_oom = True
        else:
            self._mark_accounting_stale()
            if not job.charge_settled:
                job.quarantine_reason = job.quarantine_reason or "quota_settlement_memory_error"
                gen.retained_job = job
                gen.unresolved_custody = True
                self._record_first_fault_owner(job.quarantine_reason)

        error = provisional_error
        if fd_fault == "fd_acquire_ambiguous" or job.settlement_fault == "fd_acquire_ambiguous":
            error = job.prebuilt_fd_ambiguous
        elif job.settlement_fault is not None:
            error = self._fault_error(job.settlement_fault, job.prebuilt_unavailable)
        elif job.settlement_oom:
            error = job.prebuilt_oom
        try:
            self._fire_site("job_before_terminal_commit")
        except MemoryError:
            error = error or job.prebuilt_oom
        except Exception:
            error = error or job.prebuilt_unavailable

        self._commit_settled_job(gen, ticket, job, ops, provisional_outcome, error, commit_to_facade)

    def _commit_settled_job(
        self, gen: _GenerationRecord, ticket: _OwnerTicket, job: _JobRecord, ops: OsOps,
        outcome: ScanJobOutcome | None, error: BaseException | None, commit_to_facade: bool,
    ) -> None:
        try:
            now = self._acquire_with_clock(ops)
        except MemoryError:
            error = error or job.prebuilt_oom
            now = None
            self._lock.acquire()
        try:
            reason = None
            if now is not None:
                reason = self._job_block_reason_locked(gen, job, job.deadline if job.admission_ts is not None else None, now)
            retire = commit_to_facade and (
                self._first_fault is not None or gen.phase != "OPEN" or gen.shutdown_intent
                or gen.revocation_tracker.observed_set
                or (now is None and gen.grant is not None and gen.grant.revoked)
            )
            if error is None:
                if reason == "cancelled":
                    error = job.prebuilt_cancelled
                elif reason == "timeout":
                    error = job.prebuilt_timeout
                elif reason is not None or retire or outcome is None:
                    error = job.prebuilt_unavailable
            job.phase = "COMMITTED"
            job.error = error
            job.outcome = outcome if error is None else None
            if retire:
                gen.phase = "CLOSING"
            else:
                job.done = True
                if commit_to_facade:
                    gen.active_job = None
                    if self._request_slot is job:
                        self._request_slot = None
                self._notify_locked()
        finally:
            self._lock.release()
        if retire:
            self._owner_retire_generation(gen, ticket, pending_job=job)

    # ── Single-claimant physical retirement & unresolved-custody park (H2) ──

    def _owner_retire_generation(
        self,
        gen: _GenerationRecord,
        ticket: _OwnerTicket,
        *,
        pending_job: _JobRecord | None = None,
        startup_error: BaseException | None = None,
    ) -> None:
        """Sole owner retirement claimant: close transient/root/proc BEFORE lock_fd, then commit Closed atomically."""
        ops = self._ops
        self._lock.acquire()
        try:
            if gen.phase in ("OPEN", "START"):
                gen.phase = "CLOSING"
            if self._request_slot is not None and self._request_slot is not pending_job and self._request_slot.phase == "QUEUED":
                qjob = self._request_slot
                qjob.phase = "COMMITTED"
                qjob.error = qjob.prebuilt_unavailable if self._first_fault is not None else qjob.prebuilt_shutdown
                qjob.done = True
                self._request_slot = None
                self._notify_locked()
        finally:
            self._lock.release()

        fd_fault = gen.fd_slots.custody_fault()
        if fd_fault is not None:
            self._record_first_fault_owner(fd_fault)
            if startup_error is not None and fd_fault == "fd_acquire_ambiguous":
                startup_error = gen.startup_req.prebuilt_fd_ambiguous
        if gen.fd_slots.unresolved_custody_fault() is not None:
            gen.unresolved_custody = True

        if not gen.unresolved_custody:
            gen.retirement_claiming = True
            for attempt in range(3):
                try:
                    self._retire_generation_pins(gen, ops)
                    break
                except Exception:
                    # Retired slots carry their original receipts. Retry only untouched closes.
                    fault = gen.fd_slots.unresolved_custody_fault()
                    if fault is not None or attempt == 2:
                        gen.unresolved_custody = True
                        self._record_first_fault_owner(fault or "retire_pre_call_failed")
                        break
                    _sleep_poll(_RETRY_SLICE_SECONDS)
            gen.retirement_claiming = False

        if gen.unresolved_custody:
            self._commit_unresolved_closing_and_park(gen, ticket, pending_job=pending_job, startup_error=startup_error)
            return

        # Final atomic M commit: store expected_exit=True, Closed, and dependent completions in exact order (A1).
        self._lock.acquire()
        try:
            gen.retirement_claiming = False
            gen.active_job = None
            ticket.expected_exit = True
            gen.phase = "CLOSED"
            if startup_error is not None and not gen.startup_req.done:
                gen.startup_req.ok = False
                gen.startup_req.error = startup_error
                gen.startup_req.done = True
            if pending_job is not None and not pending_job.done:
                pending_job.done = True
                if self._request_slot is pending_job:
                    self._request_slot = None
            self._notify_locked()
        finally:
            self._lock.release()

        # Test seam (A07): injecting an exception right after Closed publication must NEVER mark owner_dead!
        self._fire_site("retire_after_closed_commit")

    def _retire_generation_pins(self, gen: _GenerationRecord, ops: OsOps) -> None:
        slots = gen.fd_slots
        for slot, site in (
            (slots.trav_a, None), (slots.trav_b, None), (slots.text_fd, None), (slots.proc_read_fd, None),
            (slots.proc_read_recovery_fd, None),
            (slots.root_fd, "retire_before_root_close"), (slots.proc_fd, "retire_before_proc_close"),
            (slots.lock_fd, "retire_before_lock_close"),
        ):
            if slot is slots.lock_fd and (
                gen.unresolved_custody
                or any(pin.fd >= 0 or pin.unresolved_custody_fault() is not None for pin in slots.preceding_pins)
            ):
                gen.unresolved_custody = True
                return
            if site is not None and slot.fd >= 0:
                self._fire_site(site)
            _, reason = retire_fd_slot(slot, close_fn=ops.close)
            if reason is not None:
                self._record_first_fault_owner(reason)
            if slot.unresolved_custody_fault() is not None:
                gen.unresolved_custody = True
                return

    def _commit_unresolved_closing_and_park(
        self,
        gen: _GenerationRecord,
        ticket: _OwnerTicket,
        *,
        pending_job: _JobRecord | None,
        startup_error: BaseException | None,
    ) -> None:
        self._lock.acquire()
        try:
            gen.phase = "CLOSING"
            gen.unresolved_custody = True
            gen.retirement_claiming = False
            gen.active_job = None
            if startup_error is not None and not gen.startup_req.done:
                gen.startup_req.ok = False
                gen.startup_req.error = startup_error
                gen.startup_req.done = True
            if pending_job is not None and not pending_job.done:
                pending_job.done = True
                if self._request_slot is pending_job:
                    self._request_slot = None
            self._notify_locked()
        finally:
            self._lock.release()

        # Indefinite zero-work park keeping daemon owner & custody alive (Regime 2A MemoryError fallback: 250ms outside M).
        while True:
            need_sleep = False
            self._lock.acquire()
            try:
                try:
                    self._cond.wait(timeout=None)
                except MemoryError:
                    need_sleep = True
            finally:
                self._lock.release()
            if need_sleep:
                _sleep_poll(_UNRESOLVED_PARK_FALLBACK_SECONDS)


def get_default_manager() -> ScanContainmentManager:
    """Return the process-wide default ScanContainmentManager (off-main only)."""
    _assert_non_main_thread()
    global _DEFAULT_MANAGER
    _REGISTRY_LOCK.acquire()
    try:
        if _DEFAULT_MANAGER is None:
            _DEFAULT_MANAGER = ScanContainmentManager(environ=None)
        return _DEFAULT_MANAGER
    finally:
        _REGISTRY_LOCK.release()


# ── Worker child process entry point (unchanged bootstrap & rlimits) ────────


def _write_worker_file(path: str, data: bytes) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_TRUNC | os.O_NOFOLLOW)
    try:
        _write_all_fd(fd, data)
    finally:
        os.close(fd)


def _write_worker_status(job_dir: str, payload: dict[str, Any]) -> None:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    if len(raw) <= SCAN_STATUS_MAX_BYTES:
        _write_worker_file(os.path.join(job_dir, "status.json"), raw)


def _is_allocator_limit_error(exc: BaseException) -> bool:
    if _has_memory_error(exc):
        return True
    stack: list[BaseException] = [exc]
    seen: set[int] = set()
    while stack:
        cur = stack.pop()
        obj_id = id(cur)
        if obj_id in seen:
            continue
        seen.add(obj_id)
        if isinstance(cur, OSError) and cur.errno == errno.ENOMEM:
            return True
        if cur.__cause__ is not None:
            stack.append(cur.__cause__)
        if cur.__context__ is not None:
            stack.append(cur.__context__)
        for arg in getattr(cur, "args", ()):
            if isinstance(arg, BaseException):
                stack.append(arg)
    return False


def _apply_worker_rlimits(envelope: ScanJobEnvelope) -> bool:
    if resource is None:
        return False
    try:
        for rl, target, lock_hard in (
            (resource.RLIMIT_AS, MAX_WORKER_AS_BYTES, False),
            (resource.RLIMIT_DATA, MAX_WORKER_MEMORY_BYTES, False),
            (resource.RLIMIT_FSIZE, envelope.fsize_limit_bytes, True),
        ):
            _, hard = resource.getrlimit(rl)
            lim = target if hard == resource.RLIM_INFINITY else min(target, hard)
            resource.setrlimit(rl, (lim, lim if lock_hard else hard))
            if lock_hard and resource.getrlimit(rl) != (lim, lim):
                return False
    except (OSError, ValueError):
        return False
    return True


def _worker_entry_main(argv: list[str]) -> int:
    if len(argv) < 4 or not argv[1].isdigit() or int(argv[1]) <= 0 or argv[3] not in SCAN_JOB_ENVELOPES:
        os._exit(EXIT_F09_SETUP_FAULT)
    expected_ppid, job_dir, kind = int(argv[1]), argv[2], argv[3]
    envelope = SCAN_JOB_ENVELOPES[kind]
    if (
        not set_parent_death_sigkill(expected_ppid)
        or os.getpgrp() != os.getpid()
        or os.getsid(0) != os.getpid()
        or not disable_process_dumps()
        or not _apply_worker_rlimits(envelope)
    ):
        os._exit(EXIT_F09_SETUP_FAULT)
    signal.signal(signal.SIGXFSZ, signal.SIG_IGN)
    apply_temp_root_env(job_dir)
    for _env_key, _env_val in config.OCR_THREAD_ENV.items():
        os.environ[_env_key] = _env_val
    try:
        os.write(_BOOT_ACK_FD, _BOOT_ACK_BYTES)
        os.close(_BOOT_ACK_FD)
    except OSError:
        os._exit(EXIT_F09_SETUP_FAULT)
    try:
        events = _poll_fds((_READY_FD,), READY_HANDSHAKE_TIMEOUT_SECONDS)
        if not events or os.read(_READY_FD, 1) != _READY_BYTE:
            os._exit(EXIT_JOB_ERROR)
    except OSError:
        os._exit(EXIT_JOB_ERROR)
    finally:
        _close_fds(_READY_FD)

    sandbox = None
    try:
        mfd = os.open(os.path.join(job_dir, "manifest.json"), os.O_RDONLY | os.O_NOFOLLOW)
        try:
            raw_manifest = os.read(mfd, envelope.manifest_cap_bytes + 1)
        finally:
            os.close(mfd)
        if len(raw_manifest) > envelope.manifest_cap_bytes:
            os._exit(EXIT_JOB_ERROR)
        manifest = json.loads(raw_manifest.decode("utf-8"))
        if kind != "intake_count":
            from app.extractors.ocr import sandbox as _ocr_sandbox

            sandbox = _ocr_sandbox
            sandbox.configure_scan_worker_runtime(
                temp_root=job_dir,
                pdfium_python=manifest.get("pdfium_python"),
                tesseract_binary=manifest.get("tesseract_binary"),
                tessdata_prefix=manifest.get("tessdata_prefix"),
                controlled_env=dict(os.environ),
            )
        if kind == "startup_probe":
            assert sandbox is not None
            child = sandbox.contained_popen(
                [sys.executable, "-I", "-c", "import os, sys; os.write(1, f'{os.getpid()}\\n'.encode()); sys.stdin.read()"],
                as_bytes=None,
                cpu_seconds=5,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
            )
            try:
                assert child.stdout is not None
                reported = int(child.stdout.readline().decode("ascii").strip())
                if reported != child.pid:
                    os._exit(EXIT_F09_SETUP_FAULT)
                _write_worker_status(job_dir, {"ok": True, "child_pid": reported})
                child.wait()
            finally:
                sandbox.kill_and_reap(child, wait_s=1.0)
            os._exit(EXIT_F13_NATIVE_REAP_FAULT if sandbox.get_native_reap_fault() else EXIT_OK)

        worker_deadline = float(manifest["deadline_monotonic"])
        recog_deadline = float(manifest["recognition_deadline_monotonic"])
        if time.monotonic() >= worker_deadline:
            raise PDFExtractionTimeoutError("Worker deadline already expired")

        from app.core.scan_ocr_jobs import execute_scan_worker_job

        out_bytes = execute_scan_worker_job(
            kind,
            manifest["payload"],
            worker_deadline=worker_deadline,
            recognition_deadline=recog_deadline,
            result_cap_bytes=envelope.result_cap_bytes,
            tesseract_binary=manifest.get("tesseract_binary"),
        )
        if sandbox is not None and sandbox.get_native_reap_fault():
            os._exit(EXIT_F13_NATIVE_REAP_FAULT)
        if time.monotonic() >= worker_deadline:
            raise PDFExtractionTimeoutError("Worker deadline expired before output commit")
        peak_rss = _read_posix_peak_rss_bytes("self", require_hwm=True)
        if peak_rss is None or peak_rss <= 0:
            os._exit(EXIT_F09_TELEMETRY_FAULT)
        if peak_rss > int(manifest.get("memory_limit_bytes", MAX_WORKER_MEMORY_BYTES)):
            os._exit(EXIT_MEMORY_LIMIT)
        if len(out_bytes) > envelope.result_cap_bytes:
            _write_worker_status(job_dir, {"ok": False, "error_code": "OCR_ARTIFACT_TOO_LARGE"})
            os._exit(EXIT_ARTIFACT_TOO_LARGE)
        _write_worker_file(os.path.join(job_dir, envelope.result_filename), out_bytes)
        _write_worker_status(job_dir, {"ok": True, "peak_rss_bytes": peak_rss})
        os._exit(EXIT_F13_NATIVE_REAP_FAULT if (sandbox is not None and sandbox.get_native_reap_fault()) else EXIT_OK)
    except OSError as exc:
        if sandbox is not None and sandbox.get_native_reap_fault():
            os._exit(EXIT_F13_NATIVE_REAP_FAULT)
        if exc.errno == errno.ENOMEM or _is_allocator_limit_error(exc):
            os._exit(EXIT_MEMORY_LIMIT)
        if exc.errno == errno.EFBIG:
            try:
                _write_worker_status(job_dir, {"ok": False, "error_code": "OCR_ARTIFACT_TOO_LARGE"})
            except OSError:
                pass
            os._exit(EXIT_ARTIFACT_TOO_LARGE)
        if exc.errno in (errno.ENOSPC, errno.EDQUOT):
            try:
                _write_worker_status(job_dir, {"ok": False, "error_code": "OCR_STORAGE_QUOTA"})
            except OSError:
                pass
            os._exit(EXIT_STORAGE_QUOTA)
        os._exit(EXIT_JOB_ERROR)
    except BaseException as exc:
        if sandbox is not None and sandbox.get_native_reap_fault():
            os._exit(EXIT_F13_NATIVE_REAP_FAULT)
        if isinstance(exc, MemoryError) or _is_allocator_limit_error(exc):
            os._exit(EXIT_MEMORY_LIMIT)
        code = _classify_worker_exception(exc)
        try:
            _write_worker_status(job_dir, {"ok": False, "error_code": code, "detail": str(exc)[:240]})
        except OSError as io_exc:
            if io_exc.errno in (errno.ENOSPC, errno.EDQUOT):
                os._exit(EXIT_STORAGE_QUOTA)
        os._exit(EXIT_ARTIFACT_TOO_LARGE if code == "OCR_ARTIFACT_TOO_LARGE" else EXIT_JOB_ERROR)


def _classify_worker_exception(exc: BaseException) -> str:
    if isinstance(exc, ScanOCRArtifactTooLargeError):
        return "OCR_ARTIFACT_TOO_LARGE"
    if isinstance(exc, PDFPageLimitError):
        return "PDF_TOO_MANY_PAGES"
    if isinstance(exc, PDFResourceLimitError) or _is_allocator_limit_error(exc):
        return "PDF_RESOURCE_LIMIT_EXCEEDED"
    if isinstance(exc, PDFExtractionTimeoutError):
        return "PROCESSING_TIMEOUT"
    if isinstance(exc, InvalidPDFError) or type(exc).__name__ == "OCRInvalidPDFError":
        return "INVALID_OR_ENCRYPTED_PDF"
    if type(exc).__name__ == "OCREngineUnavailableError":
        return "OCR_ENGINE_UNAVAILABLE"
    if type(exc).__name__ == "OCRRenderError":
        return "OCR_RENDER_FAILED"
    return "INVALID_PAGE" if isinstance(exc, ValueError) else "PROCESSING_FAILED"


if __name__ == "__main__":
    raise SystemExit(_worker_entry_main(sys.argv))
