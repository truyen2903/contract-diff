"""Host contract, opt-in gate, ABI/libc qualification, FD slots, typed errors, and strict validators for scan OCR."""

from __future__ import annotations

from collections.abc import Callable, Mapping
import ctypes
from dataclasses import dataclass, field
import errno
import inspect
import json
import math
import os
import shutil
import signal
import stat
import sys
import tempfile
import threading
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
_UNSET = object()

_STDLIB_THREAD_START = threading.Thread.start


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
OCR_ORIGIN_ENV = "OCR_FIRST_CLASS_ORIGIN"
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

MAX_JSON_INT_TOKEN_CHARS = 24
MAX_JSON_FLOAT_TOKEN_CHARS = 32
MAX_JSON_DEPTH = 32
MAX_OCR_GEOMETRY_EXTENT = 1_000_000.0
_MIN_I64 = -(1 << 63)
_MAX_I64 = (1 << 63) - 1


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
class StartupGrant:
    """One-shot lifespan grant created on the async side; revoked before shutdown lock acquisition."""

    revoked: bool = False
    bound: bool = False
    bound_generation: Any = None
    bound_ticket: Any = None


@dataclass(slots=True)
class FdSlot:
    """Preallocated one-shot FD custody slot with Linux close-errno and ambiguity receipts (zero __del__)."""

    fd: int = -1
    acquire_pending: bool = False
    close_invoked: bool = False
    retired: bool = False
    close_errno: int | None = None
    bad_fd_violation: bool = False
    ambiguous: bool = False

    def unresolved_custody_fault(self) -> str | None:
        """Return the fault that prevents proving physical retirement."""
        if self.acquire_pending and self.fd < 0:
            return "fd_acquire_ambiguous"
        if self.bad_fd_violation:
            return "fd_close_ebadf"
        if self.ambiguous or (self.close_invoked and not self.retired):
            return "fd_close_ambiguous"
        return None

    def custody_fault(self) -> str | None:
        """Return any sticky fault, including a verified Linux late close."""
        unresolved = self.unresolved_custody_fault()
        if unresolved is not None:
            return unresolved
        if self.close_errno is None or self.close_errno in (0, errno.EINTR):
            return None
        try:
            return f"fd_close_error:{self.close_errno}"
        except MemoryError:
            return "fd_close_failed"

    def reset_for_reuse(self) -> None:
        if self.fd >= 0 or self.custody_fault() is not None:
            raise RuntimeError("Cannot reuse FD slot with live or faulted custody")
        self.fd = -1
        self.acquire_pending = False
        self.close_invoked = False
        self.retired = False
        self.close_errno = None

    def transfer_to(self, dest: "FdSlot") -> None:
        if self.fd < 0 or self.custody_fault() is not None:
            raise RuntimeError("Source FD slot lacks verified custody")
        dest.reset_for_reuse()
        dest.fd = self.fd
        self.fd = -1
        self.acquire_pending = False
        self.close_invoked = False
        self.retired = False
        self.close_errno = None


def open_fd_into_slot(
    slot: FdSlot, path: str, flags: int, mode: int = 0o777, *, dir_fd: int | None = None,
) -> None:
    slot.reset_for_reuse()
    slot.acquire_pending = True
    try:
        slot.fd = os.open(path, flags, mode, dir_fd=dir_fd)
    except OSError:
        # A qualified open error returns no descriptor.
        slot.acquire_pending = False
        raise
    slot.acquire_pending = False


def retire_fd_slot(
    slot: FdSlot,
    *,
    close_fn: Callable[[int], None] = os.close,
    pre_close_hook: Callable[[FdSlot], None] | None = None,
) -> tuple[bool, str | None]:
    """Retire a known FD slot at most once per acquisition per Linux close(2) and H2 rules.

    - Provable pre-call error (pre_close_hook raising) leaves slot.fd valid and retryable.
    - Observed 0 or EINTR retires the numeric slot without latching.
    - Observed EIO / other late close errno retires the numeric slot, records errno, and returns fault.
    - Observed EBADF records ownership violation, retires the numeric slot, and returns fault.
    - Non-OSError exception after close invocation marks slot ambiguous and forbids numeric reuse.
    """
    fault = slot.custody_fault()
    if fault is not None:
        return False, fault
    if slot.fd < 0:
        return True, None
    if pre_close_hook is not None:
        pre_close_hook(slot)
    fd = slot.fd
    slot.acquire_pending = False
    slot.close_invoked = True
    try:
        close_fn(fd)
    except OSError as exc:
        slot.fd = -1
        err = exc.errno
        if err == errno.EINTR:
            slot.close_errno = errno.EINTR
            slot.retired = True
            return True, None
        if err == errno.EBADF:
            slot.close_errno = errno.EBADF
            slot.bad_fd_violation = True
            slot.retired = True
            return False, "fd_close_ebadf"
        slot.close_errno = err if err is not None else -1
        slot.retired = True
        return False, slot.custody_fault()
    except Exception:
        slot.fd = -1
        slot.ambiguous = True
        return False, "fd_close_ambiguous"
    except BaseException:
        slot.fd = -1
        slot.ambiguous = True
        slot.retired = False
        raise
    slot.fd = -1
    slot.close_errno = 0
    slot.retired = True
    return True, None


@dataclass(slots=True)
class QualificationFdSlots:
    """Fixed owner-scoped FD slots for alternating traversal, transient reads, procfs, root, and lock."""

    trav_a: FdSlot
    trav_b: FdSlot
    text_fd: FdSlot
    proc_fd: FdSlot
    root_fd: FdSlot
    lock_fd: FdSlot
    proc_read_fd: FdSlot
    proc_read_recovery_fd: FdSlot
    preceding_pins: tuple[FdSlot, ...] = field(init=False)
    all_pins: tuple[FdSlot, ...] = field(init=False)

    def __post_init__(self) -> None:
        self.preceding_pins = (
            self.trav_a, self.trav_b, self.text_fd, self.proc_read_fd, self.proc_read_recovery_fd,
            self.root_fd, self.proc_fd,
        )
        self.all_pins = (*self.preceding_pins, self.lock_fd)

    def custody_fault(self) -> str | None:
        unresolved = self.unresolved_custody_fault()
        if unresolved is not None:
            return unresolved
        for slot in self.all_pins:
            reason = slot.custody_fault()
            if reason is not None:
                return reason
        return None

    def unresolved_custody_fault(self) -> str | None:
        for slot in self.all_pins:
            reason = slot.unresolved_custody_fault()
            if reason is not None:
                return reason
        return None

    @classmethod
    def create(cls) -> "QualificationFdSlots":
        return cls(FdSlot(), FdSlot(), FdSlot(), FdSlot(), FdSlot(), FdSlot(), FdSlot(), FdSlot())

    def close_transients(
        self,
        *,
        close_fn: Callable[[int], None] = os.close,
        pre_close_hook: Callable[[str, FdSlot], None] | None = None,
    ) -> tuple[bool, str | None]:
        first_err: str | None = None
        for name, slot in (
            ("trav_a", self.trav_a), ("trav_b", self.trav_b), ("text_fd", self.text_fd),
            ("proc_read_fd", self.proc_read_fd), ("proc_read_recovery_fd", self.proc_read_recovery_fd),
        ):
            hook = (lambda s, n=name: pre_close_hook(n, s)) if pre_close_hook is not None else None
            ok, err = retire_fd_slot(slot, close_fn=close_fn, pre_close_hook=hook)
            if not ok and first_err is None:
                first_err = err
        return first_err is None, first_err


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
            if fd is not None and fd >= 0:
                try:
                    os.close(fd)
                except OSError:
                    pass
                setattr(self, attr, None)


