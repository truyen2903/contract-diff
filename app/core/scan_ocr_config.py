"""Host contract, opt-in gate, typed errors, and job envelopes for Local Experimental scan OCR."""

from __future__ import annotations

from collections.abc import Mapping
import ctypes
from dataclasses import dataclass
import inspect
import os
import shutil
import signal
import stat
import sys
import tempfile
from typing import Any, Literal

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

    def close(self) -> None:
        if self.root_fd is not None:
            try:
                os.close(self.root_fd)
            except OSError:
                pass
            self.root_fd = None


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


def _parse_mountinfo(path: str) -> list[tuple[int, str, str, str, str, str]]:
    entries: list[tuple[int, str, str, str, str, str]] = []
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            sep = line.find(" - ")
            if sep < 0:
                continue
            left, right = line[:sep].split(), line[sep + 3 :].split()
            if len(left) >= 6 and len(right) >= 3 and left[0].isdigit():
                entries.append((int(left[0]), left[2], left[4], left[5], right[0], right[2]))
    return entries


def verify_procfs_mount(mountinfo_path: str = "/proc/self/mountinfo") -> tuple[bool, str | None]:
    try:
        proc_entries = [e for e in _parse_mountinfo(mountinfo_path) if e[2] == "/proc" and e[4] == "proc"]
    except OSError:
        return False, "mountinfo_unreadable"
    if not proc_entries:
        return False, "procfs_not_mounted"
    _, _, _, m_opts, _, s_opts = proc_entries[-1]
    for opt in (o.strip() for o in (m_opts + "," + s_opts).split(",") if o.strip()):
        if opt == "hidepid" or (opt.startswith("hidepid=") and opt.split("=", 1)[1].strip().lower() not in ("0", "off")):
            return False, "procfs_visibility_restricted"
    try:
        if not open("/proc/self/stat", "r", encoding="ascii").read().strip():
            return False, "procfs_stat_unreadable"
    except OSError:
        return False, "procfs_stat_unreadable"
    return True, None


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


def _read_fd_mount_id(fd: int) -> int | None:
    try:
        with open(f"/proc/self/fdinfo/{fd}", "r", encoding="ascii", errors="replace") as fh:
            for line in fh:
                if line.startswith("mnt_id:"):
                    return int(line.split(":", 1)[1].strip())
    except (OSError, ValueError):
        return None
    return None


def _verify_tmpfs_mount_and_capacity(
    root_fd: int, root_st: os.stat_result, *, expected_mnt_id: int | None,
    mountinfo_path: str, min_free_bytes: int, min_free_inodes: int,
) -> int:
    mnt_id = _read_fd_mount_id(root_fd)
    if mnt_id is None or (expected_mnt_id is not None and mnt_id != expected_mnt_id):
        raise ScanOCRContainmentUnavailableError("Scratch mount ID mismatch", reason="mount_id_mismatch")
    try:
        matched = [e for e in _parse_mountinfo(mountinfo_path) if e[0] == mnt_id]
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Unable to read mountinfo", reason="mountinfo_unreadable") from exc
    if not matched:
        raise ScanOCRContainmentUnavailableError("Scratch mount ID not found", reason="mount_not_found")
    _, maj_min, _, m_opts, fstype, s_opts = matched[-1]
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
            min_free_bytes=min_free_bytes, min_free_inodes=min_free_inodes,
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
        min_free_bytes=required_bytes, min_free_inodes=required_inodes,
    )


def _validate_pinned_executable(path: str | None, *, required: bool, reason: str) -> str | None:
    if not path:
        if required:
            raise ScanOCRContainmentUnavailableError("Missing pinned executable", reason=reason)
        return None
    if not os.path.isabs(path) or "\x00" in path:
        raise ScanOCRContainmentUnavailableError("Pinned executable must be absolute", reason=reason)
    try:
        st = os.stat(path)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Pinned executable unavailable", reason=reason) from exc
    if not stat.S_ISREG(st.st_mode) or not os.access(path, os.X_OK):
        raise ScanOCRContainmentUnavailableError("Pinned executable not runnable", reason=reason)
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
    ok, reason = verify_procfs_mount(mountinfo_path)
    if not ok:
        return HostPreflightResult(ok=False, reason=reason)
    ok, active_swap, reason = check_swap_policy(swaps_path, env)
    if not ok:
        return HostPreflightResult(ok=False, reason=reason, active_swap=active_swap)
    ok, ext_core, reason = check_coredump_policy(core_pattern_path, env, apply_controls=apply_controls)
    if not ok:
        return HostPreflightResult(ok=False, reason=reason, active_swap=active_swap, core_pattern_external=ext_core)
    try:
        pdfium_py = _validate_pinned_executable(env.get(OCR_PDFIUM_PYTHON_ENV) or sys.executable, required=True, reason="invalid_pdfium_command")
        tess_raw = env.get(OCR_TESSERACT_BIN_ENV)
        tess_bin = _validate_pinned_executable(tess_raw if tess_raw is not None else shutil.which("tesseract"), required=tess_raw is not None, reason="invalid_tesseract_command")
        tessdata = env.get(OCR_TESSDATA_PREFIX_ENV)
        if tessdata is not None and (not os.path.isabs(tessdata) or not os.path.isdir(tessdata)):
            return HostPreflightResult(ok=False, reason="invalid_tessdata_prefix", active_swap=active_swap, core_pattern_external=ext_core)
        root_fd, root_dev, root_ino, root_mnt_id = open_verified_tmp_root(env.get(OCR_TMP_ROOT_ENV, ""), mountinfo_path=mountinfo_path)
    except ScanOCRContainmentUnavailableError as exc:
        return HostPreflightResult(ok=False, reason=exc.reason or "host_preflight_failed", active_swap=active_swap, core_pattern_external=ext_core)
    return HostPreflightResult(True, None, active_swap, ext_core, root_fd, root_dev, root_ino, root_mnt_id, pdfium_py, tess_bin, tessdata)
