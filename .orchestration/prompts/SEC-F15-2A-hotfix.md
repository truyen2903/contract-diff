# Codex Task Package — SEC-F15.2-A: Narrow Streaming `MAX_TEXT_CHARS` & Verified `page.close()` Hotfix

- **Spec (read verbatim):** `.orchestration/specs/SEC-F15-2A-hotfix-spec.md` (Revision 3)
- **Precondition:** `H3a7` passed Codex Gate 6 & committed; Claude Revision 3 Design Review `APPROVED` for `SEC-F15.2-A`.
- **Workspace:** `C:\Users\Admin\contract-diff-aedd` (`aedd/integration`). Never touch `C:\Users\Admin\contract-diff` or `output/`.
- **Allowed Write Scope:** `app/extractors/pdf_extractor.py`, `app/core/jobs.py`, `app/services/document_service.py`, `tests/test_pdf_streaming_limit.py`.

## Key Requirements (Revision 3)
1. Move `TextTooLongError(ValueError)` into `app/extractors/pdf_extractor.py` and re-export in `app/core/jobs.py`; explicitly re-raise `TextTooLongError` before `except Exception: raise_invalid_pdf(error)` so text limits ALWAYS return HTTP 422 `TEXT_TOO_LONG`.
2. Stream page-by-page in `read_page_texts` & `read_page_layouts` counting `sep_len = 2 if idx > 0 else 0`, aborting before or immediately after the offending page; wire `MAX_TEXT_CHARS` through `/api/v1/documents/extract`, `/api/v1/comparisons/pdf`, and `/api/v1/comparisons/structured/pdf`.
3. Call **`page.close()`** in `finally` on every processed page (source-verified in `pdfplumber 0.11.10` to clear BOTH `flush_cache()` AND `get_textmap.cache_clear()`!). Keep `page_line_boxes` / `image_coverage` outside the library `except Exception: raise_invalid_pdf` block.
4. Test real resource release (`page.get_textmap.cache_info().currsize == 0` and `tracemalloc` retained memory flat across `N=5` vs `N=25` pages — NOT just spying on calls!), exact `500k`/`500k+1`/`\n\n` boundary, early page stop, side attribution, and 400/422 non-regression. Do NOT claim compressed/vector bomb protection (scoped to `SEC-F15.2-B`). Do NOT commit or push.