# ── Qualified Linux glibc / GIL / CPython / sigaction ABI checks ────────────


class _SigactionHandlerUnion(ctypes.Union):
    _fields_ = [
        ("sa_handler", ctypes.c_void_p),
        ("sa_sigaction", ctypes.c_void_p),
    ]


class _SigactionLinux64(ctypes.Structure):
    """Header-verified glibc Linux LP64 struct sigaction (x86_64 and aarch64)."""

    _fields_ = [
        ("handler_union", _SigactionHandlerUnion),
        ("sa_mask", ctypes.c_ulong * 16),
        ("sa_flags", ctypes.c_int),
        ("sa_restorer", ctypes.c_void_p),
    ]


@dataclass(frozen=True, slots=True)
class SigactionABIDescriptor:
    abi_version: int
    machine: str
    struct_type: type[ctypes.Structure]
    expected_size: int
    expected_alignment: int
    offset_handler: int
    offset_mask: int
    offset_flags: int
    offset_restorer: int
    sa_nocldwait: int
    sa_siginfo: int
    sig_ign: int
    sigchld: int


def _build_qualified_sigaction_abis() -> dict[str, SigactionABIDescriptor]:
    if not sys.platform.startswith("linux") or not hasattr(signal, "SIGCHLD"):
        return {}
    sigchld = int(signal.SIGCHLD)
    sig_ign = int(signal.SIG_IGN)
    return {
        arch: SigactionABIDescriptor(
            abi_version=1,
            machine=arch,
            struct_type=_SigactionLinux64,
            expected_size=152,
            expected_alignment=8,
            offset_handler=0,
            offset_mask=8,
            offset_flags=136,
            offset_restorer=144,
            sa_nocldwait=2,
            sa_siginfo=4,
            sig_ign=sig_ign,
            sigchld=sigchld,
        )
        for arch in ("x86_64", "aarch64")
    }


_QUALIFIED_SIGACTION_ABIS: dict[str, SigactionABIDescriptor] = _build_qualified_sigaction_abis()


def get_qualified_sigaction_abi(machine: str | None = None) -> SigactionABIDescriptor | None:
    if not sys.platform.startswith("linux") or ctypes.sizeof(ctypes.c_void_p) != 8:
        return None
    arch = os.uname().machine if machine is None else machine
    return _QUALIFIED_SIGACTION_ABIS.get(arch)


def validate_sigaction_abi_descriptor(
    desc: Any, *, machine: str | None = None,
) -> tuple[bool, str | None]:
    if not sys.platform.startswith("linux"):
        return False, "unsupported_platform"
    if not isinstance(desc, SigactionABIDescriptor):
        return False, "sigaction_abi_unqualified"
    cur_machine = os.uname().machine if machine is None else machine
    if desc.abi_version != 1 or desc.machine != cur_machine or ctypes.sizeof(ctypes.c_void_p) != 8:
        return False, "sigaction_abi_unqualified"
    st_type = desc.struct_type
    if not (isinstance(st_type, type) and issubclass(st_type, ctypes.Structure)):
        return False, "sigaction_abi_unqualified"
    if ctypes.sizeof(st_type) != desc.expected_size or ctypes.alignment(st_type) != desc.expected_alignment:
        return False, "sigaction_abi_unqualified"
    try:
        hu_field = getattr(st_type, "handler_union")
        mask_field = getattr(st_type, "sa_mask")
        flags_field = getattr(st_type, "sa_flags")
        rest_field = getattr(st_type, "sa_restorer")
    except AttributeError:
        return False, "sigaction_abi_unqualified"
    if (
        hu_field.offset != desc.offset_handler
        or mask_field.offset != desc.offset_mask
        or flags_field.offset != desc.offset_flags
        or rest_field.offset != desc.offset_restorer
    ):
        return False, "sigaction_abi_unqualified"
    fields_map = dict(getattr(st_type, "_fields_", ()))
    union_type = fields_map.get("handler_union")
    if not (isinstance(union_type, type) and issubclass(union_type, ctypes.Union)):
        return False, "sigaction_abi_unqualified"
    try:
        if union_type.sa_handler.offset != 0 or union_type.sa_sigaction.offset != 0:
            return False, "sigaction_abi_unqualified"
        if union_type.sa_handler.size != ctypes.sizeof(ctypes.c_void_p):
            return False, "sigaction_abi_unqualified"
    except AttributeError:
        return False, "sigaction_abi_unqualified"
    if (
        desc.sa_nocldwait <= 0
        or desc.sa_siginfo <= 0
        or desc.sa_nocldwait == desc.sa_siginfo
        or (desc.sa_nocldwait & (desc.sa_nocldwait - 1)) != 0
        or (desc.sa_siginfo & (desc.sa_siginfo - 1)) != 0
    ):
        return False, "sigaction_abi_unqualified"
    if desc.sig_ign != int(signal.SIG_IGN) or desc.sigchld != int(signal.SIGCHLD):
        return False, "sigaction_abi_unqualified"
    return True, None


