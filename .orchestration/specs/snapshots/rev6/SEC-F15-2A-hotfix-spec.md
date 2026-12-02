# Technical Specification — SEC-F15.2-A (Revision 3): Narrow Streaming `MAX_TEXT_CHARS` & Verified `page.close()` Hotfix

- **Task ID:** `SEC-F15.2-A` (split from `SEC-F15.2` per `DEC-SEC15-SPLIT-20261201` & Claude Package #02 `SEC-1..SEC-4`)
- **Priority:** Early P0 Security Hotfix (isolated commit immediately after H3a7 Gate 6 approval, ahead of M2)
- **Dependency Verification (source-inspected in `.venv`):**
  - `pdfplumber == 0.11.10` (`Page.close()` calls `self.flush_cache()` AND `self.get_textmap.cache_clear()`, whereas `Page.flush_cache()` alone leaves per-instance `lru_cache` `get_textmap` intact at `currsize == 1` retaining ~75% of page RAM — Claude `SEC-1` VERIFIED!)
  - `pdfminer.six == 20260107`
- **Explicit Scope Honesty (resolves `SEC-2`, `SEC-3`, `SEC-4`):**
  - **What `SEC-F15.2-A` PROTECTS against:** (1) missing `MAX_TEXT_CHARS` on `/api/v1/documents/extract`, (2) materializing all 100 pages before checking `MAX_TEXT_CHARS` on `/comparisons/pdf` and `/comparisons/structured/pdf`, (3) retaining every processed page's `TextMap` and object cache across multi-page extraction (`O(N_pages)` RAM accumulation → bounded to 1 live page via `page.close()`!).
  - **What `SEC-F15.2-A` DOES NOT claim to stop (explicitly delegated to `SEC-F15.2-B`):** Single-page zlib compressed stream inflation bombs (`299 KiB → 602 MiB` inside `pdfminer/pdftypes.py:328`), ToUnicode `1→200` ligature/glyph expansion (`8k glyphs → 1.6M chars / 141 MiB`), and zero-glyph vector-operator CPU/RAM bombs (`3 KiB / 100k rects → 398 MiB / 51.7s`). Those require OS-level worker memory caps (`RLIMIT_AS` / Windows Job Object), decompressed-stream guards, and ToUnicode/operator budgets specified in `SEC-F15-2B-pdf-dos-hardening-spec.md`.
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)

---

## 1. Exact Technical Design

### 1.1 Exception Hierarchy & Error Preservation
- Define `class TextTooLongError(ValueError): pass` in `app/extractors/pdf_extractor.py` and re-export in `app/core/jobs.py` (`from app.extractors.pdf_extractor import TextTooLongError`) so `jobs.TextTooLongError is pdf_extractor.TextTooLongError`.
- In `read_page_texts()` and `read_page_layouts()`, explicitly catch `except TextTooLongError: raise` BEFORE `except Exception as error: raise_invalid_pdf(error)` so text-limit violations ALWAYS return **HTTP 422 `TEXT_TOO_LONG`**, NEVER HTTP 400 `INVALID_OR_ENCRYPTED_PDF`!

### 1.2 Streaming Page-by-Page Character Counting (with `\n\n` Join Rule) + Verified `page.close()`
- Backward-compatible signatures (`max_text_chars: int | None = None`):
  - `read_page_texts(file_stream, max_text_chars: int | None = None) -> list[str]`
  - `extract_pdf(file_stream, max_pages: int, max_text_chars: int | None = None) -> list[dict]`
  - `read_page_layouts(file_stream, max_text_chars: int | None = None) -> list[dict]`
  - `extract_pdf_lines(file_stream, max_pages: int, max_text_chars: int | None = None) -> list[dict]`
  - `extract_pdf_file(path, max_pages, max_text_chars=None)`
