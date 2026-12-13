"""Local Experimental scan OCR containment runner, spawn helper, flat scratch, and worker entry."""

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
    SCAN_INSTANCE_MAX_BYTES, SCAN_INSTANCE_MAX_INODES, SCAN_JOB_ENVELOPES, SCAN_STATUS_MAX_BYTES,
    HostPreflightResult, ScanJobEnvelope, ScanJobOutcome,
    ScanOCRArtifactTooLargeError, ScanOCRCancelledError, ScanOCRContainmentUnavailableError,
    ScanOCRDisabledError, ScanOCREngineUnavailableError, ScanOCRRenderFailedError,
    ScanOCRStorageQuotaError, apply_temp_root_env, disable_process_dumps,
    revalidate_pinned_procfs, revalidate_pinned_root, scan_ocr_opt_in_requested,
    set_parent_death_sigkill, validate_scan_result_payload, verify_local_host_contract,
)
from app.core.worker import (
    COMPARISON_TIMEOUT_SECONDS, MAX_WORKER_AS_BYTES, MAX_WORKER_MEMORY_BYTES,
    READY_HANDSHAKE_TIMEOUT_SECONDS, RSS_POLL_INTERVAL_SECONDS,
    PDFExtractionTimeoutError, PDFResourceLimitError,
    WorkerBusyError, WorkerCrashedError, WorkerTimeoutError,
    _RSS_ZERO_RETRY_DELAYS_SECONDS, _has_memory_error,
    _read_posix_peak_rss_bytes, _read_posix_rss_bytes, worker_slots,
)
from app.extractors.pdf_extractor import InvalidPDFError, PDFPageLimitError

try:
    import fcntl
    import resource
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None
    resource = None

STOP_VERIFY_TIMEOUT_SECONDS = 1.0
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
_RESERVED_EXITS = frozenset({EXIT_F09_SETUP_FAULT, EXIT_F13_NATIVE_REAP_FAULT, EXIT_F09_TELEMETRY_FAULT})

# Alias kept so existing references to ScanRunResult stay valid without duplicating the dataclass.
ScanRunResult = ScanJobOutcome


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
        select.poll().poll(float(timeout_s) * 1000.0)


def _drain_fd_nonblock(fd: int) -> None:
    while True:
        try:
            chunk = os.read(fd, 64)
        except BlockingIOError:
            return
        except OSError:
            return
        if not chunk:
            return


def _default_list_proc() -> list[str]:
    return os.listdir("/proc")


def _default_read_proc_stat(pid: int) -> str:
    with open(f"/proc/{pid}/stat", "r", encoding="ascii", errors="replace") as fh:
        return fh.read()


def _default_stat_proc_pid(pid: int) -> os.stat_result:
    return os.stat(f"/proc/{pid}")


def _read_proc_stat_via_fd(proc_fd: int, proc_dev: int | None, pid: int) -> str:
    fd = os.open(f"{pid}/stat", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=proc_fd)
    try:
        if proc_dev is not None and os.fstat(fd).st_dev != proc_dev:
            raise OSError(errno.EXDEV, "proc stat device mismatch")
        chunks = bytearray()
        while True:
            chunk = os.read(fd, 4096)
            if not chunk:
                break
            chunks.extend(chunk)
        return chunks.decode("ascii", errors="replace")
    finally:
        os.close(fd)


def _read_rss_via_fd(proc_fd: int, proc_dev: int | None, pid: int) -> int | None:
    try:
        fd = os.open(f"{pid}/statm", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=proc_fd)
        try:
            if proc_dev is not None and os.fstat(fd).st_dev != proc_dev:
                return None
            raw = os.read(fd, 4096).decode("ascii", errors="replace")
        finally:
            os.close(fd)
        parts = raw.split()
        if len(parts) >= 2:
            return int(parts[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, AttributeError):
        return None
    return None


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


class ScanCancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._wake_w: int | None = None

    def cancel(self) -> None:
        self._event.set()
        with self._lock:
            if self._wake_w is not None:
                try:
                    os.write(self._wake_w, b"1")
                except OSError:
                    pass

    def is_cancelled(self) -> bool:
        return self._event.is_set()

    def wait(self, timeout: float) -> bool:
        return self._event.wait(timeout=max(0.0, timeout))

    def attach_wake_fd(self, fd: int) -> None:
        with self._lock:
            self._wake_w = fd
            if self._event.is_set():
                try:
                    os.write(fd, b"1")
                except OSError:
                    pass

    def detach_wake_fd(self) -> None:
        with self._lock:
            self._wake_w = None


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
    known_members: Collection[int] = (),
) -> GroupCensus:
    """Enumerate all numeric /proc entries without UID filtering and enforce leader/member invariants."""
    del leader_terminal  # leader remains unreaped through both active and terminal censuses
    try:
        names = ops.list_proc()
    except OSError:
        return GroupCensus(ok=False, error="proc_list_failed")
    live: list[int] = []
    members: list[int] = []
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
            state, pgrp, num_threads = parse_proc_stat(raw)
        except ValueError:
            return GroupCensus(ok=False, error="malformed_stat")
        if pgrp != pgid:
            continue
        if pid == leader_pid:
            leader_seen_in_group = True
        members.append(pid)
        if not _is_dead_member(state, num_threads):
            live.append(pid)

    if not leader_seen_in_group:
        return GroupCensus(ok=False, error="unreaped_leader_missing")

    for kpid in known_members:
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
            _, k_pgrp, _ = parse_proc_stat(raw)
        except ValueError:
            return GroupCensus(ok=False, error="known_member_malformed_stat")
        if k_pgrp == pgid:
            return GroupCensus(ok=False, error="census_omitted_group_member")
        return GroupCensus(ok=False, error="census_incomplete_view")

    return GroupCensus(ok=True, live_members=tuple(live), all_members=tuple(members))


@dataclass(slots=True)
class _FilePin:
    dev: int
    ino: int
    mode: int
    fd: int | None


@dataclass(slots=True)
class FlatJobScratch:
    unit_id: str
    dir_name: str
    dir_path: str
    dir_fd: int | None
    dir_dev: int
    dir_ino: int
    dir_mode: int
    pins: dict[str, _FilePin]
    reserved_bytes: int
    reserved_inodes: int

    def close_handles(self) -> None:
        for pin in self.pins.values():
            _close_fds(pin.fd)
            pin.fd = None
        _close_fds(self.dir_fd)
        self.dir_fd = None


def _stat_ok(
    st: os.stat_result, *, is_dir: bool, uid: int, mode: int, dev: int,
    ino: int | None = None, nlink: int | None = None,
) -> bool:
    if (stat.S_ISDIR(st.st_mode) if is_dir else stat.S_ISREG(st.st_mode)) is False:
        return False
    if st.st_uid != uid or stat.S_IMODE(st.st_mode) != mode or st.st_dev != dev:
        return False
    if ino is not None and st.st_ino != ino:
        return False
    return nlink is None or st.st_nlink == nlink


def _create_flat_job_scratch(
    root_fd: int, root_path: str, root_dev: int, envelope: ScanJobEnvelope, manifest_bytes: bytes,
    *, on_created: Callable[[FlatJobScratch], None],
) -> FlatJobScratch:
    if len(manifest_bytes) > envelope.manifest_cap_bytes:
        raise ValueError("manifest exceeds cap")
    uid, unit_id = os.geteuid(), secrets.token_hex(8)
    dir_name = f"job-{unit_id}"
    os.mkdir(dir_name, 0o700, dir_fd=root_fd)
    # Hand ownership immediately to the caller as soon as mkdir succeeds so partial writes never escape cleanup.
    scratch = FlatJobScratch(
        unit_id, dir_name, os.path.join(root_path, dir_name), None, root_dev, -1, 0o700, {},
        envelope.scratch_reservation_bytes, envelope.scratch_reservation_inodes,
    )
    on_created(scratch)

    dir_fd = os.open(dir_name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=root_fd)
    scratch.dir_fd = dir_fd
    dst, lst = os.fstat(dir_fd), os.lstat(dir_name, dir_fd=root_fd)
    if not _stat_ok(dst, is_dir=True, uid=uid, mode=0o700, dev=root_dev, nlink=2) or (lst.st_dev, lst.st_ino) != (dst.st_dev, dst.st_ino):
        raise ScanOCRContainmentUnavailableError("Job dir identity mismatch", reason="scratch_create_mismatch")
    scratch.dir_dev = int(dst.st_dev)
    scratch.dir_ino = int(dst.st_ino)

    for fname, fmode, data in (("manifest.json", 0o400, manifest_bytes), ("status.json", 0o600, b""), (envelope.result_filename, 0o600, b"")):
        wfd = os.open(fname, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=dir_fd)
        try:
            # Record and pin the exact inode BEFORE any write so partial writes are owned and verifiable.
            fst = os.fstat(wfd)
            if not _stat_ok(fst, is_dir=False, uid=uid, mode=0o600, dev=root_dev, nlink=1):
                raise ScanOCRContainmentUnavailableError("Scratch file mismatch", reason="scratch_create_mismatch")
            rfd = os.open(fname, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=dir_fd)
            rst = os.fstat(rfd)
            if (rst.st_dev, rst.st_ino) != (fst.st_dev, fst.st_ino):
                os.close(rfd)
                raise ScanOCRContainmentUnavailableError("Scratch pin mismatch", reason="scratch_create_mismatch")
            scratch.pins[fname] = _FilePin(int(fst.st_dev), int(fst.st_ino), 0o600, rfd)

            if data:
                _write_all_fd(wfd, data)
            if fmode != 0o600:
                os.fchmod(wfd, fmode)
                fst2 = os.fstat(wfd)
                if not _stat_ok(fst2, is_dir=False, uid=uid, mode=fmode, dev=root_dev, ino=int(fst.st_ino), nlink=1):
                    raise ScanOCRContainmentUnavailableError("Scratch chmod mismatch", reason="scratch_create_mismatch")
                scratch.pins[fname].mode = fmode
        finally:
            os.close(wfd)

    os.fchmod(dir_fd, 0o500)
    if stat.S_IMODE(os.fstat(dir_fd).st_mode) != 0o500:
        raise ScanOCRContainmentUnavailableError("Failed to set 0500 job dir", reason="scratch_chmod_failed")
    scratch.dir_mode = 0o500
    return scratch


