"""Host contract, opt-in gate, typed errors, and job envelopes for Local Experimental scan OCR."""

from __future__ import annotations

from collections.abc import Mapping
import ctypes
from dataclasses import dataclass
import inspect
import math
import os
import shutil
import signal
import stat
import sys
import tempfile
from typing import Any, Literal

from app.core import config
from app.core.worker import PDFResourceLimitError

try:
    import fcntl
    import resource
except ImportError:  # pragma: no cover - non-POSIX
    fcntl = None
    resource = None

_PR_SET_PDEATHSIG = 1
_PR_GET_DUMPABLE = 3
_PR_SET_DUMPABLE = 4
_PRCTL_UNSET = object()
_prctl_fn: Any = _PRCTL_UNSET


def _get_prctl():
    global _prctl_fn
    if _prctl_fn is _PRCTL_UNSET:
        if not sys.platform.startswith("linux"):
            _prctl_fn = None
        else:
            try:
                fn = ctypes.CDLL(None, use_errno=True).prctl
                fn.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
                fn.restype = ctypes.c_int
                _prctl_fn = fn
            except (OSError, AttributeError):
                _prctl_fn = None
    return _prctl_fn


def set_parent_death_sigkill(expected_ppid: int) -> bool:
    fn = _get_prctl()
    if not sys.platform.startswith("linux") or fn is None or fn(_PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0) != 0:
        return False
    return os.getppid() == int(expected_ppid)


def get_process_dumpable() -> int | None:
    fn = _get_prctl()
    if not sys.platform.startswith("linux") or fn is None:
        return None
    res = int(fn(_PR_GET_DUMPABLE, 0, 0, 0, 0))
    return res if res >= 0 else None


def disable_process_dumps() -> bool:
    fn = _get_prctl()
    if not sys.platform.startswith("linux") or fn is None or resource is None:
        return False
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if resource.getrlimit(resource.RLIMIT_CORE) != (0, 0):
            return False
    except (OSError, ValueError):
        return False
    return fn(_PR_SET_DUMPABLE, 0, 0, 0, 0) == 0 and get_process_dumpable() == 0


def apply_temp_root_env(temp_root: str, environ=None) -> None:
    target = os.environ if environ is None else environ
    for key in ("TMPDIR", "TEMP", "TMP"):
        target[key] = temp_root
    if environ is None:
        tempfile.tempdir = temp_root

OCR_ENABLED_ENV = "OCR_FIRST_CLASS_ENABLED"
OCR_TMP_ROOT_ENV = "OCR_FIRST_CLASS_TMP_ROOT"
OCR_SWAP_ATTESTED_ENV = "OCR_FIRST_CLASS_SWAP_ATTESTED"
OCR_COREDUMP_ATTESTED_ENV = "OCR_FIRST_CLASS_COREDUMP_ATTESTED"
OCR_PDFIUM_PYTHON_ENV = "OCR_FIRST_CLASS_PDFIUM_PYTHON"
OCR_TESSERACT_BIN_ENV = "OCR_FIRST_CLASS_TESSERACT_BIN"
OCR_TESSDATA_PREFIX_ENV = "OCR_FIRST_CLASS_TESSDATA_PREFIX"

SCAN_INSTANCE_MAX_BYTES = 120 * 1024 * 1024
SCAN_INSTANCE_MAX_INODES = 4_096
SCAN_PREFLIGHT_MIN_FREE_BYTES = 16 * 1024 * 1024
SCAN_PREFLIGHT_MIN_FREE_INODES = 64
SCAN_MANIFEST_MAX_BYTES = 16 * 1024
SCAN_STATUS_MAX_BYTES = 4 * 1024


class ScanOCRError(Exception):
    status_code, error_code = 500, "PROCESSING_FAILED"

    def __init__(self, detail: str = "", *, reason: str | None = None) -> None:
        super().__init__(detail or self.error_code)
        self.reason = reason


class ScanOCRDisabledError(ScanOCRError):
    status_code, error_code = 404, "OCR_DISABLED"


class ScanOCRContainmentUnavailableError(ScanOCRError):
    status_code, error_code = 503, "OCR_CONTAINMENT_UNAVAILABLE"


class ScanOCRCancelledError(ScanOCRError):
    status_code, error_code = 409, "OCR_OPERATION_CANCELLED"


class ScanOCRArtifactTooLargeError(PDFResourceLimitError):
    status_code, error_code = 422, "OCR_ARTIFACT_TOO_LARGE"


