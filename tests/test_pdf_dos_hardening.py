"""Isolated-subprocess acceptance & security tests for SEC-F15.2-B (Layers A, B, C + I-SB-1..3)."""

from __future__ import annotations

import multiprocessing
import sys
import tempfile
import time
import zlib
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from pdfplumber.utils.exceptions import PdfminerException

from app.core import config, jobs, worker
from app.core.worker import (
    PDFExtractionTimeoutError,
    PDFResourceLimitError,
    WorkerCrashedError,
    WorkerTimeoutError,
    run_in_worker,
)
from app.extractors import pdf_extractor
from app.main import app


# ── Pure-Python Synthetic PDF Builders (zero extra dependencies) ──────────

def _assemble_pdf(objects: list[bytes]) -> bytes:
    out = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n")
    offsets = [0]
    for idx, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out.extend(f"{idx} 0 obj\n".encode("ascii"))
        out.extend(body)
        if not body.endswith(b"\n"):
            out.extend(b"\n")
        out.extend(b"endobj\n")
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(objects) + 1}\n".encode("ascii"))
    out.extend(b"0000000000 65535 f \n")
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _single_page_pdf(content_stream: bytes, *, extra_objs: dict[int, bytes] | None = None,
                     xobject_entries: str = "", font_obj: bytes | None = None) -> bytes:
    """Build a valid 1-page PDF with arbitrary content stream, optional XObjects, and optional Font."""
    font_body = font_obj or b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"
    res = b"<< /Font << /F1 4 0 R >>"
    if xobject_entries:
        res += f" /XObject << {xobject_entries} >>".encode("ascii")
    res += b" >>"
    objs: dict[int, bytes] = {
        1: b"<< /Type /Catalog /Pages 2 0 R >>",
        2: b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        3: b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources " + res + b" /Contents 5 0 R >>",
        4: font_body,
        5: content_stream,
    }
    if extra_objs:
        objs.update(extra_objs)
    max_id = max(objs)
    ordered = [objs.get(i, b"null") for i in range(1, max_id + 1)]
    return _assemble_pdf(ordered)


def _make_stream_obj(payload: bytes, extra_dict: str = "") -> bytes:
    head = f"<< /Length {len(payload)}"
    if extra_dict:
        head += " " + extra_dict.strip()
    head += " >>\nstream\n"
    return head.encode("ascii") + payload + b"\nendstream"


def _build_image_heavy_8page_a4_pdf() -> bytes:
    """R3-SB-1 control: 8 A4 pages each with 2480x3508 grayscale Flate image (69.6 MB inflated) + text."""
    # Single 2480x3508 zero-filled grayscale plane compresses to ~8.5 KiB via Flate!
    raw_plane = b"\x80" * (2480 * 3508)
    compressed_img = zlib.compress(raw_plane, level=9)
    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # placeholder for Pages
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    page_ids: list[int] = []
    for p in range(1, 9):
        img_id = len(objs) + 1
        objs.append(
            _make_stream_obj(
                compressed_img,
                "/Type /XObject /Subtype /Image /Width 2480 /Height 3508 /ColorSpace /DeviceGray /BitsPerComponent 8 /Filter /FlateDecode",
            )
        )
        content_id = len(objs) + 1
        text_stream = f"q 595 0 0 842 0 0 cm /Im{p} Do Q\nBT /F1 12 Tf 72 720 Td (Dieu {p}: Noi dung trang {p}) Tj ET\n".encode("ascii")
        objs.append(_make_stream_obj(text_stream))
        page_id = len(objs) + 1
        page_ids.append(page_id)
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
            f"/Resources << /Font << /F1 3 0 R >> /XObject << /Im{p} {img_id} 0 R >> >> "
            f"/Contents {content_id} 0 R >>".encode("ascii")
        )
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objs[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    return _assemble_pdf(objs)


def _build_nested_flate_bomb(inflated_mb: int = 40) -> bytes:
    inner = zlib.compress(b" " * (inflated_mb * 1024 * 1024), level=9)
    outer = zlib.compress(inner, level=9)
    stream = _make_stream_obj(outer, "/Filter [/FlateDecode /FlateDecode]")
    return _single_page_pdf(stream)


def _build_rle_bomb(inflated_mb: int = 40) -> bytes:
    # RunLengthDecode: byte 129 repeats next byte 128 times (257 - 129 = 128).
    repeats = (inflated_mb * 1024 * 1024) // 128 + 1
    payload = (b"\x81\x20" * repeats) + b"\x80"
    stream = _make_stream_obj(payload, "/Filter /RunLengthDecode")
    return _single_page_pdf(stream)


def _build_tounicode_expansion_bomb(glyph_count: int = 1500, chars_per_glyph: int = 200) -> bytes:
    # Single glyph <01> expands to 200 UTF-16BE 'A' chars -> 1500 * 200 = 300,000 > 200,000!
    hex_expansion = "0041" * chars_per_glyph
    cmap = (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /TestCMap def /CMapType 2 def\n"
        "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        f"1 beginbfchar\n<01> <{hex_expansion}>\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end\n"
    ).encode("ascii")
    font_obj = b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /ToUnicode 6 0 R >>"
    hex_str = "01" * glyph_count
    content = f"BT /F1 12 Tf 72 720 Td <{hex_str}> Tj ET\n".encode("ascii")
    return _single_page_pdf(
        _make_stream_obj(zlib.compress(content), "/Filter /FlateDecode"),
        extra_objs={6: _make_stream_obj(cmap)},
        font_obj=font_obj,
    )


def _build_vector_ops_bomb(op_line: bytes, count: int) -> bytes:
    compressed = zlib.compress(op_line * count, level=9)
    return _single_page_pdf(_make_stream_obj(compressed, "/Filter /FlateDecode"))


def _build_form_xobject_tree_bomb(depth: int = 18) -> bytes:
    """Binary-tree Form XObject bomb: F0 calls F1 twice ... F_{depth-1} calls F_depth twice."""
    extra: dict[int, bytes] = {}
    # Object IDs 6 .. 6 + depth
    leaf_id = 6 + depth
    extra[leaf_id] = _make_stream_obj(
        b"q Q\n",
        "/Type /XObject /Subtype /Form /BBox [0 0 10 10] /Resources << >>",
    )
    for level in range(depth - 1, -1, -1):
        obj_id = 6 + level
        child_id = 6 + level + 1
        child_name = f"F{level + 1}"
        body = f"/{child_name} Do /{child_name} Do\n".encode("ascii")
        extra[obj_id] = _make_stream_obj(
            body,
            f"/Type /XObject /Subtype /Form /BBox [0 0 10 10] /Resources << /XObject << /{child_name} {child_id} 0 R >> >>",
        )
    return _single_page_pdf(
        _make_stream_obj(b"/F0 Do\n"),
        extra_objs=extra,
        xobject_entries="/F0 6 0 R",
    )


def _build_form_xobject_shallow_wide_bomb(branch_width: int = 120) -> bytes:
    """I-SB-2 test: depth 2 (<= 16!), total calls = 1 + 120 + 14,400 = 14,521 (> 10,000!)."""
    extra: dict[int, bytes] = {
        8: _make_stream_obj(b"q Q\n", "/Type /XObject /Subtype /Form /BBox [0 0 10 10] /Resources << >>"),
        7: _make_stream_obj(
            (b"/F2 Do " * branch_width) + b"\n",
            "/Type /XObject /Subtype /Form /BBox [0 0 10 10] /Resources << /XObject << /F2 8 0 R >> >>",
        ),
        6: _make_stream_obj(
            (b"/F1 Do " * branch_width) + b"\n",
            "/Type /XObject /Subtype /Form /BBox [0 0 10 10] /Resources << /XObject << /F1 7 0 R >> >>",
        ),
    }
    return _single_page_pdf(
        _make_stream_obj(b"/F0 Do\n"),
        extra_objs=extra,
        xobject_entries="/F0 6 0 R",
    )


def _build_per_glyph_positioned_valid_pdf(pages: int = 5, chars_per_page: int = 1200) -> bytes:
    """I-SB-3 control: valid PDF positioning every single glyph individually (2 ops/glyph)."""
    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier >>",
    ]
    page_ids: list[int] = []
    sample = "Hop dong dich vu "
    for p in range(1, pages + 1):
        lines = [b"BT /F1 10 Tf 36 750 Td\n"]
        text = (f"Dieu {p}: " + (sample * (chars_per_page // len(sample) + 1)))[:chars_per_page]
        for idx, ch in enumerate(text):
            if ch in ("(", ")", "\\"):
                esc = "\\" + ch
            else:
                esc = ch
            dx = 6 if (idx % 80) else 0
            dy = -12 if (idx > 0 and idx % 80 == 0) else 0
            lines.append(f"{dx} {dy} Td ({esc}) Tj\n".encode("ascii"))
        lines.append(b"ET\n")
        content_id = len(objs) + 1
        objs.append(_make_stream_obj(zlib.compress(b"".join(lines)), "/Filter /FlateDecode"))
        page_id = len(objs) + 1
        page_ids.append(page_id)
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii")
        )
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objs[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    return _assemble_pdf(objs)


def _build_tounicode_bfrange_bomb() -> bytes:
    """V2b residual: tiny (~1.3 KB) 3-byte non-overlapping bfrange CMap expanding >3M dict entries (>250 MiB)."""
    big_ranges = "\n".join(
        f"<{i:02X}0000> <{i:02X}FFFF> <0041>" for i in range(48)
    )
    cmap = (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin\n"
        "begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def\n"
        "/CMapType 2 def\n"
        "1 begincodespacerange\n<000000> <FFFFFF>\nendcodespacerange\n"
        f"48 beginbfrange\n{big_ranges}\nendbfrange\n"
        "endcmap\n"
        "CMapName currentdict /CMap defineresource pop\n"
        "end\nend\n"
    ).encode("ascii")
    cmap_comp = zlib.compress(cmap, level=9)
    content = b"BT /F1 10 Tf 72 720 Td <000000> Tj ET\n"
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 6 0 R >>",
        b"<< /Type /Font /Subtype /Type0 /BaseFont /BombFont /Encoding /Identity-H /DescendantFonts [7 0 R] /ToUnicode 5 0 R >>",
        _make_stream_obj(cmap_comp, "/Filter /FlateDecode"),
        _make_stream_obj(content),
        b"<< /Type /Font /Subtype /CIDFontType2 /BaseFont /BombFont /CIDSystemInfo << /Registry (Adobe) /Ordering (Identity) /Supplement 0 >> >>",
    ]
    return _assemble_pdf(objs)


def _extract_in_worker_job(path: str) -> list[dict]:
    from app.core.jobs import extract_pdf_file
    return extract_pdf_file(path, 10, 500_000)


def _allocate_memory_job(megabytes: int) -> int:
    buf = bytearray(megabytes * 1024 * 1024)
    for i in range(0, len(buf), 4096):
        buf[i] = 1
    # On POSIX the memory cap is enforced by an asynchronous parent-side RSS watchdog that polls every
    # RSS_POLL_INTERVAL_SECONDS. Hold the allocation for several poll intervals so the control under test
    # has a deterministic chance to observe it; the enforcement threshold itself is unchanged.
    import time
    deadline = time.monotonic() + 3.0
    while time.monotonic() < deadline:
        time.sleep(0.05)
    return len(buf)


def _raise_pdf_timeout_job() -> None:
    raise PDFExtractionTimeoutError("synthetic preflight timeout")


def _raise_pdfminer_memory_error_job() -> None:
    raise PdfminerException(MemoryError("simulated oom inside pdfminer"))


def _raise_pdfminer_os_error_job() -> None:
    raise PdfminerException(OSError("simulated disk error inside pdfminer"))


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c
    assert multiprocessing.active_children() == []


# ── Tests ─────────────────────────────────────────────────────────────────

def test_image_heavy_8page_a4_flate_control_returns_http_200(client):
    """R3-SB-1: 8-page A4 grayscale Flate images (69.6 MB inflated) + text MUST pass HTTP 200 in < 2.0s."""
    pdf_bytes = _build_image_heavy_8page_a4_pdf()
    t0 = time.monotonic()
    resp = client.post(
        "/api/v1/documents/extract",
        files={"file": ("scan_contract.pdf", pdf_bytes, "application/pdf")},
    )
    elapsed = time.monotonic() - t0
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["page_count"] == 8
    for idx, page in enumerate(body["pages"], start=1):
        assert f"Dieu {idx}: Noi dung trang {idx}" in page["text"]
    assert elapsed < 2.0, f"image-heavy control exceeded locked 2.0s bound: {elapsed:.3f}s"


def test_v1a_nested_flate_bomb_rejected_fast_with_422(client):
    """R3-SB-2 / V1a: nested FlateDecode bomb rejected < 2.0s with flat HTTP 422."""
    bomb = _build_nested_flate_bomb(inflated_mb=40)
    t0 = time.monotonic()
    resp = client.post(
        "/api/v1/documents/extract",
        files={"file": ("flate_bomb.pdf", bomb, "application/pdf")},
    )
    elapsed = time.monotonic() - t0
    assert resp.status_code == 422, resp.text
    data = resp.json()
    assert data["error_code"] == "PDF_RESOURCE_LIMIT_EXCEEDED"
    assert "flate_bomb.pdf" in data["detail"]
    assert elapsed < 2.0, f"nested flate bomb exceeded locked 2.0s bound: {elapsed:.3f}s"


def test_v1a_runlength_content_bomb_rejected_fast_with_422(client):
    """R3-SB-2 / V1a: RunLengthDecode content bomb rejected < 2.0s with flat HTTP 422."""
    bomb = _build_rle_bomb(inflated_mb=40)
    t0 = time.monotonic()
    resp = client.post(
        "/api/v1/documents/extract",
        files={"file": ("rle_bomb.pdf", bomb, "application/pdf")},
    )
    elapsed = time.monotonic() - t0
    assert resp.status_code == 422, resp.text
    data = resp.json()
    assert data["error_code"] == "PDF_RESOURCE_LIMIT_EXCEEDED"
    assert "rle_bomb.pdf" in data["detail"]
    assert elapsed < 2.0, f"rle bomb exceeded locked 2.0s bound: {elapsed:.3f}s"


def test_v2a_tounicode_expansion_bomb_rejected_with_422(client):
    """SEC-3 / V2a: ToUnicode 1->200 glyph expansion bomb rejected < 2.0s with HTTP 422."""
    bomb = _build_tounicode_expansion_bomb(glyph_count=1500, chars_per_glyph=200)
    t0 = time.monotonic()
    resp = client.post(
        "/api/v1/documents/extract",
        files={"file": ("tounicode_bomb.pdf", bomb, "application/pdf")},
    )
    elapsed = time.monotonic() - t0
    assert resp.status_code == 422, resp.text
    assert resp.json()["error_code"] == "PDF_RESOURCE_LIMIT_EXCEEDED"
    assert elapsed < 2.0, f"ToUnicode expansion bomb exceeded locked 2.0s bound: {elapsed:.3f}s"


@pytest.mark.parametrize(
    "name, op_line, count",
    [
        ("nonpainting_re_n", b"0 0 1 1 re n\n", 110_000),
        ("unpainted_re", b"0 0 1 1 re\n", 110_000),
        ("painted_rects", b"0 0 1 1 re f\n", 100_000),
    ],
)
def test_v3_vector_operator_bombs_rejected_with_422(client, name, op_line, count):
    """R3-SB-3 / V3: non-painting & painting operator bombs caught in < 2.0s."""
    bomb = _build_vector_ops_bomb(op_line, count)
    t0 = time.monotonic()
    resp = client.post(
        "/api/v1/documents/extract",
        files={"file": (f"{name}.pdf", bomb, "application/pdf")},
    )
    elapsed = time.monotonic() - t0
    assert resp.status_code == 422, resp.text
    assert resp.json()["error_code"] == "PDF_RESOURCE_LIMIT_EXCEEDED"
    assert elapsed < 2.0, f"{name} exceeded locked 2.0s bound: {elapsed:.3f}s"


def test_v3_form_xobject_deep_and_shallow_wide_bombs_caught(client):
    """R3-SB-3 & mandatory I-SB-2: both deep tree AND shallow-wide (depth 2) Do fan-out caught < 2.0s."""
    for fname, bomb in [
        ("xobj_tree.pdf", _build_form_xobject_tree_bomb(depth=18)),
        ("xobj_wide.pdf", _build_form_xobject_shallow_wide_bomb(branch_width=120)),
    ]:
        t0 = time.monotonic()
        resp = client.post(
            "/api/v1/documents/extract",
            files={"file": (fname, bomb, "application/pdf")},
        )
        elapsed = time.monotonic() - t0
        assert resp.status_code == 422, (fname, resp.text)
        assert resp.json()["error_code"] == "PDF_RESOURCE_LIMIT_EXCEEDED"
        assert elapsed < 2.0, f"{fname} exceeded locked 2.0s bound: {elapsed:.3f}s"


def test_isb1_pdfminer_wrapped_memory_error_maps_to_resource_limit(monkeypatch, tmp_path, make_pdf):
    """I-SB-1: PdfminerException(MemoryError) propagates out of extractor & maps to HTTP 422 at worker/job boundary."""
    wrapped = PdfminerException(MemoryError("simulated oom inside pdfminer"))
    # Direct extractor contract preserved (matches test_comparison_service.py): not relabeled as InvalidPDFError.
    with pytest.raises(PdfminerException) as direct_info:
        pdf_extractor.raise_invalid_pdf(wrapped)
    assert isinstance(direct_info.value.args[0], MemoryError)

    # Worker boundary maps PdfminerException(MemoryError) -> PDFResourceLimitError (HTTP 422), NOT WorkerCrashedError!
    with pytest.raises(PDFResourceLimitError):
        run_in_worker(_raise_pdfminer_memory_error_job, expected_errors=(PDFResourceLimitError,))

    # Plain OSError wrapped in PdfminerException stays WorkerCrashedError (HTTP 500 server error).
    os_wrapped = PdfminerException(OSError("disk error"))
    with pytest.raises(PdfminerException):
        pdf_extractor.raise_invalid_pdf(os_wrapped)
    with pytest.raises(WorkerCrashedError):
        run_in_worker(_raise_pdfminer_os_error_job, expected_errors=(PDFResourceLimitError,))

    # Job boundary preserves side attribution when PdfminerException(MemoryError) occurs on new PDF.
    clean_path = tmp_path / "clean.pdf"
    boom_path = tmp_path / "boom.pdf"
    clean_bytes = make_pdf(["Dieu 1: Noi dung."])
    clean_path.write_bytes(clean_bytes)
    boom_path.write_bytes(clean_bytes)

    orig_extract = jobs.extract_pdf

    def fake_extract(stream, *args, **kwargs):
        if getattr(stream, "name", "").endswith("boom.pdf"):
            raise PdfminerException(MemoryError("simulated oom"))
        return orig_extract(stream, *args, **kwargs)

    monkeypatch.setattr(jobs, "extract_pdf", fake_extract)
    with pytest.raises(PDFResourceLimitError) as job_err:
        jobs.compare_pdf_files(str(clean_path), str(boom_path), 10, 500_000)
    assert getattr(job_err.value, "side", None) == "new"

    with pytest.raises(PDFResourceLimitError):
        jobs.extract_pdf_file(str(boom_path), 10, 500_000)


def test_layer_a_os_memory_limit_enforced_before_job_execution():
    """Layer A + N-B3 + I-SB-1: OS Job Object memory cap rejects early allocation as PDFResourceLimitError."""
    # 160 MiB allocation inside a worker capped at 128 MiB MUST fail cleanly with PDFResourceLimitError.
    with pytest.raises(PDFResourceLimitError):
        run_in_worker(
            _allocate_memory_job,
            160,
            expected_errors=(PDFResourceLimitError,),
            memory_limit_bytes=128 * 1024 * 1024,
        )
    assert multiprocessing.active_children() == []


def test_isb3_per_glyph_valid_pdf_passes_and_preflight_timeout_maps_to_504(client):
    """I-SB-3: per-glyph-positioned valid PDF returns HTTP 200; preflight deadline returns HTTP 504."""
    valid_pdf = _build_per_glyph_positioned_valid_pdf(pages=5, chars_per_page=1200)
    resp = client.post(
        "/api/v1/documents/extract",
        files={"file": ("per_glyph.pdf", valid_pdf, "application/pdf")},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["page_count"] == 5
    assert "Dieu 1:" in resp.json()["pages"][0]["text"]

    # Direct preflight expired deadline raises PDFExtractionTimeoutError (NOT PDFResourceLimitError!).
    big_ops_pdf = _build_vector_ops_bomb(b"0 0 1 1 re n\n", 3000)
    with pytest.raises(PDFExtractionTimeoutError):
        pdf_extractor.extract_pdf(BytesIO(big_ops_pdf), 10, deadline=time.monotonic() - 1.0)

    # Worker maps PDFExtractionTimeoutError -> WorkerTimeoutError (HTTP 504), NOT 422!
    with pytest.raises(WorkerTimeoutError):
        run_in_worker(_raise_pdf_timeout_job, expected_errors=(PDFResourceLimitError,))


def test_compare_and_structured_pdf_routes_return_422_with_side_attribution(client, make_pdf):
    """All 3 PDF routes return flat HTTP 422 PDF_RESOURCE_LIMIT_EXCEEDED with side filename."""
    clean = make_pdf(["Dieu 1: Noi dung hop le."])
    bomb = _build_vector_ops_bomb(b"0 0 1 1 re n\n", 110_000)
    for url in ("/api/v1/comparisons/pdf", "/api/v1/comparisons/structured/pdf"):
        resp = client.post(
            url,
            files={
                "old_file": ("clean_old.pdf", clean, "application/pdf"),
                "new_file": ("evil_new.pdf", bomb, "application/pdf"),
            },
        )
        assert resp.status_code == 422, (url, resp.text)
        data = resp.json()
        assert set(data.keys()) == {"error_code", "detail", "side"}  # additive optional key (owner-approved F-1)
        assert data["side"] == "new"  # the oversized upload is the new file
        assert data["error_code"] == "PDF_RESOURCE_LIMIT_EXCEEDED"
        assert "evil_new.pdf" in data["detail"]


def test_v2b_bfrange_cmap_residual_contained_by_layer_a():
    """R3-SB-2 / V2b residual: tiny 3-byte bfrange CMap (>250 MiB) MUST raise PDFResourceLimitError under 128 MiB cap."""
    bomb = _build_tounicode_bfrange_bomb()
    assert len(bomb) < 4096
    t0 = time.monotonic()
    with pytest.raises(PDFResourceLimitError):
        run_in_worker(
            _extract_in_worker_job,
            files=[BytesIO(bomb)],
            expected_errors=(PDFResourceLimitError,),
            memory_limit_bytes=128 * 1024 * 1024,
        )
    assert time.monotonic() - t0 < 15.0
    assert multiprocessing.active_children() == []


def _touch_sentinel_job(sentinel_path: str) -> str:
    from pathlib import Path
    Path(sentinel_path).write_text("EXECUTED", encoding="utf-8")
    return "uncontained-result"


def test_sec_b1_windows_job_create_failure_fails_closed(monkeypatch, tmp_path):
    """SEC-B1: _create_windows_job failure MUST fail closed (WorkerCrashedError, no child, no slot/temp leak)."""
    if sys.platform != "win32":
        pytest.skip("Windows-only Job Object fail-closed test")
    sentinel = tmp_path / "should_not_exist.txt"
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path / "work"))
    (tmp_path / "work").mkdir()
    monkeypatch.setattr(worker, "_create_windows_job", lambda _limit: None)
    before_slots = worker.worker_slots._value
    with pytest.raises(WorkerCrashedError):
        run_in_worker(_touch_sentinel_job, str(sentinel), expected_errors=(PDFResourceLimitError,))
    assert not sentinel.exists()
    assert multiprocessing.active_children() == []
    assert worker.worker_slots._value == before_slots
    assert list((tmp_path / "work").iterdir()) == []


def test_sec_b1_windows_job_assign_failure_fails_closed(monkeypatch, tmp_path):
    """SEC-B1: _assign_windows_job failure MUST NOT send READY, MUST kill/reap child, close handle, release slot."""
    if sys.platform != "win32":
        pytest.skip("Windows-only Job Object fail-closed test")
    sentinel = tmp_path / "should_not_exist_assign.txt"
    work_dir = tmp_path / "work_assign"
    work_dir.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(work_dir))
    closed_handles: list = []
    orig_close = worker._close_windows_job

    def tracking_close(h):
        closed_handles.append(h)
        orig_close(h)

    monkeypatch.setattr(worker, "_assign_windows_job", lambda _handle, _pid: False)
    monkeypatch.setattr(worker, "_close_windows_job", tracking_close)
    before_slots = worker.worker_slots._value
    with pytest.raises(WorkerCrashedError):
        run_in_worker(_touch_sentinel_job, str(sentinel), expected_errors=(PDFResourceLimitError,))
    assert not sentinel.exists(), "Worker executed job despite AssignProcessToJobObject failure!"
    assert len(closed_handles) == 1
    assert multiprocessing.active_children() == []
    assert worker.worker_slots._value == before_slots
    assert list(work_dir.iterdir()) == []


