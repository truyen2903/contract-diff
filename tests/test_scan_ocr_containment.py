"""Deterministic unit and real Linux process containment tests for P2a Local Experimental scan OCR.

Covers P2-DESIGN-codex-v3.md §§1-6, P2A-REVIEW5-codex.md Races 1-3, RC-1..RC-8, and F2-M1/F2-M2/F2-N1..F2-N4.
Zero sleep-based timing; uses fake clocks, scripted OS faults, FIFOs/barriers, bounded watchdogs,
and test-only native wrapper executables at the production pinned-command launch seam.
"""

from __future__ import annotations

import errno
import fcntl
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


def _read_exact_fd(fd: int, n: int, deadline: float) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        rem = deadline - time.monotonic()
        if rem <= 0 or not select.select([fd], [], [], rem)[0]:
            raise TimeoutError("timed out reading FIFO")
        chunk = os.read(fd, n - len(buf))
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
            fd = os.open(fifo_path, os.O_RDONLY)
            dl = time.monotonic() + deadline_s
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
    mgr_off = ScanContainmentManager(environ={})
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

    mgr_win = ScanContainmentManager(environ=_make_env(tmpfs_root))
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

    # 3. Procfs visibility mount checks (hidepid=1/2/noaccess/invisible rejected).
    for bad_opt in ("hidepid=1", "hidepid=2", "hidepid=noaccess", "hidepid=invisible"):
        mi = tmp_path / "mountinfo_bad"
        mi.write_text(f"53 44 0:25 / /proc rw,nosuid,nodev,noexec - proc proc rw,{bad_opt}\n")
        ok, reason = verify_procfs_mount(str(mi))
        assert not ok and reason == "procfs_visibility_restricted"

    mi_ok = tmp_path / "mountinfo_ok"
    mi_ok.write_text("53 44 0:25 / /proc rw,nosuid,nodev,noexec - proc proc rw\n")
    ok, reason = verify_procfs_mount(str(mi_ok))
    assert ok and reason is None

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
        mgr = ScanContainmentManager(environ=_make_env(tmpfs_root))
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

    mgr2 = ScanContainmentManager(environ=_make_env(tmpfs_root))
    with pytest.raises(ScanOCRContainmentUnavailableError) as exc2:
        mgr2.startup()
    assert exc2.value.reason == "startup_residue"
    assert mgr2.is_latched
    assert stale_dir.exists() and marker.exists()
    mgr2.shutdown()


