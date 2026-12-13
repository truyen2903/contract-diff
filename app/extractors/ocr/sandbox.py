"""Containment for the OCR child processes (PDFium render child, Tesseract) -- OCR-side only.

The comparison worker (app/core/worker.py, not modified here) caps its OWN address space (RLIMIT_AS) and
watches its OWN RSS. OCR child processes are separate PIDs, so the OCR code contains them itself:

* one child at a time (``child_slot``): a process-wide lock is held for the whole life of every child;
* per-child ``RLIMIT_AS`` sized so that ``worker RSS at spawn + reserve + child cap <= budget``
  (``config.OCR_CHILD_MEMORY_BUDGET_BYTES``, the worker RSS budget). RSS never exceeds the address space,
  so worker + child physical memory stays inside the budget while the worker waits on the child;
* per-child ``RLIMIT_CPU`` (soft = call timeout + 1 s, hard = soft + 1 s) and ``RLIMIT_CORE = 0``;
* ``PR_SET_PDEATHSIG = SIGKILL`` so a child dies when the worker dies (RSS watchdog / hard timeout kill);
* hard per-call wall-clock timeouts with SIGKILL + reap (callers);
* single-threaded BLAS/OpenMP/OpenCV pools in the child environment (and for the worker's own OCR import).
"""

from __future__ import annotations

from contextlib import contextmanager
import ctypes
import math
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time

from app.core import config

try:  # imported up front: nothing may be imported inside the post-fork hook
    import resource
except ImportError:  # pragma: no cover - non-POSIX
    resource = None

THREAD_ENV = config.OCR_THREAD_ENV
_PR_SET_PDEATHSIG = 1
_PR_GET_DUMPABLE = 3
_PR_SET_DUMPABLE = 4
_IS_LINUX = sys.platform.startswith("linux")

_prctl = None
if _IS_LINUX:
    try:  # resolved in the parent: the preexec hook must not load libraries after fork()
        _prctl = ctypes.CDLL(None, use_errno=True).prctl
        _prctl.argtypes = [ctypes.c_int, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong, ctypes.c_ulong]
        _prctl.restype = ctypes.c_int
    except (OSError, AttributeError):
        _prctl = None

_CHILD_LOCK = threading.Lock()
_STATS_LOCK = threading.Lock()
_STATS = {"children": 0, "active": 0, "peak_active": 0, "uncapped": 0, "max_rss_plus_cap": 0}
_SCAN_RUNTIME: dict[str, object] = {
    "enabled": False, "temp_root": None, "pdfium_python": None,
    "tesseract_binary": None, "tessdata_prefix": None, "controlled_env": None, "native_reap_fault": None,
}


def set_parent_death_sigkill(expected_ppid: int) -> bool:
    if not _IS_LINUX or _prctl is None or _prctl(_PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0) != 0:
        return False
    return os.getppid() == int(expected_ppid)


def get_process_dumpable() -> int | None:
    if not _IS_LINUX or _prctl is None:
        return None
    res = int(_prctl(_PR_GET_DUMPABLE, 0, 0, 0, 0))
    return res if res >= 0 else None


def disable_process_dumps() -> bool:
    if not _IS_LINUX or _prctl is None or resource is None:
        return False
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
        if resource.getrlimit(resource.RLIMIT_CORE) != (0, 0):
            return False
    except (OSError, ValueError):
        return False
    return _prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) == 0 and get_process_dumpable() == 0


def apply_temp_root_env(temp_root: str, environ=None) -> None:
    target = os.environ if environ is None else environ
    for key in ("TMPDIR", "TEMP", "TMP"):
        target[key] = temp_root
    if environ is None:
        tempfile.tempdir = temp_root


def configure_scan_worker_runtime(*, temp_root=None, pdfium_python=None, tesseract_binary=None,
                                  tessdata_prefix=None, controlled_env=None) -> None:
    with _STATS_LOCK:
        _SCAN_RUNTIME.update(
            enabled=True, temp_root=temp_root, pdfium_python=pdfium_python,
            tesseract_binary=tesseract_binary, tessdata_prefix=tessdata_prefix,
            controlled_env=dict(controlled_env) if controlled_env is not None else None, native_reap_fault=None,
        )
    if temp_root is not None:
        apply_temp_root_env(temp_root)


def reset_scan_worker_runtime() -> None:
    with _STATS_LOCK:
        for key in _SCAN_RUNTIME:
            _SCAN_RUNTIME[key] = False if key == "enabled" else None