def test_sec_b1_posix_rlimit_as_failure_fails_closed(monkeypatch, tmp_path):
    """SEC-B1: POSIX RLIMIT_AS setup OSError inside worker_main MUST fail closed before opening job_path."""
    import types

    sentinel_job = tmp_path / "never_opened.pickle"

    class _FakeConn:
        def __init__(self):
            self.sent = []

        def send(self, payload):
            self.sent.append(payload)

    fake_resource = types.ModuleType("resource")
    fake_resource.RLIMIT_AS = 9
    fake_resource.RLIM_INFINITY = -1
    fake_resource.getrlimit = lambda _which: (1024 * 1024 * 1024, -1)

    def _fail_setrlimit(_which, _limits):
        raise OSError("simulated setrlimit failure")

    fake_resource.setrlimit = _fail_setrlimit
    monkeypatch.setattr(worker.sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "resource", fake_resource)
    conn = _FakeConn()
    worker.worker_main(conn, str(sentinel_job), 5.0, ready_conn=None, as_limit_bytes=123456)
    assert conn.sent == [("failed", None)]


_VI_EXTRA_CHARS = (
    "ĐđỀềÀàẢảỒồẠạỰựỆệỘộƯưỜờỈỉỌọỐốỮữẤấẾếỦủỊịỚớỨứĂăÂâÊêÔôƠơÁáÉéÍíÓóÚúÝýÌìÙùỲỳẼẽŨũỸỹ"
    "ẨẩỔổỞởỬửẶặẮắẰằẲẳẴẵẮỀỆỈỊỌỎỐỒỔỖỘỚỜỞỠỢỤỦỨỪỬỮỰ"
)
_VI_UNIQUE = "".join(dict.fromkeys(_VI_EXTRA_CHARS))[:120]
_VI_CHAR_TO_BYTE = {chr(c): c for c in range(0x20, 0x7F)}
for _vi_idx, _vi_ch in enumerate(_VI_UNIQUE):
    _VI_CHAR_TO_BYTE[_vi_ch] = 0x80 + _vi_idx


def _build_near_limit_contract_pdf(num_pages: int = 94, variant: int = 0, seed: int = 20261201) -> bytes:
    """Self-contained deterministic 94-page (~497,908 chars) Vietnamese contract PDF builder (zero external skip)."""
    import random

    bfchars = "\n".join(f"<{code:02X}> <{ord(ch):04X}>" for ch, code in _VI_CHAR_TO_BYTE.items() if code >= 0x80)
    cmap = (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /ContractViCMap def /CMapType 2 def\n"
        "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        "1 beginbfrange\n<20> <7E> <0020>\nendbfrange\n"
        f"{len(_VI_UNIQUE)} beginbfchar\n{bfchars}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end\n"
    ).encode("ascii")
    rng = random.Random(seed)
    topics = [
        "cung ung thiet bi cong nghiep",
        "bao tri he thong ky thuat so",
        "van hanh ha tang du lieu noi bo",
        "kiem dinh chat luong hang hoa",
        "luu tru ho so nghiem thu dinh ky",
        "giam sat quy trinh giao nhan kho",
    ]
    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /ToUnicode 4 0 R >>",
        _make_stream_obj(zlib.compress(cmap, level=6), "/Filter /FlateDecode"),
    ]
    page_ids: list[int] = []
    art_num = 0
    tail_start = max(1, num_pages - 3)
    for p in range(1, num_pages + 1):
        topic = topics[(p - 1 + rng.randint(0, 2)) % len(topics)]
        lines: list[str] = []
        if (p < tail_start and (p - 1) % 5 == 0) or p >= tail_start:
            art_num += 1
            lines.append(f"Điều {art_num}: Quy dinh chung {art_num:02d}")
        else:
            lines.append(
                f"Tiep theo quy dinh chung ve nghia vu {topic} tai trang {p:03d} cua Dieu {art_num:02d} hop dong thuong mai."
            )
        is_edited = (variant == 1 and p in (tail_start + 1, num_pages))
        if p >= tail_start:
            amount = 12_000_000 + p * 100_000 + (500_000 if is_edited else 0)
            days = 30 + (15 if is_edited else 0)
            amt_str = f"{amount:,}".replace(",", ".")
            date_str = "15/06/2026" if is_edited else "05/03/2026"
            rate = "0.08%" if is_edited else "0.05%"
            lines.append(f"Ben cung cap thuc hien nghia vu {topic} trong thoi han {days} ngày lam viec voi gia tri {amt_str} đồng.")
            lines.append(f"Hai ben doi soat bien ban nghiem thu vao ngày {date_str} va xac nhan day du chung tu theo Điều {art_num}.")
            lines.append(f"Truong hop cham thanh toan thi ben vi pham chiu muc phi phat cham tra {rate} moi thang theo hop dong.")
        else:
            lines.append(f"Ben cung cap to chuc thuc hien nghia vu {topic} dung pham vi quy trinh ky thuat va tieu chuan nghiem thu chung.")
            lines.append("Hai ben phoi hop lap bien ban doi chieu trang thai thuc hien cong viec va luu tru ho so xac nhan tai tru so chinh.")
            lines.append("Truong hop phat sinh vuong mac ky thuat trong qua trinh van hanh thi hai ben thong bao bang van ban de giai quyet.")
        for k in range(1, 42):
            lines.append(f"Tai lieu ky thuat bo sung dot {p:03d} muc {k:02d} quy dinh chi tiet pham vi ban giao ho so va kiem tra chat luong he thong so.")
        ops = [b"BT /F1 4.5 Tf\n"]
        cur_y = 770.0
        for txt in lines:
            hex_txt = "".join(f"{_VI_CHAR_TO_BYTE[ch]:02X}" for ch in txt)
            ops.append(f"1 0 0 1 24 {cur_y:.1f} Tm <{hex_txt}> Tj\n".encode("ascii"))
            cur_y -= 16.0
        ops.append(b"ET\n")
        content_id = len(objs) + 1
        objs.append(_make_stream_obj(zlib.compress(b"".join(ops), level=6), "/Filter /FlateDecode"))
        page_id = len(objs) + 1
        page_ids.append(page_id)
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii")
        )
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objs[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    return _assemble_pdf(objs)


def test_sec_b2_valid_near_500k_structured_pdf_passes_http_200_under_production_limits(client):
    """SEC-B2: 2 x 94-page (~497,908 chars each) structured PDF passes HTTP 200 inside unmodified 30s / 768 MiB."""
    old_pdf = _build_near_limit_contract_pdf(num_pages=94, variant=0, seed=20261201)
    new_pdf = _build_near_limit_contract_pdf(num_pages=94, variant=1, seed=20261201)
    t0 = time.monotonic()
    resp = client.post(
        "/api/v1/comparisons/structured/pdf",
        files={
            "old_file": ("contract_94p_old.pdf", old_pdf, "application/pdf"),
            "new_file": ("contract_94p_new.pdf", new_pdf, "application/pdf"),
        },
    )
    elapsed = time.monotonic() - t0
    assert resp.status_code == 200, (resp.status_code, resp.text[:400])
    assert elapsed < config.COMPARISON_TIMEOUT_SECONDS, f"Took {elapsed:.3f}s >= {config.COMPARISON_TIMEOUT_SECONDS}s"
    body = resp.json()
    assert body["old_document"]["page_count"] == 94
    assert body["new_document"]["page_count"] == 94
    assert len(body["alignments"]) >= 20


def test_sec_b2_prescan_valid_punctuated_pdf_name_and_lexical_equivalence(client):
    """SEC-B2 R3: Valid PDFs with long punctuated PDF Name objects (e.g. /F:a:b... or /F!a$b;c=d...)
    or container-nested tokens MUST NOT be falsely rejected, and _fast_prescan_count_ops matches
    pdfminer PDFContentParser with 0 discrepancies across all 256 byte values and 1,000 random streams."""
    import random
    from pdfminer.pdfinterp import PDFContentParser
    from pdfminer.pdftypes import PDFStream
    from pdfminer.psparser import PSEOF, PSKeyword
    from app.extractors.pdf_extractor import _fast_prescan_count_ops, extract_pdf

    # 1. Valid 1-page PDF with >200 KB punctuated Name literal and only 7 actual ops -> HTTP 200!
    long_punct_name = b"/" + b":".join(b"a" for _ in range(110_000))
    mixed_punct_name = b"/F!a:b$c;d=e?f@g'h\"i,j~k|m\\n#20#2F##z"
    content = (
        b"q " + long_punct_name + b" pop " + mixed_punct_name + b" pop "
        b"BT /F1 12 Tf 72 720 Td (Dieu 1: Hop dong hop le) Tj ET Q\n"
    )
    pdf_bytes = _single_page_pdf(_make_stream_obj(zlib.compress(content, level=6), "/Filter /FlateDecode"))
    extracted = extract_pdf(BytesIO(pdf_bytes), max_pages=100, max_text_chars=500_000)
    assert len(extracted) == 1
    assert "Dieu 1: Hop dong hop le" in extracted[0]["text"]

    resp_ext = client.post(
        "/api/v1/documents/extract",
        files={"file": ("valid_punct_name.pdf", pdf_bytes, "application/pdf")},
    )
    assert resp_ext.status_code == 200, resp_ext.text
    assert "Dieu 1: Hop dong hop le" in resp_ext.json()["pages"][0]["text"]

    resp_cmp = client.post(
        "/api/v1/comparisons/structured/pdf",
        files={
            "old_file": ("valid_punct_old.pdf", pdf_bytes, "application/pdf"),
            "new_file": ("valid_punct_new.pdf", pdf_bytes, "application/pdf"),
        },
    )
    assert resp_cmp.status_code == 200, resp_cmp.text

    # 2. Container-nested keywords inside [...] (0 top-level ops) MUST NOT be falsely counted as operators!
    nested_array_stream = b"[" + (b" re n" * 55_000) + b"] pop BT /F1 12 Tf 72 720 Td (OK) Tj ET\n"
    assert _fast_prescan_count_ops([nested_array_stream]) == 6

    # 3. Exhaustive 256 x 6 byte-position + 1,000-case randomized differential parity vs PDFContentParser
    def _exact_count(chunks: list[bytes]) -> int:
        streams = []
        for i, c in enumerate(chunks):
            s = PDFStream({}, c)
            s.objid = i + 1
            streams.append(s)
        parser = PDFContentParser(streams)
        cnt = 0
        while True:
            try:
                _, obj = parser.nextobject()
            except PSEOF:
                break
            if isinstance(obj, PSKeyword):
                cnt += 1
        return cnt

    for byte_val in range(256):
        ch = bytes([byte_val])
        for sample in (
            b"BT /A" + ch + b"B 12 Tf ET",
            b"BT (A" + ch + b"B) Tj ET",
            b"BT (A\\" + ch + b"B) Tj ET",
            b"BT " + ch + b" ET",
            b"BT foo" + ch + b"bar ET",
            b"BT 12" + ch + b"34 ET",
        ):
            fc = _fast_prescan_count_ops([sample])
            if fc is None:
                continue
            try:
                ec = _exact_count([sample])
            except Exception:
                continue
            assert fc == ec, f"Lexical mismatch on byte 0x{byte_val:02x}: fast={fc} != exact={ec}"

    rng = random.Random(20261202)
    atoms = [
        b" ", b"\n", b"\r\n", b"\t", b"\x00",
        b"% comment BT re n\n", b"(hello)", b"(esc \\( \\) \\\\ \\050)", b"(line\\\ncont)",
        b"<48656C6C6F>", b"<>", b"/F1", b"/A!B:C$D;E=F?G@H'I\"J,K~L", b"/Hex#20Name#2F1",
        b"/Empty#", b"/", b"/A##B", b"0", b"-12", b"+3.5", b".25", b"1.", b"123abc",
        b"BT", b"ET", b"re", b"n", b"Tj", b"Tf", b"'", b'"', b"true", b"false", b"null",
        b"[/A /B 1 (x)]", b"<< /K (v) /B true >>", b"{ 1 2 add }", b"[", b"]", b"<<", b">>", b"BI",
    ]
    for _ in range(1000):
        sample = b"".join(rng.choices(atoms, k=rng.randint(1, 20)))
        fc = _fast_prescan_count_ops([sample])
        if fc is None:
            continue
        try:
            ec = _exact_count([sample])
        except Exception:
            continue
        assert fc == ec, f"Fuzz mismatch: fast={fc} != exact={ec} on {sample!r}"


def test_windows_job_object_struct_alignment_and_ctypes_signatures():
    """N-B3: verify 64-bit Windows JOBOBJECT_EXTENDED_LIMIT_INFORMATION size (144) and explicit ctypes signatures."""
    import ctypes
    import sys

    if sys.platform != "win32":
        pytest.skip("Windows-only Job Object ctypes check")
    if ctypes.sizeof(ctypes.c_void_p) == 8:
        assert ctypes.sizeof(worker._JOBOBJECT_EXTENDED_LIMIT_INFORMATION) == 144
    for fn_name in (
        "CreateJobObjectW",
        "SetInformationJobObject",
        "AssignProcessToJobObject",
        "OpenProcess",
        "CloseHandle",
        "QueryInformationJobObject",
    ):
        fn = getattr(worker._kernel32, fn_name)
        assert fn.argtypes is not None and len(fn.argtypes) >= 1, fn_name
        assert fn.restype is not None, fn_name


def _build_flate_xref_stream_bomb(inflated_mb: int = 160) -> bytes:
    """V1b residual: tiny compressed PDF 1.5 Flate /XRef stream expanding during PDFDocument()."""
    raw_xref = b"\x00" * (inflated_mb * 1024 * 1024)
    comp = zlib.compress(raw_xref, level=9)
    body = bytearray(b"%PDF-1.5\n%\xe2\xe3\xcf\xd3\n")
    xref_off = len(body)
    header = (
        f"1 0 obj\n<< /Type /XRef /Size 2 /W [1 2 1] /Filter /FlateDecode /Length {len(comp)} >>\nstream\n"
    ).encode("ascii")
    body.extend(header)
    body.extend(comp)
    body.extend(b"\nendstream\nendobj\n")
    body.extend(f"startxref\n{xref_off}\n%%EOF\n".encode("ascii"))
    return bytes(body)


def test_v1b_flate_xref_stream_residual_contained_by_layer_a():
    """R3-SB-2 / V1b residual: Flate /XRef bomb in count_pdf_pages() raises PDFResourceLimitError via Layer A OS cap."""
    bomb = _build_flate_xref_stream_bomb(inflated_mb=160)
    t0 = time.monotonic()
    with pytest.raises(PDFResourceLimitError):
        run_in_worker(
            _extract_in_worker_job,
            files=[BytesIO(bomb)],
            expected_errors=(PDFResourceLimitError,),
            memory_limit_bytes=128 * 1024 * 1024,
        )
    assert time.monotonic() - t0 < 15.0
    assert multiprocessing.active_children() == []


def _inspect_linux_limits_and_probe_oom_job(alloc_mb: int) -> dict:
    import resource
    as_soft, as_hard = resource.getrlimit(resource.RLIMIT_AS)
    data_soft, data_hard = resource.getrlimit(resource.RLIMIT_DATA)
    before_peak = worker._read_posix_peak_rss_bytes("self")
    oom_raised = False
    try:
        buf = bytearray(alloc_mb * 1024 * 1024)
        for i in range(0, len(buf), 4096):
            buf[i] = 1
    except MemoryError:
        oom_raised = True
    after_peak = worker._read_posix_peak_rss_bytes("self")
    return {
        "as_soft": as_soft,
        "as_hard": as_hard,
        "data_soft": data_soft,
        "data_hard": data_hard,
        "oom_raised": oom_raised,
        "before_peak": before_peak,
        "after_peak": after_peak,
    }


def _transient_shared_mmap_job(megabytes: int) -> int:
    import mmap
    size = megabytes * 1024 * 1024
    mapping = mmap.mmap(-1, size, flags=mmap.MAP_SHARED | mmap.MAP_ANONYMOUS)
    try:
        for i in range(0, size, 4096):
            mapping[i] = 1
        return size
    finally:
        mapping.close()


def test_sec_b1_linux_rlimit_data_failure_fails_closed(monkeypatch, tmp_path):
    """SEC-B1: Linux RLIMIT_DATA setup OSError inside worker_main MUST fail closed before opening job_path."""
    import builtins
    import os
    import pickle
    import types

    sentinel_job = tmp_path / "never_opened_data.pickle"
    sentinel_out = tmp_path / "never_executed_data.txt"
    with open(sentinel_job, "wb") as handle:
        pickle.dump((_touch_sentinel_job, (str(sentinel_out),)), handle)

    class _FakeConn:
        def __init__(self):
            self.sent = []

        def send(self, payload):
            self.sent.append(payload)

    fake_resource = types.ModuleType("resource")
    fake_resource.RLIMIT_AS = 9
    fake_resource.RLIMIT_DATA = 2
    fake_resource.RLIM_INFINITY = -1
    fake_resource.getrlimit = lambda _which: (1024 * 1024 * 1024, -1)

    def _setrlimit(which, _limits):
        if which == fake_resource.RLIMIT_DATA:
            raise OSError("simulated RLIMIT_DATA setrlimit failure")

    fake_resource.setrlimit = _setrlimit

    real_open = builtins.open
    opened_job_paths: list[str] = []

    def _spying_open(file, *args, **kwargs):
        try:
            file_str = os.fspath(file)
        except TypeError:
            file_str = None
        if file_str == str(sentinel_job):
            opened_job_paths.append(file_str)
        return real_open(file, *args, **kwargs)

    monkeypatch.setattr(worker.sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "resource", fake_resource)
    monkeypatch.setattr(builtins, "open", _spying_open)
    conn = _FakeConn()
    try:
        worker.worker_main(
            conn,
            str(sentinel_job),
            5.0,
            ready_conn=None,
            as_limit_bytes=123456,
            memory_limit_bytes=65536,
        )
    finally:
        worker.faulthandler.cancel_dump_traceback_later()
    assert conn.sent == [("failed", None)]
    assert opened_job_paths == []
    assert not sentinel_out.exists()


def test_sec_b1_posix_watchdog_start_failure_fails_closed(monkeypatch, tmp_path):
    """SEC-B1 / N-B3: POSIX RSS watchdog startup failure MUST NOT send READY and MUST fail closed."""
    if sys.platform == "win32":
        pytest.skip("POSIX-only watchdog fail-closed test")
    sentinel = tmp_path / "should_not_exist_watchdog.txt"
    work_dir = tmp_path / "work_watchdog"
    work_dir.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(work_dir))

    def _fail_watchdog(*_args, **_kwargs):
        raise RuntimeError("simulated watchdog start failure")

    monkeypatch.setattr(worker, "_start_posix_rss_watchdog", _fail_watchdog)
    before_slots = worker.worker_slots._value
    with pytest.raises(WorkerCrashedError):
        run_in_worker(_touch_sentinel_job, str(sentinel), expected_errors=(PDFResourceLimitError,))
    assert not sentinel.exists(), "Worker executed job despite POSIX RSS watchdog startup failure!"
    assert multiprocessing.active_children() == []
    assert worker.worker_slots._value == before_slots
    assert list(work_dir.iterdir()) == []