- Streaming loop in `read_page_texts` & `read_page_layouts`:
  1. Maintain `total_chars = 0`.
  2. For each 0-indexed `(idx, page)` in `enumerate(pdf.pages)`:
     - `sep_len = 2 if idx > 0 else 0` (exact match to `build_document_text` & `structured_job:66`).
     - If `max_text_chars is not None and total_chars + sep_len > max_text_chars`:
       raise `TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")` **before** reading `page`.
     - Inside `try:`:
       - Call library `text = page.extract_text() or ""`.
       - Update `total_chars += sep_len + len(text)`.
       - If `max_text_chars is not None and total_chars > max_text_chars`:
         raise `TextTooLongError(f"văn bản trích xuất vượt quá {max_text_chars} ký tự")` immediately (before `extract_text_lines` / `images` and before all subsequent pages!).
       - In `read_page_layouts()`, extract `text_lines`, `images`, `width`, `height` for THIS page ONLY (inside library `try` block), then compute `page_line_boxes` and `image_coverage` OUTSIDE the library `except Exception: raise_invalid_pdf` handler (preserving `pdf_extractor.py:112-113` discipline so programming bugs are never mislabelled `InvalidPDFError`!).
     - Inside `finally:`:
       - Call `page.close()` (guarded by `if hasattr(page, "close"): page.close()` for minimal test fakes, falling back to `flush_cache()` only if `close` absent).
       - **Verified effect (`pdfplumber 0.11.10`):** clears BOTH `page.cached_properties` (`_objects`, `_layout`, etc.) AND `page.get_textmap.cache_clear()` (`currsize == 0`)!

### 1.3 Route & Job Wiring
- `app/services/document_service.py`: pass `MAX_TEXT_CHARS` to `run_in_worker(extract_pdf_file, MAX_PDF_PAGES, MAX_TEXT_CHARS, files=[file_stream], expected_errors=DOCUMENT_ERRORS)`.
- `app/core/jobs.py`: forward `max_text_chars` inside `extract_pdf_file`, `compare_pdf_files`, and `structured_job`, keeping post-loop length checks as defense-in-depth (and for `PLAIN_TEXT`).

---

## 2. Verification & Resource-Measured Acceptance Criteria (Resolves `SEC-1`, `SEC-4`)

1. **`tests/test_pdf_streaming_limit.py`:**
   - **Exact boundary:** `total_chars == max_text_chars` -> HTTP 200; `total_chars == max_text_chars + 1` -> HTTP 422 `TEXT_TOO_LONG`; two pages pushing over via `"\n\n"` join (`len(p1) + 2 + len(p2) == max_text_chars + 1`, and `len(p1) == max_text_chars` + empty page 2) -> HTTP 422 `TEXT_TOO_LONG`.
   - **All 3 PDF routes & side attribution:** `/api/v1/documents/extract`, `/api/v1/comparisons/pdf` (old vs new filename in `detail`), `/api/v1/comparisons/structured/pdf` (old vs new filename in `detail`).
   - **Early page stop:** 20-page PDF exceeding limit on page 2 confirms pages 3..20 are never extracted.
   - **Real memory & cache release test (`SEC-1` & `SEC-4` — NOT just spying on a method call!):**
     - On a real multi-page PDF opened via `pdfplumber`, verify after `extract_pdf` / `extract_pdf_lines` that every processed page has `page.get_textmap.cache_info().currsize == 0`, AND measure `tracemalloc` retained memory across `N = 5` vs `N = 25` pages confirming retained page cache does **NOT** scale linearly with `N` (only output text strings remain live)!
   - **Error contract non-regression:** corrupted/encrypted PDF -> HTTP 400 `INVALID_OR_ENCRYPTED_PDF`; `> MAX_PDF_PAGES` -> HTTP 422 `PDF_TOO_MANY_PAGES`; empty/scanned pages keep `EMPTY_TEXT`/`EMPTY_OR_SCANNED_PAGE`.
2. Full backend pytest + `14/14` Phase A compat + `27/27` harness + Independent Review `APPROVED`.