def _read_pinned_bounded(scratch: FlatJobScratch, name: str, cap: int) -> tuple[bytes | None, str | None]:
    pin = scratch.pins.get(name)
    if pin is None or pin.fd is None or scratch.dir_fd is None:
        return None, "missing_pin"
    try:
        est, fst = os.lstat(name, dir_fd=scratch.dir_fd), os.fstat(pin.fd)
    except OSError:
        return None, "entry_stat_failed"
    uid = os.geteuid()
    if not _stat_ok(est, is_dir=False, uid=uid, mode=pin.mode, dev=pin.dev, ino=pin.ino, nlink=1) or (fst.st_dev, fst.st_ino) != (pin.dev, pin.ino):
        return None, "entry_identity_mismatch"
    try:
        os.lseek(pin.fd, 0, os.SEEK_SET)
        buf, want = bytearray(), cap + 1
        while len(buf) < want:
            chunk = os.read(pin.fd, min(65536, want - len(buf)))
            if not chunk:
                break
            buf.extend(chunk)
        return bytes(buf), None
    except OSError:
        return None, "entry_read_failed"


def _validate_and_cleanup_flat_scratch(root_fd: int, root_dev: int, scratch: FlatJobScratch, ops: OsOps) -> tuple[bool, str | None]:
    """Validate complete flat layout by exact (st_dev, st_ino) before deleting; stop on first fault."""
    uid = os.geteuid()
    try:
        if scratch.dir_fd is None or scratch.dir_ino < 0:
            return False, "dir_fd_closed"
        rst, dst = os.lstat(scratch.dir_name, dir_fd=root_fd), os.fstat(scratch.dir_fd)
        if not (_stat_ok(rst, is_dir=True, uid=uid, mode=scratch.dir_mode, dev=root_dev, ino=scratch.dir_ino, nlink=2)
                and _stat_ok(dst, is_dir=True, uid=uid, mode=scratch.dir_mode, dev=root_dev, ino=scratch.dir_ino, nlink=2)):
            return False, "job_dir_layout_mismatch"
        expected = set(scratch.pins.keys())
        if set(os.listdir(scratch.dir_fd)) != expected:
            return False, "unexpected_or_missing_entries"
        for name in sorted(expected):
            pin = scratch.pins[name]
            if pin.fd is None:
                return False, "missing_file_pin"
            est, fst = os.lstat(name, dir_fd=scratch.dir_fd), os.fstat(pin.fd)
            if not (_stat_ok(est, is_dir=False, uid=uid, mode=pin.mode, dev=root_dev, ino=pin.ino, nlink=1)
                    and (fst.st_dev, fst.st_ino, fst.st_nlink) == (pin.dev, pin.ino, 1)):
                return False, "file_identity_mismatch"
        if scratch.dir_mode != 0o700:
            os.fchmod(scratch.dir_fd, 0o700)
            scratch.dir_mode = 0o700
            if stat.S_IMODE(os.fstat(scratch.dir_fd).st_mode) != 0o700:
                return False, "dir_chmod_restore_failed"
        for name in sorted(expected):
            pin = scratch.pins[name]
            est = os.lstat(name, dir_fd=scratch.dir_fd)
            if not _stat_ok(est, is_dir=False, uid=uid, mode=pin.mode, dev=root_dev, ino=pin.ino, nlink=1):
                return False, "pre_unlink_identity_mismatch"
            ops.unlink(name, dir_fd=scratch.dir_fd)
            if pin.fd is None:
                return False, "missing_file_pin"
            fst_after = os.fstat(pin.fd)
            if (fst_after.st_dev, fst_after.st_ino) != (pin.dev, pin.ino) or fst_after.st_nlink != 0:
                return False, "post_unlink_link_survived"
            os.close(pin.fd)
            pin.fd = None
        if os.listdir(scratch.dir_fd):
            return False, "dir_not_empty_after_unlink"
        rst2 = os.lstat(scratch.dir_name, dir_fd=root_fd)
        if not _stat_ok(rst2, is_dir=True, uid=uid, mode=0o700, dev=root_dev, ino=scratch.dir_ino, nlink=2):
            return False, "pre_rmdir_identity_mismatch"
        ops.rmdir(scratch.dir_name, dir_fd=root_fd)
        # Keep dir_fd open through post-rmdir check to prove our exact directory inode was unlinked.
        dst_after = os.fstat(scratch.dir_fd)
        if (dst_after.st_dev, dst_after.st_ino) != (root_dev, scratch.dir_ino) or dst_after.st_nlink != 0:
            return False, "post_rmdir_link_survived"
        os.close(scratch.dir_fd)
        scratch.dir_fd = None
        try:
            os.lstat(scratch.dir_name, dir_fd=root_fd)
        except FileNotFoundError:
            return True, None
        return False, "dir_present_after_rmdir"
    except OSError:
        return False, "cleanup_os_error"
    finally:
        scratch.close_handles()


@dataclass(slots=True)
class _SpawnCell:
    executable: str
    argv: list[str]
    env: dict[str, str]
    file_actions: list[tuple[Any, ...]]
    dispatched: bool = False
    done: bool = False
    pid: int | None = None
    error: BaseException | None = None
    helper_failed: bool = False


class _SpawnHelper:
    """API-lifespan spawn-only thread; finally completes any pending cell and publishes unexpected death."""

    def __init__(self, spawn_fn: Callable[..., int], *, on_unexpected_death: Callable[[], None] | None = None) -> None:
        self._spawn_fn = spawn_fn
        self._on_unexpected_death = on_unexpected_death
        self._lock = threading.Lock()
        self._req_cv = threading.Condition(self._lock)
        self._rep_cv = threading.Condition(self._lock)
        self._started = threading.Event()
        self._pending: _SpawnCell | None = None
        self._stop = self._dead = False
        self.tid: int | None = None
        self._thread = threading.Thread(target=self._run, name="scan-ocr-spawn-helper", daemon=True)

    def start(self) -> None:
        self._thread.start()
        self._started.wait(timeout=5.0)

    def is_healthy(self) -> bool:
        with self._lock:
            return (not self._dead) and (not self._stop) and self._thread.is_alive()

    def _run(self) -> None:
        cur: _SpawnCell | None = None
        local_pid: int | None = None
        self.tid = threading.get_native_id()
        self._started.set()
        try:
            while True:
                with self._lock:
                    while self._pending is None and not self._stop:
                        self._req_cv.wait()
                    if self._stop and self._pending is None:
                        return
                    cur = self._pending
                    assert cur is not None
                    cur.dispatched = True
                local_pid, err = None, None
                try:
                    local_pid = self._spawn_fn(cur.executable, cur.argv, cur.env, file_actions=cur.file_actions, setsid=True)
                except Exception as exc:
                    err = exc
                with self._lock:
                    if not cur.done:
                        cur.pid, cur.error, cur.done = local_pid, err, True
                    self._pending = cur = None
                    local_pid = None
                    self._rep_cv.notify_all()
        except BaseException:
            return
        finally:
            unexpected = False
            with self._lock:
                self._dead = True
                unexpected = not self._stop
                for cell in (cur, self._pending):
                    if cell is not None and not cell.done:
                        if cell.pid is None and local_pid is not None:
                            cell.pid = local_pid
                        cell.helper_failed = cell.done = True
                self._pending = None
                self._rep_cv.notify_all()
            if unexpected and self._on_unexpected_death is not None:
                try:
                    self._on_unexpected_death()
                except BaseException:
                    pass

    def spawn(self, executable: str, argv: list[str], env: dict[str, str], file_actions: list[tuple[Any, ...]]) -> _SpawnCell:
        cell = _SpawnCell(executable, argv, env, file_actions)
        with self._lock:
            if self._dead or self._stop or not self._thread.is_alive():
                cell.helper_failed = cell.done = True
                return cell
            self._pending = cell
            self._req_cv.notify()
            while not cell.done:
                self._rep_cv.wait()
            return cell

    def stop(self) -> None:
        with self._lock:
            self._stop = True
            self._req_cv.notify_all()
        if self._thread.is_alive():
            self._thread.join(timeout=2.0)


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