def test_linux_layer_a_kernel_rlimit_data_and_rlimit_as_active_before_job():
    """Linux Layer A: kernel RLIMIT_DATA + RLIMIT_AS enforce synchronous MemoryError with zero 160 MiB overshoot."""
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux-only native kernel RLIMIT_DATA/RLIMIT_AS verification")
    limit = 128 * 1024 * 1024
    info = run_in_worker(
        _inspect_linux_limits_and_probe_oom_job,
        160,
        expected_errors=(PDFResourceLimitError,),
        memory_limit_bytes=limit,
    )
    assert info["data_soft"] <= limit
    assert info["as_soft"] <= config.MAX_WORKER_AS_BYTES
    assert info["oom_raised"] is True
    assert info["before_peak"] is not None and info["after_peak"] is not None
    assert info["after_peak"] <= limit
    assert multiprocessing.active_children() == []


def test_linux_layer_a_transient_shared_mmap_spike_rejected_by_vmhwm():
    """Linux Layer A defense-in-depth: fast MAP_SHARED spike bypassing RLIMIT_DATA is caught via VmHWM/watchdog."""
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux-only native VmHWM/watchdog verification")
    with pytest.raises(PDFResourceLimitError):
        run_in_worker(
            _transient_shared_mmap_job,
            160,
            expected_errors=(PDFResourceLimitError,),
            memory_limit_bytes=128 * 1024 * 1024,
        )
    assert multiprocessing.active_children() == []


def test_sec_b1_negative_memory_limits_fail_closed(tmp_path):
    """SEC-B1: negative memory_limit_bytes or as_limit_bytes fail closed with WorkerCrashedError (HTTP 500)."""
    sentinel = tmp_path / "never_created_negative.txt"
    before_slots = worker.worker_slots._value
    for kwargs in ({"memory_limit_bytes": -1}, {"as_limit_bytes": -1}):
        with pytest.raises(WorkerCrashedError):
            run_in_worker(
                _touch_sentinel_job,
                str(sentinel),
                expected_errors=(PDFResourceLimitError,),
                **kwargs,
            )
    assert not sentinel.exists()
    assert multiprocessing.active_children() == []
    assert worker.worker_slots._value == before_slots


# ── R2 Regression Tests (SEC-B1 Linux Watchdog/VmHWM Telemetry & I-SB-1 Send-OOM Reclamation) ──

def _fast_ok_job(value: str = "ok") -> str:
    return value


def _sleep_and_return_ok_job(seconds: float) -> str:
    time.sleep(seconds)
    return "ok"


class _TrackablePayload:
    def __init__(self, size: int = 1024):
        self.buf = bytearray(size)


_TRACKABLE_PAYLOAD_REFS: list = []


def _make_trackable_payload_job() -> _TrackablePayload:
    import weakref

    payload = _TrackablePayload(1024)
    _TRACKABLE_PAYLOAD_REFS.append(weakref.ref(payload))
    return payload


def _raise_invalid_with_side_job(side: str) -> None:
    err = ValueError("simulated invalid pdf error")
    err.side = side
    raise err


def test_sec_b1_linux_watchdog_telemetry_unavailable_before_ready_fails_closed(monkeypatch, tmp_path):
    """SEC-B1 / AC-1: Unavailable (None) or zero (0) initial Linux RSS telemetry fails closed before READY."""
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux-only RSS watchdog telemetry fail-closed test")
    for idx, bad_rss in enumerate((None, 0)):
        sentinel = tmp_path / f"should_not_exist_rss_{idx}.txt"
        work_dir = tmp_path / f"work_rss_{idx}"
        work_dir.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(work_dir))

        def _bad_rss_reader(pid, **kwargs):
            return bad_rss

        monkeypatch.setattr(worker, "_read_posix_peak_rss_bytes", _bad_rss_reader)
        before_slots = worker.worker_slots._value
        with pytest.raises(WorkerCrashedError) as exc_info:
            run_in_worker(_touch_sentinel_job, str(sentinel), expected_errors=(PDFResourceLimitError,))
        assert not isinstance(exc_info.value, PDFResourceLimitError)
        assert not sentinel.exists(), f"Worker executed job despite bad initial RSS telemetry ({bad_rss!r})!"
        assert multiprocessing.active_children() == []
        assert worker.worker_slots._value == before_slots
        assert list(work_dir.iterdir()) == []


def test_sec_b1_linux_watchdog_verifies_rss_before_sending_ready(monkeypatch):
    """SEC-B1 / AC-1 ordering: Watchdog MUST verify positive Linux RSS telemetry strictly before READY is sent."""
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux-only RSS watchdog ordering test")
    import threading

    events: list[tuple] = []
    events_lock = threading.Lock()
    first_rss_call = True
    orig_read_rss = worker._read_posix_peak_rss_bytes
    orig_pipe = worker.spawn_context.Pipe

    def _recording_read_rss(pid, **kwargs):
        nonlocal first_rss_call
        should_delay = False
        with events_lock:
            if first_rss_call:
                first_rss_call = False
                should_delay = True
        if should_delay:
            time.sleep(0.02)
        rss = orig_read_rss(pid, **kwargs)
        with events_lock:
            events.append(("rss_read", rss))
        return rss

    class _TrackingWriter:
        def __init__(self, inner):
            self._inner = inner

        def send_bytes(self, data):
            with events_lock:
                events.append(("ready_sent", bytes(data)))
            return self._inner.send_bytes(data)

        def close(self):
            return self._inner.close()

        def __getattr__(self, name):
            return getattr(self._inner, name)

    pipe_calls = 0

    def _recording_pipe(*args, **kwargs):
        nonlocal pipe_calls
        pipe_calls += 1
        reader, writer = orig_pipe(*args, **kwargs)
        if pipe_calls == 2:
            return reader, _TrackingWriter(writer)
        return reader, writer

    monkeypatch.setattr(worker, "_read_posix_peak_rss_bytes", _recording_read_rss)
    monkeypatch.setattr(worker.spawn_context, "Pipe", _recording_pipe)

    result = run_in_worker(_fast_ok_job, "verified", expected_errors=(PDFResourceLimitError,))
    assert result == "verified"
    assert multiprocessing.active_children() == []

    ready_indices = [idx for idx, ev in enumerate(events) if ev == ("ready_sent", b"1")]
    assert len(ready_indices) == 1, f"Expected single ready_sent event, got: {events}"
    first_ready_idx = ready_indices[0]
    positive_rss_before_ready = [
        ev for ev in events[:first_ready_idx] if ev[0] == "rss_read" and isinstance(ev[1], int) and ev[1] > 0
    ]
    assert len(positive_rss_before_ready) >= 1, f"No positive rss_read before ready_sent: {events}"


def test_sec_b1_linux_watchdog_mid_run_telemetry_loss_fails_closed(monkeypatch, tmp_path):
    """SEC-B1 / AC-2: Mid-run Linux RSS telemetry loss (None or 0) while worker is alive MUST fail closed."""
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux-only mid-run RSS telemetry loss test")
    orig_read_rss = worker._read_posix_peak_rss_bytes

    for idx, bad_mid_rss in enumerate((None, 0)):
        work_dir = tmp_path / f"work_mid_run_loss_{idx}"
        work_dir.mkdir()
        monkeypatch.setattr(tempfile, "tempdir", str(work_dir))

        calls: list[int | None] = []

        def _drop_after_first_read(pid, **kwargs):
            if not calls:
                rss = orig_read_rss(pid, **kwargs)
                calls.append(rss)
                return rss
            calls.append(bad_mid_rss)
            return bad_mid_rss

        monkeypatch.setattr(worker, "_read_posix_peak_rss_bytes", _drop_after_first_read)
        before_slots = worker.worker_slots._value
        with pytest.raises(WorkerCrashedError) as exc_info:
            run_in_worker(
                _sleep_and_return_ok_job,
                0.25,
                expected_errors=(PDFResourceLimitError,),
            )
        assert not isinstance(exc_info.value, PDFResourceLimitError)
        assert (
            len(calls) >= 2
            and isinstance(calls[0], int)
            and calls[0] > 0
            and calls[1] == bad_mid_rss
            and (calls[1] is None) == (bad_mid_rss is None)
        )
        assert multiprocessing.active_children() == []
        assert worker.worker_slots._value == before_slots
        assert list(work_dir.iterdir()) == []


def test_sec_b1_linux_pre_send_vmhwm_telemetry_unavailable_fails_closed(monkeypatch, tmp_path):
    """SEC-B1 / AC-3: Unavailable (None) or zero (0) pre-send Linux VmHWM telemetry MUST send ('failed', None),
    worker_main MUST pass require_hwm=True, and /proc/self/status parsing MUST enforce strict VmHWM & survive non-ASCII."""
    import builtins
    import pickle
    import types

    # Unit checks on _read_posix_peak_rss_bytes via mocked /proc/self/status files:
    # (a) VmRSS without VmHWM returns None when require_hwm=True.
    # (b) Non-ASCII bytes in Name: line do not break parsing when VmHWM is present.
    real_open = builtins.open
    status_no_hwm = tmp_path / "status_no_hwm"
    status_no_hwm.write_bytes(b"Name:\tpython3\nVmRSS:\t 16384 kB\n")
    status_zero_hwm = tmp_path / "status_zero_hwm"
    status_zero_hwm.write_bytes(b"Name:\tpython3\nVmHWM:\t 0 kB\nVmRSS:\t 16384 kB\n")
    status_neg_hwm = tmp_path / "status_neg_hwm"
    status_neg_hwm.write_bytes(b"Name:\tpython3\nVmHWM:\t -16 kB\nVmRSS:\t 16384 kB\n")
    status_non_ascii = tmp_path / "status_non_ascii"
    status_non_ascii.write_bytes(b"Name:\tproc-\xff\xfe-\xc3\xa9\nVmHWM:\t 24576 kB\nVmRSS:\t 12288 kB\n")

    with monkeypatch.context() as mp:
        def _open_no_hwm(file, *args, **kwargs):
            if file == "/proc/self/status":
                return real_open(status_no_hwm, *args, **kwargs)
            return real_open(file, *args, **kwargs)

        mp.setattr(builtins, "open", _open_no_hwm)
        assert worker._read_posix_peak_rss_bytes("self", require_hwm=True) is None
        assert worker._read_posix_peak_rss_bytes("self", require_hwm=False) == 16384 * 1024

    for status_bad_hwm in (status_zero_hwm, status_neg_hwm):
        with monkeypatch.context() as mp:
            def _open_bad_hwm(file, *args, _path=status_bad_hwm, **kwargs):
                if file == "/proc/self/status":
                    return real_open(_path, *args, **kwargs)
                return real_open(file, *args, **kwargs)

            mp.setattr(builtins, "open", _open_bad_hwm)
            assert worker._read_posix_peak_rss_bytes("self", require_hwm=True) is None
            assert worker._read_posix_peak_rss_bytes("self", require_hwm=False) == 16384 * 1024

    with monkeypatch.context() as mp:
        def _open_non_ascii(file, *args, **kwargs):
            if file == "/proc/self/status":
                return real_open(status_non_ascii, *args, **kwargs)
            return real_open(file, *args, **kwargs)

        mp.setattr(builtins, "open", _open_non_ascii)
        assert worker._read_posix_peak_rss_bytes("self", require_hwm=True) == 24576 * 1024

    job_file = tmp_path / "valid_job_vmhwm.pickle"
    with open(job_file, "wb") as handle:
        pickle.dump((_fast_ok_job, ("ok",)), handle)

    class _FakeConn:
        def __init__(self):
            self.sent = []

        def send(self, payload):
            self.sent.append(payload)

    fake_resource = types.ModuleType("resource")
    fake_resource.RLIMIT_AS = 9
    fake_resource.RLIMIT_DATA = 2
    fake_resource.RLIM_INFINITY = -1
    fake_resource.getrlimit = lambda _which: (1024 * 1024 * 1024, -1)
    fake_resource.setrlimit = lambda _which, _limits: None

    monkeypatch.setattr(worker.sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "resource", fake_resource)

    for bad_peak in (None, 0):
        observed_calls: list[tuple] = []

        def _fake_read_peak(pid, *, require_hwm=False):
            observed_calls.append((pid, require_hwm))
            return bad_peak

        monkeypatch.setattr(worker, "_read_posix_peak_rss_bytes", _fake_read_peak)
        conn = _FakeConn()
        try:
            worker.worker_main(
                conn,
                str(job_file),
                5.0,
                ready_conn=None,
                as_limit_bytes=123456,
                memory_limit_bytes=65536,
            )
        finally:
            worker.faulthandler.cancel_dump_traceback_later()
        assert observed_calls == [("self", True)], (
            f"Expected worker_main to call _read_posix_peak_rss_bytes('self', require_hwm=True), got {observed_calls!r}"
        )
        assert conn.sent == [("failed", None)], f"Expected fail-closed for bad_peak={bad_peak!r}, got {conn.sent!r}"

    # End-to-end child gate check using the REAL _read_posix_peak_rss_bytes against raw VmHWM=0 kB + positive VmRSS.
    monkeypatch.undo()
    monkeypatch.setattr(worker.sys, "platform", "linux")
    monkeypatch.setitem(sys.modules, "resource", fake_resource)
    with monkeypatch.context() as mp:
        def _open_zero_hwm(file, *args, **kwargs):
            if file == "/proc/self/status":
                return real_open(status_zero_hwm, *args, **kwargs)
            return real_open(file, *args, **kwargs)

        mp.setattr(builtins, "open", _open_zero_hwm)
        conn_real = _FakeConn()
        worker.worker_main(
            conn_real,
            str(job_file),
            5.0,
            ready_conn=None,
            as_limit_bytes=123456,
            memory_limit_bytes=64 * 1024 * 1024,
        )
        assert conn_real.sent == [("failed", None)], (
            f"Expected fail-closed when raw VmHWM=0 kB and VmRSS=16384 kB, got {conn_real.sent!r}"
        )


def test_i_sb_1_send_memory_error_reclaims_output_before_fallback(tmp_path):
    """I-SB-1 / AC-4: MemoryError during connection.send() releases payload & traceback frames before fallback send,
    and preserves error.side attribution when sending ('invalid', err_with_side)."""
    import pickle

    # Case 1: ('ok', payload) raises MemoryError on send -> payload must be reclaimed BEFORE fallback send.
    job_ok = tmp_path / "trackable_payload_job.pickle"
    with open(job_ok, "wb") as handle:
        pickle.dump((_make_trackable_payload_job, ()), handle)

    _TRACKABLE_PAYLOAD_REFS.clear()
    alive_on_fallback: list[bool] = []

    class _OomOnFirstSendConn:
        def __init__(self):
            self.calls = 0
            self.sent = []

        def send(self, payload):
            self.calls += 1
            payload_ref = _TRACKABLE_PAYLOAD_REFS[-1]
            if self.calls == 1:
                assert payload[0] == "ok"
                assert payload_ref() is not None
                raise MemoryError("simulated send OOM")
            alive_on_fallback.append(payload_ref() is not None)
            self.sent.append(payload)

    conn_ok = _OomOnFirstSendConn()
    try:
        try:
            worker.worker_main(
                conn_ok,
                str(job_ok),
                5.0,
                ready_conn=None,
                as_limit_bytes=None,
                memory_limit_bytes=None,
            )
        finally:
            worker.faulthandler.cancel_dump_traceback_later()
    finally:
        _TRACKABLE_PAYLOAD_REFS.clear()

    assert conn_ok.calls == 2
    assert alive_on_fallback == [False], "Output payload was NOT reclaimed before fallback send!"
    assert len(conn_ok.sent) == 1
    assert conn_ok.sent[0][0] == "invalid"
    assert isinstance(conn_ok.sent[0][1], PDFResourceLimitError)

    # Case 2: ('invalid', err_with_side) raises MemoryError on send -> fallback preserves side == 'old'.
    job_side = tmp_path / "invalid_with_side_job.pickle"
    with open(job_side, "wb") as handle:
        pickle.dump((_raise_invalid_with_side_job, ("old",)), handle)

    class _OomPreserveSideConn:
        def __init__(self):
            self.calls = 0
            self.sent = []

        def send(self, payload):
            self.calls += 1
            if self.calls == 1:
                assert payload[0] == "invalid"
                assert getattr(payload[1], "side", None) == "old"
                raise MemoryError("simulated send OOM on invalid payload")
            self.sent.append(payload)

    conn_side = _OomPreserveSideConn()
    try:
        worker.worker_main(
            conn_side,
            str(job_side),
            5.0,
            ready_conn=None,
            as_limit_bytes=None,
            memory_limit_bytes=None,
        )
    finally:
        worker.faulthandler.cancel_dump_traceback_later()

    assert conn_side.calls == 2
    assert len(conn_side.sent) == 1
    assert conn_side.sent[0][0] == "invalid"
    assert isinstance(conn_side.sent[0][1], PDFResourceLimitError)
    assert getattr(conn_side.sent[0][1], "side", None) == "old"


def test_linux_fast_valid_jobs_no_spurious_telemetry_failure():
    """SEC-B1 / AC-2 non-regression: 20 consecutive fast valid jobs succeed with zero spurious telemetry failures."""
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux-only fast-exit watchdog non-regression test")
    for idx in range(20):
        expected = f"ok-{idx}"
        actual = run_in_worker(_fast_ok_job, expected, expected_errors=(PDFResourceLimitError,))
        assert actual == expected
    assert multiprocessing.active_children() == []


class _FakeWatchdogProcess:
    """In-memory fake multiprocessing.Process with strict post-close ValueError semantics."""

    def __init__(self, pid: int = 424242):
        self._pid = pid
        self.alive = False
        self.killed = False
        self.killed_while_alive = False
        self.closed = False
        self.exitcode = None

    @property
    def pid(self):
        return self._pid

    def start(self):
        self.alive = True

    def is_alive(self):
        if self.closed:
            raise ValueError("process object is closed")
        return self.alive

    def kill(self):
        if self.closed:
            raise ValueError("process object is closed")
        self.killed = True
        if self.alive:
            self.killed_while_alive = True
            self.alive = False
            self.exitcode = -9

    def terminate(self):
        self.kill()

    def join(self, timeout=None):
        if self.closed:
            raise ValueError("process object is closed")

    def close(self):
        self.closed = True


def _run_watchdog_shutdown_race_scenario(
    monkeypatch,
    tmp_path,
    *,
    scenario_name: str,
    in_flight_return,
    worker_alive_at_shutdown: bool,
    memory_limit_bytes: int = 128 * 1024 * 1024,
    in_flight_exception: Exception | None = None,
):
    """Deterministically synchronize poll #2 to complete strictly AFTER rss_stop.set()."""
    import threading

    work_dir = tmp_path / f"work_{scenario_name}"
    work_dir.mkdir()
    fake_proc = _FakeWatchdogProcess()
    in_flight_entered = threading.Event()
    release_in_flight = threading.Event()
    read_count = 0

    def _fake_read_rss(_pid, **_kwargs):
        nonlocal read_count
        read_count += 1
        if read_count == 1:
            return 16 * 1024 * 1024
        if read_count == 2:
            in_flight_entered.set()
            assert release_in_flight.wait(timeout=2.0), "Timed out waiting for rss_stop.set()"
            if in_flight_exception is not None:
                raise in_flight_exception
        return in_flight_return

    orig_start_watchdog = worker._start_posix_rss_watchdog

    def _hooked_start_watchdog(process, limit, stop_event, oom_killed, telemetry_failed=None, abort_event=None):
        orig_set = stop_event.set

        def _set_and_release():
            orig_set()
            release_in_flight.set()

        stop_event.set = _set_and_release
        return orig_start_watchdog(
            process, limit, stop_event, oom_killed, telemetry_failed, abort_event=abort_event
        )

    def _fake_wait_for_result(_process, _conn, _deadline):
        assert in_flight_entered.wait(timeout=2.0), "Watchdog did not enter poll #2"
        if not worker_alive_at_shutdown:
            fake_proc.alive = False
            fake_proc.exitcode = 0
        return ("ok", f"result-{scenario_name}")

    with monkeypatch.context() as mp:
        mp.setattr(tempfile, "tempdir", str(work_dir))
        mp.setattr(worker.sys, "platform", "linux")
        mp.setattr(worker, "RSS_POLL_INTERVAL_SECONDS", 0.005)
        mp.setattr(worker, "_RSS_ZERO_RETRY_DELAYS_SECONDS", (0.001, 0.001))
        mp.setattr(worker.spawn_context, "Process", lambda **_kwargs: fake_proc)
        mp.setattr(worker, "_read_posix_peak_rss_bytes", _fake_read_rss)
        mp.setattr(worker, "_start_posix_rss_watchdog", _hooked_start_watchdog)
        mp.setattr(worker, "wait_for_result", _fake_wait_for_result)

        before_slots = worker.worker_slots._value
        try:
            result = run_in_worker(
                _fast_ok_job,
                "unused",
                expected_errors=(PDFResourceLimitError,),
                memory_limit_bytes=memory_limit_bytes,
            )
            return result, fake_proc, work_dir, before_slots
        except BaseException:
            assert in_flight_entered.is_set(), f"Watchdog never entered poll #2 in {scenario_name}"
            assert release_in_flight.is_set(), f"rss_stop.set() did not fire before poll #2 completed in {scenario_name}"
            assert fake_proc.killed_while_alive, f"Watchdog failed to kill live worker in {scenario_name}"
            assert worker.worker_slots._value == before_slots
            assert list(work_dir.iterdir()) == []
            raise


