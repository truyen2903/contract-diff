"""Deterministic unit and real Linux process containment tests for P2a Local Experimental scan OCR.

Covers P2-DESIGN-codex-v3.md §§1-6, P2A-REVIEW5-codex.md Races 1-3, RC-1..RC-8, and F2-M1/F2-M2/F2-N1..F2-N4.
Zero sleep-based timing; uses fake clocks, scripted OS faults, FIFOs/barriers, bounded watchdogs,
and test-only native wrapper executables at the production pinned-command launch seam.
"""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
import errno
try:
    import fcntl
except ImportError:  # pragma: no cover - Windows collection guard
    fcntl = None  # type: ignore[assignment]
import hashlib
import json
import os
from pathlib import Path
import queue
import select
import shutil
import signal
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace

import numpy as np
from PIL import Image, ImageDraw, ImageFont
import pytest

from app.core import config, worker
from app.core.scan_ocr_config import (
    SCAN_INSTANCE_MAX_BYTES,
    SCAN_INSTANCE_MAX_INODES,
    SCAN_JOB_ENVELOPES,
    check_coredump_policy,
    check_swap_policy,
    open_verified_tmp_root,
    verify_local_host_contract,
    verify_procfs_mount,
)
from app.core.scan_ocr_jobs import (
    ForcedPageRecognizeDescriptor,
    IntakeCountDescriptor,
    StructuredCompareDescriptor,
    count_scan_ocr_fixture,
    recognize_scan_ocr_fixture,
    run_scan_job,
    stage_scan_ocr_fixture,
)
from app.core.scan_ocr_worker import (
    EXIT_ARTIFACT_TOO_LARGE,
    EXIT_F09_SETUP_FAULT,
    EXIT_F09_TELEMETRY_FAULT,
    EXIT_F13_NATIVE_REAP_FAULT,
    EXIT_JOB_ERROR,
    EXIT_MEMORY_LIMIT,
    EXIT_OK,
    EXIT_STORAGE_QUOTA,
    STOP_VERIFY_TIMEOUT_SECONDS,
    GroupCensus,
    OsOps,
    ScanCancelToken,
    ScanContainmentManager,
    ScanOCRArtifactTooLargeError,
    ScanOCRCancelledError,
    ScanOCRContainmentUnavailableError,
    ScanOCRDisabledError,
    ScanOCRStorageQuotaError,
    census_process_group,
    parse_proc_stat,
)
from app.extractors.ocr import sandbox
from app.extractors.pdf_extractor import InvalidPDFError, PDFPageLimitError
from test_ocr_api import _build_pdf_ex
import worker_jobs


REPO_ROOT = Path(__file__).resolve().parent.parent
WORKER_PY_P1_SHA256 = "a85f36f2e28e452a37c0256c1efb3358d9b0e0830a5ec6e83f39d06846fa858a"
PDFIUM_WRAPPER = REPO_ROOT / "tests" / "scan_ocr_wrapper_pdfium.py"
TESSERACT_WRAPPER = REPO_ROOT / "tests" / "scan_ocr_wrapper_tesseract.py"
_IS_LINUX = sys.platform.startswith("linux")

_BRIDGE_POOL = ThreadPoolExecutor(max_workers=16, thread_name_prefix="pytest-facade-bridge")


def submit_off_main(fn, *args, **kwargs) -> Future:
    """Submit a synchronous facade callable on an independent non-main worker thread."""
    return _BRIDGE_POOL.submit(fn, *args, **kwargs)


def off_main(fn, *args, _bridge_timeout_s: float = 30.0, **kwargs):
    """Run a synchronous facade callable off the main thread with finite observation timeout."""
    if threading.current_thread() is not threading.main_thread():
        return fn(*args, **kwargs)
    return _BRIDGE_POOL.submit(fn, *args, **kwargs).result(timeout=_bridge_timeout_s)


class _BridgedManager:
    """Test-only non-main proxy around a real ScanContainmentManager (never bypasses guards)."""

    def __init__(self, raw: ScanContainmentManager) -> None:
        self._raw = raw

    @property
    def raw(self) -> ScanContainmentManager:
        return self._raw

    def startup(self, *args, **kwargs):
        return off_main(self._raw.startup, *args, **kwargs)

    def _startup_for_test(self, *args, **kwargs):
        return off_main(self._raw._startup_for_test, *args, **kwargs)

    def shutdown(self, *args, **kwargs):
        return off_main(self._raw.shutdown, *args, **kwargs)

    def run_job(self, *args, **kwargs):
        return off_main(self._raw.run_job, *args, **kwargs)

    def _run_job_for_test(self, *args, **kwargs):
        return off_main(self._raw._run_job_for_test, *args, **kwargs)

    @property
    def is_open(self) -> bool:
        return off_main(lambda: self._raw.is_open)

    @property
    def is_latched(self) -> bool:
        return off_main(lambda: self._raw.is_latched)

    @property
    def shutdown_pending(self) -> bool:
        return off_main(lambda: self._raw.shutdown_pending)

    @property
    def reserved_bytes(self) -> int:
        return off_main(lambda: self._raw.reserved_bytes)

    @property
    def reserved_inodes(self) -> int:
        return off_main(lambda: self._raw.reserved_inodes)

    @property
    def quarantined_bytes(self) -> int:
        return off_main(lambda: self._raw.quarantined_bytes)

    @property
    def quarantined_inodes(self) -> int:
        return off_main(lambda: self._raw.quarantined_inodes)

    @property
    def quarantine_records(self):
        return off_main(lambda: self._raw.quarantine_records)

    @property
    def host_diagnostics(self):
        return off_main(lambda: self._raw.host_diagnostics)

    @property
    def latch_reason(self):
        return off_main(lambda: self._raw.latch_reason)

    @property
    def state(self):
        return off_main(lambda: self._raw.state)


def _new_mgr(*args, **kwargs) -> _BridgedManager:
    return _BridgedManager(ScanContainmentManager(*args, **kwargs))


def _make_disagreement_pdf() -> bytes:
    bitmap = Image.new("L", (1080, 400), 255)
    draw = ImageDraw.Draw(bitmap)
    font = ImageFont.load_default(size=68)
    draw.text((50, 90), "RASTER AMOUNT 2471", font=font, fill=0)
    draw.text((50, 195), "PAYMENT DUE TODAY", font=font, fill=0)
    return _build_pdf_ex([
        {"text": [(30, 140, 16, "FIRST PAGE 1138")]},
        {
            "mediabox": (0, 0, 540, 200),
            "image": np.asarray(bitmap),
            "invisible": True,
            "text": [(25, 128, 34, "HIDDEN AMOUNT 9999")],
        },
    ])


def _get_user_tmpfs_base() -> Path:
    xdg = os.environ.get("XDG_RUNTIME_DIR")
    if xdg and os.path.isdir(xdg):
        return Path(xdg)
    pytest.skip("XDG_RUNTIME_DIR user tmpfs is required for live Linux Local containment tests")


def _make_private_tmpfs_root(prefix: str = "cdiff-p2a-") -> Path:
    base = _get_user_tmpfs_base()
    root = Path(tempfile.mkdtemp(prefix=prefix, dir=base))
    os.chmod(root, 0o700)
    return root


def _cleanup_tree(path: Path) -> None:
    if not path.exists():
        return
    for root, dirs, files in os.walk(path, topdown=False):
        try:
            os.chmod(root, 0o700)
        except OSError:
            pass
        for name in files:
            p = os.path.join(root, name)
            try:
                os.unlink(p)
            except OSError:
                pass
        for name in dirs:
            p = os.path.join(root, name)
            try:
                os.chmod(p, 0o700)
                os.rmdir(p)
            except OSError:
                pass
    try:
        os.rmdir(path)
    except OSError:
        pass


def _make_env(tmp_root: Path, **extra: str) -> dict[str, str]:
    env = {
        "OCR_FIRST_CLASS_ENABLED": "1",
        "OCR_FIRST_CLASS_TMP_ROOT": str(tmp_root),
        "OCR_FIRST_CLASS_SWAP_ATTESTED": "1",
        "OCR_FIRST_CLASS_COREDUMP_ATTESTED": "1",
    }
    env.update(extra)
    return env


def _assert_all_shared_slots_free() -> None:
    with pytest.raises(ValueError):
        worker.worker_slots.release()


def _wait_for_condition(pred, timeout_s: float = 5.0) -> bool:
    deadline = time.monotonic() + timeout_s
    ev = threading.Event()
    while time.monotonic() < deadline:
        if pred():
            return True
        ev.wait(0.005)
    return bool(pred())


def _open_fifo_bounded(path: Path, flags: int, timeout_s: float = 10.0) -> int:
    """Open a FIFO with O_NONBLOCK and a bounded deadline so a failing harness never strands."""
    deadline = time.monotonic() + timeout_s
    nonblock_flag = getattr(os, "O_NONBLOCK", 0)
    cloexec_flag = getattr(os, "O_CLOEXEC", 0)
    is_write = bool(flags & os.O_WRONLY)
    while True:
        try:
            return os.open(path, flags | nonblock_flag | cloexec_flag)
        except OSError as exc:
            if is_write and exc.errno == errno.ENXIO and time.monotonic() < deadline:
                select.poll().poll(5)
                continue
            raise TimeoutError(f"Bounded FIFO open timed out for {path}: {exc}") from exc


def _read_exact_fd(fd: int, n: int, deadline: float) -> bytes:
    buf = bytearray()
    poller = select.poll()
    poller.register(fd, select.POLLIN)
    while len(buf) < n:
        rem = deadline - time.monotonic()
        if rem <= 0:
            raise TimeoutError("timed out reading FIFO")
        events = poller.poll(rem * 1000.0)
        if not events:
            raise TimeoutError("timed out reading FIFO")
        try:
            chunk = os.read(fd, n - len(buf))
        except BlockingIOError:
            continue
        if not chunk:
            raise EOFError("unexpected EOF on FIFO")
        buf.extend(chunk)
    return bytes(buf)


def _read_line_fd(fd: int, deadline: float) -> bytes:
    buf = bytearray()
    while True:
        b = _read_exact_fd(fd, 1, deadline)
        buf.extend(b)
        if b == b"\n":
            return bytes(buf)


def _open_fifo_reader_thread(fifo_path: Path, deadline_s: float = 10.0) -> tuple[threading.Event, dict]:
    done = threading.Event()
    result: dict = {}

    def _reader():
        fd = None
        try:
            dl = time.monotonic() + deadline_s
            fd = _open_fifo_bounded(fifo_path, os.O_RDONLY, timeout_s=deadline_s)
            pid_line = _read_line_fd(fd, dl).decode("ascii").strip()
            result["pid"] = int(pid_line)
            length = struct.unpack(">I", _read_exact_fd(fd, 4, dl))[0]
            result["payload"] = _read_exact_fd(fd, length, dl)
        except BaseException as exc:
            result["error"] = exc
        finally:
            if fd is not None:
                os.close(fd)
            done.set()

    t = threading.Thread(target=_reader, daemon=True)
    t.start()
    return done, result


def _write_exec_launcher(path: Path, wrapper_script: Path, cfg_path: Path) -> Path:
    content = (
        f"#!{sys.executable}\n"
        f"import os, sys\n"
        f"os.execv({sys.executable!r}, [{sys.executable!r}, {str(wrapper_script)!r}, {str(cfg_path)!r}, *sys.argv[1:]])\n"
    )
    path.write_text(content, encoding="utf-8")
    os.chmod(path, 0o700)
    return path


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start
        self._lock = threading.Lock()

    def monotonic(self) -> float:
        with self._lock:
            return self.now

    def advance(self, delta: float) -> float:
        with self._lock:
            self.now += delta
            return self.now


@pytest.fixture
def tmpfs_root():
    if not _IS_LINUX:
        pytest.skip("Linux required")
    root = _make_private_tmpfs_root()
    try:
        yield root
    finally:
        _cleanup_tree(root)


@pytest.fixture
def live_scan_api(tmpfs_root, monkeypatch):
    from app.core import scan_ocr_config as scan_config, scan_ocr_worker as sow
    from test_scan_ocr_storage import ORIGIN

    env = _make_env(tmpfs_root, OCR_FIRST_CLASS_ORIGIN=ORIGIN)
    for key, value in env.items():
        monkeypatch.setenv(key, value)

    manager = ScanContainmentManager(environ=env)
    monkeypatch.setattr(sow, "get_default_manager", lambda: manager)
    verify_mount = scan_config._verify_tmpfs_mount_and_capacity

    def verify_subdirectory(*args, **kwargs):
        # Keep the real tmpfs checks and allow this fixture's private subdirectory.
        if kwargs.get("expected_root_path") == str(tmpfs_root):
            kwargs["expected_root_path"] = None
        return verify_mount(*args, **kwargs)

    monkeypatch.setattr(scan_config, "_verify_tmpfs_mount_and_capacity", verify_subdirectory)
    return tmpfs_root, manager


@pytest.fixture(autouse=True)
def _restore_worker_slots_and_sandbox():
    from app.core import scan_ocr_worker

    saved_tempdir = tempfile.tempdir
    saved_env = {k: os.environ.get(k) for k in ("TMPDIR", "TEMP", "TMP")}
    sandbox.reset_scan_worker_runtime()
    yield
    sandbox.reset_scan_worker_runtime()
    tempfile.tempdir = saved_tempdir
    for k, v in saved_env.items():
        if v is None:
            os.environ.pop(k, None)
        else:
            os.environ[k] = v
    # Ensure tests never leave global worker_slots wedged for subsequent tests.
    fresh = threading.BoundedSemaphore(config.MAX_ACTIVE_WORKERS)
    worker.worker_slots = fresh
    scan_ocr_worker.worker_slots = fresh


# ── 1. Contracts, byte-identity, SEC15B pins, disabled & host preflight ──────


def test_worker_py_byte_identical_to_p1_and_constants_imported():
    from app.core import scan_ocr_worker

    digest = hashlib.sha256((REPO_ROOT / "app" / "core" / "worker.py").read_bytes()).hexdigest()
    assert digest == WORKER_PY_P1_SHA256

    assert scan_ocr_worker.worker_slots is worker.worker_slots
    assert scan_ocr_worker.COMPARISON_TIMEOUT_SECONDS == 30.0
    assert scan_ocr_worker.MAX_WORKER_MEMORY_BYTES == 768 * 1024 * 1024
    assert scan_ocr_worker.MAX_WORKER_AS_BYTES == 1536 * 1024 * 1024
    assert scan_ocr_worker.READY_HANDSHAKE_TIMEOUT_SECONDS == 5.0
    assert scan_ocr_worker.RSS_POLL_INTERVAL_SECONDS == 0.025
    assert scan_ocr_worker._read_posix_rss_bytes is worker._read_posix_rss_bytes
    assert scan_ocr_worker._read_posix_peak_rss_bytes is worker._read_posix_peak_rss_bytes

    page_env = SCAN_JOB_ENVELOPES["page_recognize_force"]
    assert page_env.result_cap_bytes == 1024 * 1024
    assert page_env.fsize_limit_bytes == 1024 * 1024
    assert page_env.scratch_reservation_bytes == 4 * 1024 * 1024

    intake_env = SCAN_JOB_ENVELOPES["intake_count"]
    assert intake_env.result_cap_bytes == 64 * 1024
    assert intake_env.fsize_limit_bytes == 64 * 1024
    assert intake_env.scratch_reservation_bytes <= 1024 * 1024

    compare_env = SCAN_JOB_ENVELOPES["structured_compare"]
    assert compare_env.result_cap_bytes == 8 * 1024 * 1024
    assert compare_env.fsize_limit_bytes == 8 * 1024 * 1024
    assert compare_env.scratch_reservation_bytes == 9 * 1024 * 1024
    # F2-N3: 60 MiB committed + 3 MiB session overhead + 9 MiB compare reservation == 72 MiB cap.
    assert (60 + 3) * 1024 * 1024 + compare_env.scratch_reservation_bytes == 72 * 1024 * 1024

    # Zero pickle in scan boundary modules.
    for rel in ("app/core/scan_ocr_worker.py", "app/core/scan_ocr_jobs.py", "app/core/scan_ocr_config.py"):
        src = (REPO_ROOT / rel).read_text(encoding="utf-8")
        assert "import pickle" not in src
        assert "pickle." not in src


def test_disabled_and_unsupported_platform_gates(monkeypatch, tmpfs_root):
    # Absent opt-in => 404 OCR_DISABLED before any scratch/worker activity.
    mgr_off = _new_mgr(environ={})
    with pytest.raises(ScanOCRDisabledError) as exc_off:
        mgr_off.startup()
    assert exc_off.value.status_code == 404
    assert exc_off.value.error_code == "OCR_DISABLED"
    assert list(tmpfs_root.iterdir()) == []

    # Opt-in on Windows => 503 OCR_CONTAINMENT_UNAVAILABLE.
    monkeypatch.setattr("app.core.scan_ocr_config.sys.platform", "win32")
    res_win = verify_local_host_contract(environ=_make_env(tmpfs_root), apply_controls=False)
    assert not res_win.ok
    assert res_win.reason == "unsupported_platform"

    mgr_win = _new_mgr(environ=_make_env(tmpfs_root))
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc_win:
        mgr_win.startup()
    assert exc_win.value.status_code == 503
    assert exc_win.value.error_code == "OCR_CONTAINMENT_UNAVAILABLE"


@pytest.mark.skipif(not _IS_LINUX, reason="Linux host contract tests")
def test_host_preflight_checks_all_fail_closed(tmp_path, tmpfs_root, monkeypatch):
    # 1. Swap policy checks.
    active_swaps = tmp_path / "swaps_active"
    active_swaps.write_text("Filename\tType\tSize\tUsed\tPriority\n/dev/secret-swap\tfile\t1024\t0\t-1\n")
    ok, active, reason = check_swap_policy(str(active_swaps), environ={})
    assert not ok and active is True and reason == "active_swap_unattested"
    assert "secret-swap" not in (reason or "")

    ok, active, reason = check_swap_policy(str(active_swaps), environ={"OCR_FIRST_CLASS_SWAP_ATTESTED": "1"})
    assert ok and active is True and reason is None

    no_swaps = tmp_path / "swaps_empty"
    no_swaps.write_text("Filename\tType\tSize\tUsed\tPriority\n")
    ok, active, reason = check_swap_policy(str(no_swaps), environ={})
    assert ok and active is False and reason is None

    ok, _, reason = check_swap_policy(str(tmp_path / "missing_swaps"), environ={})
    assert not ok and reason == "swap_policy_unreadable"

    # 2. Core pattern checks (including Linux 6.16+ '@' socket handler, pipe '|', empty/whitespace).
    for bad_pattern in ("|/usr/share/apport/apport", "@/run/systemd/coredump.socket", "", "   \n"):
        cp = tmp_path / "core_pattern"
        cp.write_text(bad_pattern)
        ok, is_ext, reason = check_coredump_policy(str(cp), environ={}, apply_controls=False)
        assert not ok and is_ext is True and reason == "coredump_external_handler_unattested"
        ok, is_ext, reason = check_coredump_policy(
            str(cp), environ={"OCR_FIRST_CLASS_COREDUMP_ATTESTED": "1"}, apply_controls=False,
        )
        assert ok and is_ext is True and reason is None

    plain_cp = tmp_path / "core_plain"
    plain_cp.write_text("core.%p\n")
    ok, is_ext, reason = check_coredump_policy(str(plain_cp), environ={}, apply_controls=True)
    assert ok and is_ext is False and reason is None

    ok, _, reason = check_coredump_policy(str(tmp_path / "missing_cp"), environ={}, apply_controls=False)
    assert not ok and reason == "core_pattern_unreadable"

    # 3. Procfs visibility mount checks (hidepid=1/2/noaccess/invisible rejected; matches real /proc mnt_id + dev).
    proc_st = os.stat("/proc")
    proc_maj_min = f"{os.major(proc_st.st_dev)}:{os.minor(proc_st.st_dev)}"
    proc_mnt_id = None
    _pfd = os.open("/proc", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for _ln in Path(f"/proc/self/fdinfo/{_pfd}").read_text(encoding="ascii").splitlines():
            if _ln.startswith("mnt_id:"):
                proc_mnt_id = int(_ln.split(":", 1)[1].strip())
    finally:
        os.close(_pfd)
    assert proc_mnt_id is not None

    for bad_opt in ("hidepid=1", "hidepid=2", "hidepid=noaccess", "hidepid=invisible"):
        mi = tmp_path / "mountinfo_bad"
        mi.write_text(f"{proc_mnt_id} 1 {proc_maj_min} / /proc rw,nosuid,nodev,noexec - proc proc rw,{bad_opt}\n")
        ok, reason = verify_procfs_mount(str(mi))
        assert not ok and reason == "procfs_visibility_restricted"

    mi_ok = tmp_path / "mountinfo_ok"
    mi_ok.write_text(f"{proc_mnt_id} 1 {proc_maj_min} / /proc rw,nosuid,nodev,noexec - proc proc rw\n")
    ok, reason = verify_procfs_mount(str(mi_ok))
    assert ok and reason is None

    # PID-namespace mismatch via /proc/self link check fails closed.
    with monkeypatch.context() as mp:
        mp.setattr("app.core.scan_ocr_config.os.readlink", lambda *a, **kw: "99999999")
        ok_ns, reason_ns = verify_procfs_mount(str(mi_ok))
        assert not ok_ns and reason_ns == "procfs_pid_namespace_mismatch"

    # 4. Tmp root path checks: relative, symlink, world-writable ancestor, wrong mode, non-tmpfs, low space.
    with pytest.raises(ScanOCRContainmentUnavailableError):
        open_verified_tmp_root("relative/path")

    sym = tmpfs_root / "link"
    target = tmpfs_root / "real"
    target.mkdir(mode=0o700)
    sym.symlink_to(target)
    with pytest.raises(ScanOCRContainmentUnavailableError):
        open_verified_tmp_root(str(sym))

    bad_mode = tmpfs_root / "mode755"
    bad_mode.mkdir(mode=0o755)
    os.chmod(bad_mode, 0o755)
    with pytest.raises(ScanOCRContainmentUnavailableError):
        open_verified_tmp_root(str(bad_mode))

    # World-writable ancestor (/tmp).
    tmp_child = Path(tempfile.mkdtemp(prefix="cdiff-ww-", dir="/tmp"))
    try:
        os.chmod(tmp_child, 0o700)
        with pytest.raises(ScanOCRContainmentUnavailableError):
            open_verified_tmp_root(str(tmp_child))
    finally:
        _cleanup_tree(tmp_child)

    # Non-tmpfs (ext4 workspace/pytest tmp_path if on ext4 — verify with fake non-tmpfs mountinfo).
    non_tmpfs_mi = tmp_path / "mountinfo_ext4"
    non_tmpfs_mi.write_text("1 0 0:90 / /run/user/1000 rw - ext4 /dev/sda1 rw\n")
    with pytest.raises(ScanOCRContainmentUnavailableError):
        open_verified_tmp_root(str(tmpfs_root), mountinfo_path=str(non_tmpfs_mi))

    # Insufficient capacity via fstatvfs.
    monkeypatch.setattr(
        "app.core.scan_ocr_config.os.fstatvfs",
        lambda _fd: SimpleNamespace(f_bavail=1, f_frsize=4096, f_files=100, f_favail=100),
    )
    with pytest.raises(ScanOCRContainmentUnavailableError):
        open_verified_tmp_root(str(tmpfs_root))


@pytest.mark.skipif(not _IS_LINUX, reason="Linux lock and residue tests")
def test_real_root_lock_contention_and_startup_residue(tmpfs_root):
    # Competing real flock held by another process blocks startup.
    lock_path = tmpfs_root / ".scan_ocr_root.lock"
    fd = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_CLOEXEC, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        mgr = _new_mgr(environ=_make_env(tmpfs_root))
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc:
            mgr.startup()
        assert exc.value.reason == "root_lock_contention"
        assert mgr.is_latched or not mgr.is_open
        mgr.shutdown()
    finally:
        os.close(fd)

    # Unrecognized residue after acquiring lock refuses startup and preserves residue untouched.
    stale_dir = tmpfs_root / "job-stale00000000"
    stale_dir.mkdir(mode=0o700)
    marker = stale_dir / "manifest.json"
    marker.write_text("{}", encoding="utf-8")

    mgr2 = _new_mgr(environ=_make_env(tmpfs_root))
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc2:
        mgr2.startup()
    assert exc2.value.reason == "startup_residue"
    assert mgr2.is_latched
    assert stale_dir.exists() and marker.exists()
    mgr2.shutdown()


@pytest.mark.skipif(not _IS_LINUX, reason="Linux startup probe test")
def test_live_startup_probe_succeeds_and_fails_closed_on_probe_fault(tmpfs_root):
    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    try:
        mgr.startup()
        assert mgr.is_open
        assert mgr.reserved_bytes == 0
        assert mgr.reserved_inodes == 0
        assert sorted(p.name for p in tmpfs_root.iterdir()) == [".scan_ocr_root.lock"]
        _assert_all_shared_slots_free()
    finally:
        mgr.shutdown()

    # Probe fails closed if killpg/kill returns EPERM (even though kernel primitives exist).
    root2 = _make_private_tmpfs_root("cdiff-probe-eperm-")
    try:
        real_killpg = os.killpg
        real_kill = os.kill
        killed_pids: list[int] = []

        def fake_killpg(pgid: int, sig: int) -> None:
            killed_pids.append(pgid)
            raise PermissionError(errno.EPERM, "injected EPERM")

        def fake_kill(pid: int, sig: int) -> None:
            raise PermissionError(errno.EPERM, "injected EPERM")

        ops = OsOps(killpg=fake_killpg, kill=fake_kill)
        mgr_bad = _new_mgr(environ=_make_env(root2), ops=ops)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr_bad.startup()
            assert not mgr_bad.is_open
            assert mgr_bad.is_latched
        finally:
            # Clean up real probe children launched during the injected-EPERM test.
            for p in killed_pids:
                try:
                    real_killpg(p, signal.SIGKILL)
                except OSError:
                    pass
                try:
                    real_kill(p, signal.SIGKILL)
                except OSError:
                    pass
                try:
                    os.waitpid(p, 0)
                except OSError:
                    pass
            mgr_bad.shutdown()
    finally:
        _cleanup_tree(root2)

    # Probe fails closed if /proc census encounters EACCES (hidepid=1 denial).
    root3 = _make_private_tmpfs_root("cdiff-probe-eacces-")
    try:
        def fake_read_proc_stat(pid: int) -> str:
            if pid == 1:
                raise PermissionError(errno.EACCES, "hidepid=1 denied")
            with open(f"/proc/{pid}/stat", "r", encoding="ascii") as fh:
                return fh.read()

        ops_hide = OsOps(read_proc_stat=fake_read_proc_stat)
        mgr_hide = _new_mgr(environ=_make_env(root3), ops=ops_hide)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr_hide.startup()
            assert not mgr_hide.is_open
        finally:
            mgr_hide.shutdown()
    finally:
        _cleanup_tree(root3)


# ── 2. Pre-READY stall, request-thread exit, helper death ────────────────────


@pytest.mark.skipif(not _IS_LINUX, reason="Linux process ownership tests")
def test_pre_ready_stall_cancelled_and_handshake_expiry(tmp_path, tmpfs_root):
    # Trusted test entry that signals barrier FIFO and stalls BEFORE reading READY FD 4.
    barrier_fifo = tmp_path / "pre_ready_barrier.fifo"
    hold_fifo = tmp_path / "pre_ready_hold.fifo"
    os.mkfifo(barrier_fifo, 0o600)
    os.mkfifo(hold_fifo, 0o600)

    stall_script = tmp_path / "stall_entry.py"
    stall_script.write_text(
        "import os, sys\n"
        f"fd = os.open({str(barrier_fifo)!r}, os.O_WRONLY)\n"
        "os.write(fd, f'{os.getpid()}\\n'.encode())\n"
        "os.close(fd)\n"
        f"h = os.open({str(hold_fifo)!r}, os.O_RDONLY)\n"
        "os.read(h, 1)\n",
        encoding="utf-8",
    )

    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    mgr.startup()
    try:
        # Subcase A: cancel while stalled before READY.
        cancel = ScanCancelToken()
        child_pid_box: list[int] = []

        def _trigger_cancel_on_barrier():
            fd = _open_fifo_bounded(barrier_fifo, os.O_RDONLY, timeout_s=5.0)
            try:
                pid_s = _read_line_fd(fd, time.monotonic() + 5.0).decode("ascii").strip()
                child_pid_box.append(int(pid_s))
                cancel.cancel()
            finally:
                os.close(fd)

        t = threading.Thread(target=_trigger_cancel_on_barrier, daemon=True)
        t.start()
        with pytest.raises(ScanOCRCancelledError):
            mgr._run_job_for_test("intake_count", {}, cancel_token=cancel, worker_entry=str(stall_script))
        t.join(timeout=5.0)
        assert child_pid_box
        # Dead & reaped (not even zombie in /proc), scratch gone, Open, slot reusable!
        assert not os.path.exists(f"/proc/{child_pid_box[0]}")
        assert mgr.is_open
        assert sorted(p.name for p in tmpfs_root.iterdir()) == [".scan_ocr_root.lock"]
        _assert_all_shared_slots_free()

        # Subcase B: handshake expiry with fake monotonic clock (zero sleep).
        clock = _FakeClock()
        hs_root = _make_private_tmpfs_root("cdiff-hs-")
        mgr_clk = _new_mgr(environ=_make_env(hs_root), ops=OsOps(monotonic=clock.monotonic))
        try:
            mgr_clk._startup_for_test(run_probe=False)

            def _advance_clock_on_barrier():
                fd = _open_fifo_bounded(barrier_fifo, os.O_RDONLY, timeout_s=5.0)
                try:
                    _read_line_fd(fd, time.monotonic() + 5.0)
                    clock.advance(worker.READY_HANDSHAKE_TIMEOUT_SECONDS + 0.1)
                finally:
                    os.close(fd)

            t2 = threading.Thread(target=_advance_clock_on_barrier, daemon=True)
            t2.start()
            with pytest.raises(worker.WorkerTimeoutError):
                mgr_clk._run_job_for_test("intake_count", {}, worker_entry=str(stall_script))
            t2.join(timeout=5.0)
            assert mgr_clk.is_open
            assert sorted(p.name for p in hs_root.iterdir()) == [".scan_ocr_root.lock"]
            _assert_all_shared_slots_free()
        finally:
            mgr_clk.shutdown()
            _cleanup_tree(hs_root)
    finally:
        mgr.shutdown()


@pytest.mark.skipif(not _IS_LINUX, reason="Linux pdeathsig thread-binding test")
def test_request_thread_exit_does_not_fire_worker_pdeathsig(tmp_path, tmpfs_root):
    cp1_fifo = tmp_path / "cp1.fifo"
    gate_fifo = tmp_path / "gate.fifo"
    cp2_fifo = tmp_path / "cp2.fifo"
    for p in (cp1_fifo, gate_fifo, cp2_fifo):
        os.mkfifo(p, 0o600)

    # Worker runs normal boot+READY, signals cp1, waits for gate after request-control thread dies,
    # then signals cp2 and writes valid result.
    entry = tmp_path / "pdeath_entry.py"
    entry.write_text(
        "import json, os, sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "from app.core.scan_ocr_config import set_parent_death_sigkill\n"
        "expected_ppid = int(sys.argv[1])\n"
        "job_dir = sys.argv[2]\n"
        "assert set_parent_death_sigkill(expected_ppid)\n"
        "os.write(3, b'BOOT\\n')\n"
        "os.close(3)\n"
        "assert os.read(4, 1) == b'R'\n"
        "os.close(4)\n"
        f"f1 = os.open({str(cp1_fifo)!r}, os.O_WRONLY); os.write(f1, b'1\\n'); os.close(f1)\n"
        f"fg = os.open({str(gate_fifo)!r}, os.O_RDONLY); os.read(fg, 1); os.close(fg)\n"
        f"f2 = os.open({str(cp2_fifo)!r}, os.O_WRONLY); os.write(f2, b'2\\n'); os.close(f2)\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )

    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    mgr.startup()
    try:
        out_q: queue.Queue = queue.Queue()
        dispatched = threading.Event()
        req_thread_exited = threading.Event()

        def _owner_thread():
            try:
                res = mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry))
                out_q.put(("ok", res))
            except BaseException as exc:
                out_q.put(("err", exc))

        # Short-lived request-control thread starts the owner dispatch and exits right after cp1.
        owner_holder: list[threading.Thread] = []

        def _short_lived_request_thread():
            ot = threading.Thread(target=_owner_thread, daemon=True)
            owner_holder.append(ot)
            ot.start()
            dispatched.wait(timeout=5.0)
            # Short-lived thread exits now while worker is paused at gate!

        rt = threading.Thread(target=_short_lived_request_thread)
        rt.start()

        # Wait for checkpoint 1 from worker.
        fd1 = _open_fifo_bounded(cp1_fifo, os.O_RDONLY, timeout_s=5.0)
        try:
            assert _read_line_fd(fd1, time.monotonic() + 5.0) == b"1\n"
        finally:
            os.close(fd1)

        dispatched.set()
        rt.join(timeout=5.0)
        assert not rt.is_alive()
        req_thread_exited.set()

        # Release gate and confirm worker survived request-thread exit to reach checkpoint 2!
        fdg = _open_fifo_bounded(gate_fifo, os.O_WRONLY, timeout_s=5.0)
        os.write(fdg, b"G")
        os.close(fdg)

        fd2 = _open_fifo_bounded(cp2_fifo, os.O_RDONLY, timeout_s=5.0)
        try:
            assert _read_line_fd(fd2, time.monotonic() + 5.0) == b"2\n"
        finally:
            os.close(fd2)

        owner_holder[0].join(timeout=5.0)
        tag, val = out_q.get(timeout=2.0)
        assert tag == "ok", f"unexpected error: {val!r}"
        assert val.payload == {"page_count": 1}
        assert mgr.is_open
    finally:
        mgr.shutdown()


@pytest.mark.skipif(not _IS_LINUX, reason="Linux spawn helper death test")
def test_spawn_helper_unexpected_exit_unblocks_owner_and_fails_closed(tmpfs_root):
    def _boom(*_args, **_kwargs):
        raise BaseException("simulated unexpected helper crash")

    mgr = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(posix_spawn=_boom))
    mgr._startup_for_test(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc:
            mgr.run_job("intake_count", {})
        assert exc.value.status_code == 503
        assert mgr.is_latched
    finally:
        mgr.shutdown()


# ── 3. RSS polling races (F2-N1), telemetry faults, memory limits ────────────


@pytest.mark.skipif(not _IS_LINUX, reason="Linux RSS poll tests")
@pytest.mark.parametrize("rss_return", [None, 0])
def test_natural_worker_exit_during_rss_poll_survives(tmp_path, tmpfs_root, rss_return):
    # F2-N1 & RC-8a: worker exits cleanly right between membership snapshot and RSS read;
    # both None and zombie 0 must trigger waitid(WNOWAIT) and preserve the ordinary result.
    calls = {"n": 0}
    real_rss = worker._read_posix_rss_bytes

    def _racy_rss(pid: int) -> int | None:
        calls["n"] += 1
        if calls["n"] >= 2:
            # Wait briefly via waitid until child actually exits so waitid observes exit.
            dl = time.monotonic() + 2.0
            while time.monotonic() < dl:
                try:
                    info = os.waitid(os.P_PID, pid, os.WEXITED | os.WNOWAIT | os.WNOHANG)
                    if info is not None:
                        return rss_return
                except ChildProcessError:
                    break
            return rss_return
        return real_rss(pid)

    entry = tmp_path / "fast_ok.py"
    entry.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 2}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )
    mgr = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(read_rss=_racy_rss))
    mgr._startup_for_test(run_probe=False)
    try:
        res = mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry))
        assert res.payload == {"page_count": 2}
        assert mgr.is_open
        _assert_all_shared_slots_free()
    finally:
        mgr.shutdown()