def check_sigchld_disposition(
    *, abi_descriptor: Any = _UNSET, libc: Any = None,
) -> tuple[bool, str | None]:
    """Query actual process SIGCHLD disposition via typed ctypes sigaction(2) after validating ABI."""
    desc = get_qualified_sigaction_abi() if abi_descriptor is _UNSET else abi_descriptor
    ok_abi, abi_reason = validate_sigaction_abi_descriptor(desc)
    if not ok_abi or desc is None:
        return False, abi_reason or "sigaction_abi_unqualified"
    try:
        lib = ctypes.CDLL(None, use_errno=True) if libc is None else libc
        fn = lib.sigaction
        ptr_t = ctypes.POINTER(desc.struct_type)
        fn.argtypes = [ctypes.c_int, ptr_t, ptr_t]
        fn.restype = ctypes.c_int
        old = desc.struct_type()
        rc = int(fn(desc.sigchld, None, ctypes.byref(old)))
    except (OSError, AttributeError, TypeError, ValueError):
        return False, "sigaction_query_failed"
    if rc != 0:
        return False, "sigaction_query_failed"
    flags = int(old.sa_flags)
    if bool(flags & desc.sa_nocldwait):
        return False, "sigchld_nocldwait"
    # Read/compare handler union member ONLY on the non-SA_SIGINFO branch.
    if not (flags & desc.sa_siginfo):
        handler_val = old.handler_union.sa_handler
        if (0 if handler_val is None else int(handler_val)) == desc.sig_ign:
            return False, "sigchld_ignored"
    return True, None


def check_gil_enabled() -> tuple[bool, str | None]:
    if sys.implementation.name != "cpython":
        return False, "unsupported_python_runtime"
    probe = getattr(sys, "_is_gil_enabled", None)
    if callable(probe) and not bool(probe()):
        return False, "gil_disabled"
    return True, None


def check_cpython_thread_start_qualified() -> bool:
    """Qualify exact CPython 3.14 unmodified stdlib Thread.start for certified pre-launch RuntimeError."""
    return (
        sys.implementation.name == "cpython"
        and sys.version_info[:2] == (3, 14)
        and threading.Thread.start is _STDLIB_THREAD_START
    )


def _parse_glibc_ver_str(raw: str) -> tuple[int, int] | None:
    s = raw.strip()
    if s.startswith("glibc "):
        s = s[6:].strip()
    elif any(ch.isalpha() for ch in s):
        return None
    parts = s.split(".")
    if len(parts) < 2 or not parts[0].isdigit() or not parts[1].isdigit():
        return None
    return int(parts[0]), int(parts[1])


def detect_glibc_version() -> tuple[int, int] | None:
    if not sys.platform.startswith("linux"):
        return None
    if hasattr(os, "confstr"):
        try:
            cs = os.confstr("CS_GNU_LIBC_VERSION")
            if isinstance(cs, str) and cs.startswith("glibc "):
                parsed = _parse_glibc_ver_str(cs)
                if parsed is not None:
                    return parsed
        except (OSError, ValueError):
            pass
    try:
        lib = ctypes.CDLL(None)
        fn = lib.gnu_get_libc_version
        fn.argtypes = []
        fn.restype = ctypes.c_char_p
        raw = fn()
        if isinstance(raw, bytes):
            return _parse_glibc_ver_str(raw.decode("ascii", errors="strict"))
    except (OSError, AttributeError, UnicodeDecodeError):
        pass
    return None


def check_glibc_version(min_version: tuple[int, int] = (2, 34)) -> tuple[bool, str | None]:
    ver = detect_glibc_version()
    if ver is None or ver < min_version:
        return False, "unsupported_libc"
    return True, None


def scan_ocr_opt_in_requested(environ: Mapping[str, str] | None = None) -> bool:
    return (os.environ if environ is None else environ).get(OCR_ENABLED_ENV) == "1"


def check_linux_primitives() -> tuple[bool, str | None]:
    if not sys.platform.startswith("linux"):
        return False, "unsupported_platform"
    ok_gil, gil_reason = check_gil_enabled()
    if not ok_gil:
        return False, gil_reason
    ok_glibc, glibc_reason = check_glibc_version()
    if not ok_glibc:
        return False, glibc_reason
    req_os = (
        "posix_spawn", "POSIX_SPAWN_DUP2", "POSIX_SPAWN_CLOSEFROM", "waitid", "P_PID",
        "WEXITED", "WNOWAIT", "WNOHANG", "waitpid", "killpg", "kill", "O_NOFOLLOW", "O_DIRECTORY", "O_CLOEXEC",
        "pipe2",
    )
    if any(not hasattr(os, n) for n in req_os) or "setsid" not in inspect.signature(os.posix_spawn).parameters:
        return False, "missing_linux_primitives"
    if fcntl is None or not hasattr(fcntl, "flock") or _get_prctl() is None:
        return False, "missing_linux_primitives"
    if resource is None or any(not hasattr(resource, r) for r in ("RLIMIT_CORE", "RLIMIT_AS", "RLIMIT_DATA", "RLIMIT_FSIZE")):
        return False, "missing_rlimit"
    ok_abi, abi_reason = validate_sigaction_abi_descriptor(get_qualified_sigaction_abi())
    if not ok_abi:
        return False, abi_reason
    return True, None


# ── Mountinfo, procfs, swap, coredump, and slotted root qualification ───────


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


def _read_text_fd(
    path: str,
    *,
    dir_fd: int | None = None,
    slot: FdSlot | None = None,
    close_fn: Callable[[int], None] = os.close,
    nofollow: bool = False,
) -> str:
    flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0)
    if nofollow:
        flags |= getattr(os, "O_NOFOLLOW", 0)
    target = FdSlot() if slot is None else slot
    open_fd_into_slot(target, path, flags, dir_fd=dir_fd)
    try:
        chunks = bytearray()
        while True:
            chunk = os.read(target.fd, 65536)
            if not chunk:
                break
            chunks.extend(chunk)
        return chunks.decode("utf-8", errors="replace")
    finally:
        ok_close, close_err = retire_fd_slot(target, close_fn=close_fn)
        if not ok_close and close_err is not None and sys.exc_info()[0] is None:
            raise ScanOCRContainmentUnavailableError("Transient FD close failed", reason=close_err)


def _parse_mountinfo(
    path: str,
    *,
    proc_fd: int | None = None,
    text_slot: FdSlot | None = None,
    close_fn: Callable[[int], None] = os.close,
) -> list[tuple[int, str, str, str, str, str, str]]:
    if proc_fd is not None and path == "/proc/self/mountinfo":
        return _parse_mountinfo_text(
            _read_text_fd("self/mountinfo", dir_fd=proc_fd, slot=text_slot, close_fn=close_fn)
        )
    return _parse_mountinfo_text(_read_text_fd(path, slot=text_slot, close_fn=close_fn))


def _proc_mount_options_ok(m_opts: str, s_opts: str) -> bool:
    for opt in (o.strip() for o in (m_opts + "," + s_opts).split(",") if o.strip()):
        if opt == "hidepid" or (opt.startswith("hidepid=") and opt.split("=", 1)[1].strip().lower() not in ("0", "off")):
            return False
        if opt == "subset" or opt.startswith("subset="):
            return False
    return True


