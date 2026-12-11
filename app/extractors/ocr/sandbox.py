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
import threading
import time

from app.core import config

try:  # imported up front: nothing may be imported inside the post-fork hook
    import resource
except ImportError:  # pragma: no cover - non-POSIX
    resource = None

THREAD_ENV = config.OCR_THREAD_ENV
_PR_SET_PDEATHSIG = 1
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


class OCRChildBudgetError(RuntimeError):
    """The worker has no memory budget left for an OCR child (degrades to OCR warnings)."""


def force_single_thread_env(environ=None) -> None:
    """SET (not setdefault) single-threaded pools, overriding inherited values such as OPENBLAS_NUM_THREADS=32."""
    target = os.environ if environ is None else environ
    for name, value in THREAD_ENV.items():
        target[name] = value


def child_env() -> dict[str, str]:
    env = dict(os.environ)
    force_single_thread_env(env)
    env["MALLOC_ARENA_MAX"] = "2"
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

    def _preexec() -> None:
        try:
            if _IS_LINUX:
                if _prctl is None or _prctl(_PR_SET_PDEATHSIG, int(signal.SIGKILL), 0, 0, 0) != 0:
                    os._exit(125)
                if os.getppid() != parent_pid:  # parent died between fork() and prctl()
                    os._exit(125)
            if resource is None:
                os._exit(126)
            if as_bytes:
                resource.setrlimit(resource.RLIMIT_AS, (int(as_bytes), int(as_bytes)))
            if cpu_seconds:
                resource.setrlimit(resource.RLIMIT_CPU, (int(cpu_seconds), int(cpu_seconds) + 1))
            resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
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


def contained_popen(cmd, *, as_bytes: int | None, cpu_seconds: int | None, rss_at_spawn: int = 0,
                    reserve_bytes: int = 0, **kwargs) -> subprocess.Popen:
    """Popen with the containment hook and the single-threaded environment (callers hold ``child_slot``)."""
    kwargs.setdefault("env", child_env())
    kwargs.setdefault("close_fds", True)
    kwargs.setdefault("shell", False)
    proc = subprocess.Popen(cmd, preexec_fn=make_preexec(as_bytes, cpu_seconds), **kwargs)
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
    try:
        if proc.poll() is None:
            proc.kill()
    except OSError:
        pass
    try:
        proc.wait(timeout=wait_s)
    except Exception:
        pass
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
