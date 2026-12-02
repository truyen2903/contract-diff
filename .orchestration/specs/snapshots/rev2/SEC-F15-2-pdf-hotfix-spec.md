# Specification: SEC-F15.2 — Streaming PDF `MAX_TEXT_CHARS` & Memory-Safe Extraction Hotfix

- **ID:** `SEC-F15.2` (split from Audit `F-15.2` + Claude Design Challenge `M6-3`)
- **Milestone / Priority:** Early P0 Security Hotfix (isolated task & commit immediately after H3a6 Gate 6 approval, ahead of M2)
- **Author:** Antigravity (Master Orchestrator)
- **Status:** `DESIGN_CHALLENGE_REQUIRED` (batched into Claude Master Package #02)
- **Base Checkpoint:** `aedd/integration` post-H3a6 commit
- **Governance:** Approved executive decision (recorded in `.orchestration/decisions.md`): isolated commit separate from H3a6 safety net and baseline; zero change to Phase A compatibility or frozen pilot `output/`.

---

## 1. Problem Statement & Verified Gaps

1. **`/api/v1/documents/extract` omits `MAX_TEXT_CHARS` completely (`F-15.2a`):**
   - `app/services/document_service.py:40` invokes `run_in_worker(extract_pdf_file, MAX_PDF_PAGES, files=[file_stream], expected_errors=DOCUMENT_ERRORS)`.
   - `app/core/jobs.py:17-19` defines `extract_pdf_file(path, max_pages)` without a `max_text_chars` parameter.
   - Although `DOCUMENT_ERRORS` already includes `TextTooLongError` and `document_error()` already maps it to HTTP 422 `TEXT_TOO_LONG`, the extract route never checks character count. A 100-page dense PDF can extract multi-megabyte text, spike worker RAM, or fail with HTTP 500 (`MAX_WORKER_RESULT_BYTES` exceeded / OOM) or HTTP 504 (`PROCESSING_TIMEOUT`) instead of failing fast with HTTP 422 `TEXT_TOO_LONG`.
2. **Post-materialization check in `/api/v1/comparisons/pdf` and `/api/v1/comparisons/structured/pdf` (`F-15.2b`):**
   - `app/extractors/pdf_extractor.py:44-49` (`read_page_texts`) and `:111-131` (`read_page_layouts`) materialize every page in a list comprehension before `app/core/jobs.py:31` or `:66-68` checks `max_text_chars`.
   - A 100-page PDF that already exceeds `MAX_TEXT_CHARS` (500,000) on page 2 still extracts pages 3..100 first.
3. **Single-page PDF glyph bomb bypasses page-level streaming (`F-15.2c`, Claude `M6-3`):**
   - A 1-page adversarial PDF containing millions of `LTChar` glyphs (e.g., compressed content stream inside the 15 MiB upload limit) constructs hundreds of megabytes of `pdfplumber` character dicts inside `page.extract_text()` / `page.extract_text_lines()` before any post-page `len(text)` check runs.
4. **Per-page `pdfplumber` object cache retention (`F-15.2d`, Claude `M6-3`):**
   - Neither `read_page_texts()` nor `read_page_layouts()` calls `page.flush_cache()` after reading a page, keeping every page's `page._objects` and `page._layout` dictionaries live in worker RAM until `pdfplumber.open()` exits.

---

## 2. Exact Technical Design (3-Layer Defense)

### 2.1 Exception Hierarchy & Error Preservation
- Define `class TextTooLongError(ValueError): pass` in `app/extractors/pdf_extractor.py`.
- Re-export `TextTooLongError` from `app/core/jobs.py` (`from app.extractors.pdf_extractor import TextTooLongError`) so existing imports (`jobs.TextTooLongError`, `document_service.DOCUMENT_ERRORS`, tests) keep identical class identity (`is`).
- In `read_page_texts()` and `read_page_layouts()`, place:
  ```python
  except TextTooLongError:
      raise
  except Exception as error:
      raise_invalid_pdf(error)
  ```
  so `TextTooLongError` is **never** wrapped into `InvalidPDFError` (HTTP 400).

### 2.2 Layer 1 — Streaming Page-by-Page Character Accounting (with `\n\n` Join Rule)
- Update function signatures with backward-compatible defaults (`max_text_chars: int | None = None`):
  - `read_page_texts(file_stream, max_text_chars: int | None = None) -> list[str]`
  - `extract_pdf(file_stream, max_pages: int, max_text_chars: int | None = None) -> list[dict]`
  - `read_page_layouts(file_stream, max_text_chars: int | None = None) -> list[dict]`
  - `extract_pdf_lines(file_stream, max_pages: int, max_text_chars: int | None = None) -> list[dict]`
  - `extract_pdf_file(path, max_pages, max_text_chars=None)`
- Streaming loop invariant (identical across `read_page_texts` and `read_page_layouts`):
  - Maintain `total_chars = 0`.
  - For each 0-indexed page `idx, page in enumerate(pdf.pages)`:
    - `sep_len = 2 if idx > 0 else 0` (matches `build_document_text` and `structured_job:66`, which join page texts with `"\n\n"`).
    - If `max_text_chars is not None`:
      - `remaining = max_text_chars - total_chars - sep_len`
      - If `remaining < 0`: raise `TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")` **before** touching `page`.
      - Run Layer 2 pre-extraction glyph/char cap on `page` using `remaining`.
    - Extract `text = page.extract_text() or ""`.
    - `total_chars += sep_len + len(text)`.
    - If `max_text_chars is not None and total_chars > max_text_chars`:
      - Raise `TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")` **immediately** (skipping `extract_text_lines` / `images` on that page and skipping all subsequent pages).
    - In `read_page_layouts()`, only after the text budget check passes, extract `text_lines`, `images`, `width`, `height`, compute `line_boxes` and `image_coverage`, and append the compact dict (never retaining raw `text_lines` or `images` dicts across pages!).
    - In `finally:`, invoke Layer 3 (`page.flush_cache()`).

### 2.3 Layer 2 — Single-Page Pre-Extraction Glyph/Char Cap (`pdfminer` Streaming Device)
- Implement a minimal streaming `pdfminer.converter.PDFDevice` subclass `_GlyphBudgetDevice`:
  - Uses `PDFPageInterpreter(PDFResourceManager(), device).process_page(page.page_obj)`.
  - Overrides `render_string(textstate, seq, ncs, graphicstate)` (or `render_char`) to count emitted characters in O(1) memory without building `LTPage` / `LTChar` / `pdfplumber` dict structures.
  - Tracks two exact bounds derived from `remaining` (guaranteed `>= 0`):
    - `non_ws_limit = remaining + 65_536` (generous margin for invisible/duplicate shadow glyphs, zero false positives on legitimate contract pages, aborts 1-page glyph bombs immediately).
    - `total_glyph_limit = 2 * remaining + 131_072` (also aborts whitespace-only 1-page text bombs).
  - The moment either counter exceeds its limit inside `render_string`, raises `TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")` immediately, aborting content-stream interpretation mid-page in O(limit) time and O(1) memory!
  - Note: runs ONLY when `max_text_chars is not None` and `page` is a real `pdfplumber` page exposing `page.page_obj` (gracefully skipped on minimal unit-test fakes that omit `page_obj`, while Layer 1 still enforces `len(text)`).
  - Because `_GlyphBudgetDevice` invokes `pdfminer` on untrusted PDF page streams, any non-`TextTooLongError` library exception flows to `raise_invalid_pdf(error)` (HTTP 400).

### 2.4 Layer 3 — Per-Page Cache Eviction
- Inside both `read_page_texts()` and `read_page_layouts()`, wrap per-page work in:
  ```python
  try:
      ...
  finally:
      if hasattr(page, "flush_cache"):
          page.flush_cache()
  ```
- Also compute `page_line_boxes(...)` and `image_coverage(...)` inside the per-page loop rather than storing raw `text_lines` and `images` across all pages in an intermediate `raw_pages` list.
- Important preservation of `read_page_layouts()` exception discipline (`pdf_extractor.py:112-113`): keep only library calls (`pdfplumber.open`, pre-scan, `page.extract_text`, `page.extract_text_lines`, `page.images`, `page.width`, `page.height`) inside the `try/except Exception: raise_invalid_pdf`, and run pure-Python `page_line_boxes()` and `image_coverage()` OUTSIDE that `try` block (or catch library exceptions narrowly per call) so programming bugs are never misclassified as `InvalidPDFError`!

### 2.5 Route & Job Wiring
- `app/services/document_service.py:40`:
  - Pass `MAX_TEXT_CHARS` to `run_in_worker(extract_pdf_file, MAX_PDF_PAGES, MAX_TEXT_CHARS, files=[file_stream], expected_errors=DOCUMENT_ERRORS)`.
- `app/core/jobs.py`:
  - `extract_pdf_file(path, max_pages, max_text_chars=None)` forwards `max_text_chars` to `extract_pdf(file_stream, max_pages, max_text_chars=max_text_chars)`.
  - `compare_pdf_files(...)` forwards `max_text_chars` to `extract_pdf_file(path, max_pages, max_text_chars)` AND keeps the post-`build_document_text` assertion as defense-in-depth (which now never fires after streaming unless a test monkeypatches `extract_pdf_file`).
  - `structured_job(...)` forwards `max_text_chars` to `extract_pdf_lines(stream, max_pages, max_text_chars=max_text_chars)` AND keeps the post-loop length check as defense-in-depth (still covers `PLAIN_TEXT` inputs!).

---

## 3. Edge Cases & Contract Guarantees

| Edge Case | Required Behavior |
|---|---|
| `total_chars == max_text_chars` (exact boundary) | **ALLOWED** (HTTP 200). |
| `total_chars == max_text_chars + 1` (single page) | **REJECTED** immediately with HTTP 422 `{"error_code": "TEXT_TOO_LONG", "detail": "<filename>: ..."}`. |
| Two pages with `len(p1) + 2 + len(p2) == max_text_chars + 1` (`\n\n` join pushes over limit) | **REJECTED** on page 2 with HTTP 422 `TEXT_TOO_LONG`. |
| Page 1 has `len(p1) == max_text_chars`, Page 2 is empty (`""`) | `total_chars = max_text_chars + 2 > max_text_chars` -> **REJECTED** before extracting page 2 (`remaining = -2 < 0`), exact match to `build_document_text` / `structured_job:66`! |
| 50-page PDF exceeding `max_text_chars` on page 2 | Pages 3..50 are **never** extracted; `page.flush_cache()` called on pages 1..2; returns HTTP 422 `TEXT_TOO_LONG`. |
| 1-page PDF with 2M compressed glyphs (text bomb) | Layer 2 `_GlyphBudgetDevice` aborts mid-stream in O(1) memory before `page.extract_text()`; returns HTTP 422 `TEXT_TOO_LONG` (not 504/500/OOM). |
| Scanned / empty PDF pages | `EMPTY_TEXT` / `EMPTY_OR_SCANNED_PAGE` / `LINE_GEOMETRY_UNAVAILABLE` warnings unchanged. |
| Corrupted or password-protected PDF | Still raises `InvalidPDFError` -> HTTP 400 `INVALID_OR_ENCRYPTED_PDF` (never 422). |
| `> MAX_PDF_PAGES` (101 pages) | `check_page_count()` still rejects first with HTTP 422 `PDF_TOO_MANY_PAGES`. |
| `/comparisons/pdf` & `/comparisons/structured/pdf` error attribution | `error.side` preserved: `old` over-limit names `old_filename`, `new` over-limit names `new_filename`. |
| Worker OS RAM limit | Out of scope for this isolated hotfix; explicitly tracked in `M9-Phase7-hardening-spec.md` (`F-15.1` / `M6-3` worker memory limit). |

---

## 4. Files Allowed to Change

- `app/extractors/pdf_extractor.py`
- `app/core/jobs.py`
- `app/services/document_service.py`
- `tests/test_pdf_streaming_limit.py` (new dedicated test suite)
- Existing tests only if strictly needed (NONE expected; verify zero unintended edits).

---

## 5. Verification & Acceptance Criteria

1. **New Test Matrix (`tests/test_pdf_streaming_limit.py`):**
   - `/api/v1/documents/extract`: exact boundary (`== MAX_TEXT_CHARS` via monkeypatched small limit) -> 200; `+1` char -> 422 `TEXT_TOO_LONG`; `\n\n` join overflow across 2 pages -> 422 `TEXT_TOO_LONG`.
   - `/api/v1/comparisons/pdf`: `old` over limit -> 422 `TEXT_TOO_LONG` naming `old`; `new` over limit -> 422 `TEXT_TOO_LONG` naming `new`.
   - `/api/v1/comparisons/structured/pdf`: `old` over limit -> 422 `TEXT_TOO_LONG` naming `old`; `new` over limit -> 422 `TEXT_TOO_LONG` naming `new`.
   - Early-stop proof: 20-page PDF where page 2 exceeds limit -> spy confirms `extract_text` called on <= 2 pages and `flush_cache` called for every visited page (including aborted page).
   - Single-page glyph bomb proof: synthetic 1-page PDF containing > `limit + 65_536` glyphs (generated in test with `reportlab` or raw minimal valid PDF stream) -> aborts via `_GlyphBudgetDevice` in < 2s with `TextTooLongError` and low peak RSS (`tracemalloc` peak << full materialization).
   - Corrupted/encrypted PDF still returns 400 `INVALID_OR_ENCRYPTED_PDF`; >`MAX_PDF_PAGES` still returns 422 `PDF_TOO_MANY_PAGES`.
   - Direct callers (`extract_pdf(stream, max_pages)` without `max_text_chars`) retain backward compatibility.
2. **Full Regression & Quality Gates:**
   - Full `pytest -q -p no:cacheprovider` passes 100%.
   - Phase A compatibility (`14/14` identical).
   - Benchmark harness (`27/27` deterministic, zero quality regression vs H3a6).
   - Independent review by Claude Code (`VERDICT: APPROVED`) before committing or fast-forwarding.
