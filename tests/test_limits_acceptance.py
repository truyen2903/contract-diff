from pathlib import Path
import sys

import pytest


pytestmark = pytest.mark.skipif(sys.platform != "linux", reason="Linux RSS acceptance harness")


@pytest.fixture
def acceptance(monkeypatch):
    # The benchmark scripts use local imports when invoked as CLI entry points.
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "experiments" / "limits"))
    import acceptance

    return acceptance


def test_measure_worker_forwards_watchdog_keywords(acceptance, tmp_path):
    from stress_pdfs import write_pdf

    for side in acceptance.SIDES:
        fixture = acceptance.build_fixture("normal_prose", 1, 7246, side)
        write_pdf(tmp_path / f"{side}.pdf", fixture.pages, per_glyph=False, extra_ops=0)

    sample = acceptance.measure_worker("normal_prose", 1, 7246, tmp_path)

    assert sample["worker_started"], sample["error"]
    assert sample["status"] == "COMPLETE", sample["error"]
    assert sample["silent_loss"]["status"] == "PASS"


@pytest.mark.parametrize("failure", ["chained_worker", "unchained_worker", "http_validation"])
def test_measure_worker_records_processing_failure(acceptance, tmp_path, monkeypatch, failure):
    from app.core.worker import WorkerCrashedError
    from app.services import structured_comparison_service as service

    for side in acceptance.SIDES:
        (tmp_path / f"{side}.pdf").touch()

    def fail(*args, **kwargs):
        if failure == "chained_worker":
            raise WorkerCrashedError() from TypeError("watchdog keyword mismatch")
        if failure == "unchained_worker":
            raise WorkerCrashedError("Linux worker RSS telemetry unavailable")
        raise service.http_error(500, "PROCESSING_FAILED", "Invalid output") from ValueError("bad response")

    monkeypatch.setattr(service, "compare_structured_document", fail)
    sample = acceptance.measure_worker("normal_prose", 1, 7246, tmp_path)

    assert sample["status"] == "ERROR"
    assert sample["error_code"] == "PROCESSING_FAILED"
    expected_type, expected_message = {
        "chained_worker": ("TypeError", "watchdog keyword mismatch"),
        "unchained_worker": ("WorkerCrashedError", "Linux worker RSS telemetry unavailable"),
        "http_validation": ("ValueError", "bad response"),
    }[failure]
    assert sample["error"]["exception_type"] == expected_type
    assert sample["error"]["exception_message"] == expected_message