class ScanOCRStorageQuotaError(ScanOCRError):
    status_code, error_code = 429, "OCR_STORAGE_QUOTA"


class ScanOCRRenderFailedError(ScanOCRError):
    status_code, error_code = 500, "OCR_RENDER_FAILED"


class ScanOCREngineUnavailableError(ScanOCRError):
    status_code, error_code = 503, "OCR_ENGINE_UNAVAILABLE"


@dataclass(frozen=True, slots=True)
class ScanJobEnvelope:
    kind: str
    result_format: Literal["json", "png"]
    result_cap_bytes: int
    fsize_limit_bytes: int
    scratch_reservation_bytes: int
    scratch_reservation_inodes: int = 8
    manifest_cap_bytes: int = SCAN_MANIFEST_MAX_BYTES
    status_cap_bytes: int = SCAN_STATUS_MAX_BYTES

    @property
    def result_filename(self) -> str:
        return "result.png" if self.result_format == "png" else "result.json"


_MIB = 1024 * 1024
_KIB = 1024
SCAN_JOB_ENVELOPES: Mapping[str, ScanJobEnvelope] = {
    "page_recognize_force": ScanJobEnvelope("page_recognize_force", "json", _MIB, _MIB, 4 * _MIB),
    "page_preview": ScanJobEnvelope("page_preview", "png", _MIB, _MIB, 4 * _MIB),
    "intake_count": ScanJobEnvelope("intake_count", "json", 64 * _KIB, 64 * _KIB, _MIB),
    "pack_probe": ScanJobEnvelope("pack_probe", "json", 64 * _KIB, 64 * _KIB, _MIB),
    "structured_compare": ScanJobEnvelope("structured_compare", "json", 8 * _MIB, 8 * _MIB, 9 * _MIB),
    "startup_probe": ScanJobEnvelope("startup_probe", "json", 64 * _KIB, 64 * _KIB, _MIB),
}


@dataclass(frozen=True, slots=True)
class ScanJobOutcome:
    kind: str
    payload: Any
    peak_rss_bytes: int | None
    api_rss_bytes: int | None
    duration_s: float
    raw_bytes: bytes | None = None


@dataclass(slots=True)
class HostPreflightResult:
    ok: bool
    reason: str | None = None
    active_swap: bool | None = None
    core_pattern_external: bool | None = None
    root_fd: int | None = None
    root_dev: int | None = None
    root_ino: int | None = None
    root_mnt_id: int | None = None
    pdfium_python: str | None = None
    tesseract_binary: str | None = None
    tessdata_prefix: str | None = None
    proc_fd: int | None = None
    proc_dev: int | None = None
    proc_mnt_id: int | None = None

    def close(self) -> None:
        for attr in ("root_fd", "proc_fd"):
            fd = getattr(self, attr)
            if fd is not None:
                try:
                    os.close(fd)
                except OSError:
                    pass
                setattr(self, attr, None)


def scan_ocr_opt_in_requested(environ: Mapping[str, str] | None = None) -> bool:
    return (os.environ if environ is None else environ).get(OCR_ENABLED_ENV) == "1"


def check_linux_primitives() -> tuple[bool, str | None]:
    if not sys.platform.startswith("linux"):
        return False, "unsupported_platform"
    req_os = (
        "posix_spawn", "POSIX_SPAWN_DUP2", "POSIX_SPAWN_CLOSEFROM", "waitid", "P_PID",
        "WEXITED", "WNOWAIT", "WNOHANG", "waitpid", "killpg", "kill", "O_NOFOLLOW", "O_DIRECTORY", "O_CLOEXEC",
    )
    if any(not hasattr(os, n) for n in req_os) or "setsid" not in inspect.signature(os.posix_spawn).parameters:
        return False, "missing_linux_primitives"
    if fcntl is None or not hasattr(fcntl, "flock") or _get_prctl() is None:
        return False, "missing_linux_primitives"
    if resource is None or any(not hasattr(resource, r) for r in ("RLIMIT_CORE", "RLIMIT_AS", "RLIMIT_DATA", "RLIMIT_FSIZE")):
        return False, "missing_rlimit"
    return True, None