@pytest.mark.skipif(not _IS_LINUX, reason="Linux RSS & peak tests")
def test_rss_over_limit_and_vanished_native_and_worker_final_peak(tmp_path, tmpfs_root):
    # Subcase 1: Over-limit aggregate group RSS -> 422 PDF_RESOURCE_LIMIT_EXCEEDED, stays Open.
    hold_fifo = tmp_path / "rss_hold.fifo"
    os.mkfifo(hold_fifo, 0o600)
    entry_hold = tmp_path / "rss_hold.py"
    entry_hold.write_text(
        "import os\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        f"h = os.open({str(hold_fifo)!r}, os.O_RDONLY); os.read(h, 1)\n",
        encoding="utf-8",
    )

    sample_n = {"i": 0}
    real_rss = worker._read_posix_rss_bytes

    def _huge_after_ready(pid: int) -> int | None:
        sample_n["i"] += 1
        if sample_n["i"] == 1:
            return real_rss(pid)
        return worker.MAX_WORKER_MEMORY_BYTES + 1024 * 1024

    mgr = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(read_rss=_huge_after_ready))
    mgr._startup_for_test(run_probe=False)
    try:
        with pytest.raises(worker.PDFResourceLimitError):
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry_hold))
        assert mgr.is_open
        _assert_all_shared_slots_free()
    finally:
        mgr.shutdown()

    # Subcase 2: Worker's own final VmHWM peak exceeded (EXIT_MEMORY_LIMIT) -> 422, stays Open.
    entry_peak = tmp_path / "peak_oom.py"
    entry_peak.write_text(
        "import os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        f"os._exit({EXIT_MEMORY_LIMIT})\n",
        encoding="utf-8",
    )
    root2 = _make_private_tmpfs_root("cdiff-peak-")
    try:
        mgr2 = _new_mgr(environ=_make_env(root2))
        mgr2._startup_for_test(run_probe=False)
        try:
            with pytest.raises(worker.PDFResourceLimitError):
                mgr2._run_job_for_test("intake_count", {}, worker_entry=str(entry_peak))
            assert mgr2.is_open
            _assert_all_shared_slots_free()
        finally:
            mgr2.shutdown()
    finally:
        _cleanup_tree(root2)

    # Subcase 3: Unreadable final worker VmHWM (EXIT_F09_TELEMETRY_FAULT) -> 503 latch, slot released after verified death.
    entry_tel = tmp_path / "tel_fault.py"
    entry_tel.write_text(
        "import os\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        f"os._exit({EXIT_F09_TELEMETRY_FAULT})\n",
        encoding="utf-8",
    )
    root3 = _make_private_tmpfs_root("cdiff-tel-")
    try:
        mgr3 = _new_mgr(environ=_make_env(root3))
        mgr3._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr3._run_job_for_test("intake_count", {}, worker_entry=str(entry_tel))
            assert mgr3.is_latched
            # F09 with verified death releases the shared slot.
            _assert_all_shared_slots_free()
        finally:
            mgr3.shutdown()
    finally:
        _cleanup_tree(root3)

    # Subcase 4: True vanished native between census and RSS read -> job still succeeds cleanly!
    root4 = _make_private_tmpfs_root("cdiff-vanish-")
    try:
        vanish_injected = {"done": False}
        real_census = census_process_group
        real_read_stat = OsOps().read_proc_stat

        def _census_with_ghost(pgid, leader_pid, *, leader_terminal, ops):
            res = real_census(pgid, leader_pid, leader_terminal=leader_terminal, ops=ops)
            if not leader_terminal and not vanish_injected["done"] and res.ok:
                vanish_injected["done"] = True
                return GroupCensus(ok=True, live_members=(*res.live_members, 99999999), all_members=(*res.all_members, 99999999))
            return res

        def _rss_with_ghost(pid: int) -> int | None:
            if pid == 99999999:
                return None
            return real_rss(pid)

        ops_v = OsOps(read_rss=_rss_with_ghost, census_group=_census_with_ghost, read_proc_stat=real_read_stat)
        mgr4 = _new_mgr(environ=_make_env(root4), ops=ops_v)
        mgr4._startup_for_test(run_probe=False)
        try:
            entry_ok = tmp_path / "vanish_ok.py"
            entry_ok.write_text(
                "import json, os, sys\n"
                "os.write(3, b'BOOT\\n'); os.close(3)\n"
                "assert os.read(4, 1) == b'R'; os.close(4)\n"
                "job_dir = sys.argv[2]\n"
                "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
                "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
                encoding="utf-8",
            )
            res = mgr4._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
            assert res.payload == {"page_count": 1}
            assert mgr4.is_open
        finally:
            mgr4.shutdown()
    finally:
        _cleanup_tree(root4)

    # Subcase 5: Persistent unreadable /proc entry during mid-run RSS poll -> fails closed & latches.
    root5 = _make_private_tmpfs_root("cdiff-unreadable-proc-")
    try:
        poll_hits = {"n": 0}

        def _eacces_mid_run(pid: int) -> str:
            if pid == 1:
                poll_hits["n"] += 1
                raise PermissionError(errno.EACCES, "unreadable persistent proc entry")
            with open(f"/proc/{pid}/stat", "r", encoding="ascii") as fh:
                return fh.read()

        mgr5 = _new_mgr(environ=_make_env(root5), ops=OsOps(read_proc_stat=_eacces_mid_run))
        mgr5._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr5._run_job_for_test("intake_count", {}, worker_entry=str(entry_hold))
            assert poll_hits["n"] >= 1
            assert mgr5.is_latched
        finally:
            mgr5.shutdown()
    finally:
        _cleanup_tree(root5)

    # Subcase 6: Native AS limit failure inside contained worker -> ordinary error (stays Open, slot reusable).
    root6 = _make_private_tmpfs_root("cdiff-native-as-")
    try:
        worker.worker_slots = threading.BoundedSemaphore(config.MAX_ACTIVE_WORKERS)
        entry_as = tmp_path / "native_as_err.py"
        entry_as.write_text(
            "import json, os, resource, sys\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.extractors.ocr import sandbox\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "job_dir = sys.argv[2]\n"
            "sandbox.configure_scan_worker_runtime(temp_root=job_dir)\n"
            "# Request a reserve larger than OCR_CHILD_MEMORY_BUDGET_BYTES -> OCRChildBudgetError -> 422.\n"
            "try:\n"
            "    sandbox.child_as_limit(reserve_bytes=1024 * 1024 * 1024)\n"
            "except sandbox.OCRChildBudgetError as exc:\n"
            "    with open(os.path.join(job_dir, 'status.json'), 'w') as sf:\n"
            "        json.dump({'ok': False, 'error_code': 'PDF_RESOURCE_LIMIT_EXCEEDED', 'detail': str(exc)}, sf)\n"
            f"    os._exit({EXIT_JOB_ERROR})\n"
            "os._exit(1)\n",
            encoding="utf-8",
        )
        mgr6 = _new_mgr(environ=_make_env(root6))
        mgr6._startup_for_test(run_probe=False)
        try:
            with pytest.raises(worker.PDFResourceLimitError):
                mgr6._run_job_for_test("intake_count", {}, worker_entry=str(entry_as))
            assert mgr6.is_open
            _assert_all_shared_slots_free()
        finally:
            mgr6.shutdown()
    finally:
        _cleanup_tree(root6)

    # Subcase 7: Verify REAL production worker bootstrap enforces RLIMIT_CORE=(0,0), PR_SET_DUMPABLE=0, RLIMIT_FSIZE, TMPDIR==job_dir.
    root7 = _make_private_tmpfs_root("cdiff-worker-ctrl-")
    try:
        ctrl_out = tmp_path / "real_bootstrap_ctrl.json"
        entry_ctrl = tmp_path / "check_ctrl.py"
        entry_ctrl.write_text(
            "import json, os, resource, sys\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "import app.core.scan_ocr_jobs as jobs\n"
            "from app.core.scan_ocr_config import get_process_dumpable\n"
            "from app.core.scan_ocr_worker import _worker_entry_main\n"
            "job_dir = sys.argv[2]\n"
            "def _capture_exec(*a, **kw):\n"
            "    out = {\n"
            "        'core': list(resource.getrlimit(resource.RLIMIT_CORE)),\n"
            "        'dumpable': get_process_dumpable(),\n"
            "        'fsize': list(resource.getrlimit(resource.RLIMIT_FSIZE)),\n"
            "        'tmpdir_match': os.environ.get('TMPDIR') == job_dir,\n"
            "        'pgid_eq_pid': os.getpgrp() == os.getpid() == os.getsid(0),\n"
            "    }\n"
            f"    with open({str(ctrl_out)!r}, 'w') as fh: json.dump(out, fh)\n"
            "    return b'{\"page_count\":1}'\n"
            "jobs.execute_scan_worker_job = _capture_exec\n"
            "raise SystemExit(_worker_entry_main(sys.argv))\n",
            encoding="utf-8",
        )
        mgr7 = _new_mgr(environ=_make_env(root7))
        mgr7._startup_for_test(run_probe=False)
        try:
            res7 = mgr7._run_job_for_test("intake_count", {}, worker_entry=str(entry_ctrl))
            assert res7.payload == {"page_count": 1}
            assert json.loads(ctrl_out.read_text(encoding="utf-8")) == {
                "core": [0, 0],
                "dumpable": 0,
                "fsize": [64 * 1024, 64 * 1024],
                "tmpdir_match": True,
                "pgid_eq_pid": True,
            }
            assert mgr7.is_open
        finally:
            mgr7.shutdown()
    finally:
        _cleanup_tree(root7)


# ── 4. P2A-REVIEW5 Race 1, ECHILD, census timeout, live-after-0, native reap ─


@pytest.mark.skipif(not _IS_LINUX, reason="Linux termination proof tests")
def test_p2a_review5_race1_signal_eperm_blocks_publication_latches_and_keeps_slot(tmp_path, tmpfs_root):
    # P2A-REVIEW5 Finding 1 regression: signal returns EPERM during cancel, worker still finishes
    # and writes valid-looking output. Owner MUST NOT return cancel or publish result: MUST raise
    # 503 OCR_CONTAINMENT_UNAVAILABLE, latch closed (F17), quarantine scratch, and keep shared slot charged!
    gate = tmp_path / "r1_gate.fifo"
    ack = tmp_path / "r1_ack.fifo"
    os.mkfifo(gate, 0o600)
    os.mkfifo(ack, 0o600)

    entry = tmp_path / "r1_worker.py"
    entry.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        f"fa = os.open({str(ack)!r}, os.O_WRONLY); os.write(fa, b'A\\n'); os.close(fa)\n"
        f"fg = os.open({str(gate)!r}, os.O_RDONLY); os.read(fg, 1); os.close(fg)\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 7}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )

    signal_calls: list[str] = []

    def _eperm_killpg(pgid: int, sig: int) -> None:
        signal_calls.append(f"killpg:{pgid}")
        raise PermissionError(errno.EPERM, "injected EPERM")

    def _eperm_kill(pid: int, sig: int) -> None:
        signal_calls.append(f"kill:{pid}")
        # Release worker so it writes valid-looking output and exits 0!
        fdg = _open_fifo_bounded(gate, os.O_WRONLY, timeout_s=5.0)
        os.write(fdg, b"G")
        os.close(fdg)
        raise PermissionError(errno.EPERM, "injected EPERM")

    mgr = _new_mgr(
        environ=_make_env(tmpfs_root),
        ops=OsOps(killpg=_eperm_killpg, kill=_eperm_kill),
    )
    mgr._startup_for_test(run_probe=False)
    try:
        cancel = ScanCancelToken()

        def _cancel_at_ack():
            fda = os.open(ack, os.O_RDONLY)
            try:
                _read_line_fd(fda, time.monotonic() + 5.0)
                cancel.cancel()
            finally:
                os.close(fda)

        t = threading.Thread(target=_cancel_at_ack, daemon=True)
        t.start()
        with pytest.raises(ScanOCRContainmentUnavailableError):
            mgr._run_job_for_test("intake_count", {}, cancel_token=cancel, worker_entry=str(entry))
        t.join(timeout=5.0)

        # Both killpg AND direct kill were attempted!
        assert any(c.startswith("killpg:") for c in signal_calls)
        assert any(c.startswith("kill:") for c in signal_calls)
        assert mgr.is_latched
        assert mgr.quarantined_bytes > 0
        # Shared slot kept charged: only 1 of 2 slots remains free!
        assert worker.worker_slots.acquire(blocking=False) is True
        assert worker.worker_slots.acquire(blocking=False) is False
        worker.worker_slots.release()

        # F17: Subsequent request sees latch immediately without staging/spawn.
        with pytest.raises(ScanOCRContainmentUnavailableError):
            mgr.run_job("intake_count", {})
    finally:
        mgr.shutdown()


@pytest.mark.skipif(not _IS_LINUX, reason="Linux live-after-0 & owner-stop race tests")
def test_live_member_after_clean_exit_0_and_echild_and_owner_stop_race(tmp_path, tmpfs_root):
    # Subcase A: Clean exit 0 with a live member on first census -> IMMEDIATE F13 even if
    # valid-looking result exists and subsequent housekeeping census is empty!
    entry_ok = tmp_path / "clean0.py"
    entry_ok.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 3}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )

    term_census_calls = {"n": 0}
    real_census = census_process_group

    def _live_once_then_empty(pgid, leader_pid, *, leader_terminal, ops):
        if leader_terminal:
            term_census_calls["n"] += 1
            if term_census_calls["n"] == 1:
                return GroupCensus(ok=True, live_members=(leader_pid + 50000,), all_members=(leader_pid, leader_pid + 50000))
            return GroupCensus(ok=True, live_members=(), all_members=(leader_pid,))
        return real_census(pgid, leader_pid, leader_terminal=leader_terminal, ops=ops)

    mgr = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(census_group=_live_once_then_empty))
    mgr._startup_for_test(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc:
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
        assert exc.value.reason == "live_member_after_clean_exit"
        assert mgr.is_latched
        # Slot kept permanently charged even though housekeeping census emptied!
        assert worker.worker_slots.acquire(blocking=False) is True
        assert worker.worker_slots.acquire(blocking=False) is False
        worker.worker_slots.release()
    finally:
        mgr.shutdown()

    # Subcase B: Race owner stop with already-observed leader exit -> both killpg & kill still run before reap.
    worker.worker_slots = threading.BoundedSemaphore(config.MAX_ACTIVE_WORKERS)
    root2 = _make_private_tmpfs_root("cdiff-race-stop-")
    try:
        seen_signals: list[str] = []
        real_killpg = os.killpg
        real_kill = os.kill

        def _rec_killpg(pgid: int, sig: int) -> None:
            seen_signals.append("killpg")
            real_killpg(pgid, sig)

        def _rec_kill(pid: int, sig: int) -> None:
            seen_signals.append("kill")
            real_kill(pid, sig)

        cancel = ScanCancelToken()
        real_waitid = os.waitid

        def _waitid_with_racing_cancel(idtype, id_, options):
            info = real_waitid(idtype, id_, options)
            if info is not None:
                cancel.cancel()  # Cancel arrives simultaneously with leader exit!
            return info

        mgr2 = _new_mgr(
            environ=_make_env(root2),
            ops=OsOps(killpg=_rec_killpg, kill=_rec_kill, waitid=_waitid_with_racing_cancel),
        )
        mgr2._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRCancelledError):
                mgr2._run_job_for_test("intake_count", {}, cancel_token=cancel, worker_entry=str(entry_ok))
            assert "killpg" in seen_signals and "kill" in seen_signals
            assert mgr2.is_open
            _assert_all_shared_slots_free()
        finally:
            mgr2.shutdown()
    finally:
        _cleanup_tree(root2)

    # Subcase C: ECHILD on waitid -> F13, latch, slot kept, NO signal after lost wait ownership.
    worker.worker_slots = threading.BoundedSemaphore(config.MAX_ACTIVE_WORKERS)
    root3 = _make_private_tmpfs_root("cdiff-echild-")
    try:
        spawned_pids: list[int] = []
        signaled_after_echild: list[int] = []
        real_spawn = os.posix_spawn
        echild_fired = {"yes": False}

        def _track_spawn(*a, **kw):
            pid = real_spawn(*a, **kw)
            spawned_pids.append(pid)
            return pid

        def _echild_waitid(idtype, id_, options):
            echild_fired["yes"] = True
            raise ChildProcessError(errno.ECHILD, "injected ECHILD")

        def _guard_kill(pid: int, sig: int) -> None:
            if echild_fired["yes"]:
                signaled_after_echild.append(pid)
            os.kill(pid, sig)

        mgr3 = _new_mgr(
            environ=_make_env(root3),
            ops=OsOps(posix_spawn=_track_spawn, waitid=_echild_waitid, kill=_guard_kill, killpg=_guard_kill),
        )
        mgr3._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr3._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
            assert mgr3.is_latched
            assert signaled_after_echild == []
            assert worker.worker_slots.acquire(blocking=False) is True
            assert worker.worker_slots.acquire(blocking=False) is False
            worker.worker_slots.release()
        finally:
            for p in spawned_pids:
                try:
                    os.killpg(p, signal.SIGKILL)
                except OSError:
                    pass
                try:
                    os.waitpid(p, 0)
                except OSError:
                    pass
            mgr3.shutdown()
    finally:
        _cleanup_tree(root3)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux native reap fault propagation test")
def test_native_reap_fault_swallowed_as_warning_still_exits_f13_and_latches(tmp_path, tmpfs_root):
    # Unit test of sandbox.kill_and_reap sticky fault flag semantics (RC-8c):
    sandbox.configure_scan_worker_runtime(temp_root=str(tmp_path))

    class _FakeProc:
        def __init__(self, *, kill_exc=None, wait_exc=None, stay_alive=False):
            self.stdin = self.stdout = self.stderr = None
            self._kill_exc = kill_exc
            self._wait_exc = wait_exc
            self._stay_alive = stay_alive
            self.returncode = None

        def poll(self):
            return self.returncode

        def kill(self):
            if self._kill_exc is not None:
                raise self._kill_exc

        def wait(self, timeout=None):
            if self._wait_exc is not None:
                raise self._wait_exc
            if not self._stay_alive:
                self.returncode = -9
            return self.returncode

    # Already-exited ProcessLookupError STILL requires verified wait!
    sandbox.clear_native_reap_fault()
    sandbox.kill_and_reap(_FakeProc(kill_exc=ProcessLookupError(), wait_exc=None, stay_alive=False))
    assert sandbox.get_native_reap_fault() is None

    sandbox.clear_native_reap_fault()
    sandbox.kill_and_reap(_FakeProc(kill_exc=ProcessLookupError(), wait_exc=subprocess.TimeoutExpired("x", 1)))
    assert sandbox.get_native_reap_fault() is not None

    # EPERM on kill sets sticky fault even if wait later succeeds.
    sandbox.clear_native_reap_fault()
    sandbox.kill_and_reap(_FakeProc(kill_exc=PermissionError(errno.EPERM, "denied")))
    assert sandbox.get_native_reap_fault() is not None
    sandbox.reset_scan_worker_runtime()

    # End-to-end worker test: worker encounters kill_and_reap fault swallowed as warning,
    # exits with EXIT_F13_NATIVE_REAP_FAULT -> parent quarantines, latches closed, keeps shared slot!
    entry = tmp_path / "native_reap_fault.py"
    entry.write_text(
        "import json, os, sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "from app.extractors.ocr import sandbox\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        "sandbox.configure_scan_worker_runtime(temp_root=job_dir)\n"
        "class _P:\n"
        "    stdin=stdout=stderr=None; returncode=None\n"
        "    def poll(self): return self.returncode\n"
        "    def kill(self): raise PermissionError('EPERM')\n"
        "    def wait(self, timeout=None): self.returncode = 0; return 0\n"
        "sandbox.kill_and_reap(_P())\n"
        "# Higher layer swallows as warning and writes valid-looking output:\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n"
        f"if sandbox.get_native_reap_fault(): os._exit({EXIT_F13_NATIVE_REAP_FAULT})\n",
        encoding="utf-8",
    )

    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    mgr._startup_for_test(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError):
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry))
        assert mgr.is_latched
        assert worker.worker_slots.acquire(blocking=False) is True
        assert worker.worker_slots.acquire(blocking=False) is False
        worker.worker_slots.release()
    finally:
        mgr.shutdown()


# ── 5. F2-M1 and F2-M2 regressions ───────────────────────────────────────────


@pytest.mark.skipif(not _IS_LINUX, reason="Linux F2-M1 regression test")
def test_f2_m1_abrupt_worker_crash_with_active_native_stays_open_and_expiry_latches(tmp_path, tmpfs_root):
    # Subcase A (real process): worker spawns controlled child with PR_SET_PDEATHSIG=SIGKILL,
    # signals barrier, test kills worker directly with SIGKILL -> owner observes abnormal exit,
    # issues killpg+kill while unreaped, verifies child death + exact reap + cleanup, returns
    # WorkerCrashedError (500), stays OPEN, shared slot reusable!
    ack_fifo = tmp_path / "m1_ack.fifo"
    os.mkfifo(ack_fifo, 0o600)
    entry = tmp_path / "m1_worker.py"
    entry.write_text(
        "import os, subprocess, sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "from app.extractors.ocr import sandbox\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "child = subprocess.Popen([sys.executable, '-I', '-c', 'import os, sys; os.write(1, b\"C\" + chr(10).encode()); sys.stdin.read()'], "
        "stdin=subprocess.PIPE, stdout=subprocess.PIPE, preexec_fn=sandbox.make_preexec(None, 10))\n"
        "assert child.stdout.readline() == b'C\\n'\n"
        f"fa = os.open({str(ack_fifo)!r}, os.O_WRONLY)\n"
        "os.write(fa, f'{os.getpid()}:{child.pid}\\n'.encode())\n"
        "os.close(fa)\n"
        "child.wait()\n",
        encoding="utf-8",
    )

    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    mgr.startup()
    try:
        pids: list[tuple[int, int]] = []

        def _sigkill_worker_at_barrier():
            fd = _open_fifo_bounded(ack_fifo, os.O_RDONLY, timeout_s=5.0)
            try:
                line = _read_line_fd(fd, time.monotonic() + 5.0).decode("ascii").strip()
                wpid, cpid = (int(x) for x in line.split(":"))
                pids.append((wpid, cpid))
                os.kill(wpid, signal.SIGKILL)
            finally:
                os.close(fd)

        t = threading.Thread(target=_sigkill_worker_at_barrier, daemon=True)
        t.start()
        with pytest.raises(worker.WorkerCrashedError):
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry))
        t.join(timeout=5.0)

        wpid, cpid = pids[0]
        assert not os.path.exists(f"/proc/{wpid}")
        assert not os.path.exists(f"/proc/{cpid}")
        assert mgr.is_open
        assert sorted(p.name for p in tmpfs_root.iterdir()) == [".scan_ocr_root.lock"]
        _assert_all_shared_slots_free()
    finally:
        mgr.shutdown()

    # Subcase B (scripted fake time): abnormal exit, live first census, empty second census -> Open!
    root2 = _make_private_tmpfs_root("cdiff-m1-script-")
    try:
        clock = _FakeClock()
        calls = {"n": 0}
        real_census = census_process_group

        def _transient_live(pgid, leader_pid, *, leader_terminal, ops):
            if leader_terminal:
                calls["n"] += 1
                if calls["n"] == 1:
                    clock.advance(0.1)
                    return GroupCensus(ok=True, live_members=(leader_pid + 1,), all_members=(leader_pid, leader_pid + 1))
                return GroupCensus(ok=True, live_members=(), all_members=(leader_pid,))
            return real_census(pgid, leader_pid, leader_terminal=leader_terminal, ops=ops)

        entry_crash = tmp_path / "m1_crash.py"
        entry_crash.write_text(
            "import os, signal\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "os.kill(os.getpid(), signal.SIGKILL)\n",
            encoding="utf-8",
        )
        mgr2 = _new_mgr(
            environ=_make_env(root2),
            ops=OsOps(monotonic=clock.monotonic, census_group=_transient_live),
        )
        mgr2._startup_for_test(run_probe=False)
        try:
            with pytest.raises(worker.WorkerCrashedError):
                mgr2._run_job_for_test("intake_count", {}, worker_entry=str(entry_crash))
            assert calls["n"] >= 2
            assert mgr2.is_open
            _assert_all_shared_slots_free()
        finally:
            mgr2.shutdown()
    finally:
        _cleanup_tree(root2)

    # Subcase C (expiry): member stays live through original 1 s stop deadline -> F13, latch, slot kept!
    root3 = _make_private_tmpfs_root("cdiff-m1-expire-")
    try:
        clock3 = _FakeClock()
        spawned: list[int] = []
        real_spawn = os.posix_spawn

        def _track(*a, **kw):
            p = real_spawn(*a, **kw)
            spawned.append(p)
            return p

        def _always_live(pgid, leader_pid, *, leader_terminal, ops):
            if leader_terminal:
                clock3.advance(0.4)
                return GroupCensus(ok=True, live_members=(leader_pid + 1,), all_members=(leader_pid, leader_pid + 1))
            return census_process_group(pgid, leader_pid, leader_terminal=leader_terminal, ops=ops)

        mgr3 = _new_mgr(
            environ=_make_env(root3),
            ops=OsOps(monotonic=clock3.monotonic, posix_spawn=_track, census_group=_always_live),
        )
        mgr3._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr3._run_job_for_test("intake_count", {}, worker_entry=str(entry_crash))
            assert mgr3.is_latched
            assert worker.worker_slots.acquire(blocking=False) is True
            assert worker.worker_slots.acquire(blocking=False) is False
            worker.worker_slots.release()
        finally:
            for p in spawned:
                try:
                    os.waitpid(p, 0)
                except OSError:
                    pass
            mgr3.shutdown()
    finally:
        _cleanup_tree(root3)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux F2-M2 regression test")
def test_f2_m2_multithreaded_zombie_leader_counts_as_live(tmp_path, tmpfs_root):
    def _stat_line(pid: int, state: str, pgrp: int, num_threads: int, comm: str = "native)cmd") -> str:
        # Fields 1..20: pid (comm) state ppid pgrp session tty_nr tpgid flags minflt cminflt majflt cmajflt
        # utime stime cutime cstime priority nice num_threads
        fields = [
            state, "1", str(pgrp), str(pgrp), "0", "0", "0", "0", "0", "0", "0",
            "0", "0", "0", "0", "20", "0", str(num_threads), "0", "100",
        ]
        return f"{pid} ({comm}) " + " ".join(fields) + "\n"

    # Parse check with closing paren inside comm!
    assert parse_proc_stat(_stat_line(200, "Z", 100, 2)) == ("Z", 100, 2)
    assert parse_proc_stat(_stat_line(200, "Z", 100, 1)) == ("Z", 100, 1)
    assert parse_proc_stat(_stat_line(200, "X", 100, 1)) == ("X", 100, 1)

    # Census check: Z + num_threads=2 is LIVE; Z + num_threads=1 is DEAD; X is DEAD!
    def _run_census(state: str, threads: int) -> GroupCensus:
        stats = {
            100: _stat_line(100, "Z", 100, 1),
            200: _stat_line(200, state, 100, threads),
        }
        ops = OsOps(
            list_proc=lambda: ["100", "200", "self"],
            read_proc_stat=lambda pid: stats[pid],
        )
        return census_process_group(100, 100, leader_terminal=True, ops=ops)

    c_live = _run_census("Z", 2)
    assert c_live.ok and c_live.live_members == (200,)

    c_dead_z1 = _run_census("Z", 1)
    assert c_dead_z1.ok and c_dead_z1.live_members == ()

    c_dead_x = _run_census("X", 1)
    assert c_dead_x.ok and c_dead_x.live_members == ()

    # End-to-end owner verification: Z + num_threads=2 blocks reap, cleanup, and slot release!
    clock = _FakeClock()
    spawned: list[int] = []
    real_spawn = os.posix_spawn
    reaped: list[int] = []
    real_waitpid = os.waitpid

    def _track_spawn(*a, **kw):
        p = real_spawn(*a, **kw)
        spawned.append(p)
        return p

    def _track_waitpid(pid, flags):
        reaped.append(pid)
        return real_waitpid(pid, flags)

    def _zombie2_stat(pid: int) -> str:
        if pid == 777777:
            clock.advance(0.6)
            return _stat_line(777777, "Z", spawned[-1], 2)
        with open(f"/proc/{pid}/stat", "r", encoding="ascii") as fh:
            return fh.read()

    def _list_with_777777() -> list[str]:
        names = os.listdir("/proc")
        if spawned:
            names.append("777777")
        return names

    entry = tmp_path / "m2_ok.py"
    entry.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )

    mgr = _new_mgr(
        environ=_make_env(tmpfs_root),
        ops=OsOps(
            monotonic=clock.monotonic,
            posix_spawn=_track_spawn,
            waitpid=_track_waitpid,
            list_proc=_list_with_777777,
            read_proc_stat=_zombie2_stat,
            read_rss=lambda pid: 1024 * 1024 if pid == 777777 else worker._read_posix_rss_bytes(pid),
        ),
    )
    mgr._startup_for_test(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError):
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry))
        assert mgr.is_latched
        # Blocked reap (leader left unreaped) and blocked cleanup (job dir quarantined in place).
        assert reaped == []
        assert any(p.name.startswith("job-") for p in tmpfs_root.iterdir())
        assert worker.worker_slots.acquire(blocking=False) is True
        assert worker.worker_slots.acquire(blocking=False) is False
        worker.worker_slots.release()
    finally:
        for p in spawned:
            try:
                os.waitpid(p, 0)
            except OSError:
                pass
        mgr.shutdown()


# ── 6. Output bounds, RLIMIT_FSIZE + EFBIG, compare envelope, malformed/late ─


@pytest.mark.skipif(not _IS_LINUX, reason="Linux output envelope & RLIMIT_FSIZE tests")
def test_output_boundaries_real_fsize_efbig_compare_and_disk_exhaustion(tmp_path, tmpfs_root):
    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    mgr.startup()
    try:
        # 1. Exact cap succeeds for intake_count (64 KiB) AND structured_compare (8 MiB)!
        exact_writer = tmp_path / "exact_writer.py"
        exact_writer.write_text(
            "import json, os, sys\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "job_dir, kind = sys.argv[2], sys.argv[3]\n"
            "with open(os.path.join(job_dir, 'manifest.json')) as mf: m = json.load(mf)\n"
            "target = int(m['payload']['target_bytes'])\n"
            "if kind == 'intake_count':\n"
            "    base = b'{\"page_count\":1}'\n"
            "    body = base + b' ' * (target - len(base))\n"
            "else:\n"
            "    prefix = '{\"pad\":\"'\n"
            "    suffix = '\"}'\n"
            "    body = (prefix + 'a' * (target - len(prefix) - len(suffix)) + suffix).encode('ascii')\n"
            "with open(os.path.join(job_dir, 'result.json'), 'wb') as rf: rf.write(body)\n"
            "with open(os.path.join(job_dir, 'status.json'), 'w') as sf: json.dump({'ok': True}, sf)\n",
            encoding="utf-8",
        )
        res_64k = mgr._run_job_for_test("intake_count", {"target_bytes": 64 * 1024}, worker_entry=str(exact_writer))
        assert len(res_64k.raw_bytes) == 64 * 1024

        res_8m = mgr._run_job_for_test("structured_compare", {"target_bytes": 8 * 1024 * 1024}, worker_entry=str(exact_writer))
        assert len(res_8m.raw_bytes) == 8 * 1024 * 1024
        assert mgr.is_open

        # 2. Real RLIMIT_FSIZE hit with ignored SIGXFSZ -> catches EFBIG -> exits 11 -> 422 OCR_ARTIFACT_TOO_LARGE!
        fsize_writer = tmp_path / "fsize_efbig.py"
        fsize_writer.write_text(
            "import errno, json, os, resource, signal, sys\n"
            "signal.signal(signal.SIGXFSZ, signal.SIG_IGN)\n"
            "lim = 64 * 1024\n"
            "resource.setrlimit(resource.RLIMIT_FSIZE, (lim, lim))\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "job_dir = sys.argv[2]\n"
            "try:\n"
            "    with open(os.path.join(job_dir, 'result.json'), 'wb') as rf:\n"
            "        rf.write(b'x' * (lim + 4096))\n"
            "        rf.flush()\n"
            "except OSError as exc:\n"
            "    if exc.errno == errno.EFBIG:\n"
            "        with open(os.path.join(job_dir, 'status.json'), 'w') as sf:\n"
            "            json.dump({'ok': False, 'error_code': 'OCR_ARTIFACT_TOO_LARGE'}, sf)\n"
            f"        os._exit({EXIT_ARTIFACT_TOO_LARGE})\n"
            "    raise\n"
            "os._exit(1)\n",
            encoding="utf-8",
        )
        with pytest.raises(ScanOCRArtifactTooLargeError) as exc_big:
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(fsize_writer))
        assert exc_big.value.status_code == 422
        assert exc_big.value.error_code == "OCR_ARTIFACT_TOO_LARGE"
        assert mgr.is_open

        # 3. Malformed / empty result on exit 0 -> 500 WorkerCrashedError, stays Open.
        empty_writer = tmp_path / "empty_ok.py"
        empty_writer.write_text(
            "import json, os, sys\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "job_dir = sys.argv[2]\n"
            "with open(os.path.join(job_dir, 'status.json'), 'w') as sf: json.dump({'ok': True}, sf)\n",
            encoding="utf-8",
        )
        with pytest.raises(worker.WorkerCrashedError):
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(empty_writer))
        assert mgr.is_open

        # 4. Typed processing error (e.g. INVALID_OR_ENCRYPTED_PDF) -> InvalidPDFError.
        typed_err = tmp_path / "typed_err.py"
        typed_err.write_text(
            "import json, os, sys\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "job_dir = sys.argv[2]\n"
            "with open(os.path.join(job_dir, 'status.json'), 'w') as sf:\n"
            "    json.dump({'ok': False, 'error_code': 'INVALID_OR_ENCRYPTED_PDF', 'detail': 'bad'}, sf)\n"
            f"os._exit({EXIT_JOB_ERROR})\n",
            encoding="utf-8",
        )
        with pytest.raises(InvalidPDFError):
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(typed_err))
        assert mgr.is_open

        # 5. Disk exhaustion (ENOSPC) -> 429 OCR_STORAGE_QUOTA after verified stop & cleanup, stays Open.
        enospc_writer = tmp_path / "enospc.py"
        enospc_writer.write_text(
            "import json, os, sys\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "job_dir = sys.argv[2]\n"
            "with open(os.path.join(job_dir, 'status.json'), 'w') as sf:\n"
            "    json.dump({'ok': False, 'error_code': 'OCR_STORAGE_QUOTA'}, sf)\n"
            f"os._exit({EXIT_STORAGE_QUOTA})\n",
            encoding="utf-8",
        )
        with pytest.raises(ScanOCRStorageQuotaError) as exc_q:
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(enospc_writer))
        assert exc_q.value.status_code == 429
        assert exc_q.value.error_code == "OCR_STORAGE_QUOTA"
        assert mgr.is_open

        # 6. Late processing exit 0 (stop/reap completes within 1s stop budget, but 30s job deadline expired)
        # suppresses candidate -> WorkerTimeoutError (504), stays Open. (Late stop/reap F13 is tested separately.)
        clock = _FakeClock()
        root_late = _make_private_tmpfs_root("cdiff-late-")
        try:
            real_unlink_late = os.unlink
            expired_in_finish = {"done": False}

            def _expire_in_finish(name, *, dir_fd=None):
                if not expired_in_finish["done"]:
                    expired_in_finish["done"] = True
                    clock.advance(worker.COMPARISON_TIMEOUT_SECONDS + 1.0)
                return real_unlink_late(name, dir_fd=dir_fd)

            mgr_late = _new_mgr(
                environ=_make_env(root_late),
                ops=OsOps(monotonic=clock.monotonic, unlink=_expire_in_finish),
            )
            mgr_late._startup_for_test(run_probe=False)
            try:
                with pytest.raises(worker.WorkerTimeoutError):
                    mgr_late._run_job_for_test("intake_count", {"target_bytes": 64}, worker_entry=str(exact_writer))
                assert mgr_late.is_open
            finally:
                mgr_late.shutdown()
        finally:
            _cleanup_tree(root_late)

        _assert_all_shared_slots_free()
    finally:
        mgr.shutdown()