def _verify_procfs_fd_and_mount(
    proc_fd: int,
    *,
    expected_dev: int | None,
    expected_mnt_id: int | None,
    mountinfo_path: str,
    text_slot: FdSlot | None = None,
    close_fn: Callable[[int], None] = os.close,
) -> tuple[int, int]:
    try:
        pst = os.fstat(proc_fd)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Procfs descriptor unreadable", reason="procfs_open_failed") from exc
    if not stat.S_ISDIR(pst.st_mode) or (expected_dev is not None and int(pst.st_dev) != expected_dev):
        raise ScanOCRContainmentUnavailableError("Procfs identity mismatch", reason="procfs_mount_id_mismatch")
    proc_mnt_id = _read_fd_mount_id(proc_fd, proc_fd=proc_fd, text_slot=text_slot, close_fn=close_fn)
    if proc_mnt_id is None or (expected_mnt_id is not None and proc_mnt_id != expected_mnt_id):
        raise ScanOCRContainmentUnavailableError("Procfs mount ID unreadable", reason="procfs_mount_id_mismatch")
    try:
        entries = _parse_mountinfo(mountinfo_path, proc_fd=proc_fd, text_slot=text_slot, close_fn=close_fn)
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
    stat_slot = FdSlot() if text_slot is None else text_slot
    try:
        open_fd_into_slot(stat_slot, f"{my_pid}/stat", os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=proc_fd)
        if os.fstat(stat_slot.fd).st_dev != pst.st_dev:
            raise ScanOCRContainmentUnavailableError("Procfs stat device mismatch", reason="procfs_mount_id_mismatch")
        raw_stat = os.read(stat_slot.fd, 4096).decode("ascii", errors="replace").strip()
    except ScanOCRContainmentUnavailableError:
        raise
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Procfs stat unreadable", reason="procfs_stat_unreadable") from exc
    finally:
        ok_close, close_err = retire_fd_slot(stat_slot, close_fn=close_fn)
        if not ok_close and close_err is not None and sys.exc_info()[0] is None:
            raise ScanOCRContainmentUnavailableError("Procfs stat FD close failed", reason=close_err)
    rparen = raw_stat.rfind(")")
    if not raw_stat.startswith(f"{my_pid} (") or rparen < 0:
        raise ScanOCRContainmentUnavailableError("Procfs stat invalid", reason="procfs_stat_unreadable")
    fields = raw_stat[rparen + 1 :].split()
    if len(fields) < 18 or not fields[2].lstrip("-").isdigit() or int(fields[2]) != os.getpgrp():
        raise ScanOCRContainmentUnavailableError("Procfs namespace pgrp mismatch", reason="procfs_pid_namespace_mismatch")
    return int(pst.st_dev), proc_mnt_id


def open_verified_procfs(
    mountinfo_path: str = "/proc/self/mountinfo",
    *,
    slots: QualificationFdSlots | None = None,
    close_fn: Callable[[int], None] = os.close,
    fault_hook: Callable[[str], None] | None = None,
) -> tuple[int, int, int]:
    """Open and pin /proc without symlinks into owner slot and verify effective full procfs mount."""
    local_slots = slots is None
    use_slots = QualificationFdSlots.create() if slots is None else slots
    if fault_hook is not None:
        fault_hook("startup_before_proc_open")
    try:
        open_fd_into_slot(use_slots.proc_fd, "/proc", os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Unable to open /proc", reason="procfs_open_failed") from exc
    if fault_hook is not None:
        fault_hook("startup_after_proc_open")
    try:
        proc_dev, proc_mnt_id = _verify_procfs_fd_and_mount(
            use_slots.proc_fd.fd,
            expected_dev=None,
            expected_mnt_id=None,
            mountinfo_path=mountinfo_path,
            text_slot=use_slots.text_fd,
            close_fn=close_fn,
        )
        fd_out = use_slots.proc_fd.fd
        if local_slots:
            use_slots.proc_fd.fd = -1  # ownership returned to standalone caller
        return fd_out, proc_dev, proc_mnt_id
    except BaseException:
        if local_slots:
            retire_fd_slot(use_slots.proc_fd, close_fn=close_fn)
        raise


def verify_procfs_mount(mountinfo_path: str = "/proc/self/mountinfo") -> tuple[bool, str | None]:
    try:
        proc_fd, _, _ = open_verified_procfs(mountinfo_path)
    except ScanOCRContainmentUnavailableError as exc:
        return False, exc.reason or "procfs_unverified"
    os.close(proc_fd)
    return True, None


def revalidate_pinned_procfs(
    proc_fd: int,
    expected_dev: int,
    expected_mnt_id: int,
    *,
    mountinfo_path: str = "/proc/self/mountinfo",
    text_slot: FdSlot | None = None,
    close_fn: Callable[[int], None] = os.close,
) -> None:
    _verify_procfs_fd_and_mount(
        proc_fd,
        expected_dev=expected_dev,
        expected_mnt_id=expected_mnt_id,
        mountinfo_path=mountinfo_path,
        text_slot=text_slot,
        close_fn=close_fn,
    )


def check_swap_policy(
    swaps_path: str = "/proc/swaps",
    environ: Mapping[str, str] | None = None,
    *,
    text_slot: FdSlot | None = None,
    close_fn: Callable[[int], None] = os.close,
) -> tuple[bool, bool | None, str | None]:
    env = os.environ if environ is None else environ
    try:
        raw = _read_text_fd(swaps_path, slot=text_slot, close_fn=close_fn)
        lines = [ln.strip() for ln in raw.splitlines() if ln.strip()]
    except (OSError, ScanOCRContainmentUnavailableError):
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
    text_slot: FdSlot | None = None,
    close_fn: Callable[[int], None] = os.close,
) -> tuple[bool, bool | None, str | None]:
    env = os.environ if environ is None else environ
    if apply_controls and not disable_process_dumps():
        return False, None, "process_dump_control_failed"
    try:
        stripped = _read_text_fd(core_pattern_path, slot=text_slot, close_fn=close_fn).strip()
    except (OSError, ScanOCRContainmentUnavailableError):
        return False, None, "core_pattern_unreadable"
    is_ext = (not stripped) or stripped.startswith("|") or stripped.startswith("@")
    if is_ext and env.get(OCR_COREDUMP_ATTESTED_ENV) != "1":
        return False, True, "coredump_external_handler_unattested"
    return True, is_ext, None


def _read_fd_mount_id(
    fd: int,
    *,
    proc_fd: int | None = None,
    text_slot: FdSlot | None = None,
    close_fn: Callable[[int], None] = os.close,
) -> int | None:
    try:
        if proc_fd is not None:
            text = _read_text_fd(f"self/fdinfo/{fd}", dir_fd=proc_fd, slot=text_slot, close_fn=close_fn)
        else:
            text = _read_text_fd(f"/proc/self/fdinfo/{fd}", slot=text_slot, close_fn=close_fn)
        for line in text.splitlines():
            if line.startswith("mnt_id:"):
                return int(line.split(":", 1)[1].strip())
    except (OSError, ValueError):
        return None
    return None


