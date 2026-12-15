"""Mandatory in the CI OCR job; developers can still run the suite without Tesseract."""

import io
import json
import os
from pathlib import Path

import pypdfium2 as pdfium
import pytest
from fastapi.testclient import TestClient

from app.extractors.ocr_lite.engines import TesseractEngine
from app.main import app


def test_real_vietnamese_scan_correction_changes_diff(monkeypatch, tmp_path):
    if not TesseractEngine().available():
        if os.environ.get("REQUIRE_VIE_OCR") == "1":
            pytest.fail("Tesseract and vie traineddata are required")
        pytest.skip("Tesseract with vie not installed")
    monkeypatch.setenv("CONTRACTDIFF_OCR_CACHE", str(tmp_path / "bộ nhớ"))
    monkeypatch.setenv("CONTRACTDIFF_OCR", "1")

    with pdfium.PdfDocument(str(Path(__file__).parent / "fixtures" / "contract_new.pdf")) as doc:
        image = doc[0].render(scale=300 / 72, grayscale=True).to_pil().copy()
    scan = io.BytesIO()
    image.save(scan, format="PDF", resolution=300)
    files = {side + "_file": ("bản quét.pdf", scan.getvalue(), "application/pdf") for side in ("old", "new")}
    url = "/api/v1/comparisons/structured/pdf"
    with TestClient(app) as client:
        response = client.post(url, files=files)
        assert response.status_code == 200, response.text
        first = response.json()
        page, = first["new_document"]["ocr_pages"]
        assert page["status"] in ("ok", "low_confidence")
        assert not any(row["word_changes"] for row in first["alignments"])
        line = next(item for item in page["lines"] if "15.000.000" in item["text"])
        corrected = line["text"].replace("15.000.000", "16.000.000")
        corrections = json.dumps({"new": {line["id"]: corrected}}, ensure_ascii=False)
        response = client.post(url, files=files, data={"ocr_corrections": corrections})
        assert response.status_code == 200, response.text
        second = response.json()
        fixed = next(item for item in second["new_document"]["ocr_pages"][0]["lines"] if item["id"] == line["id"])
        assert fixed["corrected"] and fixed["ocr_text"] == line["text"] and fixed["text"] == corrected
        changed = {row["new_node_id"] for row in second["alignments"] if row["word_changes"]}
        assert any("16.000.000" in node["own_text"] and node["node_id"] in changed
                   for node in second["new_document"]["nodes"])