# ── 7. P2A-REVIEW5 Races 2 & 3 + RC-5 exact-inode flat scratch cleanup ───────


@pytest.mark.skipif(not _IS_LINUX, reason="Linux flat scratch cleanup tests")
@pytest.mark.parametrize("tamper_kind", [
    "same_uid_same_mode_inode_swap",
    "hard_link",
    "unexpected_subdir",
    "replaced_job_dir",
    "missing_fixed_file",
    "ebusy_unlink",
    "unlink_sentinel_race",
])
def test_p2a_review5_races2_and_3_flat_scratch_cleanup_faults(tmp_path, tamper_kind):
    root = _make_private_tmpfs_root(f"cdiff-f16-{tamper_kind[:8]}-")
    # Same-mount staging dir on user tmpfs so os.rename / os.link do not hit EXDEV across /tmp.
    same_mount_dir = _make_private_tmpfs_root(f"cdiff-f16-aux-{tamper_kind[:6]}-")
    try:
        entry = tmp_path / f"ok_{tamper_kind}.py"
        entry.write_text(
            "import json, os, sys\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "job_dir = sys.argv[2]\n"
            "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
            "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
            encoding="utf-8",
        )

        unlink_calls = {"n": 0}
        real_unlink = os.unlink
        real_waitpid = os.waitpid
        untouched_sentinel: list[Path] = []

        def _tamper_on_reap(pid: int, flags: int):
            res = real_waitpid(pid, flags)
            job_dirs = [p for p in root.iterdir() if p.name.startswith("job-")]
            assert len(job_dirs) == 1
            jdir = job_dirs[0]
            if tamper_kind == "same_uid_same_mode_inode_swap":
                os.chmod(jdir, 0o700)
                target = jdir / "result.json"
                moved = same_mount_dir / "relocated_original.json"
                os.rename(target, moved)
                fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.write(fd, b'{"page_count":9}')
                os.close(fd)
                os.chmod(jdir, 0o500)
                untouched_sentinel.append(target)
            elif tamper_kind == "hard_link":
                os.chmod(jdir, 0o700)
                extra_link = same_mount_dir / "hardlink_outside"
                os.link(jdir / "result.json", extra_link)
                os.chmod(jdir, 0o500)
            elif tamper_kind == "unexpected_subdir":
                os.chmod(jdir, 0o700)
                sub = jdir / "sneaky_dir"
                sub.mkdir(mode=0o700)
                secret = sub / "keep.txt"
                secret.write_text("keep")
                os.chmod(jdir, 0o500)
                untouched_sentinel.append(secret)
            elif tamper_kind == "replaced_job_dir":
                backup = root / "moved_aside"
                os.rename(jdir, backup)
                jdir.mkdir(mode=0o500)
                untouched_sentinel.append(backup)
            elif tamper_kind == "missing_fixed_file":
                os.chmod(jdir, 0o700)
                os.unlink(jdir / "status.json")
                os.chmod(jdir, 0o500)
            return res

        def _faulty_unlink(name: str, *, dir_fd: int | None = None):
            unlink_calls["n"] += 1
            if tamper_kind == "ebusy_unlink":
                raise OSError(errno.EBUSY, "injected EBUSY")
            if tamper_kind == "unlink_sentinel_race" and name == "result.json":
                # P2A-REVIEW5 Finding 3 / R2 Finding 5: swap file for sentinel immediately before unlinkat;
                # OS deletes the substitute at the swapped name, while the original survives with st_nlink == 1
                # and is caught by the post-unlink fstat check.
                jdir = [p for p in root.iterdir() if p.name.startswith("job-")][0]
                moved = same_mount_dir / "raced_original.json"
                os.rename(jdir / "result.json", moved)
                untouched_sentinel.append(moved)
                fd = os.open(jdir / "result.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(fd)
                real_unlink(name, dir_fd=dir_fd)
                return
            real_unlink(name, dir_fd=dir_fd)

        ops = OsOps(waitpid=_tamper_on_reap, unlink=_faulty_unlink)
        mgr = _new_mgr(environ=_make_env(root), ops=ops)
        mgr._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc_clean:
                mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry))

            if tamper_kind == "unlink_sentinel_race":
                assert exc_clean.value.reason == "post_unlink_link_survived"
            assert mgr.is_latched
            # Zero retry on EBUSY!
            if tamper_kind == "ebusy_unlink":
                assert unlink_calls["n"] == 1
            # Unexpected entries / sentinel left untouched!
            for s in untouched_sentinel:
                assert s.exists()
            # Existing scratch charge retained (zero double-charge)!
            expected_res = SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
            assert mgr.quarantined_bytes == expected_res
            assert mgr.reserved_bytes == expected_res
            # Verified-dead cleanup fault RELEASES shared SEC15B slot!
            _assert_all_shared_slots_free()
        finally:
            mgr.shutdown()
    finally:
        _cleanup_tree(root)
        _cleanup_tree(same_mount_dir)


# ── 8. Concurrent legacy + scan worker & single scan permit ──────────────────


@pytest.mark.skipif(not _IS_LINUX, reason="Linux concurrent legacy+scan test")
def test_concurrent_legacy_and_scan_worker_isolation_and_single_scan_permit(tmp_path, tmpfs_root):
    # Prepare legacy barrier via FIFO and scan barrier via FIFO.
    leg_ready = tmp_path / "leg_ready.fifo"
    leg_go = tmp_path / "leg_go.fifo"
    scan_ready = tmp_path / "scan_ready.fifo"
    scan_hold = tmp_path / "scan_hold.fifo"
    for p in (leg_ready, leg_go, scan_ready, scan_hold):
        os.mkfifo(p, 0o600)

    # Scan test entry that signals ready and waits on hold.
    scan_entry = tmp_path / "scan_barrier.py"
    scan_entry.write_text(
        "import os\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        f"fr = os.open({str(scan_ready)!r}, os.O_WRONLY); os.write(fr, b'S\\n'); os.close(fr)\n"
        f"fh = os.open({str(scan_hold)!r}, os.O_RDONLY); os.read(fh, 1)\n",
        encoding="utf-8",
    )

    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    mgr.startup()
    fds_before = len(os.listdir("/proc/self/fd"))
    try:
        # 1. Start scan worker and confirm a second concurrent scan gets 503 SERVER_BUSY
        #    EVEN THOUGH the second shared SEC15B slot is idle!
        scan_cancel = ScanCancelToken()
        scan_q: queue.Queue = queue.Queue()
        t_scan = threading.Thread(
            target=lambda: scan_q.put(
                _capture_exc(mgr._run_job_for_test, "intake_count", {}, cancel_token=scan_cancel, worker_entry=str(scan_entry))
            ),
            daemon=True,
        )
        t_scan.start()

        fdr = _open_fifo_bounded(scan_ready, os.O_RDONLY, timeout_s=5.0)
        try:
            assert _read_line_fd(fdr, time.monotonic() + 5.0) == b"S\n"
        finally:
            os.close(fdr)

        # Second scan refused with WorkerBusyError (503 SERVER_BUSY) while 2nd shared slot is free!
        with pytest.raises(worker.WorkerBusyError):
            mgr.run_job("intake_count", {})

        # Meanwhile a real legacy SEC15B multiprocessing worker CAN acquire the 2nd shared slot concurrently;
        # require its FIFO checkpoint to PROVE real overlap before cancelling the scan worker!
        leg_q: queue.Queue = queue.Queue()
        t_leg = threading.Thread(
            target=lambda: leg_q.put(
                _capture_exc(worker.run_in_worker, worker_jobs.fifo_barrier, str(leg_ready), str(leg_go), ("legacy-ok", 42))
            ),
            daemon=True,
        )
        t_leg.start()

        leg_rfd = _open_fifo_bounded(leg_ready, os.O_RDONLY, timeout_s=10.0)
        try:
            assert _read_line_fd(leg_rfd, time.monotonic() + 10.0) == b"L\n"
        finally:
            os.close(leg_rfd)

        # Both the legacy worker AND the scan worker are now provably active simultaneously!
        # Cancel the scan worker while the legacy worker is paused at its checkpoint.
        scan_cancel.cancel()
        t_scan.join(timeout=5.0)

        # Release the legacy worker after scan cancellation completes and confirm it finishes cleanly.
        leg_gfd = _open_fifo_bounded(leg_go, os.O_WRONLY, timeout_s=5.0)
        try:
            os.write(leg_gfd, b"G")
        finally:
            os.close(leg_gfd)
        t_leg.join(timeout=5.0)

        scan_res = scan_q.get(timeout=2.0)
        leg_res = leg_q.get(timeout=2.0)
        assert isinstance(scan_res, ScanOCRCancelledError)
        assert leg_res == ("legacy-ok", 42)
        assert mgr.is_open
        _assert_all_shared_slots_free()

        # No descriptor leaks!
        fds_after = len(os.listdir("/proc/self/fd"))
        assert fds_after <= fds_before + 1  # tolerate Python/multiprocessing internal cache variance <=1
    finally:
        mgr.shutdown()


def _capture_exc(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except BaseException as exc:
        return exc


# ── 9. Real PDFium & Tesseract deterministic wrapper cancel + success tests ──


@pytest.mark.skipif(not _IS_LINUX or shutil.which("tesseract") is None, reason="Linux + Tesseract required")
@pytest.mark.parametrize("target", ["pdfium", "tesseract"])
def test_native_wrapper_cancel_and_companion_success(tmp_path, target):
    pdf_bytes = _make_disagreement_pdf()

    # Subcase A: Deterministic cancel while real PDFium / Tesseract executable is blocked on stdin.
    root_cancel = _make_private_tmpfs_root(f"cdiff-wrap-c-{target}-")
    bin_cancel = _make_private_tmpfs_root(f"cdiff-wbin-c-{target}-")
    try:
        ack_fifo = tmp_path / f"{target}_c_ack.fifo"
        feed_fifo = tmp_path / f"{target}_c_feed.fifo"
        os.mkfifo(ack_fifo, 0o600)
        os.mkfifo(feed_fifo, 0o600)

        real_bin = sys.executable if target == "pdfium" else shutil.which("tesseract")
        wrapper_py = PDFIUM_WRAPPER if target == "pdfium" else TESSERACT_WRAPPER
        cfg_path = tmp_path / f"{target}_c_cfg.json"
        cfg_path.write_text(
            json.dumps({
                "real_bin": real_bin,
                "ack_fifo": str(ack_fifo),
                "feed_fifo": str(feed_fifo),
                "once_marker": str(tmp_path / f"{target}_c_once"),
            }),
            encoding="utf-8",
        )
        launcher = _write_exec_launcher(bin_cancel / f"wrap_{target}_c", wrapper_py, cfg_path)
        env_key = "OCR_FIRST_CLASS_PDFIUM_PYTHON" if target == "pdfium" else "OCR_FIRST_CLASS_TESSERACT_BIN"

        mgr = _new_mgr(environ=_make_env(root_cancel, **{env_key: str(launcher)}))
        mgr.startup()
        try:
            ack_done, ack_box = _open_fifo_reader_thread(ack_fifo, deadline_s=15.0)
            cancel = ScanCancelToken()
            job_q: queue.Queue = queue.Queue()

            with stage_scan_ocr_fixture(tmp_path, pdf_bytes) as source:
                t = threading.Thread(
                    target=lambda: job_q.put(
                        _capture_exc(recognize_scan_ocr_fixture, source, 2, manager=mgr, cancel_token=cancel)
                    ),
                    daemon=True,
                )
                t.start()
                assert ack_done.wait(timeout=15.0), "wrapper did not reach input checkpoint"
                assert "error" not in ack_box, ack_box["error"]
                native_pid = ack_box["pid"]
                payload = ack_box["payload"]
                assert len(payload) > 16

                # Open feed_fifo for write, send only partial input so real binary blocks on read(0).
                feed_fd = _open_fifo_bounded(feed_fifo, os.O_WRONLY, timeout_s=10.0)
                os.set_blocking(feed_fd, True)
                try:
                    os.write(feed_fd, payload[:8])
                    # Observe the real executable identity & PGID via procfs within bounded harness wait!
                    expected_token = "_render_child.py" if target == "pdfium" else "tesseract"
                    assert _wait_for_condition(
                        lambda: (
                            os.path.exists(f"/proc/{native_pid}/cmdline")
                            and expected_token in Path(f"/proc/{native_pid}/cmdline").read_bytes().decode("utf-8", "ignore")
                        ),
                        timeout_s=5.0,
                    ), f"real {target} binary not observed in same PID {native_pid}"
                    # Confirm native child shares the worker's process group (pgrp == worker PID, != API PID).
                    _, native_pgrp, _ = parse_proc_stat(Path(f"/proc/{native_pid}/stat").read_text(encoding="ascii"))
                    assert native_pgrp != os.getpgrp()
                    assert os.path.exists(f"/proc/{native_pgrp}")

                    tmp_before = set(os.listdir("/tmp"))
                    cancel.cancel()
                    t.join(timeout=10.0)
                finally:
                    os.close(feed_fd)

                res = job_q.get(timeout=2.0)
                assert isinstance(res, ScanOCRCancelledError), f"expected cancel, got {res!r}"
                assert not os.path.exists(f"/proc/{native_pid}")
                assert mgr.is_open
                assert sorted(p.name for p in root_cancel.iterdir()) == [".scan_ocr_root.lock"]
                # Verify zero off-root contractdiff/ocr scratch created in /tmp!
                new_tmp = set(os.listdir("/tmp")) - tmp_before
                assert not any("contractdiff" in n or "ocr" in n.lower() or "job-" in n for n in new_tmp)
                _assert_all_shared_slots_free()
        finally:
            mgr.shutdown()
    finally:
        _cleanup_tree(root_cancel)
        _cleanup_tree(bin_cancel)

    # Subcase B: Companion success run releases complete original input and verifies real forced OCR output!
    root_ok = _make_private_tmpfs_root(f"cdiff-wrap-ok-{target}-")
    bin_ok = _make_private_tmpfs_root(f"cdiff-wbin-ok-{target}-")
    try:
        ack_fifo = tmp_path / f"{target}_ok_ack.fifo"
        feed_fifo = tmp_path / f"{target}_ok_feed.fifo"
        os.mkfifo(ack_fifo, 0o600)
        os.mkfifo(feed_fifo, 0o600)

        real_bin = sys.executable if target == "pdfium" else shutil.which("tesseract")
        wrapper_py = PDFIUM_WRAPPER if target == "pdfium" else TESSERACT_WRAPPER
        cfg_path = tmp_path / f"{target}_ok_cfg.json"
        cfg_path.write_text(
            json.dumps({
                "real_bin": real_bin,
                "ack_fifo": str(ack_fifo),
                "feed_fifo": str(feed_fifo),
                "once_marker": str(tmp_path / f"{target}_ok_once"),
            }),
            encoding="utf-8",
        )
        launcher = _write_exec_launcher(bin_ok / f"wrap_{target}_ok", wrapper_py, cfg_path)
        env_key = "OCR_FIRST_CLASS_PDFIUM_PYTHON" if target == "pdfium" else "OCR_FIRST_CLASS_TESSERACT_BIN"

        mgr_ok = _new_mgr(environ=_make_env(root_ok, **{env_key: str(launcher)}))
        mgr_ok.startup()
        try:
            ack_done, ack_box = _open_fifo_reader_thread(ack_fifo, deadline_s=15.0)
            job_q: queue.Queue = queue.Queue()

            with stage_scan_ocr_fixture(tmp_path, pdf_bytes) as source:
                t = threading.Thread(
                    target=lambda: job_q.put(
                        _capture_exc(recognize_scan_ocr_fixture, source, 2, manager=mgr_ok)
                    ),
                    daemon=True,
                )
                t.start()
                assert ack_done.wait(timeout=15.0)
                assert "error" not in ack_box
                payload = ack_box["payload"]

                feed_fd = _open_fifo_bounded(feed_fifo, os.O_WRONLY, timeout_s=10.0)
                os.set_blocking(feed_fd, True)
                try:
                    view = memoryview(payload)
                    sent = 0
                    while sent < len(payload):
                        sent += os.write(feed_fd, view[sent:])
                finally:
                    os.close(feed_fd)

                t.join(timeout=20.0)
                page_res = job_q.get(timeout=2.0)
                assert not isinstance(page_res, BaseException), (
                    f"companion run failed: {page_res!r} reason={getattr(page_res, 'reason', None)} "
                    f"diag={mgr_ok.host_diagnostics}"
                )
                assert page_res.page == 2
                assert page_res.source == "OCR"
                assert "2471" in page_res.text
                assert "9999" not in page_res.text
                assert mgr_ok.is_open
                assert sorted(p.name for p in root_ok.iterdir()) == [".scan_ocr_root.lock"]
                _assert_all_shared_slots_free()
        finally:
            mgr_ok.shutdown()
    finally:
        _cleanup_tree(root_ok)
        _cleanup_tree(bin_ok)


# ── 10. Separate plain subprocess API crash harness & restart refusal ────────


@pytest.mark.skipif(not _IS_LINUX or shutil.which("tesseract") is None, reason="Linux + Tesseract required")
def test_api_process_crash_triggers_pdeathsig_and_restart_refuses_residue(tmp_path):
    pdf_bytes = _make_disagreement_pdf()
    root = _make_private_tmpfs_root("cdiff-apicrash-")
    bin_dir = _make_private_tmpfs_root("cdiff-apicrash-bin-")
    try:
        ack_fifo = tmp_path / "crash_ack.fifo"
        feed_fifo = tmp_path / "crash_feed.fifo"
        os.mkfifo(ack_fifo, 0o600)
        os.mkfifo(feed_fifo, 0o600)

        cfg_path = tmp_path / "crash_cfg.json"
        cfg_path.write_text(
            json.dumps({
                "real_bin": sys.executable,
                "ack_fifo": str(ack_fifo),
                "feed_fifo": str(feed_fifo),
                "once_marker": str(tmp_path / "crash_once"),
            }),
            encoding="utf-8",
        )
        launcher = _write_exec_launcher(bin_dir / "wrap_crash_pdfium", PDFIUM_WRAPPER, cfg_path)
        pdf_path = tmp_path / "crash_source.pdf"
        pdf_path.write_bytes(pdf_bytes)

        api_script = tmp_path / "plain_api_harness.py"
        api_script.write_text(
            "import os, sys, threading\n"
            "from pathlib import Path\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.core.scan_ocr_worker import ScanContainmentManager\n"
            "from app.core.scan_ocr_jobs import recognize_scan_ocr_fixture\n"
            "mgr = ScanContainmentManager()\n"
            "def _run():\n"
            "    mgr.startup()\n"
            f"    recognize_scan_ocr_fixture(Path({str(pdf_path)!r}), 2, manager=mgr)\n"
            "t = threading.Thread(target=_run)\n"
            "t.start()\n"
            "t.join()\n",
            encoding="utf-8",
        )

        ack_done, ack_box = _open_fifo_reader_thread(ack_fifo, deadline_s=15.0)
        api_env = dict(os.environ)
        api_env.update(_make_env(root, OCR_FIRST_CLASS_PDFIUM_PYTHON=str(launcher)))
        api_proc = subprocess.Popen([sys.executable, str(api_script)], env=api_env)
        feed_fd = None
        try:
            assert ack_done.wait(timeout=15.0), "API harness did not reach native input checkpoint"
            assert "error" not in ack_box, ack_box["error"]
            native_pid = ack_box["pid"]
            payload = ack_box["payload"]

            feed_fd = _open_fifo_bounded(feed_fifo, os.O_WRONLY, timeout_s=10.0)
            os.set_blocking(feed_fd, True)
            os.write(feed_fd, payload[:8])
            assert _wait_for_condition(
                lambda: (
                    os.path.exists(f"/proc/{native_pid}/cmdline")
                    and "_render_child.py" in Path(f"/proc/{native_pid}/cmdline").read_bytes().decode("utf-8", "ignore")
                ),
                timeout_s=5.0,
            )
            # Capture worker PGID (equals worker PID because setsid=True).
            _, worker_pgid, _ = parse_proc_stat(Path(f"/proc/{native_pid}/stat").read_text(encoding="ascii"))

            # Crash the API process abruptly with SIGKILL!
            os.kill(api_proc.pid, signal.SIGKILL)
            api_proc.wait(timeout=5.0)

            # Both parent-death hooks must terminate the worker AND native child!
            assert _wait_for_condition(lambda: not os.path.exists(f"/proc/{worker_pgid}"), timeout_s=5.0)
            assert _wait_for_condition(lambda: not os.path.exists(f"/proc/{native_pid}"), timeout_s=5.0)
        finally:
            if feed_fd is not None:
                os.close(feed_fd)
            if api_proc.poll() is None:
                api_proc.kill()
                api_proc.wait(timeout=5.0)

        # Restarting API against the same root acquires flock, sees job-* residue, and refuses startup!
        assert any(p.name.startswith("job-") for p in root.iterdir())
        mgr_restart = _new_mgr(environ=_make_env(root))
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc_r:
                mgr_restart.startup()
            assert exc_r.value.reason == "startup_residue"
            assert mgr_restart.is_latched
            # Residue stays quarantined in place (not deleted on restart!).
            assert any(p.name.startswith("job-") for p in root.iterdir())
        finally:
            mgr_restart.shutdown()
    finally:
        _cleanup_tree(root)
        _cleanup_tree(bin_dir)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux legacy isolation and sandbox regression test")
def test_legacy_import_isolation_and_sandbox_behavior_unchanged_without_scan_config(tmp_path, tmpfs_root, monkeypatch):
    """Regression: importing app.main/scan_ocr_* must not import OCR/OpenBLAS stacks into legacy workers,
    and sandbox.make_preexec/contained_popen/child_env/kill_and_reap must keep legacy behaviour when scan config is unset.
    """
    # 1. Clean subprocess with OCR_THREAD_ENV stripped: importing app.main and scan_ocr_* must NOT pull in
    #    app.extractors.ocr / cv2 / numpy / pypdfium2, and a legacy worker.run_in_worker job under tight
    #    128 MiB RLIMIT_DATA (importing a module that imports app.main) must succeed without OpenBLAS abort.
    probe_mod = tmp_path / "legacy_main_job_mod.py"
    probe_mod.write_text(
        "from app.main import app\n"
        "def echo_job(val):\n"
        "    return (app.title, val)\n",
        encoding="utf-8",
    )
    probe_script = tmp_path / "legacy_import_probe.py"
    probe_script.write_text(
        "import json, sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        f"sys.path.insert(0, {str(tmp_path)!r})\n"
        "if __name__ == '__main__':\n"
        "    import app.main\n"
        "    import app.core.scan_ocr_config as cfg\n"
        "    import app.core.scan_ocr_worker\n"
        "    import app.core.scan_ocr_jobs\n"
        "    forbidden = ('app.extractors.ocr', 'app.extractors.ocr.sandbox', 'cv2', 'numpy', 'pypdfium2')\n"
        "    loaded_after_import = [m for m in forbidden if m in sys.modules]\n"
        f"    pf = cfg.verify_local_host_contract(environ={_make_env(tmpfs_root)!r}, apply_controls=False)\n"
        "    pf_ok = pf.ok\n"
        "    pf.close()\n"
        "    loaded_after_preflight = [m for m in forbidden if m in sys.modules]\n"
        "    import legacy_main_job_mod\n"
        "    from app.core.worker import PDFResourceLimitError, run_in_worker\n"
        "    res = run_in_worker(\n"
        "        legacy_main_job_mod.echo_job, 'ok',\n"
        "        expected_errors=(PDFResourceLimitError,),\n"
        "        memory_limit_bytes=128 * 1024 * 1024,\n"
        "    )\n"
        "    print(json.dumps({\n"
        "        'loaded_after_import': loaded_after_import,\n"
        "        'pf_ok': pf_ok,\n"
        "        'loaded_after_preflight': loaded_after_preflight,\n"
        "        'worker_result': list(res),\n"
        "    }))\n",
        encoding="utf-8",
    )
    clean_env = dict(os.environ)
    for key in config.OCR_THREAD_ENV:
        clean_env.pop(key, None)
    clean_env["PYTHONPATH"] = f"{REPO_ROOT}{os.pathsep}{tmp_path}"
    proc = subprocess.run(
        [sys.executable, str(probe_script)],
        env=clean_env,
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0, f"stderr={proc.stderr!r} stdout={proc.stdout!r}"
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["loaded_after_import"] == []
    assert data["pf_ok"] is True
    assert data["loaded_after_preflight"] == []
    assert data["worker_result"] == ["ContractDiff", "ok"]

    # 2. Legacy sandbox.child_env / make_preexec / contained_popen / kill_and_reap when scan config is unset.
    sandbox.reset_scan_worker_runtime()
    monkeypatch.setenv("LEGACY_SENTINEL_ENV", "keep-me")
    monkeypatch.delenv("TESSDATA_PREFIX", raising=False)
    legacy_env = sandbox.child_env()
    assert legacy_env["LEGACY_SENTINEL_ENV"] == "keep-me"
    assert legacy_env["MALLOC_ARENA_MAX"] == "2"
    assert "TESSDATA_PREFIX" not in legacy_env
    for k, v in config.OCR_THREAD_ENV.items():
        assert legacy_env[k] == v

    import resource

    # Verify legacy make_preexec calls ONLY PR_SET_PDEATHSIG and setrlimit (NO PR_SET_DUMPABLE, NO RLIMIT_CORE read-back).
    prctl_calls: list[tuple[int, ...]] = []
    setrlimit_calls: list[tuple[int, tuple[int, int]]] = []
    getrlimit_calls: list[int] = []
    with monkeypatch.context() as mp:
        mp.setattr(sandbox, "_prctl", lambda *a: (prctl_calls.append(tuple(int(x) for x in a)), 0)[1])
        mp.setattr(sandbox.os, "getppid", lambda: os.getpid())
        mp.setattr(sandbox.resource, "setrlimit", lambda rl, lim: setrlimit_calls.append((rl, lim)))
        mp.setattr(sandbox.resource, "getrlimit", lambda rl: (getrlimit_calls.append(rl), (0, 0))[1])
        legacy_preexec = sandbox.make_preexec(256 << 20, 5)
        assert callable(legacy_preexec)
        legacy_preexec()
    assert prctl_calls == [(sandbox._PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0)]
    assert setrlimit_calls == [
        (resource.RLIMIT_AS, (256 << 20, 256 << 20)),
        (resource.RLIMIT_CPU, (5, 6)),
        (resource.RLIMIT_CORE, (0, 0)),
    ]
    assert getrlimit_calls == []

    # Verify legacy contained_popen does NOT rewrite _render_child.py or tesseract commands.
    popen_calls: list[tuple[object, dict]] = []
    with monkeypatch.context() as mp:
        mp.setattr(sandbox.subprocess, "Popen", lambda cmd, **kw: (popen_calls.append((cmd, kw)), SimpleNamespace())[1])
        render_cmd = [sys.executable, "-I", "/path/to/_render_child.py"]
        tess_cmd = ["tesseract", "stdin", "stdout"]
        sandbox.contained_popen(render_cmd, as_bytes=256 << 20, cpu_seconds=5)
        sandbox.contained_popen(tess_cmd, as_bytes=256 << 20, cpu_seconds=5)
    assert popen_calls[0][0] == render_cmd
    assert popen_calls[1][0] == tess_cmd
    for _, kw in popen_calls:
        assert kw["close_fds"] is True
        assert kw["shell"] is False
        assert callable(kw["preexec_fn"])
        assert kw["env"] == sandbox.child_env()

    # Real legacy contained_popen child applies RLIMIT_AS/RLIMIT_CPU/RLIMIT_CORE cleanly.
    real_child = sandbox.contained_popen(
        [
            sys.executable, "-I", "-c",
            "import json, resource; print(json.dumps({"
            "'as': list(resource.getrlimit(resource.RLIMIT_AS)),"
            "'cpu': list(resource.getrlimit(resource.RLIMIT_CPU)),"
            "'core': list(resource.getrlimit(resource.RLIMIT_CORE)),"
            "}))",
        ],
        as_bytes=512 << 20,
        cpu_seconds=7,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    out, err = real_child.communicate(timeout=10)
    assert real_child.returncode == 0, err
    limits = json.loads(out.strip())
    assert limits["as"] == [512 << 20, 512 << 20]
    assert limits["cpu"] == [7, 8]
    assert limits["core"] == [0, 0]

    # Legacy kill_and_reap: does NOT record sticky scan fault, preserves non-OSError propagation.
    class _LegacyFakeProc:
        def __init__(self, *, kill_exc=None, wait_exc=None):
            self.stdin = self.stdout = self.stderr = None
            self._kill_exc = kill_exc
            self._wait_exc = wait_exc

        def poll(self):
            return None

        def kill(self):
            if self._kill_exc is not None:
                raise self._kill_exc

        def wait(self, timeout=None):
            if self._wait_exc is not None:
                raise self._wait_exc
            return 0

    sandbox.kill_and_reap(_LegacyFakeProc(kill_exc=PermissionError(errno.EPERM, "denied"), wait_exc=subprocess.TimeoutExpired("x", 1)))
    assert sandbox.get_native_reap_fault() is None
    with pytest.raises(RuntimeError, match="boom"):
        sandbox.kill_and_reap(_LegacyFakeProc(kill_exc=RuntimeError("boom")))
    assert sandbox.get_native_reap_fault() is None

    # 3. Contrast: opting in via configure_scan_worker_runtime enables PR_SET_DUMPABLE, RLIMIT_CORE read-back, and cmd rewrite.
    prctl_scan: list[tuple[int, ...]] = []
    getrlimit_scan: list[int] = []
    popen_scan: list[tuple[object, dict]] = []
    sandbox.configure_scan_worker_runtime(
        temp_root=str(tmp_path),
        pdfium_python="/pinned/pdfium-py",
        tesseract_binary="/pinned/tesseract",
    )
    try:
        with monkeypatch.context() as mp:
            mp.setattr(sandbox, "_prctl", lambda *a: (prctl_scan.append(tuple(int(x) for x in a)), 0)[1])
            mp.setattr(sandbox.os, "getppid", lambda: os.getpid())
            mp.setattr(sandbox.resource, "setrlimit", lambda rl, lim: None)
            mp.setattr(sandbox.resource, "getrlimit", lambda rl: (getrlimit_scan.append(rl), (0, 0))[1])
            scan_preexec = sandbox.make_preexec(256 << 20, 5)
            assert callable(scan_preexec)
            scan_preexec()
        assert prctl_scan == [
            (sandbox._PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0),
            (sandbox._PR_SET_DUMPABLE, 0, 0, 0, 0),
        ]
        assert getrlimit_scan == [resource.RLIMIT_CORE]

        with monkeypatch.context() as mp:
            mp.setattr(sandbox.subprocess, "Popen", lambda cmd, **kw: (popen_scan.append((cmd, kw)), SimpleNamespace())[1])
            sandbox.contained_popen([sys.executable, "-I", "/path/to/_render_child.py"], as_bytes=256 << 20, cpu_seconds=5)
            sandbox.contained_popen(["tesseract", "stdin", "stdout"], as_bytes=256 << 20, cpu_seconds=5)
        assert popen_scan[0][0] == ["/pinned/pdfium-py", "-I", "/path/to/_render_child.py"]
        assert popen_scan[1][0] == ["/pinned/tesseract", "stdin", "stdout"]
    finally:
        sandbox.reset_scan_worker_runtime()


# ── 12. Round-2 independent review regressions (Findings 1-10) ───────────────


@pytest.mark.skipif(not _IS_LINUX, reason="Linux Round-2 Finding 1 regression")
def test_r2_f1_high_fds_and_monitor_exception_never_abandon_child(tmp_path, tmpfs_root):
    # Subcase A: High FDs (> 1023) must not crash select() or abandon child.
    entry_ok = tmp_path / "f1_ok.py"
    entry_ok.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 2}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )
    spawned_a: list[int] = []
    real_spawn = os.posix_spawn

    def _track_a(*a, **kw):
        p = real_spawn(*a, **kw)
        spawned_a.append(p)
        return p

    mgr_a = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(posix_spawn=_track_a))
    mgr_a._startup_for_test(run_probe=False)
    filler_fds: list[int] = []
    try:
        dn = os.open(os.devnull, os.O_RDONLY | os.O_CLOEXEC)
        filler_fds.append(dn)
        while filler_fds[-1] <= 1030:
            filler_fds.append(os.dup(dn))
        res = mgr_a._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
        assert res.payload == {"page_count": 2}
        assert mgr_a.is_open
        assert mgr_a.reserved_bytes == 0
        assert sorted(p.name for p in tmpfs_root.iterdir()) == [".scan_ocr_root.lock"]
        _assert_all_shared_slots_free()
    finally:
        for fd in filler_fds:
            try:
                os.close(fd)
            except OSError:
                pass
        for p in spawned_a:
            try:
                os.kill(p, signal.SIGKILL)
                os.waitpid(p, os.WNOHANG)
            except OSError:
                pass
        mgr_a.shutdown()

    # Subcase B: Injected monitor exception after READY must stop/reap child, latch & quarantine scratch.
    root_b = _make_private_tmpfs_root("cdiff-r2-f1b-")
    spawned_b: list[int] = []
    try:
        hold_fifo = tmp_path / "f1b_hold.fifo"
        os.mkfifo(hold_fifo, 0o600)
        entry_hold = tmp_path / "f1b_hold.py"
        entry_hold.write_text(
            "import os\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            f"fd = os.open({str(hold_fifo)!r}, os.O_RDONLY); os.read(fd, 1)\n",
            encoding="utf-8",
        )

        def _track_b(*a, **kw):
            p = real_spawn(*a, **kw)
            spawned_b.append(p)
            return p

        def _boom_on_poll(wpid: int, census: GroupCensus) -> None:
            raise RuntimeError("injected monitor boom")

        mgr_b = _new_mgr(environ=_make_env(root_b), ops=OsOps(posix_spawn=_track_b))
        mgr_b._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr_b._run_job_for_test("intake_count", {}, worker_entry=str(entry_hold), on_poll=_boom_on_poll)
            assert spawned_b, "child must have spawned"
            assert not os.path.exists(f"/proc/{spawned_b[-1]}"), "abandoned child still alive!"
            assert mgr_b.is_latched
            expected_res = SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
            assert mgr_b.quarantined_bytes == expected_res
            assert mgr_b.reserved_bytes == expected_res
            _assert_all_shared_slots_free()
        finally:
            for p in spawned_b:
                try:
                    os.kill(p, signal.SIGKILL)
                    os.waitpid(p, os.WNOHANG)
                except OSError:
                    pass
            mgr_b.shutdown()
    finally:
        _cleanup_tree(root_b)

    # Subcase C: Injected exception inside stop/verify retains shared slot and latches; bad timeout does not leak permits.
    root_c = _make_private_tmpfs_root("cdiff-r2-f1c-")
    spawned_c: list[int] = []
    try:
        def _track_c(*a, **kw):
            p = real_spawn(*a, **kw)
            spawned_c.append(p)
            return p

        def _boom_waitpid(pid: int, flags: int):
            raise RuntimeError("waitpid exploded")

        mgr_c = _new_mgr(
            environ=_make_env(root_c),
            ops=OsOps(posix_spawn=_track_c, waitpid=_boom_waitpid),
        )
        mgr_c._startup_for_test(run_probe=False)
        try:
            with pytest.raises((ValueError, TypeError)):
                mgr_c.run_job("intake_count", {}, timeout_s="not-a-float")  # type: ignore[arg-type]
            _assert_all_shared_slots_free()

            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr_c._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
            assert mgr_c.is_latched
            # Unverified death must RETAIN one shared SEC15B slot!
            assert worker.worker_slots.acquire(blocking=False) is True
            assert worker.worker_slots.acquire(blocking=False) is False
            worker.worker_slots.release()
        finally:
            for p in spawned_c:
                try:
                    os.kill(p, signal.SIGKILL)
                    os.waitpid(p, os.WNOHANG)
                except OSError:
                    pass
            mgr_c.shutdown()
    finally:
        _cleanup_tree(root_c)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux Round-2 Finding 2 regression")