def test_sec_b1_linux_watchdog_in_flight_sample_during_shutdown_fails_closed(monkeypatch, tmp_path):
    """SEC-B1 / R3 A1: An in-flight watchdog sample when rss_stop.set() fires MUST complete classification:
    unavailable (None / 0) or over-limit on a live worker fails closed; exited worker teardown succeeds."""
    # 1. Live worker + in-flight None after rss_stop.set() -> WorkerCrashedError
    with pytest.raises(WorkerCrashedError):
        _run_watchdog_shutdown_race_scenario(
            monkeypatch, tmp_path, scenario_name="live_none", in_flight_return=None, worker_alive_at_shutdown=True
        )

    # 2. Live worker + in-flight persistent 0 after rss_stop.set() -> WorkerCrashedError
    with pytest.raises(WorkerCrashedError):
        _run_watchdog_shutdown_race_scenario(
            monkeypatch, tmp_path, scenario_name="live_zero", in_flight_return=0, worker_alive_at_shutdown=True
        )

    # 3. Live worker + in-flight over-limit RSS after rss_stop.set() -> PDFResourceLimitError
    limit = 128 * 1024 * 1024
    with pytest.raises(PDFResourceLimitError):
        _run_watchdog_shutdown_race_scenario(
            monkeypatch,
            tmp_path,
            scenario_name="live_oom",
            in_flight_return=limit + 4096,
            worker_alive_at_shutdown=True,
            memory_limit_bytes=limit,
        )

    # 4. Normal teardown control: worker exited cleanly (is_alive() == False) with in-flight None / 0 -> OK
    for label, sample in (("teardown_none", None), ("teardown_zero", 0)):
        value, fake_proc, work_dir, before_slots = _run_watchdog_shutdown_race_scenario(
            monkeypatch,
            tmp_path,
            scenario_name=label,
            in_flight_return=sample,
            worker_alive_at_shutdown=False,
        )
        assert value == f"result-{label}"
        assert not fake_proc.killed_while_alive
        assert worker.worker_slots._value == before_slots
        assert list(work_dir.iterdir()) == []


def test_sec_b1_linux_watchdog_in_flight_exception_during_shutdown_fails_closed(monkeypatch, tmp_path):
    """SEC-B1 / R3 A1: Unexpected watchdog exception on an in-flight read during shutdown fails closed."""
    with pytest.raises(WorkerCrashedError):
        _run_watchdog_shutdown_race_scenario(
            monkeypatch,
            tmp_path,
            scenario_name="live_exc",
            in_flight_return=None,
            worker_alive_at_shutdown=True,
            in_flight_exception=RuntimeError("simulated procfs fault"),
        )


def test_sec_b1_linux_watchdog_join_timeout_fails_closed(monkeypatch, tmp_path):
    """SEC-B1 / R3 A1: If watchdog thread is still alive after join timeout, parent MUST fail closed,
    abort the watchdog cleanly, and never accept ('ok', value) or crash the daemon thread after process.close()."""
    import threading

    work_dir = tmp_path / "work_join_timeout"
    work_dir.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(work_dir))
    monkeypatch.setattr(worker.sys, "platform", "linux")
    monkeypatch.setattr(worker, "RSS_POLL_INTERVAL_SECONDS", 0.005)
    monkeypatch.setattr(worker, "RSS_WATCHDOG_JOIN_TIMEOUT_SECONDS", 0.05)

    fake_proc = _FakeWatchdogProcess()
    in_flight_entered = threading.Event()
    release_hang = threading.Event()
    captured_threads: list[threading.Thread] = []
    thread_errors: list = []
    read_count = 0

    def _hanging_read_rss(_pid, **_kwargs):
        nonlocal read_count
        read_count += 1
        if read_count == 1:
            return 16 * 1024 * 1024
        in_flight_entered.set()
        release_hang.wait(timeout=2.0)
        return None

    orig_start_watchdog = worker._start_posix_rss_watchdog

    def _capture_watchdog(*args, **kwargs):
        t = orig_start_watchdog(*args, **kwargs)
        if t is not None:
            captured_threads.append(t)
        return t

    def _fake_wait_for_result(_process, _conn, _deadline):
        assert in_flight_entered.wait(timeout=2.0), "Watchdog did not enter poll #2"
        return ("ok", "should-not-be-accepted")

    orig_excepthook = threading.excepthook

    def _record_excepthook(args):
        thread_errors.append(args)

    monkeypatch.setattr(threading, "excepthook", _record_excepthook)
    monkeypatch.setattr(worker.spawn_context, "Process", lambda **_kwargs: fake_proc)
    monkeypatch.setattr(worker, "_read_posix_peak_rss_bytes", _hanging_read_rss)
    monkeypatch.setattr(worker, "_start_posix_rss_watchdog", _capture_watchdog)
    monkeypatch.setattr(worker, "wait_for_result", _fake_wait_for_result)

    before_slots = worker.worker_slots._value
    try:
        with pytest.raises(WorkerCrashedError) as exc_info:
            run_in_worker(_fast_ok_job, "unused", expected_errors=(PDFResourceLimitError,))
        assert len(captured_threads) == 1, "Watchdog thread was not started before join-timeout check"
        assert in_flight_entered.is_set(), "Watchdog did not enter poll #2 before join-timeout check"
        assert "RSS telemetry unavailable" in str(exc_info.value)
        assert fake_proc.killed_while_alive, "Hung watchdog join timeout MUST kill worker process"
        assert fake_proc.closed, "Worker cleanup MUST close process handle"
        assert worker.worker_slots._value == before_slots
        assert list(work_dir.iterdir()) == []
    finally:
        release_hang.set()
        for t in captured_threads:
            t.join(timeout=2.0)
            assert not t.is_alive()
        threading.excepthook = orig_excepthook

    assert thread_errors == [], f"Late-exiting watchdog raised unhandled thread exception: {thread_errors!r}"


def test_sec_b1_linux_watchdog_in_progress_kill_vs_process_close_race(monkeypatch, tmp_path):
    """SEC-B1 / R4 R3-1: An in-progress watchdog BaseProcess.kill() paused between _check_closed()
    and _popen.kill() MUST NOT deadlock run_in_worker() and MUST NOT raise AttributeError when
    parent cleanup runs process.close(); deferred close completes deterministically after kill exits."""
    if not sys.platform.startswith("linux"):
        pytest.skip("Linux-only real spawned process cleanup race test")
    import multiprocessing.process as mp_process
    import threading

    work_dir = tmp_path / "work_r3_1_kill_race"
    work_dir.mkdir()

    poll2_entered = threading.Event()
    release_poll2 = threading.Event()
    kill_paused = threading.Event()
    release_kill = threading.Event()
    watchdog_threads: set[threading.Thread] = set()
    spawned_procs: list = []
    thread_errors: list = []
    read_count = 0

    orig_process_cls = worker.spawn_context.Process
    orig_read_rss = worker._read_posix_peak_rss_bytes
    orig_start_watchdog = worker._start_posix_rss_watchdog
    orig_wait_for_result = worker.wait_for_result
    orig_base_kill = mp_process.BaseProcess.kill
    orig_excepthook = threading.excepthook

    def _capture_process(*args, **kwargs):
        proc = orig_process_cls(*args, **kwargs)
        spawned_procs.append(proc)
        return proc

    def _faulting_read_rss(pid, **kwargs):
        nonlocal read_count
        read_count += 1
        if read_count == 1:
            return orig_read_rss(pid, **kwargs)
        watchdog_threads.add(threading.current_thread())
        poll2_entered.set()
        assert release_poll2.wait(timeout=5.0), "Timed out waiting for rss_stop.set()"
        raise RuntimeError("simulated procfs fault during shutdown")

    def _hooked_start_watchdog(process, limit, stop_event, oom_killed, telemetry_failed=None, abort_event=None):
        orig_set = stop_event.set

        def _set_and_release():
            orig_set()
            release_poll2.set()
            if poll2_entered.is_set():
                kill_paused.wait(timeout=2.0)

        stop_event.set = _set_and_release
        t = orig_start_watchdog(
            process, limit, stop_event, oom_killed, telemetry_failed, abort_event=abort_event
        )
        if t is not None:
            watchdog_threads.add(t)
        return t

    def _sync_wait_for_result(process, connection, deadline):
        assert poll2_entered.wait(timeout=5.0), "Watchdog did not enter poll #2"
        return orig_wait_for_result(process, connection, deadline)

    def _paused_base_kill(self):
        if threading.current_thread() in watchdog_threads:
            self._check_closed()
            kill_paused.set()
            assert release_kill.wait(timeout=5.0), "Timed out waiting to resume watchdog BaseProcess.kill()"
            return self._popen.kill()
        return orig_base_kill(self)

    def _record_excepthook(args):
        thread_errors.append(args)

    before_slots = worker.worker_slots._value
    try:
        with monkeypatch.context() as mp:
            mp.setattr(tempfile, "tempdir", str(work_dir))
            mp.setattr(worker, "RSS_POLL_INTERVAL_SECONDS", 0.005)
            mp.setattr(worker, "RSS_WATCHDOG_JOIN_TIMEOUT_SECONDS", 0.05)
            mp.setattr(threading, "excepthook", _record_excepthook)
            mp.setattr(worker.spawn_context, "Process", _capture_process)
            mp.setattr(worker, "_read_posix_peak_rss_bytes", _faulting_read_rss)
            mp.setattr(worker, "_start_posix_rss_watchdog", _hooked_start_watchdog)
            mp.setattr(worker, "wait_for_result", _sync_wait_for_result)
            mp.setattr(mp_process.BaseProcess, "kill", _paused_base_kill)

            with pytest.raises(WorkerCrashedError) as exc_info:
                run_in_worker(_fast_ok_job, "benign-ok", expected_errors=(PDFResourceLimitError,))

            assert "RSS telemetry unavailable" in str(exc_info.value)
            assert kill_paused.is_set(), "Watchdog did not pause inside BaseProcess.kill() before parent returned"
            assert len(spawned_procs) == 1
            spawned_proc = spawned_procs[0]
            assert spawned_proc._closed is False, "process.close() must defer while watchdog kill is in progress"
            assert worker.worker_slots._value == before_slots
            assert list(work_dir.iterdir()) == []

            release_kill.set()
            for t in list(watchdog_threads):
                t.join(timeout=5.0)
                assert not t.is_alive()

            assert spawned_proc._closed is True, "Deferred process.close() did not execute after watchdog kill exited"
            assert id(spawned_proc) not in worker._PROCESS_CLOSE_GUARDS
    finally:
        release_poll2.set()
        release_kill.set()
        for t in list(watchdog_threads):
            t.join(timeout=2.0)
        threading.excepthook = orig_excepthook

    assert thread_errors == [], f"Watchdog raised unhandled exception during process close race: {thread_errors!r}"
    assert multiprocessing.active_children() == []

    # Defense-in-depth: direct unguarded calls absorb AttributeError cleanly.
    class _AttrErrProcess:
        @property
        def pid(self):
            raise AttributeError("'NoneType' object has no attribute 'pid'")

        def is_alive(self):
            raise AttributeError("'NoneType' object has no attribute 'poll'")

        def kill(self):
            raise AttributeError("'NoneType' object has no attribute 'kill'")

    stub = _AttrErrProcess()
    assert worker._safe_process_pid(stub) is None
    assert worker._safe_process_is_alive(stub) is False
    worker.kill_worker(stub)