def _mountinfo_escape(path: str) -> str:
    return "".join(f"\\{ord(c):03o}" if c in " \t\n\\" else c for c in path)


def _verify_tmpfs_mount_and_capacity(
    root_fd: int,
    root_st: os.stat_result,
    *,
    expected_mnt_id: int | None,
    mountinfo_path: str,
    min_free_bytes: int,
    min_free_inodes: int,
    expected_root_path: str | None = None,
    proc_fd: int | None = None,
    text_slot: FdSlot | None = None,
    close_fn: Callable[[int], None] = os.close,
) -> int:
    mnt_id = _read_fd_mount_id(root_fd, proc_fd=proc_fd, text_slot=text_slot, close_fn=close_fn)
    if mnt_id is None or (expected_mnt_id is not None and mnt_id != expected_mnt_id):
        raise ScanOCRContainmentUnavailableError("Scratch mount ID mismatch", reason="mount_id_mismatch")
    try:
        mounts = _parse_mountinfo(mountinfo_path, proc_fd=proc_fd, text_slot=text_slot, close_fn=close_fn)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Unable to read mountinfo", reason="mountinfo_unreadable") from exc
    matched = [entry for entry in mounts if entry[0] == mnt_id]
    if not matched:
        raise ScanOCRContainmentUnavailableError("Scratch mount ID not found", reason="mount_not_found")
    _, maj_min, mount_root, mount_point, m_opts, fstype, s_opts = matched[-1]
    if fstype != "tmpfs" or maj_min != f"{os.major(root_st.st_dev)}:{os.minor(root_st.st_dev)}":
        raise ScanOCRContainmentUnavailableError("Scratch root is not on tmpfs", reason="not_tmpfs")
    opts = {o.strip() for o in (m_opts + "," + s_opts).split(",") if o.strip()}
    if "ro" in opts or "rw" not in opts:
        raise ScanOCRContainmentUnavailableError("Scratch tmpfs is not writable", reason="tmpfs_not_rw")
    try:
        vfs = os.fstatvfs(root_fd)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Unable to stat scratch capacity", reason="statvfs_failed") from exc
    if expected_root_path is not None:
        if (
            mount_root != "/" or mount_point != _mountinfo_escape(expected_root_path)
            or any(entry[0] != mnt_id and entry[1] == maj_min for entry in mounts)
        ):
            raise ScanOCRContainmentUnavailableError("Scratch root must be a dedicated mount", reason="not_dedicated")
        if (
            not 0 < vfs.f_blocks * vfs.f_frsize <= SCAN_INSTANCE_MAX_BYTES
            or not 0 < vfs.f_files <= SCAN_INSTANCE_MAX_INODES
        ):
            raise ScanOCRContainmentUnavailableError("Scratch mount is not hard capped", reason="mount_capacity_unbounded")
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
    require_dedicated: bool = False,
    proc_fd: int | None = None,
    slots: QualificationFdSlots | None = None,
    close_fn: Callable[[int], None] = os.close,
    fault_hook: Callable[[str], None] | None = None,
) -> tuple[int, int, int, int]:
    """Open absolute OCR_FIRST_CLASS_TMP_ROOT component-by-component into alternating FD slots."""
    if not isinstance(root_path, str) or not root_path.startswith("/") or "\x00" in root_path:
        raise ScanOCRContainmentUnavailableError("Scratch root must be absolute", reason="invalid_tmp_root")
    parts = [p for p in root_path.split("/") if p]
    if not parts or any(p in (".", "..") for p in parts):
        raise ScanOCRContainmentUnavailableError("Invalid scratch root components", reason="invalid_tmp_root")

    local_slots = slots is None
    use_slots = QualificationFdSlots.create() if slots is None else slots
    use_slots.trav_a.reset_for_reuse()
    use_slots.trav_b.reset_for_reuse()
    use_slots.root_fd.reset_for_reuse()

    uid = os.geteuid()
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
    cur_slot = use_slots.trav_a
    nxt_slot = use_slots.trav_b
    try:
        if fault_hook is not None:
            fault_hook("startup_before_root_open")
        open_fd_into_slot(cur_slot, "/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        if fault_hook is not None:
            fault_hook("startup_after_root_open")
        st = os.fstat(cur_slot.fd)
        if not stat.S_ISDIR(st.st_mode):
            raise ScanOCRContainmentUnavailableError("Scratch component is not a directory", reason="invalid_tmp_root")
        if st.st_uid not in (0, uid) or (st.st_mode & 0o022) != 0:
            raise ScanOCRContainmentUnavailableError("Untrusted scratch ancestor", reason="untrusted_ancestor")

        for idx, comp in enumerate(parts):
            open_fd_into_slot(nxt_slot, comp, flags, dir_fd=cur_slot.fd)
            ok_close, close_err = retire_fd_slot(cur_slot, close_fn=close_fn)
            if not ok_close:
                raise ScanOCRContainmentUnavailableError("Traversal FD close failed", reason=close_err)
            cur_slot, nxt_slot = nxt_slot, cur_slot
            st = os.fstat(cur_slot.fd)
            is_last = idx == len(parts) - 1
            if not stat.S_ISDIR(st.st_mode):
                raise ScanOCRContainmentUnavailableError("Scratch component is not a directory", reason="invalid_tmp_root")
            if is_last:
                if st.st_uid != uid or stat.S_IMODE(st.st_mode) != 0o700:
                    raise ScanOCRContainmentUnavailableError("Scratch root must be service-owned 0700", reason="invalid_root_mode")
            elif st.st_uid not in (0, uid) or (st.st_mode & 0o022) != 0:
                raise ScanOCRContainmentUnavailableError("Untrusted scratch ancestor", reason="untrusted_ancestor")

        mnt_id = _verify_tmpfs_mount_and_capacity(
            cur_slot.fd,
            st,
            expected_mnt_id=None,
            mountinfo_path=mountinfo_path,
            min_free_bytes=min_free_bytes,
            min_free_inodes=min_free_inodes,
            expected_root_path="/" + "/".join(parts) if require_dedicated else None,
            proc_fd=proc_fd,
            text_slot=use_slots.text_fd,
            close_fn=close_fn,
        )
        cur_slot.transfer_to(use_slots.root_fd)
        fd_out = use_slots.root_fd.fd
        if local_slots:
            use_slots.root_fd.fd = -1  # ownership returned to standalone caller
        return fd_out, int(st.st_dev), int(st.st_ino), mnt_id
    except ScanOCRContainmentUnavailableError:
        if local_slots:
            retire_fd_slot(use_slots.trav_a, close_fn=close_fn)
            retire_fd_slot(use_slots.trav_b, close_fn=close_fn)
            retire_fd_slot(use_slots.root_fd, close_fn=close_fn)
        raise
    except OSError as exc:
        if local_slots:
            retire_fd_slot(use_slots.trav_a, close_fn=close_fn)
            retire_fd_slot(use_slots.trav_b, close_fn=close_fn)
            retire_fd_slot(use_slots.root_fd, close_fn=close_fn)
        raise ScanOCRContainmentUnavailableError("Unable to open scratch root", reason="tmp_root_open_failed") from exc
    except BaseException:
        if local_slots:
            retire_fd_slot(use_slots.trav_a, close_fn=close_fn)
            retire_fd_slot(use_slots.trav_b, close_fn=close_fn)
            retire_fd_slot(use_slots.root_fd, close_fn=close_fn)
        raise


def revalidate_pinned_root(
    root_fd: int,
    expected_dev: int,
    expected_ino: int,
    expected_mnt_id: int,
    required_bytes: int,
    required_inodes: int,
    *,
    mountinfo_path: str = "/proc/self/mountinfo",
    proc_fd: int | None = None,
    text_slot: FdSlot | None = None,
    close_fn: Callable[[int], None] = os.close,
) -> None:
    try:
        st = os.fstat(root_fd)
    except OSError as exc:
        raise ScanOCRContainmentUnavailableError("Pinned scratch root unreadable", reason="pinned_root_lost") from exc
    if (
        not stat.S_ISDIR(st.st_mode)
        or st.st_uid != os.geteuid()
        or stat.S_IMODE(st.st_mode) != 0o700
        or st.st_dev != expected_dev
        or st.st_ino != expected_ino
    ):
        raise ScanOCRContainmentUnavailableError("Pinned scratch root identity changed", reason="pinned_root_changed")
    _verify_tmpfs_mount_and_capacity(
        root_fd,
        st,
        expected_mnt_id=expected_mnt_id,
        mountinfo_path=mountinfo_path,
        min_free_bytes=required_bytes,
        min_free_inodes=required_inodes,
        proc_fd=proc_fd,
        text_slot=text_slot,
        close_fn=close_fn,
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
    *,
    environ: Mapping[str, str] | None = None,
    mountinfo_path: str = "/proc/self/mountinfo",
    swaps_path: str = "/proc/swaps",
    core_pattern_path: str = "/proc/sys/kernel/core_pattern",
    apply_controls: bool = True,
    slots: QualificationFdSlots | None = None,
    close_fn: Callable[[int], None] = os.close,
    sigaction_check: Callable[[], tuple[bool, str | None]] | None = None,
    fault_hook: Callable[[str], None] | None = None,
) -> HostPreflightResult:
    env = os.environ if environ is None else environ
    ok, reason = check_linux_primitives()
    if not ok:
        return HostPreflightResult(ok=False, reason=reason)
    sig_fn = check_sigchld_disposition if sigaction_check is None else sigaction_check
    if fault_hook is not None:
        fault_hook("startup_before_sigaction_check")
    ok_sig, sig_reason = sig_fn()
    if not ok_sig:
        return HostPreflightResult(ok=False, reason=sig_reason or "sigchld_unqualified")

    local_slots = slots is None
    use_slots = QualificationFdSlots.create() if slots is None else slots
    try:
        proc_fd, proc_dev, proc_mnt_id = open_verified_procfs(
            mountinfo_path, slots=use_slots, close_fn=close_fn, fault_hook=fault_hook,
        )
    except ScanOCRContainmentUnavailableError as exc:
        if local_slots:
            use_slots.close_transients(close_fn=close_fn)
            retire_fd_slot(use_slots.proc_fd, close_fn=close_fn)
        return HostPreflightResult(ok=False, reason=exc.reason or "procfs_unverified")

    active_swap: bool | None = None
    ext_core: bool | None = None
    try:
        require_dedicated = OCR_ORIGIN_ENV in env
        if require_dedicated and configured_scan_origin(env) is None:
            raise ScanOCRContainmentUnavailableError(reason="invalid_origin")
        ok, active_swap, reason = check_swap_policy(swaps_path, env, text_slot=use_slots.text_fd, close_fn=close_fn)
        if not ok:
            if local_slots:
                retire_fd_slot(use_slots.proc_fd, close_fn=close_fn)
            return HostPreflightResult(ok=False, reason=reason, active_swap=active_swap)
        ok, ext_core, reason = check_coredump_policy(
            core_pattern_path, env, apply_controls=apply_controls, text_slot=use_slots.text_fd, close_fn=close_fn,
        )
        if not ok:
            if local_slots:
                retire_fd_slot(use_slots.proc_fd, close_fn=close_fn)
            return HostPreflightResult(ok=False, reason=reason, active_swap=active_swap, core_pattern_external=ext_core)
        pdfium_py = _validate_pinned_executable(
            env.get(OCR_PDFIUM_PYTHON_ENV) or sys.executable, required=True, reason="invalid_pdfium_command",
        )
        tess_raw = env.get(OCR_TESSERACT_BIN_ENV)
        tess_bin = _validate_pinned_executable(
            tess_raw if tess_raw is not None else shutil.which("tesseract"),
            required=tess_raw is not None,
            reason="invalid_tesseract_command",
        )
        tessdata = _validate_pinned_directory(env.get(OCR_TESSDATA_PREFIX_ENV), reason="invalid_tessdata_prefix")
        root_fd, root_dev, root_ino, root_mnt_id = open_verified_tmp_root(
            env.get(OCR_TMP_ROOT_ENV, ""),
            mountinfo_path=mountinfo_path,
            require_dedicated=require_dedicated,
            proc_fd=proc_fd,
            slots=use_slots,
            close_fn=close_fn,
            fault_hook=fault_hook,
        )
    except ScanOCRContainmentUnavailableError as exc:
        if local_slots:
            use_slots.close_transients(close_fn=close_fn)
            retire_fd_slot(use_slots.root_fd, close_fn=close_fn)
            retire_fd_slot(use_slots.proc_fd, close_fn=close_fn)
        return HostPreflightResult(
            ok=False,
            reason=exc.reason or "host_preflight_failed",
            active_swap=active_swap,
            core_pattern_external=ext_core,
        )
    except BaseException:
        if local_slots:
            use_slots.close_transients(close_fn=close_fn)
            retire_fd_slot(use_slots.root_fd, close_fn=close_fn)
            retire_fd_slot(use_slots.proc_fd, close_fn=close_fn)
        raise

    if local_slots:
        use_slots.root_fd.fd = -1
        use_slots.proc_fd.fd = -1
    return HostPreflightResult(
        True, None, active_swap, ext_core, root_fd, root_dev, root_ino, root_mnt_id,
        pdfium_py, tess_bin, tessdata, proc_fd, proc_dev, proc_mnt_id,
    )


# ── Strict single-pass JSON parser & total artifact validators (Section I) ──


_OCR_PAGE_KEYS = frozenset({"page", "width", "height", "rotation", "source", "text", "lines", "warnings"})
_OCR_LINE_KEYS = frozenset({"text", "bbox", "words"})
_OCR_WORD_KEYS = frozenset({"text", "bbox", "conf", "source", "critical", "verified", "readings"})
_OCR_READING_KEYS = frozenset({"text", "conf", "config"})
_VALID_SOURCES = frozenset({"OCR", "PDF_TEXT"})
_VALID_CRITICAL = frozenset({"money", "number", "date", "percent", "negation"})
_VALID_ROTATIONS = frozenset({0, 90, 180, 270})
_STATUS_OK_KEYS = frozenset({"ok", "peak_rss_bytes", "error_code"})
_STATUS_ERR_KEYS = frozenset({"ok", "error_code", "detail"})
_PROBE_STATUS_KEYS = frozenset({"ok", "child_pid"})


def _is_finite_number(val: Any) -> bool:
    """Total finite-number check rejecting bool and arbitrary-size Python int overflow."""
    if type(val) is float:
        return math.isfinite(val)
    if type(val) is int:
        try:
            return math.isfinite(float(val))
        except OverflowError:
            return False
    return False


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"Non-finite JSON constant: {token}")