def test_r2_f2_helper_death_after_reply_blocks_ready_and_distinguishes_undispatched(tmp_path, tmpfs_root):
    # Variant 6 (R1.2): Creating owner alone writes READY; owner death after spawn blocks READY and
    # latches owner_dead; predispatch rejection certifies no child without retaining an extra slot.
    marker = tmp_path / "post_ready_marker"
    tid_file = tmp_path / "owner_tid"
    entry = tmp_path / "f2_child.py"
    entry.write_text(
        "import json, os, select, sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "from app.core.scan_ocr_config import set_parent_death_sigkill\n"
        "expected_ppid, job_dir = int(sys.argv[1]), sys.argv[2]\n"
        f"otid = int(open({str(tid_file)!r}).read().strip())\n"
        "task_path = f'/proc/{expected_ppid}/task/{otid}'\n"
        "while os.path.exists(task_path):\n"
        "    select.poll().poll(5)\n"
        "assert set_parent_death_sigkill(expected_ppid), 'ppid still matches API process'\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "p = select.poll(); p.register(4, select.POLLIN)\n"
        "ev = p.poll(200)\n"
        "b = os.read(4, 1) if ev else b''\n"
        "os.close(4)\n"
        "if b == b'R':\n"
        f"    open({str(marker)!r}, 'w').write('READY_RECEIVED')\n"
        "    with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "    with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )

    spawned: list[int] = []
    real_spawn = os.posix_spawn

    def _capture_spawn(*a, **kw):
        tid_file.write_text(str(threading.get_native_id()), encoding="utf-8")
        p = real_spawn(*a, **kw)
        spawned.append(p)
        return p

    def _kill_owner_after_spawn(site: str) -> None:
        if site == "job_after_spawn_store":
            raise SystemExit(1)

    mgr = _new_mgr(
        environ=_make_env(tmpfs_root),
        ops=OsOps(posix_spawn=_capture_spawn, fault_hook=_kill_owner_after_spawn),
    )
    mgr._startup_for_test(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc_a:
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry))
        assert exc_a.value.reason == "owner_dead"
        assert mgr.is_latched
        assert mgr.host_diagnostics["owner_dead"] is True
        assert spawned
        # Wait for test child to exit on its short READY poll without ever receiving READY.
        assert _wait_for_condition(lambda: os.waitpid(spawned[-1], os.WNOHANG)[0] == spawned[-1], timeout_s=5.0)
        assert not marker.exists(), "Document-bearing READY must NOT be released after creating owner death!"

        # Next request immediately fails closed with 503 owner_dead and does NOT retain an extra slot.
        assert worker.worker_slots.acquire(blocking=False) is True  # 1 of 2 slots still free
        worker.worker_slots.release()
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc_next:
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry))
        assert exc_next.value.reason == "owner_dead"
        assert worker.worker_slots.acquire(blocking=False) is True
        worker.worker_slots.release()
    finally:
        for p in spawned:
            try:
                os.kill(p, signal.SIGKILL)
                os.waitpid(p, os.WNOHANG)
            except OSError:
                pass
        mgr.shutdown(timeout_s=0.1)

    # Subcase B: Predispatch rejection certifies no child and releases the shared SEC15B slot.
    worker.worker_slots = threading.BoundedSemaphore(config.MAX_ACTIVE_WORKERS)
    root_b = _make_private_tmpfs_root("cdiff-r2-f2b-")
    try:
        def _fail_before_dispatch(site: str) -> None:
            if site == "job_before_dispatch_decision":
                raise RuntimeError("predispatch_refusal")

        mgr_b = _new_mgr(environ=_make_env(root_b), ops=OsOps(fault_hook=_fail_before_dispatch))
        mgr_b._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr_b.run_job("intake_count", {})
            assert mgr_b.is_latched
            _assert_all_shared_slots_free()
        finally:
            mgr_b.shutdown()
    finally:
        _cleanup_tree(root_b)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux Round-2 Finding 3 regression")
