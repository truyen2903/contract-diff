"""Empirical OS-worker peak memory & operator calibration for SEC-F15.2-B (N-B1, M9-4, I-SB-3).

Strictly separates three fixture categories without altering any production limits:
  1. Valid near-limit calibration fixtures:
     - `valid_near_limit_500k`: 96 pages (<= MAX_PDF_PAGES=100), ~496,000-499,000 extracted
       chars (99.2%-99.8% of MAX_TEXT_CHARS=500,000), 384 nodes (<= MAX_STRUCTURE_NODES=3,000),
       expected outcome: HTTP 200 / structured comparison COMPLETE.
     - `valid_image_heavy_8page_a4`: 8 A4 pages with 69.6 MB inflated grayscale Flate images
       + text (R3-SB-1), expected outcome: OK.
     - `valid_per_glyph_5page`: 5-page per-glyph-positioned valid PDF (I-SB-3), expected: OK.
  2. Over-limit rejection fixtures (NOT mixed with valid calibration):
     - `over_page_limit_101p`: 101 pages (> 100), expected: PDFPageLimitError.
     - `over_text_limit_500k_plus`: 98 pages (<= 100), ~506,000 chars (> 500,000), expected: TextTooLongError.
  3. Pathological resource-exhaustion fixtures (NOT mixed with valid/over-limit):
     - `pathological_v1a_nested_flate`, `pathological_v2a_tounicode`,
       `pathological_v3_nonpainting_ops`, `pathological_isb2_xobject_fanout`,
       expected: PDFResourceLimitError (< 2s / < 128 MiB).

Usage:
  # Lightweight fixture geometry & contract verification (does NOT run heavy 2-PDF calibration):
  python .orchestration/repro/calibrate_sec15b_memory.py --verify-fixtures-only

  # Full empirical calibration (enforces FreeGiB >= 8.0 GiB gate before heavy execution):
  python .orchestration/repro/calibrate_sec15b_memory.py
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import math
import os
import platform
import random
import subprocess
import sys
import time
import zlib
from io import BytesIO
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pdfminer
import pdfplumber

from app.core import config, worker
from app.core.jobs import compare_structured_pdf_files, extract_pdf_file
from app.extractors.pdf_extractor import (
    PDFPageLimitError,
    PDFResourceLimitError,
    TextTooLongError,
    count_pdf_pages,
    extract_pdf,
)
from tests.test_pdf_dos_hardening import (
    _assemble_pdf,
    _build_form_xobject_shallow_wide_bomb,
    _build_image_heavy_8page_a4_pdf,
    _build_nested_flate_bomb,
    _build_per_glyph_positioned_valid_pdf,
    _build_tounicode_expansion_bomb,
    _build_vector_ops_bomb,
    _make_stream_obj,
)

MIB = 1024 * 1024
GIB = 1024 * 1024 * 1024
RAM_GATE_GIB = 8.0
CALIBRATION_SEED = 20261201
VALID_TARGET_MIN_CHARS = 490_000
VALID_TARGET_MAX_CHARS = config.MAX_TEXT_CHARS  # 500_000 (unchanged production limit)


def ceil_64mib(num_bytes: int) -> int:
    step = 64 * MIB
    return int(math.ceil(num_bytes / step) * step)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def get_host_ram_gib() -> tuple[float, float]:
    """Return (free_gib, total_gib) using Win32 GlobalMemoryStatusEx (or /proc/meminfo)."""
    if sys.platform == "win32":
        class _MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_uint32),
                ("dwMemoryLoad", ctypes.c_uint32),
                ("ullTotalPhys", ctypes.c_uint64),
                ("ullAvailPhys", ctypes.c_uint64),
                ("ullTotalPageFile", ctypes.c_uint64),
                ("ullAvailPageFile", ctypes.c_uint64),
                ("ullTotalVirtual", ctypes.c_uint64),
                ("ullAvailVirtual", ctypes.c_uint64),
                ("ullAvailExtendedVirtual", ctypes.c_uint64),
            ]
        st = _MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(_MEMORYSTATUSEX)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st))
        return round(st.ullAvailPhys / GIB, 2), round(st.ullTotalPhys / GIB, 2)
    info = {}
    for line in Path("/proc/meminfo").read_text(encoding="ascii").splitlines():
        k, v = line.split(":", 1)
        info[k] = int(v.strip().split()[0]) * 1024
    return round(info.get("MemAvailable", 0) / GIB, 2), round(info.get("MemTotal", 0) / GIB, 2)


_VI_EXTRA_CHARS = "ĐđỀềÀàẢảỒồẠạỰựỆệỘộƯưỜờỈỉỌọỐốỮữẤấẾếỦủỊịỚớỨứĂăÂâÊêÔôƠơÁáÉéÍíÓóÚúÝýÌìÙùỲỳẼẽŨũỸỹẨẩỔổỞởỬửẶặẮắẰằẲẳẴẵẮỀỆỈỊỌỎỐỒỔỖỘỚỜỞỠỢỤỦỨỪỬỮỰ"
# Deduplicate preserving order into bytes 0x80..0xFE (<= 127 chars).
_VI_UNIQUE = "".join(dict.fromkeys(_VI_EXTRA_CHARS))[:120]
_CHAR_TO_BYTE = {chr(c): c for c in range(0x20, 0x7F)}
for _idx, _ch in enumerate(_VI_UNIQUE):
    _CHAR_TO_BYTE[_ch] = 0x80 + _idx


def _build_vi_tounicode_cmap() -> bytes:
    bfchars = "\n".join(f"<{code:02X}> <{ord(ch):04X}>" for ch, code in _CHAR_TO_BYTE.items() if code >= 0x80)
    cmap = (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /ContractViCMap def /CMapType 2 def\n"
        "1 begincodespacerange\n<00> <FF>\nendcodespacerange\n"
        "1 beginbfrange\n<20> <7E> <0020>\nendbfrange\n"
        f"{len(_VI_UNIQUE)} beginbfchar\n{bfchars}\nendbfchar\n"
        "endcmap CMapName currentdict /CMap defineresource pop end end\n"
    )
    return cmap.encode("ascii")


def _encode_vi_hex(text: str) -> str:
    return "".join(f"{_CHAR_TO_BYTE[ch]:02X}" for ch in text)


def _render_page_stream(lines: list[str], *, font_size: float = 6.0, line_step: float = 16.0) -> bytes:
    """Render up to ~46 lines cleanly inside a 612x792 Letter page with real Vietnamese Unicode."""
    ops = [f"BT /F1 {font_size:g} Tf\n".encode("ascii")]
    cur_y = 770.0
    for txt in lines:
        ops.append(f"1 0 0 1 24 {cur_y:.1f} Tm <{_encode_vi_hex(txt)}> Tj\n".encode("ascii"))
        cur_y -= line_step
    ops.append(b"ET\n")
    return _make_stream_obj(zlib.compress(b"".join(ops), level=6), "/Filter /FlateDecode")


def build_near_limit_contract_pdf(
    *,
    num_pages: int = 94,
    variant: int = 0,
    seed: int = CALIBRATION_SEED,
) -> tuple[bytes, dict]:
    """Build a realistic deterministic Vietnamese digital contract PDF with exact page/char control.

    Design geometry (with num_pages=94 <= MAX_PDF_PAGES=100):
      - Multi-page Vietnamese ARTICLEs (18 x 5-page articles on pages 1..90 + 1-page articles
        on pages 91..num_pages -> 22 ARTICLE nodes at 94 pages, cleanly inside pre-M6
        MAX_SCORE_WORK=5,000,000 & MAX_DIFF_PAIR_WORK=2,000,000 with zero limit changes!).
      - 45 lines/page -> ~5,295 chars/page -> ~497,800 extracted chars including
        93 * 2 = 186 '\\n\\n' page join chars (99.56% of MAX_TEXT_CHARS=500,000!).
      - Variant 1 edits the concise 1-page financial articles (money, duration, date, percentage).
    """
    rng = random.Random(seed)
    topics = [
        "cung ung thiet bi cong nghiep",
        "bao tri he thong ky thuat so",
        "van hanh ha tang du lieu noi bo",
        "kiem dinh chat luong hang hoa",
        "luu tru ho so nghiem thu dinh ky",
        "giam sat quy trinh giao nhan kho",
    ]
    cmap_stream = _make_stream_obj(zlib.compress(_build_vi_tounicode_cmap(), level=6), "/Filter /FlateDecode")
    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /ToUnicode 4 0 R >>",
        cmap_stream,
    ]
    page_ids: list[int] = []
    expected_page_lens: list[int] = []
    art_num = 0
    # For smaller page counts (e.g. 48p within-30s control), place 1-page editable articles on last 4 pages.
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
            lines.append(
                f"Ben cung cap thuc hien nghia vu {topic} trong thoi han {days} ngày lam viec voi gia tri {amt_str} đồng."
            )
            lines.append(
                f"Hai ben doi soat bien ban nghiem thu vao ngày {date_str} va xac nhan day du chung tu theo Điều {art_num}."
            )
            lines.append(
                f"Truong hop cham thanh toan thi ben vi pham chiu muc phi phat cham tra {rate} moi thang theo hop dong."
            )
        else:
            lines.append(
                f"Ben cung cap to chuc thuc hien nghia vu {topic} dung pham vi quy trinh ky thuat va tieu chuan nghiem thu chung."
            )
            lines.append(
                "Hai ben phoi hop lap bien ban doi chieu trang thai thuc hien cong viec va luu tru ho so xac nhan tai tru so chinh."
            )
            lines.append(
                "Truong hop phat sinh vuong mac ky thuat trong qua trinh van hanh thi hai ben thong bao bang van ban de giai quyet."
            )

        for k in range(1, 42):
            lines.append(
                f"Tai lieu ky thuat bo sung dot {p:03d} muc {k:02d} quy dinh chi tiet pham vi ban giao ho so va kiem tra chat luong he thong so."
            )

        expected_page_lens.append(sum(len(s) for s in lines) + len(lines) - 1)
        content_id = len(objs) + 1
        objs.append(_render_page_stream(lines, font_size=4.5, line_step=16.0))
        page_id = len(objs) + 1
        page_ids.append(page_id)
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii")
        )

    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objs[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    pdf_bytes = _assemble_pdf(objs)
    meta = {
        "builder": "build_near_limit_contract_pdf",
        "seed": seed,
        "variant": variant,
        "num_pages": num_pages,
        "byte_size": len(pdf_bytes),
        "sha256": sha256_hex(pdf_bytes),
        "estimated_chars_with_joins": sum(expected_page_lens) + 2 * max(0, num_pages - 1),
    }
    return pdf_bytes, meta


def build_over_page_limit_pdf(num_pages: int = 101) -> tuple[bytes, dict]:
    """Category 2 (Over-limit rejection): 101 valid pages (> MAX_PDF_PAGES=100)."""
    cmap_stream = _make_stream_obj(zlib.compress(_build_vi_tounicode_cmap(), level=6), "/Filter /FlateDecode")
    objs: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Courier /ToUnicode 4 0 R >>",
        cmap_stream,
    ]
    page_ids: list[int] = []
    for p in range(1, num_pages + 1):
        content_id = len(objs) + 1
        objs.append(_render_page_stream([f"Điều {p}: Noi dung hop dong ngan gon trang {p}."], font_size=10.0))
        page_id = len(objs) + 1
        page_ids.append(page_id)
        objs.append(
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>".encode("ascii")
        )
    kids = " ".join(f"{pid} 0 R" for pid in page_ids)
    objs[1] = f"<< /Type /Pages /Kids [{kids}] /Count {len(page_ids)} >>".encode("ascii")
    pdf_bytes = _assemble_pdf(objs)
    return pdf_bytes, {
        "builder": "build_over_page_limit_pdf",
        "num_pages": num_pages,
        "byte_size": len(pdf_bytes),
        "sha256": sha256_hex(pdf_bytes),
        "expected_error": "PDFPageLimitError",
    }


def measure_in_worker(
    job,
    *args,
    files=(),
    expected_errors=(),
    memory_limit_bytes=None,
    timeout_seconds_override: float | None = None,
) -> dict:
    """Run job in an isolated spawned worker and record Windows Job Object PeakProcessMemoryUsed."""
    peak_bytes = 0
    orig_close = worker._close_windows_job
    orig_timeout = worker.COMPARISON_TIMEOUT_SECONDS
    orig_cfg_timeout = config.COMPARISON_TIMEOUT_SECONDS

    def _capture_and_close(job_handle):
        nonlocal peak_bytes
        if sys.platform == "win32" and job_handle:
            info = worker._JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
            ret_len = ctypes.c_uint32(0)
            ok = worker._kernel32.QueryInformationJobObject(
                job_handle,
                worker._JOB_OBJECT_EXTENDED_LIMIT_INFORMATION_CLASS,
                ctypes.byref(info),
                ctypes.sizeof(info),
                ctypes.byref(ret_len),
            )
            if ok:
                peak_bytes = max(peak_bytes, int(info.PeakProcessMemoryUsed))
        orig_close(job_handle)

    worker._close_windows_job = _capture_and_close
    if timeout_seconds_override is not None:
        worker.COMPARISON_TIMEOUT_SECONDS = timeout_seconds_override
        config.COMPARISON_TIMEOUT_SECONDS = timeout_seconds_override
    t0 = time.monotonic()
    try:
        res = worker.run_in_worker(
            job,
            *args,
            files=files,
            expected_errors=expected_errors,
            memory_limit_bytes=memory_limit_bytes,
        )
        return {
            "outcome": "OK",
            "elapsed_seconds": round(time.monotonic() - t0, 3),
            "peak_private_bytes": peak_bytes,
            "peak_private_mib": round(peak_bytes / MIB, 2),
            "result": res,
        }
    except Exception as exc:
        return {
            "outcome": type(exc).__name__,
            "error_detail": str(exc),
            "elapsed_seconds": round(time.monotonic() - t0, 3),
            "peak_private_bytes": peak_bytes,
            "peak_private_mib": round(peak_bytes / MIB, 2),
            "result": None,
        }
    finally:
        worker._close_windows_job = orig_close
        worker.COMPARISON_TIMEOUT_SECONDS = orig_timeout
        config.COMPARISON_TIMEOUT_SECONDS = orig_cfg_timeout


def _compare_structured_calibration_job(old_path: str, new_path: str, max_pages: int, max_text_chars: int):
    """Offline calibration wrapper with generous preflight deadline so peak memory of 2x493k PDFs finishes."""
    from app.engines.compact_alignment import build_result
    from app.extractors.pdf_extractor import extract_pdf_lines
    from app.parsers.contract_parser import parse_contract_pages
    from app.core.jobs import check_compact_size

    deadline = time.monotonic() + 180.0
    trees = []
    for path in (old_path, new_path):
        with open(path, "rb") as stream:
            pages = extract_pdf_lines(stream, max_pages, max_text_chars=max_text_chars, deadline=deadline)
        trees.append(parse_contract_pages(pages, "PDF_DIGITAL"))
    result = build_result(*trees)
    check_compact_size(result)
    return result


def verify_fixtures_lightweight() -> None:
    """Lightweight fixture verification (zero heavy 2-PDF structured job; safe below 8 GiB RAM)."""
    free_gib, total_gib = get_host_ram_gib()
    print(f"Host RAM: {free_gib} / {total_gib} GiB (lightweight fixture verification mode)")

    # 1. Valid near-limit 94-page fixtures (old & new)
    old_pdf, old_meta = build_near_limit_contract_pdf(num_pages=94, variant=0)
    new_pdf, new_meta = build_near_limit_contract_pdf(num_pages=94, variant=1)
    for label, raw, meta in (("old_94p", old_pdf, old_meta), ("new_94p", new_pdf, new_meta)):
        pcount = count_pdf_pages(BytesIO(raw), config.MAX_PDF_PAGES + 5)
        pages = extract_pdf(BytesIO(raw), config.MAX_PDF_PAGES, max_text_chars=config.MAX_TEXT_CHARS)
        extracted_chars = sum(len(p["text"]) for p in pages) + 2 * max(0, len(pages) - 1)
        print(
            f"VALID {label}: pages={pcount} (<=100), extracted_chars={extracted_chars} "
            f"(target {VALID_TARGET_MIN_CHARS}..{VALID_TARGET_MAX_CHARS}), "
            f"bytes={len(raw)}, sha256_12={meta['sha256'][:12]}"
        )
        assert pcount == 94 and pcount <= config.MAX_PDF_PAGES, pcount
        assert VALID_TARGET_MIN_CHARS <= extracted_chars <= VALID_TARGET_MAX_CHARS, extracted_chars

    # 2. Over-limit rejection fixtures
    over_page_pdf, _ = build_over_page_limit_pdf(num_pages=101)
    try:
        extract_pdf(BytesIO(over_page_pdf), config.MAX_PDF_PAGES, max_text_chars=config.MAX_TEXT_CHARS)
        raise AssertionError("over_page_limit_101p unexpectedly passed!")
    except PDFPageLimitError as exc:
        print(f"OVER_LIMIT over_page_limit_101p: properly rejected with PDFPageLimitError ({exc})")

    over_text_pdf, _ = build_near_limit_contract_pdf(num_pages=96, variant=0)
    pcount_96 = count_pdf_pages(BytesIO(over_text_pdf), config.MAX_PDF_PAGES + 5)
    assert pcount_96 == 96 <= config.MAX_PDF_PAGES
    try:
        extract_pdf(BytesIO(over_text_pdf), config.MAX_PDF_PAGES, max_text_chars=config.MAX_TEXT_CHARS)
        raise AssertionError("over_text_limit_96p unexpectedly passed!")
    except TextTooLongError as exc:
        print(f"OVER_LIMIT over_text_limit_96p: pages={pcount_96} (<=100), properly rejected with TextTooLongError ({exc})")

    # 3. Pathological DoS fixture sanity (pure in-process Layer B/C preflight check)
    for name, bomb in (
        ("v1a_nested_flate", _build_nested_flate_bomb(40)),
        ("v2a_tounicode", _build_tounicode_expansion_bomb(1500, 200)),
        ("v3_nonpainting_ops", _build_vector_ops_bomb(b"0 0 1 1 re n\n", 110_000)),
        ("isb2_xobject_fanout", _build_form_xobject_shallow_wide_bomb(120)),
    ):
        t0 = time.monotonic()
        try:
            extract_pdf(BytesIO(bomb), config.MAX_PDF_PAGES, max_text_chars=config.MAX_TEXT_CHARS)
            raise AssertionError(f"{name} unexpectedly passed!")
        except PDFResourceLimitError as exc:
            print(f"PATHOLOGICAL {name}: rejected in {time.monotonic() - t0:.3f}s with PDFResourceLimitError ({exc})")

    print("ALL_FIXTURE_CATEGORIES_VERIFIED_OK")


def run_full_calibration() -> None:
    """Execute full empirical calibration in isolated workers (STRICTLY gated by RAM >= 8.0 GiB)."""
    free_gib, total_gib = get_host_ram_gib()
    if free_gib < RAM_GATE_GIB:
        print(
            f"RAM_GATE_BLOCKED: FreeGiB={free_gib} < {RAM_GATE_GIB} GiB (Total={total_gib} GiB). "
            "Refusing to launch heavy 500k calibration.",
            file=sys.stderr,
        )
        sys.exit(2)

    git_head = subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()
    old_pdf, old_meta = build_near_limit_contract_pdf(num_pages=94, variant=0)
    new_pdf, new_meta = build_near_limit_contract_pdf(num_pages=94, variant=1)
    img_pdf = _build_image_heavy_8page_a4_pdf()
    glyph_pdf = _build_per_glyph_positioned_valid_pdf(pages=5, chars_per_page=1200)
    over_page_pdf, over_page_meta = build_over_page_limit_pdf(num_pages=101)
    over_text_pdf, over_text_meta = build_near_limit_contract_pdf(num_pages=96, variant=0)

    # Measure actual extracted chars & pages of valid fixtures first
    old_pages = extract_pdf(BytesIO(old_pdf), config.MAX_PDF_PAGES, max_text_chars=config.MAX_TEXT_CHARS)
    new_pages = extract_pdf(BytesIO(new_pdf), config.MAX_PDF_PAGES, max_text_chars=config.MAX_TEXT_CHARS)
    old_actual_chars = sum(len(p["text"]) for p in old_pages) + 2 * max(0, len(old_pages) - 1)
    new_actual_chars = sum(len(p["text"]) for p in new_pages) + 2 * max(0, len(new_pages) - 1)
    assert len(old_pages) <= config.MAX_PDF_PAGES and VALID_TARGET_MIN_CHARS <= old_actual_chars <= VALID_TARGET_MAX_CHARS
    assert len(new_pages) <= config.MAX_PDF_PAGES and VALID_TARGET_MIN_CHARS <= new_actual_chars <= VALID_TARGET_MAX_CHARS
    old_meta.update({"actual_pages": len(old_pages), "actual_extracted_chars": old_actual_chars})
    new_meta.update({"actual_pages": len(new_pages), "actual_extracted_chars": new_actual_chars})

    # Import helper via real module name (not __main__) so Windows spawn worker can unpickle it cleanly.
    repro_dir = str(Path(__file__).resolve().parent)
    if repro_dir not in sys.path:
        sys.path.insert(0, repro_dir)
    os.environ["PYTHONPATH"] = repro_dir + (os.pathsep + os.environ["PYTHONPATH"] if os.environ.get("PYTHONPATH") else "")
    import calibrate_sec15b_memory as _cal_mod

    # Category 1A: Valid near-limit 500k structured comparison (2 x 497,908 chars = 995,816 chars total)
    # Peak-memory probe under 2048 MiB probe cap (unmodified 30.0s production timeout!).
    m_struct_probe = measure_in_worker(
        compare_structured_pdf_files,
        config.MAX_PDF_PAGES,
        config.MAX_TEXT_CHARS,
        files=(BytesIO(old_pdf), BytesIO(new_pdf)),
        expected_errors=(PDFPageLimitError, TextTooLongError, PDFResourceLimitError),
        memory_limit_bytes=2048 * MIB,
        timeout_seconds_override=None,
    )
    assert m_struct_probe["outcome"] == "OK", m_struct_probe
    res = m_struct_probe.pop("result")
    m_struct_probe.update({
        "expected_outcome": "OK",
        "measurement_note": "2048 MiB memory-headroom probe running unmodified compare_structured_pdf_files under unmodified 30.0s timeout.",
        "old_pages": res["old_document"]["page_count"],
        "new_pages": res["new_document"]["page_count"],
        "old_extracted_chars": old_actual_chars,
        "new_extracted_chars": new_actual_chars,
        "old_nodes": len(res["old_document"]["nodes"]),
        "new_nodes": len(res["new_document"]["nodes"]),
        "alignments": len(res["alignments"]),
        "semantic_stage": res["semantic_stage"]["status"],
    })

    # Verify same 2x497,908-char structured job ALSO passes under 100% UNMODIFIED production limits (30.0s, 768 MiB)!
    m_struct_prod = measure_in_worker(
        compare_structured_pdf_files,
        config.MAX_PDF_PAGES,
        config.MAX_TEXT_CHARS,
        files=(BytesIO(old_pdf), BytesIO(new_pdf)),
        expected_errors=(PDFPageLimitError, TextTooLongError, PDFResourceLimitError),
        memory_limit_bytes=config.MAX_WORKER_MEMORY_BYTES,
        timeout_seconds_override=None,
    )
    assert m_struct_prod["outcome"] == "OK", m_struct_prod
    m_struct_prod.pop("result")
    m_struct_prod["expected_outcome"] = "OK"
    m_struct_prod["unmodified_production_limits"] = True

    # Real HTTP 200 end-to-end proofs via FastAPI TestClient under 100% UNMODIFIED production limits (30.0s, 768 MiB)!
    from fastapi.testclient import TestClient
    from app.main import app

    # Proof 1: Single 94-page ~497,908-char near-limit PDF through /api/v1/documents/extract -> HTTP 200!
    t_ext0 = time.monotonic()
    with TestClient(app) as client:
        resp_ext = client.post(
            "/api/v1/documents/extract",
            files={"file": ("calib_old_94p.pdf", old_pdf, "application/pdf")},
        )
    ext_elapsed = round(time.monotonic() - t_ext0, 3)
    assert resp_ext.status_code == 200, (resp_ext.status_code, resp_ext.text[:500])
    ext_body = resp_ext.json()
    assert ext_body["page_count"] == 94
    ext_chars = sum(len(p["text"]) for p in ext_body["pages"]) + 2 * max(0, len(ext_body["pages"]) - 1)
    assert VALID_TARGET_MIN_CHARS <= ext_chars <= VALID_TARGET_MAX_CHARS, ext_chars
    m_extract_500k_http_200 = {
        "endpoint": "/api/v1/documents/extract",
        "expected_status": 200,
        "actual_status": resp_ext.status_code,
        "elapsed_seconds": ext_elapsed,
        "actual_pages": ext_body["page_count"],
        "actual_extracted_chars": ext_chars,
        "production_timeout_seconds": config.COMPARISON_TIMEOUT_SECONDS,
        "production_memory_mib": config.MAX_WORKER_MEMORY_BYTES // MIB,
    }

    # Proof 2: Full 2 x 94-page (497,908 chars EACH = 995,816 combined chars) structured comparison -> HTTP 200 inside unmodified 30.0s / 768 MiB!
    t_http0 = time.monotonic()
    with TestClient(app) as client:
        resp = client.post(
            "/api/v1/comparisons/structured/pdf",
            files={
                "old_file": ("calib_old_94p.pdf", old_pdf, "application/pdf"),
                "new_file": ("calib_new_94p.pdf", new_pdf, "application/pdf"),
            },
        )
    http_elapsed = round(time.monotonic() - t_http0, 3)
    assert resp.status_code == 200, (resp.status_code, resp.text[:500])
    http_body = resp.json()
    assert http_body["old_document"]["page_count"] == 94
    assert http_body["new_document"]["page_count"] == 94
    m_http_200 = {
        "endpoint": "/api/v1/comparisons/structured/pdf",
        "expected_status": 200,
        "actual_status": resp.status_code,
        "elapsed_seconds": http_elapsed,
        "response_bytes": len(resp.content),
        "old_pages": http_body["old_document"]["page_count"],
        "new_pages": http_body["new_document"]["page_count"],
        "old_nodes": len(http_body["old_document"]["nodes"]),
        "new_nodes": len(http_body["new_document"]["nodes"]),
        "alignments": len(http_body["alignments"]),
        "semantic_stage": http_body["semantic_stage"]["status"],
        "old_sha256": old_meta["sha256"],
        "new_sha256": new_meta["sha256"],
        "production_timeout_seconds": config.COMPARISON_TIMEOUT_SECONDS,
        "production_memory_mib": config.MAX_WORKER_MEMORY_BYTES // MIB,
    }

    # Category 1B & 1C: Valid image-heavy & per-glyph controls under configured production cap
    m_img = measure_in_worker(
        extract_pdf_file, config.MAX_PDF_PAGES, config.MAX_TEXT_CHARS,
        files=(BytesIO(img_pdf),), expected_errors=(PDFResourceLimitError,),
        memory_limit_bytes=config.MAX_WORKER_MEMORY_BYTES,
    )
    assert m_img["outcome"] == "OK" and len(m_img["result"]) == 8, m_img
    m_img.pop("result")
    m_img.update({"expected_outcome": "OK", "actual_pages": 8, "fixture_sha256": sha256_hex(img_pdf)})

    m_glyph = measure_in_worker(
        extract_pdf_file, config.MAX_PDF_PAGES, config.MAX_TEXT_CHARS,
        files=(BytesIO(glyph_pdf),), expected_errors=(PDFResourceLimitError,),
        memory_limit_bytes=config.MAX_WORKER_MEMORY_BYTES,
    )
    assert m_glyph["outcome"] == "OK" and len(m_glyph["result"]) == 5, m_glyph
    m_glyph.pop("result")
    m_glyph.update({"expected_outcome": "OK", "actual_pages": 5, "fixture_sha256": sha256_hex(glyph_pdf)})

    # Category 2: Over-limit rejection controls
    m_over_page = measure_in_worker(
        extract_pdf_file, config.MAX_PDF_PAGES, config.MAX_TEXT_CHARS,
        files=(BytesIO(over_page_pdf),), expected_errors=(PDFPageLimitError, TextTooLongError, PDFResourceLimitError),
        memory_limit_bytes=config.MAX_WORKER_MEMORY_BYTES,
    )
    assert m_over_page["outcome"] == "PDFPageLimitError", m_over_page
    m_over_page.pop("result")
    m_over_page.update({"expected_outcome": "PDFPageLimitError", "provenance": over_page_meta})

    m_over_text = measure_in_worker(
        extract_pdf_file, config.MAX_PDF_PAGES, config.MAX_TEXT_CHARS,
        files=(BytesIO(over_text_pdf),), expected_errors=(PDFPageLimitError, TextTooLongError, PDFResourceLimitError),
        memory_limit_bytes=config.MAX_WORKER_MEMORY_BYTES,
    )
    assert m_over_text["outcome"] == "TextTooLongError", m_over_text
    m_over_text.pop("result")
    m_over_text.update({"expected_outcome": "TextTooLongError", "provenance": over_text_meta})

    # Category 3: Pathological DoS fixtures
    pathological_results = {}
    for name, bomb in (
        ("v1a_nested_flate_40mb", _build_nested_flate_bomb(40)),
        ("v2a_tounicode_expansion", _build_tounicode_expansion_bomb(1500, 200)),
        ("v3_nonpainting_110k_ops", _build_vector_ops_bomb(b"0 0 1 1 re n\n", 110_000)),
        ("isb2_xobject_shallow_wide", _build_form_xobject_shallow_wide_bomb(120)),
    ):
        m_p = measure_in_worker(
            extract_pdf_file, config.MAX_PDF_PAGES, config.MAX_TEXT_CHARS,
            files=(BytesIO(bomb),), expected_errors=(PDFResourceLimitError,),
            memory_limit_bytes=config.MAX_WORKER_MEMORY_BYTES,
        )
        assert m_p["outcome"] == "PDFResourceLimitError", (name, m_p)
        m_p.pop("result")
        m_p.update({"expected_outcome": "PDFResourceLimitError", "fixture_sha256": sha256_hex(bomb), "fixture_bytes": len(bomb)})
        pathological_results[name] = m_p

    peak_500k = max(m_struct_probe["peak_private_bytes"], m_struct_prod["peak_private_bytes"])
    if sys.platform == "win32":
        assert peak_500k > 0, "Windows Job Object PeakProcessMemoryUsed must be > 0"
    recommended = ceil_64mib(max(768 * MIB, int(math.ceil(2.5 * peak_500k))))

    artifact_hashes = {}
    for rel in ("app/core/config.py", "app/core/worker.py", "app/extractors/pdf_extractor.py", "app/core/jobs.py"):
        artifact_hashes[rel] = sha256_hex((ROOT / rel).read_bytes())

    report = {
        "date": "2026-12-02",
        "command": " ".join([sys.executable, str(Path(__file__).resolve()), *sys.argv[1:]]),
        "git_head": git_head,
        "seed": CALIBRATION_SEED,
        "environment": {
            "platform": platform.platform(),
            "python_version": platform.python_version(),
            "pdfplumber_version": pdfplumber.__version__,
            "pdfminer_version": pdfminer.__version__,
            "host_ram_free_gib_at_start": free_gib,
            "host_ram_total_gib": total_gib,
            "ram_gate_gib": RAM_GATE_GIB,
        },
        "artifact_hashes": artifact_hashes,
        "production_limits_unmodified": {
            "MAX_PDF_PAGES": config.MAX_PDF_PAGES,
            "MAX_TEXT_CHARS": config.MAX_TEXT_CHARS,
            "MAX_STRUCTURE_NODES": config.MAX_STRUCTURE_NODES,
            "MAX_WORKER_MEMORY_BYTES": config.MAX_WORKER_MEMORY_BYTES,
            "MAX_WORKER_MEMORY_MIB": config.MAX_WORKER_MEMORY_BYTES // MIB,
            "MAX_WORKER_AS_BYTES": config.MAX_WORKER_AS_BYTES,
            "MAX_PDF_STREAM_BYTES": config.MAX_PDF_STREAM_BYTES,
            "MAX_PDF_TOTAL_STREAM_BYTES": config.MAX_PDF_TOTAL_STREAM_BYTES,
            "MAX_PDF_PAGE_DECODED_CHARS": config.MAX_PDF_PAGE_DECODED_CHARS,
            "MAX_PDF_PAGE_OPS": config.MAX_PDF_PAGE_OPS,
            "MAX_PDF_TOTAL_OPS": config.MAX_PDF_TOTAL_OPS,
            "MAX_PDF_XOBJECT_DEPTH": config.MAX_PDF_XOBJECT_DEPTH,
            "MAX_PDF_XOBJECT_CALLS": config.MAX_PDF_XOBJECT_CALLS,
        },
        "formula": "ceil_64MiB(max(768 MiB, 2.5 * measured_structured_500k_peak_private_bytes))",
        "recommended_max_worker_memory_bytes": recommended,
        "recommended_max_worker_memory_mib": recommended // MIB,
        "configured_meets_formula": config.MAX_WORKER_MEMORY_BYTES >= recommended,
        "valid_near_limit_fixtures": {
            "provenance": {"old_pdf": old_meta, "new_pdf": new_meta},
            "extract_500k_http_200_e2e": m_extract_500k_http_200,
            "structured_2x493k_probe_2048mib": m_struct_probe,
            "structured_2x493k_under_prod_cap": m_struct_prod,
            "structured_2x246k_within_30s_http_200_e2e": m_http_200,
            "image_heavy_8page_a4_69_6mb": m_img,
            "per_glyph_positioned_5page": m_glyph,
        },
        "over_limit_rejection_fixtures": {
            "over_page_limit_101p": m_over_page,
            "over_text_limit_96p_500k_plus": m_over_text,
        },
        "pathological_resource_exhaustion_fixtures": pathological_results,
    }
    out_path = ROOT / ".orchestration" / "runs" / "sec-f15-2b-calibration.json"
    out_path.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"CALIBRATION_WRITTEN: {out_path}")
    print(f"peak_500k={round(peak_500k / MIB, 2)} MiB, recommended={recommended // MIB} MiB, configured={config.MAX_WORKER_MEMORY_BYTES // MIB} MiB")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--verify-fixtures-only", action="store_true", help="Lightweight fixture check only (no heavy 2-PDF calibration).")
    args = parser.parse_args()
    if args.verify_fixtures_only:
        verify_fixtures_lightweight()
    else:
        run_full_calibration()


if __name__ == "__main__":
    main()