def _parse_strict_json_int(token: str) -> int:
    if len(token) > MAX_JSON_INT_TOKEN_CHARS:
        raise ValueError("JSON integer token exceeds maximum length")
    val = int(token)
    if val < _MIN_I64 or val > _MAX_I64:
        raise ValueError("JSON integer out of 64-bit signed range")
    return val


def _parse_strict_json_float(token: str) -> float:
    if len(token) > MAX_JSON_FLOAT_TOKEN_CHARS:
        raise ValueError("JSON float token exceeds maximum length")
    val = float(token)
    if not math.isfinite(val):
        raise ValueError("JSON float is non-finite or overflowed")
    return val


def _strict_object_pairs_hook(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, val in pairs:
        if type(key) is not str:
            raise ValueError("JSON object key must be a string")
        key.encode("utf-8", errors="strict")
        if key in out:
            raise ValueError(f"Duplicate JSON object key: {key!r}")
        out[key] = val
    return out


def _check_json_preparse_depth(text: str, max_depth: int = MAX_JSON_DEPTH) -> None:
    depth = 0
    in_str = False
    escaped = False
    for ch in text:
        if in_str:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_str = False
        else:
            if ch == '"':
                in_str = True
            elif ch == "{" or ch == "[":
                depth += 1
                if depth > max_depth:
                    raise ValueError("JSON nesting depth exceeds limit")
            elif ch == "}" or ch == "]":
                depth -= 1
                if depth < 0:
                    raise ValueError("Unbalanced JSON nesting")


def _validate_no_lone_surrogates(root: Any) -> None:
    stack: list[Any] = [root]
    while stack:
        node = stack.pop()
        t = type(node)
        if t is str:
            node.encode("utf-8", errors="strict")
        elif t is list:
            stack.extend(node)
        elif t is dict:
            for k, v in node.items():
                if type(k) is str:
                    k.encode("utf-8", errors="strict")
                stack.append(v)


def parse_strict_json_bytes(raw: bytes, *, max_depth: int = MAX_JSON_DEPTH) -> Any:
    """Decode strict UTF-8 and parse JSON once with duplicate, token-length, depth, and surrogate guards."""
    text = raw.decode("utf-8", errors="strict")
    _check_json_preparse_depth(text, max_depth=max_depth)
    try:
        parsed = json.loads(
            text,
            object_pairs_hook=_strict_object_pairs_hook,
            parse_constant=_reject_json_constant,
            parse_int=_parse_strict_json_int,
            parse_float=_parse_strict_json_float,
        )
    except RecursionError as exc:
        raise ValueError("JSON recursion depth exceeded") from exc
    _validate_no_lone_surrogates(parsed)
    return parsed


def validate_status_payload(data: Any, *, exit_code: int) -> dict[str, Any]:
    """Validate status.json schema strictly against the trusted process exit code."""
    if type(data) is not dict:
        raise ValueError("Status payload must be a JSON object")
    keys = set(data.keys())
    if exit_code == 0:
        if not keys <= _STATUS_OK_KEYS:
            raise ValueError("Unexpected keys in exit-0 status payload")
        if data.get("ok") is not True:
            raise ValueError("Exit-0 status payload requires ok=true")
        err_code = data.get("error_code")
        if err_code is not None and err_code != "":
            raise ValueError("Exit-0 status payload must not carry an error_code")
        if "peak_rss_bytes" in data:
            peak = data["peak_rss_bytes"]
            if type(peak) is not int or peak <= 0:
                raise ValueError("Invalid peak_rss_bytes in status payload")
        return data
    if exit_code == 10:
        if not keys <= _STATUS_ERR_KEYS:
            raise ValueError("Unexpected keys in error status payload")
        if data.get("ok") is not False:
            raise ValueError("Error status payload requires ok=false")
        code = data.get("error_code")
        if type(code) is not str or not code or len(code) > 64:
            raise ValueError("Error status payload requires bounded string error_code")
        if "detail" in data:
            detail = data["detail"]
            if type(detail) is not str:
                raise ValueError("Error status detail must be a string")
        return data
    raise ValueError(f"Status validation not applicable to exit code {exit_code}")


def validate_probe_status_payload(data: Any, *, leader_pid: int) -> int:
    """Validate dedicated live startup-probe witness status schema and return exact child PID."""
    if type(data) is not dict or set(data.keys()) != _PROBE_STATUS_KEYS:
        raise ValueError("Malformed startup probe status schema")
    if data["ok"] is not True:
        raise ValueError("Startup probe status ok must be true")
    cpid = data["child_pid"]
    if type(cpid) is not int or cpid <= 0 or cpid > 0x7FFFFFFF or cpid == leader_pid:
        raise ValueError("Startup probe child_pid invalid")
    return cpid


def _validate_bbox(bbox: Any, width: float, height: float) -> None:
    if type(bbox) is not list or len(bbox) != 4 or not all(_is_finite_number(v) for v in bbox):
        raise ValueError("Invalid OCR bbox geometry")
    x0, top, x1, bottom = float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3])
    if x0 < 0.0 or top < 0.0 or x0 > x1 or top > bottom or x1 > width + 0.01 or bottom > height + 0.01:
        raise ValueError("OCR bbox outside page geometry or inverted")