def test_non_linux_posix_watchdog_shutdown_preserves_r2_behavior(monkeypatch, tmp_path):
    """I-SB-4 / R4 R3-2: Non-Linux POSIX (e.g. freebsd14) preserves R2 shutdown semantics:
    an in-flight over-limit sample released after rss_stop.set() does NOT set oom_killed or kill
    the worker, whereas an active mid-run over-limit sample before rss_stop.set() still triggers OOM."""
    import threading

    limit = 128 * 1024 * 1024

    # Part 1: In-flight over-limit sample released strictly AFTER rss_stop.set() on freebsd14 -> returns OK.
    work_dir_1 = tmp_path / "work_freebsd_shutdown"
    work_dir_1.mkdir()
    fake_proc_1 = _FakeWatchdogProcess()
    in_flight_entered = threading.Event()
    release_in_flight = threading.Event()
    watchdog_threads_1: set[threading.Thread] = set()
    captured_oom_events: list[threading.Event] = []
    killed_by_watchdog = False
    read_count = 0

    orig_fake_kill_1 = fake_proc_1.kill

    def _track_kill_1():
        nonlocal killed_by_watchdog
        if threading.current_thread() in watchdog_threads_1:
            killed_by_watchdog = True
        return orig_fake_kill_1()

    fake_proc_1.kill = _track_kill_1
    orig_start_watchdog = worker._start_posix_rss_watchdog

    def _fake_read_rss_1(_pid, **_kwargs):
        nonlocal read_count
        read_count += 1
        if read_count == 1:
            return 16 * 1024 * 1024
        watchdog_threads_1.add(threading.current_thread())
        in_flight_entered.set()
        assert release_in_flight.wait(timeout=2.0), "Timed out waiting for rss_stop.set()"
        return limit + 4096

    def _hooked_start_1(process, mem_limit, stop_event, oom_killed, telemetry_failed=None, abort_event=None):
        captured_oom_events.append(oom_killed)
        orig_set = stop_event.set

        def _set_and_release():
            orig_set()
            release_in_flight.set()

        stop_event.set = _set_and_release
        t = orig_start_watchdog(
            process, mem_limit, stop_event, oom_killed, telemetry_failed, abort_event=abort_event
        )
        if t is not None:
            watchdog_threads_1.add(t)
        return t

    def _fake_wait_1(_process, _conn, _deadline):
        assert in_flight_entered.wait(timeout=2.0), "Watchdog did not enter poll #2"
        return ("ok", "result-freebsd14")

    before_slots = worker.worker_slots._value
    with monkeypatch.context() as mp:
        mp.setattr(tempfile, "tempdir", str(work_dir_1))
        mp.setattr(worker.sys, "platform", "freebsd14")
        mp.setattr(worker, "RSS_POLL_INTERVAL_SECONDS", 0.005)
        mp.setattr(worker.spawn_context, "Process", lambda **_kwargs: fake_proc_1)
        mp.setattr(worker, "_read_posix_peak_rss_bytes", _fake_read_rss_1)
        mp.setattr(worker, "_start_posix_rss_watchdog", _hooked_start_1)
        mp.setattr(worker, "wait_for_result", _fake_wait_1)

        value = run_in_worker(
            _fast_ok_job,
            "unused",
            expected_errors=(PDFResourceLimitError,),
            memory_limit_bytes=limit,
        )

    assert value == "result-freebsd14"
    assert len(captured_oom_events) == 1 and not captured_oom_events[0].is_set()
    assert killed_by_watchdog is False
    assert fake_proc_1.closed is True
    assert worker.worker_slots._value == before_slots
    assert list(work_dir_1.iterdir()) == []

    # Part 2: Active mid-run over-limit sample BEFORE rss_stop.set() on freebsd14 -> still raises PDFResourceLimitError.
    work_dir_2 = tmp_path / "work_freebsd_active_oom"
    work_dir_2.mkdir()
    fake_proc_2 = _FakeWatchdogProcess()
    oom_killed_fired = threading.Event()
    watchdog_threads_2: set[threading.Thread] = set()
    killed_by_watchdog_2 = False
    read_count_2 = 0

    orig_fake_kill_2 = fake_proc_2.kill

    def _track_kill_2():
        nonlocal killed_by_watchdog_2
        if threading.current_thread() in watchdog_threads_2:
            killed_by_watchdog_2 = True
            oom_killed_fired.set()
        return orig_fake_kill_2()

    fake_proc_2.kill = _track_kill_2

    def _fake_read_rss_2(_pid, **_kwargs):
        nonlocal read_count_2
        read_count_2 += 1
        if read_count_2 == 1:
            return 16 * 1024 * 1024
        watchdog_threads_2.add(threading.current_thread())
        return limit + 4096

    def _fake_wait_2(_process, _conn, _deadline):
        assert oom_killed_fired.wait(timeout=2.0), "Active non-Linux POSIX watchdog did not kill over-limit worker"
        return ("failed", None)

    with monkeypatch.context() as mp:
        mp.setattr(tempfile, "tempdir", str(work_dir_2))
        mp.setattr(worker.sys, "platform", "freebsd14")
        mp.setattr(worker, "RSS_POLL_INTERVAL_SECONDS", 0.005)
        mp.setattr(worker.spawn_context, "Process", lambda **_kwargs: fake_proc_2)
        mp.setattr(worker, "_read_posix_peak_rss_bytes", _fake_read_rss_2)
        mp.setattr(worker, "wait_for_result", _fake_wait_2)

        with pytest.raises(PDFResourceLimitError):
            run_in_worker(
                _fast_ok_job,
                "unused",
                expected_errors=(PDFResourceLimitError,),
                memory_limit_bytes=limit,
            )

    assert killed_by_watchdog_2 is True
    assert fake_proc_2.closed is True
    assert worker.worker_slots._value == before_slots
    assert list(work_dir_2.iterdir()) == []


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux real-spawn process cleanup test")
def test_r4_1_connection_close_failure_still_closes_process_and_clears_guard(monkeypatch, tmp_path):
    """R5 / R4-1 Part 1: Cleanup failures before process close (connection.close(), job handle, temp dir)
    must still request process close (sync or deferred) so guards and sentinel FDs are never stranded."""
    import errno
    import gc
    import multiprocessing
    import os
    import threading

    class _FailingCloseConnection:
        def __init__(self, inner):
            self._inner = inner

        def fileno(self):
            return self._inner.fileno()

        def close(self):
            self._inner.close()
            raise OSError(errno.EIO, "injected result connection close failure")

        def __getattr__(self, name):
            return getattr(self._inner, name)

    # Subcase A: Synchronous path (active_ops == 0) with real spawned process.
    work_dir_sync = tmp_path / "work_r4_1_conn_sync"
    work_dir_sync.mkdir()
    spawned_sync = []
    sentinels_sync = []
    decoded_sync = []
    orig_pipe = worker.spawn_context.Pipe
    orig_process = worker.spawn_context.Process
    orig_wait = worker.wait_for_result
    pipe_call_index = 0

    def _wrapped_pipe(duplex=False):
        nonlocal pipe_call_index
        pipe_call_index += 1
        parent_conn, child_conn = orig_pipe(duplex=duplex)
        if pipe_call_index == 1:
            return _FailingCloseConnection(parent_conn), child_conn
        return parent_conn, child_conn

    def _capture_sync_process(*args, **kwargs):
        proc = orig_process(*args, **kwargs)
        spawned_sync.append(proc)
        return proc

    def _record_sync_wait(process, conn, deadline):
        sentinels_sync.append(process.sentinel)
        res = orig_wait(process, conn, deadline)
        decoded_sync.append(res)
        return res

    before_slots = worker.worker_slots._value
    with monkeypatch.context() as mp:
        mp.setattr(tempfile, "tempdir", str(work_dir_sync))
        mp.setattr(worker.spawn_context, "Pipe", _wrapped_pipe)
        mp.setattr(worker.spawn_context, "Process", _capture_sync_process)
        mp.setattr(worker, "wait_for_result", _record_sync_wait)

        with pytest.raises(OSError) as exc_info:
            run_in_worker(
                _fast_ok_job,
                "ok",
                expected_errors=(PDFResourceLimitError,),
                memory_limit_bytes=256 * 1024 * 1024,
            )

    assert exc_info.value.errno == errno.EIO
    assert decoded_sync == [("ok", "ok")]
    assert len(spawned_sync) == 1
    assert len(sentinels_sync) == 1
    proc_sync = spawned_sync[0]
    sentinel_sync = sentinels_sync[0]
    gc.collect()
    assert proc_sync._closed is True
    assert id(proc_sync) not in worker._PROCESS_CLOSE_GUARDS
    assert worker.worker_slots._value == before_slots
    assert list(work_dir_sync.iterdir()) == []
    with pytest.raises(OSError) as fstat_exc:
        os.fstat(sentinel_sync)
    assert fstat_exc.value.errno == errno.EBADF
    assert multiprocessing.active_children() == []

    # Subcase B: Deferred path (active_ops > 0) when connection.close() fails while watchdog kill is paused.
    work_dir_def = tmp_path / "work_r4_1_conn_deferred"
    work_dir_def.mkdir()
    spawned_def = []
    sentinels_def = []
    watchdog_threads = set()
    thread_errors = []
    poll2_entered = threading.Event()
    release_poll2 = threading.Event()
    kill_entered = threading.Event()
    release_kill = threading.Event()
    orig_read_peak = worker._read_posix_peak_rss_bytes
    orig_start_watchdog = worker._start_posix_rss_watchdog
    read_count = 0
    pipe_call_index_def = 0

    def _wrapped_pipe_def(duplex=False):
        nonlocal pipe_call_index_def
        pipe_call_index_def += 1
        parent_conn, child_conn = orig_pipe(duplex=duplex)
        if pipe_call_index_def == 1:
            return _FailingCloseConnection(parent_conn), child_conn
        return parent_conn, child_conn

    def _capture_def_process(*args, **kwargs):
        proc = orig_process(*args, **kwargs)
        spawned_def.append(proc)
        return proc

    def _sync_read_peak(pid, **kwargs):
        nonlocal read_count
        read_count += 1
        if read_count == 1:
            return orig_read_peak(pid, **kwargs)
        watchdog_threads.add(threading.current_thread())
        poll2_entered.set()
        assert release_poll2.wait(timeout=5.0), "Timed out waiting for rss_stop.set()"
        raise RuntimeError("injected watchdog procfs failure during deferred connection close")

    def _hooked_start_watchdog(process, mem_limit, stop_event, oom_killed, telemetry_failed=None, abort_event=None):
        sentinels_def.append(process.sentinel)
        orig_kill = process.kill

        def _guarded_kill():
            if threading.current_thread() in watchdog_threads:
                kill_entered.set()
                assert release_kill.wait(timeout=5.0), "Timed out releasing paused watchdog kill"
            return orig_kill()

        process.kill = _guarded_kill
        orig_set = stop_event.set

        def _set_and_release():
            orig_set()
            release_poll2.set()
            if poll2_entered.is_set():
                kill_entered.wait(timeout=2.0)

        stop_event.set = _set_and_release
        t = orig_start_watchdog(
            process, mem_limit, stop_event, oom_killed, telemetry_failed, abort_event=abort_event
        )
        if t is not None:
            watchdog_threads.add(t)
        return t

    def _wait_after_poll2(process, conn, deadline):
        assert poll2_entered.wait(timeout=5.0), "Watchdog did not reach poll #2"
        return orig_wait(process, conn, deadline)

    orig_excepthook = threading.excepthook

    def _capture_excepthook(args):
        thread_errors.append(args.exc_value)

    threading.excepthook = _capture_excepthook
    try:
        with monkeypatch.context() as mp:
            mp.setattr(tempfile, "tempdir", str(work_dir_def))
            mp.setattr(worker, "RSS_POLL_INTERVAL_SECONDS", 0.005)
            mp.setattr(worker, "RSS_WATCHDOG_JOIN_TIMEOUT_SECONDS", 0.15)
            mp.setattr(worker.spawn_context, "Pipe", _wrapped_pipe_def)
            mp.setattr(worker.spawn_context, "Process", _capture_def_process)
            mp.setattr(worker, "_read_posix_peak_rss_bytes", _sync_read_peak)
            mp.setattr(worker, "_start_posix_rss_watchdog", _hooked_start_watchdog)
            mp.setattr(worker, "wait_for_result", _wait_after_poll2)

            with pytest.raises(OSError) as def_exc:
                run_in_worker(
                    _fast_ok_job,
                    "unused",
                    expected_errors=(PDFResourceLimitError,),
                    memory_limit_bytes=256 * 1024 * 1024,
                )

        assert def_exc.value.errno == errno.EIO
        assert len(spawned_def) == 1
        assert len(sentinels_def) == 1
        proc_def = spawned_def[0]
        sentinel_def = sentinels_def[0]
        assert kill_entered.is_set()
        guard_def = worker._get_process_close_guard(proc_def)
        assert guard_def is not None
        assert guard_def._close_requested is True
        assert proc_def._closed is False
        assert worker.worker_slots._value == before_slots
        assert list(work_dir_def.iterdir()) == []

        release_kill.set()
        for t in list(watchdog_threads):
            t.join(timeout=5.0)
            assert not t.is_alive()

        assert proc_def._closed is True
        assert id(proc_def) not in worker._PROCESS_CLOSE_GUARDS
        with pytest.raises(OSError) as fstat_def_exc:
            os.fstat(sentinel_def)
        assert fstat_def_exc.value.errno == errno.EBADF
        assert thread_errors == []
        assert multiprocessing.active_children() == []
    finally:
        release_poll2.set()
        release_kill.set()
        for t in list(watchdog_threads):
            t.join(timeout=2.0)
        threading.excepthook = orig_excepthook

    # Subcase C: Earlier _close_windows_job failure still removes temp dir, closes connection, closes process, releases slot.
    stub_temp = tmp_path / "work_r4_1_job_handle_fail"
    stub_temp.mkdir()
    worker._write_worker_marker(str(stub_temp))
    conn_closed = []
    proc_closed = []

    class _StubConn:
        def close(self):
            conn_closed.append(True)

    class _StubProc:
        pid = 424242
        _closed = False

        def close(self):
            self._closed = True
            proc_closed.append(True)

    stub_proc = _StubProc()
    worker._register_process_close_guard(stub_proc)
    stub_slots = threading.BoundedSemaphore(1)
    assert stub_slots.acquire(blocking=False)

    with monkeypatch.context() as mp:
        mp.setattr(
            worker,
            "_close_windows_job",
            lambda _handle: (_ for _ in ()).throw(OSError(errno.EIO, "injected job handle close failure")),
        )
        with pytest.raises(OSError) as job_exc:
            worker.release_worker(stub_proc, _StubConn(), str(stub_temp), stub_slots, job_handle=object())

    assert job_exc.value.errno == errno.EIO
    assert not stub_temp.exists()
    assert conn_closed == [True]
    assert proc_closed == [True]
    assert id(stub_proc) not in worker._PROCESS_CLOSE_GUARDS
    assert stub_slots._value == 1


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux Python spawn finalizer partial-close test")
def test_r4_1_partial_process_close_error_preserves_failure_state_and_propagates(monkeypatch, tmp_path):
    """R6 / R4-1 Part 2: Partial failure inside multiprocessing.util.close_fds() must NOT be swallowed,
    must NOT return benign 'ok', must close remaining still-owned FDs without re-closing FD #1,
    must NOT falsely mark the process/guard closed, must transition out of active _PROCESS_CLOSE_GUARDS
    into weak-referenced failed tracking (auto-evicted on GC), and must surface on both sync and deferred paths."""
    import errno
    import gc
    import multiprocessing
    import multiprocessing.util as mp_util
    import os
    import threading
    import weakref

    # Subcase A: Synchronous partial close_fds() OSError(EIO) after FD #1 before FD #2.
    work_dir_sync = tmp_path / "work_r4_1_partial_sync"
    work_dir_sync.mkdir()
    spawned_sync = []
    captured_fds_sync = []
    decoded_sync = []
    close_calls_sync = []
    orig_process = worker.spawn_context.Process
    orig_wait = worker.wait_for_result
    orig_os_close = os.close
    injected_sync = False

    def _capture_sync_proc(*args, **kwargs):
        proc = orig_process(*args, **kwargs)
        spawned_sync.append(proc)
        return proc

    def _record_sync_wait(process, conn, deadline):
        finalizer_args = list(process._popen.finalizer._args)
        assert len(finalizer_args) >= 2, f"Expected >=2 spawn finalizer FDs, got {finalizer_args!r}"
        captured_fds_sync.extend(finalizer_args)
        res = orig_wait(process, conn, deadline)
        decoded_sync.append(res)
        return res

    def _faulting_close_sync(fd):
        nonlocal injected_sync
        if fd in captured_fds_sync:
            close_calls_sync.append(fd)
        if captured_fds_sync and fd == captured_fds_sync[0] and not injected_sync:
            injected_sync = True
            orig_os_close(fd)
            raise OSError(errno.EIO, "injected partial close_fds EIO after FD 1")
        return orig_os_close(fd)

    before_slots = worker.worker_slots._value
    before_failed_total = worker._FAILED_PROCESS_CLOSE_TOTAL
    proc_sync = None
    try:
        with monkeypatch.context() as mp:
            mp.setattr(tempfile, "tempdir", str(work_dir_sync))
            mp.setattr(worker.spawn_context, "Process", _capture_sync_proc)
            mp.setattr(worker, "wait_for_result", _record_sync_wait)
            mp.setattr(mp_util.os, "close", _faulting_close_sync)

            with pytest.raises(OSError) as sync_exc:
                run_in_worker(
                    _fast_ok_job,
                    "ok",
                    expected_errors=(PDFResourceLimitError,),
                    memory_limit_bytes=256 * 1024 * 1024,
                )

        assert sync_exc.value.errno == errno.EIO
        assert decoded_sync == [("ok", "ok")]
        assert injected_sync is True
        assert len(spawned_sync) == 1
        proc_sync = spawned_sync[0]
        fd1, fd2 = captured_fds_sync[0], captured_fds_sync[1]

        # FD #1 attempted strictly once (no double-close); FD #2 closed by production BEFORE test teardown!
        assert close_calls_sync.count(fd1) == 1
        assert close_calls_sync.count(fd2) == 1
        for fd in captured_fds_sync:
            with pytest.raises(OSError) as fd_stat_exc:
                os.fstat(fd)
            assert fd_stat_exc.value.errno == errno.EBADF

        assert worker.worker_slots._value == before_slots
        assert list(work_dir_sync.iterdir()) == []
        assert proc_sync._closed is False
        assert id(proc_sync) not in worker._PROCESS_CLOSE_GUARDS
        guard_sync = worker._get_process_close_guard(proc_sync)
        assert guard_sync is not None
        assert guard_sync._closed is False
        assert guard_sync._close_requested is True
        assert guard_sync.close_failure is not None
        assert guard_sync.close_failure.error.errno == errno.EIO
        assert guard_sync.close_failure.failed_fd_count == 1
        assert guard_sync.close_failure.closed_fd_count == len(captured_fds_sync) - 1
        assert guard_sync.try_enter() is False
        assert worker._FAILED_PROCESS_CLOSE_TOTAL == before_failed_total + 1

        # Repeated request_close() materializes a fresh OSError without tripping Python Finalize no-op.
        with pytest.raises(OSError) as repeat_exc:
            guard_sync.request_close()
        assert repeat_exc.value is not sync_exc.value
        assert repeat_exc.value.errno == errno.EIO
        assert proc_sync._closed is False
        assert id(proc_sync) not in worker._PROCESS_CLOSE_GUARDS

        # Dropping proc_sync (and pytest's ExceptionInfo holding its traceback) allows GC to collect proc_sync
        # and auto-evict the weak-referenced failed guard.
        proc_sync_id = id(proc_sync)
        proc_sync_wref = weakref.ref(proc_sync)
        del guard_sync, sync_exc, repeat_exc
        spawned_sync.clear()
        proc_sync = None
        gc.collect()
        assert proc_sync_wref() is None
        assert proc_sync_id not in worker._FAILED_PROCESS_CLOSE_GUARDS
    finally:
        if proc_sync is None and spawned_sync:
            proc_sync = spawned_sync[0]
        if proc_sync is not None:
            try:
                if proc_sync._popen is not None:
                    proc_sync._popen.finalizer = None
                proc_sync.close()
            except Exception:
                pass

    assert multiprocessing.active_children() == []

    # Subcase B: Deferred watchdog guard.exit() partial close_fds() OSError(EIO) (inner except path).
    work_dir_def = tmp_path / "work_r4_1_partial_deferred"
    work_dir_def.mkdir()
    spawned_def = []
    captured_fds_def = []
    close_calls_def = []
    watchdog_threads = set()
    thread_errors = []
    poll2_entered = threading.Event()
    release_poll2 = threading.Event()
    kill_entered = threading.Event()
    release_kill = threading.Event()
    orig_read_peak = worker._read_posix_peak_rss_bytes
    orig_start_watchdog = worker._start_posix_rss_watchdog
    orig_wait = worker.wait_for_result
    read_count = 0
    injected_def = False

    def _capture_def_proc(*args, **kwargs):
        proc = orig_process(*args, **kwargs)
        spawned_def.append(proc)
        return proc

    def _faulting_close_def(fd):
        nonlocal injected_def
        if fd in captured_fds_def:
            close_calls_def.append(fd)
        if captured_fds_def and fd == captured_fds_def[0] and not injected_def:
            injected_def = True
            orig_os_close(fd)
            raise OSError(errno.EIO, "injected deferred partial close_fds EIO after FD 1")
        return orig_os_close(fd)

    def _sync_read_peak(pid, **kwargs):
        nonlocal read_count
        read_count += 1
        if read_count == 1:
            return orig_read_peak(pid, **kwargs)
        watchdog_threads.add(threading.current_thread())
        poll2_entered.set()
        assert release_poll2.wait(timeout=5.0)
        raise RuntimeError("injected procfs failure to defer close")

    def _hooked_start_watchdog(process, mem_limit, stop_event, oom_killed, telemetry_failed=None, abort_event=None):
        finalizer_args = list(process._popen.finalizer._args)
        assert len(finalizer_args) >= 2
        captured_fds_def.extend(finalizer_args)
        orig_kill = process.kill

        def _guarded_kill():
            if threading.current_thread() in watchdog_threads:
                kill_entered.set()
                assert release_kill.wait(timeout=5.0), "Timed out releasing paused watchdog kill"
            return orig_kill()

        process.kill = _guarded_kill
        orig_set = stop_event.set

        def _set_and_release():
            orig_set()
            release_poll2.set()
            if poll2_entered.is_set():
                kill_entered.wait(timeout=2.0)

        stop_event.set = _set_and_release
        t = orig_start_watchdog(
            process, mem_limit, stop_event, oom_killed, telemetry_failed, abort_event=abort_event
        )
        if t is not None:
            watchdog_threads.add(t)
        return t

    def _wait_after_poll2(process, conn, deadline):
        assert poll2_entered.wait(timeout=5.0)
        return orig_wait(process, conn, deadline)

    orig_excepthook = threading.excepthook

    def _capture_excepthook(args):
        thread_errors.append(args.exc_value)

    threading.excepthook = _capture_excepthook
    proc_def = None
    try:
        with monkeypatch.context() as mp:
            mp.setattr(tempfile, "tempdir", str(work_dir_def))
            mp.setattr(worker, "RSS_POLL_INTERVAL_SECONDS", 0.005)
            mp.setattr(worker, "RSS_WATCHDOG_JOIN_TIMEOUT_SECONDS", 0.15)
            mp.setattr(worker.spawn_context, "Process", _capture_def_proc)
            mp.setattr(worker, "_read_posix_peak_rss_bytes", _sync_read_peak)
            mp.setattr(worker, "_start_posix_rss_watchdog", _hooked_start_watchdog)
            mp.setattr(worker, "wait_for_result", _wait_after_poll2)
            mp.setattr(mp_util.os, "close", _faulting_close_def)

            with pytest.raises(WorkerCrashedError):
                run_in_worker(
                    _fast_ok_job,
                    "unused",
                    expected_errors=(PDFResourceLimitError,),
                    memory_limit_bytes=256 * 1024 * 1024,
                )

            assert len(spawned_def) == 1
            proc_def = spawned_def[0]
            assert kill_entered.is_set()
            assert proc_def._closed is False

            release_kill.set()
            for t in list(watchdog_threads):
                t.join(timeout=5.0)
                assert not t.is_alive()

        assert injected_def is True
        assert proc_def._closed is False
        assert id(proc_def) not in worker._PROCESS_CLOSE_GUARDS
        guard_def = worker._get_process_close_guard(proc_def)
        assert guard_def is not None
        assert guard_def._closed is False
        assert guard_def.close_failure is not None
        assert guard_def.close_failure.error.errno == errno.EIO
        assert guard_def.close_failure.failed_fd_count == 1
        assert guard_def.close_failure.closed_fd_count == len(captured_fds_def) - 1
        assert len(thread_errors) == 1
        assert isinstance(thread_errors[0], OSError)
        assert thread_errors[0].errno == errno.EIO
        # Both FD #1 and FD #2 closed BEFORE test teardown, each attempted strictly once.
        assert close_calls_def.count(captured_fds_def[0]) == 1
        assert close_calls_def.count(captured_fds_def[1]) == 1
        for fd in captured_fds_def:
            with pytest.raises(OSError) as def_fd_exc:
                os.fstat(fd)
            assert def_fd_exc.value.errno == errno.EBADF
        assert worker.worker_slots._value == before_slots
    finally:
        release_poll2.set()
        release_kill.set()
        for t in list(watchdog_threads):
            t.join(timeout=2.0)
        threading.excepthook = orig_excepthook
        if proc_def is None and spawned_def:
            proc_def = spawned_def[0]
        if proc_def is not None:
            try:
                if proc_def._popen is not None:
                    proc_def._popen.finalizer = None
                proc_def.close()
            except Exception:
                pass

    assert multiprocessing.active_children() == []


def test_r4_1_dual_cleanup_failure_chaining_and_close_value_error_distinction():
    """R6 / R4-1 & R5-1: Verify dual cleanup error chaining in release_worker(), exact ValueError distinction
    between running-process close failure vs benign already-closed process, and fresh immutable replays."""
    import errno
    import gc
    import threading
    import weakref

    # Case 1: Both connection.close() and process.close() raise -> native __context__ on first throw,
    # slot released, active registry empty, weakref failed guard present and auto-evicted on GC.
    conn_err = RuntimeError("connection close failed")
    proc_err = OSError(errno.EIO, "process close failed")

    class _BadConn:
        def close(self):
            raise conn_err

    class _BadProc:
        pid = 999001
        _closed = False

        def close(self):
            raise proc_err

    bad_proc = _BadProc()
    bad_proc_id = id(bad_proc)
    bad_proc_wref = weakref.ref(bad_proc)
    guard_dual = worker._register_process_close_guard(bad_proc)
    slots_dual = threading.BoundedSemaphore(1)
    assert slots_dual.acquire(blocking=False)
    with pytest.raises(OSError) as dual_exc:
        worker.release_worker(bad_proc, _BadConn(), None, slots_dual)
    assert dual_exc.value is proc_err
    assert dual_exc.value.__context__ is conn_err
    assert slots_dual._value == 1
    assert guard_dual._closed is False
    assert guard_dual.close_failure is not None
    assert guard_dual.close_failure.error.errno == errno.EIO
    assert guard_dual.close_failure.error.context is not None
    assert guard_dual.close_failure.error.context.exc_type is RuntimeError
    assert bad_proc_id not in worker._PROCESS_CLOSE_GUARDS
    assert worker._get_process_close_guard(bad_proc) is guard_dual
    del guard_dual, bad_proc, dual_exc, conn_err, proc_err
    gc.collect()
    assert bad_proc_wref() is None
    assert bad_proc_id not in worker._FAILED_PROCESS_CLOSE_GUARDS

    # Case 2: Running-process ValueError (_closed is False) must NOT be swallowed.
    running_err = ValueError("Cannot close a process while it is still running.")

    class _RunningProc:
        pid = 999002
        _closed = False

        def close(self):
            raise running_err

    running_proc = _RunningProc()
    running_proc_id = id(running_proc)
    guard_run = worker._register_process_close_guard(running_proc)
    with pytest.raises(ValueError) as run_exc:
        guard_run.request_close()
    assert run_exc.value is running_err
    assert guard_run._closed is False
    assert guard_run.close_failure is not None
    assert guard_run.close_failure.error.exc_type is ValueError
    assert guard_run.try_enter() is False
    assert running_proc_id not in worker._PROCESS_CLOSE_GUARDS
    assert worker._get_process_close_guard(running_proc) is guard_run
    with pytest.raises(ValueError) as repeat_run_exc:
        guard_run.request_close()
    assert repeat_run_exc.value is not running_err
    assert str(repeat_run_exc.value) == "Cannot close a process while it is still running."
    del guard_run, running_proc, run_exc, repeat_run_exc, running_err
    gc.collect()
    assert running_proc_id not in worker._FAILED_PROCESS_CLOSE_GUARDS

    # Case 3: Already-closed process (_closed is True) completes benignly and unregisters.
    class _AlreadyClosedProc:
        _closed = True

        @property
        def pid(self):
            raise ValueError("process object is closed")

        def close(self):
            raise AssertionError("close() should not be called on already-closed process")

    closed_proc = _AlreadyClosedProc()
    guard_closed = worker._register_process_close_guard(closed_proc)
    guard_closed.request_close()
    assert guard_closed._closed is True
    assert guard_closed.close_failure is None
    assert id(closed_proc) not in worker._PROCESS_CLOSE_GUARDS
    assert id(closed_proc) not in worker._FAILED_PROCESS_CLOSE_GUARDS


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux FD and bounded failure stress test")
def test_r6_r4_1_partial_close_both_fds_fail_and_repeated_failures_bounded(monkeypatch, tmp_path):
    """R6 / R4-1 Part 2: Prove (1) when BOTH spawn finalizer FDs fail with EIO, neither is retried and
    failed_fd_count==2; (2) repeated real-process partial-close failures with slot reuse cause ZERO FD
    leak (/proc/self/fd), ZERO active guard leak, ZERO weakref guard leak after GC, and strictly bounded
    diagnostic history; (3) non-weakref __slots__ stubs stay bounded at _MAX_FAILED_PROCESS_CLOSE_RECORDS;
    (4) monkeypatching multiprocessing.util.close_fds still recovers remaining FDs."""
    import errno
    import gc
    import multiprocessing
    import multiprocessing.util as mp_util
    import os
    import threading

    orig_process = worker.spawn_context.Process
    orig_wait = worker.wait_for_result
    orig_os_close = os.close

    # Part 1: Both FD #1 and FD #2 fail with EIO -> each attempted strictly once, failed_fd_count == 2.
    work_dir_both = tmp_path / "work_r6_both_fds_fail"
    work_dir_both.mkdir()
    captured_both = []
    close_calls_both = []
    spawned_both = []

    def _capture_both_proc(*args, **kwargs):
        proc = orig_process(*args, **kwargs)
        spawned_both.append(proc)
        return proc

    def _record_both_wait(process, conn, deadline):
        captured_both.extend(list(process._popen.finalizer._args))
        return orig_wait(process, conn, deadline)

    def _fail_both_close(fd):
        if fd in captured_both:
            close_calls_both.append(fd)
            orig_os_close(fd)
            raise OSError(errno.EIO, f"injected EIO on fd {fd}")
        return orig_os_close(fd)

    with monkeypatch.context() as mp:
        mp.setattr(tempfile, "tempdir", str(work_dir_both))
        mp.setattr(worker.spawn_context, "Process", _capture_both_proc)
        mp.setattr(worker, "wait_for_result", _record_both_wait)
        mp.setattr(mp_util.os, "close", _fail_both_close)

        with pytest.raises(OSError) as both_exc:
            run_in_worker(
                _fast_ok_job,
                "ok",
                expected_errors=(PDFResourceLimitError,),
                memory_limit_bytes=256 * 1024 * 1024,
            )

    assert both_exc.value.errno == errno.EIO
    assert len(captured_both) >= 2
    for fd in captured_both:
        assert close_calls_both.count(fd) == 1
    proc_both = spawned_both[0]
    guard_both = worker._get_process_close_guard(proc_both)
    assert guard_both is not None and guard_both._closed is False
    assert guard_both.close_failure is not None
    assert guard_both.close_failure.failed_fd_count == len(captured_both)
    assert guard_both.close_failure.closed_fd_count == 0
    assert id(proc_both) not in worker._PROCESS_CLOSE_GUARDS
    del guard_both, proc_both, both_exc
    spawned_both.clear()
    gc.collect()

    # Part 2: 12 consecutive real-spawn partial-close failures with slot reuse -> 0 FD growth, 0 leaked guards.
    gc.collect()
    baseline_fd_count = len(os.listdir("/proc/self/fd"))
    before_total = worker._FAILED_PROCESS_CLOSE_TOTAL
    before_slots = worker.worker_slots._value
    work_dir_rep = tmp_path / "work_r6_repeated_partial"
    work_dir_rep.mkdir()

    for idx in range(12):
        iter_fds = []
        iter_injected = False

        def _rec_wait(process, conn, deadline, _fds=iter_fds):
            _fds.extend(list(process._popen.finalizer._args))
            return orig_wait(process, conn, deadline)

        def _fault_first(fd, _fds=iter_fds):
            nonlocal iter_injected
            if _fds and fd == _fds[0] and not iter_injected:
                iter_injected = True
                orig_os_close(fd)
                raise OSError(errno.EIO, f"repeated EIO #{idx}")
            return orig_os_close(fd)

        with monkeypatch.context() as mp:
            mp.setattr(tempfile, "tempdir", str(work_dir_rep))
            mp.setattr(worker, "wait_for_result", _rec_wait)
            mp.setattr(mp_util.os, "close", _fault_first)
            with pytest.raises(OSError) as rep_exc:
                run_in_worker(
                    _fast_ok_job,
                    "ok",
                    expected_errors=(PDFResourceLimitError,),
                    memory_limit_bytes=256 * 1024 * 1024,
                )
        assert rep_exc.value.errno == errno.EIO
        assert iter_injected is True
        for fd in iter_fds:
            with pytest.raises(OSError) as st_exc:
                os.fstat(fd)
            assert st_exc.value.errno == errno.EBADF
        del rep_exc

    gc.collect()
    after_fd_count = len(os.listdir("/proc/self/fd"))
    assert after_fd_count <= baseline_fd_count, f"FD leak detected: {baseline_fd_count} -> {after_fd_count}"
    assert worker.worker_slots._value == before_slots
    assert len(worker._PROCESS_CLOSE_GUARDS) == 0
    assert len(worker._FAILED_PROCESS_CLOSE_GUARDS) == 0
    assert len(worker._FAILED_PROCESS_CLOSES) <= worker._MAX_FAILED_PROCESS_CLOSE_RECORDS
    assert worker._FAILED_PROCESS_CLOSE_TOTAL == before_total + 12
    assert multiprocessing.active_children() == []

    # Part 3: 100 non-weakref __slots__ stub failures -> bounded fallback & diagnostic deque <= 64.
    class _SlotsStubProc:
        __slots__ = ("pid", "_closed")

        def __init__(self, pid):
            self.pid = pid
            self._closed = False

        def close(self):
            raise OSError(errno.EIO, f"slots stub fail {self.pid}")

    try:
        for idx in range(100):
            sproc = _SlotsStubProc(800000 + idx)
            sguard = worker._register_process_close_guard(sproc)
            with pytest.raises(OSError):
                sguard.request_close()
        assert len(worker._PROCESS_CLOSE_GUARDS) == 0
        assert len(worker._FAILED_PROCESS_CLOSE_GUARDS_FALLBACK) <= worker._MAX_FAILED_PROCESS_CLOSE_RECORDS
        assert len(worker._FAILED_PROCESS_CLOSES) <= worker._MAX_FAILED_PROCESS_CLOSE_RECORDS
    finally:
        with worker._PROCESS_CLOSE_GUARDS_LOCK:
            worker._FAILED_PROCESS_CLOSE_GUARDS_FALLBACK.clear()

    # Part 4: Replacing multiprocessing.util.close_fds before start still recovers FD #2.
    work_dir_cb = tmp_path / "work_r6_close_fds_patch"
    work_dir_cb.mkdir()
    captured_cb_fds = []
    cb_seen = []

    def _custom_close_fds(*fds):
        for fd in fds:
            cb_seen.append(fd)
            orig_os_close(fd)
            if captured_cb_fds and fd == captured_cb_fds[0]:
                raise OSError(errno.EIO, "custom close_fds EIO on fd1")

    def _record_cb_wait(process, conn, deadline):
        captured_cb_fds.extend(list(process._popen.finalizer._args))
        return orig_wait(process, conn, deadline)

    with monkeypatch.context() as mp:
        mp.setattr(tempfile, "tempdir", str(work_dir_cb))
        mp.setattr(mp_util, "close_fds", _custom_close_fds)
        mp.setattr(worker, "wait_for_result", _record_cb_wait)
        with pytest.raises(OSError) as cb_exc:
            run_in_worker(
                _fast_ok_job,
                "ok",
                expected_errors=(PDFResourceLimitError,),
                memory_limit_bytes=256 * 1024 * 1024,
            )

    assert cb_exc.value.errno == errno.EIO
    assert len(captured_cb_fds) >= 2
    assert cb_seen.count(captured_cb_fds[0]) == 1
    assert cb_seen.count(captured_cb_fds[1]) == 1
    for fd in captured_cb_fds:
        with pytest.raises(OSError) as st_exc:
            os.fstat(fd)
        assert st_exc.value.errno == errno.EBADF
    del cb_exc
    gc.collect()
    assert len(worker._PROCESS_CLOSE_GUARDS) == 0
    assert len(worker._FAILED_PROCESS_CLOSE_GUARDS) == 0