def test_r2_f3_shutdown_retains_lock_until_owner_finishes_and_duplicate_lifecycle_safe(tmp_path, tmpfs_root):
    # Subcase A: Delayed spawn PID during shutdown retains helper, root_fd and flock until owner completes.
    spawn_entered = threading.Event()
    release_spawn = threading.Event()
    real_spawn = os.posix_spawn
    spawned: list[int] = []

    def _delayed_spawn(*a, **kw):
        spawn_entered.set()
        release_spawn.wait(timeout=10.0)
        p = real_spawn(*a, **kw)
        spawned.append(p)
        return p

    entry = tmp_path / "f3_ok.py"
    entry.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "b = os.read(4, 1); os.close(4)\n"
        "if b == b'R':\n"
        "    job_dir = sys.argv[2]\n"
        "    with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "    with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )

    mgr = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(posix_spawn=_delayed_spawn))
    mgr._startup_for_test(run_probe=False)
    job_q: queue.Queue = queue.Queue()
    try:
        t = threading.Thread(
            target=lambda: job_q.put(_capture_exc(mgr._run_job_for_test, "intake_count", {}, worker_entry=str(entry))),
            daemon=True,
        )
        t.start()
        assert spawn_entered.wait(timeout=5.0)

        # Call shutdown with short bounded timeout while owner is still waiting on delayed spawn reply.
        mgr.shutdown(timeout_s=0.1)  # type: ignore[call-arg]
        assert mgr.shutdown_pending is True  # type: ignore[attr-defined]
        assert not mgr.is_open

        # Another open description MUST NOT be able to acquire flock while owner is still unfinished!
        probe_fd = os.open(tmpfs_root / ".scan_ocr_root.lock", os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(probe_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(probe_fd)

        # Now release spawn reply -> owner receives real PID, stops/verifies child with valid root_fd, finishes cleanly!
        release_spawn.set()
        t.join(timeout=10.0)
        res = job_q.get(timeout=2.0)
        assert isinstance(res, ScanOCRCancelledError), f"expected clean cancel after shutdown, got {res!r}"
        assert spawned and not os.path.exists(f"/proc/{spawned[-1]}")
        assert not mgr.is_latched
        assert mgr.shutdown_pending is False  # type: ignore[attr-defined]
        assert sorted(p.name for p in tmpfs_root.iterdir()) == [".scan_ocr_root.lock"]
        _assert_all_shared_slots_free()

        # After owner finished, the deferred shutdown MUST have released the flock!
        probe_fd2 = os.open(tmpfs_root / ".scan_ocr_root.lock", os.O_RDWR)
        try:
            fcntl.flock(probe_fd2, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(probe_fd2, fcntl.LOCK_UN)
        finally:
            os.close(probe_fd2)
    finally:
        release_spawn.set()
        for p in spawned:
            try:
                os.kill(p, signal.SIGKILL)
                os.waitpid(p, os.WNOHANG)
            except OSError:
                pass
        mgr.shutdown()

    # Subcase B: Duplicate startup() and duplicate shutdown() are lifecycle-safe and leak no FDs.
    root_b = _make_private_tmpfs_root("cdiff-r2-f3b-")
    try:
        mgr_b = _new_mgr(environ=_make_env(root_b))
        mgr_b._startup_for_test(run_probe=False)
        try:
            fds_before = len(os.listdir("/proc/self/fd"))
            mgr_b._startup_for_test(run_probe=False)
            assert mgr_b.is_open
            fds_after = len(os.listdir("/proc/self/fd"))
            assert fds_after == fds_before
            res_b = mgr_b._run_job_for_test("intake_count", {}, worker_entry=str(entry))
            assert res_b.payload == {"page_count": 1}
        finally:
            mgr_b.shutdown()
            mgr_b.shutdown()  # duplicate shutdown safe
    finally:
        _cleanup_tree(root_b)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux Round-2 Finding 4 regression")
def test_r2_f4_partial_staging_enospc_cleaned_and_ambiguous_quarantined(tmp_path, tmpfs_root, monkeypatch):
    from app.core import scan_ocr_worker

    real_write = os.write
    fail_active = {"on": True}

    def _enospc_after_10(fd: int, data: bytes | memoryview) -> int:
        if fail_active["on"] and len(data) > 10:
            real_write(fd, bytes(data)[:10])
            raise OSError(errno.ENOSPC, "No space left on device")
        return real_write(fd, data)

    # Subcase A: ENOSPC after 10 real manifest bytes twice in succession cleans partial dirs & stays Open.
    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    mgr._startup_for_test(run_probe=False)
    try:
        with monkeypatch.context() as mp:
            mp.setattr(scan_ocr_worker.os, "write", _enospc_after_10)
            for _ in range(2):
                with pytest.raises(ScanOCRStorageQuotaError) as exc:
                    mgr.run_job("intake_count", {})
                assert exc.value.status_code == 429
                assert mgr.is_open
                assert mgr.reserved_bytes == 0
                assert mgr.quarantined_bytes == 0
                assert sorted(p.name for p in tmpfs_root.iterdir()) == [".scan_ocr_root.lock"]
                _assert_all_shared_slots_free()
    finally:
        mgr.shutdown()

    # Subcase B: ENOSPC after 10 manifest bytes + cleanup failure latches & reclassifies charge in place.
    root_b = _make_private_tmpfs_root("cdiff-r2-f4b-")
    try:
        def _ebusy_unlink(name, *, dir_fd=None):
            raise OSError(errno.EBUSY, "Device or resource busy")

        mgr_b = _new_mgr(environ=_make_env(root_b), ops=OsOps(unlink=_ebusy_unlink))
        mgr_b._startup_for_test(run_probe=False)
        try:
            with monkeypatch.context() as mp:
                mp.setattr(scan_ocr_worker.os, "write", _enospc_after_10)
                with pytest.raises(ScanOCRContainmentUnavailableError):
                    mgr_b.run_job("intake_count", {})
            assert mgr_b.is_latched
            expected_res = SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
            assert mgr_b.quarantined_bytes == expected_res
            assert mgr_b.reserved_bytes == expected_res
            _assert_all_shared_slots_free()  # no child created
        finally:
            mgr_b.shutdown()
    finally:
        _cleanup_tree(root_b)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux Round-2 Finding 5 regression")
def test_r2_f5_rmdir_directory_swap_detected_and_latches(tmp_path):
    root = _make_private_tmpfs_root("cdiff-r2-f5-")
    aux = _make_private_tmpfs_root("cdiff-r2-f5-aux-")
    try:
        entry = tmp_path / "f5_ok.py"
        entry.write_text(
            "import json, os, sys\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "job_dir = sys.argv[2]\n"
            "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
            "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
            encoding="utf-8",
        )
        moved_dir = aux / "relocated_orig_job_dir"
        real_rmdir = os.rmdir

        def _swap_before_rmdir(name, *, dir_fd=None):
            orig = root / name
            os.rename(orig, moved_dir)
            os.mkdir(orig, 0o700)
            real_rmdir(name, dir_fd=dir_fd)

        mgr = _new_mgr(environ=_make_env(root), ops=OsOps(rmdir=_swap_before_rmdir))
        mgr._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc:
                mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry))
            assert exc.value.reason == "post_rmdir_link_survived"
            assert mgr.is_latched
            assert moved_dir.exists() and moved_dir.is_dir()
            expected_res = SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
            assert mgr.quarantined_bytes == expected_res
            assert mgr.reserved_bytes == expected_res
            _assert_all_shared_slots_free()
        finally:
            mgr.shutdown()
    finally:
        _cleanup_tree(root)
        _cleanup_tree(aux)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux Round-2 Finding 6 regression")
def test_r2_f6_procfs_overmount_omitted_census_and_startup_probe_exact_child(tmp_path, tmpfs_root):
    # Subcase A: Non-proc overmount at /proc and non-root bind mount must be rejected.
    pst = os.stat("/proc")
    maj_min = f"{os.major(pst.st_dev)}:{os.minor(pst.st_dev)}"
    real_mnt_id = None
    pfd = os.open("/proc", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for line in Path(f"/proc/self/fdinfo/{pfd}").read_text(encoding="ascii").splitlines():
            if line.startswith("mnt_id:"):
                real_mnt_id = int(line.split(":", 1)[1].strip())
    finally:
        os.close(pfd)
    assert real_mnt_id is not None

    overmount_mi = tmp_path / "mi_overmount"
    overmount_mi.write_text(
        f"{real_mnt_id} 1 {maj_min} / /proc rw,nosuid,nodev,noexec - proc proc rw\n"
        f"{real_mnt_id + 1} {real_mnt_id} 0:99 / /proc rw - tmpfs tmpfs rw\n",
        encoding="utf-8",
    )
    ok_ov, reason_ov = verify_procfs_mount(str(overmount_mi))
    assert not ok_ov and reason_ov in ("procfs_overmounted", "procfs_mount_id_mismatch")

    subroot_mi = tmp_path / "mi_subroot"
    subroot_mi.write_text(
        f"{real_mnt_id} 1 {maj_min} /sub /proc rw,nosuid,nodev,noexec - proc proc rw\n",
        encoding="utf-8",
    )
    ok_sub, reason_sub = verify_procfs_mount(str(subroot_mi))
    assert not ok_sub and reason_sub == "procfs_not_root"

    # Subcase B: Filtering numeric enumeration to hide live child after leader exits 0 must fail closed!
    child_pid_file = tmp_path / "f6_child_pid"
    hold_fifo = tmp_path / "f6_hold.fifo"
    go_fifo = tmp_path / "f6_go.fifo"
    os.mkfifo(hold_fifo, 0o600)
    os.mkfifo(go_fifo, 0o600)
    hide_state = {"child_pid": None, "saw_both": False}
    real_list = os.listdir

    def _filtered_list() -> list[str]:
        entries = real_list("/proc")
        if hide_state["saw_both"] and hide_state["child_pid"] is not None:
            return [e for e in entries if e != str(hide_state["child_pid"])]
        return entries

    child_cmd = f"import os; fd=os.open({json.dumps(str(hold_fifo))}, os.O_RDONLY); os.read(fd, 1)"
    entry_spawn_sync = tmp_path / "f6_leader_sync.py"
    entry_spawn_sync.write_text(
        "import json, os, subprocess, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        f"c = subprocess.Popen([sys.executable, '-I', '-c', {child_cmd!r}])\n"
        f"with open({str(child_pid_file)!r}, 'w') as pf: pf.write(str(c.pid))\n"
        f"gf = os.open({str(go_fifo)!r}, os.O_RDONLY); os.read(gf, 1); os.close(gf)\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n"
        "os._exit(0)\n",
        encoding="utf-8",
    )

    def _on_poll_f6(wpid: int, census: GroupCensus) -> None:
        if not hide_state["saw_both"] and child_pid_file.exists():
            txt = child_pid_file.read_text(encoding="ascii").strip()
            if txt.isdigit():
                cpid = int(txt)
                if cpid in census.live_members:
                    hide_state["child_pid"] = cpid
                    hide_state["saw_both"] = True
                    gfd = _open_fifo_bounded(go_fifo, os.O_WRONLY, timeout_s=5.0)
                    os.write(gfd, b"G")
                    os.close(gfd)

    mgr_b = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(list_proc=_filtered_list))
    mgr_b._startup_for_test(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc_f6:
            mgr_b._run_job_for_test("intake_count", {}, worker_entry=str(entry_spawn_sync), on_poll=_on_poll_f6)
        assert exc_f6.value.reason == "census_omitted_group_member"
        assert mgr_b.is_latched
        # Must NOT have released both slots (F13 retains shared slot!).
        assert worker.worker_slots.acquire(blocking=False) is True
        assert worker.worker_slots.acquire(blocking=False) is False
        worker.worker_slots.release()
    finally:
        if hide_state["child_pid"] is not None:
            try:
                os.kill(hide_state["child_pid"], signal.SIGKILL)
            except OSError:
                pass
        mgr_b.shutdown()

    # Subcase C: Direct census missing unreaped leader must fail closed.
    c_miss = census_process_group(
        100, 100, leader_terminal=True,
        ops=OsOps(list_proc=lambda: ["self"], read_proc_stat=lambda p: ""),
    )
    assert not c_miss.ok and c_miss.error == "unreaped_leader_missing"

    # Subcase D: Startup probe refuses a second live group member whose PID does NOT match status.json child_pid.
    root_probe = _make_private_tmpfs_root("cdiff-r2-f6-probe-")
    try:
        from app.core import scan_ocr_worker as _sow

        orig_read_pinned = _sow._read_pinned_bounded

        def _fake_wrong_child_pid(scratch, name, cap):
            if name == "status.json":
                return json.dumps({"ok": True, "child_pid": 99999998}).encode("utf-8"), None
            return orig_read_pinned(scratch, name, cap)

        clock_p = _FakeClock()
        poll_count = {"n": 0}
        real_census = census_process_group

        def _advance_census(pgid, leader_pid, *, leader_terminal, ops):
            res = real_census(pgid, leader_pid, leader_terminal=leader_terminal, ops=ops)
            if not leader_terminal and len(res.live_members) >= 2:
                poll_count["n"] += 1
                if poll_count["n"] >= 3:
                    clock_p.advance(5.0)
            return res

        mgr_p = _new_mgr(
            environ=_make_env(root_probe),
            ops=OsOps(monotonic=clock_p.monotonic, census_group=_advance_census),
        )
        orig_fn = _sow._read_pinned_bounded
        _sow._read_pinned_bounded = _fake_wrong_child_pid
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc_p:
                mgr_p.startup()
            assert exc_p.value.reason == "startup_probe_failed"
            assert mgr_p.is_latched
        finally:
            _sow._read_pinned_bounded = orig_fn
            mgr_p.shutdown()
    finally:
        _cleanup_tree(root_probe)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux Round-2 Finding 7 regression")
def test_r2_f7_stop_deadline_after_reap_and_absolute_worker_deadline(tmp_path, tmpfs_root):
    # Subcase A: Advancing monotonic clock by 1.1s inside final waitpid (while 30s job budget still has time)
    # must fail F13 (503, Latched, output suppressed, slot & charge retained).
    entry_ok = tmp_path / "f7_ok.py"
    entry_ok.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )
    clock = _FakeClock()
    real_waitpid = os.waitpid

    def _slow_reap(pid: int, flags: int):
        res = real_waitpid(pid, flags)
        clock.advance(STOP_VERIFY_TIMEOUT_SECONDS + 0.1)
        return res

    mgr = _new_mgr(
        environ=_make_env(tmpfs_root),
        ops=OsOps(monotonic=clock.monotonic, waitpid=_slow_reap),
    )
    mgr._startup_for_test(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError):
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
        assert mgr.is_latched
        expected_res = SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
        assert mgr.quarantined_bytes == expected_res
        assert mgr.reserved_bytes == expected_res
        # Late reap is F13 -> retains one shared SEC15B slot!
        assert worker.worker_slots.acquire(blocking=False) is True
        assert worker.worker_slots.acquire(blocking=False) is False
        worker.worker_slots.release()
    finally:
        mgr.shutdown()

    # Subcase B: Manifest carries absolute monotonic deadlines (no duration reset after spawn/BOOT).
    root_b = _make_private_tmpfs_root("cdiff-r2-f7b-")
    try:
        manifest_dump = tmp_path / "f7_manifest.json"
        entry_m = tmp_path / "f7_manifest.py"
        entry_m.write_text(
            "import json, os, sys\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "job_dir = sys.argv[2]\n"
            f"open({str(manifest_dump)!r}, 'wb').write(open(os.path.join(job_dir, 'manifest.json'), 'rb').read())\n"
            "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
            "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
            encoding="utf-8",
        )
        mgr_b = _new_mgr(environ=_make_env(root_b))
        mgr_b._startup_for_test(run_probe=False)
        try:
            t0 = time.monotonic()
            mgr_b._run_job_for_test("intake_count", {}, timeout_s=15.0, worker_entry=str(entry_m))
            t1 = time.monotonic()
            m = json.loads(manifest_dump.read_text(encoding="utf-8"))
            assert "deadline_monotonic" in m and "recognition_deadline_monotonic" in m
            assert t0 + 14.5 <= m["deadline_monotonic"] <= t1 + 15.0
            assert m["recognition_deadline_monotonic"] <= m["deadline_monotonic"] - config.OCR_RESERVE_SECONDS + 1e-6
        finally:
            mgr_b.shutdown()
    finally:
        _cleanup_tree(root_b)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux Round-2 Finding 8 regression")
def test_r2_f8_malformed_typed_artifacts_and_empty_status_rejected_in_finish(tmp_path, tmpfs_root):
    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    mgr._startup_for_test(run_probe=False)
    try:
        def _write_case(name: str, res_json: str, status_json: str | None) -> Path:
            p = tmp_path / f"f8_{name}.py"
            st_line = (
                f"with open(os.path.join(job_dir, 'status.json'), 'w') as sf: sf.write({status_json!r})\n"
                if status_json is not None else ""
            )
            p.write_text(
                "import os, sys\n"
                "os.write(3, b'BOOT\\n'); os.close(3)\n"
                "assert os.read(4, 1) == b'R'; os.close(4)\n"
                "job_dir = sys.argv[2]\n"
                f"with open(os.path.join(job_dir, 'result.json'), 'w') as rf: rf.write({res_json!r})\n"
                + st_line,
                encoding="utf-8",
            )
            return p

        # 1. Reviewer's exact probe: `[]` in intake result + empty status on exit 0 -> MUST fail 500!
        with pytest.raises(worker.WorkerCrashedError):
            mgr._run_job_for_test("intake_count", {}, worker_entry=str(_write_case("list_empty_st", "[]", None)))

        # 2. Negative, zero, bool, over-limit, extra-key intake_count -> ALL rejected in finish!
        for idx, bad_res in enumerate([
            json.dumps({"page_count": -1}),
            json.dumps({"page_count": 0}),
            json.dumps({"page_count": True}),
            json.dumps({"page_count": config.MAX_PDF_PAGES + 1}),
            json.dumps({"page_count": 1, "extra": 1}),
            json.dumps({"page_count": 1}),  # paired with status ok=False below
        ]):
            st = json.dumps({"ok": False}) if idx == 5 else json.dumps({"ok": True})
            with pytest.raises(worker.WorkerCrashedError):
                mgr._run_job_for_test("intake_count", {}, worker_entry=str(_write_case(f"intake_{idx}", bad_res, st)))

        # 3. Malformed page_recognize_force (wrong page, bad bbox length/inversion, >3 readings, verified=True).
        valid_page = {
            "page": 2, "width": 540.0, "height": 200.0, "rotation": 0, "source": "OCR", "text": "OK",
            "lines": [{
                "text": "OK", "bbox": [10.0, 10.0, 50.0, 30.0],
                "words": [{
                    "text": "OK", "bbox": [10.0, 10.0, 50.0, 30.0], "conf": 95.0,
                    "source": "OCR", "critical": None, "verified": False,
                    "readings": [{"text": "OK", "conf": 95.0, "config": "dpi=300"}],
                }],
            }],
            "warnings": [],
        }
        bad_pages = [
            {**valid_page, "page": 1},  # wrong selected page
            {**valid_page, "width": -10.0},  # non-positive width
            {**valid_page, "lines": [{**valid_page["lines"][0], "bbox": [10.0, 10.0, 50.0]}]},  # truncated bbox
            {**valid_page, "lines": [{**valid_page["lines"][0], "bbox": [50.0, 10.0, 10.0, 30.0]}]},  # inverted bbox
            {**valid_page, "lines": [{**valid_page["lines"][0], "words": [{**valid_page["lines"][0]["words"][0], "verified": True}]}]},
            {**valid_page, "lines": [{**valid_page["lines"][0], "words": [{**valid_page["lines"][0]["words"][0], "readings": [{"text": "a", "conf": 1.0, "config": "c"}] * 4}]}]},
        ]
        for idx, bp in enumerate(bad_pages):
            with pytest.raises(worker.WorkerCrashedError):
                mgr._run_job_for_test(
                    "page_recognize_force", {"source_path": "/unused.pdf", "page": 2, "lang": "eng"},
                    worker_entry=str(_write_case(f"force_{idx}", json.dumps(bp), json.dumps({"ok": True}))),
                )

        assert mgr.is_open
        _assert_all_shared_slots_free()
    finally:
        mgr.shutdown()


@pytest.mark.skipif(not _IS_LINUX, reason="Linux Round-2 Finding 9 regression")
def test_r2_f9_allocator_limit_memory_error_maps_to_sec15b_422(tmp_path, tmpfs_root):
    # Exercise the ACTUAL production _worker_entry_main under real kernel RLIMIT_AS.
    def _make_prod_oom_entry(mode: str) -> Path:
        p = tmp_path / f"f9_prod_{mode}.py"
        if mode == "real_2gib":
            body = "    _ = bytearray(2 * 1024 * 1024 * 1024)\n    return b'{\"page_count\":1}'\n"
        elif mode == "wrapped":
            body = "    try:\n        raise MemoryError('inner oom')\n    except MemoryError as e:\n        raise RuntimeError('wrapped') from e\n"
        elif mode == "enomem":
            body = "    raise OSError(errno.ENOMEM, 'Cannot allocate memory')\n"
        else:
            body = "    from app.extractors.ocr import sandbox\n    sandbox.record_native_reap_fault('injected_reap_fault')\n    raise MemoryError('oom after reap fault')\n"
        p.write_text(
            "import errno, sys\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "import app.core.scan_ocr_jobs as jobs\n"
            "from app.core.scan_ocr_worker import _worker_entry_main\n"
            "def _fake_exec(*a, **kw):\n"
            + body
            + "jobs.execute_scan_worker_job = _fake_exec\n"
            "raise SystemExit(_worker_entry_main(sys.argv))\n",
            encoding="utf-8",
        )
        return p

    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    mgr._startup_for_test(run_probe=False)
    try:
        for mode in ("real_2gib", "wrapped", "enomem"):
            with pytest.raises(worker.PDFResourceLimitError):
                mgr._run_job_for_test("intake_count", {}, worker_entry=str(_make_prod_oom_entry(mode)))
            assert mgr.is_open
            assert mgr.reserved_bytes == 0
            assert sorted(p.name for p in tmpfs_root.iterdir()) == [".scan_ocr_root.lock"]
            _assert_all_shared_slots_free()

        # Sticky native reap fault MUST take precedence over MemoryError!
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc_f13:
            mgr._run_job_for_test(
                "page_recognize_force", {"source_path": "/unused.pdf", "page": 1, "lang": "eng"},
                worker_entry=str(_make_prod_oom_entry("sticky_precedence")),
            )
        assert exc_f13.value.reason == "native_reap_fault"
        assert mgr.is_latched
    finally:
        mgr.shutdown()


@pytest.mark.skipif(not _IS_LINUX or shutil.which("tesseract") is None, reason="Linux + Tesseract required")
def test_r2_f10_configured_private_tesseract_binary_and_missing_pinned_engine(tmp_path, monkeypatch):
    from app.core.scan_ocr_config import ScanOCREngineUnavailableError

    pdf_bytes = _make_disagreement_pdf()
    real_tess = shutil.which("tesseract")
    assert real_tess is not None

    # Subcase A: Private-dir configured executable NOT named "tesseract" passes preflight and is used for --list-langs & OCR.
    priv_bin_dir = _make_private_tmpfs_root("cdiff-r2-f10bin-")
    root_a = _make_private_tmpfs_root("cdiff-r2-f10a-")
    try:
        marker = priv_bin_dir / "custom_tess_invocations.log"
        custom_bin = priv_bin_dir / "private-ocr-engine"
        custom_bin.write_text(
            f"#!/bin/sh\necho \"$@\" >> \"{marker}\"\nexec \"{real_tess}\" \"$@\"\n",
            encoding="utf-8",
        )
        os.chmod(custom_bin, 0o700)

        mgr_a = _new_mgr(
            environ=_make_env(root_a, OCR_FIRST_CLASS_TESSERACT_BIN=str(custom_bin)),
        )
        mgr_a._startup_for_test(run_probe=False)
        try:
            with stage_scan_ocr_fixture(tmp_path, pdf_bytes) as source:
                page_res = off_main(recognize_scan_ocr_fixture, source, 2, manager=mgr_a.raw)
                # Also verify execute_scan_worker_job uses the absolute tesseract_binary directly even when PATH has no tesseract!
                from app.core.scan_ocr_jobs import execute_scan_worker_job
                from app.extractors.ocr import tesseract as _tess_mod

                _tess_mod.resolve_tesseract_binary.cache_clear()
                with monkeypatch.context() as mp:
                    mp.setattr(_tess_mod.shutil, "which", lambda name: None)
                    out_raw = execute_scan_worker_job(
                        "page_recognize_force",
                        {"source_path": str(source), "page": 2, "lang": "eng"},
                        worker_deadline=time.monotonic() + 20.0,
                        recognition_deadline=time.monotonic() + 15.0,
                        result_cap_bytes=SCAN_JOB_ENVELOPES["page_recognize_force"].result_cap_bytes,
                        tesseract_binary=str(custom_bin),
                    )
                assert "2471" in json.loads(out_raw.decode("utf-8"))["text"]
            assert page_res.page == 2 and "2471" in page_res.text
            assert marker.exists()
            log_text = marker.read_text(encoding="utf-8")
            assert "--list-langs" in log_text and "stdin" in log_text
            assert mgr_a.is_open
            _assert_all_shared_slots_free()
        finally:
            mgr_a.shutdown()
    finally:
        _cleanup_tree(root_a)
        _cleanup_tree(priv_bin_dir)

    # Subcase B: Missing pinned tesseract configuration -> explicit ScanOCREngineUnavailableError (never PATH fallback).
    root_b = _make_private_tmpfs_root("cdiff-r2-f10b-")
    try:
        with monkeypatch.context() as mp:
            mp.setattr("app.core.scan_ocr_config.shutil.which", lambda name: None)
            mgr_b = _new_mgr(environ=_make_env(root_b))
            mgr_b._startup_for_test(run_probe=False)
        try:
            with stage_scan_ocr_fixture(tmp_path, pdf_bytes) as source:
                with pytest.raises(ScanOCREngineUnavailableError) as exc_eng:
                    off_main(recognize_scan_ocr_fixture, source, 2, manager=mgr_b.raw)
            assert exc_eng.value.status_code == 503
            assert exc_eng.value.error_code == "OCR_ENGINE_UNAVAILABLE"
            assert mgr_b.is_open
            _assert_all_shared_slots_free()
        finally:
            mgr_b.shutdown()
    finally:
        _cleanup_tree(root_b)

    # Subcase C: World-writable /tmp executable or tessdata dir fails Local trust policy in preflight.
    root_c = _make_private_tmpfs_root("cdiff-r2-f10c-")
    try:
        tmp_exec = tmp_path / "untrusted_tess"
        tmp_exec.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        os.chmod(tmp_exec, 0o700)
        res_untrusted_bin = verify_local_host_contract(
            environ=_make_env(root_c, OCR_FIRST_CLASS_TESSERACT_BIN=str(tmp_exec)),
            apply_controls=False,
        )
        assert not res_untrusted_bin.ok and res_untrusted_bin.reason == "invalid_tesseract_command"

        tmp_td = tmp_path / "untrusted_tessdata"
        tmp_td.mkdir(mode=0o700)
        res_untrusted_td = verify_local_host_contract(
            environ=_make_env(root_c, OCR_FIRST_CLASS_TESSDATA_PREFIX=str(tmp_td)),
            apply_controls=False,
        )
        assert not res_untrusted_td.ok and res_untrusted_td.reason == "invalid_tessdata_prefix"
    finally:
        _cleanup_tree(root_c)



# ── 12. P2 ownership v3.1 failing-first contract tests ──────────────────────


def test_v31_ff_main_thread_guard_and_structure(tmpfs_root):
    from app.core import scan_ocr_worker as sow

    assert threading.current_thread() is threading.main_thread()
    # __init__ is explicitly allowed on the main thread.
    raw = ScanContainmentManager(environ=_make_env(tmpfs_root))
    assert not hasattr(sow, "_SpawnHelper")
    assert not hasattr(sow, "_SpawnCell")
    assert "__del__" not in ScanContainmentManager.__dict__

    tok = ScanCancelToken()
    assert "__slots__" in type(tok).__dict__
    assert not hasattr(tok, "_event")
    assert not hasattr(tok, "attach_wake_fd")
    assert not tok.is_cancelled()
    tok.cancel()  # Main-thread safe!
    assert tok.is_cancelled()

    for call in (
        lambda: sow.get_default_manager(),
        lambda: raw.startup(),
        lambda: raw.shutdown(),
        lambda: raw.run_job("intake_count", {}),
        lambda: raw.is_open,
        lambda: raw.is_latched,
        lambda: raw.shutdown_pending,
        lambda: raw.reserved_bytes,
        lambda: raw.reserved_inodes,
        lambda: raw.quarantined_bytes,
        lambda: raw.quarantined_inodes,
        lambda: raw.quarantine_records,
        lambda: raw.host_diagnostics,
    ):
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc:
            call()
        assert exc.value.status_code == 503
        assert exc.value.reason == "main_thread_facade"


@pytest.mark.skipif(not _IS_LINUX, reason="Linux glibc/sigaction ABI qualification")
def test_v31_ff_sigaction_abi_and_glibc_qualification():
    from app.core import scan_ocr_config as cfg

    ok_glibc, reason_glibc = cfg.check_glibc_version()
    assert ok_glibc and reason_glibc is None

    desc = cfg.get_qualified_sigaction_abi()
    assert desc is not None
    ok_abi, reason_abi = cfg.validate_sigaction_abi_descriptor(desc)
    assert ok_abi and reason_abi is None

    ok_sig, reason_sig = cfg.check_sigchld_disposition()
    assert ok_sig and reason_sig is None

    # Corrupted ABI descriptor must fail closed BEFORE issuing the FFI call.
    bad_desc = cfg.SigactionABIDescriptor(
        abi_version=999,
        machine=desc.machine,
        struct_type=desc.struct_type,
        expected_size=desc.expected_size + 8,
        expected_alignment=desc.expected_alignment,
        offset_handler=desc.offset_handler,
        offset_mask=desc.offset_mask,
        offset_flags=desc.offset_flags,
        offset_restorer=desc.offset_restorer,
        sa_nocldwait=desc.sa_nocldwait,
        sa_siginfo=desc.sa_siginfo,
        sig_ign=desc.sig_ign,
        sigchld=desc.sigchld,
    )
    ok_bad, reason_bad = cfg.check_sigchld_disposition(abi_descriptor=bad_desc)
    assert not ok_bad and reason_bad == "sigaction_abi_unqualified"


def test_v31_ff_r2_f6_strict_json_and_total_finite_number():
    from app.core import scan_ocr_config as cfg

    # Total _is_finite_number: no OverflowError on huge ints, rejects bool.
    assert cfg._is_finite_number(10**400) is False
    assert cfg._is_finite_number(-(10**400)) is False
    assert cfg._is_finite_number(True) is False
    assert cfg._is_finite_number(False) is False
    assert cfg._is_finite_number(float("nan")) is False
    assert cfg._is_finite_number(float("inf")) is False
    assert cfg._is_finite_number(42) is True
    assert cfg._is_finite_number(3.5) is True

    # Strict JSON parser rejects duplicates, huge int tokens, lone surrogates, deep nesting.
    for raw in (
        b'{"page_count": 1, "page_count": 2}',
        b'{"a": {"k": 1, "k": 2}}',
        b'{"page_count": ' + b"9" * 5000 + b"}",
        b'{"x": 1e999999}',
        b'{"k": "\\uD800"}',
        b'{"\\uD800": 1}',
        b'{"arr": ["\\uDC00"]}',
        b"[" * 40 + b"]" * 40,
    ):
        with pytest.raises(ValueError):
            cfg.parse_strict_json_bytes(raw)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux main-thread ASGI lifespan check")
def test_v31_ff_a01_main_thread_asgi_lifespan_and_route_offload(tmp_path, tmpfs_root):
    script = tmp_path / "ff_a01_asgi.py"
    script.write_text(
        "import asyncio, json, os, sys, threading\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "import httpx\n"
        "from fastapi.responses import JSONResponse\n"
        "from app.api.routes.scan_ocr import run_scan_facade\n"
        "from app.core.scan_ocr_worker import get_default_manager\n"
        "from app.main import app\n"
        "async def _run():\n"
        "    assert threading.current_thread() is threading.main_thread()\n"
        "    route_tids = []\n"
        "    async def _probe_route():\n"
        "        def _touch():\n"
        "            route_tids.append(threading.current_thread() is threading.main_thread())\n"
        "            mgr = get_default_manager()\n"
        "            return mgr.host_diagnostics\n"
        "        diag = await run_scan_facade(_touch)\n"
        "        return JSONResponse({'is_open': diag['is_open'], 'lifecycle': diag['lifecycle']})\n"
        "    app.add_api_route('/_test_v31_probe', _probe_route, methods=['GET'])\n"
        "    async with app.router.lifespan_context(app):\n"
        "        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as client:\n"
        "            resp = await client.get('/_test_v31_probe')\n"
        "            body = resp.json()\n"
        "    print(json.dumps({'status': resp.status_code, 'body': body, 'route_on_main': route_tids}))\n"
        "asyncio.run(_run())\n",
        encoding="utf-8",
    )
    env = dict(os.environ)
    env.update(_make_env(tmpfs_root))
    proc = subprocess.run([sys.executable, str(script)], env=env, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"stderr={proc.stderr!r} stdout={proc.stdout!r}"
    data = json.loads(proc.stdout.strip().splitlines()[-1])
    assert data["status"] == 200
    assert data["body"]["is_open"] is True
    assert data["body"]["lifecycle"] == "Open"
    assert data["route_on_main"] == [False]


@pytest.mark.skipif(not _IS_LINUX, reason="Linux v3.1 diagnostics & timeout validation")
def test_v31_ff_h3_diagnostics_timeout_validation_and_env_refresh(tmpfs_root, monkeypatch):
    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    diag0 = mgr.host_diagnostics
    for key in ("lifecycle", "epoch", "bootstrap_state", "first_fault", "owner_dead", "owner_join_pending", "diagnostics_stale"):
        assert key in diag0
    assert diag0["lifecycle"] == "Idle"
    assert diag0["owner_join_pending"] is False
    assert diag0["diagnostics_stale"] is False

    for bad_t in (True, False, -0.1, float("nan"), float("inf"), float("-inf"), "bad"):
        with pytest.raises(ValueError):
            mgr.shutdown(timeout_s=bad_t)  # type: ignore[arg-type]

    # environ=None refreshes os.environ across restarts.
    monkeypatch.delenv("OCR_FIRST_CLASS_ENABLED", raising=False)
    mgr_dyn = _new_mgr(environ=None)
    with pytest.raises(ScanOCRDisabledError):
        mgr_dyn.startup()
    for k, v in _make_env(tmpfs_root).items():
        monkeypatch.setenv(k, v)
    mgr_dyn._startup_for_test(run_probe=False)
    assert mgr_dyn.is_open
    assert mgr_dyn.shutdown() is True


# ── 13. P2 ownership v3.1 full acceptance suite (A01–A13) & fault injection ──


def _run_py_subprocess(tmp_path: Path, name: str, code: str, *, env: dict[str, str] | None = None, timeout_s: float = 30.0) -> dict:
    script = tmp_path / f"{name}.py"
    script.write_text(code, encoding="utf-8")
    run_env = dict(os.environ)
    if env:
        run_env.update(env)
    proc = subprocess.run(
        [sys.executable, str(script)],
        env=run_env,
        capture_output=True,
        text=True,
        timeout=timeout_s,
        check=False,
    )
    assert proc.returncode == 0, f"subprocess {name} exited {proc.returncode}\nstderr={proc.stderr}\nstdout={proc.stdout}"
    lines = [ln for ln in proc.stdout.splitlines() if ln.strip()]
    assert lines, f"subprocess {name} produced no JSON output; stderr={proc.stderr}"
    return json.loads(lines[-1])


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A01 main-thread ASGI harness")
def test_a01_main_thread_asgi_lifespan_route_offload_and_bypass_detection(tmp_path, tmpfs_root):
    pdf_path = tmp_path / "a01.pdf"
    pdf_path.write_bytes(_make_disagreement_pdf())
    code = (
        "import asyncio, json, os, sys, threading\n"
        "from pathlib import Path\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "import httpx\n"
        "from fastapi.responses import JSONResponse\n"
        "import app.main as main_mod\n"
        "from app.api.routes.scan_ocr import run_scan_facade\n"
        "from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError, StartupGrant\n"
        "from app.core.scan_ocr_jobs import count_scan_ocr_fixture\n"
        "from app.core.scan_ocr_worker import _anchor_count, get_default_manager\n"
        "tids = {'start_on_main': [], 'route_on_main': [], 'shutdown_on_main': []}\n"
        "orig_start = main_mod._lifespan_sync_start\n"
        "orig_shut = main_mod._lifespan_sync_shutdown\n"
        "def _wrap_start(g):\n"
        "    tids['start_on_main'].append(threading.current_thread() is threading.main_thread())\n"
        "    return orig_start(g)\n"
        "def _wrap_shut(g):\n"
        "    tids['shutdown_on_main'].append(threading.current_thread() is threading.main_thread())\n"
        "    return orig_shut(g)\n"
        "main_mod._lifespan_sync_start = _wrap_start\n"
        "main_mod._lifespan_sync_shutdown = _wrap_shut\n"
        "async def _run():\n"
        "    assert threading.current_thread() is threading.main_thread()\n"
        "    # Bypassing lifespan offload on main thread MUST fail with main_thread_facade.\n"
        "    bypass_lifespan_reason = None\n"
        "    try:\n"
        "        get_default_manager()\n"
        "    except ScanOCRContainmentUnavailableError as exc:\n"
        "        bypass_lifespan_reason = exc.reason\n"
        "    async def _good_route():\n"
        "        def _do():\n"
        "            tids['route_on_main'].append(threading.current_thread() is threading.main_thread())\n"
        "            mgr = get_default_manager()\n"
        f"            pages = count_scan_ocr_fixture(Path({str(pdf_path)!r}), manager=mgr)\n"
        "            return {'pages': pages, 'is_open': mgr.is_open}\n"
        "        return JSONResponse(await run_scan_facade(_do))\n"
        "    async def _bad_bypass_route():\n"
        "        try:\n"
        "            get_default_manager()\n"
        "            return JSONResponse({'bypassed': True})\n"
        "        except ScanOCRContainmentUnavailableError as exc:\n"
        "            return JSONResponse({'reason': exc.reason}, status_code=exc.status_code)\n"
        "    main_mod.app.add_api_route('/_a01_good', _good_route, methods=['GET'])\n"
        "    main_mod.app.add_api_route('/_a01_bypass', _bad_bypass_route, methods=['GET'])\n"
        "    async with main_mod.app.router.lifespan_context(main_mod.app):\n"
        "        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main_mod.app), base_url='http://testserver') as c:\n"
        "            r_good = await c.get('/_a01_good')\n"
        "            r_bad = await c.get('/_a01_bypass')\n"
        "    # Post-lifespan: read diagnostics off-main to verify Closed, joined, and zero anchors.\n"
        "    post_diag = await run_scan_facade(lambda: get_default_manager().host_diagnostics)\n"
        "    print(json.dumps({\n"
        "        'bypass_lifespan_reason': bypass_lifespan_reason,\n"
        "        'good_status': r_good.status_code,\n"
        "        'good_body': r_good.json(),\n"
        "        'bad_status': r_bad.status_code,\n"
        "        'bad_body': r_bad.json(),\n"
        "        'tids': tids,\n"
        "        'post_lifecycle': post_diag['lifecycle'],\n"
        "        'post_join_pending': post_diag['owner_join_pending'],\n"
        "        'anchors': _anchor_count(),\n"
        "    }))\n"
        "asyncio.run(_run())\n"
    )
    data = _run_py_subprocess(tmp_path, "a01_asgi", code, env=_make_env(tmpfs_root))
    assert data["bypass_lifespan_reason"] == "main_thread_facade"
    assert data["good_status"] == 200 and data["good_body"] == {"pages": 2, "is_open": True}
    assert data["bad_status"] == 503 and data["bad_body"] == {"reason": "main_thread_facade"}
    assert data["tids"] == {"start_on_main": [False], "route_on_main": [False], "shutdown_on_main": [False]}
    assert data["post_lifecycle"] == "Closed"
    assert data["post_join_pending"] is False
    assert data["anchors"] == 0


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A02 SIGINT and async cancellation during lifespan")
def test_a02_main_thread_sigint_and_cancellation_during_lifespan(tmp_path, tmpfs_root):
    # Test real main-thread SIGINT across 4 lifecycle phases in isolated subprocesses:
    # (1) before reservation, (2) after reservation before lock/open, (3) after Open, (4) during shutdown wait.
    for phase in ("before_reserve", "after_reserve", "after_open", "during_shutdown"):
        root = _make_private_tmpfs_root(f"cdiff-a02-{phase}-")
        try:
            code = (
                "import asyncio, json, os, signal, sys, threading\n"
                f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
                "import anyio\n"
                "import app.main as main_mod\n"
                "from app.core.scan_ocr_worker import OsOps, ScanContainmentManager, _anchor_count\n"
                "import app.core.scan_ocr_worker as sow\n"
                f"phase = {phase!r}\n"
                "state = {'sigint_sent': False, 'top_exc': None, 'revoked_before_shut': None, 'owners_launched': 0}\n"
                "release_ev = threading.Event()\n"
                "orig_start = threading.Thread.start\n"
                "def _counting_start(t):\n"
                "    state['owners_launched'] += 1\n"
                "    return orig_start(t)\n"
                "def _hook(site):\n"
                "    if phase == 'before_reserve' and site == 'startup_before_reserve' and not state['sigint_sent']:\n"
                "        state['sigint_sent'] = True\n"
                "        os.kill(os.getpid(), signal.SIGINT)\n"
                "        release_ev.wait(timeout=5.0)\n"
                "    elif phase == 'after_reserve' and site == 'startup_after_thread_start_return' and not state['sigint_sent']:\n"
                "        state['sigint_sent'] = True\n"
                "        os.kill(os.getpid(), signal.SIGINT)\n"
                "        release_ev.wait(timeout=5.0)\n"
                "    elif phase == 'during_shutdown' and site == 'retire_before_lock_close' and not state['sigint_sent']:\n"
                "        state['sigint_sent'] = True\n"
                "        os.kill(os.getpid(), signal.SIGINT)\n"
                "        release_ev.wait(timeout=5.0)\n"
                "sow._DEFAULT_MANAGER = ScanContainmentManager(ops=OsOps(fault_hook=_hook, thread_start=_counting_start))\n"
                "orig_shut = main_mod._lifespan_sync_shutdown\n"
                "def _obs_shut(g):\n"
                "    state['revoked_before_shut'] = bool(g.revoked)\n"
                "    release_ev.set()\n"
                "    return orig_shut(g)\n"
                "main_mod._lifespan_sync_shutdown = _obs_shut\n"
                "async def _run():\n"
                "    assert threading.current_thread() is threading.main_thread()\n"
                "    async with main_mod.app.router.lifespan_context(main_mod.app):\n"
                "        if phase == 'after_open':\n"
                "            state['sigint_sent'] = True\n"
                "            os.kill(os.getpid(), signal.SIGINT)\n"
                "            await asyncio.Event().wait()\n"
                "try:\n"
                "    asyncio.run(_run())\n"
                "except BaseException as exc:\n"
                "    state['top_exc'] = type(exc).__name__\n"
                "release_ev.set()\n"
                "final_ok = []\n"
                "def _post():\n"
                "    mgr = sow.get_default_manager()\n"
                "    ok = mgr.shutdown(timeout_s=5.0)\n"
                "    d = mgr.host_diagnostics\n"
                "    final_ok.append({'shut_ok': ok, 'lifecycle': d['lifecycle'], 'join_pending': d['owner_join_pending'], 'anchors': _anchor_count()})\n"
                "t = threading.Thread(target=_post); t.start(); t.join(timeout=10.0)\n"
                "print(json.dumps({**state, 'final': final_ok[0]}))\n"
            )
            data = _run_py_subprocess(tmp_path, f"a02_{phase}", code, env=_make_env(root))
            assert data["sigint_sent"] is True
            assert data["top_exc"] in ("KeyboardInterrupt", "CancelledError")
            assert data["revoked_before_shut"] is True
            assert data["owners_launched"] <= 1
            if phase == "before_reserve":
                assert data["owners_launched"] == 0
            assert data["final"]["shut_ok"] is True
            assert data["final"]["lifecycle"] in ("Idle", "Closed")
            assert data["final"]["join_pending"] is False
            assert data["final"]["anchors"] == 0
        finally:
            _cleanup_tree(root)

    # Also test raw asyncio.Task.cancel() during startup + shielded cooperative cancel + abandoned delivery.
    root_c = _make_private_tmpfs_root("cdiff-a02-cancel-")
    try:
        code_c = (
            "import asyncio, json, os, sys, threading\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "import app.main as main_mod\n"
            "import app.core.scan_ocr_worker as sow\n"
            "from app.core.scan_ocr_worker import OsOps, ScanCancelToken, ScanContainmentManager, _anchor_count\n"
            "loop_box = {}\n"
            "in_start_async = None\n"
            "release_start = threading.Event()\n"
            "def _hook(site):\n"
            "    if site == 'startup_before_lock_open':\n"
            "        loop_box['loop'].call_soon_threadsafe(loop_box['ev'].set)\n"
            "        release_start.wait(timeout=5.0)\n"
            "sow._DEFAULT_MANAGER = ScanContainmentManager(ops=OsOps(fault_hook=_hook))\n"
            "orig_shut = main_mod._lifespan_sync_shutdown\n"
            "shut_entered = threading.Event()\n"
            "def _wrap_shut(g):\n"
            "    shut_entered.set()\n"
            "    release_start.set()\n"
            "    return orig_shut(g)\n"
            "main_mod._lifespan_sync_shutdown = _wrap_shut\n"
            "async def _run():\n"
            "    loop_box['loop'] = asyncio.get_running_loop()\n"
            "    loop_box['ev'] = asyncio.Event()\n"
            "    async def _body():\n"
            "        async with main_mod.app.router.lifespan_context(main_mod.app):\n"
            "            pass\n"
            "    task = asyncio.create_task(_body())\n"
            "    await asyncio.wait_for(loop_box['ev'].wait(), timeout=5.0)\n"
            "    task.cancel()\n"
            "    try:\n"
            "        await task\n"
            "        res = 'no_exc'\n"
            "    except asyncio.CancelledError:\n"
            "        res = 'CancelledError'\n"
            "    return res\n"
            "top = asyncio.run(_run())\n"
            "out = []\n"
            "def _chk():\n"
            "    d = sow.get_default_manager().host_diagnostics\n"
            "    out.append({'lifecycle': d['lifecycle'], 'join_pending': d['owner_join_pending'], 'anchors': _anchor_count()})\n"
            "t = threading.Thread(target=_chk); t.start(); t.join(timeout=5.0)\n"
            "print(json.dumps({'top': top, 'shut_entered': shut_entered.is_set(), 'out': out[0]}))\n"
        )
        dc = _run_py_subprocess(tmp_path, "a02_raw_cancel", code_c, env=_make_env(root_c))
        assert dc["top"] == "CancelledError"
        assert dc["shut_entered"] is True
        assert dc["out"]["lifecycle"] == "Closed"
        assert dc["out"]["join_pending"] is False
        assert dc["out"]["anchors"] == 0
    finally:
        _cleanup_tree(root_c)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A03 lifespan error boundary and opt-out isolation")
def test_a03_lifespan_typed_startup_errors_opt_out_and_cleanup_error_precedence(tmp_path):
    # 1. Opt-out isolation: no scan_ocr_worker import, no owner thread, scan 404 OCR_DISABLED, health & legacy 200.
    code_off = (
        "import asyncio, json, os, sys, threading\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "os.environ.pop('OCR_FIRST_CLASS_ENABLED', None)\n"
        "import httpx\n"
        "from app.main import app\n"
        "async def _run():\n"
        "    async with app.router.lifespan_context(app):\n"
        "        worker_imported = 'app.core.scan_ocr_worker' in sys.modules\n"
        "        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://testserver') as c:\n"
        "            rh = await c.get('/api/v1/health')\n"
        "            rl = await c.post('/api/v1/comparisons/text', json={'old_text': 'a', 'new_text': 'b'})\n"
        "            rs = await c.post('/api/v1/ocr/sessions')\n"
        "    print(json.dumps({\n"
        "        'worker_imported': worker_imported,\n"
        "        'health': rh.status_code,\n"
        "        'legacy': rl.status_code,\n"
        "        'scan_status': rs.status_code,\n"
        "        'scan_code': rs.json()['error_code'],\n"
        "    }))\n"
        "asyncio.run(_run())\n"
    )
    d_off = _run_py_subprocess(tmp_path, "a03_opt_out", code_off)
    assert d_off == {"worker_imported": False, "health": 200, "legacy": 200, "scan_status": 404, "scan_code": "OCR_DISABLED"}

    # 2. All 3 typed startup errors + real failed opt-in preflight -> lifespan yields, health 200, legacy 200, scan 503.
    for mode in ("unavailable", "busy", "disabled", "real_preflight_fail"):
        code_typed = (
            "import asyncio, json, os, sys\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "import httpx\n"
            "import app.main as main_mod\n"
            "from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError, ScanOCRDisabledError\n"
            "from app.core.worker import WorkerBusyError\n"
            f"mode = {mode!r}\n"
            "if mode != 'real_preflight_fail':\n"
            "    import app.core.scan_ocr_worker as sow\n"
            "    class _FakeMgr:\n"
            "        def startup(self, _grant=None):\n"
            "            if mode == 'unavailable': raise ScanOCRContainmentUnavailableError('x', reason='test_u')\n"
            "            if mode == 'busy': raise WorkerBusyError()\n"
            "            if mode == 'disabled': raise ScanOCRDisabledError('x', reason='opt_in_absent')\n"
            "        def shutdown(self, _grant=None, timeout_s=5.0): return True\n"
            "    sow._DEFAULT_MANAGER = _FakeMgr()\n"
            "async def _run():\n"
            "    async with main_mod.app.router.lifespan_context(main_mod.app):\n"
            "        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main_mod.app), base_url='http://testserver') as c:\n"
            "            rh = await c.get('/api/v1/health')\n"
            "            rl = await c.post('/api/v1/comparisons/text', json={'old_text': 'a', 'new_text': 'b'})\n"
            "            rs = await c.post('/api/v1/ocr/sessions')\n"
            "    print(json.dumps({'health': rh.status_code, 'legacy': rl.status_code, 'scan': rs.status_code, 'code': rs.json()['error_code']}))\n"
            "asyncio.run(_run())\n"
        )
        env_t = {"OCR_FIRST_CLASS_ENABLED": "1", "OCR_FIRST_CLASS_TMP_ROOT": "/nonexistent-preflight-path"}
        d_t = _run_py_subprocess(tmp_path, f"a03_{mode}", code_typed, env=env_t)
        assert d_t == {"health": 200, "legacy": 200, "scan": 503, "code": "OCR_CONTAINMENT_UNAVAILABLE"}

    # 3. Escaped unexpected MemoryError propagates after cleanup; standalone vs secondary shutdown false/exception.
    code_prec = (
        "import asyncio, json, os, sys\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "import app.main as main_mod\n"
        "from app.core.scan_ocr_config import ScanOCRContainmentUnavailableError\n"
        "results = {}\n"
        "async def _case(name, start_exc, body_exc, shut_mode):\n"
        "    cleaned = []\n"
        "    def _s(g):\n"
        "        if start_exc is not None: raise start_exc\n"
        "    def _sh(g):\n"
        "        cleaned.append(bool(g.revoked))\n"
        "        if shut_mode == 'false': return False\n"
        "        if shut_mode == 'raise': raise RuntimeError('cleanup_boom')\n"
        "        return True\n"
        "    main_mod._lifespan_sync_start = _s\n"
        "    main_mod._lifespan_sync_shutdown = _sh\n"
        "    try:\n"
        "        async with main_mod.app.router.lifespan_context(main_mod.app):\n"
        "            if body_exc is not None: raise body_exc\n"
        "        results[name] = {'exc': None, 'reason': None, 'cleaned': cleaned}\n"
        "    except BaseException as exc:\n"
        "        results[name] = {'exc': type(exc).__name__, 'msg': str(exc), 'reason': getattr(exc, 'reason', None), 'cleaned': cleaned}\n"
        "async def _all():\n"
        "    await _case('escaped_oom', MemoryError('oom'), None, 'ok')\n"
        "    await _case('standalone_false', None, None, 'false')\n"
        "    await _case('standalone_raise', None, None, 'raise')\n"
        "    await _case('primary_with_false', None, ValueError('primary_v'), 'false')\n"
        "    await _case('primary_with_raise', None, ValueError('primary_v'), 'raise')\n"
        "asyncio.run(_all())\n"
        "print(json.dumps(results))\n"
    )
    d_p = _run_py_subprocess(tmp_path, "a03_precedence", code_prec, env={"OCR_FIRST_CLASS_ENABLED": "1"})
    assert d_p["escaped_oom"]["exc"] == "MemoryError" and d_p["escaped_oom"]["cleaned"] == [True]
    assert d_p["standalone_false"]["exc"] == "ScanOCRContainmentUnavailableError" and d_p["standalone_false"]["reason"] == "shutdown_unverified"
    assert d_p["standalone_raise"]["exc"] == "RuntimeError" and d_p["standalone_raise"]["msg"] == "cleanup_boom"
    assert d_p["primary_with_false"]["exc"] == "ValueError" and d_p["primary_with_false"]["msg"] == "primary_v"
    assert d_p["primary_with_raise"]["exc"] == "ValueError" and d_p["primary_with_raise"]["msg"] == "primary_v"


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A04 dedicated 2-token lifespan limiter")
def test_a04_lifespan_private_limiter_isolated_from_default_40_tokens(tmp_path, tmpfs_root):
    code = (
        "import asyncio, json, os, sys, threading\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "import anyio\n"
        "import app.main as main_mod\n"
        "async def _run():\n"
        "    default_lim = anyio.to_thread.current_default_thread_limiter()\n"
        "    total = int(default_lim.total_tokens)\n"
        "    assert total == 40, f'expected 40 default tokens, got {total}'\n"
        "    loop = asyncio.get_running_loop()\n"
        "    release_40 = threading.Event()\n"
        "    all_entered = asyncio.Event()\n"
        "    count_lock = threading.Lock()\n"
        "    entered_n = {'n': 0}\n"
        "    def _hold(idx):\n"
        "        with count_lock:\n"
        "            entered_n['n'] += 1\n"
        "            if entered_n['n'] == total:\n"
        "                loop.call_soon_threadsafe(all_entered.set)\n"
        "        release_40.wait(timeout=15.0)\n"
        "    holders = [asyncio.create_task(anyio.to_thread.run_sync(_hold, i)) for i in range(total)]\n"
        "    await asyncio.wait_for(all_entered.wait(), timeout=10.0)\n"
        "    # Order 1: All 40 default tokens held; startup AND shutdown offloads must BOTH enter and complete!\n"
        "    order1 = {'start_entered': False, 'shut_entered': False}\n"
        "    orig_s, orig_sh = main_mod._lifespan_sync_start, main_mod._lifespan_sync_shutdown\n"
        "    def _s1(g):\n"
        "        order1['start_entered'] = True\n"
        "        return orig_s(g)\n"
        "    def _sh1(g):\n"
        "        order1['shut_entered'] = True\n"
        "        return orig_sh(g)\n"
        "    main_mod._lifespan_sync_start = _s1\n"
        "    main_mod._lifespan_sync_shutdown = _sh1\n"
        "    async with main_mod.app.router.lifespan_context(main_mod.app):\n"
        "        assert order1['start_entered'] is True\n"
        "    assert order1['shut_entered'] is True\n"
        "    # Order 2: Hold all 40 default tokens AND hold lifespan startup on token 1; cancel -> shutdown enters token 2!\n"
        "    start_held = asyncio.Event()\n"
        "    release_start = threading.Event()\n"
        "    shut_entered_2 = threading.Event()\n"
        "    def _s2(g):\n"
        "        loop.call_soon_threadsafe(start_held.set)\n"
        "        release_start.wait(timeout=10.0)\n"
        "    def _sh2(g):\n"
        "        shut_entered_2.set()\n"
        "        return True\n"
        "    main_mod._lifespan_sync_start = _s2\n"
        "    main_mod._lifespan_sync_shutdown = _sh2\n"
        "    async def _life2():\n"
        "        async with main_mod.app.router.lifespan_context(main_mod.app):\n"
        "            pass\n"
        "    t2 = asyncio.create_task(_life2())\n"
        "    await asyncio.wait_for(start_held.wait(), timeout=5.0)\n"
        "    t2.cancel()\n"
        "    try:\n"
        "        await t2\n"
        "    except asyncio.CancelledError:\n"
        "        pass\n"
        "    order2_ok = shut_entered_2.is_set() and (not release_start.is_set()) and (not release_40.is_set())\n"
        "    release_start.set()\n"
        "    release_40.set()\n"
        "    await asyncio.gather(*holders)\n"
        "    print(json.dumps({'total': total, 'order1': order1, 'order2_ok': order2_ok}))\n"
        "asyncio.run(_run())\n"
    )
    data = _run_py_subprocess(tmp_path, "a04_limiter", code, env=_make_env(tmpfs_root))
    assert data["total"] == 40
    assert data["order1"] == {"start_entered": True, "shut_entered": True}
    assert data["order2_ok"] is True


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A05 grant revocation vs reservation ordering")
def test_a05_grant_revocation_vs_reservation_both_m_orders_and_stale_grants(tmpfs_root):
    from app.core.scan_ocr_config import StartupGrant
    from app.core.scan_ocr_worker import _anchor_count

    # Order 1: Pause sync_start right before M reservation -> revoke + unbound sync_shutdown -> True;
    # release startup -> in-M revoke rejection, 0 Thread.start calls, no ticket, no leaked anchor!
    paused = threading.Event()
    release = threading.Event()
    starts = {"n": 0}
    orig_start = threading.Thread.start

    def _hook1(site: str) -> None:
        if site == "startup_before_reserve":
            paused.set()
            release.wait(timeout=5.0)

    def _count_start(t: threading.Thread) -> None:
        starts["n"] += 1
        orig_start(t)

    anchors_before = _anchor_count()
    mgr1 = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(fault_hook=_hook1, thread_start=_count_start))
    grant1 = StartupGrant()
    fut1 = submit_off_main(mgr1.raw._startup_for_test, run_probe=False, _grant=grant1)
    assert paused.wait(timeout=5.0)
    grant1.revoked = True
    assert mgr1.shutdown(_grant=grant1) is True
    assert grant1.bound is False
    release.set()
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc1:
        fut1.result(timeout=5.0)
    assert exc1.value.reason == "startup_revoked"
    assert starts["n"] == 0
    assert mgr1.host_diagnostics["lifecycle"] == "Idle"
    assert _anchor_count() == anchors_before

    # Order 2 (reverse M order): sync_start reserves & binds grant under M, paused BEFORE thread start;
    # revoke + bound sync_shutdown observes exact bound Start before thread authorization -> clean Closed + True!
    paused2 = threading.Event()
    release2 = threading.Event()

    def _hook2(site: str) -> None:
        if site == "startup_before_thread_start":
            paused2.set()
            release2.wait(timeout=5.0)

    root2 = _make_private_tmpfs_root("cdiff-a05-o2-")
    try:
        mgr2 = _new_mgr(environ=_make_env(root2), ops=OsOps(fault_hook=_hook2))
        grant2 = StartupGrant()
        fut2 = submit_off_main(mgr2.raw._startup_for_test, run_probe=False, _grant=grant2)
        assert paused2.wait(timeout=5.0)
        assert grant2.bound is True
        grant2.revoked = True
        shut_fut = submit_off_main(mgr2.raw.shutdown, timeout_s=5.0, _grant=grant2)
        release2.set()
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc2:
            fut2.result(timeout=5.0)
        assert exc2.value.reason in ("startup_revoked", "shutdown_pending")
        assert shut_fut.result(timeout=5.0) is True
        assert mgr2.host_diagnostics["lifecycle"] == "Closed"
        assert mgr2.host_diagnostics["owner_join_pending"] is False
    finally:
        _cleanup_tree(root2)

    # Order 3: Stale bound grant & unbound duplicate grant cannot affect an unrelated live generation.
    root3 = _make_private_tmpfs_root("cdiff-a05-stale-")
    try:
        mgr3 = _new_mgr(environ=_make_env(root3))
        g_old = StartupGrant()
        mgr3._startup_for_test(run_probe=False, _grant=g_old)
        assert g_old.bound is True
        g_old.revoked = True
        assert mgr3.shutdown(_grant=g_old) is True

        # Start an unrelated live generation (epoch 2).
        mgr3._startup_for_test(run_probe=False)
        assert mgr3.is_open and mgr3.host_diagnostics["epoch"] == 2
        # Stale bound grant observes only gen 1 receipts -> returns True, leaves epoch 2 Open!
        assert mgr3.shutdown(_grant=g_old) is True
        assert mgr3.is_open and mgr3.host_diagnostics["epoch"] == 2

        # Duplicate grant on live Open -> idempotent success, remains unbound, its shutdown leaves epoch 2 Open!
        g_dup = StartupGrant()
        mgr3._startup_for_test(run_probe=False, _grant=g_dup)
        assert g_dup.bound is False
        g_dup.revoked = True
        assert mgr3.shutdown(_grant=g_dup) is True
        assert mgr3.is_open and mgr3.host_diagnostics["epoch"] == 2
        assert mgr3.shutdown() is True
    finally:
        _cleanup_tree(root3)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A06 bootstrap certified no-launch vs ambiguous and denied reconciliation")
def test_a06_bootstrap_certified_no_launch_vs_ambiguous_and_denied_reconciliation(tmpfs_root):
    from app.core.scan_ocr_worker import _anchor_count

    # 1. Certified pre-invocation refusal -> unlatched empty Closed, anchor dropped, fresh Start succeeds.
    anchors0 = _anchor_count()
    fail_once = {"on": True}

    def _pre_inv(site: str) -> None:
        if site == "startup_before_thread_start" and fail_once["on"]:
            fail_once["on"] = False
            raise MemoryError("pre-invoke oom")

    mgr1 = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(fault_hook=_pre_inv))
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc1:
        mgr1._startup_for_test(run_probe=False)
    assert exc1.value.reason == "bootstrap_no_launch"
    d1 = mgr1.host_diagnostics
    assert d1["lifecycle"] == "Closed" and d1["is_latched"] is False and d1["owner_join_pending"] is False
    assert _anchor_count() == anchors0
    mgr1._startup_for_test(run_probe=False)
    assert mgr1.is_open
    assert mgr1.shutdown() is True

    # 2. Certified native thread-create RuntimeError("can't start new thread") -> unlatched Closed & anchor dropped.
    fail_native = {"on": True}
    orig_start = threading.Thread.start

    def _cert_start(t: threading.Thread) -> None:
        if fail_native["on"]:
            fail_native["on"] = False
            raise RuntimeError("can't start new thread")
        orig_start(t)

    mgr2 = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(thread_start=_cert_start))
    mgr2.raw._certify_thread_start_for_test = True
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc2:
        mgr2._startup_for_test(run_probe=False)
    assert exc2.value.reason == "bootstrap_no_launch"
    assert mgr2.is_latched is False and mgr2.host_diagnostics["owner_join_pending"] is False
    assert _anchor_count() == anchors0
    mgr2._startup_for_test(run_probe=False)
    assert mgr2.is_open and mgr2.shutdown() is True

    # 3. Same-text error from an UNQUALIFIED source -> ambiguous START_FAILED (no denied_exited -> immediate False).
    def _unqual_same_text(_t: threading.Thread) -> None:
        raise RuntimeError("can't start new thread")

    mgr3 = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(thread_start=_unqual_same_text))
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc3:
        mgr3._startup_for_test(run_probe=False)
    assert exc3.value.reason == "bootstrap_ambiguous"
    d3 = mgr3.host_diagnostics
    assert d3["lifecycle"] == "START_FAILED" and d3["is_open"] is False and d3["is_latched"] is True
    assert d3["owner_join_pending"] is True
    assert mgr3.shutdown(timeout_s=5.0) is False  # Immediate False (no wait for never-launched thread!)
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc3_job:
        mgr3.run_job("intake_count", {})
    assert exc3_job.value.reason == "bootstrap_ambiguous"
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc3_st:
        mgr3._startup_for_test(run_probe=False)
    assert exc3_st.value.reason == "bootstrap_ambiguous"
    # Clean up anchor from test-only synthetic unlaunched ticket so global anchor count stays neat.
    from app.core.scan_ocr_worker import _drop_anchor
    _drop_anchor(mgr3.raw._current_ticket.anchor_key)

    # 4. Ambiguous MemoryError AFTER launching thread -> denied owner publishes denied_exited with ZERO resource acquisitions,
    # join-gated reconciliation transitions to empty unlatched Closed, drops anchor, and allows a later fresh Start!
    proc_opened = {"n": 0}
    fail_post = {"on": True}

    def _start_then_oom(t: threading.Thread) -> None:
        orig_start(t)
        if fail_post["on"]:
            fail_post["on"] = False
            raise MemoryError("oom after native thread launch")

    def _hook_no_res(site: str) -> None:
        if site == "startup_before_proc_open":
            proc_opened["n"] += 1

    anchors_before_4 = _anchor_count()
    mgr4 = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(thread_start=_start_then_oom, fault_hook=_hook_no_res))
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc4:
        mgr4._startup_for_test(run_probe=False)
    assert exc4.value.reason == "bootstrap_ambiguous"
    assert _wait_for_condition(lambda: mgr4.host_diagnostics["bootstrap_state"] == "denied_exited", timeout_s=5.0)
    assert proc_opened["n"] == 0, "Denied owner must acquire ZERO resources!"
    # Reconciling startup call joins denied thread, clears START_FAILED -> Closed, drops anchor, and still returns bootstrap_ambiguous!
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc4_rec:
        mgr4._startup_for_test(run_probe=False)
    assert exc4_rec.value.reason == "bootstrap_ambiguous"
    d4 = mgr4.host_diagnostics
    assert d4["lifecycle"] == "Closed" and d4["is_latched"] is False and d4["owner_join_pending"] is False
    assert _anchor_count() == anchors_before_4
    # Subsequent fresh startup succeeds cleanly!
    mgr4._startup_for_test(run_probe=False)
    assert mgr4.is_open and proc_opened["n"] == 1
    assert mgr4.shutdown() is True


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A07 bounded join, MINOR 1 pin, and post-Closed fault")
def test_a07_expected_exit_join_budget_concurrent_joiners_and_post_closed_fault(tmpfs_root):
    from app.core.scan_ocr_worker import _anchor_count

    # 1. Hold expected-exiting owner AFTER Closed publication; verify Pass-4 MINOR 1 pin, 0-budget False,
    # 5s startup join timeout (unlatched, drops own unpublished anchor), join error, concurrent joiners + successor!
    at_post_closed = threading.Event()
    release_owner = threading.Event()
    hold_enabled = {"on": True}
    clock = _FakeClock()

    def _hook(site: str) -> None:
        if site == "retire_after_closed_commit" and hold_enabled["on"]:
            at_post_closed.set()
            release_owner.wait(timeout=10.0)

    anchors0 = _anchor_count()
    mgr = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(monotonic=clock.monotonic, fault_hook=_hook))
    mgr._startup_for_test(run_probe=False)

    # Trigger shutdown with 0.05s timeout -> owner commits Closed and pauses right after Closed!
    shut_t0 = submit_off_main(mgr.raw.shutdown, timeout_s=0.05)
    assert at_post_closed.wait(timeout=5.0)
    assert shut_t0.result(timeout=5.0) is False

    # Pass-4 MINOR 1 pin: immediately after Closed publication (while owner thread is still alive):
    assert mgr.shutdown_pending is False
    d_mid = mgr.host_diagnostics
    assert d_mid["lifecycle"] == "Closed"
    assert d_mid["owner_join_pending"] is True
    assert d_mid["owner_dead"] is False
    assert mgr.shutdown(timeout_s=0) is False

    # Startup encountering unjoined Closed hits 5.0s budget (advance fake clock past 5s via a failing-timeout join).
    orig_join = mgr.raw._current_ticket.thread.join
    join_calls = {"n": 0}

    def _fake_timeout_join(timeout=None):
        join_calls["n"] += 1
        clock.advance(5.5)

    mgr.raw._current_ticket.thread.join = _fake_timeout_join  # type: ignore[method-assign]
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc_jt:
        mgr._startup_for_test(run_probe=False)
    assert exc_jt.value.reason == "owner_join_timeout"
    assert mgr.is_latched is False
    assert _anchor_count() == anchors0 + 1  # Prior ticket anchor kept; new candidate unpublished anchor dropped!

    # Inject join error -> startup returns unlatched owner_join_unverified, shutdown returns False!
    def _boom_join(timeout=None):
        raise RuntimeError("injected join error")

    mgr.raw._current_ticket.thread.join = _boom_join  # type: ignore[method-assign]
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc_je:
        mgr._startup_for_test(run_probe=False)
    assert exc_je.value.reason == "owner_join_unverified"
    assert mgr.is_latched is False
    assert mgr.shutdown(timeout_s=0.1) is False

    # Restore real join, race TWO concurrent shutdown joiners + successor startup while releasing owner!
    mgr.raw._current_ticket.thread.join = orig_join  # type: ignore[method-assign]
    hold_enabled["on"] = False
    j1 = submit_off_main(mgr.raw.shutdown, timeout_s=5.0)
    j2 = submit_off_main(mgr.raw.shutdown, timeout_s=5.0)
    release_owner.set()
    assert j1.result(timeout=5.0) is True
    assert j2.result(timeout=5.0) is True
    assert _anchor_count() == anchors0  # Exactly ONE anchor drop!
    assert mgr.host_diagnostics["owner_join_pending"] is False

    # Successor starts cleanly, and injecting an exception IMMEDIATELY AFTER Closed publication must NOT mark owner_dead!
    mgr2 = _new_mgr(
        environ=_make_env(tmpfs_root),
        ops=OsOps(fault_hook=lambda s: (_ for _ in ()).throw(RuntimeError("post_closed_boom")) if s == "retire_after_closed_commit" else None),
    )
    mgr2._startup_for_test(run_probe=False)
    assert mgr2.shutdown(timeout_s=5.0) is True
    d2 = mgr2.host_diagnostics
    assert d2["lifecycle"] == "Closed"
    assert d2["owner_dead"] is False
    assert d2["is_latched"] is False
    assert d2["owner_join_pending"] is False
    assert _anchor_count() == anchors0


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A08 Regime 2A Condition.wait OOM and post-anchor OOM")
def test_a08_regime_2a_condition_wait_oom_and_post_anchor_preconstruct_oom(tmp_path, tmpfs_root):
    from app.core.scan_ocr_worker import _anchor_count

    class _FailingWaiterDeque(list):
        """Inject single-shot or sustained MemoryError into real CPython Condition.wait() waiter append."""

        def __init__(self, fail_pred):
            super().__init__()
            self._fail_pred = fail_pred
            self.injected = 0

        def append(self, item):
            if self._fail_pred():
                self.injected += 1
                raise MemoryError("injected Condition waiter append OOM")
            return super().append(item)

    # 1. Post-anchor preconstruction MemoryError -> anchor registry returns to exact pre-attempt size, 0 threads launched.
    anchors0 = _anchor_count()
    starts = {"n": 0}
    orig_start = threading.Thread.start

    def _boom_preconstruct(site: str) -> None:
        if site == "startup_post_anchor_preconstruct":
            raise MemoryError("post-anchor preconstruct OOM")

    def _count_start(t: threading.Thread) -> None:
        starts["n"] += 1
        orig_start(t)

    mgr_pa = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(fault_hook=_boom_preconstruct, thread_start=_count_start))
    with pytest.raises(MemoryError):
        mgr_pa._startup_for_test(run_probe=False)
    assert _anchor_count() == anchors0
    assert starts["n"] == 0
    assert mgr_pa.host_diagnostics["lifecycle"] == "Idle"

    # 2. Single-shot & sustained Condition waiter append MemoryError on:
    #    (a) owner bootstrap wait, (b) idle Open owner, (c) registered facade waiter!
    entry_ok = tmp_path / "a08_ok.py"
    entry_ok.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )

    # Fail waiter appends for the first 3 attempts across bootstrap + idle + facade wait, then recover.
    remaining_fails = {"n": 3}
    mgr = _new_mgr(environ=_make_env(tmpfs_root))
    fake_waiters = _FailingWaiterDeque(lambda: (remaining_fails["n"] > 0 and not remaining_fails.__setitem__("n", remaining_fails["n"] - 1)))
    mgr.raw._cond._waiters = fake_waiters  # type: ignore[assignment]
    mgr._startup_for_test(run_probe=False)
    try:
        # Sustained OOM on idle owner + registered facade waiter for 4 appends, then recover!
        remaining_fails["n"] = 4
        res = mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
        assert res.payload == {"page_count": 1}
        assert fake_waiters.injected >= 2
        assert mgr.is_open
        # Verify M is balanced (can acquire immediately from another off-main check).
        assert mgr.reserved_bytes == 0
        _assert_all_shared_slots_free()
    finally:
        remaining_fails["n"] = 0
        assert mgr.shutdown() is True

    # 3. Sustained Condition waiter OOM at the unresolved-custody park (isolated subprocess):
    #    keeps owner alive, performs zero settlement work, retains flock, and exits cleanly!
    root_park = _make_private_tmpfs_root("cdiff-a08-park-")
    try:
        code_park = (
            "import fcntl, json, os, signal, sys, threading\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.core.scan_ocr_worker import OsOps, ScanContainmentManager, ScanOCRContainmentUnavailableError\n"
            "class _SustainedOOMDeque(list):\n"
            "    def __init__(self):\n"
            "        super().__init__()\n"
            "        self.hits = 0\n"
            "        self.on = False\n"
            "    def append(self, item):\n"
            "        if self.on:\n"
            "            self.hits += 1\n"
            "            raise MemoryError('sustained park OOM')\n"
            "        return super().append(item)\n"
            "spawned = []\n"
            "real_spawn = os.posix_spawn\n"
            "def _sp(*a, **kw):\n"
            "    p = real_spawn(*a, **kw)\n"
            "    spawned.append(p)\n"
            "    return p\n"
            "def _bad_waitpid(pid, flags):\n"
            "    raise RuntimeError('waitpid failed -> unresolved custody')\n"
            "mgr = ScanContainmentManager(ops=OsOps(posix_spawn=_sp, waitpid=_bad_waitpid))\n"
            "dq = _SustainedOOMDeque()\n"
            "mgr._cond._waiters = dq\n"
            "out = {}\n"
            "def _work():\n"
            "    mgr._startup_for_test(run_probe=False)\n"
            "    dq.on = True\n"
            "    try:\n"
            f"        mgr._run_job_for_test('intake_count', {{}}, worker_entry={str(entry_ok)!r})\n"
            "    except ScanOCRContainmentUnavailableError as exc:\n"
            "        out['job_reason'] = exc.reason\n"
            "    # Wait briefly until park loop absorbs >= 1 OOM hit while staying alive with flock held.\n"
            "    import select\n"
            "    for _ in range(40):\n"
            "        if dq.hits >= 2: break\n"
            "        select.poll().poll(25)\n"
            "    out['hits'] = dq.hits\n"
            "    out['diag'] = {k: mgr.host_diagnostics[k] for k in ('lifecycle', 'is_latched', 'owner_alive', 'owner_dead')}\n"
            "    out['shut'] = mgr.shutdown(timeout_s=0.1)\n"
            f"    lfd = os.open({str(root_park / '.scan_ocr_root.lock')!r}, os.O_RDWR)\n"
            "    try:\n"
            "        fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "        out['flock_held'] = False\n"
            "    except BlockingIOError:\n"
            "        out['flock_held'] = True\n"
            "    finally:\n"
            "        os.close(lfd)\n"
            "    for p in spawned:\n"
            "        try: os.kill(p, signal.SIGKILL); os.waitpid(p, os.WNOHANG)\n"
            "        except OSError: pass\n"
            "t = threading.Thread(target=_work); t.start(); t.join(timeout=15.0)\n"
            "print(json.dumps(out))\n"
        )
        dp = _run_py_subprocess(tmp_path, "a08_park_oom", code_park, env=_make_env(root_park))
        assert dp["hits"] >= 2
        assert dp["diag"]["lifecycle"] == "Closing"
        assert dp["diag"]["is_latched"] is True
        assert dp["diag"]["owner_alive"] is True
        assert dp["diag"]["owner_dead"] is False
        assert dp["shut"] is False
        assert dp["flock_held"] is True
    finally:
        _cleanup_tree(root_park)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A09 H/H1 state table, clocks outside M, and 1.0s late F13 window")