def validate_ocr_page_payload(
    data: Any, *, expected_page: int | None = None, require_ocr_source: bool = False,
) -> dict[str, Any]:
    if type(data) is not dict or set(data.keys()) != _OCR_PAGE_KEYS:
        raise ValueError("Malformed OCR page payload keys")
    page = data["page"]
    if type(page) is not int or not 1 <= page <= config.MAX_PDF_PAGES:
        raise ValueError("Invalid OCR page number")
    if expected_page is not None and page != expected_page:
        raise ValueError("OCR page does not match selected page")
    width, height = data["width"], data["height"]
    if not _is_finite_number(width) or not _is_finite_number(height):
        raise ValueError("Invalid OCR page dimensions")
    width_f, height_f = float(width), float(height)
    if not (0.0 < width_f <= MAX_OCR_GEOMETRY_EXTENT and 0.0 < height_f <= MAX_OCR_GEOMETRY_EXTENT):
        raise ValueError("OCR page dimensions out of bounds")
    rotation = data["rotation"]
    if type(rotation) is not int or rotation not in _VALID_ROTATIONS:
        raise ValueError("Invalid OCR page rotation")
    source = data["source"]
    if type(source) is not str or (source != "OCR" if require_ocr_source else source not in _VALID_SOURCES):
        raise ValueError("Invalid OCR page source")
    text = data["text"]
    if type(text) is not str or len(text) > 20_000:
        raise ValueError("Invalid OCR page text")
    warnings = data["warnings"]
    if type(warnings) is not list or len(warnings) > 256 or not all(type(w) is str for w in warnings):
        raise ValueError("Invalid OCR page warnings")
    lines = data["lines"]
    if type(lines) is not list or len(lines) > 1024:
        raise ValueError("Invalid OCR page lines")
    word_count = 0
    for ln in lines:
        if type(ln) is not dict or set(ln.keys()) != _OCR_LINE_KEYS:
            raise ValueError("Malformed OCR line")
        if type(ln["text"]) is not str or len(ln["text"]) > 20_000:
            raise ValueError("Invalid OCR line text")
        _validate_bbox(ln["bbox"], width_f, height_f)
        words = ln["words"]
        if type(words) is not list:
            raise ValueError("Invalid OCR line words")
        for w in words:
            word_count += 1
            if word_count > 4096:
                raise ValueError("OCR word limit exceeded")
            if type(w) is not dict or set(w.keys()) != _OCR_WORD_KEYS:
                raise ValueError("Malformed OCR word")
            if type(w["text"]) is not str:
                raise ValueError("Invalid OCR word text")
            _validate_bbox(w["bbox"], width_f, height_f)
            wsrc = w["source"]
            if type(wsrc) is not str or wsrc not in _VALID_SOURCES:
                raise ValueError("Invalid OCR word source")
            conf = w["conf"]
            if wsrc == "OCR":
                if not _is_finite_number(conf) or not 0.0 <= float(conf) <= 100.0:
                    raise ValueError("Invalid OCR word confidence")
            elif conf is not None and (not _is_finite_number(conf) or not 0.0 <= float(conf) <= 100.0):
                raise ValueError("Invalid PDF_TEXT word confidence")
            crit = w["critical"]
            if crit is not None and (type(crit) is not str or crit not in _VALID_CRITICAL):
                raise ValueError("Invalid OCR critical kind")
            if w["verified"] is not False:
                raise ValueError("Invalid OCR verified flag")
            readings = w["readings"]
            if type(readings) is not list or len(readings) > 3:
                raise ValueError("Invalid OCR word readings")
            for r in readings:
                if type(r) is not dict or set(r.keys()) != _OCR_READING_KEYS:
                    raise ValueError("Malformed OCR reading")
                if type(r["text"]) is not str or len(r["text"]) > 64:
                    raise ValueError("Invalid OCR reading text")
                rconf = r["conf"]
                if rconf is not None and (not _is_finite_number(rconf) or not 0.0 <= float(rconf) <= 100.0):
                    raise ValueError("Invalid OCR reading confidence")
                if type(r["config"]) is not str:
                    raise ValueError("Invalid OCR reading config")
    return data