def record_native_reap_fault(reason: str) -> None:
    with _STATS_LOCK:
        if _SCAN_RUNTIME["enabled"] and _SCAN_RUNTIME["native_reap_fault"] is None:
            _SCAN_RUNTIME["native_reap_fault"] = str(reason)


def get_native_reap_fault() -> str | None:
    with _STATS_LOCK:
        return _SCAN_RUNTIME["native_reap_fault"]  # type: ignore[return-value]


def clear_native_reap_fault() -> None:
    with _STATS_LOCK:
        _SCAN_RUNTIME["native_reap_fault"] = None


class OCRChildBudgetError(RuntimeError):
    """The worker has no memory budget left for an OCR child (degrades to OCR warnings)."""


def force_single_thread_env(environ=None) -> None:
    """SET (not setdefault) single-threaded pools, overriding inherited values such as OPENBLAS_NUM_THREADS=32."""
    target = os.environ if environ is None else environ
    for name, value in THREAD_ENV.items():
        target[name] = value


def child_env() -> dict[str, str]:
    with _STATS_LOCK:
        scan_enabled = bool(_SCAN_RUNTIME["enabled"])
        base_env = _SCAN_RUNTIME["controlled_env"]
        temp_root = _SCAN_RUNTIME["temp_root"]
        tessdata_prefix = _SCAN_RUNTIME["tessdata_prefix"]
    env = dict(base_env) if (scan_enabled and base_env is not None) else dict(os.environ)
    force_single_thread_env(env)
    env["MALLOC_ARENA_MAX"] = "2"
    if scan_enabled:
        if temp_root is not None:
            apply_temp_root_env(temp_root, env)
        if tessdata_prefix is not None:
            env["TESSDATA_PREFIX"] = tessdata_prefix
    return env