def test_a09_state_table_precedence_clocks_outside_m_and_late_f13_window(tmp_path, tmpfs_root):
    entry_ok = tmp_path / "a09_ok.py"
    entry_ok.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )

    # 1. H table: run_job in Idle -> U(not_ready); Start (with probe holding shared slot!) -> U(not_ready), NOT busy!
    in_probe = threading.Event()
    release_probe = threading.Event()

    def _hold_probe(site: str) -> None:
        if site == "job_after_sem_acquire":
            in_probe.set()
            release_probe.wait(timeout=10.0)

    mgr1 = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(fault_hook=_hold_probe))
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc_idle:
        mgr1.run_job("intake_count", {})
    assert exc_idle.value.reason == "not_ready"

    st_fut = submit_off_main(mgr1.raw.startup)
    assert in_probe.wait(timeout=5.0)
    # Concurrent startup -> startup_in_progress; concurrent run_job during probe -> not_ready (NOT WorkerBusyError!).
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc_dup_st:
        mgr1.startup()
    assert exc_dup_st.value.reason == "startup_in_progress"
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc_during_probe:
        mgr1.run_job("intake_count", {})
    assert exc_during_probe.value.reason == "not_ready"
    release_probe.set()
    st_fut.result(timeout=10.0)
    assert mgr1.is_open

    # Closed -> run_job returns U(not_ready).
    assert mgr1.shutdown() is True
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc_closed:
        mgr1.run_job("intake_count", {})
    assert exc_closed.value.reason == "not_ready"

    # 2. Queued vs Admitting race with shutdown: shutdown wins over still-Queued cancel AND rejects before touching permit/scratch!
    root2 = _make_private_tmpfs_root("cdiff-a09-q-")
    try:
        mgr2 = _new_mgr(environ=_make_env(root2))
        mgr2._startup_for_test(run_probe=False)
        # Hold owner inside job 1, register job 2 as QUEUED by filling slot directly? No, zero-backlog allows 1 slot;
        # pause owner BEFORE transitioning a single queued job to Admitting by blocking owner's monotonic() in serve loop!
        owner_in_clock = threading.Event()
        release_clock = threading.Event()
        gate_clock = {"armed": False}
        real_mono = time.monotonic

        def _gating_mono() -> float:
            if gate_clock["armed"] and threading.current_thread().name == "scan-ocr-owner":
                owner_in_clock.set()
                release_clock.wait(timeout=5.0)
            return real_mono()

        # Re-test cleanly with a manager whose owner clock pauses while job is queued & shutdown arrives!
        assert mgr2.shutdown() is True
        mgr2b = _new_mgr(environ=_make_env(root2), ops=OsOps(monotonic=_gating_mono))
        mgr2b._startup_for_test(run_probe=False)
        try:
            # Verify OsOps.monotonic does NOT hold M: block owner inside _gating_mono AND call host_diagnostics from facade!
            gate_clock["armed"] = True
            assert owner_in_clock.wait(timeout=5.0)
            assert mgr2b.is_open is True  # Proves owner clock callback does NOT hold M!
            assert mgr2b.host_diagnostics["lifecycle"] == "Open"

            # Register a job (sits in QUEUED while owner is paused in _gating_mono), cancel its token, THEN call shutdown!
            tok_q = ScanCancelToken()
            job_fut = submit_off_main(mgr2b.raw._run_job_for_test, "intake_count", {}, cancel_token=tok_q, worker_entry=str(entry_ok))
            assert _wait_for_condition(lambda: mgr2b.raw._request_slot is not None and mgr2b.raw._request_slot.phase == "QUEUED", timeout_s=5.0)
            # Second concurrent run_job while slot is occupied -> WorkerBusyError (503 SERVER_BUSY)!
            with pytest.raises(worker.WorkerBusyError):
                mgr2b.run_job("intake_count", {})
            tok_q.cancel()
            shut_fut = submit_off_main(mgr2b.raw.shutdown, timeout_s=5.0)
            assert _wait_for_condition(lambda: mgr2b.shutdown_pending is True, timeout_s=5.0)
            gate_clock["armed"] = False
            release_clock.set()
            # H rule: Shutdown wins against a still-Queued token cancellation -> U(shutdown_pending)!
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc_q:
                job_fut.result(timeout=5.0)
            assert exc_q.value.reason == "shutdown_pending"
            assert shut_fut.result(timeout=5.0) is True
            _assert_all_shared_slots_free()
        finally:
            gate_clock["armed"] = False
            release_clock.set()
            mgr2b.shutdown()
    finally:
        _cleanup_tree(root2)

    # 3. Facade clock callback reentering host_diagnostics + Owner self-reentry guard (owner_reentrant).
    root3 = _make_private_tmpfs_root("cdiff-a09-reent-")
    try:
        reenter_results: list[str] = []
        facade_diag_called = {"n": 0}
        mgr_box: list[_BridgedManager] = []

        def _reentrant_mono() -> float:
            if mgr_box and threading.current_thread().name != "scan-ocr-owner" and facade_diag_called["n"] == 0:
                facade_diag_called["n"] = 1
                _ = mgr_box[0].raw.host_diagnostics  # Facade clock reentering diagnostics proves facade holds NO M!
            return time.monotonic()

        def _owner_reenter_hook(site: str) -> None:
            if site == "job_before_sem_acquire" and mgr_box:
                for fn in (
                    lambda: mgr_box[0].raw.is_open,
                    lambda: mgr_box[0].raw.shutdown(timeout_s=0.1),
                    lambda: mgr_box[0].raw.run_job("intake_count", {}),
                ):
                    try:
                        fn()
                    except ScanOCRContainmentUnavailableError as exc:
                        reenter_results.append(exc.reason or "")

        mgr3 = _new_mgr(environ=_make_env(root3), ops=OsOps(monotonic=_reentrant_mono, fault_hook=_owner_reenter_hook))
        mgr_box.append(mgr3)
        mgr3._startup_for_test(run_probe=False)
        try:
            res3 = mgr3._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
            assert res3.payload == {"page_count": 1}
            assert facade_diag_called["n"] == 1
            assert reenter_results == ["owner_reentrant", "owner_reentrant", "owner_reentrant"]
        finally:
            assert mgr3.shutdown() is True
    finally:
        _cleanup_tree(root3)

    # 4. Separate 1.0s late F13 physical retirement window: delayed spawn overruns timely 1.0s budget by 1.5s,
    #    latches F13 (slot & quarantine retained, no candidate), proves exact death within the 1.0s late window,
    #    and physically retires pins + flock to latched Closed!
    root4 = _make_private_tmpfs_root("cdiff-a09-latef13-")
    try:
        clock4 = _FakeClock()
        real_spawn = os.posix_spawn
        spawned4: list[int] = []
        tok4 = ScanCancelToken()

        def _late_dispatch_spawn(*a, **kw):
            p = real_spawn(*a, **kw)
            spawned4.append(p)
            # Cancel arrives AND clock advances 1.5s during dispatch -> timely 1.0s stop budget ALREADY expired!
            tok4.cancel()
            clock4.advance(1.5)
            return p

        mgr4 = _new_mgr(
            environ=_make_env(root4),
            ops=OsOps(monotonic=clock4.monotonic, posix_spawn=_late_dispatch_spawn),
        )
        mgr4._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr4._run_job_for_test("intake_count", {}, cancel_token=tok4, worker_entry=str(entry_ok))
            assert spawned4 and not os.path.exists(f"/proc/{spawned4[-1]}"), "1.0s late window must reap child!"
            d4 = mgr4.host_diagnostics
            assert d4["is_latched"] is True
            assert d4["lifecycle"] == "Closed"  # Pass-4 MINOR 3: settled late death retires flock to latched Closed!
            assert mgr4.quarantined_bytes == SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
            # F13 keeps one shared SEC15B slot!
            assert worker.worker_slots.acquire(blocking=False) is True
            assert worker.worker_slots.acquire(blocking=False) is False
            worker.worker_slots.release()
            # Flock was released because physical process custody settled within the 1.0s late window!
            lfd = os.open(root4 / ".scan_ocr_root.lock", os.O_RDWR)
            try:
                fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                fcntl.flock(lfd, fcntl.LOCK_UN)
            finally:
                os.close(lfd)
            assert mgr4.shutdown() is True
        finally:
            worker.worker_slots = threading.BoundedSemaphore(config.MAX_ACTIVE_WORKERS)
            mgr4.shutdown()
    finally:
        _cleanup_tree(root4)

    # 5. Timeout validation outside M (including overflow int, bool, NaN, inf, neg, and zero-budget check).
    mgr5 = _new_mgr(environ=_make_env(tmpfs_root))
    for bad in (True, False, -1, -0.001, float("nan"), float("inf"), float("-inf"), 10**400, "5"):
        with pytest.raises(ValueError):
            mgr5.shutdown(timeout_s=bad)  # type: ignore[arg-type]
    assert mgr5.shutdown(timeout_s=0) is True  # Idle -> True on zero budget!

    # 6. Shutdown ordered AFTER job commit preserves the committed job receipt!
    mgr5._startup_for_test(run_probe=False)
    res_post = mgr5._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
    assert res_post.payload == {"page_count": 1}
    assert mgr5.shutdown() is True


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A10 owner death cascade, silent fallback, and thread disposal")
def test_a10_owner_death_cascade_silent_fallback_and_thread_disposal(tmp_path):
    # 1. Owner abnormal death AFTER READY with live native child (while API process stays alive!):
    #    Linux thread-bound PR_SET_PDEATHSIG(SIGKILL) kills BOTH worker AND native child; flock retained!
    root_ready = _make_private_tmpfs_root("cdiff-a10-ready-")
    try:
        native_pid_file = tmp_path / "a10_native_pid"
        worker_ready_fifo = tmp_path / "a10_worker_ready.fifo"
        os.mkfifo(worker_ready_fifo, 0o600)
        entry_native = tmp_path / "a10_native_worker.py"
        entry_native.write_text(
            "import os, subprocess, sys\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.core.scan_ocr_config import set_parent_death_sigkill\n"
            "from app.extractors.ocr import sandbox\n"
            "expected_ppid = int(sys.argv[1])\n"
            "assert set_parent_death_sigkill(expected_ppid)\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "child = sandbox.contained_popen([sys.executable, '-I', '-c', 'import sys; sys.stdin.read()'], as_bytes=None, cpu_seconds=10, stdin=subprocess.PIPE)\n"
            f"open({str(native_pid_file)!r}, 'w').write(str(child.pid))\n"
            f"wfd = os.open({str(worker_ready_fifo)!r}, os.O_WRONLY); os.write(wfd, f'{{os.getpid()}}\\n'.encode()); os.close(wfd)\n"
            "child.wait()\n",
            encoding="utf-8",
        )
        code_ready = (
            "import fcntl, json, os, select, sys, threading, time\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.core.scan_ocr_worker import OsOps, ScanContainmentManager, ScanOCRContainmentUnavailableError\n"
            "worker_pid = []\n"
            "def _on_poll(wpid, census):\n"
            f"    if os.path.exists({str(native_pid_file)!r}):\n"
            "        worker_pid.append(wpid)\n"
            "        raise SystemExit(1)  # Kill creating owner thread while API stays alive!\n"
            "mgr = ScanContainmentManager()\n"
            "out = {}\n"
            "def _run():\n"
            "    mgr._startup_for_test(run_probe=False)\n"
            "    # Read FIFO in background so worker proceeds past fifo open.\n"
            "    def _drain():\n"
            f"        fd = os.open({str(worker_ready_fifo)!r}, os.O_RDONLY); os.read(fd, 64); os.close(fd)\n"
            "    dt = threading.Thread(target=_drain, daemon=True); dt.start()\n"
            "    try:\n"
            f"        mgr._run_job_for_test('intake_count', {{}}, worker_entry={str(entry_native)!r}, on_poll=_on_poll)\n"
            "    except ScanOCRContainmentUnavailableError as exc:\n"
            "        out['reason'] = exc.reason\n"
            "    wp = worker_pid[0]\n"
            f"    np = int(open({str(native_pid_file)!r}).read().strip())\n"
            "    # Wait for kernel PR_SET_PDEATHSIG cascade to kill BOTH worker and native child while API stays alive!\n"
            "    dl = time.monotonic() + 5.0\n"
            "    while time.monotonic() < dl:\n"
            "        try:\n"
            "            r, _ = os.waitpid(wp, os.WNOHANG)\n"
            "        except ChildProcessError:\n"
            "            pass\n"
            "        if (not os.path.exists(f'/proc/{wp}')) and (not os.path.exists(f'/proc/{np}')):\n"
            "            break\n"
            "        select.poll().poll(10)\n"
            "    out['worker_dead'] = not os.path.exists(f'/proc/{wp}')\n"
            "    out['native_dead'] = not os.path.exists(f'/proc/{np}')\n"
            "    out['diag'] = {k: mgr.host_diagnostics[k] for k in ('owner_dead', 'is_latched', 'is_open')}\n"
            "    out['shut'] = mgr.shutdown(timeout_s=0.1)\n"
            f"    lfd = os.open({str(root_ready / '.scan_ocr_root.lock')!r}, os.O_RDWR)\n"
            "    try:\n"
            "        fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
            "        out['flock_held'] = False\n"
            "    except BlockingIOError:\n"
            "        out['flock_held'] = True\n"
            "    finally:\n"
            "        os.close(lfd)\n"
            "t = threading.Thread(target=_run); t.start(); t.join(timeout=15.0)\n"
            "print(json.dumps(out))\n"
        )
        dr = _run_py_subprocess(tmp_path, "a10_after_ready", code_ready, env=_make_env(root_ready))
        assert dr["reason"] == "owner_dead"
        assert dr["worker_dead"] is True
        assert dr["native_dead"] is True
        assert dr["diag"] == {"owner_dead": True, "is_latched": True, "is_open": False}
        assert dr["shut"] is False
        assert dr["flock_held"] is True
    finally:
        _cleanup_tree(root_ready)

    # 2. Separate suppress-finally and suppress-notify cases (plus mid-retirement death preserving first_fault).
    for sup_mode in ("suppress_finally_only", "suppress_notify_only"):
        root_mid = _make_private_tmpfs_root(f"cdiff-a10-{sup_mode}-")
        try:
            code_mid = (
                "import fcntl, json, os, sys, threading\n"
                f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
                "from app.core.scan_ocr_worker import OsOps, ScanContainmentManager, ScanOCRContainmentUnavailableError\n"
                "def _die_mid_retire(site):\n"
                "    if site == 'retire_before_lock_close':\n"
                "        raise SystemExit(1)\n"
                "mgr = ScanContainmentManager(ops=OsOps(fault_hook=_die_mid_retire))\n"
                f"if {sup_mode!r} == 'suppress_finally_only': mgr._suppress_owner_finally_for_test = True\n"
                f"if {sup_mode!r} == 'suppress_notify_only': mgr._suppress_owner_notify_for_test = True\n"
                "out = {}\n"
                "def _run():\n"
                "    mgr._startup_for_test(run_probe=False)\n"
                "    mgr._first_fault = 'prior_sticky_fault'\n"
                "    out['shut'] = mgr.shutdown(timeout_s=2.0)\n"
                "    d = mgr.host_diagnostics\n"
                "    out['owner_dead'] = d['owner_dead']\n"
                "    out['first_fault'] = d['first_fault']\n"
                "    out['latch_reason'] = d['latch_reason']\n"
                "    try:\n"
                "        mgr.run_job('intake_count', {})\n"
                "    except ScanOCRContainmentUnavailableError as exc:\n"
                "        out['job_reason'] = exc.reason\n"
                f"    lfd = os.open({str(root_mid / '.scan_ocr_root.lock')!r}, os.O_RDWR)\n"
                "    try:\n"
                "        fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB)\n"
                "        out['flock_held'] = False\n"
                "    except BlockingIOError:\n"
                "        out['flock_held'] = True\n"
                "    finally:\n"
                "        os.close(lfd)\n"
                "t = threading.Thread(target=_run); t.start(); t.join(timeout=10.0)\n"
                "print(json.dumps(out))\n"
            )
            dm = _run_py_subprocess(tmp_path, f"a10_{sup_mode}", code_mid, env=_make_env(root_mid))
            assert dm["shut"] is False
            assert dm["owner_dead"] is True
            assert dm["first_fault"] == "prior_sticky_fault"
            assert dm["latch_reason"] == "prior_sticky_fault"
            assert dm["job_reason"] == "owner_dead"
            assert dm["flock_held"] is True
        finally:
            _cleanup_tree(root_mid)

    # 2b. Owner death BEFORE BOOT (no READY written, worker exits on READY wait without touching document, flock retained).
    root_bb = _make_private_tmpfs_root("cdiff-a10-preboot-")
    try:
        doc_mark = tmp_path / "a10_preboot_doc"
        entry_bb = tmp_path / "a10_preboot_child.py"
        entry_bb.write_text(
            "import os, select\n"
            "p = select.poll(); p.register(4, select.POLLIN)\n"
            "ev = p.poll(250)\n"
            "if ev and os.read(4, 1) == b'R':\n"
            f"    open({str(doc_mark)!r}, 'w').write('BAD')\n"
            "os._exit(10)\n",
            encoding="utf-8",
        )
        code_bb = (
            "import fcntl, json, os, select, sys, threading, time\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.core.scan_ocr_worker import OsOps, ScanContainmentManager, ScanOCRContainmentUnavailableError\n"
            "spawned = []\n"
            "real_sp = os.posix_spawn\n"
            "def _sp(*a, **kw):\n"
            "    p = real_sp(*a, **kw); spawned.append(p); return p\n"
            "def _die(site):\n"
            "    if site == 'job_after_spawn_store': raise SystemExit(1)\n"
            "mgr = ScanContainmentManager(ops=OsOps(posix_spawn=_sp, fault_hook=_die))\n"
            "out = {}\n"
            "def _run():\n"
            "    mgr._startup_for_test(run_probe=False)\n"
            "    try:\n"
            f"        mgr._run_job_for_test('intake_count', {{}}, worker_entry={str(entry_bb)!r})\n"
            "    except ScanOCRContainmentUnavailableError as exc:\n"
            "        out['reason'] = exc.reason\n"
            "    dl = time.monotonic() + 5.0\n"
            "    while time.monotonic() < dl:\n"
            "        r, _ = os.waitpid(spawned[0], os.WNOHANG)\n"
            "        if r == spawned[0]: break\n"
            "        select.poll().poll(10)\n"
            "    out['child_reaped'] = not os.path.exists(f'/proc/{spawned[0]}')\n"
            f"    lfd = os.open({str(root_bb / '.scan_ocr_root.lock')!r}, os.O_RDWR)\n"
            "    try:\n"
            "        fcntl.flock(lfd, fcntl.LOCK_EX | fcntl.LOCK_NB); out['flock_held'] = False\n"
            "    except BlockingIOError:\n"
            "        out['flock_held'] = True\n"
            "    finally:\n"
            "        os.close(lfd)\n"
            "t = threading.Thread(target=_run); t.start(); t.join(timeout=10.0)\n"
            "print(json.dumps(out))\n"
        )
        dbb = _run_py_subprocess(tmp_path, "a10_before_boot", code_bb, env=_make_env(root_bb))
        assert dbb == {"reason": "owner_dead", "child_reaped": True, "flock_held": True}
        assert not doc_mark.exists()
    finally:
        _cleanup_tree(root_bb)

    # 3. Thread & anchor disposal across 10 clean & failed generations + normal exit (no os._exit) even with 1 parked daemon!
    root_cyc = _make_private_tmpfs_root("cdiff-a10-cycle-")
    try:
        code_cyc = (
            "import json, os, sys, threading\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.core.scan_ocr_worker import OsOps, ScanContainmentManager, ScanOCRContainmentUnavailableError, _anchor_count\n"
            "out = {}\n"
            "def _run():\n"
            "    base_threads = threading.active_count()\n"
            "    for i in range(6):\n"
            "        m = ScanContainmentManager()\n"
            "        m._startup_for_test(run_probe=False)\n"
            "        assert m.shutdown(timeout_s=5.0) is True\n"
            "    # Failed startup (preflight fail) leaves zero anchors and zero threads.\n"
            "    m_bad = ScanContainmentManager(environ={'OCR_FIRST_CLASS_ENABLED': '1', 'OCR_FIRST_CLASS_TMP_ROOT': '/nonexistent-a10'})\n"
            "    try:\n"
            "        m_bad._startup_for_test(run_probe=False)\n"
            "    except ScanOCRContainmentUnavailableError:\n"
            "        pass\n"
            "    assert m_bad.shutdown(timeout_s=5.0) is True\n"
            "    out['threads_after_cycles'] = threading.active_count()\n"
            "    out['base_threads'] = base_threads\n"
            "    out['anchors_after_cycles'] = _anchor_count()\n"
            "t = threading.Thread(target=_run); t.start(); t.join(timeout=15.0)\n"
            "print(json.dumps(out))\n"
        )
        dc = _run_py_subprocess(tmp_path, "a10_cycle", code_cyc, env=_make_env(root_cyc))
        assert dc["threads_after_cycles"] == dc["base_threads"]
        assert dc["anchors_after_cycles"] == 0
    finally:
        _cleanup_tree(root_cyc)


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A11 atomic accounting, stale recovery, env refresh, and sigaction ABI/drift")
def test_a11_atomic_accounting_stale_recovery_env_refresh_and_sigchld_drift(tmp_path, tmpfs_root, monkeypatch):
    from app.core import scan_ocr_config as cfg

    entry_ok = tmp_path / "a11_ok.py"
    entry_ok.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )

    # 1. Stale accounting snapshot on tuple allocation failure -> None in host_diagnostics, U(diagnostics_stale) on 5 getters,
    #    authoritative scalars stay meaningful, then recovery to exact counters!
    fail_snap = {"n": 0}

    def _oom_snap(site: str) -> None:
        if site == "accounting_before_snapshot" and fail_snap["n"] > 0:
            fail_snap["n"] -= 1
            raise MemoryError("tuple alloc failed")

    mgr = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(fault_hook=_oom_snap))
    mgr._startup_for_test(run_probe=False)
    try:
        # Inject failure on BOTH reservation and release snapshots during job 1 -> ends stale!
        fail_snap["n"] = 2
        res = mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
        assert res.payload == {"page_count": 1}
        assert mgr.is_open is True
        assert mgr.is_latched is False
        assert mgr.shutdown_pending is False
        d_stale = mgr.host_diagnostics
        assert d_stale["diagnostics_stale"] is True
        for k in ("reserved_bytes", "reserved_inodes", "quarantined_bytes", "quarantined_inodes", "quarantine_count", "quarantine_records"):
            assert d_stale[k] is None
        for getter in (
            lambda: mgr.reserved_bytes,
            lambda: mgr.reserved_inodes,
            lambda: mgr.quarantined_bytes,
            lambda: mgr.quarantined_inodes,
            lambda: mgr.quarantine_records,
        ):
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc_st:
                getter()
            assert exc_st.value.reason == "diagnostics_stale"

        # Next job runs with healthy snapshot -> recovers exact counters and clears diagnostics_stale!
        # Concurrently sample host_diagnostics from a reader thread to assert tear-free atomic accounting views.
        stop_read = threading.Event()
        torn_errors: list[str] = []
        read_count = {"n": 0}

        def _concurrent_reader():
            p = select.poll()
            while not stop_read.is_set():
                d = mgr.raw.host_diagnostics
                read_count["n"] += 1
                if not d["diagnostics_stale"]:
                    recs = d["quarantine_records"]
                    if d["quarantine_count"] != len(recs) or d["quarantined_bytes"] != sum(r.reserved_bytes for r in recs):
                        torn_errors.append(f"torn={d}")
                p.poll(1)

        rt = threading.Thread(target=_concurrent_reader, daemon=True)
        rt.start()
        try:
            res2 = mgr._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
        finally:
            stop_read.set()
            rt.join(timeout=5.0)
        assert torn_errors == [] and read_count["n"] >= 5
        assert res2.payload == {"page_count": 1}
        d_ok = mgr.host_diagnostics
        assert d_ok["diagnostics_stale"] is False
        assert mgr.reserved_bytes == 0 and mgr.quarantined_bytes == 0 and mgr.quarantine_records == ()
    finally:
        assert mgr.shutdown() is True

    # 2. Explicit environ preserved vs environ=None refreshed across restarts.
    root_e1 = _make_private_tmpfs_root("cdiff-a11-e1-")
    root_e2 = _make_private_tmpfs_root("cdiff-a11-e2-")
    try:
        mgr_exp = _new_mgr(environ=_make_env(root_e1))
        monkeypatch.setenv("OCR_FIRST_CLASS_TMP_ROOT", str(root_e2))
        mgr_exp._startup_for_test(run_probe=False)
        assert mgr_exp.raw._current_generation.root_path == str(root_e1)
        assert mgr_exp.shutdown() is True

        for k, v in _make_env(root_e1).items():
            monkeypatch.setenv(k, v)
        mgr_dyn = _new_mgr(environ=None)
        mgr_dyn._startup_for_test(run_probe=False)
        assert mgr_dyn.raw._current_generation.root_path == str(root_e1)
        assert mgr_dyn.shutdown() is True
        monkeypatch.setenv("OCR_FIRST_CLASS_TMP_ROOT", str(root_e2))
        mgr_dyn._startup_for_test(run_probe=False)
        assert mgr_dyn.raw._current_generation.root_path == str(root_e2)
        assert mgr_dyn.shutdown() is True
    finally:
        _cleanup_tree(root_e1)
        _cleanup_tree(root_e2)

    # 3. SA_SIGINFO union handling: when SA_SIGINFO is set and sa_sigaction == 1 (same bits as SIG_IGN), MUST PASS!
    #    When SA_SIGINFO is NOT set and sa_handler == SIG_IGN -> sigchld_ignored; when SA_NOCLDWAIT set -> sigchld_nocldwait!
    desc = cfg.get_qualified_sigaction_abi()
    assert desc is not None
    for flags_val, handler_val, expect_ok, expect_reason in (
        (desc.sa_siginfo, desc.sig_ign, True, None),  # SA_SIGINFO set: do NOT compare sa_handler union against SIG_IGN!
        (0, desc.sig_ign, False, "sigchld_ignored"),
        (desc.sa_nocldwait, 0, False, "sigchld_nocldwait"),
        (desc.sa_siginfo | desc.sa_nocldwait, 0, False, "sigchld_nocldwait"),
        (0, 0, True, None),
    ):
        def _fake_sigaction(signum, act, oldact_ptr):
            oldact_ptr._obj.sa_flags = flags_val
            oldact_ptr._obj.handler_union.sa_handler = handler_val
            return 0

        mock_libc = SimpleNamespace(sigaction=_fake_sigaction)
        ok_s, r_s = cfg.check_sigchld_disposition(abi_descriptor=desc, libc=mock_libc)
        assert ok_s is expect_ok and r_s == expect_reason

    # Negative ABI checks: wrong flags, wrong machine, None descriptor fail BEFORE FFI.
    assert cfg.validate_sigaction_abi_descriptor(None) == (False, "sigaction_abi_unqualified")
    bad_arch = cfg.SigactionABIDescriptor(**{**{f: getattr(desc, f) for f in desc.__dataclass_fields__}, "machine": "mips64"})
    assert cfg.check_sigchld_disposition(abi_descriptor=bad_arch) == (False, "sigaction_abi_unqualified")
    bad_flags = cfg.SigactionABIDescriptor(**{**{f: getattr(desc, f) for f in desc.__dataclass_fields__}, "sa_nocldwait": 0})
    assert cfg.check_sigchld_disposition(abi_descriptor=bad_flags) == (False, "sigaction_abi_unqualified")

    # Unsupported libc / old glibc (2.31) / GIL disabled -> fail closed with 503.
    with monkeypatch.context() as mp:
        mp.setattr(cfg, "detect_glibc_version", lambda: (2, 31))
        assert cfg.check_linux_primitives() == (False, "unsupported_libc")
        mp.setattr(cfg, "detect_glibc_version", lambda: None)
        assert cfg.check_linux_primitives() == (False, "unsupported_libc")
    with monkeypatch.context() as mp:
        mp.setattr(cfg, "check_gil_enabled", lambda: (False, "gil_disabled"))
        assert cfg.check_linux_primitives() == (False, "gil_disabled")

    # 4. Real subprocesses with real SIG_IGN and real SA_NOCLDWAIT -> clean pre-qualification Start refusal!
    code_sigign = (
        "import json, signal, sys, threading\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "from app.core.scan_ocr_worker import ScanContainmentManager, ScanOCRContainmentUnavailableError\n"
        "signal.signal(signal.SIGCHLD, signal.SIG_IGN)\n"
        "out = {}\n"
        "def _run():\n"
        "    m = ScanContainmentManager()\n"
        "    try: m._startup_for_test(run_probe=False)\n"
        "    except ScanOCRContainmentUnavailableError as exc: out['reason'] = exc.reason\n"
        "    out['latched'] = m.is_latched\n"
        "    out['shut'] = m.shutdown()\n"
        "t = threading.Thread(target=_run); t.start(); t.join(timeout=5.0)\n"
        "print(json.dumps(out))\n"
    )
    ds = _run_py_subprocess(tmp_path, "a11_sigign", code_sigign, env=_make_env(tmpfs_root))
    assert ds == {"reason": "sigchld_ignored", "latched": False, "shut": True}

    code_nocldwait = (
        "import ctypes, json, signal, sys, threading\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "from app.core.scan_ocr_config import get_qualified_sigaction_abi\n"
        "from app.core.scan_ocr_worker import ScanContainmentManager, ScanOCRContainmentUnavailableError\n"
        "desc = get_qualified_sigaction_abi()\n"
        "libc = ctypes.CDLL(None, use_errno=True)\n"
        "ptr_t = ctypes.POINTER(desc.struct_type)\n"
        "libc.sigaction.argtypes = [ctypes.c_int, ptr_t, ptr_t]\n"
        "libc.sigaction.restype = ctypes.c_int\n"
        "act = desc.struct_type()\n"
        "act.sa_flags = desc.sa_nocldwait\n"
        "assert libc.sigaction(desc.sigchld, ctypes.byref(act), None) == 0\n"
        "out = {}\n"
        "def _run():\n"
        "    m = ScanContainmentManager()\n"
        "    try: m._startup_for_test(run_probe=False)\n"
        "    except ScanOCRContainmentUnavailableError as exc: out['reason'] = exc.reason\n"
        "    out['latched'] = m.is_latched\n"
        "    out['shut'] = m.shutdown()\n"
        "t = threading.Thread(target=_run); t.start(); t.join(timeout=5.0)\n"
        "print(json.dumps(out))\n"
    )
    dn = _run_py_subprocess(tmp_path, "a11_nocldwait", code_nocldwait, env=_make_env(tmpfs_root))
    assert dn == {"reason": "sigchld_nocldwait", "latched": False, "shut": True}

    # 5. Post-qualification SIGCHLD drift -> LATCHES sticky first_fault, blocks dispatch, retires cleanly (MINOR 3)!
    drift_on = {"drifted": False}

    def _drift_sigaction() -> tuple[bool, str | None]:
        if drift_on["drifted"]:
            return False, "sigchld_ignored"
        return cfg.check_sigchld_disposition()

    mgr_d = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(sigaction_check=_drift_sigaction))
    mgr_d._startup_for_test(run_probe=False)
    try:
        drift_on["drifted"] = True
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc_dr:
            mgr_d._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
        assert exc_dr.value.reason == "sigchld_ignored"
        assert mgr_d.is_latched is True
        assert mgr_d.latch_reason == "sigchld_ignored"
        assert mgr_d.host_diagnostics["lifecycle"] == "Closed"  # MINOR 3 automatic retirement!
        _assert_all_shared_slots_free()
    finally:
        assert mgr_d.shutdown() is True


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A12 Round-2 regressions, close reuse, SIGINT contention, and inventory coverage")
def test_a12_r2_regressions_close_reuse_sigint_contention_and_inventory_coverage(tmp_path, tmpfs_root):
    from app.core.scan_ocr_worker import TRANSITION_INVENTORY

    entry_ok = tmp_path / "a12_ok.py"
    entry_ok.write_text(
        "import json, os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "job_dir = sys.argv[2]\n"
        "with open(os.path.join(job_dir, 'result.json'), 'w') as fh: json.dump({'page_count': 1}, fh)\n"
        "with open(os.path.join(job_dir, 'status.json'), 'w') as fh: json.dump({'ok': True}, fh)\n",
        encoding="utf-8",
    )

    # ── R2.2: Post-acquire MemoryError unwinds known permit; ambiguous acquire/release latches & retains slot ──
    root_r22 = _make_private_tmpfs_root("cdiff-r22-")
    try:
        boom_once = {"on": True}

        def _oom_after_acq(site: str) -> None:
            if site == "job_after_sem_acquire" and boom_once["on"]:
                boom_once["on"] = False
                raise MemoryError("post-acquire OOM")

        mgr_r22 = _new_mgr(environ=_make_env(root_r22), ops=OsOps(fault_hook=_oom_after_acq))
        mgr_r22._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc_22:
                mgr_r22._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
            assert exc_22.value.reason == "parent_memory_error"
            assert mgr_r22.is_open is True  # Known-boundary OOM cleanly released permit without latching!
            _assert_all_shared_slots_free()
        finally:
            assert mgr_r22.shutdown() is True

        # Ambiguous semaphore acquire (rebound semaphore raising MemoryError inside acquire -> NO compensating release!).
        rel_calls = {"n": 0}

        class _AmbigAcquireSem:
            def acquire(self, blocking=True, timeout=-1):
                raise MemoryError("ambiguous acquire inside Condition.__exit__")

            def release(self):
                rel_calls["n"] += 1

        worker.worker_slots = _AmbigAcquireSem()  # type: ignore[assignment]
        mgr_amb = _new_mgr(environ=_make_env(root_r22))
        mgr_amb._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc_amb:
                mgr_amb._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
            assert exc_amb.value.reason == "semaphore_acquire_ambiguous"
            assert rel_calls["n"] == 0, "Never call release() as compensation for ambiguous acquire!"
            assert mgr_amb.is_latched is True
        finally:
            worker.worker_slots = threading.BoundedSemaphore(config.MAX_ACTIVE_WORKERS)
            assert mgr_amb.shutdown() is True
    finally:
        _cleanup_tree(root_r22)

    # ── R2.3: Post-mkdir MemoryError retains full reservation charge and quarantines (never uncharged dir!) ──
    root_r23 = _make_private_tmpfs_root("cdiff-r23-")
    try:
        def _oom_after_mkdir(site: str) -> None:
            if site == "job_after_mkdir":
                raise MemoryError("post-mkdir OOM")

        mgr_r23 = _new_mgr(environ=_make_env(root_r23), ops=OsOps(fault_hook=_oom_after_mkdir))
        mgr_r23._startup_for_test(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr_r23._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
            expected_b = SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
            expected_i = SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_inodes
            assert mgr_r23.is_latched is True
            assert mgr_r23.reserved_bytes == expected_b
            assert mgr_r23.reserved_inodes == expected_i
            assert mgr_r23.quarantined_bytes == expected_b
            assert mgr_r23.quarantined_inodes == expected_i
            assert any(p.name.startswith("job-") for p in root_r23.iterdir())
            _assert_all_shared_slots_free()
        finally:
            assert mgr_r23.shutdown() is True
    finally:
        _cleanup_tree(root_r23)

    # ── R2.4: Repeat shutdown paused BEFORE flock close -> waiter 1 times out False, waiter 2 waits for unlock! ──
    root_r24 = _make_private_tmpfs_root("cdiff-r24-")
    try:
        at_lock = threading.Event()
        release_lock = threading.Event()

        def _pause_lock(site: str) -> None:
            if site == "retire_before_lock_close":
                at_lock.set()
                release_lock.wait(timeout=10.0)

        mgr_r24 = _new_mgr(environ=_make_env(root_r24), ops=OsOps(fault_hook=_pause_lock))
        mgr_r24._startup_for_test(run_probe=False)
        w1 = submit_off_main(mgr_r24.raw.shutdown, timeout_s=0.05)
        w2 = submit_off_main(mgr_r24.raw.shutdown, timeout_s=5.0)
        assert at_lock.wait(timeout=5.0)
        assert w1.result(timeout=5.0) is False
        # Flock MUST still be held!
        probe_fd = os.open(root_r24 / ".scan_ocr_root.lock", os.O_RDWR)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(probe_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(probe_fd)
        release_lock.set()
        assert w2.result(timeout=5.0) is True
        probe_fd2 = os.open(root_r24 / ".scan_ocr_root.lock", os.O_RDWR)
        try:
            fcntl.flock(probe_fd2, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(probe_fd2, fcntl.LOCK_UN)
        finally:
            os.close(probe_fd2)
    finally:
        _cleanup_tree(root_r24)

    # ── R2.5: Shutdown/cancel racing at job_before_terminal_commit suppresses candidate acceptance ──
    root_r25 = _make_private_tmpfs_root("cdiff-r25-")
    try:
        at_commit = threading.Event()
        release_commit = threading.Event()

        def _pause_commit(site: str) -> None:
            if site == "job_before_terminal_commit":
                at_commit.set()
                release_commit.wait(timeout=5.0)

        mgr_r25 = _new_mgr(environ=_make_env(root_r25), ops=OsOps(fault_hook=_pause_commit))
        mgr_r25._startup_for_test(run_probe=False)
        try:
            jf = submit_off_main(mgr_r25.raw._run_job_for_test, "intake_count", {}, worker_entry=str(entry_ok))
            assert at_commit.wait(timeout=5.0)
            sf = submit_off_main(mgr_r25.raw.shutdown, timeout_s=5.0)
            assert _wait_for_condition(lambda: mgr_r25.shutdown_pending is True, timeout_s=5.0)
            release_commit.set()
            with pytest.raises(ScanOCRCancelledError):
                jf.result(timeout=5.0)
            assert sf.result(timeout=5.0) is True
            _assert_all_shared_slots_free()
        finally:
            release_commit.set()
            mgr_r25.shutdown()
    finally:
        _cleanup_tree(root_r25)

    # ── R2.6: End-to-end duplicate keys, huge 5000-digit int, list error_code, lone surrogate rejected cleanly ──
    root_r26 = _make_private_tmpfs_root("cdiff-r26-")
    try:
        mgr_r26 = _new_mgr(environ=_make_env(root_r26))
        mgr_r26._startup_for_test(run_probe=False)
        try:
            for idx, (exit_c, st_raw, res_raw) in enumerate((
                (0, '{"ok": true}', '{"page_count": 1, "page_count": 2}'),
                (0, '{"ok": true}', '{"page_count": ' + ("9" * 5000) + "}"),
                (0, '{"ok": true, "ok": false}', '{"page_count": 1}'),
                (0, '{"ok": true}', '{"page_count": 1, "bad": "\\uD800"}'),
                (10, '{"ok": false, "error_code": ["INVALID_PAGE"]}', ""),
                (10, '{"ok": false, "error_code": "INVALID_PAGE", "detail": [1, 2]}', ""),
                (10, '{"ok": false, "error_code": "\\uD800"}', ""),
            )):
                ep = tmp_path / f"r26_case_{idx}.py"
                ep.write_text(
                    "import os, sys\n"
                    "os.write(3, b'BOOT\\n'); os.close(3)\n"
                    "assert os.read(4, 1) == b'R'; os.close(4)\n"
                    "jd = sys.argv[2]\n"
                    f"open(os.path.join(jd, 'status.json'), 'wb').write({st_raw.encode('utf-8')!r})\n"
                    f"open(os.path.join(jd, 'result.json'), 'wb').write({res_raw.encode('utf-8')!r})\n"
                    f"os._exit({exit_c})\n",
                    encoding="utf-8",
                )
                with pytest.raises(worker.WorkerCrashedError):
                    mgr_r26._run_job_for_test("intake_count", {}, worker_entry=str(ep))
                assert mgr_r26.is_open is True
                _assert_all_shared_slots_free()
        finally:
            assert mgr_r26.shutdown() is True
    finally:
        _cleanup_tree(root_r26)

    # ── R2.7: First manifest read-pin fstat EIO leaks ZERO FDs ──
    root_r27 = _make_private_tmpfs_root("cdiff-r27-")
    try:
        from app.core import scan_ocr_worker as sow

        real_fstat = os.fstat
        fail_next_pin = {"armed": False, "fired": False}

        def _arm_pin_fstat(site: str) -> None:
            if site == "job_after_file_pin_open" and not fail_next_pin["fired"]:
                fail_next_pin["armed"] = True

        def _eio_on_pin_fstat(fd: int):
            if fail_next_pin["armed"]:
                fail_next_pin["armed"] = False
                fail_next_pin["fired"] = True
                raise OSError(errno.EIO, "injected pin fstat EIO")
            return real_fstat(fd)

        mgr_r27 = _new_mgr(environ=_make_env(root_r27), ops=OsOps(fault_hook=_arm_pin_fstat))
        mgr_r27._startup_for_test(run_probe=False)
        fds_before = len(os.listdir("/proc/self/fd"))
        orig_fstat = sow.os.fstat
        sow.os.fstat = _eio_on_pin_fstat  # type: ignore[assignment]
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr_r27._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
            assert fail_next_pin["fired"] is True
            assert mgr_r27.is_latched is True
            assert mgr_r27.shutdown() is True
            # After generation retirement, ZERO FDs leaked (exact count <= pre-job count!).
            assert len(os.listdir("/proc/self/fd")) <= fds_before
            _assert_all_shared_slots_free()
        finally:
            sow.os.fstat = orig_fstat  # type: ignore[assignment]
            mgr_r27.shutdown()
    finally:
        _cleanup_tree(root_r27)

    # ── H2 Linux late close errno (EINTR, EIO, EBADF, pre-call retry) + FD number reuse ──
    for close_mode in ("pre_call_retry", "eintr_reuse", "eio_reuse", "ebadf_unresolved"):
        root_cl = _make_private_tmpfs_root(f"cdiff-a12-{close_mode}-")
        try:
            code_cl = (
                "import errno, json, os, sys, threading\n"
                f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
                "from app.core.scan_ocr_worker import OsOps, ScanContainmentManager\n"
                f"mode = {close_mode!r}\n"
                "real_close = os.close\n"
                "target_fd = {'fd': None, 'reused_fd': None, 'close_calls_on_target': 0, 'pre_failed': False}\n"
                "def _hook(site):\n"
                "    if site == 'retire_before_lock_close':\n"
                "        target_fd['fd'] = mgr._current_generation.fd_slots.lock_fd.fd\n"
                "        if mode == 'pre_call_retry' and not target_fd['pre_failed']:\n"
                "            target_fd['pre_failed'] = True\n"
                "            raise MemoryError('provable pre-call error')\n"
                "def _close(fd):\n"
                "    if target_fd['fd'] is not None and fd == target_fd['fd']:\n"
                "        target_fd['close_calls_on_target'] += 1\n"
                "        if mode == 'eintr_reuse':\n"
                "            real_close(fd)\n"
                "            # Immediately reuse that exact numeric FD before returning EINTR!\n"
                "            target_fd['reused_fd'] = os.open(os.devnull, os.O_RDONLY | os.O_CLOEXEC)\n"
                "            raise OSError(errno.EINTR, 'Interrupted system call')\n"
                "        if mode == 'eio_reuse':\n"
                "            real_close(fd)\n"
                "            target_fd['reused_fd'] = os.open(os.devnull, os.O_RDONLY | os.O_CLOEXEC)\n"
                "            raise OSError(errno.EIO, 'Input/output error')\n"
                "        if mode == 'ebadf_unresolved':\n"
                "            real_close(fd)\n"
                "            raise OSError(errno.EBADF, 'Bad file descriptor')\n"
                "    return real_close(fd)\n"
                "mgr = ScanContainmentManager(ops=OsOps(close=_close, fault_hook=_hook))\n"
                "out = {}\n"
                "def _run():\n"
                "    mgr._startup_for_test(run_probe=False)\n"
                "    out['shut'] = mgr.shutdown(timeout_s=2.0)\n"
                "    d = mgr.host_diagnostics\n"
                "    out['lifecycle'] = d['lifecycle']\n"
                "    out['is_latched'] = d['is_latched']\n"
                "    out['first_fault'] = d['first_fault']\n"
                "    out['close_calls'] = target_fd['close_calls_on_target']\n"
                "    if target_fd['reused_fd'] is not None:\n"
                "        # Reused FD MUST still be open and valid (never double-closed!).\n"
                "        os.fstat(target_fd['reused_fd'])\n"
                "        out['reused_intact'] = True\n"
                "        real_close(target_fd['reused_fd'])\n"
                "    else:\n"
                "        out['reused_intact'] = None\n"
                "t = threading.Thread(target=_run); t.start(); t.join(timeout=10.0)\n"
                "print(json.dumps(out))\n"
            )
            dc = _run_py_subprocess(tmp_path, f"a12_{close_mode}", code_cl, env=_make_env(root_cl))
            if close_mode == "pre_call_retry":
                assert dc["shut"] is True and dc["lifecycle"] == "Closed" and dc["is_latched"] is False and dc["close_calls"] == 1
            elif close_mode == "eintr_reuse":
                assert dc["shut"] is True and dc["lifecycle"] == "Closed" and dc["is_latched"] is False
                assert dc["close_calls"] == 1 and dc["reused_intact"] is True
            elif close_mode == "eio_reuse":
                assert dc["shut"] is True and dc["lifecycle"] == "Closed" and dc["is_latched"] is True
                assert dc["first_fault"] == f"fd_close_error:{errno.EIO}"
                assert dc["close_calls"] == 1 and dc["reused_intact"] is True
            elif close_mode == "ebadf_unresolved":
                assert dc["shut"] is False and dc["lifecycle"] == "Closing" and dc["is_latched"] is True
                assert dc["first_fault"] == "fd_close_ebadf" and dc["close_calls"] == 1
        finally:
            _cleanup_tree(root_cl)

    # ── Real repeated SIGINT under legacy semaphore contention + waiter + rebound semaphore (R2.1 / R2.2) ──
    root_sig = _make_private_tmpfs_root("cdiff-a12-sigint-")
    try:
        code_sig = (
            "import json, os, signal, sys, threading\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.core import config, worker\n"
            "from app.core.scan_ocr_worker import ScanContainmentManager\n"
            "from app.core.worker import WorkerBusyError\n"
            "# Rebind semaphore and occupy 1 slot with a legacy thread + waiter while main thread absorbs repeated SIGINT!\n"
            "worker.worker_slots = threading.BoundedSemaphore(config.MAX_ACTIVE_WORKERS)\n"
            "hold_ev = threading.Event()\n"
            "got_legacy = threading.Event()\n"
            "def _legacy_holder():\n"
            "    assert worker.worker_slots.acquire(blocking=True)\n"
            "    got_legacy.set()\n"
            "    hold_ev.wait(timeout=10.0)\n"
            "    worker.worker_slots.release()\n"
            "lt = threading.Thread(target=_legacy_holder, daemon=True); lt.start()\n"
            "assert got_legacy.wait(timeout=5.0)\n"
            "mgr = ScanContainmentManager()\n"
            "out = {'sigints': 0}\n"
            "done_ev = threading.Event()\n"
            "def _scan_thread():\n"
            "    mgr._startup_for_test(run_probe=False)\n"
            f"    res = mgr._run_job_for_test('intake_count', {{}}, worker_entry={str(entry_ok)!r})\n"
            "    out['payload'] = res.payload\n"
            "    out['shut'] = mgr.shutdown(timeout_s=5.0)\n"
            "    done_ev.set()\n"
            "st = threading.Thread(target=_scan_thread); st.start()\n"
            "for _ in range(3):\n"
            "    try:\n"
            "        os.kill(os.getpid(), signal.SIGINT)\n"
            "        # Trigger Python signal handler delivery on main thread.\n"
            "        done_ev.wait(timeout=0.05)\n"
            "    except KeyboardInterrupt:\n"
            "        out['sigints'] += 1\n"
            "st.join(timeout=10.0)\n"
            "hold_ev.set(); lt.join(timeout=5.0)\n"
            "# Both slots must be free!\n"
            "assert worker.worker_slots.acquire(blocking=False) and worker.worker_slots.acquire(blocking=False)\n"
            "worker.worker_slots.release(); worker.worker_slots.release()\n"
            "print(json.dumps(out))\n"
        )
        dsig = _run_py_subprocess(tmp_path, "a12_sigint_sem", code_sig, env=_make_env(root_sig))
        assert dsig["sigints"] >= 1
        assert dsig["payload"] == {"page_count": 1}
        assert dsig["shut"] is True
    finally:
        _cleanup_tree(root_sig)

    # ── 100% TRANSITION_INVENTORY coverage + systematic single-shot & sustained Regime 2A MemoryError sweep ──
    visited_sites: set[str] = set()
    root_cov = _make_private_tmpfs_root("cdiff-a12-cov-")
    try:
        mgr_cov = _new_mgr(environ=_make_env(root_cov), ops=OsOps(fault_hook=visited_sites.add))
        mgr_cov._startup_for_test(run_probe=False)
        res_cov = mgr_cov._run_job_for_test("intake_count", {}, worker_entry=str(entry_ok))
        assert res_cov.payload == {"page_count": 1}
        assert mgr_cov.shutdown() is True
    finally:
        _cleanup_tree(root_cov)

    missing_sites = set(TRANSITION_INVENTORY.keys()) - visited_sites
    assert missing_sites == set(), f"Uncovered TRANSITION_INVENTORY sites: {sorted(missing_sites)}"

    # Isolated subprocess sweep: single-shot AND sustained Regime 2A MemoryError across representative sites
    # (startup, staging, dispatch, stop, artifact, cleanup, retire) -> safe unwind or fail-closed retention!
    sweep_sites = (
        "startup_after_proc_open",
        "startup_after_lock_open",
        "startup_after_flock",
        "job_before_sem_acquire",
        "job_after_sem_acquire",
        "job_before_mkdir",
        "job_after_mkdir",
        "job_after_dir_open",
        "job_after_file_open",
        "job_after_file_pin_open",
        "job_after_pipe_create",
        "job_after_dup_create",
        "job_before_dispatch_decision",
        "job_after_spawn_store",
        "job_before_ready_decision",
        "job_before_artifact_decode",
        "job_before_scratch_cleanup",
        "job_before_sem_release",
        "job_before_terminal_commit",
        "retire_before_root_close",
    )
    code_sweep = (
        "import json, os, sys, threading\n"
        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
        "from app.core import config, worker\n"
        "from app.core.scan_ocr_worker import OsOps, ScanContainmentManager, ScanOCRContainmentUnavailableError\n"
        f"sites = {sweep_sites!r}\n"
        f"entry_ok = {str(entry_ok)!r}\n"
        "results = {}\n"
        "def _run_one(site, sustained, root_dir):\n"
        "    worker.worker_slots = threading.BoundedSemaphore(config.MAX_ACTIVE_WORKERS)\n"
        "    triggered = {'on': False, 'fired': False}\n"
        "    def _hook(s):\n"
        "        if s == site and not triggered['fired']:\n"
        "            triggered['fired'] = True\n"
        "            if sustained: triggered['on'] = True\n"
        "            raise MemoryError(f'oom@{s}')\n"
        "        if sustained and triggered['on']:\n"
        "            raise MemoryError(f'sustained@{s}')\n"
        "    env = {'OCR_FIRST_CLASS_ENABLED': '1', 'OCR_FIRST_CLASS_TMP_ROOT': root_dir,\n"
        "           'OCR_FIRST_CLASS_SWAP_ATTESTED': '1', 'OCR_FIRST_CLASS_COREDUMP_ATTESTED': '1'}\n"
        "    m = ScanContainmentManager(environ=env, ops=OsOps(fault_hook=_hook))\n"
        "    if site.startswith('startup_'):\n"
        "        try:\n"
        "            m._startup_for_test(run_probe=False)\n"
        "            return 'unexpected_ok'\n"
        "        except (ScanOCRContainmentUnavailableError, MemoryError):\n"
        "            m.shutdown(timeout_s=1.0)\n"
        "            return 'safe_startup_fail'\n"
        "    m._startup_for_test(run_probe=False)\n"
        "    if site.startswith('retire_'):\n"
        "        ok = m.shutdown(timeout_s=1.0)\n"
        "        return 'safe_retire_ok' if ok else 'safe_retire_retained'\n"
        "    try:\n"
        "        res = m._run_job_for_test('intake_count', {}, worker_entry=entry_ok)\n"
        "        # Only job_before_sem_release single-shot retries pre-call release and succeeds cleanly!\n"
        "        ok_s = m.shutdown(timeout_s=1.0)\n"
        "        return 'safe_retry_ok' if (site == 'job_before_sem_release' and ok_s) else 'unexpected_ok'\n"
        "    except (ScanOCRContainmentUnavailableError, MemoryError):\n"
        "        m.shutdown(timeout_s=1.0)\n"
        "        return 'safe_job_fail'\n"
        "import tempfile, shutil\n"
        "xdg = os.environ['XDG_RUNTIME_DIR']\n"
        "def _worker():\n"
        "    for mode_name, sustained in (('single', False), ('sustained', True)):\n"
        "        for s in sites:\n"
        "            rdir = tempfile.mkdtemp(prefix='cdiff-sw-', dir=xdg)\n"
        "            os.chmod(rdir, 0o700)\n"
        "            try:\n"
        "                results[f'{mode_name}:{s}'] = _run_one(s, sustained, rdir)\n"
        "            finally:\n"
        "                shutil.rmtree(rdir, ignore_errors=True)\n"
        "t = threading.Thread(target=_worker); t.start(); t.join(timeout=60.0)\n"
        "print(json.dumps(results))\n"
    )
    dsweep = _run_py_subprocess(tmp_path, "a12_oom_sweep", code_sweep, timeout_s=60.0)
    assert len(dsweep) == len(sweep_sites) * 2
    bad_sweep = {k: v for k, v in dsweep.items() if v == "unexpected_ok"}
    assert bad_sweep == {}, f"Unexpected OK outcomes under Regime 2A OOM sweep: {bad_sweep}"


@pytest.mark.skipif(not _IS_LINUX, reason="Linux A13 Gate L pre-BOOT API SIGKILL crash & TestClient compatibility")
def test_a13_gate_l_pre_boot_api_sigkill_and_testclient_compat(tmp_path):
    from fastapi.testclient import TestClient
    from app.main import app

    # 1. Pre-BOOT API process SIGKILL crash: worker stalled BEFORE BOOT/READY never touches document,
    #    kernel FD close causes worker READY/BOOT failure & exit, flock released by kernel, restart sees residue!
    root = _make_private_tmpfs_root("cdiff-a13-preboot-")
    try:
        barrier_fifo = tmp_path / "a13_preboot_barrier.fifo"
        os.mkfifo(barrier_fifo, 0o600)
        doc_marker = tmp_path / "a13_doc_touched"
        preboot_entry = tmp_path / "a13_preboot_worker.py"
        preboot_entry.write_text(
            "import os, select, sys\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.core.scan_ocr_config import set_parent_death_sigkill\n"
            "expected_ppid = int(sys.argv[1])\n"
            f"bfd = os.open({str(barrier_fifo)!r}, os.O_WRONLY); os.write(bfd, f'{{os.getpid()}}\\n'.encode()); os.close(bfd)\n"
            "# Wait on READY pipe (FD 4) without sending BOOT; API SIGKILL closes FD 4 writer -> immediate EOF!\n"
            "p = select.poll(); p.register(4, select.POLLIN)\n"
            "ev = p.poll(5000)\n"
            "data = os.read(4, 1) if ev else b''\n"
            "if data == b'R':\n"
            f"    open({str(doc_marker)!r}, 'w').write('BAD')\n"
            "os._exit(10)\n",
            encoding="utf-8",
        )
        api_script = tmp_path / "a13_preboot_api.py"
        api_script.write_text(
            "import os, sys, threading\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.core.scan_ocr_worker import ScanContainmentManager\n"
            "mgr = ScanContainmentManager()\n"
            "def _run():\n"
            "    mgr._startup_for_test(run_probe=False)\n"
            f"    mgr._run_job_for_test('intake_count', {{}}, worker_entry={str(preboot_entry)!r})\n"
            "t = threading.Thread(target=_run); t.start(); t.join()\n",
            encoding="utf-8",
        )
        api_env = dict(os.environ)
        api_env.update(_make_env(root))
        api_proc = subprocess.Popen([sys.executable, str(api_script)], env=api_env)
        try:
            bfd = _open_fifo_bounded(barrier_fifo, os.O_RDONLY, timeout_s=10.0)
            try:
                worker_pid = int(_read_line_fd(bfd, time.monotonic() + 10.0).decode("ascii").strip())
            finally:
                os.close(bfd)
            os.kill(api_proc.pid, signal.SIGKILL)
            api_proc.wait(timeout=5.0)
            assert _wait_for_condition(lambda: not os.path.exists(f"/proc/{worker_pid}"), timeout_s=5.0)
            assert not doc_marker.exists()
        finally:
            if api_proc.poll() is None:
                api_proc.kill()
                api_proc.wait(timeout=5.0)

        # Kernel released flock on API death; restart acquires flock, sees job-* residue, refuses startup_residue!
        assert any(p.name.startswith("job-") for p in root.iterdir())
        mgr_r = _new_mgr(environ=_make_env(root))
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc_r:
                mgr_r.startup()
            assert exc_r.value.reason == "startup_residue"
            assert mgr_r.is_latched is True
        finally:
            assert mgr_r.shutdown() is True
    finally:
        _cleanup_tree(root)

    # 2. Starlette TestClient compatibility check (default opt-out path).
    with TestClient(app) as client:
        r_h = client.get("/api/v1/health")
        assert r_h.status_code == 200
        r_s = client.post("/api/v1/ocr/sessions")
        assert r_s.status_code == 404 and r_s.json()["error_code"] == "OCR_DISABLED"


@pytest.fixture
def settlement_worker(tmp_path):
    entry = tmp_path / "settlement_worker.py"
    entry.write_text(
        "import os, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "os.chdir(sys.argv[2])\n"
        "open('result.json', 'w').write('{\"page_count\": 1}')\n"
        "open('status.json', 'w').write('{\"ok\": true}')\n",
        encoding="utf-8",
    )
    return str(entry)


def _assert_settlement_flock(root, *, held):
    fd = os.open(root / ".scan_ocr_root.lock", os.O_RDWR | os.O_CLOEXEC)
    try:
        if held:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        else:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    finally:
        os.close(fd)


@pytest.mark.parametrize("effect", ["pipe", "dup", "manifest", "startup", "proc_stat"])
def test_r3_f1_lost_fd_return(tmpfs_root, monkeypatch, settlement_worker, effect):
    real_open, real_pipe, real_fcntl = os.open, os.pipe2, fcntl.fcntl
    missing = []
    manager = _new_mgr(environ=_make_env(tmpfs_root))
    if effect != "startup":
        manager._startup_for_test(run_probe=False)

    def capture(*fds):
        missing.extend(fds)
        raise MemoryError("FD syscall completed before its return was lost")

    def wrapped_open(path, flags, *args, **kwargs):
        fd = real_open(path, flags, *args, **kwargs)
        if not missing and kwargs.get("dir_fd") is not None and (
            (effect == "manifest" and path == "manifest.json" and not flags & os.O_CREAT)
            or (effect == "proc_stat" and path == f"{os.getpid()}/stat")
        ):
            capture(fd)
        if not missing and effect == "startup" and path == "/proc":
            capture(fd)
        return fd

    def wrapped_pipe(flags):
        fds = real_pipe(flags)
        if effect == "pipe" and not missing:
            capture(*fds)
        return fds

    def wrapped_fcntl(fd, command, *args):
        result = real_fcntl(fd, command, *args)
        if effect == "dup" and command == fcntl.F_DUPFD_CLOEXEC and not missing:
            capture(result)
        return result

    monkeypatch.setattr(os, "open", wrapped_open)
    monkeypatch.setattr(os, "pipe2", wrapped_pipe)
    monkeypatch.setattr(fcntl, "fcntl", wrapped_fcntl)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as failed:
            if effect == "startup":
                manager._startup_for_test(run_probe=False)
            else:
                manager._run_job_for_test("intake_count", {}, worker_entry=settlement_worker)
        assert missing
        for fd in missing:
            os.fstat(fd)
        assert failed.value.reason == "fd_acquire_ambiguous"
        assert manager.latch_reason == "fd_acquire_ambiguous"
        assert manager.shutdown(timeout_s=0) is False
        assert manager.host_diagnostics["owner_dead"] is False
        if effect != "startup":
            expected_charge = 0 if effect == "proc_stat" else SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
            assert manager.quarantined_bytes == expected_charge
            _assert_settlement_flock(tmpfs_root, held=True)
        _assert_all_shared_slots_free()
    finally:
        for fd in missing:
            os.close(fd)


@pytest.mark.parametrize("intent", ["old_gap", "shutdown", "token", "expiry", "contended_expiry"])
def test_r3_f2_candidate_terminal_order(tmpfs_root, monkeypatch, settlement_worker, intent):
    from app.core import scan_ocr_worker as sow

    token = ScanCancelToken()
    entry = threading.Event()
    resume = threading.Event()
    contended = threading.Event()
    offset = 0.0
    manager = None
    original = sow.ScanContainmentManager._checkpoint_decision

    def barrier():
        entry.set()
        assert resume.wait(5)

    def checkpoint(self, gen, job, deadline, ops):
        decision = original(self, gen, job, deadline, ops)
        if intent == "old_gap" and job.phase == "FINISHING":
            # Reproduce shutdown after the old acceptance had dropped M.
            assert manager.shutdown(timeout_s=0) is False
            _assert_settlement_flock(tmpfs_root, held=True)
            entry.set()
        return decision

    def hook(site):
        if intent != "old_gap" and site == "job_before_terminal_commit":
            barrier()

    monkeypatch.setattr(sow.ScanContainmentManager, "_checkpoint_decision", checkpoint)
    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(
        fault_hook=hook, monotonic=lambda: time.monotonic() + offset,
    ))
    manager._startup_for_test(run_probe=False)
    manager_lock = manager.raw._lock

    class ObserveContention:
        def acquire(self, blocking=True):
            acquired = manager_lock.acquire(blocking)
            if not blocking and not acquired:
                contended.set()
            return acquired

        def release(self):
            manager_lock.release()

    if intent == "contended_expiry":
        manager.raw._lock = ObserveContention()
    future = submit_off_main(manager.raw._run_job_for_test, "intake_count", {},
                             worker_entry=settlement_worker, cancel_token=token, timeout_s=10)
    try:
        if intent != "old_gap":
            assert entry.wait(5)
            if intent == "shutdown":
                assert manager.shutdown(timeout_s=0) is False
                _assert_settlement_flock(tmpfs_root, held=True)
            elif intent == "token":
                token.cancel()
            elif intent == "expiry":
                offset = 11
            else:
                with manager_lock:
                    resume.set()
                    assert contended.wait(5)
                    offset = 11
        resume.set()
        if intent in ("shutdown", "token") or entry.is_set() and intent == "old_gap":
            with pytest.raises(ScanOCRCancelledError):
                future.result(timeout=5)
        elif intent in ("expiry", "contended_expiry"):
            with pytest.raises(worker.WorkerTimeoutError):
                future.result(timeout=5)
        else:
            result = future.result(timeout=5)
            assert not entry.is_set(), "shutdown crossed a separate FINISHING checkpoint"
            assert result.payload == {"page_count": 1}
        _assert_all_shared_slots_free()
    finally:
        resume.set()
        assert manager.shutdown()


@pytest.mark.parametrize("repeat", [False, True])
def test_r3_f3_waitpid_receipt_survives_oom(tmpfs_root, settlement_worker, repeat):
    receipts = []
    after = []

    def waitpid(pid, flags):
        receipt = os.waitpid(pid, flags)
        receipts.append(receipt)
        return receipt

    def waitid(*args):
        assert not receipts, "waitid replayed after consuming the child"
        return os.waitid(*args)

    def hook(site):
        if site == "job_after_waitpid_store":
            after.append(site)
            if repeat or len(after) == 1:
                raise MemoryError("after exact receipt")

    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(waitpid=waitpid, waitid=waitid, fault_hook=hook))
    manager._startup_for_test(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as failed:
            manager._run_job_for_test("intake_count", {}, worker_entry=settlement_worker)
        assert len(receipts) == len(after) == 1
        pid, status = receipts[0]
        assert pid > 0 and status == 0 and not Path(f"/proc/{pid}").exists()
        assert failed.value.reason == "parent_memory_error"
        assert manager.is_open and manager.reserved_bytes == 0
        _assert_all_shared_slots_free()
    finally:
        assert manager.shutdown(timeout_s=0.25)


def test_r3_f4_expiry_precedes_late_shutdown(tmpfs_root, settlement_worker):
    entered, release = threading.Event(), threading.Event()
    spawned = []
    clock = _FakeClock()

    def spawn(*args, **kwargs):
        pid = os.posix_spawn(*args, **kwargs)
        spawned.append(pid)
        entered.set()
        assert release.wait(5)
        return pid

    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(
        posix_spawn=spawn, monotonic=clock.monotonic,
    ))
    manager._startup_for_test(run_probe=False)
    future = submit_off_main(manager.raw._run_job_for_test, "intake_count", {},
                             worker_entry=settlement_worker, timeout_s=0.2)
    try:
        assert entered.wait(5)
        clock.advance(0.2 + STOP_VERIFY_TIMEOUT_SECONDS + 0.101)
        assert manager.shutdown(timeout_s=0) is False
        _assert_settlement_flock(tmpfs_root, held=True)
    finally:
        release.set()
    with pytest.raises(ScanOCRContainmentUnavailableError):
        future.result(timeout=5)
    assert manager.shutdown()
    assert manager.latch_reason.startswith("stop_")
    assert manager.quarantined_bytes == SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
    assert not Path(f"/proc/{spawned[0]}").exists()
    assert worker.worker_slots.acquire(blocking=False)
    assert not worker.worker_slots.acquire(blocking=False)


@pytest.mark.parametrize("fault_at", [None, "revalidate", "after_census"])
def test_r3_f5_live_native_after_clean_exit(tmpfs_root, tmp_path, monkeypatch, fault_at):
    from app.core import scan_ocr_worker as scan

    entry = tmp_path / "live_native.py"
    native_path = tmp_path / "native"
    entry.write_text(
        "import os, subprocess, sys\n"
        "os.write(3, b'BOOT\\n'); os.close(3)\n"
        "assert os.read(4, 1) == b'R'; os.close(4)\n"
        "child = subprocess.Popen(['/bin/sleep', '30'])\n"
        f"open({str(native_path)!r}, 'w').write(str(child.pid))\n"
        "os.chdir(sys.argv[2])\n"
        "open('result.json', 'w').write('{\"page_count\": 1}')\n"
        "open('status.json', 'w').write('{\"ok\": true}')\n",
        encoding="utf-8",
    )
    leaders = []
    ready = False
    fail_clock = False
    injected = False
    revalidate = scan.revalidate_pinned_procfs
    census = scan.census_process_group

    def revalidate_with_fault(*args, **kwargs):
        nonlocal injected
        if fault_at == "revalidate" and ready and not injected:
            injected = True
            raise MemoryError("before terminal census")
        return revalidate(*args, **kwargs)

    def census_with_fault(*args, **kwargs):
        nonlocal fail_clock
        result = census(*args, **kwargs)
        if fault_at == "after_census" and ready and result.live_members and not injected:
            fail_clock = True
        return result

    def monotonic():
        nonlocal fail_clock, injected
        if fail_clock and threading.get_ident() == owner:
            fail_clock = False
            injected = True
            raise MemoryError("after live terminal census")
        return time.monotonic()

    def spawn(*args, **kwargs):
        nonlocal owner
        owner = threading.get_ident()
        pid = os.posix_spawn(*args, **kwargs)
        leaders.append(pid)
        return pid

    def hook(site):
        nonlocal ready
        if site == "job_after_ready_write":
            ready = True

    def waitid(idtype, pid, flags):
        # Force observation of the real EXIT_OK and its surviving native at the first
        # post-READY poll, with no race against the runtime census.
        return os.waitid(idtype, pid, flags & ~os.WNOHANG if ready else flags)

    owner = None
    monkeypatch.setattr(scan, "revalidate_pinned_procfs", revalidate_with_fault)
    monkeypatch.setattr(scan, "census_process_group", census_with_fault)
    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(
        posix_spawn=spawn, waitid=waitid, fault_hook=hook,
        monotonic=monotonic if fault_at == "after_census" else time.monotonic,
    ))
    manager._startup_for_test(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as failed:
            manager._run_job_for_test("intake_count", {}, worker_entry=str(entry))
        assert injected is (fault_at is not None)
        assert ready and failed.value.reason == "live_member_after_clean_exit"
        assert manager.shutdown(timeout_s=0.25)
        assert not Path(f"/proc/{leaders[0]}").exists()
        native = int(native_path.read_text())
        try:
            raw = Path(f"/proc/{native}/stat").read_text()
        except FileNotFoundError:
            pass
        else:
            assert parse_proc_stat(raw)[0] == "Z"
        assert manager.quarantined_bytes == SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
        assert worker.worker_slots.acquire(blocking=False)
        assert not worker.worker_slots.acquire(blocking=False)
    finally:
        if leaders and Path(f"/proc/{leaders[0]}").exists():
            os.killpg(leaders[0], signal.SIGKILL)
            os.waitpid(leaders[0], 0)


def test_r3_f6_bad_pin_cannot_retire_flock(tmpfs_root):
    pins = {}
    closes = []

    def close(fd):
        closes.append(fd)
        if fd == pins.get("root"):
            os.close(fd)
            raise OSError(errno.EBADF, "original root pin invalid, alias remains")
        os.close(fd)

    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(close=close))
    manager._startup_for_test(run_probe=False)
    slots = manager.raw._current_generation.fd_slots
    pins["root"], lock = slots.root_fd.fd, slots.lock_fd.fd
    closes.clear()
    alias = os.dup(pins["root"])
    try:
        assert manager.shutdown(timeout_s=0.25) is False
        assert manager.latch_reason == "fd_close_ebadf"
        os.fstat(alias)
        assert lock not in closes
        _assert_settlement_flock(tmpfs_root, held=True)
    finally:
        os.close(alias)