def test_r6_r5_1_failed_close_releases_caller_frames_and_preserves_replay_cause():
    """R6 / R5-1: Prove (1) caller-local payloads on single- and dual-failure paths are GC-collected
    immediately after first error returns EVEN WHILE the failed process and guard remain alive;
    (2) replaying guard.request_close() inside an unrelated active LookupError preserves the original
    connection-close cause, does not mutate the stored failure record, produces fresh exceptions with
    __suppress_context__=True, and keeps traceback depth strictly constant across replays."""
    import errno
    import gc
    import threading
    import traceback
    import weakref

    class _Payload:
        pass

    class _StubProc:
        def __init__(self, pid):
            self.pid = pid
            self._closed = False

        def close(self):
            raise OSError(errno.EIO, "stub process close EIO")

    # Part 1: Single-failure caller-local payload GC while proc & guard stay alive.
    proc_single = _StubProc(910001)
    guard_single = worker._register_process_close_guard(proc_single)

    def _run_single_caller():
        local_payload = _Payload()
        wref = weakref.ref(local_payload)
        slots = threading.BoundedSemaphore(1)
        assert slots.acquire(blocking=False)
        try:
            worker.release_worker(proc_single, None, None, slots)
        except OSError as err:
            assert err.errno == errno.EIO
        assert slots._value == 1
        return wref

    single_payload_wref = _run_single_caller()
    gc.collect()
    assert single_payload_wref() is None, "Failed guard pinned single-failure caller frame / payload"
    assert guard_single._closed is False
    assert worker._get_process_close_guard(proc_single) is guard_single

    # Part 2: Dual-failure caller-local & connection-frame payloads GC while proc & guard stay alive,
    # PLUS 4 replays inside an unrelated except LookupError: handler.
    proc_dual = _StubProc(910002)
    guard_dual = worker._register_process_close_guard(proc_dual)

    def _run_dual_caller():
        caller_payload = _Payload()
        conn_payload_holder = []

        class _FailingConn:
            def close(self):
                conn_local = _Payload()
                conn_payload_holder.append(weakref.ref(conn_local))
                raise RuntimeError("original connection close failure")

        caller_wref = weakref.ref(caller_payload)
        slots = threading.BoundedSemaphore(1)
        assert slots.acquire(blocking=False)
        try:
            worker.release_worker(proc_dual, _FailingConn(), None, slots)
        except OSError as err:
            assert err.errno == errno.EIO
            assert isinstance(err.__context__, RuntimeError)
            assert str(err.__context__) == "original connection close failure"
        assert slots._value == 1
        return caller_wref, conn_payload_holder[0]

    dual_caller_wref, dual_conn_wref = _run_dual_caller()
    gc.collect()
    assert dual_caller_wref() is None, "Failed guard pinned dual-failure caller frame / payload"
    assert dual_conn_wref() is None, "Failed guard pinned connection.close() frame / payload"

    snapshot_before = guard_dual.close_failure
    assert snapshot_before is not None
    assert snapshot_before.error.exc_type is OSError
    assert snapshot_before.error.errno == errno.EIO
    assert snapshot_before.error.context is not None
    assert snapshot_before.error.context.exc_type is RuntimeError
    assert snapshot_before.error.context.message == "original connection close failure"

    replay_instances = []
    tb_depths = []
    for i in range(4):
        try:
            raise LookupError(f"unrelated active lookup error #{i}")
        except LookupError:
            try:
                guard_dual.request_close()
            except OSError as replayed:
                replay_instances.append(replayed)
                tb_depths.append(len(traceback.extract_tb(replayed.__traceback__)))
                assert replayed.errno == errno.EIO
                assert isinstance(replayed.__cause__, RuntimeError)
                assert str(replayed.__cause__) == "original connection close failure"
                assert replayed.__suppress_context__ is True

    # Every replay is a distinct fresh instance, traceback depth is constant, stored record is untouched.
    assert len({id(e) for e in replay_instances}) == 4
    assert len(set(tb_depths)) == 1, f"Traceback depth grew across replays: {tb_depths}"
    assert guard_dual.close_failure is snapshot_before
    assert guard_dual.close_failure.error.context.exc_type is RuntimeError
    assert guard_dual.close_failure.error.context.message == "original connection close failure"

    # Part 3: 3-level cleanup chain (E3 -> E2 -> E1) preserves full depth on replay, AND explicit
    # `raise ... from None` is respected (suppressed context is NOT resurrected on replay).
    class _ThreeHopProc:
        pid = 910003
        _closed = False

        def close(self):
            raise OSError(errno.EIO, "hop3 process close")

    class _Hop2Conn:
        def close(self):
            try:
                raise KeyError("hop1 inner root")
            except KeyError:
                raise RuntimeError("hop2 connection close")

    proc_hop3 = _ThreeHopProc()
    guard_hop3 = worker._register_process_close_guard(proc_hop3)
    slots_hop3 = threading.BoundedSemaphore(1)
    assert slots_hop3.acquire(blocking=False)
    with pytest.raises(OSError):
        worker.release_worker(proc_hop3, _Hop2Conn(), None, slots_hop3)
    assert slots_hop3._value == 1
    try:
        raise LookupError("unrelated")
    except LookupError:
        with pytest.raises(OSError) as hop3_replay:
            guard_hop3.request_close()
    assert hop3_replay.value.errno == errno.EIO
    assert isinstance(hop3_replay.value.__cause__, RuntimeError)
    assert str(hop3_replay.value.__cause__) == "hop2 connection close"
    assert isinstance(hop3_replay.value.__cause__.__cause__, KeyError)
    assert "hop1 inner root" in str(hop3_replay.value.__cause__.__cause__)

    class _SuppressedProc:
        pid = 910004
        _closed = False

        def close(self):
            raise OSError(errno.EIO, "suppressed close error") from None

    class _SuppressedConn:
        def close(self):
            raise RuntimeError("suppressed connection error")

    proc_sup = _SuppressedProc()
    guard_sup = worker._register_process_close_guard(proc_sup)
    slots_sup = threading.BoundedSemaphore(1)
    assert slots_sup.acquire(blocking=False)
    with pytest.raises(OSError):
        worker.release_worker(proc_sup, _SuppressedConn(), None, slots_sup)
    try:
        raise LookupError("unrelated")
    except LookupError:
        with pytest.raises(OSError) as sup_replay:
            guard_sup.request_close()
    assert sup_replay.value.errno == errno.EIO
    assert sup_replay.value.__cause__ is None
    assert sup_replay.value.__suppress_context__ is True

    # Dropping proc_single / proc_dual / proc_hop3 / proc_sup auto-evicts all from weakref failed table.
    id_s, id_d, id_h, id_sup = id(proc_single), id(proc_dual), id(proc_hop3), id(proc_sup)
    del (
        guard_single,
        guard_dual,
        guard_hop3,
        guard_sup,
        proc_single,
        proc_dual,
        proc_hop3,
        proc_sup,
        replay_instances,
        hop3_replay,
        sup_replay,
    )
    gc.collect()
    assert id_s not in worker._FAILED_PROCESS_CLOSE_GUARDS
    assert id_d not in worker._FAILED_PROCESS_CLOSE_GUARDS
    assert id_h not in worker._FAILED_PROCESS_CLOSE_GUARDS
    assert id_sup not in worker._FAILED_PROCESS_CLOSE_GUARDS


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux watchdog outer-except deferred close test")
def test_r6_watchdog_outer_except_deferred_close_preserves_telemetry_flag(monkeypatch):
    """R6 / Codex R5 line 48: When a deferred partial-close OSError(EIO) is raised inside _watch()'s
    outer try block (via _safe_process_is_alive() with NO prior telemetry error), _watch()'s outer
    except handler must re-raise EIO to threading.excepthook WITHOUT setting telemetry_failed,
    while closing FD #2 before test teardown."""
    import errno
    import gc
    import multiprocessing
    import multiprocessing.util as mp_util
    import os
    import threading
    import time

    orig_process = worker.spawn_context.Process
    orig_os_close = os.close
    orig_start_watchdog = worker._start_posix_rss_watchdog

    # Spawn a deterministically long-lived child so Step 1 and Step 2 entry never race child exit.
    proc = orig_process(target=time.sleep, args=(10.0,), daemon=True)
    worker._register_process_close_guard(proc)
    proc.start()
    captured_fds = list(proc._popen.finalizer._args)
    assert len(captured_fds) >= 2

    main_thread = threading.current_thread()
    is_alive_entered = threading.Event()
    release_is_alive = threading.Event()
    thread_errors = []
    injected = False
    watchdog_is_alive_calls = 0
    orig_is_alive = proc.is_alive

    def _guarded_is_alive():
        nonlocal watchdog_is_alive_calls
        if threading.current_thread() is not main_thread:
            watchdog_is_alive_calls += 1
            if watchdog_is_alive_calls == 2:
                is_alive_entered.set()
                assert release_is_alive.wait(timeout=5.0), "Timed out releasing paused is_alive()"
        return orig_is_alive()

    def _faulting_close(fd):
        nonlocal injected
        if fd == captured_fds[0] and not injected:
            injected = True
            orig_os_close(fd)
            raise OSError(errno.EIO, "injected outer-except deferred EIO after FD 1")
        return orig_os_close(fd)

    # Patch AFTER proc.start() (so pickling stays clean) and BEFORE _start_posix_rss_watchdog() (zero race).
    proc.is_alive = _guarded_is_alive

    stop_event = threading.Event()
    oom_killed = threading.Event()
    telemetry_failed = threading.Event()
    abort_event = threading.Event()
    orig_excepthook = threading.excepthook

    def _capture_excepthook(args):
        thread_errors.append(args.exc_value)

    threading.excepthook = _capture_excepthook
    watch_thread = None
    try:
        with monkeypatch.context() as mp:
            mp.setattr(worker, "RSS_POLL_INTERVAL_SECONDS", 0.005)
            mp.setattr(mp_util.os, "close", _faulting_close)

            watch_thread = orig_start_watchdog(
                proc,
                256 * 1024 * 1024,
                stop_event,
                oom_killed,
                telemetry_failed,
                abort_event=abort_event,
            )
            assert watch_thread is not None

            assert is_alive_entered.wait(timeout=5.0), "Watchdog did not enter Step 2 _safe_process_is_alive()"

            # Terminate and reap child, then request close while watchdog is paused inside _safe_process_is_alive()
            # (abort_event is intentionally NOT set, proving outer except checks close error BEFORE telemetry_failed!).
            orig_kill = proc.kill
            orig_kill()
            proc.join(timeout=5.0)
            assert proc.exitcode is not None
            guard = worker._get_process_close_guard(proc)
            assert guard is not None
            guard.request_close()
            assert proc._closed is False

            release_is_alive.set()
            watch_thread.join(timeout=5.0)
            assert not watch_thread.is_alive()

        assert injected is True
        assert telemetry_failed.is_set() is False, "Outer except spuriously set telemetry_failed on deferred close error"
        assert len(thread_errors) == 1
        assert isinstance(thread_errors[0], OSError)
        assert thread_errors[0].errno == errno.EIO
        assert proc._closed is False
        assert id(proc) not in worker._PROCESS_CLOSE_GUARDS
        for fd in captured_fds:
            with pytest.raises(OSError) as st_exc:
                os.fstat(fd)
            assert st_exc.value.errno == errno.EBADF
    finally:
        release_is_alive.set()
        stop_event.set()
        abort_event.set()
        try:
            proc.kill()
        except Exception:
            pass
        if watch_thread is not None:
            watch_thread.join(timeout=2.0)
        threading.excepthook = orig_excepthook
        try:
            proc.join(timeout=2.0)
            if proc._popen is not None:
                proc._popen.finalizer = None
            proc.close()
        except Exception:
            pass
    del proc
    gc.collect()
    assert multiprocessing.active_children() == []


def test_r7_unformattable_nested_context_preserves_original_error_cleanup_replay_and_gc(monkeypatch, tmp_path):
    """R7 / Codex R6 blocker: When a nested connection.close() exception raises in both __str__ and __repr__,
    process.close() OSError(EIO) must still propagate unchanged on first throw, guard must exit _closing and
    _PROCESS_CLOSE_GUARDS, repeated request_close() must still raise (never return None), and both caller
    payloads and process must be GC-collected cleanly (tested on stub AND real Linux spawn with FD #2 recovery)."""
    import errno
    import gc
    import multiprocessing
    import multiprocessing.util as mp_util
    import os
    import threading
    import weakref

    class _Payload:
        pass

    class _UnformattableConnError(Exception):
        def __str__(self):
            raise ValueError("hostile __str__ failure")

        def __repr__(self):
            raise TypeError("hostile __repr__ failure")

    # Subcase 1A: Stub reproduction of Codex R6's exact scenario.
    class _StubProc:
        pid = 970001
        _closed = False

        def close(self):
            raise OSError(errno.EIO, "proc close failed")

    proc_stub = _StubProc()
    proc_stub_id = id(proc_stub)
    proc_stub_wref = weakref.ref(proc_stub)
    guard_stub = worker._register_process_close_guard(proc_stub)

    def _run_stub_caller():
        caller_local = _Payload()
        conn_wrefs = []

        class _HostileConn:
            def close(self):
                conn_local = _Payload()
                conn_wrefs.append(weakref.ref(conn_local))
                raise _UnformattableConnError()

        slots = threading.BoundedSemaphore(1)
        assert slots.acquire(blocking=False)
        caught = None
        try:
            worker.release_worker(proc_stub, _HostileConn(), None, slots)
        except OSError as err:
            caught = err
        assert slots._value == 1
        assert caught is not None, "Original OSError(EIO) was replaced by diagnostic error!"
        assert caught.errno == errno.EIO
        assert caught.strerror == "proc close failed"
        assert isinstance(caught.__context__, _UnformattableConnError)
        return weakref.ref(caller_local), conn_wrefs[0]

    caller_wref, conn_wref = _run_stub_caller()
    gc.collect()

    assert caller_wref() is None, "Caller payload was pinned across GC"
    assert conn_wref() is None, "Connection payload was pinned across GC"
    assert guard_stub._closing is False
    assert guard_stub._closed is False
    assert guard_stub._process is None
    assert proc_stub_id not in worker._PROCESS_CLOSE_GUARDS
    assert worker._get_process_close_guard(proc_stub) is guard_stub
    assert guard_stub.close_failure is not None
    assert guard_stub.close_failure.error.exc_type is OSError
    assert guard_stub.close_failure.error.errno == errno.EIO
    assert guard_stub.close_failure.error.strerror == "proc close failed"
    assert guard_stub.close_failure.error.context is not None
    assert guard_stub.close_failure.error.context.exc_type is _UnformattableConnError
    assert "unformattable" in guard_stub.close_failure.error.context.message

    # Repeated request_close() under unrelated active LookupError must NOT return None.
    try:
        raise LookupError("unrelated active exception")
    except LookupError:
        with pytest.raises(OSError) as replay_exc:
            guard_stub.request_close()
    assert replay_exc.value.errno == errno.EIO
    assert replay_exc.value.__suppress_context__ is True
    assert replay_exc.value.__cause__ is not None

    del guard_stub, proc_stub, replay_exc
    gc.collect()
    assert proc_stub_wref() is None, "Process remained pinned in active registry after caller dropped ref"
    assert proc_stub_id not in worker._FAILED_PROCESS_CLOSE_GUARDS

    # Subcase 1B: Real spawned Linux process with unformattable connection error + partial close_fds EIO.
    if not sys.platform.startswith("linux"):
        return

    class _HostileRealConn:
        def __init__(self, inner):
            self._inner = inner

        def fileno(self):
            return self._inner.fileno()

        def close(self):
            self._inner.close()
            raise _UnformattableConnError()

        def __getattr__(self, name):
            return getattr(self._inner, name)

    work_dir = tmp_path / "work_r7_real_nested_unformattable"
    work_dir.mkdir()
    orig_pipe = worker.spawn_context.Pipe
    orig_process = worker.spawn_context.Process
    orig_wait = worker.wait_for_result
    orig_os_close = os.close
    pipe_idx = 0
    spawned = []
    captured_fds = []
    close_calls = []
    injected = False

    def _wrapped_pipe(duplex=False):
        nonlocal pipe_idx
        pipe_idx += 1
        p_conn, c_conn = orig_pipe(duplex=duplex)
        if pipe_idx == 1:
            return _HostileRealConn(p_conn), c_conn
        return p_conn, c_conn

    def _capture_proc(*args, **kwargs):
        proc = orig_process(*args, **kwargs)
        spawned.append(proc)
        return proc

    def _record_wait(process, conn, deadline):
        captured_fds.extend(list(process._popen.finalizer._args))
        return orig_wait(process, conn, deadline)

    def _faulting_close(fd):
        nonlocal injected
        if fd in captured_fds:
            close_calls.append(fd)
        if captured_fds and fd == captured_fds[0] and not injected:
            injected = True
            orig_os_close(fd)
            raise OSError(errno.EIO, "real spawn partial close_fds EIO with hostile conn context")
        return orig_os_close(fd)

    before_slots = worker.worker_slots._value
    with monkeypatch.context() as mp:
        mp.setattr(tempfile, "tempdir", str(work_dir))
        mp.setattr(worker.spawn_context, "Pipe", _wrapped_pipe)
        mp.setattr(worker.spawn_context, "Process", _capture_proc)
        mp.setattr(worker, "wait_for_result", _record_wait)
        mp.setattr(mp_util.os, "close", _faulting_close)

        with pytest.raises(OSError) as real_exc:
            run_in_worker(
                _fast_ok_job,
                "ok",
                expected_errors=(PDFResourceLimitError,),
                memory_limit_bytes=256 * 1024 * 1024,
            )

    assert real_exc.value.errno == errno.EIO
    assert isinstance(real_exc.value.__context__, _UnformattableConnError)
    assert injected is True
    assert worker.worker_slots._value == before_slots
    assert list(work_dir.iterdir()) == []
    assert len(captured_fds) >= 2
    assert close_calls.count(captured_fds[0]) == 1
    assert close_calls.count(captured_fds[1]) == 1
    for fd in captured_fds:
        with pytest.raises(OSError) as st_exc:
            os.fstat(fd)
        assert st_exc.value.errno == errno.EBADF

    proc_real = spawned[0]
    proc_real_id = id(proc_real)
    proc_real_wref = weakref.ref(proc_real)
    guard_real = worker._get_process_close_guard(proc_real)
    assert guard_real is not None
    assert guard_real._closing is False
    assert guard_real._closed is False
    assert guard_real._process is None
    assert proc_real_id not in worker._PROCESS_CLOSE_GUARDS
    with pytest.raises(OSError) as real_replay_exc:
        guard_real.request_close()
    assert real_replay_exc.value.errno == errno.EIO

    del guard_real, proc_real, real_exc, real_replay_exc
    spawned.clear()
    gc.collect()
    assert proc_real_wref() is None
    assert proc_real_id not in worker._FAILED_PROCESS_CLOSE_GUARDS
    assert multiprocessing.active_children() == []