@pytest.mark.skipif(not _IS_LINUX, reason="Linux startup probe test")
def test_live_startup_probe_succeeds_and_fails_closed_on_probe_fault(tmpfs_root):
    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root))
    try:
        mgr.startup(run_probe=True)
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
        mgr_bad = ScanContainmentManager(environ=_make_env(root2), ops=ops)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr_bad.startup(run_probe=True)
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
        mgr_hide = ScanContainmentManager(environ=_make_env(root3), ops=ops_hide)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr_hide.startup(run_probe=True)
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

    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root))
    mgr.startup(run_probe=True)
    try:
        # Subcase A: cancel while stalled before READY.
        cancel = ScanCancelToken()
        child_pid_box: list[int] = []

        def _trigger_cancel_on_barrier():
            fd = os.open(barrier_fifo, os.O_RDONLY)
            try:
                pid_s = _read_line_fd(fd, time.monotonic() + 5.0).decode("ascii").strip()
                child_pid_box.append(int(pid_s))
                cancel.cancel()
            finally:
                os.close(fd)

        t = threading.Thread(target=_trigger_cancel_on_barrier, daemon=True)
        t.start()
        with pytest.raises(ScanOCRCancelledError):
            mgr.run_job("intake_count", {}, cancel_token=cancel, worker_entry=str(stall_script))
        t.join(timeout=5.0)
        assert child_pid_box
        # Dead & reaped (not even zombie in /proc), scratch gone, Open, slot reusable!
        assert not os.path.exists(f"/proc/{child_pid_box[0]}")
        assert mgr.is_open
        assert sorted(p.name for p in tmpfs_root.iterdir()) == [".scan_ocr_root.lock"]
        _assert_all_shared_slots_free()

        # Subcase B: handshake expiry with fake monotonic clock (zero sleep).
        clock = _FakeClock()
        mgr_clk = ScanContainmentManager(environ=_make_env(_make_private_tmpfs_root("cdiff-hs-")), ops=OsOps(monotonic=clock.monotonic))
        hs_root = Path(mgr_clk._environ["OCR_FIRST_CLASS_TMP_ROOT"])
        try:
            mgr_clk.startup(run_probe=False)

            def _advance_clock_on_barrier():
                fd = os.open(barrier_fifo, os.O_RDONLY)
                try:
                    _read_line_fd(fd, time.monotonic() + 5.0)
                    clock.advance(worker.READY_HANDSHAKE_TIMEOUT_SECONDS + 1.0)
                finally:
                    os.close(fd)

            t2 = threading.Thread(target=_advance_clock_on_barrier, daemon=True)
            t2.start()
            with pytest.raises(worker.WorkerTimeoutError):
                mgr_clk.run_job("intake_count", {}, worker_entry=str(stall_script))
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
        "from app.extractors.ocr import sandbox\n"
        "expected_ppid = int(sys.argv[1])\n"
        "job_dir = sys.argv[2]\n"
        "assert sandbox.set_parent_death_sigkill(expected_ppid)\n"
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

    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root))
    mgr.startup(run_probe=True)
    try:
        out_q: queue.Queue = queue.Queue()
        dispatched = threading.Event()
        req_thread_exited = threading.Event()

        def _owner_thread():
            try:
                res = mgr.run_job("intake_count", {}, worker_entry=str(entry))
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
        fd1 = os.open(cp1_fifo, os.O_RDONLY)
        try:
            assert _read_line_fd(fd1, time.monotonic() + 5.0) == b"1\n"
        finally:
            os.close(fd1)

        dispatched.set()
        rt.join(timeout=5.0)
        assert not rt.is_alive()
        req_thread_exited.set()

        # Release gate and confirm worker survived request-thread exit to reach checkpoint 2!
        fdg = os.open(gate_fifo, os.O_WRONLY)
        os.write(fdg, b"G")
        os.close(fdg)

        fd2 = os.open(cp2_fifo, os.O_RDONLY)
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

    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root), ops=OsOps(posix_spawn=_boom))
    mgr.startup(run_probe=False)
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
    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root), ops=OsOps(read_rss=_racy_rss))
    mgr.startup(run_probe=False)
    try:
        res = mgr.run_job("intake_count", {}, worker_entry=str(entry))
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

    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root), ops=OsOps(read_rss=_huge_after_ready))
    mgr.startup(run_probe=False)
    try:
        with pytest.raises(worker.PDFResourceLimitError):
            mgr.run_job("intake_count", {}, worker_entry=str(entry_hold))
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
        mgr2 = ScanContainmentManager(environ=_make_env(root2))
        mgr2.startup(run_probe=False)
        try:
            with pytest.raises(worker.PDFResourceLimitError):
                mgr2.run_job("intake_count", {}, worker_entry=str(entry_peak))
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
        mgr3 = ScanContainmentManager(environ=_make_env(root3))
        mgr3.startup(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr3.run_job("intake_count", {}, worker_entry=str(entry_tel))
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
        mgr4 = ScanContainmentManager(environ=_make_env(root4), ops=ops_v)
        mgr4.startup(run_probe=False)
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
            res = mgr4.run_job("intake_count", {}, worker_entry=str(entry_ok))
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

        mgr5 = ScanContainmentManager(environ=_make_env(root5), ops=OsOps(read_proc_stat=_eacces_mid_run))
        mgr5.startup(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr5.run_job("intake_count", {}, worker_entry=str(entry_hold))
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
        mgr6 = ScanContainmentManager(environ=_make_env(root6))
        mgr6.startup(run_probe=False)
        try:
            with pytest.raises(worker.PDFResourceLimitError):
                mgr6.run_job("intake_count", {}, worker_entry=str(entry_as))
            assert mgr6.is_open
            _assert_all_shared_slots_free()
        finally:
            mgr6.shutdown()
    finally:
        _cleanup_tree(root6)

    # Subcase 7: Verify real worker enforces RLIMIT_CORE=(0,0), PR_SET_DUMPABLE=0, RLIMIT_FSIZE, TMPDIR==job_dir.
    root7 = _make_private_tmpfs_root("cdiff-worker-ctrl-")
    try:
        entry_ctrl = tmp_path / "check_ctrl.py"
        entry_ctrl.write_text(
            "import json, os, resource, sys\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.extractors.ocr import sandbox\n"
            "from app.core.scan_ocr_worker import _apply_worker_rlimits\n"
            "from app.core.scan_ocr_config import SCAN_JOB_ENVELOPES\n"
            "job_dir = sys.argv[2]\n"
            "assert sandbox.disable_process_dumps()\n"
            "assert _apply_worker_rlimits(SCAN_JOB_ENVELOPES['intake_count'])\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "out = {\n"
            "    'core': list(resource.getrlimit(resource.RLIMIT_CORE)),\n"
            "    'dumpable': sandbox.get_process_dumpable(),\n"
            "    'fsize': list(resource.getrlimit(resource.RLIMIT_FSIZE)),\n"
            "    'tmpdir_match': os.environ.get('TMPDIR') == job_dir,\n"
            "    'pgid_eq_pid': os.getpgrp() == os.getpid() == os.getsid(0),\n"
            "}\n"
            "with open(os.path.join(job_dir, 'result.json'), 'w') as rf: json.dump(out, rf)\n"
            "with open(os.path.join(job_dir, 'status.json'), 'w') as sf: json.dump({'ok': True}, sf)\n",
            encoding="utf-8",
        )
        mgr7 = ScanContainmentManager(environ=_make_env(root7))
        mgr7.startup(run_probe=False)
        try:
            res7 = mgr7.run_job("intake_count", {}, worker_entry=str(entry_ctrl))
            assert res7.payload == {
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
        fdg = os.open(gate, os.O_WRONLY)
        os.write(fdg, b"G")
        os.close(fdg)
        raise PermissionError(errno.EPERM, "injected EPERM")

    mgr = ScanContainmentManager(
        environ=_make_env(tmpfs_root),
        ops=OsOps(killpg=_eperm_killpg, kill=_eperm_kill),
    )
    mgr.startup(run_probe=False)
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
            mgr.run_job("intake_count", {}, cancel_token=cancel, worker_entry=str(entry))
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

    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root), ops=OsOps(census_group=_live_once_then_empty))
    mgr.startup(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError) as exc:
            mgr.run_job("intake_count", {}, worker_entry=str(entry_ok))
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

        mgr2 = ScanContainmentManager(
            environ=_make_env(root2),
            ops=OsOps(killpg=_rec_killpg, kill=_rec_kill, waitid=_waitid_with_racing_cancel),
        )
        mgr2.startup(run_probe=False)
        try:
            with pytest.raises(ScanOCRCancelledError):
                mgr2.run_job("intake_count", {}, cancel_token=cancel, worker_entry=str(entry_ok))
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

        mgr3 = ScanContainmentManager(
            environ=_make_env(root3),
            ops=OsOps(posix_spawn=_track_spawn, waitid=_echild_waitid, kill=_guard_kill, killpg=_guard_kill),
        )
        mgr3.startup(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr3.run_job("intake_count", {}, worker_entry=str(entry_ok))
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

    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root))
    mgr.startup(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError):
            mgr.run_job("intake_count", {}, worker_entry=str(entry))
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

    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root))
    mgr.startup(run_probe=True)
    try:
        pids: list[tuple[int, int]] = []

        def _sigkill_worker_at_barrier():
            fd = os.open(ack_fifo, os.O_RDONLY)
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
            mgr.run_job("intake_count", {}, worker_entry=str(entry))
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
        mgr2 = ScanContainmentManager(
            environ=_make_env(root2),
            ops=OsOps(monotonic=clock.monotonic, census_group=_transient_live),
        )
        mgr2.startup(run_probe=False)
        try:
            with pytest.raises(worker.WorkerCrashedError):
                mgr2.run_job("intake_count", {}, worker_entry=str(entry_crash))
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

        mgr3 = ScanContainmentManager(
            environ=_make_env(root3),
            ops=OsOps(monotonic=clock3.monotonic, posix_spawn=_track, census_group=_always_live),
        )
        mgr3.startup(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError):
                mgr3.run_job("intake_count", {}, worker_entry=str(entry_crash))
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

    mgr = ScanContainmentManager(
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
    mgr.startup(run_probe=False)
    try:
        with pytest.raises(ScanOCRContainmentUnavailableError):
            mgr.run_job("intake_count", {}, worker_entry=str(entry))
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
    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root))
    mgr.startup(run_probe=True)
    try:
        # 1. Exact cap succeeds for intake_count (64 KiB) AND structured_compare (8 MiB)!
        exact_writer = tmp_path / "exact_writer.py"
        exact_writer.write_text(
            "import json, os, sys\n"
            "os.write(3, b'BOOT\\n'); os.close(3)\n"
            "assert os.read(4, 1) == b'R'; os.close(4)\n"
            "job_dir = sys.argv[2]\n"
            "with open(os.path.join(job_dir, 'manifest.json')) as mf: m = json.load(mf)\n"
            "target = int(m['payload']['target_bytes'])\n"
            "prefix = '{\"pad\":\"'\n"
            "suffix = '\"}'\n"
            "body = (prefix + 'a' * (target - len(prefix) - len(suffix)) + suffix).encode('ascii')\n"
            "with open(os.path.join(job_dir, 'result.json'), 'wb') as rf: rf.write(body)\n"
            "with open(os.path.join(job_dir, 'status.json'), 'w') as sf: json.dump({'ok': True}, sf)\n",
            encoding="utf-8",
        )
        res_64k = mgr.run_job("intake_count", {"target_bytes": 64 * 1024}, worker_entry=str(exact_writer))
        assert len(res_64k.raw_bytes) == 64 * 1024

        res_8m = mgr.run_job("structured_compare", {"target_bytes": 8 * 1024 * 1024}, worker_entry=str(exact_writer))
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
            mgr.run_job("intake_count", {}, worker_entry=str(fsize_writer))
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
            mgr.run_job("intake_count", {}, worker_entry=str(empty_writer))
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
            mgr.run_job("intake_count", {}, worker_entry=str(typed_err))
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
            mgr.run_job("intake_count", {}, worker_entry=str(enospc_writer))
        assert exc_q.value.status_code == 429
        assert exc_q.value.error_code == "OCR_STORAGE_QUOTA"
        assert mgr.is_open

        # 6. Late exit 0 after deadline suppresses candidate -> WorkerTimeoutError.
        clock = _FakeClock()
        root_late = _make_private_tmpfs_root("cdiff-late-")
        try:
            real_waitpid = os.waitpid

            def _expire_at_reap(pid, flags):
                res = real_waitpid(pid, flags)
                clock.advance(worker.COMPARISON_TIMEOUT_SECONDS + 1.0)
                return res

            mgr_late = ScanContainmentManager(
                environ=_make_env(root_late),
                ops=OsOps(monotonic=clock.monotonic, waitpid=_expire_at_reap),
            )
            mgr_late.startup(run_probe=False)
            try:
                with pytest.raises(worker.WorkerTimeoutError):
                    mgr_late.run_job("intake_count", {"target_bytes": 64}, worker_entry=str(exact_writer))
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
                # P2A-REVIEW5 Finding 3: swap file for sentinel immediately before unlinkat;
                # unlink succeeds on sentinel, but pinned FD still has st_nlink == 1!
                jdir = [p for p in root.iterdir() if p.name.startswith("job-")][0]
                moved = same_mount_dir / "raced_original.json"
                os.rename(jdir / "result.json", moved)
                fd = os.open(jdir / "result.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
                os.close(fd)
                real_unlink(name, dir_fd=dir_fd)
                return
            real_unlink(name, dir_fd=dir_fd)

        ops = OsOps(waitpid=_tamper_on_reap, unlink=_faulty_unlink)
        mgr = ScanContainmentManager(environ=_make_env(root), ops=ops)
        mgr.startup(run_probe=False)
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc_clean:
                mgr.run_job("intake_count", {}, worker_entry=str(entry))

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

    mgr = ScanContainmentManager(environ=_make_env(tmpfs_root))
    mgr.startup(run_probe=True)
    fds_before = len(os.listdir("/proc/self/fd"))
    try:
        # 1. Start scan worker and confirm a second concurrent scan gets 503 SERVER_BUSY
        #    EVEN THOUGH the second shared SEC15B slot is idle!
        scan_cancel = ScanCancelToken()
        scan_q: queue.Queue = queue.Queue()
        t_scan = threading.Thread(
            target=lambda: scan_q.put(
                _capture_exc(mgr.run_job, "intake_count", {}, cancel_token=scan_cancel, worker_entry=str(scan_entry))
            ),
            daemon=True,
        )
        t_scan.start()

        fdr = os.open(scan_ready, os.O_RDONLY)
        try:
            assert _read_line_fd(fdr, time.monotonic() + 5.0) == b"S\n"
        finally:
            os.close(fdr)

        # Second scan refused with WorkerBusyError (503 SERVER_BUSY) while 2nd shared slot is free!
        with pytest.raises(worker.WorkerBusyError):
            mgr.run_job("intake_count", {})

        # Meanwhile a real legacy SEC15B multiprocessing worker CAN acquire the 2nd shared slot concurrently!
        leg_q: queue.Queue = queue.Queue()
        t_leg = threading.Thread(
            target=lambda: leg_q.put(_capture_exc(worker.run_in_worker, worker_jobs.echo, "legacy-ok", 42)),
            daemon=True,
        )
        t_leg.start()

        # Cancel the scan worker while the legacy worker runs concurrently.
        scan_cancel.cancel()
        t_scan.join(timeout=5.0)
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
        launcher = _write_exec_launcher(tmp_path / f"wrap_{target}_c", wrapper_py, cfg_path)
        env_key = "OCR_FIRST_CLASS_PDFIUM_PYTHON" if target == "pdfium" else "OCR_FIRST_CLASS_TESSERACT_BIN"

        mgr = ScanContainmentManager(environ=_make_env(root_cancel, **{env_key: str(launcher)}))
        mgr.startup(run_probe=True)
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
                feed_fd = os.open(feed_fifo, os.O_WRONLY)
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

    # Subcase B: Companion success run releases complete original input and verifies real forced OCR output!
    root_ok = _make_private_tmpfs_root(f"cdiff-wrap-ok-{target}-")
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
        launcher = _write_exec_launcher(tmp_path / f"wrap_{target}_ok", wrapper_py, cfg_path)
        env_key = "OCR_FIRST_CLASS_PDFIUM_PYTHON" if target == "pdfium" else "OCR_FIRST_CLASS_TESSERACT_BIN"

        mgr_ok = ScanContainmentManager(environ=_make_env(root_ok, **{env_key: str(launcher)}))
        mgr_ok.startup(run_probe=True)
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

                feed_fd = os.open(feed_fifo, os.O_WRONLY)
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


# ── 10. Separate plain subprocess API crash harness & restart refusal ────────


@pytest.mark.skipif(not _IS_LINUX or shutil.which("tesseract") is None, reason="Linux + Tesseract required")
def test_api_process_crash_triggers_pdeathsig_and_restart_refuses_residue(tmp_path):
    pdf_bytes = _make_disagreement_pdf()
    root = _make_private_tmpfs_root("cdiff-apicrash-")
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
        launcher = _write_exec_launcher(tmp_path / "wrap_crash_pdfium", PDFIUM_WRAPPER, cfg_path)
        pdf_path = tmp_path / "crash_source.pdf"
        pdf_path.write_bytes(pdf_bytes)

        api_script = tmp_path / "plain_api_harness.py"
        api_script.write_text(
            "import os, sys\n"
            "from pathlib import Path\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "from app.core.scan_ocr_worker import ScanContainmentManager\n"
            "from app.core.scan_ocr_jobs import recognize_scan_ocr_fixture\n"
            "mgr = ScanContainmentManager()\n"
            "mgr.startup(run_probe=True)\n"
            f"recognize_scan_ocr_fixture(Path({str(pdf_path)!r}), 2, manager=mgr)\n",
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

            feed_fd = os.open(feed_fifo, os.O_WRONLY)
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
        mgr_restart = ScanContainmentManager(environ=_make_env(root))
        try:
            with pytest.raises(ScanOCRContainmentUnavailableError) as exc_r:
                mgr_restart.startup(run_probe=True)
            assert exc_r.value.reason == "startup_residue"
            assert mgr_restart.is_latched
            # Residue stays quarantined in place (not deleted on restart!).
            assert any(p.name.startswith("job-") for p in root.iterdir())
        finally:
            mgr_restart.shutdown()
    finally:
        _cleanup_tree(root)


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