@pytest.mark.parametrize("site", ["ops_once", "ops_always", "record_once", "record_always", "append_always"])
def test_r3_f7_settlement_allocation_failure(tmpfs_root, monkeypatch, settlement_worker, site):
    from app.core import scan_ocr_worker as sow

    def unlink(*args, **kwargs):
        raise OSError(errno.EBUSY, "scratch stays")

    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(unlink=unlink))
    manager._startup_for_test(run_probe=False)
    calls = []

    def fail(factory, *args, **kwargs):
        calls.append(site)
        if site.endswith("always") or len(calls) == 1:
            raise MemoryError(site)
        return factory(*args, **kwargs)

    if site.startswith("ops"):
        monkeypatch.setattr(sow, "OsOps", lambda *args, **kwargs: fail(OsOps, *args, **kwargs))
    elif site.startswith("record"):
        original = sow.QuarantineRecord
        monkeypatch.setattr(sow, "QuarantineRecord", lambda *args, **kwargs: fail(original, *args, **kwargs))
    else:
        class FailedAppend(list):
            def append(self, item):
                fail(super().append, item)
        manager.raw._owner_quarantine_list = FailedAppend()

    with pytest.raises(ScanOCRContainmentUnavailableError) as failed:
        manager._run_job_for_test("intake_count", {}, worker_entry=settlement_worker)
    assert calls
    assert not manager.host_diagnostics["owner_dead"]
    _assert_all_shared_slots_free()
    if site.startswith("ops"):
        assert failed.value.reason == "parent_memory_error"
        assert manager.is_open and manager.reserved_bytes == 0
    else:
        assert manager.latch_reason == "cleanup_os_error"
        diag = manager.host_diagnostics
        assert diag["diagnostics_stale"] is site.endswith("always")
        if diag["diagnostics_stale"]:
            assert diag["quarantined_bytes"] is diag["quarantine_count"] is None
            with pytest.raises(ScanOCRContainmentUnavailableError, match="stale"):
                _ = manager.quarantine_records
        else:
            assert diag["quarantine_count"] == 1
            assert diag["quarantined_bytes"] == SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
    assert manager.shutdown()
    _assert_settlement_flock(tmpfs_root, held=False)