def _release_lifecycle_resources(
    helper: _SpawnHelper | None, lock_fd: int | None, preflight: HostPreflightResult | None,
) -> None:
    if helper is not None:
        helper.stop()
    _close_fds(lock_fd)
    if preflight is not None:
        preflight.close()


class ScanContainmentManager:
    """Single-owner Local containment lifecycle, fixed scratch ledger, and 2-state latch."""

    def __init__(
        self, *, environ: Mapping[str, str] | None = None, ops: OsOps | None = None,
        mountinfo_path: str = "/proc/self/mountinfo", swaps_path: str = "/proc/swaps",
        core_pattern_path: str = "/proc/sys/kernel/core_pattern",
    ) -> None:
        self._environ = dict(os.environ if environ is None else environ)
        self._ops = ops or OsOps()
        self._mountinfo_path, self._swaps_path, self._core_pattern_path = mountinfo_path, swaps_path, core_pattern_path
        self._lifecycle_lock = threading.Lock()
        self._gate_lock = threading.Lock()
        self._owner_done = threading.Event()
        self._owner_done.set()
        self.state = "CLOSED"
        self.latch_reason: str | None = None
        self._scan_active = False
        self._active_cancel: ScanCancelToken | None = None
        self._active_wake_w: int | None = None
        self._shutdown_pending = False
        self._preflight: HostPreflightResult | None = None
        self._root_path = ""
        self._lock_fd: int | None = None
        self._helper: _SpawnHelper | None = None
        self.reserved_bytes = self.reserved_inodes = 0
        self._quarantine_records: list[QuarantineRecord] = []

    @property
    def is_open(self) -> bool:
        return self.state == "OPEN"

    @property
    def is_latched(self) -> bool:
        return self.state == "LATCHED"

    @property
    def shutdown_pending(self) -> bool:
        return self._shutdown_pending

    @property
    def quarantined_bytes(self) -> int:
        return sum(r.reserved_bytes for r in self._quarantine_records)

    @property
    def quarantined_inodes(self) -> int:
        return sum(r.reserved_inodes for r in self._quarantine_records)

    @property
    def quarantine_records(self) -> tuple[QuarantineRecord, ...]:
        return tuple(self._quarantine_records)

    @property
    def host_diagnostics(self) -> dict[str, Any]:
        pf = self._preflight
        return {
            "state": self.state, "latch_reason": self.latch_reason,
            "shutdown_pending": self._shutdown_pending,
            "active_swap": pf.active_swap if pf else None,
            "core_pattern_external": pf.core_pattern_external if pf else None,
            "reserved_bytes": self.reserved_bytes, "reserved_inodes": self.reserved_inodes,
            "quarantined_bytes": self.quarantined_bytes, "quarantined_inodes": self.quarantined_inodes,
            "quarantine_count": len(self._quarantine_records),
        }

    def _latch(self, reason: str, *, scratch: FlatJobScratch | None = None, disposition: str = "latched") -> None:
        with self._gate_lock:
            self.state = "LATCHED"
            self.latch_reason = self.latch_reason or reason
            if scratch is not None:
                self._quarantine_records.append(
                    QuarantineRecord(scratch.unit_id, reason, scratch.reserved_bytes, scratch.reserved_inodes, disposition)
                )

    def _on_helper_unexpected_death(self) -> None:
        with self._gate_lock:
            self.state = "LATCHED"
            self.latch_reason = self.latch_reason or "spawn_helper_died"
            if self._active_wake_w is not None:
                try:
                    os.write(self._active_wake_w, b"H")
                except OSError:
                    pass

    def _is_helper_faulted_locked(self) -> str | None:
        if self.state == "LATCHED":
            return self.latch_reason or "containment_latched"
        if self._helper is None or not self._helper.is_healthy():
            self.state = "LATCHED"
            self.latch_reason = self.latch_reason or "spawn_helper_died"
            return self.latch_reason
        return None

    def _check_helper_faulted(self) -> str | None:
        with self._gate_lock:
            return self._is_helper_faulted_locked()

    def _effective_ops(self) -> OsOps:
        pf = self._preflight
        base = self._ops
        if pf is None or pf.proc_fd is None:
            return base
        pfd, pdev = pf.proc_fd, pf.proc_dev
        return OsOps(
            monotonic=base.monotonic,
            posix_spawn=base.posix_spawn,
            killpg=base.killpg,
            kill=base.kill,
            waitid=base.waitid,
            waitpid=base.waitpid,
            list_proc=(lambda fd=pfd: os.listdir(fd)) if base.list_proc is _default_list_proc else base.list_proc,
            read_proc_stat=(lambda pid, fd=pfd, dv=pdev: _read_proc_stat_via_fd(fd, dv, pid)) if base.read_proc_stat is _default_read_proc_stat else base.read_proc_stat,
            stat_proc_pid=(lambda pid, fd=pfd: os.stat(str(pid), dir_fd=fd, follow_symlinks=False)) if base.stat_proc_pid is _default_stat_proc_pid else base.stat_proc_pid,
            read_rss=(lambda pid, fd=pfd, dv=pdev: _read_rss_via_fd(fd, dv, pid)) if base.read_rss is _read_posix_rss_bytes else base.read_rss,
            unlink=base.unlink,
            rmdir=base.rmdir,
            census_group=base.census_group,
        )

    def startup(self) -> None:
        """Verify Local host contract, acquire root lock, check residue, and run live startup probe."""
        self._startup_internal(run_probe=True)

    def _startup_for_test(self, *, run_probe: bool = True) -> None:
        """Private test harness seam allowing synthetic tests to skip the live probe when needed."""
        self._startup_internal(run_probe=run_probe)

    def _startup_internal(self, *, run_probe: bool) -> None:
        if not scan_ocr_opt_in_requested(self._environ):
            raise ScanOCRDisabledError("First-class OCR is disabled", reason="opt_in_absent")
        with self._lifecycle_lock:
            with self._gate_lock:
                if self.state == "LATCHED":
                    raise ScanOCRContainmentUnavailableError("Containment latched", reason=self.latch_reason)
                if self.state == "SHUTTING_DOWN" or self._shutdown_pending:
                    raise ScanOCRContainmentUnavailableError("Containment shutdown in progress", reason="shutdown_in_progress")
                if self.state == "OPEN":
                    fault = self._is_helper_faulted_locked()
                    if fault is not None:
                        raise ScanOCRContainmentUnavailableError("Containment unavailable", reason=fault)
                    return

            pf = verify_local_host_contract(
                environ=self._environ, mountinfo_path=self._mountinfo_path,
                swaps_path=self._swaps_path, core_pattern_path=self._core_pattern_path,
            )
            if not pf.ok or pf.root_fd is None or pf.root_dev is None or pf.root_ino is None or pf.root_mnt_id is None or pf.proc_fd is None:
                pf.close()
                raise ScanOCRContainmentUnavailableError("Host contract failed", reason=pf.reason)

            lfd: int | None = None
            try:
                lfd = self._acquire_root_lock(pf)
            except BaseException:
                pf.close()
                raise

            self._preflight = pf
            self._root_path = self._environ["OCR_FIRST_CLASS_TMP_ROOT"]
            self._lock_fd = lfd

            try:
                residue = [e for e in os.listdir(pf.root_fd) if e != _ROOT_LOCK_NAME]
                if residue:
                    with self._gate_lock:
                        self.state = "LATCHED"
                        self.latch_reason = self.latch_reason or "startup_residue"
                        self._quarantine_records.append(
                            QuarantineRecord("startup-residue", "startup_residue", 0, len(residue), "startup_blocked")
                        )
                    raise ScanOCRContainmentUnavailableError("Unrecognized residue blocks startup", reason="startup_residue")

                self._helper = _SpawnHelper(self._ops.posix_spawn, on_unexpected_death=self._on_helper_unexpected_death)
                self._helper.start()
                with self._gate_lock:
                    if self.state != "LATCHED":
                        self.state = "STARTING"
                if run_probe:
                    self._run_startup_probe()
                with self._gate_lock:
                    if self.state != "STARTING":
                        raise ScanOCRContainmentUnavailableError("Probe latched containment", reason=self.latch_reason)
                    fault = self._is_helper_faulted_locked()
                    if fault is not None:
                        raise ScanOCRContainmentUnavailableError("Spawn helper unhealthy after probe", reason=fault)
                    self.state = "OPEN"
            except BaseException:
                release_all = False
                helper_to_stop: _SpawnHelper | None = None
                lock_to_close: int | None = None
                pf_to_close: HostPreflightResult | None = None
                with self._gate_lock:
                    if self.state != "LATCHED":
                        self.state = "CLOSED"
                        release_all = True
                    if not self._scan_active:
                        helper_to_stop = self._helper
                        self._helper = None
                        if release_all:
                            lock_to_close = self._lock_fd
                            pf_to_close = self._preflight
                            self._lock_fd = None
                            self._preflight = None
                _release_lifecycle_resources(helper_to_stop, lock_to_close, pf_to_close)
                raise

    @staticmethod
    def _acquire_root_lock(pf: HostPreflightResult) -> int:
        assert pf.root_fd is not None and pf.root_dev is not None
        uid = os.geteuid()
        try:
            lfd = os.open(_ROOT_LOCK_NAME, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600, dir_fd=pf.root_fd)
        except OSError as exc:
            raise ScanOCRContainmentUnavailableError("Unable to open root lock", reason="root_lock_open_failed") from exc
        try:
            lst = os.fstat(lfd)
            if not _stat_ok(lst, is_dir=False, uid=uid, mode=0o600, dev=pf.root_dev, nlink=1):
                raise ScanOCRContainmentUnavailableError("Root lock identity invalid", reason="root_lock_invalid")
            try:
                fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise ScanOCRContainmentUnavailableError("Root lock contended", reason="root_lock_contention") from exc
            chk = os.lstat(_ROOT_LOCK_NAME, dir_fd=pf.root_fd)
            if (chk.st_dev, chk.st_ino) != (lst.st_dev, lst.st_ino):
                raise ScanOCRContainmentUnavailableError("Root lock replaced", reason="root_lock_replaced")
            return lfd
        except BaseException:
            os.close(lfd)
            raise

    def _run_startup_probe(self) -> None:
        cancel = ScanCancelToken()
        seen: dict[str, Any] = {"both": False, "child_pid": None}

        def _probe_poll(wpid: int, census: GroupCensus, scratch: FlatJobScratch, known_members: set[int]) -> None:
            if seen["child_pid"] is None:
                st_bytes, st_err = _read_pinned_bounded(scratch, "status.json", SCAN_STATUS_MAX_BYTES)
                if st_err is None and st_bytes:
                    try:
                        parsed = json.loads(st_bytes.decode("utf-8"), parse_constant=_reject_json_constant)
                    except (UnicodeDecodeError, ValueError):
                        parsed = None
                    if isinstance(parsed, dict) and parsed.get("ok") is True:
                        cpid = parsed.get("child_pid")
                        if type(cpid) is int and cpid > 0 and cpid != wpid:
                            seen["child_pid"] = cpid
                            known_members.add(cpid)
            target_cpid = seen["child_pid"]
            if target_cpid is not None and wpid in census.live_members and target_cpid in census.live_members:
                seen["both"] = True
                cancel.cancel()

        try:
            self._run_job_internal(
                "startup_probe", {}, cancel_token=cancel, timeout_s=min(5.0, COMPARISON_TIMEOUT_SECONDS),
                memory_limit_bytes=MAX_WORKER_MEMORY_BYTES, worker_entry=None, on_poll=None,
                allow_starting=True, probe_observer=_probe_poll,
            )
        except ScanOCRCancelledError:
            if not seen["both"] or self.state == "LATCHED":
                self._latch("startup_probe_incomplete")
                raise ScanOCRContainmentUnavailableError("Startup probe incomplete", reason="startup_probe_incomplete")
            return
        except ScanOCRContainmentUnavailableError:
            raise
        except Exception as exc:
            self._latch("startup_probe_failed")
            raise ScanOCRContainmentUnavailableError("Startup probe failed", reason="startup_probe_failed") from exc
        self._latch("startup_probe_unexpected_success")
        raise ScanOCRContainmentUnavailableError("Startup probe exited unexpectedly", reason="startup_probe_unexpected_success")

    def shutdown(self, *, timeout_s: float = 5.0) -> bool:
        """Close admission, cancel active owner, and retain helper/root/flock until owner finishes."""
        with self._lifecycle_lock:
            with self._gate_lock:
                has_resources = (
                    self._scan_active or self._helper is not None
                    or self._lock_fd is not None or self._preflight is not None
                )
                if not has_resources and not self._shutdown_pending:
                    if self.state != "LATCHED":
                        self.state = "SHUTDOWN"
                    return True
                if self.state != "LATCHED":
                    self.state = "SHUTTING_DOWN"
                active_cancel = self._active_cancel
            if active_cancel is not None:
                active_cancel.cancel()
            self._owner_done.wait(timeout=max(0.0, float(timeout_s)))
            with self._gate_lock:
                if self._scan_active:
                    # Keep helper, root_fd and flock intact until owner posts a terminal disposition.
                    self._shutdown_pending = True
                    return False
                helper, lock_fd, preflight = self._helper, self._lock_fd, self._preflight
                self._helper = None
                self._lock_fd = None
                self._preflight = None
                self._shutdown_pending = False
                if self.state != "LATCHED":
                    self.state = "SHUTDOWN"
            _release_lifecycle_resources(helper, lock_fd, preflight)
            return True

    def _run_census(
        self, pgid: int, leader_pid: int, *, leader_terminal: bool,
        ops: OsOps, known_members: Collection[int] = (),
    ) -> GroupCensus:
        if ops.census_group is not None:
            res = ops.census_group(pgid, leader_pid, leader_terminal=leader_terminal, ops=ops)
            if res.ok and leader_pid not in res.all_members:
                return GroupCensus(ok=False, error="unreaped_leader_missing")
            return res
        return census_process_group(
            pgid, leader_pid, leader_terminal=leader_terminal, ops=ops, known_members=known_members,
        )

    def _confirm_gone_or_dead(self, mpid: int, ops: OsOps) -> bool:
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

    def _wait_wake_or_timeout(self, wake_r: int, timeout_s: float) -> bool:
        if timeout_s <= 0.0:
            return False
        events = _poll_fds((wake_r,), timeout_s)
        for fd, ev in events:
            if fd == wake_r:
                if ev & select.POLLIN:
                    _drain_fd_nonblock(wake_r)
                return True
        return False

    def _retry_zero_rss(
        self, mpid: int, limit_dl: float, wake_r: int, token: ScanCancelToken,
        ops: OsOps, stop_check: Callable[[], bool],
    ) -> int | None:
        rss: int | None = 0
        for delay in _RSS_ZERO_RETRY_DELAYS_SECONDS:
            rem = limit_dl - ops.monotonic()
            if rem <= 0.0 or token.is_cancelled() or self._check_helper_faulted() is not None or stop_check():
                break
            if self._wait_wake_or_timeout(wake_r, min(delay, rem)):
                if token.is_cancelled() or self._check_helper_faulted() is not None or stop_check():
                    break
            rss = ops.read_rss(mpid)
            if rss is None or rss > 0:
                break
        return rss

    def run_job(
        self, kind: str, payload: dict[str, Any], *,
        cancel_token: ScanCancelToken | None = None, timeout_s: float | None = None,
    ) -> ScanJobOutcome:
        """Run one allowlisted scan job through the fixed trusted worker entry."""
        return self._run_job_internal(
            kind, payload, cancel_token=cancel_token, timeout_s=timeout_s,
            memory_limit_bytes=None, worker_entry=None, on_poll=None, allow_starting=False,
        )

    def _run_job_for_test(
        self, kind: str, payload: dict[str, Any], *, cancel_token: ScanCancelToken | None = None,
        timeout_s: float | None = None, memory_limit_bytes: int | None = None,
        worker_entry: str | None = None, on_poll: Callable[[int, GroupCensus], None] | None = None,
    ) -> ScanJobOutcome:
        """Private test harness seam exposing synthetic entry/poll/limit overrides."""
        return self._run_job_internal(
            kind, payload, cancel_token=cancel_token, timeout_s=timeout_s,
            memory_limit_bytes=memory_limit_bytes, worker_entry=worker_entry, on_poll=on_poll, allow_starting=False,
        )

    def _run_job_internal(
        self, kind: str, payload: dict[str, Any], *, cancel_token: ScanCancelToken | None,
        timeout_s: float | None, memory_limit_bytes: int | None, worker_entry: str | None,
        on_poll: Callable[[int, GroupCensus], None] | None, allow_starting: bool,
        probe_observer: Callable[[int, GroupCensus, FlatJobScratch, set[int]], None] | None = None,
    ) -> ScanJobOutcome:
        if not scan_ocr_opt_in_requested(self._environ):
            raise ScanOCRDisabledError("First-class OCR is disabled", reason="opt_in_absent")
        envelope = SCAN_JOB_ENVELOPES.get(kind)
        if envelope is None:
            raise ValueError(f"Unsupported scan job kind: {kind!r}")
        eff_timeout_s = COMPARISON_TIMEOUT_SECONDS if timeout_s is None else float(timeout_s)
        if not math.isfinite(eff_timeout_s) or eff_timeout_s < 0.0:
            raise ValueError("timeout_s must be a non-negative finite number")
        eff_mem = MAX_WORKER_MEMORY_BYTES if memory_limit_bytes is None else int(memory_limit_bytes)
        if eff_mem <= 0:
            raise ValueError("memory_limit_bytes must be positive")
        token = cancel_token or ScanCancelToken()
        if token.is_cancelled():
            raise ScanOCRCancelledError("Cancelled before admission")

        with self._gate_lock:
            allowed = ("OPEN", "STARTING") if allow_starting else ("OPEN",)
            if self.state == "LATCHED":
                raise ScanOCRContainmentUnavailableError("Containment latched", reason=self.latch_reason or "containment_latched")
            if (self.state not in allowed or self._preflight is None
                    or self._preflight.root_fd is None or self._preflight.proc_fd is None):
                raise ScanOCRContainmentUnavailableError("Containment unavailable", reason=self.latch_reason or "not_ready")
            helper_fault = self._is_helper_faulted_locked()
            if helper_fault is not None:
                raise ScanOCRContainmentUnavailableError("Containment unavailable", reason=helper_fault)
            if self._scan_active or not _worker_mod.worker_slots.acquire(blocking=False):
                raise WorkerBusyError()
            self._scan_active, self._active_cancel = True, token
            self._owner_done.clear()

        ops = self._effective_ops()
        scratch: FlatJobScratch | None = None
        charge_held = False
        release_charge = False
        release_slot = False
        scratch_disposed = False
        dispatch_attempted = False
        spawned_pid: int | None = None
        stop_verified = False
        owned_fds: set[int] = set()
        boot_r = boot_w = ready_r = ready_w = wake_r = wake_w = -1
        run_st: dict[str, Any] = {
            "ready_w": -1, "waitid_status": None, "wait_lost": False,
            "stop_reason": None, "fault": None, "keep_slot": False,
            "max_group_rss": 0, "api_rss": None, "known_members": set(),
        }

        def _track(fd: int) -> int:
            owned_fds.add(fd)
            return fd

        def _close_owned(*fds: int) -> None:
            for fd in fds:
                if fd >= 0:
                    owned_fds.discard(fd)
                    _close_fds(fd)

        try:
            t_start = ops.monotonic()
            deadline = t_start + eff_timeout_s
            real_clock = ops.monotonic is time.monotonic
            real_anchor = t_start if real_clock else time.monotonic()
            abs_deadline = deadline if real_clock else (real_anchor + eff_timeout_s)
            recog_deadline = min(
                real_anchor + config.OCR_TOTAL_BUDGET_SECONDS,
                abs_deadline - config.OCR_RESERVE_SECONDS,
            )

            pf = self._preflight
            assert (pf is not None and pf.root_fd is not None and pf.root_dev is not None
                    and pf.root_ino is not None and pf.root_mnt_id is not None
                    and pf.proc_fd is not None and pf.proc_dev is not None and pf.proc_mnt_id is not None)
            try:
                revalidate_pinned_procfs(pf.proc_fd, pf.proc_dev, pf.proc_mnt_id, mountinfo_path=self._mountinfo_path)
                revalidate_pinned_root(
                    pf.root_fd, pf.root_dev, pf.root_ino, pf.root_mnt_id,
                    envelope.scratch_reservation_bytes, envelope.scratch_reservation_inodes,
                    mountinfo_path=self._mountinfo_path, proc_fd=pf.proc_fd,
                )
            except ScanOCRContainmentUnavailableError as exc:
                self._latch(exc.reason or "root_revalidation_failed")
                raise

            with self._gate_lock:
                if (self.reserved_bytes + envelope.scratch_reservation_bytes > SCAN_INSTANCE_MAX_BYTES
                        or self.reserved_inodes + envelope.scratch_reservation_inodes > SCAN_INSTANCE_MAX_INODES):
                    raise ScanOCRStorageQuotaError("Instance scratch quota exhausted")
                self.reserved_bytes += envelope.scratch_reservation_bytes
                self.reserved_inodes += envelope.scratch_reservation_inodes
                charge_held = True

            manifest = {
                "kind": kind,
                "payload": payload,
                "deadline_monotonic": abs_deadline,
                "recognition_deadline_monotonic": recog_deadline,
                "memory_limit_bytes": eff_mem,
                "pdfium_python": pf.pdfium_python,
                "tesseract_binary": pf.tesseract_binary,
                "tessdata_prefix": pf.tessdata_prefix,
            }
            manifest_bytes = json.dumps(manifest, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")

            def _bind_scratch(created: FlatJobScratch) -> None:
                nonlocal scratch
                scratch = created

            try:
                scratch = _create_flat_job_scratch(
                    pf.root_fd, self._root_path, pf.root_dev, envelope, manifest_bytes, on_created=_bind_scratch,
                )
            except ScanOCRContainmentUnavailableError as exc:
                if scratch is not None:
                    scratch.close_handles()
                    self._latch(exc.reason or "scratch_create_failed", scratch=scratch, disposition="scratch_create_fault")
                    scratch_disposed = True
                else:
                    self._latch(exc.reason or "scratch_create_failed")
                raise
            except OSError as exc:
                if exc.errno in (errno.ENOSPC, errno.EDQUOT):
                    if scratch is None:
                        raise ScanOCRStorageQuotaError("Scratch tmpfs exhausted") from exc
                    ok_clean, clean_reason = _validate_and_cleanup_flat_scratch(pf.root_fd, pf.root_dev, scratch, ops)
                    if ok_clean:
                        scratch_disposed = True
                        release_charge = True
                        raise ScanOCRStorageQuotaError("Scratch tmpfs exhausted") from exc
                    self._latch(clean_reason or "partial_scratch_cleanup_failed", scratch=scratch, disposition="partial_staging_quarantined")
                    scratch_disposed = True
                    raise ScanOCRContainmentUnavailableError("Partial scratch cleanup failed", reason=clean_reason) from exc
                if scratch is not None:
                    scratch.close_handles()
                    self._latch("scratch_create_os_error", scratch=scratch, disposition="scratch_create_fault")
                    scratch_disposed = True
                else:
                    self._latch("scratch_create_os_error")
                raise ScanOCRContainmentUnavailableError("Scratch creation failed", reason="scratch_create_os_error") from exc

            # Track every single pipe, devnull, and duplicated FD as acquired so partial setup unwinds cleanly.
            boot_r, boot_w = os.pipe()
            _track(boot_r)
            _track(boot_w)
            ready_r, ready_w = os.pipe()
            _track(ready_r)
            _track(ready_w)
            wake_r, wake_w = os.pipe()
            _track(wake_r)
            _track(wake_w)
            os.set_blocking(wake_r, False)
            os.set_blocking(wake_w, False)
            os.set_blocking(ready_w, False)
            token.attach_wake_fd(wake_w)
            with self._gate_lock:
                self._active_wake_w = wake_w
                if self._is_helper_faulted_locked() is not None:
                    try:
                        os.write(wake_w, b"H")
                    except OSError:
                        pass

            dn_r = _track(os.open(os.devnull, os.O_RDONLY | os.O_CLOEXEC))
            dn_w = _track(os.open(os.devnull, os.O_WRONLY | os.O_CLOEXEC))
            mapped: list[int] = []
            for src_fd in (dn_r, dn_w, dn_w, boot_w, ready_r):
                mapped.append(_track(fcntl.fcntl(src_fd, fcntl.F_DUPFD_CLOEXEC, _CLOSEFROM_FD)))
            temp_fds = [dn_r, dn_w, *mapped]
            actions: list[tuple[Any, ...]] = (
                [(os.POSIX_SPAWN_DUP2, src, dst) for dst, src in enumerate(mapped)]
                + [(os.POSIX_SPAWN_CLOSEFROM, _CLOSEFROM_FD)]
            )

            child_env = {
                "PATH": "/usr/local/bin:/usr/bin:/bin", "LANG": "C.UTF-8", "LC_ALL": "C.UTF-8",
                "PYTHONNOUSERSITE": "1", "MALLOC_ARENA_MAX": "2",
                "TMPDIR": scratch.dir_path, "TEMP": scratch.dir_path, "TMP": scratch.dir_path, **config.OCR_THREAD_ENV,
            }
            if pf.tessdata_prefix:
                child_env["TESSDATA_PREFIX"] = pf.tessdata_prefix
            argv = [sys.executable, "-I", _THIS_FILE if worker_entry is None else worker_entry, str(os.getpid()), scratch.dir_path, kind]

            assert self._helper is not None
            dispatch_attempted = True
            cell = self._helper.spawn(sys.executable, argv, child_env, actions)
            # Record spawn ownership IMMEDIATELY before any fallible work.
            if cell.pid is not None:
                spawned_pid = cell.pid
                run_st["known_members"].add(spawned_pid)

            _close_owned(*temp_fds, boot_w, ready_r)
            boot_w = ready_r = -1

            if spawned_pid is None:
                if cell.helper_failed and not cell.dispatched:
                    # Launch rejected before dispatch -> proved no child was created; do not retain extra slot.
                    release_slot = True
                    scratch.close_handles()
                    self._latch("spawn_helper_failed", scratch=scratch, disposition="helper_dead_before_dispatch")
                    scratch_disposed = True
                    raise ScanOCRContainmentUnavailableError("Spawn helper died before dispatch", reason="spawn_helper_failed")
                if cell.helper_failed:
                    # True unknown in-flight spawn -> retain SEC15B slot and quarantine scratch.
                    release_slot = False
                    scratch.close_handles()
                    self._latch("spawn_helper_failed", scratch=scratch, disposition="unknown_spawn")
                    scratch_disposed = True
                    raise ScanOCRContainmentUnavailableError("Spawn helper failed in flight", reason="spawn_helper_failed")
                # Clean posix_spawn exception -> proved no child was created.
                release_slot = True
                ok_clean, clean_reason = _validate_and_cleanup_flat_scratch(pf.root_fd, pf.root_dev, scratch, ops)
                if not ok_clean:
                    self._latch(clean_reason or "cleanup_failed", scratch=scratch, disposition="cleanup_failed_no_child")
                    scratch_disposed = True
                    raise ScanOCRContainmentUnavailableError("Scratch cleanup failed", reason=clean_reason)
                scratch_disposed = True
                release_charge = True
                raise WorkerCrashedError("Failed to spawn scan worker") from cell.error

            # Ownership of spawned_pid is now recorded; route ALL exceptions through stop/verify & terminal disposition.
            run_st["ready_w"] = ready_w
            if cell.helper_failed:
                run_st["fault"] = "spawn_helper_failed"
            monitor_base_exc: BaseException | None = None
            try:
                self._run_handshake_and_poll(
                    spawned_pid, boot_r, ready_w, wake_r, token, deadline, eff_mem, ops,
                    scratch, on_poll, probe_observer, run_st,
                    close_ready_fd=lambda: _close_owned(ready_w),
                )
            except BaseException as exc:
                run_st["fault"] = run_st["fault"] or f"monitor_exception:{type(exc).__name__}"
                if not isinstance(exc, Exception):
                    monitor_base_exc = exc

            ready_w = run_st["ready_w"]
            _close_owned(ready_w, boot_r)
            ready_w = boot_r = -1

            stop_base_exc: BaseException | None = None
            try:
                verified_dead, fault, keep_slot, waitid_st, stop_reason = self._stop_and_verify(
                    spawned_pid, token, run_st["waitid_status"], run_st["wait_lost"],
                    run_st["stop_reason"], run_st["fault"], run_st["keep_slot"],
                    ops, run_st["known_members"],
                )
            except BaseException as exc:
                verified_dead = False
                fault = run_st["fault"] or f"stop_verify_exception:{type(exc).__name__}"
                keep_slot = True
                waitid_st = run_st["waitid_status"]
                stop_reason = run_st["stop_reason"]
                if not isinstance(exc, Exception):
                    stop_base_exc = exc
            stop_verified = True

            if fault is not None or not verified_dead:
                release_slot = bool(verified_dead and not keep_slot)
                scratch.close_handles()
                self._latch(
                    fault or "unverified_process_death", scratch=scratch,
                    disposition="verified_dead_fault" if verified_dead else "unverified_death_quarantined",
                )
                scratch_disposed = True
                if stop_base_exc is not None:
                    raise stop_base_exc
                if monitor_base_exc is not None:
                    raise monitor_base_exc
                raise ScanOCRContainmentUnavailableError("Scan containment fault", reason=fault or "unverified_process_death")

            # Child death is verified with no keep_slot fault; slot may now be released on any finish outcome.
            release_slot = True

            # Checkpoint 3 (synchronized with helper death): refuse candidate acceptance if helper died.
            helper_fault_post = self._check_helper_faulted()
            if helper_fault_post is not None:
                scratch.close_handles()
                self._latch(helper_fault_post, scratch=scratch, disposition="verified_dead_helper_fault")
                scratch_disposed = True
                raise ScanOCRContainmentUnavailableError("Scan containment fault", reason=helper_fault_post)

            # Validate status & typed result schema inside finish BEFORE cleanup/permit release and deadline check.
            status_obj, raw_res, decoded, over_cap, malformed, w_peak, peak_exceeded = self._read_and_validate_outputs(
                scratch, envelope, kind, payload, waitid_st, stop_reason, eff_mem,
            )

            ok_clean, clean_reason = _validate_and_cleanup_flat_scratch(pf.root_fd, pf.root_dev, scratch, ops)
            if not ok_clean:
                self._latch(clean_reason or "cleanup_failed", scratch=scratch, disposition="cleanup_fault")
                scratch_disposed = True
                raise ScanOCRContainmentUnavailableError("Scratch cleanup failed", reason=clean_reason)

            scratch_disposed = True
            release_charge = True

            # Final synchronized health check before publishing candidate.
            helper_fault_final = self._check_helper_faulted()
            if helper_fault_final is not None:
                raise ScanOCRContainmentUnavailableError("Scan containment fault", reason=helper_fault_final)

            if stop_reason == "cancelled":
                raise ScanOCRCancelledError("Scan operation cancelled")
            if stop_reason == "timeout":
                raise WorkerTimeoutError("Scan operation timed out")
            if stop_reason == "memory_limit" or waitid_st == ("exited", EXIT_MEMORY_LIMIT) or peak_exceeded:
                raise PDFResourceLimitError("Scan operation exceeded memory limit")
            if waitid_st == ("exited", EXIT_ARTIFACT_TOO_LARGE) or over_cap:
                raise ScanOCRArtifactTooLargeError("Scan artifact exceeds size limit")
            if waitid_st == ("exited", EXIT_STORAGE_QUOTA):
                raise ScanOCRStorageQuotaError("Scan scratch storage exhausted")
            if waitid_st == ("exited", EXIT_JOB_ERROR):
                raise self._map_typed_job_error(status_obj)
            if waitid_st != ("exited", EXIT_OK):
                raise WorkerCrashedError("Scan worker terminated abnormally")
            if token.is_cancelled():
                raise ScanOCRCancelledError("Scan operation cancelled before delivery")
            if ops.monotonic() >= deadline:
                raise WorkerTimeoutError("Scan operation expired before delivery")
            if malformed or raw_res is None:
                raise WorkerCrashedError("Scan worker produced empty or malformed result")
            return ScanJobOutcome(
                kind, decoded, max(run_st["max_group_rss"], w_peak or 0) or None,
                run_st["api_rss"], max(0.0, ops.monotonic() - t_start), raw_res,
            )
        finally:
            token.detach_wake_fd()
            with self._gate_lock:
                self._active_wake_w = None
            for fd in tuple(owned_fds):
                _close_owned(fd)

            # Ultimate ownership safety net: never abandon a spawned child even on unexpected BaseException.
            if spawned_pid is not None and not stop_verified:
                try:
                    v_dead, v_fault, v_keep, _, _ = self._stop_and_verify(
                        spawned_pid, token, run_st["waitid_status"], run_st["wait_lost"],
                        run_st["stop_reason"], run_st["fault"] or "owner_aborted", run_st["keep_slot"],
                        ops, run_st["known_members"],
                    )
                    release_slot = bool(v_dead and not v_keep)
                    self._latch(
                        v_fault or "owner_aborted",
                        scratch=scratch if (scratch is not None and not scratch_disposed) else None,
                        disposition="owner_abort_verified_dead" if v_dead else "owner_abort_unverified",
                    )
                    if scratch is not None:
                        scratch_disposed = True
                except BaseException:
                    release_slot = False
                    self._latch(
                        "owner_abort_stop_failed",
                        scratch=scratch if (scratch is not None and not scratch_disposed) else None,
                        disposition="owner_abort_unverified",
                    )
                    if scratch is not None:
                        scratch_disposed = True

            if scratch is not None:
                scratch.close_handles()
                if not scratch_disposed:
                    self._latch("owner_exception_scratch_uncleaned", scratch=scratch, disposition="owner_exception_quarantined")
                    scratch_disposed = True
                    release_charge = False

            if not dispatch_attempted:
                release_slot = True
            if charge_held and scratch is None:
                release_charge = True

            deferred_cleanup: tuple[_SpawnHelper | None, int | None, HostPreflightResult | None] | None = None
            with self._gate_lock:
                if charge_held and release_charge:
                    self.reserved_bytes -= envelope.scratch_reservation_bytes
                    self.reserved_inodes -= envelope.scratch_reservation_inodes
                self._scan_active = False
                self._active_cancel = None
                if self._shutdown_pending:
                    deferred_cleanup = (self._helper, self._lock_fd, self._preflight)
                    self._helper = None
                    self._lock_fd = None
                    self._preflight = None
                    self._shutdown_pending = False
                    if self.state != "LATCHED":
                        self.state = "SHUTDOWN"
                else:
                    self._owner_done.set()
            if release_slot:
                _worker_mod.worker_slots.release()
            if deferred_cleanup is not None:
                try:
                    _release_lifecycle_resources(*deferred_cleanup)
                finally:
                    self._owner_done.set()

    def _poll_waitid_once(
        self, pid: int, cur_status: tuple[str, int] | None, wait_lost: bool, ops: OsOps,
    ) -> tuple[tuple[str, int] | None, bool, str | None]:
        if cur_status is not None or wait_lost:
            return cur_status, wait_lost, None
        try:
            info = ops.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT | os.WNOHANG)
        except ChildProcessError:
            return None, True, "wait_ownership_lost"
        except OSError:
            return None, True, "waitid_failed"
        return (_decode_waitid(info) if info is not None else None), False, None

    def _run_handshake_and_poll(
        self, pid: int, boot_r: int, ready_w: int, wake_r: int, token: ScanCancelToken,
        deadline: float, eff_mem: int, ops: OsOps, scratch: FlatJobScratch,
        on_poll: Callable[[int, GroupCensus], None] | None,
        probe_observer: Callable[[int, GroupCensus, FlatJobScratch, set[int]], None] | None,
        st: dict[str, Any],
        *,
        close_ready_fd: Callable[[], None],
    ) -> dict[str, Any]:
        if st["fault"] is not None:
            return st

        def _poll() -> bool:
            ws, wl, ferr = self._poll_waitid_once(pid, st["waitid_status"], st["wait_lost"], ops)
            st["waitid_status"], st["wait_lost"] = ws, wl
            if ferr:
                st["fault"] = st["fault"] or ferr
                st["keep_slot"] = True
            return ws is not None or wl

        def _check_stop(dl: float) -> bool:
            hf = self._check_helper_faulted()
            if hf is not None:
                st["fault"] = st["fault"] or hf
                return True
            if token.is_cancelled():
                st["stop_reason"] = "cancelled"
                return True
            if ops.monotonic() >= dl:
                st["stop_reason"] = "timeout"
                return True
            return False

        hs_deadline = min(ops.monotonic() + READY_HANDSHAKE_TIMEOUT_SECONDS, deadline)
        boot_buf, boot_acked = bytearray(), False
        while not boot_acked:
            if _check_stop(hs_deadline) or _poll():
                return st
            rem = hs_deadline - ops.monotonic()
            events = _poll_fds((boot_r, wake_r), min(RSS_POLL_INTERVAL_SECONDS, max(0.0, rem)))
            for fd, ev in events:
                if ev & select.POLLNVAL:
                    st["fault"] = "boot_poll_invalid_fd"
                    return st
                if fd == wake_r:
                    if ev & select.POLLIN:
                        _drain_fd_nonblock(wake_r)
                    if _check_stop(hs_deadline):
                        return st
                elif fd == boot_r:
                    chunk = os.read(boot_r, len(_BOOT_ACK_BYTES) + 1 - len(boot_buf))
                    if not chunk:
                        _poll()
                        return st
                    boot_buf.extend(chunk)
                    if bytes(boot_buf) == _BOOT_ACK_BYTES:
                        boot_acked = True
                    elif len(boot_buf) > len(_BOOT_ACK_BYTES):
                        st["fault"] = "malformed_boot_ack"
                        return st

        try:
            if parse_proc_stat(ops.read_proc_stat(pid))[1] != pid:
                st["fault"] = "unexpected_worker_pgid"
                return st
        except (OSError, ValueError):
            if not _poll():
                st["fault"] = "worker_stat_unreadable"
            return st

        init_rss = ops.read_rss(pid)
        if init_rss == 0 and not _poll():
            init_rss = self._retry_zero_rss(pid, hs_deadline, wake_r, token, ops, _poll)
        if st["waitid_status"] is not None or st["wait_lost"] or _check_stop(hs_deadline):
            return st
        if init_rss is None or init_rss <= 0:
            if not _poll():
                st["fault"] = "initial_rss_unreadable"
            return st
        if init_rss > eff_mem:
            st["stop_reason"] = "memory_limit"
            return st
        st["max_group_rss"] = init_rss

        # Checkpoint 2: synchronize helper health / latch check with document-bearing READY release.
        ready_sent = False
        try:
            with self._gate_lock:
                hf = self._is_helper_faulted_locked()
                if hf is not None:
                    st["fault"] = hf
                    return st
                if token.is_cancelled():
                    st["stop_reason"] = "cancelled"
                    return st
                if ops.monotonic() >= hs_deadline:
                    st["stop_reason"] = "timeout"
                    return st
                try:
                    ready_sent = os.write(ready_w, _READY_BYTE) == 1
                except OSError:
                    ready_sent = False
        finally:
            if st["ready_w"] >= 0:
                close_ready_fd()
                st["ready_w"] = -1
        if not ready_sent:
            _poll()
            return st

        known_members: set[int] = st["known_members"]
        while True:
            if _poll() or _check_stop(deadline):
                return st
            census = self._run_census(pid, pid, leader_terminal=False, ops=ops, known_members=known_members)
            if not census.ok:
                st["fault"], st["keep_slot"] = census.error or "census_failed", True
                return st
            known_members.update(census.all_members)
            if probe_observer is not None:
                probe_observer(pid, census, scratch, known_members)
                if _check_stop(deadline):
                    return st
            if on_poll is not None:
                on_poll(pid, census)
                if _check_stop(deadline):
                    return st

            group_rss, sampled, queue_pids, idx = 0, set(), list(census.live_members), 0
            while idx < len(queue_pids):
                mpid = queue_pids[idx]
                idx += 1
                if mpid in sampled:
                    continue
                mrss = ops.read_rss(mpid)
                if mrss == 0:
                    if mpid == pid:
                        if _poll():
                            return st
                        mrss = self._retry_zero_rss(mpid, deadline, wake_r, token, ops, _poll)
                    elif not self._confirm_gone_or_dead(mpid, ops):
                        mrss = self._retry_zero_rss(
                            mpid, deadline, wake_r, token, ops, lambda m=mpid: self._confirm_gone_or_dead(m, ops),
                        )
                if _check_stop(deadline) or st["waitid_status"] is not None or st["wait_lost"]:
                    return st
                if mrss is None or mrss <= 0:
                    if mpid == pid:
                        if not _poll():
                            st["fault"] = "unverified_worker_rss"
                        return st
                    if self._confirm_gone_or_dead(mpid, ops):
                        refreshed = self._run_census(pid, pid, leader_terminal=False, ops=ops, known_members=known_members)
                        if not refreshed.ok:
                            st["fault"], st["keep_slot"] = refreshed.error or "census_refresh_failed", True
                            return st
                        known_members.update(refreshed.all_members)
                        for nm in refreshed.live_members:
                            if nm not in sampled and nm not in queue_pids:
                                queue_pids.append(nm)
                        continue
                    st["fault"] = "unverified_native_rss"
                    return st
                sampled.add(mpid)
                group_rss += mrss

            st["api_rss"] = ops.read_rss(os.getpid())
            st["max_group_rss"] = max(st["max_group_rss"], group_rss)
            if group_rss > eff_mem:
                st["stop_reason"] = "memory_limit"
                return st
            if _check_stop(deadline):
                return st
            self._wait_wake_or_timeout(wake_r, min(RSS_POLL_INTERVAL_SECONDS, max(0.0, deadline - ops.monotonic())))

    def _stop_and_verify(
        self, pid: int, token: ScanCancelToken, waitid_st: tuple[str, int] | None,
        wait_lost: bool, stop_reason: str | None, fault: str | None, keep_slot: bool,
        ops: OsOps, known_members: set[int],
    ) -> tuple[bool, str | None, bool, tuple[str, int] | None, str | None]:
        stop_deadline = ops.monotonic() + STOP_VERIFY_TIMEOUT_SECONDS
        real_clock = ops.monotonic is time.monotonic
        kills_issued = False

        def _poll() -> None:
            nonlocal waitid_st, wait_lost, fault, keep_slot
            ws, wl, ferr = self._poll_waitid_once(pid, waitid_st, wait_lost, ops)
            waitid_st, wait_lost = ws, wl
            if ferr:
                fault, keep_slot = fault or ferr, True

        def _kill_both() -> None:
            nonlocal kills_issued, fault, keep_slot
            if wait_lost:
                return
            kills_issued = True
            err = None
            try:
                ops.killpg(pid, signal.SIGKILL)
            except OSError:
                err = "killpg_failed"
            try:
                ops.kill(pid, signal.SIGKILL)
            except OSError:
                err = err or "kill_failed"
            if err:
                fault, keep_slot = fault or err, True

        _poll()
        if ops.monotonic() >= stop_deadline:
            fault, keep_slot = fault or "stop_leader_timeout", True
        if token.is_cancelled() and stop_reason is None:
            stop_reason = "cancelled"
        is_clean_0 = stop_reason is None and fault is None and waitid_st == ("exited", EXIT_OK)
        if not is_clean_0:
            _kill_both()
            if ops.monotonic() >= stop_deadline:
                fault, keep_slot = fault or "stop_signal_timeout", True

        while waitid_st is None and not wait_lost:
            if ops.monotonic() >= stop_deadline:
                fault, keep_slot = fault or "stop_leader_timeout", True
                break
            _poll()
            if ops.monotonic() >= stop_deadline:
                fault, keep_slot = fault or "stop_leader_timeout", True
                break
            if waitid_st is None and not wait_lost and real_clock:
                _sleep_poll(min(0.005, max(0.0, stop_deadline - ops.monotonic())))

        if waitid_st is not None and waitid_st[0] == "exited" and waitid_st[1] in _RESERVED_EXITS:
            if waitid_st[1] == EXIT_F13_NATIVE_REAP_FAULT:
                fault, keep_slot = "native_reap_fault", True
            elif waitid_st[1] == EXIT_F09_SETUP_FAULT:
                fault = fault or "worker_setup_fault"
            else:
                fault = fault or "worker_peak_telemetry_fault"
            if not kills_issued:
                _kill_both()
                if ops.monotonic() >= stop_deadline:
                    fault, keep_slot = fault or "stop_signal_timeout", True

        group_empty = False
        if waitid_st is not None and not wait_lost:
            first = True
            while True:
                if ops.monotonic() >= stop_deadline:
                    fault, keep_slot = fault or "stop_census_timeout", True
                    break
                census = self._run_census(pid, pid, leader_terminal=True, ops=ops, known_members=known_members)
                if ops.monotonic() >= stop_deadline:
                    fault, keep_slot = fault or "stop_census_timeout", True
                    if not kills_issued and (not census.ok or census.live_members):
                        _kill_both()
                    break
                if not census.ok:
                    fault, keep_slot = fault or census.error or "stop_census_failed", True
                    if not kills_issued:
                        _kill_both()
                    break
                known_members.update(census.all_members)
                if not census.live_members:
                    group_empty = True
                    break
                if first and is_clean_0:
                    fault, keep_slot = "live_member_after_clean_exit", True
                    _kill_both()
                first = False
                if ops.monotonic() >= stop_deadline:
                    fault, keep_slot = fault or "stop_census_timeout", True
                    break
                if real_clock:
                    _sleep_poll(min(0.005, max(0.0, stop_deadline - ops.monotonic())))

        verified_dead = False
        if waitid_st is not None and group_empty and not wait_lost and ops.monotonic() < stop_deadline:
            try:
                rpid, wstatus = ops.waitpid(pid, os.WNOHANG)
            except OSError:
                fault, keep_slot = fault or "waitpid_failed", True
            else:
                if ops.monotonic() >= stop_deadline:
                    fault, keep_slot = fault or "stop_reap_timeout", True
                elif rpid != pid or _decode_waitpid(wstatus) != waitid_st:
                    fault, keep_slot = fault or "waitpid_status_mismatch", True
                else:
                    verified_dead = True
        else:
            fault, keep_slot = fault or "unverified_process_death", True
        return verified_dead, fault, keep_slot, waitid_st, stop_reason

    @staticmethod
    def _read_and_validate_outputs(
        scratch: FlatJobScratch, envelope: ScanJobEnvelope, kind: str, request_payload: Mapping[str, Any],
        waitid_st: tuple[str, int] | None, stop_reason: str | None, eff_mem: int,
    ) -> tuple[dict[str, Any] | None, bytes | None, Any, bool, bool, int | None, bool]:
        status_obj: dict[str, Any] | None = None
        raw_res: bytes | None = None
        decoded: Any = None
        over_cap = malformed = peak_exceeded = False
        w_peak: int | None = None
        if stop_reason is not None:
            return status_obj, raw_res, decoded, over_cap, malformed, w_peak, peak_exceeded

        st_bytes, st_err = _read_pinned_bounded(scratch, "status.json", envelope.status_cap_bytes)
        if st_err is None and st_bytes and len(st_bytes) <= envelope.status_cap_bytes:
            try:
                parsed = json.loads(st_bytes.decode("utf-8"), parse_constant=_reject_json_constant)
                if isinstance(parsed, dict):
                    status_obj = parsed
                    peak_val = parsed.get("peak_rss_bytes")
                    if type(peak_val) is int and peak_val > 0:
                        w_peak = peak_val
            except (UnicodeDecodeError, ValueError):
                pass

        if waitid_st == ("exited", EXIT_OK):
            # Strict status consistency on exit 0: require non-empty valid status with ok=True and no error_code.
            if (status_obj is None or status_obj.get("ok") is not True
                    or status_obj.get("error_code") not in (None, "")):
                malformed = True
            elif "peak_rss_bytes" in status_obj:
                peak_raw = status_obj["peak_rss_bytes"]
                if type(peak_raw) is not int or peak_raw <= 0:
                    malformed = True
                elif peak_raw > eff_mem:
                    peak_exceeded = True

            res_bytes, res_err = _read_pinned_bounded(scratch, envelope.result_filename, envelope.result_cap_bytes)
            if res_err is None and res_bytes is not None:
                if len(res_bytes) > envelope.result_cap_bytes:
                    over_cap = True
                elif not res_bytes:
                    malformed = True
                else:
                    raw_res = res_bytes
                    if not malformed and not peak_exceeded:
                        if envelope.result_format == "json":
                            try:
                                parsed_res = json.loads(res_bytes.decode("utf-8"), parse_constant=_reject_json_constant)
                                decoded = validate_scan_result_payload(kind, request_payload, parsed_res)
                            except (UnicodeDecodeError, ValueError):
                                malformed = True
                        else:
                            try:
                                decoded = validate_scan_result_payload(kind, request_payload, res_bytes)
                            except ValueError:
                                malformed = True
            else:
                malformed = True
        return status_obj, raw_res, decoded, over_cap, malformed, w_peak, peak_exceeded

    @staticmethod
    def _map_typed_job_error(status_obj: dict[str, Any] | None) -> Exception:
        code, detail = (status_obj or {}).get("error_code", ""), str((status_obj or {}).get("detail", ""))[:256]
        table = {
            "INVALID_OR_ENCRYPTED_PDF": lambda: InvalidPDFError(detail or "Invalid or encrypted PDF"),
            "PDF_TOO_MANY_PAGES": lambda: PDFPageLimitError(detail or "PDF exceeds page limit"),
            "PDF_RESOURCE_LIMIT_EXCEEDED": lambda: PDFResourceLimitError(detail or "PDF resource limit exceeded"),
            "OCR_ARTIFACT_TOO_LARGE": lambda: ScanOCRArtifactTooLargeError(detail or "OCR artifact too large"),
            "OCR_STORAGE_QUOTA": lambda: ScanOCRStorageQuotaError(detail or "OCR storage quota exceeded"),
            "OCR_ENGINE_UNAVAILABLE": lambda: ScanOCREngineUnavailableError(detail or "OCR engine unavailable"),
            "OCR_RENDER_FAILED": lambda: ScanOCRRenderFailedError(detail or "OCR render failed"),
            "PROCESSING_TIMEOUT": lambda: WorkerTimeoutError(detail or "Processing timeout"),
            "INVALID_PAGE": lambda: ValueError(detail or "Invalid physical page"),
        }
        return table[code]() if code in table else WorkerCrashedError(detail or "Scan worker failed")


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant: {token}")


_DEFAULT_MANAGER: ScanContainmentManager | None = None
_DEFAULT_MANAGER_LOCK = threading.Lock()


def get_default_manager() -> ScanContainmentManager:
    global _DEFAULT_MANAGER
    with _DEFAULT_MANAGER_LOCK:
        if _DEFAULT_MANAGER is None:
            _DEFAULT_MANAGER = ScanContainmentManager()
        return _DEFAULT_MANAGER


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
    if (not set_parent_death_sigkill(expected_ppid) or os.getpgrp() != os.getpid()
            or os.getsid(0) != os.getpid() or not disable_process_dumps() or not _apply_worker_rlimits(envelope)):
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
                temp_root=job_dir, pdfium_python=manifest.get("pdfium_python"),
                tesseract_binary=manifest.get("tesseract_binary"),
                tessdata_prefix=manifest.get("tessdata_prefix"), controlled_env=dict(os.environ),
            )
        if kind == "startup_probe":
            assert sandbox is not None
            child = sandbox.contained_popen(
                [sys.executable, "-I", "-c", "import os, sys; os.write(1, f'{os.getpid()}\\n'.encode()); sys.stdin.read()"],
                as_bytes=None, cpu_seconds=5, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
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
            kind, manifest["payload"],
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