def validate_scan_result_payload(kind: str, request_payload: Mapping[str, Any], decoded: Any) -> Any:
    """Validate kind-specific decoded result strictly before accepting a candidate."""
    if kind == "intake_count":
        if type(decoded) is not dict or set(decoded.keys()) != {"page_count"}:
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
        if type(decoded) is not bytes or not decoded.startswith(b"\x89PNG\r\n\x1a\n") or len(decoded) < 33:
            raise ValueError("Malformed page_preview PNG payload")
        if decoded[12:16] != b"IHDR":
            raise ValueError("Malformed page_preview PNG IHDR chunk")
        return decoded
    if kind in ("pack_probe", "structured_compare"):
        if type(decoded) is not dict:
            raise ValueError(f"Malformed {kind} JSON object payload")
        return decoded
    raise ValueError(f"Result payload not allowed for job kind {kind!r}")


# First-class request/storage limits. The legacy constants remain authoritative for PDFs.
SCAN_JSON_MAX_BYTES = 256 * 1024
SCAN_UPLOAD_MAX_BYTES = config.MAX_UPLOAD_FILE_BYTES + SCAN_JSON_MAX_BYTES
SCAN_BODY_TIMEOUT_SECONDS = 30
SCAN_STREAM_CHUNK_BYTES = 64 * 1024
SCAN_SESSION_MAX_BYTES = 72 * 1024 * 1024
SCAN_MAX_SESSIONS = 8


class ScanOCRSessionQuotaError(ScanOCRError):
    status_code, error_code = 429, "OCR_SESSION_QUOTA"


def is_scan_loopback_authority(value: str) -> bool:
    """Accept explicit loopback names/literals and an optional decimal port."""
    import re

    match = re.fullmatch(
        r"(localhost|127\.0\.0\.1|\[::1\])(?::([1-9][0-9]{0,4}))?", value, flags=re.ASCII | re.IGNORECASE,
    )
    return match is not None and (match[2] is None or 1 <= int(match[2]) <= 65535)


def configured_scan_origin(environ: Mapping[str, str] | None = None) -> str | None:
    value = (os.environ if environ is None else environ).get(OCR_ORIGIN_ENV, "")
    scheme, _, authority = value.partition("://")
    if scheme in ("http", "https") and authority == authority.lower() and is_scan_loopback_authority(authority):
        return value
    return None