def test_r7_unformattable_primary_exception_and_hostile_properties_preserve_lifecycle():
    """R7: Hostile primary process.close() exceptions (failing __str__, __repr__, strerror, filename,
    filename2, or requiring extra constructor args) must never block cleanup, replace the original
    error, wedge _closing, pin the process, or allow false success on repeated request_close()."""
    import errno
    import gc
    import threading
    import weakref

    class _HostileOSError(OSError):
        def __init__(self):
            super().__init__(errno.EIO, "base")

        @property
        def strerror(self):
            raise RuntimeError("hostile strerror getter")

        @property
        def filename(self):
            raise RuntimeError("hostile filename getter")

        @property
        def filename2(self):
            raise RuntimeError("hostile filename2 getter")

        def __str__(self):
            raise ValueError("hostile primary __str__")

        def __repr__(self):
            raise TypeError("hostile primary __repr__")

    class _HostileTwoArgError(Exception):
        def __init__(self, a, b):
            super().__init__(a, b)

        def __str__(self):
            raise ValueError("two-arg __str__ boom")

        def __repr__(self):
            raise TypeError("two-arg __repr__ boom")

    # Case A: Hostile 0-arg OSError subclass -> preserves original instance on first throw & errno in close_failure record.
    primary_os_err = _HostileOSError()

    class _ProcA:
        pid = 970101
        _closed = False

        def close(self):
            raise primary_os_err

    proc_a = _ProcA()
    proc_a_id = id(proc_a)
    proc_a_wref = weakref.ref(proc_a)
    guard_a = worker._register_process_close_guard(proc_a)
    slots_a = threading.BoundedSemaphore(1)
    assert slots_a.acquire(blocking=False)
    with pytest.raises(_HostileOSError) as exc_a:
        worker.release_worker(proc_a, None, None, slots_a)
    assert exc_a.value is primary_os_err
    assert slots_a._value == 1
    assert guard_a._closing is False
    assert guard_a._closed is False
    assert guard_a._process is None
    assert proc_a_id not in worker._PROCESS_CLOSE_GUARDS
    assert guard_a.close_failure is not None
    assert guard_a.close_failure.error.errno == errno.EIO
    with pytest.raises(Exception) as replay_a:
        guard_a.request_close()
    assert isinstance(replay_a.value, (OSError, RuntimeError))
    del guard_a, proc_a, exc_a, replay_a, primary_os_err
    gc.collect()
    assert proc_a_wref() is None
    assert proc_a_id not in worker._FAILED_PROCESS_CLOSE_GUARDS

    # Case B: Unconstructible 2-arg hostile primary exception -> replays as RuntimeError, never None.
    primary_two_err = _HostileTwoArgError("x", "y")

    class _ProcB:
        pid = 970102
        _closed = False

        def close(self):
            raise primary_two_err

    proc_b = _ProcB()
    proc_b_id = id(proc_b)
    proc_b_wref = weakref.ref(proc_b)
    guard_b = worker._register_process_close_guard(proc_b)
    slots_b = threading.BoundedSemaphore(1)
    assert slots_b.acquire(blocking=False)
    with pytest.raises(_HostileTwoArgError) as exc_b:
        worker.release_worker(proc_b, None, None, slots_b)
    assert exc_b.value is primary_two_err
    assert slots_b._value == 1
    assert guard_b._closing is False
    assert guard_b._closed is False
    assert guard_b._process is None
    assert proc_b_id not in worker._PROCESS_CLOSE_GUARDS
    with pytest.raises(RuntimeError) as replay_b:
        guard_b.request_close()
    assert "_HostileTwoArgError" in str(replay_b.value)
    del guard_b, proc_b, exc_b, replay_b, primary_two_err
    gc.collect()
    assert proc_b_wref() is None
    assert proc_b_id not in worker._FAILED_PROCESS_CLOSE_GUARDS

    # Case C: Empty-message exception (RuntimeError()) preserves message == "" and replays with args == ()
    # (never falsely marked "unformattable"), and hostile str subclass is coerced to exact str so its payload GCs.
    class _EmptyProc:
        pid = 970103
        _closed = False

        def close(self):
            raise RuntimeError()

    proc_c = _EmptyProc()
    proc_c_id = id(proc_c)
    guard_c = worker._register_process_close_guard(proc_c)
    slots_c = threading.BoundedSemaphore(1)
    assert slots_c.acquire(blocking=False)
    with pytest.raises(RuntimeError):
        worker.release_worker(proc_c, None, None, slots_c)
    assert guard_c.close_failure is not None
    assert guard_c.close_failure.error.message == ""
    with pytest.raises(RuntimeError) as replay_c:
        guard_c.request_close()
    assert replay_c.value.args == ()
    del guard_c, proc_c, replay_c
    gc.collect()
    assert proc_c_id not in worker._FAILED_PROCESS_CLOSE_GUARDS

    class _LeakyStr(str):
        pass

    class _Payload:
        pass

    payload_holder = []

    class _LeakyStrProc:
        pid = 970104
        _closed = False

        def close(self):
            p = _Payload()
            payload_holder.append(weakref.ref(p))
            s = _LeakyStr("leaky-message")
            s.payload = p
            raise RuntimeError(s)

    proc_d = _LeakyStrProc()
    proc_d_id = id(proc_d)
    guard_d = worker._register_process_close_guard(proc_d)
    slots_d = threading.BoundedSemaphore(1)
    assert slots_d.acquire(blocking=False)
    try:
        worker.release_worker(proc_d, None, None, slots_d)
    except RuntimeError:
        pass
    gc.collect()
    assert guard_d.close_failure is not None
    assert type(guard_d.close_failure.error.message) is str
    assert guard_d.close_failure.error.message == "leaky-message"
    assert payload_holder[0]() is None, "str subclass payload was retained by _ExceptionSnapshot"
    del guard_d, proc_d
    gc.collect()
    assert proc_d_id not in worker._FAILED_PROCESS_CLOSE_GUARDS


def test_r7_total_diagnostic_builder_failure_never_blocks_cleanup_or_replaces_error(monkeypatch):
    """R7: Even if _snapshot_exception() or _build_close_failure_record() itself raises completely,
    _close_process() must preserve the original OSError(EIO), clear _closing, detach _PROCESS_CLOSE_GUARDS,
    record a non-None fallback failure state, prevent false success on replay, and allow process GC."""
    import errno
    import gc
    import threading
    import weakref

    for target_attr in ("_snapshot_exception", "_build_close_failure_record"):
        orig_err = OSError(errno.EIO, f"original close error under {target_attr} crash")

        class _StubProc:
            pid = 970201
            _closed = False

            def close(self):
                raise orig_err

        proc = _StubProc()
        proc_id = id(proc)
        proc_wref = weakref.ref(proc)
        guard = worker._register_process_close_guard(proc)
        slots = threading.BoundedSemaphore(1)
        assert slots.acquire(blocking=False)

        with monkeypatch.context() as mp:
            mp.setattr(
                worker,
                target_attr,
                lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError(f"injected {target_attr} crash")),
            )
            with pytest.raises(OSError) as caught:
                worker.release_worker(proc, None, None, slots)

        assert caught.value is orig_err
        assert slots._value == 1
        assert guard._closing is False
        assert guard._closed is False
        assert guard._process is None
        assert guard.close_failure is not None
        assert proc_id not in worker._PROCESS_CLOSE_GUARDS
        assert worker._get_process_close_guard(proc) is guard

        with pytest.raises((OSError, RuntimeError)):
            guard.request_close()

        del guard, proc, caught, orig_err
        gc.collect()
        assert proc_wref() is None
        assert proc_id not in worker._FAILED_PROCESS_CLOSE_GUARDS


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Linux deferred watchdog unformattable close test")
def test_r7_deferred_watchdog_unformattable_close_error_preserves_original_error_and_cleanup(monkeypatch):
    """R7: On the deferred watchdog outer-except path (gated deterministically via step1_done.is_set()
    so it is immune to Step 1 zero-RSS retries), an unformattable primary OSError(EIO) must still deliver
    the exact original OSError(EIO) to threading.excepthook, keep telemetry_failed=False, close FD #2
    before teardown, clear _closing & _PROCESS_CLOSE_GUARDS, reject replay, and allow process GC."""
    import errno
    import gc
    import multiprocessing
    import multiprocessing.util as mp_util
    import os
    import threading
    import time
    import weakref

    class _UnformattableEIO(OSError):
        def __init__(self):
            super().__init__(errno.EIO, "deferred unformattable EIO")

        def __str__(self):
            raise ValueError("deferred __str__ boom")

        def __repr__(self):
            raise TypeError("deferred __repr__ boom")

    orig_process = worker.spawn_context.Process
    orig_os_close = os.close
    orig_start_watchdog = worker._start_posix_rss_watchdog

    proc = orig_process(target=time.sleep, args=(10.0,), daemon=True)
    proc_id = id(proc)
    proc_wref = weakref.ref(proc)
    worker._register_process_close_guard(proc)
    proc.start()
    captured_fds = list(proc._popen.finalizer._args)
    assert len(captured_fds) >= 2

    main_thread = threading.current_thread()
    step1_done = threading.Event()
    is_alive_entered = threading.Event()
    release_is_alive = threading.Event()
    paused_once = False
    thread_errors = []
    injected_err = _UnformattableEIO()
    injected = False
    orig_is_alive = proc.is_alive

    def _guarded_is_alive():
        nonlocal paused_once
        if threading.current_thread() is not main_thread and step1_done.is_set() and not paused_once:
            paused_once = True
            is_alive_entered.set()
            assert release_is_alive.wait(timeout=5.0), "Timed out releasing paused is_alive()"
        return orig_is_alive()

    def _faulting_close(fd):
        nonlocal injected
        if fd == captured_fds[0] and not injected:
            injected = True
            orig_os_close(fd)
            raise injected_err
        return orig_os_close(fd)

    proc.is_alive = _guarded_is_alive

    stop_event = threading.Event()
    oom_killed = threading.Event()
    telemetry_failed = threading.Event()
    abort_event = threading.Event()
    orig_excepthook = threading.excepthook

    def _capture_excepthook(args):
        thread_errors.append(args.exc_value)

    threading.excepthook = _capture_excepthook
    watch_thread = None
    try:
        with monkeypatch.context() as mp:
            mp.setattr(worker, "RSS_POLL_INTERVAL_SECONDS", 0.005)
            mp.setattr(mp_util.os, "close", _faulting_close)

            watch_thread = orig_start_watchdog(
                proc,
                256 * 1024 * 1024,
                stop_event,
                oom_killed,
                telemetry_failed,
                abort_event=abort_event,
            )
            assert watch_thread is not None
            step1_done.set()

            assert is_alive_entered.wait(timeout=5.0), "Watchdog did not enter Step 2 _safe_process_is_alive()"

            proc.kill()
            proc.join(timeout=5.0)
            assert proc.exitcode is not None
            guard = worker._get_process_close_guard(proc)
            assert guard is not None
            guard.request_close()
            assert proc._closed is False

            release_is_alive.set()
            watch_thread.join(timeout=5.0)
            assert not watch_thread.is_alive()

        assert injected is True
        assert telemetry_failed.is_set() is False
        assert len(thread_errors) == 1
        assert thread_errors[0] is injected_err
        assert guard._closing is False
        assert guard._closed is False
        assert guard._process is None
        assert proc_id not in worker._PROCESS_CLOSE_GUARDS
        for fd in captured_fds:
            with pytest.raises(OSError) as st_exc:
                os.fstat(fd)
            assert st_exc.value.errno == errno.EBADF
        with pytest.raises((OSError, RuntimeError)):
            guard.request_close()
    finally:
        release_is_alive.set()
        stop_event.set()
        abort_event.set()
        try:
            proc.kill()
        except Exception:
            pass
        if watch_thread is not None:
            watch_thread.join(timeout=2.0)
        threading.excepthook = orig_excepthook
        try:
            proc.join(timeout=2.0)
        except Exception:
            pass

    del proc, guard, watch_thread, thread_errors, injected_err, orig_is_alive, _guarded_is_alive
    gc.collect()
    assert proc_wref() is None
    assert proc_id not in worker._FAILED_PROCESS_CLOSE_GUARDS
    assert multiprocessing.active_children() == []


def test_r8_memory_error_in_diagnostics_preserves_eio_and_blocks_second_close(monkeypatch):
    """When diagnostic recording raises MemoryError, the first release_worker() must re-raise
    the exact original OSError(EIO) instance,
    a second release_worker() must NOT call process.close() again and must replay the failure (never
    return success), and slot accounting must stay exact across every release_worker() call."""
    import collections
    import errno
    import gc
    import threading
    import weakref

    class _OOMDiagnostics(collections.deque):
        def append(self, record):
            raise MemoryError("injected diagnostic append OOM")

    def _oom_weakref_ref(*_args, **_kwargs):
        raise MemoryError("injected weakref.ref OOM")

    # Subcase A: Weakref creation and diagnostic append are unavailable.
    orig_err_a = OSError(errno.EIO, "r8 first close EIO under dual OOM")

    class _CloseOnceFailProcA:
        def __init__(self):
            self.pid = 980101
            self._closed = False
            self.close_calls = 0

        def close(self):
            self.close_calls += 1
            if self.close_calls == 1:
                raise orig_err_a
            self._closed = True

    proc_a = _CloseOnceFailProcA()
    proc_a_id = id(proc_a)
    worker._register_process_close_guard(proc_a)
    slots_a = threading.BoundedSemaphore(1)

    with monkeypatch.context() as mp:
        mp.setattr(weakref, "ref", _oom_weakref_ref)
        mp.setattr(worker, "_FAILED_PROCESS_CLOSES", _OOMDiagnostics())

        assert slots_a.acquire(blocking=False)
        with pytest.raises(OSError) as first_exc_a:
            worker.release_worker(proc_a, None, None, slots_a)
        assert first_exc_a.value is orig_err_a
        assert proc_a.close_calls == 1
        assert proc_a._closed is False
        assert slots_a._value == 1
        with pytest.raises(ValueError):
            slots_a.release()
        assert proc_a_id not in worker._PROCESS_CLOSE_GUARDS

        # Second release_worker() while OOM fault is still active must NOT call close() again or succeed.
        assert slots_a.acquire(blocking=False)
        with pytest.raises(OSError) as second_exc_a:
            worker.release_worker(proc_a, None, None, slots_a)
        assert second_exc_a.value.errno == errno.EIO
        assert second_exc_a.value is not orig_err_a
        assert proc_a.close_calls == 1
        assert proc_a._closed is False
        assert slots_a._value == 1

    # Third release_worker() after OOM clears still replays failure without re-closing.
    assert slots_a.acquire(blocking=False)
    with pytest.raises(OSError) as third_exc_a:
        worker.release_worker(proc_a, None, None, slots_a)
    assert third_exc_a.value.errno == errno.EIO
    assert proc_a.close_calls == 1
    assert proc_a._closed is False
    assert slots_a._value == 1

    # Subcase B: Snapshot timestamp capture and diagnostic append both fail.
    orig_err_b = OSError(errno.EIO, "r8 first close EIO under dual diagnostic OOM")

    def _oom_clock():
        raise MemoryError("injected diagnostic timestamp OOM")

    class _CloseOnceFailProcB:
        def __init__(self):
            self.pid = 980102
            self._closed = False
            self.close_calls = 0

        def close(self):
            self.close_calls += 1
            if self.close_calls == 1:
                raise orig_err_b
            self._closed = True

    proc_b = _CloseOnceFailProcB()
    proc_b_id = id(proc_b)
    worker._register_process_close_guard(proc_b)
    slots_b = threading.BoundedSemaphore(1)

    with monkeypatch.context() as mp:
        mp.setattr(worker.time, "monotonic", _oom_clock)
        mp.setattr(worker, "_FAILED_PROCESS_CLOSES", _OOMDiagnostics())

        assert slots_b.acquire(blocking=False)
        with pytest.raises(OSError) as first_exc_b:
            worker.release_worker(proc_b, None, None, slots_b)
        assert first_exc_b.value is orig_err_b
        assert proc_b.close_calls == 1
        assert proc_b._closed is False
        assert slots_b._value == 1
        assert proc_b_id not in worker._PROCESS_CLOSE_GUARDS

        assert slots_b.acquire(blocking=False)
        with pytest.raises(OSError) as second_exc_b:
            worker.release_worker(proc_b, None, None, slots_b)
        assert second_exc_b.value.errno == errno.EIO
        assert proc_b.close_calls == 1
        assert proc_b._closed is False
        assert slots_b._value == 1

    # Subcase C: A slot-only process without weakrefs keeps replay when diagnostic append fails.
    orig_err_c = OSError(errno.EIO, "r8 slots stub close EIO under diagnostic OOM")

    class _SlotsCloseOnceFailProc:
        __slots__ = ("pid", "_closed", "close_calls", "_contractdiff_close_guard")

        def __init__(self):
            self.pid = 980103
            self._closed = False
            self.close_calls = 0

        def close(self):
            self.close_calls += 1
            if self.close_calls == 1:
                raise orig_err_c
            self._closed = True

    proc_c = _SlotsCloseOnceFailProc()
    proc_c_id = id(proc_c)
    worker._register_process_close_guard(proc_c)
    slots_c = threading.BoundedSemaphore(1)

    with monkeypatch.context() as mp:
        mp.setattr(worker, "_FAILED_PROCESS_CLOSES", _OOMDiagnostics())

        assert slots_c.acquire(blocking=False)
        with pytest.raises(OSError) as first_exc_c:
            worker.release_worker(proc_c, None, None, slots_c)
        assert first_exc_c.value is orig_err_c
        assert proc_c.close_calls == 1
        assert proc_c._closed is False
        assert slots_c._value == 1
        assert proc_c_id not in worker._PROCESS_CLOSE_GUARDS

        assert slots_c.acquire(blocking=False)
        with pytest.raises(OSError) as second_exc_c:
            worker.release_worker(proc_c, None, None, slots_c)
        assert second_exc_c.value.errno == errno.EIO
        assert proc_c.close_calls == 1
        assert proc_c._closed is False
        assert slots_c._value == 1

    del (
        proc_a,
        proc_b,
        proc_c,
        first_exc_a,
        second_exc_a,
        third_exc_a,
        first_exc_b,
        second_exc_b,
        first_exc_c,
        second_exc_c,
        orig_err_a,
        orig_err_b,
        orig_err_c,
    )
    gc.collect()