def _parse_mountinfo_text(text: str) -> list[tuple[int, str, str, str, str, str, str]]:
    entries: list[tuple[int, str, str, str, str, str, str]] = []
    for line in text.splitlines():
        sep = line.find(" - ")
        if sep < 0:
            continue
        left = line[:sep].split()
        right = line[sep + 3 :].rstrip("\r\n").split(" ")
        if len(left) >= 6 and len(right) >= 3 and left[0].isdigit():
            entries.append((int(left[0]), left[2], left[3], left[4], left[5], right[0], right[2]))
    return entries


def _read_text_fd(path: str, *, dir_fd: int | None = None) -> str:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    if dir_fd is not None:
        fd = os.open(path, flags, dir_fd=dir_fd)
    else:
        fd = os.open(path, flags)
    try:
        chunks = bytearray()
        while True:
            chunk = os.read(fd, 65536)
            if not chunk:
                break
            chunks.extend(chunk)
        return chunks.decode("utf-8", errors="replace")
    finally:
        os.close(fd)


def _parse_mountinfo(path: str, *, proc_fd: int | None = None) -> list[tuple[int, str, str, str, str, str, str]]:
    if proc_fd is not None and path == "/proc/self/mountinfo":
        return _parse_mountinfo_text(_read_text_fd("self/mountinfo", dir_fd=proc_fd))
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        return _parse_mountinfo_text(fh.read())


def _proc_mount_options_ok(m_opts: str, s_opts: str) -> bool:
    for opt in (o.strip() for o in (m_opts + "," + s_opts).split(",") if o.strip()):
        if opt == "hidepid" or (opt.startswith("hidepid=") and opt.split("=", 1)[1].strip().lower() not in ("0", "off")):
            return False
        if opt == "subset" or opt.startswith("subset="):
            return False
    return True


def _verify_procfs_fd_and_mount(
    proc_fd: int, *, expected_dev: int | None, expected_mnt_id: int | None, mountinfo_path: str,
) -> tuple[int, int]:
    try:
        pst = os.fstat(proc_fd)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Procfs descriptor unreadable", reason="procfs_open_failed") from exc
    if not stat.S_ISDIR(pst.st_mode) or (expected_dev is not None and int(pst.st_dev) != expected_dev):
        raise ScanOCRContainmentUnavailableError("Procfs identity mismatch", reason="procfs_mount_id_mismatch")
    proc_mnt_id = _read_fd_mount_id(proc_fd, proc_fd=proc_fd)
    if proc_mnt_id is None or (expected_mnt_id is not None and proc_mnt_id != expected_mnt_id):
        raise ScanOCRContainmentUnavailableError("Procfs mount ID unreadable", reason="procfs_mount_id_mismatch")
    try:
        entries = _parse_mountinfo(mountinfo_path, proc_fd=proc_fd)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Unable to read mountinfo", reason="mountinfo_unreadable") from exc
    at_proc = [e for e in entries if e[3] == "/proc"]
    if not at_proc:
        raise ScanOCRContainmentUnavailableError("Procfs not mounted at /proc", reason="procfs_not_mounted")
    eff_id, eff_maj_min, eff_root, _, m_opts, fstype, s_opts = at_proc[-1]
    if fstype != "proc":
        raise ScanOCRContainmentUnavailableError("Non-procfs overmount at /proc", reason="procfs_overmounted")
    if eff_root != "/":
        raise ScanOCRContainmentUnavailableError("Procfs mount is not namespace root", reason="procfs_not_root")
    if eff_id != proc_mnt_id or eff_maj_min != f"{os.major(pst.st_dev)}:{os.minor(pst.st_dev)}":
        raise ScanOCRContainmentUnavailableError("Effective /proc mount mismatch", reason="procfs_mount_id_mismatch")
    if not _proc_mount_options_ok(m_opts, s_opts):
        raise ScanOCRContainmentUnavailableError("Procfs visibility restricted", reason="procfs_visibility_restricted")

    my_pid = os.getpid()
    try:
        self_link = os.readlink("self", dir_fd=proc_fd)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Procfs self link unreadable", reason="procfs_pid_namespace_mismatch") from exc
    if self_link != str(my_pid):
        raise ScanOCRContainmentUnavailableError("Procfs PID namespace mismatch", reason="procfs_pid_namespace_mismatch")
    try:
        sfd = os.open(f"{my_pid}/stat", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=proc_fd)
        try:
            if os.fstat(sfd).st_dev != pst.st_dev:
                raise ScanOCRContainmentUnavailableError("Procfs stat device mismatch", reason="procfs_mount_id_mismatch")
            raw_stat = os.read(sfd, 4096).decode("ascii", errors="replace").strip()
        finally:
            os.close(sfd)
    except ScanOCRContainmentUnavailableError:
        raise
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Procfs stat unreadable", reason="procfs_stat_unreadable") from exc
    rparen = raw_stat.rfind(")")
    if not raw_stat.startswith(f"{my_pid} (") or rparen < 0:
        raise ScanOCRContainmentUnavailableError("Procfs stat invalid", reason="procfs_stat_unreadable")
    fields = raw_stat[rparen + 1 :].split()
    if len(fields) < 18 or not fields[2].lstrip("-").isdigit() or int(fields[2]) != os.getpgrp():
        raise ScanOCRContainmentUnavailableError("Procfs namespace pgrp mismatch", reason="procfs_pid_namespace_mismatch")
    return int(pst.st_dev), proc_mnt_id