@pytest.mark.parametrize("mode", ["pre_start", "certified", "ambiguous"])
def test_r3_f8_bootstrap_error_prebuilt(tmpfs_root, monkeypatch, mode):
    from app.core import scan_ocr_worker as sow

    armed = False

    def make_error(*args, **kwargs):
        if armed and kwargs.get("reason") in ("bootstrap_no_launch", "bootstrap_ambiguous"):
            raise MemoryError("bootstrap exception allocation")
        return ScanOCRContainmentUnavailableError(*args, **kwargs)

    def hook(site):
        nonlocal armed
        if site == "startup_before_thread_start":
            armed = True
            if mode == "pre_start":
                raise RuntimeError("before Thread.start")

    def start(thread):
        if mode == "certified":
            raise RuntimeError("can't start new thread")
        raise RuntimeError("uncertified refusal")

    monkeypatch.setattr(sow, "ScanOCRContainmentUnavailableError", make_error)
    before = sow._anchor_count()
    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(fault_hook=hook, thread_start=start))
    manager.raw._certify_thread_start_for_test = mode == "certified"
    with pytest.raises(ScanOCRContainmentUnavailableError) as failed:
        manager._startup_for_test(run_probe=False)
    assert manager.raw._current_generation.startup_req.done
    assert sow._anchor_count() == before + (mode == "ambiguous")
    assert failed.value.reason == ("bootstrap_ambiguous" if mode == "ambiguous" else "bootstrap_no_launch")
    assert manager.shutdown(timeout_s=0) is (mode != "ambiguous")


@pytest.mark.parametrize("mutation", ["unlink", "rmdir"])
def test_r3_f7_resume_scratch_verification_after_real_mutation(tmpfs_root, monkeypatch, settlement_worker, mutation):
    real_fstat = os.fstat
    mutated = set()
    faulted = False

    def fstat(fd):
        nonlocal faulted
        st = real_fstat(fd)
        if mutated and not faulted and st.st_nlink == 0:
            faulted = True
            raise MemoryError("stat result allocation after verified syscall return")
        return st

    def unlink(name, *, dir_fd):
        assert name not in mutated, "unlink was replayed"
        os.unlink(name, dir_fd=dir_fd)
        if mutation == "unlink":
            mutated.add(name)

    def rmdir(name, *, dir_fd):
        assert name not in mutated, "rmdir was replayed"
        os.rmdir(name, dir_fd=dir_fd)
        if mutation == "rmdir":
            mutated.add(name)

    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(unlink=unlink, rmdir=rmdir))
    manager._startup_for_test(run_probe=False)
    monkeypatch.setattr(os, "fstat", fstat)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as failed:
            manager._run_job_for_test("intake_count", {}, worker_entry=settlement_worker)
        assert failed.value.reason == "parent_memory_error"
        assert faulted
        assert manager.is_open and manager.reserved_bytes == 0
        assert not list(tmpfs_root.glob("job-*"))
        _assert_all_shared_slots_free()
    finally:
        assert manager.shutdown()


@pytest.mark.parametrize("site", ["api_rss", "vanishing_pid"])
def test_r4_f1_late_proc_close_is_sticky(tmpfs_root, tmp_path, monkeypatch, settlement_worker, site):
    gate_fd = None
    other = None
    terminal = ready = False
    closed = []
    path = f"/proc/{os.getpid()}/statm"
    read = os.read
    entry = Path(settlement_worker)

    if site == "api_rss":
        gate = tmp_path / "exit"
        os.mkfifo(gate)
        gate_fd = os.open(gate, os.O_RDWR | os.O_CLOEXEC)
        with entry.open("a") as f:
            f.write(f"with open({str(gate)!r}, 'rb') as gate: assert gate.read(1) == b'X'\n")
    else:
        other = subprocess.Popen(["/bin/cat"], stdin=subprocess.PIPE)
        path = f"/proc/{other.pid}/stat"

    def hook(point):
        nonlocal ready
        if point == "job_after_ready_write":
            ready = True

    def waitid(idtype, pid, flags):
        nonlocal terminal
        receipt = os.waitid(idtype, pid, flags & ~os.WNOHANG if ready and other else flags)
        terminal = receipt is not None
        return receipt

    def read_proc(fd, size):
        if other and terminal and not closed and os.readlink(f"/proc/self/fd/{fd}") == path:
            other.stdin.close()
            assert other.wait(timeout=5) == 0
            assert not Path(path).exists()
            # Model procfs reporting a vanished entry on its outstanding read.
            raise FileNotFoundError(errno.ENOENT, "process disappeared", path)
        return read(fd, size)

    def close(fd):
        target = os.readlink(f"/proc/self/fd/{fd}")
        os.close(fd)
        if target == path and (site == "api_rss" and ready or site == "vanishing_pid" and terminal) and not closed:
            closed.append(fd)
            if gate_fd is not None:
                os.write(gate_fd, b"X")
            raise OSError(errno.EIO, "late close error")

    monkeypatch.setattr(os, "read", read_proc)
    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(close=close, waitid=waitid, fault_hook=hook))
    try:
        manager._startup_for_test(run_probe=False)
        gen = manager.raw._current_ticket.generation
        with pytest.raises(ScanOCRContainmentUnavailableError) as failed:
            manager._run_job_for_test("intake_count", {}, worker_entry=settlement_worker)
        assert closed and failed.value.reason == "fd_close_error:5"
        slot = gen.fd_slots.proc_read_fd
        assert slot.retired and slot.fd == -1 and slot.close_errno == errno.EIO
        assert slot.custody_fault() == manager.latch_reason == "fd_close_error:5"
        with pytest.raises(RuntimeError):
            slot.reset_for_reuse()
        assert not gen.unresolved_custody
        assert not manager.is_open
        assert manager.shutdown()
        _assert_settlement_flock(tmpfs_root, held=False)
        assert manager.quarantined_bytes == SCAN_JOB_ENVELOPES["intake_count"].scratch_reservation_bytes
        _assert_all_shared_slots_free()
    finally:
        if gate_fd is not None:
            os.close(gate_fd)
        if other is not None and other.poll() is None:
            other.communicate(timeout=5)
        manager.shutdown(timeout_s=0.25)


@pytest.mark.parametrize("overdue", [False, True])
def test_r4_f2_reap_clock_retry_exhaustion(tmpfs_root, settlement_worker, overdue):
    clock = _FakeClock()
    ready = False
    owner = None
    receipts = []
    failures = []

    def hook(site):
        nonlocal ready
        if site == "job_after_ready_write":
            ready = True

    def waitid(idtype, pid, flags):
        assert not receipts, "wait after consuming reap"
        return os.waitid(idtype, pid, flags & ~os.WNOHANG if ready else flags)

    def waitpid(pid, flags):
        nonlocal owner
        assert not receipts, "second consuming wait"
        receipt = os.waitpid(pid, flags)
        assert receipt == (pid, 0)
        if overdue:
            clock.advance(STOP_VERIFY_TIMEOUT_SECONDS + 0.5)
        owner = threading.get_ident()
        receipts.append(receipt)
        return receipt

    def monotonic():
        if threading.get_ident() == owner and len(failures) < 3:
            failures.append(clock.monotonic())
            raise MemoryError("reap budget clock")
        return clock.monotonic()

    def unexpected_signal(*args):
        pytest.fail("signalled clean or already-reaped process")

    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(
        monotonic=monotonic, waitid=waitid, waitpid=waitpid, fault_hook=hook,
        kill=unexpected_signal, killpg=unexpected_signal,
    ))
    manager._startup_for_test(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as failed:
            manager._run_job_for_test("intake_count", {}, worker_entry=settlement_worker)
        assert len(failures) == 3 and len(receipts) == 1
        assert not Path(f"/proc/{receipts[0][0]}").exists()
        assert failed.value.reason == manager.latch_reason == "stop_reap_timeout"
        assert not manager.is_open
        assert manager.shutdown()
        _assert_settlement_flock(tmpfs_root, held=False)
        envelope = SCAN_JOB_ENVELOPES["intake_count"]
        assert manager.reserved_bytes == manager.quarantined_bytes == envelope.scratch_reservation_bytes
        assert manager.reserved_inodes == manager.quarantined_inodes == envelope.scratch_reservation_inodes
        assert any(tmpfs_root.glob("job-*"))
        assert worker.worker_slots.acquire(blocking=False)
        assert not worker.worker_slots.acquire(blocking=False)
    finally:
        manager.shutdown(timeout_s=0.25)


@pytest.mark.parametrize("site", ["clock", "fallback_poll"])
def test_r4_f4_idle_owner_survives_memory_error(tmpfs_root, monkeypatch, settlement_worker, site):
    owner = None
    armed = threading.Event()
    injected = threading.Event()
    poll = select.poll

    def monotonic():
        if site == "clock" and armed.is_set() and not injected.is_set():
            if threading.get_ident() == owner and sys._getframe(1).f_code.co_name == "_owner_serve_loop":
                injected.set()
                raise MemoryError("idle clock")
        return time.monotonic()

    def poll_with_fault():
        if site == "fallback_poll" and armed.is_set() and not injected.is_set():
            if threading.get_ident() == owner and sys._getframe(1).f_code.co_name == "_sleep_poll":
                injected.set()
                raise MemoryError("fallback poll allocation")
        return poll()

    def hook(point):
        nonlocal owner
        if point == "startup_before_open_commit":
            owner = threading.get_ident()

    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(monotonic=monotonic, fault_hook=hook))
    condition = manager.raw._cond
    wait = condition.wait

    def wait_with_fault(*args, **kwargs):
        if site == "fallback_poll" and armed.is_set() and not injected.is_set() and threading.get_ident() == owner:
            raise MemoryError("idle condition waiter allocation")
        return wait(*args, **kwargs)

    monkeypatch.setattr(condition, "wait", wait_with_fault)
    monkeypatch.setattr(select, "poll", poll_with_fault)
    manager._startup_for_test(run_probe=False)
    try:
        assert manager._run_job_for_test("intake_count", {}, worker_entry=settlement_worker).payload == {"page_count": 1}
        armed.set()
        with condition:
            condition.notify_all()
        assert injected.wait(5)
        assert manager._run_job_for_test("intake_count", {}, worker_entry=settlement_worker).payload == {"page_count": 1}
        assert manager.is_open and not manager.host_diagnostics["owner_dead"]
        _assert_settlement_flock(tmpfs_root, held=True)
        assert manager.shutdown(timeout_s=0.25)
        _assert_settlement_flock(tmpfs_root, held=False)
    finally:
        manager.shutdown(timeout_s=0.25)


@pytest.mark.parametrize("site", ["format", "constructor"])
def test_r4_f5_startup_error_falls_back_then_retires(tmpfs_root, monkeypatch, site):
    class FaultType(type):
        def __getattribute__(cls, name):
            if name == "__name__" and site == "format":
                raise MemoryError("startup error reason formatting")
            return super().__getattribute__(name)

    class StartupFault(Exception, metaclass=FaultType):
        pass

    init = ScanOCRContainmentUnavailableError.__init__
    injected = []
    receipts = []

    def error_init(self, *args, **kwargs):
        if site == "constructor" and kwargs.get("reason") == "startup_exception:StartupFault":
            injected.append(True)
            raise MemoryError("startup error construction")
        init(self, *args, **kwargs)

    def hook(point):
        if point == "startup_before_open_commit":
            _assert_settlement_flock(tmpfs_root, held=True)
            raise StartupFault()

    def waitpid(pid, flags):
        receipt = os.waitpid(pid, flags)
        receipts.append(receipt)
        return receipt

    monkeypatch.setattr(ScanOCRContainmentUnavailableError, "__init__", error_init)
    manager = _new_mgr(environ=_make_env(tmpfs_root), ops=OsOps(fault_hook=hook, waitpid=waitpid))
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as failed:
            manager.startup()
        assert len(receipts) == 1 and receipts[0][0] > 0, "real startup probe must have been reaped"
        assert not Path(f"/proc/{receipts[0][0]}").exists()
        assert len(injected) == (site == "constructor")
        assert failed.value.reason == "startup_memory_error"
        assert manager.is_latched and not manager.host_diagnostics["owner_dead"]
        assert manager.shutdown()
        _assert_settlement_flock(tmpfs_root, held=False)
        _assert_all_shared_slots_free()
    finally:
        manager.shutdown(timeout_s=0.25)


@pytest.mark.parametrize("delay_lease_exit", [False, True], ids=["settlement", "lease-drain"])
def test_p2b_lifespan_shutdown_during_real_count(tmpfs_root, monkeypatch, make_pdf, delay_lease_exit):
    import asyncio
    from app import main
    from app.core import scan_ocr_worker as sow
    from app.core.scan_ocr_jobs import count_staged_scan
    from app.services.scan_ocr_storage import ScanStorage, StorageUsage

    worker_spawned = threading.Event()
    watch_worker = threading.Event()
    resume_worker = threading.Event()
    release_lease = threading.Event()
    worker_shutdowns = []

    def pause_spawned_worker(site):
        if watch_worker.is_set() and site == "job_before_ready_decision":
            worker_spawned.set()
            assert resume_worker.wait(10)

    env = _make_env(tmpfs_root)
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv("OCR_FIRST_CLASS_ORIGIN", "http://localhost:5173")
    manager = ScanContainmentManager(environ=env, ops=OsOps(fault_hook=pause_spawned_worker))
    monkeypatch.setattr(sow, "get_default_manager", lambda: manager)
    # The P2a fixture qualifies a tmpfs subdirectory. Dedicated-mount checks have separate tests.
    storage = ScanStorage(tmpfs_root, os.open(tmpfs_root, os.O_RDONLY | os.O_DIRECTORY))
    monkeypatch.setattr(main, "_prepare_scan_storage", lambda root: storage)
    real_shutdown = main._lifespan_sync_shutdown
    source_pdf = make_pdf(["Example"])

    def count():
        with storage.session() as session, session.stage(len(source_pdf)) as artifact:
            artifact.write(source_pdf)
            with artifact.lease() as source:
                try:
                    return count_staged_scan(source, session, manager=manager, cancel_token=ScanCancelToken())
                finally:
                    assert release_lease.wait(10)

    def shutdown(grant):
        assert grant.revoked
        resume_worker.set()
        clean = real_shutdown(grant)
        worker_shutdowns.append(clean)
        if not delay_lease_exit:
            release_lease.set()
            # Finish the request first to isolate the custody decision from the drain race.
            job.exception(timeout=10)
        return clean

    monkeypatch.setattr(main, "_lifespan_sync_shutdown", shutdown)

    async def run():
        nonlocal job
        async with main._lifespan(main.app):
            assert main.app.state.scan_intake is not None
            watch_worker.set()
            job = submit_off_main(count)
            assert worker_spawned.wait(10)
            if delay_lease_exit and hasattr(storage, "_drained"):
                wait = storage._drained.wait

                def release_on_wait(timeout):
                    assert worker_shutdowns == [True]
                    assert storage._root_fd >= 0
                    release_lease.set()
                    return wait(timeout)

                monkeypatch.setattr(storage._drained, "wait", release_on_wait)

    job = None
    try:
        asyncio.run(run())
        assert worker_shutdowns == [True]
        with pytest.raises(ScanOCRCancelledError):
            job.result(timeout=10)
        assert not off_main(lambda: manager.is_latched)
        assert off_main(lambda: (manager.quarantined_bytes, manager.quarantined_inodes)) == (0, 0)
        assert storage.snapshot() == StorageUsage(0, 0, 0)
        assert storage._root_fd == -1
        assert sorted(path.name for path in tmpfs_root.iterdir()) == [".scan_ocr_root.lock"]

        restarted = ScanContainmentManager(environ=env)
        try:
            off_main(restarted.startup)
            assert off_main(lambda: restarted.is_open)
        finally:
            assert off_main(restarted.shutdown)
    finally:
        resume_worker.set()
        release_lease.set()
        if job is not None:
            job.exception(timeout=10)
        off_main(manager.shutdown)
        storage.close()


def test_review_shutdown_cancels_stream_before_more_tmpfs_writes(live_scan_api, monkeypatch):
    import asyncio

    import httpx

    from app import main
    from app.services.scan_ocr_storage import Artifact, StorageUsage
    from test_scan_ocr_storage import ORIGIN, UPLOAD, expect, upload

    tmpfs_root, manager = live_scan_api
    real_shutdown = main._lifespan_sync_shutdown
    real_write = Artifact.write
    writes_after_shutdown = []

    async def run():
        loop = asyncio.get_running_loop()
        started, leave, reading, unlocked = (asyncio.Event() for _ in range(4))
        storage = None

        def shutdown(grant):
            clean = real_shutdown(grant)
            _assert_settlement_flock(tmpfs_root, held=False)
            loop.call_soon_threadsafe(unlocked.set)
            return clean

        def write(artifact, data):
            if not manager.is_open:
                writes_after_shutdown.append(len(data))
            return real_write(artifact, data)

        monkeypatch.setattr(main, "_lifespan_sync_shutdown", shutdown)
        monkeypatch.setattr(Artifact, "write", write)

        async def lifespan():
            nonlocal storage
            async with main._lifespan(main.app):
                intake = main.app.state.scan_intake
                assert intake is not None
                storage = intake.storage
                started.set()
                await leave.wait()

        pdf = b"%PDF-1.7\n" + b"a" * 256 + b"b" * 256
        body = upload(pdf)
        split = body.index(b"b" * 256)

        async def chunks():
            yield body[:split]
            reading.set()
            await unlocked.wait()
            yield body[split:split + 128]
            yield body[split + 128:]

        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url=ORIGIN) as client:
            async with asyncio.TaskGroup() as tasks:
                tasks.create_task(lifespan())
                await asyncio.wait_for(started.wait(), 5)
                work = tasks.create_task(client.post(UPLOAD, headers={
                    "Origin": ORIGIN, "Content-Type": "multipart/form-data; boundary=test",
                }, content=chunks()))
                await asyncio.wait_for(reading.wait(), 5)
                assert storage.snapshot().sessions == 1
                leave.set()
                response = await asyncio.wait_for(work, 5)

        assert not writes_after_shutdown, writes_after_shutdown
        expect(response, 409, "OCR_OPERATION_CANCELLED")
        assert storage.snapshot() == StorageUsage(0, 0, 0)
        assert storage._root_fd == -1
        assert sorted(path.name for path in tmpfs_root.iterdir()) == [".scan_ocr_root.lock"]

    asyncio.run(run())