def test_r8_memory_error_on_weakref_creation_never_strongly_retains_weakref_capable_process(monkeypatch):
    """Replay survives unavailable weakref allocation, and the process is collectable."""
    import errno
    import gc
    import threading
    import weakref

    real_weakref_ref = weakref.ref
    weakref_attempts = 0

    def _oom_only_weakref(*_args, **_kwargs):
        nonlocal weakref_attempts
        weakref_attempts += 1
        raise MemoryError("injected weakref-only allocation failure")

    orig_err = OSError(errno.EIO, "r8 close EIO with weakref-only MemoryError")

    class _WeakCapableProc:
        def __init__(self, pid):
            self.pid = pid
            self._closed = False
            self.close_calls = 0

        def close(self):
            self.close_calls += 1
            if self.close_calls == 1:
                raise orig_err
            self._closed = True

    proc = _WeakCapableProc(980201)
    proc_id = id(proc)
    proc_wref = real_weakref_ref(proc)
    worker._register_process_close_guard(proc)
    slots = threading.BoundedSemaphore(1)

    with monkeypatch.context() as mp:
        mp.setattr(weakref, "ref", _oom_only_weakref)

        assert slots.acquire(blocking=False)
        with pytest.raises(OSError) as first_exc:
            worker.release_worker(proc, None, None, slots)

    assert weakref_attempts == 0
    assert first_exc.value is orig_err
    assert slots._value == 1
    assert proc.close_calls == 1
    assert proc._closed is False
    assert proc_id not in worker._PROCESS_CLOSE_GUARDS

    # Terminal failed state remains discoverable through release_worker() while caller holds proc.
    assert slots.acquire(blocking=False)
    with pytest.raises(OSError) as second_exc:
        worker.release_worker(proc, None, None, slots)
    assert second_exc.value.errno == errno.EIO
    assert second_exc.value is not orig_err
    assert proc.close_calls == 1
    assert proc._closed is False
    assert slots._value == 1

    # Dropping external refs + gc.collect() proves no strong reference to proc was retained anywhere.
    del proc, first_exc, second_exc, orig_err
    gc.collect()
    assert proc_wref() is None, "Weakref-capable process was strongly retained after weakref MemoryError"

    # Retain over 64 non-weakref processes and verify each keeps its own failure.
    class _NonWeakSlotsProc:
        __slots__ = ("pid", "_closed", "close_calls", "_contractdiff_close_guard")

        def __init__(self, pid):
            self.pid = pid
            self._closed = False
            self.close_calls = 0

        def close(self):
            self.close_calls += 1
            raise OSError(errno.EIO, f"non-weak slots close fail {self.pid}")

    processes = [_NonWeakSlotsProc(980300 + idx) for idx in range(70)]
    for sproc in processes:
        worker._register_process_close_guard(sproc)
        with pytest.raises(OSError) as first:
            _release_and_check_slot(sproc)
        assert first.value.errno == errno.EIO
    for sproc in processes:
        with pytest.raises(OSError) as replay:
            _release_and_check_slot(sproc)
        assert replay.value.errno == errno.EIO
        assert sproc.close_calls == 1


def test_r8_keyboard_interrupt_during_diagnostic_append_preserves_context_and_terminal_state(monkeypatch):
    """An interrupted diagnostic append keeps the original close error as context and allows replay and GC."""
    import collections
    import errno
    import gc
    import threading
    import weakref

    real_weakref_ref = weakref.ref
    orig_err = OSError(errno.EIO, "r8 primary close EIO before KeyboardInterrupt")
    injected_kb = KeyboardInterrupt("injected interrupt during diagnostic append")

    class _InterruptableProc:
        def __init__(self):
            self.pid = 980401
            self._closed = False
            self.close_calls = 0

        def close(self):
            self.close_calls += 1
            if self.close_calls == 1:
                raise orig_err
            self._closed = True

    class _InterruptedDiagnostics(collections.deque):
        def append(self, record):
            raise injected_kb

    proc = _InterruptableProc()
    proc_id = id(proc)
    proc_wref = real_weakref_ref(proc)
    worker._register_process_close_guard(proc)
    slots = threading.BoundedSemaphore(1)

    with monkeypatch.context() as mp:
        mp.setattr(worker, "_FAILED_PROCESS_CLOSES", _InterruptedDiagnostics())

        assert slots.acquire(blocking=False)
        with pytest.raises(KeyboardInterrupt) as kb_exc:
            worker.release_worker(proc, None, None, slots)

    assert kb_exc.value is injected_kb
    assert kb_exc.value.__context__ is orig_err
    assert slots._value == 1
    with pytest.raises(ValueError):
        slots.release()
    assert proc.close_calls == 1
    assert proc._closed is False
    assert proc_id not in worker._PROCESS_CLOSE_GUARDS

    # Second release_worker() finds the terminal failed state, does NOT call close() again, and replays EIO.
    assert slots.acquire(blocking=False)
    with pytest.raises(OSError) as second_exc:
        worker.release_worker(proc, None, None, slots)
    assert second_exc.value.errno == errno.EIO
    assert proc.close_calls == 1
    assert proc._closed is False
    assert slots._value == 1

    del proc, kb_exc, second_exc, injected_kb, orig_err
    gc.collect()
    assert proc_wref() is None, "Process remained strongly pinned after interrupted diagnostic append"


def test_r8_terminal_guard_collection_and_non_weakref_interrupt_context(monkeypatch):
    """Terminal guards are collected and a nested diagnostic interrupt preserves close error context."""
    import collections
    import errno
    import gc
    import threading
    import weakref

    real_weakref_ref = weakref.ref

    def _oom_weakref(*_args, **_kwargs):
        raise MemoryError("injected repeated weakref OOM")

    class _WeakStub:
        def __init__(self, pid):
            self.pid = pid
            self._closed = False
            self.close_calls = 0

        def close(self):
            self.close_calls += 1
            if self.close_calls == 1:
                raise OSError(errno.EIO, f"weak stub EIO {self.pid}")
            self._closed = True

    process_refs = []
    guard_refs = []
    with monkeypatch.context() as mp:
        mp.setattr(weakref, "ref", _oom_weakref)
        for idx in range(80):
            p = _WeakStub(980500 + idx)
            process_refs.append(real_weakref_ref(p))
            guard_refs.append(real_weakref_ref(worker._register_process_close_guard(p)))
            with pytest.raises(OSError) as err_info:
                _release_and_check_slot(p)
            assert err_info.value.errno == errno.EIO
            del p, err_info
    gc.collect()
    assert all(ref() is None for ref in process_refs)
    assert all(ref() is None for ref in guard_refs)
    assert len(worker._FAILED_PROCESS_CLOSES) <= worker._MAX_FAILED_PROCESS_CLOSE_RECORDS

    # Inject a nested interrupt after the non-weakref process's replay record is available.
    orig_slots_err = OSError(errno.EIO, "r8 non-weakref close EIO before diagnostic KeyboardInterrupt")
    injected_kb = KeyboardInterrupt("injected nested diagnostic KeyboardInterrupt")

    class _NestedInterruptDiagnostics(collections.deque):
        def append(self, record):
            try:
                raise TypeError("diagnostic dependency failed")
            except TypeError:
                raise injected_kb

    class _SlotsOnceFailProc:
        __slots__ = ("pid", "_closed", "close_calls", "_contractdiff_close_guard")

        def __init__(self):
            self.pid = 980699
            self._closed = False
            self.close_calls = 0

        def close(self):
            self.close_calls += 1
            if self.close_calls == 1:
                raise orig_slots_err
            self._closed = True

    sproc = _SlotsOnceFailProc()
    worker._register_process_close_guard(sproc)
    sslots = threading.BoundedSemaphore(1)
    with monkeypatch.context() as mp:
        mp.setattr(worker, "_FAILED_PROCESS_CLOSES", _NestedInterruptDiagnostics())
        assert sslots.acquire(blocking=False)
        with pytest.raises(KeyboardInterrupt) as kb_info:
            worker.release_worker(sproc, None, None, sslots)

    assert kb_info.value is injected_kb
    assert kb_info.value.__context__ is orig_slots_err
    assert sslots._value == 1
    assert sproc.close_calls == 1
    assert sproc._closed is False

    assert sslots.acquire(blocking=False)
    with pytest.raises(OSError) as replay_info:
        worker.release_worker(sproc, None, None, sslots)
    assert replay_info.value.errno == errno.EIO
    assert sproc.close_calls == 1
    assert sproc._closed is False
    assert sslots._value == 1


class _R9CloseOnce:
    def __init__(self, pid, error=None):
        self.pid = pid
        self.close_calls = 0
        self._closed = False
        self.error = error

    def close(self):
        self.close_calls += 1
        if self.close_calls == 1 and self.error is not None:
            raise self.error
        self._closed = True


def _release_and_check_slot(process):
    import threading

    slots = threading.BoundedSemaphore(1)
    assert slots.acquire(blocking=False)
    try:
        worker.release_worker(process, None, None, slots)
    finally:
        assert slots._value == 1


@pytest.fixture
def r9_recording_faults(monkeypatch):
    import collections
    import weakref

    real_ref = weakref.ref
    excluded = set()

    def fail_ref(obj, *args, **kwargs):
        if isinstance(obj, _R9CloseOnce) and obj.pid not in excluded:
            raise MemoryError("close recording could not allocate a weakref")
        return real_ref(obj, *args, **kwargs)

    monkeypatch.setattr(weakref, "ref", fail_ref)
    monkeypatch.setattr(worker, "_TERMINAL_CLOSE_GUARD_SLOTS", collections.OrderedDict(), raising=False)
    return real_ref, excluded


def _r9_failed_process(pid):
    import errno

    process = _R9CloseOnce(pid, OSError(errno.EIO, f"close failure for {pid}"))
    worker._register_process_close_guard(process)
    return process


def _r9_first_failure(process):
    with pytest.raises(OSError) as first:
        _release_and_check_slot(process)
    assert first.value is process.error


def _r9_replay(process):
    import errno

    with pytest.raises(OSError) as replay:
        _release_and_check_slot(process)
    assert replay.value.errno == errno.EIO
    assert replay.value is not process.error
    assert replay.value.strerror == process.error.strerror
    assert process.close_calls == 1


def test_r9_65_live_failures_all_remain_replayable(r9_recording_faults):
    processes = [_r9_failed_process(pid) for pid in range(65)]
    for process in processes:
        _r9_first_failure(process)
    for process in processes:
        _r9_replay(process)


def test_r9_concurrent_publication_during_paused_snapshot(monkeypatch, r9_recording_faults):
    import threading

    _, allow_ref = r9_recording_faults
    paused = _r9_failed_process(100)
    processes = [_r9_failed_process(pid) for pid in range(63)]
    for process in processes:
        _r9_first_failure(process)
    concurrent = _r9_failed_process(101)
    allow_ref.add(concurrent.pid)
    entered = threading.Event()
    resume = threading.Event()
    errors = []
    build = worker._build_close_failure_record

    def pause_snapshot(err, pid, fd_stats):
        if pid == paused.pid:
            entered.set()
            if not resume.wait(timeout=5):
                errors.append("snapshot timed out")
        return build(err, pid, fd_stats)

    def release_paused():
        try:
            _release_and_check_slot(paused)
        except BaseException as err:
            errors.append(err)

    monkeypatch.setattr(worker, "_build_close_failure_record", pause_snapshot)
    thread = threading.Thread(target=release_paused)
    thread.start()
    try:
        assert entered.wait(timeout=5)
        _r9_first_failure(concurrent)
        with pytest.raises(RuntimeError, match="diagnostic snapshot unavailable"):
            _release_and_check_slot(paused)
        assert paused.close_calls == 1
    finally:
        resume.set()
        thread.join(timeout=5)
    assert not thread.is_alive()
    assert errors == [paused.error]
    _r9_replay(paused)


def test_r9_reused_identity_does_not_replay_on_unregistered_replacement(monkeypatch, r9_recording_faults):
    import gc

    real_ref, _ = r9_recording_faults
    # Force the same registry key deterministically, independent of the allocator's address reuse.
    monkeypatch.setattr(worker, "id", lambda obj: 1 if isinstance(obj, _R9CloseOnce) else id(obj), raising=False)
    failed = _r9_failed_process(200)
    failed_ref = real_ref(failed)
    _r9_first_failure(failed)
    del failed
    gc.collect()
    assert failed_ref() is None

    replacement = _R9CloseOnce(200)
    _release_and_check_slot(replacement)
    assert replacement.close_calls == 1
    assert replacement._closed


def test_r9_registry_lock_interrupt_cannot_pin_failed_process(monkeypatch, r9_recording_faults):
    import errno
    import gc

    real_ref, _ = r9_recording_faults
    captures = []
    interrupt_on_acquire = False

    class _InterruptOnAcquire:
        def __enter__(self):
            if interrupt_on_acquire:
                raise KeyboardInterrupt("interrupted while acquiring registry lock")

        def __exit__(self, *_args):
            pass

    class _InterruptingClose(_R9CloseOnce):
        def close(self):
            nonlocal interrupt_on_acquire
            interrupt_on_acquire = True
            super().close()

    monkeypatch.setattr(worker, "_PROCESS_CLOSE_GUARDS_LOCK", _InterruptOnAcquire())
    monkeypatch.setattr(worker, "_PROCESS_CLOSE_GUARDS", {})

    process = _InterruptingClose(201, OSError(errno.EIO, "primary close error"))
    worker._register_process_close_guard(process)
    process_ref = real_ref(process)
    try:
        _release_and_check_slot(process)
    except BaseException as err:
        captures.append(err is process.error)
    interrupt_on_acquire = False
    _r9_replay(process)
    del process
    gc.collect()
    assert process_ref() is None
    assert captures == [True]


def test_r9_allocation_pressure_does_not_keep_terminal_guards_globally(
    monkeypatch, r9_recording_faults,
):
    import collections
    import gc

    real_ref, _ = r9_recording_faults
    refs = []

    class _OutOfMemoryDuringPruning(collections.OrderedDict):
        def values(self):
            if fail_pruning:
                raise MemoryError("cannot allocate the terminal slot view")
            return super().values()

    class _OutOfMemoryDuringDiagnostics(collections.deque):
        def append(self, record):
            raise MemoryError("cannot grow the diagnostic log")

    fail_pruning = False
    monkeypatch.setattr(worker, "_TERMINAL_CLOSE_GUARD_SLOTS", _OutOfMemoryDuringPruning(), raising=False)
    monkeypatch.setattr(worker, "_FAILED_PROCESS_CLOSES", _OutOfMemoryDuringDiagnostics())
    for pid in range(65):
        process = _r9_failed_process(pid)
        refs.append((real_ref(process), real_ref(worker._get_process_close_guard(process))))
        fail_pruning = True
        try:
            _r9_first_failure(process)
            _r9_replay(process)
        finally:
            fail_pruning = False
        del process
    gc.collect()
    assert all(ref() is None for process_and_guard in refs for ref in process_and_guard)


@pytest.mark.parametrize("supports_weakref", [False, True])
def test_r9_process_without_guard_storage_fails_closed(supports_weakref):
    class _NoGuardStorage:
        __slots__ = ("close_calls",)
        pid = 202

        def __init__(self):
            self.close_calls = 0

        def close(self):
            self.close_calls += 1

    class _WeakrefOnly(_NoGuardStorage):
        __slots__ = ("__weakref__",)

    process = _WeakrefOnly() if supports_weakref else _NoGuardStorage()
    worker._register_process_close_guard(process)
    for _ in range(2):
        with pytest.raises(TypeError, match="cannot store close state"):
            _release_and_check_slot(process)
    assert process.close_calls == 0


def test_preflight_refuses_long_empty_graphics_state_run():
    from app.core.worker import PDFResourceLimitError
    from app.extractors.pdf_extractor import extract_pdf

    text = b"BT /F1 12 Tf 72 720 Td (Equipment delivery) Tj ET\n"

    def extract(content):
        data = _single_page_pdf(_make_stream_obj(content))
        return extract_pdf(BytesIO(data), max_pages=100, max_text_chars=500_000)

    with pytest.raises(PDFResourceLimitError, match="q/Q"):
        extract(b"q Q\n" * 4_900 + text)

    # Real graphics work and q/Q syntax inside text do not count as empty pairs.
    assert "Equipment delivery" in extract(b"q 0 0 m 1 1 l S Q\n" * 4_900 + text)[0]["text"]
    literal = text.replace(b"Equipment delivery", b"q Q " * 4_900)
    assert "q Q" in extract(literal)[0]["text"]


@pytest.mark.parametrize("pages,pairs,subject", [
    (1, 4_097, "Trang PDF"),
    (5, 4_096, "Tệp PDF"),
])
def test_nonproductive_operator_budget_boundary(pages, pairs, subject):
    # Use the same stream on every page to ensure decoded-stream caching does
    # not bypass the document's charge for reinterpreting it.
    def extract(page_count, pair_count):
        kids = b" ".join(b"%d 0 R" % i for i in range(4, 4 + page_count))
        pdf = _assemble_pdf([
            b"<< /Type /Catalog /Pages 2 0 R >>",
            b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, page_count),
            _make_stream_obj(b"q Q\n" * pair_count),
            *[b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 3 0 R >>"] * page_count,
        ])
        return pdf_extractor.extract_pdf(BytesIO(pdf), 100, 500_000)

    if pages == 1:
        assert len(extract(1, pairs - 1)) == 1
    else:
        assert len(extract(pages - 1, pairs)) == pages - 1
    with pytest.raises(PDFResourceLimitError, match=rf"^{subject} vượt quá giới hạn .* toán tử"):
        extract(pages, pairs)


@pytest.mark.parametrize("padding", [
    b"q Q n\n",
    b"q q Q Q\n",
    b"q Q 1 w\n",
    b"q 1 0 0 1 0 0 cm Q\n",
    b"q 0 0 1 1 re n Q\n",
    b"q S Q\n",
    b"q () Tj Q\n",
    b"q .5 .5 m S Q\n",
])
def test_nonproductive_operator_budget_rejects_interleaved_padding(padding):
    content = b"BT /F1 12 Tf 72 720 Td\n" + padding * 4_900 + b"(Equipment delivery) Tj ET\n"
    pdf = _single_page_pdf(_make_stream_obj(zlib.compress(content), "/Filter /FlateDecode"))
    with pytest.raises(PDFResourceLimitError, match="toán tử không tạo nội dung"):
        pdf_extractor.extract_pdf_lines(BytesIO(pdf), 100, 500_000)


@pytest.mark.parametrize("side", ["old", "new"])
def test_nonproductive_operator_budget_attributes_structured_pdf_side(side):
    from fastapi import HTTPException

    from app.services.structured_comparison_service import compare_structured_document

    text = b"BT /F1 12 Tf 72 720 Td (Equipment delivery) Tj ET\n"
    clean = _single_page_pdf(_make_stream_obj(text))
    padded = _single_page_pdf(_make_stream_obj(b"q Q n\n" * 4_900 + text))
    with pytest.raises(HTTPException) as refusal:
        compare_structured_document(
            "old.pdf", BytesIO(padded if side == "old" else clean),
            "new.pdf", BytesIO(padded if side == "new" else clean),
        )
    assert refusal.value.status_code == 422
    assert refusal.value.detail["error_code"] == "PDF_RESOURCE_LIMIT_EXCEEDED"
    assert refusal.value.detail["side"] == side
    assert refusal.value.detail["detail"].startswith(f"{side}.pdf: Trang PDF vượt quá giới hạn")


def _build_font_switched_vietnamese_contract_pdf() -> bytes:
    """100 pages with 1,420 text and table drawing operators on each page."""
    clause = "Bên A chịu trách nhiệm bàn giao thiết bị theo Phụ lục số"
    labels = ("Mã hàng", "Tên thiết", "Số lượng", "Đơn giá")
    accents = sorted({ch for ch in clause + "".join(labels) if not ch.isascii()})
    accent_codes = {ch: code for code, ch in enumerate(accents, start=0x80)}
    mappings = "\n".join(f"<{code:02X}> <{ord(ch):04X}>" for ch, code in accent_codes.items())
    cmap = (
        "/CIDInit /ProcSet findresource begin\n12 dict begin begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /ContractSubset def /CMapType 2 def\n"
        "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        "1 beginbfrange\n<20> <7E> <0020>\nendbfrange\n"
        f"{len(accents)} beginbfchar\n{mappings}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end\n"
    ).encode("ascii")
    font = b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # Pages dictionary, filled after assigning object numbers.
        font + b" >>",
        font + b" /ToUnicode 5 0 R >>",
        _make_stream_obj(cmap),
    ]

    def text_line(text: str, x: int, y: int) -> str:
        # Like subset switching in Cairo output, each word selects a font and
        # is shown with a TJ array. The two fonts share the same glyph widths.
        operators = [f"BT 1 0 0 1 {x} {y} Tm"]
        for word in text.split():
            font_name = "Latin" if word.isascii() else "Vietnamese"
            encoded = bytes(accent_codes.get(ch, ord(ch)) for ch in word + " ").hex()
            operators.append(f"/{font_name} 8 Tf [<{encoded}>] TJ")
        operators.append("ET")
        return "\n".join(operators)

    page_ids = []
    for page in range(1, 101):
        # 40 lines of 14 words (31 operators each) plus 20 bordered
        # cells of two words (9 operators each).
        operators = [
            text_line(f"{clause} {page:03d}-{line + 1:02d}.", 36, 750 - 12 * line)
            for line in range(40)
        ]
        for row in range(5):
            for column, label in enumerate(labels):
                x, y = 36 + column * 135, 230 - row * 18
                operators.append(f"{x} {y} 135 18 re S")
                operators.append(text_line(label, x + 5, y + 5))

        content_id = len(objects) + 1
        content = "\n".join(operators).encode("ascii")
        objects.append(_make_stream_obj(zlib.compress(content), "/Filter /FlateDecode"))
        page_ids.append(len(objects) + 1)
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            b"/Resources << /Font << /Latin 3 0 R /Vietnamese 4 0 R >> >> "
            b"/Contents %d 0 R >>" % content_id
        )
    kids = b" ".join(b"%d 0 R" % page_id for page_id in page_ids)
    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (kids, len(page_ids))
    return _assemble_pdf(objects)


@pytest.mark.parametrize("extractor", [pdf_extractor.extract_pdf, pdf_extractor.extract_pdf_lines])
def test_font_switched_vietnamese_contract_extracts_all_100_pages(extractor):
    pdf = _build_font_switched_vietnamese_contract_pdf()
    pages = extractor(BytesIO(pdf), max_pages=100, max_text_chars=500_000)

    assert len(pages) == 100
    assert sum(len(page["text"]) for page in pages) < 350_000
    for number, page in enumerate(pages, start=1):
        assert page["page_number"] == number
        assert f"Bên A chịu trách nhiệm bàn giao thiết bị theo Phụ lục số {number:03d}-01." in page["text"]
        assert f"{number:03d}-40." in page["text"]
        assert "Số lượng" in page["text"]