def open_verified_procfs(mountinfo_path: str = "/proc/self/mountinfo") -> tuple[int, int, int]:
    """Open and pin /proc without symlinks and verify effective full procfs mount and PID namespace."""
    try:
        proc_fd = os.open("/proc", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Unable to open /proc", reason="procfs_open_failed") from exc
    try:
        proc_dev, proc_mnt_id = _verify_procfs_fd_and_mount(
            proc_fd, expected_dev=None, expected_mnt_id=None, mountinfo_path=mountinfo_path,
        )
        return proc_fd, proc_dev, proc_mnt_id
    except BaseException:
        os.close(proc_fd)
        raise


def verify_procfs_mount(mountinfo_path: str = "/proc/self/mountinfo") -> tuple[bool, str | None]:
    try:
        proc_fd, _, _ = open_verified_procfs(mountinfo_path)
    except ScanOCRContainmentUnavailableError as exc:
        return False, exc.reason or "procfs_unverified"
    os.close(proc_fd)
    return True, None


def revalidate_pinned_procfs(
    proc_fd: int, expected_dev: int, expected_mnt_id: int, *, mountinfo_path: str = "/proc/self/mountinfo",
) -> None:
    _verify_procfs_fd_and_mount(
        proc_fd, expected_dev=expected_dev, expected_mnt_id=expected_mnt_id, mountinfo_path=mountinfo_path,
    )


def check_swap_policy(swaps_path: str = "/proc/swaps", environ: Mapping[str, str] | None = None) -> tuple[bool, bool | None, str | None]:
    env = os.environ if environ is None else environ
    try:
        with open(swaps_path, "r", encoding="utf-8", errors="replace") as fh:
            lines = [ln.strip() for ln in fh if ln.strip()]
    except OSError:
        return False, None, "swap_policy_unreadable"
    if not lines:
        return False, None, "swap_policy_unreadable"
    active = len(lines) > 1
    if not active or env.get(OCR_SWAP_ATTESTED_ENV) == "1":
        return True, active, None
    return False, True, "active_swap_unattested"


def check_coredump_policy(
    core_pattern_path: str = "/proc/sys/kernel/core_pattern",
    environ: Mapping[str, str] | None = None,
    *,
    apply_controls: bool = True,
) -> tuple[bool, bool | None, str | None]:
    env = os.environ if environ is None else environ
    if apply_controls and not disable_process_dumps():
        return False, None, "process_dump_control_failed"
    try:
        with open(core_pattern_path, "r", encoding="utf-8", errors="replace") as fh:
            stripped = fh.read().strip()
    except OSError:
        return False, None, "core_pattern_unreadable"
    is_ext = (not stripped) or stripped.startswith("|") or stripped.startswith("@")
    if is_ext and env.get(OCR_COREDUMP_ATTESTED_ENV) != "1":
        return False, True, "coredump_external_handler_unattested"
    return True, is_ext, None


def _read_fd_mount_id(fd: int, *, proc_fd: int | None = None) -> int | None:
    try:
        if proc_fd is not None:
            text = _read_text_fd(f"self/fdinfo/{fd}", dir_fd=proc_fd)
        else:
            with open(f"/proc/self/fdinfo/{fd}", "r", encoding="ascii", errors="replace") as fh:
                text = fh.read()
        for line in text.splitlines():
            if line.startswith("mnt_id:"):
                return int(line.split(":", 1)[1].strip())
    except (OSError, ValueError):
        return None
    return None


def _verify_tmpfs_mount_and_capacity(
    root_fd: int, root_st: os.stat_result, *, expected_mnt_id: int | None,
    mountinfo_path: str, min_free_bytes: int, min_free_inodes: int, proc_fd: int | None = None,
) -> int:
    mnt_id = _read_fd_mount_id(root_fd, proc_fd=proc_fd)
    if mnt_id is None or (expected_mnt_id is not None and mnt_id != expected_mnt_id):
        raise ScanOCRContainmentUnavailableError("Scratch mount ID mismatch", reason="mount_id_mismatch")
    try:
        matched = [e for e in _parse_mountinfo(mountinfo_path, proc_fd=proc_fd) if e[0] == mnt_id]
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Unable to read mountinfo", reason="mountinfo_unreadable") from exc
    if not matched:
        raise ScanOCRContainmentUnavailableError("Scratch mount ID not found", reason="mount_not_found")
    _, maj_min, _, _, m_opts, fstype, s_opts = matched[-1]
    if fstype != "tmpfs" or maj_min != f"{os.major(root_st.st_dev)}:{os.minor(root_st.st_dev)}":
        raise ScanOCRContainmentUnavailableError("Scratch root is not on tmpfs", reason="not_tmpfs")
    opts = {o.strip() for o in (m_opts + "," + s_opts).split(",") if o.strip()}
    if "ro" in opts or "rw" not in opts:
        raise ScanOCRContainmentUnavailableError("Scratch tmpfs is not writable", reason="tmpfs_not_rw")
    try:
        vfs = os.fstatvfs(root_fd)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Unable to stat scratch capacity", reason="statvfs_failed") from exc
    if int(vfs.f_bavail) * int(vfs.f_frsize) < min_free_bytes:
        raise ScanOCRContainmentUnavailableError("Insufficient scratch tmpfs bytes", reason="insufficient_bytes")
    if int(vfs.f_files) > 0 and int(vfs.f_favail) < min_free_inodes:
        raise ScanOCRContainmentUnavailableError("Insufficient scratch tmpfs inodes", reason="insufficient_inodes")
    return mnt_id


def open_verified_tmp_root(
    root_path: str,
    *,
    mountinfo_path: str = "/proc/self/mountinfo",
    min_free_bytes: int = SCAN_PREFLIGHT_MIN_FREE_BYTES,
    min_free_inodes: int = SCAN_PREFLIGHT_MIN_FREE_INODES,
    proc_fd: int | None = None,
) -> tuple[int, int, int, int]:
    """Open absolute OCR_FIRST_CLASS_TMP_ROOT component-by-component without following symlinks."""
    if not isinstance(root_path, str) or not root_path.startswith("/") or "\x00" in root_path:
        raise ScanOCRContainmentUnavailableError("Scratch root must be absolute", reason="invalid_tmp_root")
    parts = [p for p in root_path.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise ScanOCRContainmentUnavailableError("Invalid scratch root components", reason="invalid_tmp_root")

    uid = os.geteuid()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    cur_fd = -1
    try:
        cur_fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        for idx, comp in enumerate([None, *parts]):
            if comp is not None:
                nxt = os.open(comp, flags, dir_fd=cur_fd)
                os.close(cur_fd)
                cur_fd = nxt
            st = os.fstat(cur_fd)
            is_last = idx == len(parts)
            if not stat.S_ISDIR(st.st_mode):
                raise ScanOCRContainmentUnavailableError("Scratch component is not a directory", reason="invalid_tmp_root")
            if is_last:
                if st.st_uid != uid or stat.S_IMODE(st.st_mode) != 0o700:
                    raise ScanOCRContainmentUnavailableError("Scratch root must be service-owned 0700", reason="invalid_root_mode")
            elif st.st_uid not in (0, uid) or (st.st_mode & 0o022) != 0:
                raise ScanOCRContainmentUnavailableError("Untrusted scratch ancestor", reason="untrusted_ancestor")
        mnt_id = _verify_tmpfs_mount_and_capacity(
            cur_fd, st, expected_mnt_id=None, mountinfo_path=mountinfo_path,
            min_free_bytes=min_free_bytes, min_free_inodes=min_free_inodes, proc_fd=proc_fd,
        )
        return cur_fd, int(st.st_dev), int(st.st_ino), mnt_id
    except ScanOCRContainmentUnavailableError:
        if cur_fd >= 0:
            os.close(cur_fd)
        raise
    except OSError as exc:
        if cur_fd >= 0:
            os.close(cur_fd)
        raise ScanOCRContainmentUnavailableError("Unable to open scratch root", reason="tmp_root_open_failed") from exc


def revalidate_pinned_root(
    root_fd: int, expected_dev: int, expected_ino: int, expected_mnt_id: int,
    required_bytes: int, required_inodes: int, *, mountinfo_path: str = "/proc/self/mountinfo",
    proc_fd: int | None = None,
) -> None:
    try:
        st = os.fstat(root_fd)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Pinned scratch root unreadable", reason="pinned_root_lost") from exc
    if (not stat.S_ISDIR(st.st_mode) or st.st_uid != os.geteuid() or stat.S_IMODE(st.st_mode) != 0o700
            or st.st_dev != expected_dev or st.st_ino != expected_ino):
        raise ScanOCRContainmentUnavailableError("Pinned scratch root identity changed", reason="pinned_root_changed")
    _verify_tmpfs_mount_and_capacity(
        root_fd, st, expected_mnt_id=expected_mnt_id, mountinfo_path=mountinfo_path,
        min_free_bytes=required_bytes, min_free_inodes=required_inodes, proc_fd=proc_fd,
    )


def _is_trusted_owner_and_mode(st: os.stat_result, uid: int, gid: int) -> bool:
    if st.st_uid not in (0, uid):
        return False
    if (st.st_mode & 0o002) != 0:
        return False
    if (st.st_uid == 0 or st.st_gid != gid) and (st.st_mode & 0o020) != 0:
        return False
    return True


def _verify_trusted_path_ancestors(path: str, *, reason: str) -> None:
    uid, gid = os.geteuid(), os.getegid()
    for candidate in (path, os.path.realpath(path)):
        cur = os.path.dirname(candidate)
        while True:
            try:
                lst = os.lstat(cur)
                st = os.stat(cur) if stat.S_ISLNK(lst.st_mode) else lst
            except OSError as exc:
                raise ScanOCRContainmentUnavailableError("Pinned path ancestor unreadable", reason=reason) from exc
            if lst.st_uid not in (0, uid) or not stat.S_ISDIR(st.st_mode) or not _is_trusted_owner_and_mode(st, uid, gid):
                raise ScanOCRContainmentUnavailableError("Untrusted pinned path ancestor", reason=reason)
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent


def _validate_pinned_executable(path: str | None, *, required: bool, reason: str) -> str | None:
    if not path:
        if required:
            raise ScanOCRContainmentUnavailableError("Missing pinned executable", reason=reason)
        return None
    if not os.path.isabs(path) or "\x00" in path or any(p == ".." for p in path.split("/")):
        raise ScanOCRContainmentUnavailableError("Pinned executable must be clean absolute path", reason=reason)
    uid, gid = os.geteuid(), os.getegid()
    try:
        lst = os.lstat(path)
        st = os.stat(path)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Pinned executable unavailable", reason=reason) from exc
    if lst.st_uid not in (0, uid) or not stat.S_ISREG(st.st_mode) or not os.access(path, os.X_OK):
        raise ScanOCRContainmentUnavailableError("Pinned executable not runnable", reason=reason)
    if not _is_trusted_owner_and_mode(st, uid, gid):
        raise ScanOCRContainmentUnavailableError("Untrusted pinned executable permissions", reason=reason)
    _verify_trusted_path_ancestors(path, reason=reason)
    return path


def _validate_pinned_directory(path: str | None, *, reason: str) -> str | None:
    if path is None:
        return None
    if not path or not os.path.isabs(path) or "\x00" in path or any(p == ".." for p in path.split("/")):
        raise ScanOCRContainmentUnavailableError("Pinned directory must be clean absolute path", reason=reason)
    uid, gid = os.geteuid(), os.getegid()
    try:
        lst = os.lstat(path)
        st = os.stat(path)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Pinned directory unavailable", reason=reason) from exc
    if lst.st_uid not in (0, uid) or not stat.S_ISDIR(st.st_mode) or not _is_trusted_owner_and_mode(st, uid, gid):
        raise ScanOCRContainmentUnavailableError("Untrusted pinned directory permissions", reason=reason)
    _verify_trusted_path_ancestors(path, reason=reason)
    return path


def verify_local_host_contract(
    *, environ: Mapping[str, str] | None = None, mountinfo_path: str = "/proc/self/mountinfo",
    swaps_path: str = "/proc/swaps", core_pattern_path: str = "/proc/sys/kernel/core_pattern",
    apply_controls: bool = True,
) -> HostPreflightResult:
    env = os.environ if environ is None else environ
    ok, reason = check_linux_primitives()
    if not ok:
        return HostPreflightResult(ok=False, reason=reason)
    try:
        proc_fd, proc_dev, proc_mnt_id = open_verified_procfs(mountinfo_path)
    except ScanOCRContainmentUnavailableError as exc:
        return HostPreflightResult(ok=False, reason=exc.reason or "procfs_unverified")
    active_swap: bool | None = None
    ext_core: bool | None = None
    try:
        ok, active_swap, reason = check_swap_policy(swaps_path, env)
        if not ok:
            os.close(proc_fd)
            return HostPreflightResult(ok=False, reason=reason, active_swap=active_swap)
        ok, ext_core, reason = check_coredump_policy(core_pattern_path, env, apply_controls=apply_controls)
        if not ok:
            os.close(proc_fd)
            return HostPreflightResult(ok=False, reason=reason, active_swap=active_swap, core_pattern_external=ext_core)
        pdfium_py = _validate_pinned_executable(
            env.get(OCR_PDFIUM_PYTHON_ENV) or sys.executable, required=True, reason="invalid_pdfium_command",
        )
        tess_raw = env.get(OCR_TESSERACT_BIN_ENV)
        tess_bin = _validate_pinned_executable(
            tess_raw if tess_raw is not None else shutil.which("tesseract"),
            required=tess_raw is not None, reason="invalid_tesseract_command",
        )
        tessdata = _validate_pinned_directory(env.get(OCR_TESSDATA_PREFIX_ENV), reason="invalid_tessdata_prefix")
        root_fd, root_dev, root_ino, root_mnt_id = open_verified_tmp_root(
            env.get(OCR_TMP_ROOT_ENV, ""), mountinfo_path=mountinfo_path, proc_fd=proc_fd,
        )
    except ScanOCRContainmentUnavailableError as exc:
        os.close(proc_fd)
        return HostPreflightResult(
            ok=False, reason=exc.reason or "host_preflight_failed",
            active_swap=active_swap, core_pattern_external=ext_core,
        )
    except BaseException:
        os.close(proc_fd)
        raise
    return HostPreflightResult(
        True, None, active_swap, ext_core, root_fd, root_dev, root_ino, root_mnt_id,
        pdfium_py, tess_bin, tessdata, proc_fd, proc_dev, proc_mnt_id,
    )


_OCR_PAGE_KEYS = frozenset({"page", "width", "height", "rotation", "source", "text", "lines", "warnings"})
_OCR_LINE_KEYS = frozenset({"text", "bbox", "words"})
_OCR_WORD_KEYS = frozenset({"text", "bbox", "conf", "source", "critical", "verified", "readings"})
_OCR_READING_KEYS = frozenset({"text", "conf", "config"})
_VALID_SOURCES = frozenset({"OCR", "PDF_TEXT"})
_VALID_CRITICAL = frozenset({"money", "number", "date", "percent", "negation"})
_VALID_ROTATIONS = frozenset({0, 90, 180, 270})


def _is_finite_number(val: Any) -> bool:
    return type(val) in (int, float) and math.isfinite(val)


def _validate_bbox(bbox: Any, width: float, height: float) -> None:
    if not isinstance(bbox, list) or len(bbox) != 4 or not all(_is_finite_number(v) for v in bbox):
        raise ValueError("Invalid OCR bbox geometry")
    x0, top, x1, bottom = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    if x0 < 0.0 or top < 0.0 or x0 > x1 or top > bottom or x1 > width + 0.01 or bottom > height + 0.01:
        raise ValueError("OCR bbox outside page geometry or inverted")


def validate_ocr_page_payload(data: Any, *, expected_page: int | None = None, require_ocr_source: bool = False) -> dict[str, Any]:
    if not isinstance(data, dict) or set(data.keys()) != _OCR_PAGE_KEYS:
        raise ValueError("Malformed OCR page payload keys")
    page = data["page"]
    if type(page) is not int or not 1 <= page <= config.MAX_PDF_PAGES:
        raise ValueError("Invalid OCR page number")
    if expected_page is not None and page != expected_page:
        raise ValueError("OCR page does not match selected page")
    width, height = data["width"], data["height"]
    if not _is_finite_number(width) or not _is_finite_number(height) or width <= 0.0 or height <= 0.0:
        raise ValueError("Invalid OCR page dimensions")
    width_f, height_f = float(width), float(height)
    rotation = data["rotation"]
    if type(rotation) is not int or rotation not in _VALID_ROTATIONS:
        raise ValueError("Invalid OCR page rotation")
    source = data["source"]
    if not isinstance(source, str) or (source != "OCR" if require_ocr_source else source not in _VALID_SOURCES):
        raise ValueError("Invalid OCR page source")
    text = data["text"]
    if not isinstance(text, str) or len(text) > 20_000:
        raise ValueError("Invalid OCR page text")
    warnings = data["warnings"]
    if not isinstance(warnings, list) or len(warnings) > 256 or not all(isinstance(w, str) for w in warnings):
        raise ValueError("Invalid OCR page warnings")
    lines = data["lines"]
    if not isinstance(lines, list) or len(lines) > 1024:
        raise ValueError("Invalid OCR page lines")
    word_count = 0
    for ln in lines:
        if not isinstance(ln, dict) or set(ln.keys()) != _OCR_LINE_KEYS:
            raise ValueError("Malformed OCR line")
        if not isinstance(ln["text"], str) or len(ln["text"]) > 20_000:
            raise ValueError("Invalid OCR line text")
        _validate_bbox(ln["bbox"], width_f, height_f)
        words = ln["words"]
        if not isinstance(words, list):
            raise ValueError("Invalid OCR line words")
        for w in words:
            word_count += 1
            if word_count > 4096:
                raise ValueError("OCR word limit exceeded")
            if not isinstance(w, dict) or set(w.keys()) != _OCR_WORD_KEYS:
                raise ValueError("Malformed OCR word")
            if not isinstance(w["text"], str):
                raise ValueError("Invalid OCR word text")
            _validate_bbox(w["bbox"], width_f, height_f)
            wsrc = w["source"]
            if not isinstance(wsrc, str) or wsrc not in _VALID_SOURCES:
                raise ValueError("Invalid OCR word source")
            conf = w["conf"]
            if wsrc == "OCR":
                if not _is_finite_number(conf) or not 0.0 <= float(conf) <= 100.0:
                    raise ValueError("Invalid OCR word confidence")
            elif conf is not None and (not _is_finite_number(conf) or not 0.0 <= float(conf) <= 100.0):
                raise ValueError("Invalid PDF_TEXT word confidence")
            crit = w["critical"]
            if crit is not None and (not isinstance(crit, str) or crit not in _VALID_CRITICAL):
                raise ValueError("Invalid OCR critical kind")
            if w["verified"] is not False:
                raise ValueError("Invalid OCR verified flag")
            readings = w["readings"]
            if not isinstance(readings, list) or len(readings) > 3:
                raise ValueError("Invalid OCR word readings")
            for r in readings:
                if not isinstance(r, dict) or set(r.keys()) != _OCR_READING_KEYS:
                    raise ValueError("Malformed OCR reading")
                if not isinstance(r["text"], str) or len(r["text"]) > 64:
                    raise ValueError("Invalid OCR reading text")
                rconf = r["conf"]
                if rconf is not None and (not _is_finite_number(rconf) or not 0.0 <= float(rconf) <= 100.0):
                    raise ValueError("Invalid OCR reading confidence")
                if not isinstance(r["config"], str):
                    raise ValueError("Invalid OCR reading config")
    return data


def validate_scan_result_payload(kind: str, request_payload: Mapping[str, Any], decoded: Any) -> Any:
    """Validate kind-specific decoded result strictly before accepting a candidate."""
    if kind == "intake_count":
        if not isinstance(decoded, dict) or set(decoded.keys()) != {"page_count"}:
            raise ValueError("Malformed intake_count payload")
        pc = decoded["page_count"]
        if type(pc) is not int or not 1 <= pc <= config.MAX_PDF_PAGES:
            raise ValueError("Invalid intake_count page_count")
        return decoded
    if kind == "page_recognize_force":
        req_page = request_payload.get("page")
        expected_page = req_page if type(req_page) is int else None
        return validate_ocr_page_payload(decoded, expected_page=expected_page, require_ocr_source=True)
    if kind == "page_preview":
        if not isinstance(decoded, bytes) or not decoded.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("Malformed page_preview PNG payload")
        return decoded
    if kind in ("pack_probe", "structured_compare"):
        if not isinstance(decoded, dict):
            raise ValueError(f"Malformed {kind} JSON object payload")
        return decoded
    raise ValueError(f"Result payload not allowed for job kind {kind!r}")