def current_rss_bytes() -> int:
    try:
        with open("/proc/self/statm", "r", encoding="ascii") as fh:
            return int(fh.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
    except (OSError, ValueError, IndexError, AttributeError):
        try:  # conservative fallback: peak RSS >= current RSS
            return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024
        except Exception:
            return 0


def child_as_limit(reserve_bytes: int = 0) -> tuple[int, int]:
    """Return (child RLIMIT_AS, worker RSS now) with rss + reserve + cap <= OCR_CHILD_MEMORY_BUDGET_BYTES."""
    rss = current_rss_bytes()
    available = int(config.OCR_CHILD_MEMORY_BUDGET_BYTES) - rss - max(0, int(reserve_bytes))
    cap = min(int(config.OCR_CHILD_MAX_AS_BYTES), available)
    if cap < int(config.OCR_CHILD_MIN_AS_BYTES):
        raise OCRChildBudgetError(
            f"OCR child memory budget exhausted (worker rss={rss >> 20} MiB, reserve={reserve_bytes >> 20} MiB)"
        )
    if resource is not None:
        try:
            hard = resource.getrlimit(resource.RLIMIT_AS)[1]
            if hard != resource.RLIM_INFINITY:
                cap = min(cap, int(hard))
        except (OSError, ValueError):
            pass
    return cap, rss


def cpu_seconds_for(timeout_s: float) -> int:
    return max(1, int(math.ceil(float(timeout_s)))) + 1


def make_preexec(as_bytes: int | None, cpu_seconds: int | None):
    """Build the fork-side hook: fail-closed parent-death signal first, then per-child resource limits."""
    if os.name != "posix":
        return None
    parent_pid = os.getpid()
    with _STATS_LOCK:
        scan_enabled = bool(_SCAN_RUNTIME["enabled"])

    def _preexec() -> None:
        try:
            if _IS_LINUX:
                if _prctl is None or _prctl(_PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0) != 0:
                    os._exit(125)
                if os.getppid() != parent_pid:  # parent died between fork() and prctl()
                    os._exit(125)
                if scan_enabled and _prctl(_PR_SET_DUMPABLE, 0, 0, 0, 0) != 0:
                    os._exit(125)
            if resource is None:
                os._exit(126)
            if as_bytes:
                resource.setrlimit(resource.RLIMIT_AS, (int(as_bytes), int(as_bytes)))
            if cpu_seconds:
                resource.setrlimit(resource.RLIMIT_CPU, (int(cpu_seconds), int(cpu_seconds) + 1))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
            if scan_enabled and resource.getrlimit(resource.RLIMIT_CORE) != (0, 0):
                os._exit(125)
        except BaseException:
            os._exit(125)

    return _preexec


def _record_spawn(as_bytes: int | None, rss: int, reserve: int) -> None:
    with _STATS_LOCK:
        _STATS["children"] += 1
        if not as_bytes:
            _STATS["uncapped"] += 1
        else:
            _STATS["max_rss_plus_cap"] = max(_STATS["max_rss_plus_cap"], rss + reserve + int(as_bytes))


def _rewrite_scan_native_cmd(cmd):
    with _STATS_LOCK:
        if not _SCAN_RUNTIME["enabled"] or not isinstance(cmd, (list, tuple)) or not cmd:
            return cmd
        pdfium_py, tess_bin = _SCAN_RUNTIME["pdfium_python"], _SCAN_RUNTIME["tesseract_binary"]
    out = list(cmd)
    if pdfium_py and len(out) >= 3 and out[1] == "-I" and os.path.basename(str(out[2])) == "_render_child.py":
        out[0] = pdfium_py
    elif tess_bin and os.path.basename(str(out[0])) == "tesseract":
        out[0] = tess_bin
    return out


def contained_popen(cmd, *, as_bytes: int | None, cpu_seconds: int | None, rss_at_spawn: int = 0,
                    reserve_bytes: int = 0, **kwargs) -> subprocess.Popen:
    """Popen with the containment hook and the single-threaded environment (callers hold ``child_slot``)."""
    kwargs.setdefault("env", child_env())
    kwargs.setdefault("close_fds", True)
    kwargs.setdefault("shell", False)
    proc = subprocess.Popen(_rewrite_scan_native_cmd(cmd), preexec_fn=make_preexec(as_bytes, cpu_seconds), **kwargs)
    _record_spawn(as_bytes, rss_at_spawn, reserve_bytes)
    return proc


def contained_run_kwargs(timeout_s: float, reserve_bytes: int = 0) -> dict:
    """Keyword arguments for ``subprocess.run`` (Tesseract): env, close_fds and the containment hook."""
    as_bytes, rss = child_as_limit(reserve_bytes)
    _record_spawn(as_bytes, rss, reserve_bytes)
    return {"env": child_env(), "close_fds": True,
            "preexec_fn": make_preexec(as_bytes, cpu_seconds_for(timeout_s))}


@contextmanager
def child_slot(timeout_s: float):
    """Hold the single OCR child slot for the whole life of one child; waiting counts against the call budget."""
    from app.extractors.ocr.limits import OCRTimeoutError

    wait = float(timeout_s)
    if wait <= 0.0 or not _CHILD_LOCK.acquire(timeout=wait):
        raise OCRTimeoutError("OCR child slot not acquired within the call budget")
    with _STATS_LOCK:
        _STATS["active"] += 1
        _STATS["peak_active"] = max(_STATS["peak_active"], _STATS["active"])
    try:
        yield time.monotonic()
    finally:
        with _STATS_LOCK:
            _STATS["active"] -= 1
        _CHILD_LOCK.release()


def kill_and_reap(proc: subprocess.Popen | None, wait_s: float = 2.0) -> None:
    if proc is None:
        return
    with _STATS_LOCK:
        scan_on = bool(_SCAN_RUNTIME["enabled"])
    try:
        if proc.poll() is None:
            proc.kill()
    except ProcessLookupError:
        pass  # already-exited lookup still requires verified wait below
    except OSError as exc:
        if scan_on:
            record_native_reap_fault(f"kill_failed:{type(exc).__name__}")
    except Exception as exc:
        if not scan_on:
            raise
        record_native_reap_fault(f"kill_failed:{type(exc).__name__}")
    try:
        proc.wait(timeout=wait_s)
    except Exception as exc:
        if scan_on:
            record_native_reap_fault(f"wait_failed:{type(exc).__name__}")
    if scan_on:
        try:
            if proc.poll() is None:
                record_native_reap_fault("still_live")
        except Exception as exc:
            record_native_reap_fault(f"poll_failed:{type(exc).__name__}")
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        if stream is not None:
            try:
                stream.close()
            except OSError:
                pass


def stats() -> dict:
    with _STATS_LOCK:
        return dict(_STATS)


def reset_stats() -> None:
    with _STATS_LOCK:
        for key in _STATS:
            _STATS[key] = 0
