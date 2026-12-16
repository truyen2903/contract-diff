"""Resource policy, including tests that do not need the OCR language pack."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace

from PIL import Image
import pytest

from app.extractors.ocr_lite import limits, runner, service


@pytest.mark.parametrize("size,dpi", [
    ((10_000, 5), 300), ((1200, 1200), 300), ((1200, 1200), 72),
    ((float("inf"), 30), 300), ((1e308, 30), 300), ((float("nan"), 30), 300),
    ((0, 1), 300), ((595, 842), 600),
])
def test_render_cap_includes_edges_and_adaptive_upscale(size, dpi):
    with pytest.raises(limits.RenderLimit):
        limits.render_scale(SimpleNamespace(get_size=lambda: size), dpi)
    assert limits.render_scale(SimpleNamespace(get_size=lambda: (842, 1191)), 300) == 300 / 72


def test_oversize_scan_rejected_before_render(tmp_path, monkeypatch):
    import pypdfium2 as pdfium

    pdf = tmp_path / "quét.pdf"
    Image.new("L", (120, 120)).save(pdf, resolution=5)
    monkeypatch.setattr(pdfium.PdfPage, "render", lambda *a, **kw: pytest.fail("rendered oversized page"))
    page, = runner.run(str(pdf), 300, "tesseract", 10, 1)["pages"]
    assert page["status"] == "failed"
    assert "giới hạn ảnh" in page["message"]


def test_invalid_limits_and_busy_slot(monkeypatch):
    monkeypatch.setenv("CONTRACTDIFF_OCR_DPI", "inf")
    monkeypatch.setenv("CONTRACTDIFF_OCR_TOTAL_TIMEOUT", "nan")
    assert service.ocr_dpi() == 300
    assert service._float_env("CONTRACTDIFF_OCR_TOTAL_TIMEOUT", 600) == 600
    monkeypatch.setattr(service, "_ocr_slots", threading.BoundedSemaphore(1))
    with service._runner_slot(1, "tesseract"):
        with pytest.raises(service.OcrUnavailableError, match="Hết thời gian"):
            with service._runner_slot(0.01, "tesseract"):
                pytest.fail("exceeded worker count")


def test_cache_atomic_concurrent_and_bounded(monkeypatch, tmp_path):
    monkeypatch.setenv("CONTRACTDIFF_OCR_CACHE", str(tmp_path))
    monkeypatch.setattr(service, "MAX_CACHE_ENTRIES", 2)
    data = {"page_count": 1, "pages": []}
    directory = Path(service.cache_dir())
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda key: service._publish(key * 64, data), "aaaaaaaabc"))
    assert len(list(directory.iterdir())) == 2
    for path in directory.iterdir():
        assert service._read_result(path) == data
    monkeypatch.setattr(service, "MAX_CACHE_BYTES", 1)
    service._publish("e" * 64, data)
    assert not list(directory.iterdir())


def test_total_timeout_kills_ocr_descendants(tmp_path):
    # A surviving child would keep writing even after its runner was killed.
    child = "import time; f=open('tick','ab',buffering=0)\nfor _ in range(400): f.write(b'.'); time.sleep(.02)"
    script = ("from app.extractors.ocr_lite.limits import isolate_runner; isolate_runner(); "
              f"import subprocess,sys; subprocess.run([sys.executable,'-c',{child!r}],cwd=sys.argv[1])")
    with pytest.raises(subprocess.TimeoutExpired):
        limits.run_isolated([sys.executable, "-c", script, str(tmp_path)], Path(__file__).resolve().parents[1],
                            str(tmp_path), 2)
    path = tmp_path / "tick"
    time.sleep(.1)
    size = path.stat().st_size
    time.sleep(.2)
    assert path.stat().st_size == size > 0


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux RLIMIT_AS")
def test_linux_limit_applies_to_engine_subprocess():
    script = ("from app.extractors.ocr_lite.limits import isolate_runner; isolate_runner(); "
              "import subprocess,sys; subprocess.run([sys.executable, '-c', "
              "'import resource;print(resource.getrlimit(resource.RLIMIT_AS)[1])'], check=True)")
    assert int(subprocess.check_output([sys.executable, "-c", script])) <= service.config.MAX_WORKER_AS_BYTES


@pytest.mark.parametrize("page_timeout,total_timeout,expected_calls", [(1, 10, 3), (10, 1, 2)])
def test_page_and_total_timeout_preserve_finished_pages(
    monkeypatch, tmp_path, page_timeout, total_timeout, expected_calls
):
    import json

    clock = [0]
    calls = []
    plan = {"page_count": 3, "pages": [{"page_number": n, "width": 595, "height": 842} for n in (1, 2, 3)]}

    def run(command, root, tmp, timeout):
        number = int(command[command.index("--pages") + 1])
        calls.append((number, timeout))
        if number == 2:
            clock[0] += timeout
            raise subprocess.TimeoutExpired(command, timeout)
        output = Path(command[command.index("--out") + 1])
        output.write_text(json.dumps({"page_count": 3, "pages": [{"page_number": number, "status": "ok"}]}))
        return 0

    monkeypatch.setattr(service, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(service, "run_isolated", run)
    result = service._recognize_pages([], tmp_path, tmp_path, plan, "test", page_timeout, 3,
                                      total_timeout, total_timeout)
    assert calls == [(n, 1) for n in range(1, expected_calls + 1)]
    last = "ok" if expected_calls == 3 else "timeout"
    assert [page["status"] for page in result["pages"]] == ["ok", "timeout", last]
