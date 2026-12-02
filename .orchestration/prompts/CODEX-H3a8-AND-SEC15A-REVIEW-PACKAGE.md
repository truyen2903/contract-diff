# OpenAI Codex Bundled Independent Gate 6 Review Package — Part 1: H3a8 Focused Delta + Part 2: Isolated SEC-F15.2-A

## 0. Governance, Convergence Policy & Strict Write Boundary
- **Your Role:** Independent Gate 6 Code Reviewer for **TWO strictly isolated, independently verified tasks**:
  1. **Part 1 — `H3a8`** in `C:\Users\Admin\contract-diff-aedd` (`aedd/integration`, uncommitted) — **Focused Delta Re-Review** of your 3 blocking findings (`H7-B1`, `H7-B2`, `H7-B3`) + 1 non-blocking (`H7-N1`) from `reviews/H3a7-R-codex.md`.
  2. **Part 2 — `SEC-F15.2-A`** in isolated worktree `C:\Users\Admin\contract-diff-sec15a` (`aedd/sec-f15-2a`, branched from `4cb6259`, uncommitted, ZERO file overlap with H3a8!) — **Independent Gate 6 Code Review** against the **APPROVED & LOCKED** spec `.orchestration/specs/SEC-F15-2A-hotfix-spec.md` (`c55d2bb3ed8b`).
- **Focused Delta Convergence Policy (`DEC-DELTA-REVIEW-20261201` & `DEC-INC-APPROVAL-20261201`):**
  - Evaluate strictly by Finding ID, previously approved contract, changed code delta, affected invariants, and newly reproduced regressions.
  - **DO NOT** reopen already-CLOSED findings (`H6-1`, `H6-4`, `H6-5`, `H6-8`, `H6-9`, `H6-10`, `DEC-SAFE-20261201` 6 tests, `176/176` pilot checksums) unless you reproduce a concrete regression.
  - **DO NOT** reopen `SEC-F15.2-A`'s already-APPROVED scope boundary (FlateDecode/vector/ToUnicode bombs are explicitly delegated to `SEC-F15.2-B` per `DEC-SEC15-SPLIT-20261201`).
  - Record any non-blocking improvements cleanly without blocking Gate 6 if acceptance criteria pass.
- **STRICT WRITE BOUNDARY:**
  - **DO NOT** edit any source, test, frontend, spec, or orchestration file in either worktree or in `C:\Users\Admin\contract-diff`.
  - Write **ONLY** one file: `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\H3a8-SEC15A-R-codex.md`.
  - **DO NOT** run `git add`, `git commit`, `git merge`, or `git push`.
- **Windows Execution Hygiene:** Use `C:\Users\Admin\contract-diff\.venv\Scripts\python.exe`, `-p no:cacheprovider`, `PYTHONDONTWRITEBYTECODE=1`, and an **existing** `$env:TEMP\pytest-codex-rev4` directory (`New-Item -ItemType Directory -Force`). Check `FreeGB >= 8 GB` before running heavy suites; run sequentially (1 heavy suite at a time).

---

## PART 1 — Focused Delta Gate 6 Re-Review of `H3a8` (`C:\Users\Admin\contract-diff-aedd`)

### 1.1 Exact H3a8 Artifact Hashes to Verify (Delta Since H3a7)
Verify exact SHA-256 prefixes before running probes:
- **Changed in H3a8:**
  - `dcef3b76972e` — `app/engines/change_guard.py`
  - `8d62db99ccb0` — `frontend/src/App.tsx`
  - `f5a9e588f5d4` — `frontend/src/report.ts`
  - `972400e70c36` — `frontend/src/report.test.ts`
  - `603cc18ee189` — `frontend/src/semanticStage.ts`
  - `d49726956783` — `frontend/src/semanticStage.test.tsx`
  - `49ee2681f2e6` — `tests/test_change_guard.py`
  - `6f71e841a8ce` — `tests/test_safety_invariants.py`
  - `94dba333fca7` — `.orchestration/repro/fuzz_change_guard.py`
- **Unchanged since H3a7 (already verified by you in `H3a7-R-codex.md`):**
  - `1d24e5f79bb3` — `app/engines/compact_alignment.py`
  - `0dbf12bb6019` — `app/engines/review_priority.py`
  - `21d7ae598ad8` — `app/schemas/alignment.py`
  - `90f8bd9c2cbe` — `frontend/src/components/AnalysisPanel.tsx`
  - `42705572c295` — `tests/test_review_priority.py`

### 1.2 Focused Verification Checklist for H3a8 (`H7-B1`, `H7-B2`, `H7-B3`, `H7-N1`)
1. **`H7-B1` (Numeric compounds in `change_guard.py`):**
   - Verify `_preceded_by_numeric` now checks ALL `_NUMBER_WORDS` (plus `compounds` exclusion) before exempting leading-number compounds, preserving only standalone non-numeric-preceded `một tỷ lệ <non-phí>` and `một tư vấn`.
   - Re-run your exact H7-B1 pairs in BOTH directions + NFC/NFD/astral (`giao năm triệu tập hồ sơ`, `giao một triệu tập hồ sơ`, `giao một trăm tư bản sao`, `giao một nghìn tư bản sao`, `nộp năm tỷ lệ phí`, `nộp một tỷ lệ phí`, `giao một trăm chín chắn cửa`, `giao một trăm tư vấn đề`) AND verify benign controls (`một tỷ lệ nhỏ`, `triệu tập cuộc họp`, `đầu tư`, `vật tư`, `dịch vụ tư vấn`, `chín chắn`) remain quiet. Try adversarial edge cases (chained scales, `bán lẻ tư bản`, etc.)!
2. **`H7-B2` & `H7-N1` (Accounting parentheses in `change_guard.py`):**
   - Verify bounded (`<= 80` chars, `<= 6` tail tokens) `_find_accounting_paren_close` emitting `ACCOUNTING_PAREN("(-)")` at `(` and `)` strictly outside interior entity spans.
   - Re-run all 4 H7-B2 pairs in BOTH directions + NFC/NFD/astral + with synthetic `FORMATTING_ONLY` interior entity masking (`(25 000)`, `(25\u00a0000)`, `(5 nghìn tỷ đồng)`, `(5 triệu đô la)`, `(7 triệu đồng) → 7 triệu VND`, `($5,000)`, `(USD 5.000)`).
   - Verify **`H7-N1`**: `(7 triệu đồng) ↔ (7 triệu VND)` and `(7 triệu đồng) ↔ (7.000.000 đồng)` stay quiet (`needs_review=False`), while `(7 triệu đồng) → 7 triệu VND` flags!
   - Verify non-numeric parentheticals (`(xem Điều 5)`, `(bản chính)`) stay quiet and `ACCOUNTING_PAREN` does not leak `number_neighbor` outside parens.
3. **`H7-B3` (Empty-alignment PDF warnings & export access in `App.tsx`, `report.ts`, `semanticStage.ts`):**
   - Verify `Results` renders toolbar + `Xuất báo cáo` button + `SummaryBar` + semantic/top/document/page `<Alert>` banners whenever `hasResultWarningsOrReview(result)` is true — even when `result.alignments` is `[]`!
   - Re-run your real blank-PDF upload probe (`build_pdf([''])`) or Vitest/browser check: confirm localized `EMPTY_TEXT` / `EMPTY_OR_SCANNED_PAGE` warnings, `Có nội dung cần xem lại`, and `Xuất báo cáo` button are visible, `buildHtmlReport` preserves warnings without claiming `không có mục cần xem lại`, and warning-free empty results keep clean `Chưa có kết quả` empty state!
4. **Regression & Evidence Check:**
   - Run targeted backend safety tests (`tests/test_change_guard.py`, `tests/test_safety_invariants.py`, `tests/test_review_priority.py`, `tests/test_number_safety.py`) + frontend temp-copy suite (`npm test`, `typecheck`, `lint`, `build`) + inspect `.orchestration/runs/{fuzz-h3a8-report.json,eval-h3a8-corpus-report.json,after-h3a8-verify.json}` (or rerun targeted probes).
   - Confirm `DEC-SAFE-20261201` (exact 6 quiet-compound tests, zero `không` exemptions restored), `30 → 90 ngày` HIGH + review, priority/signal non-interference (`S4`), and zero unrelated test weakening.

---

## PART 2 — Independent Gate 6 Code Review of Isolated `SEC-F15.2-A` (`C:\Users\Admin\contract-diff-sec15a`)

### 2.1 Governing Approved Spec & Exact File Hashes
- **Approved Design Spec (LOCKED Rev 3):** `C:\Users\Admin\contract-diff-aedd\.orchestration\specs\SEC-F15-2A-hotfix-spec.md` (`c55d2bb3ed8b`) + Claude non-blocking test note `N-A1` (`reviews/REV3-design-challenge-claude.md:189`: unpadded fixture `< 1 MiB` retained at 25 pages).
- **Isolated Worktree:** `C:\Users\Admin\contract-diff-sec15a`, branch `aedd/sec-f15-2a`, base `4cb6259` (ZERO overlap with H3a8 files!).
- **Exact 4 Files Changed (verify SHA-256 prefixes & `git status --short`):**
  - `04d511eac06e` — `app/extractors/pdf_extractor.py`
  - `50226e6f734e` — `app/core/jobs.py`
  - `6c77c1e7f3fc` — `app/services/document_service.py`
  - `f33c27c783ff` — `tests/test_pdf_streaming_limit.py`

### 2.2 Independent Verification Checklist for `SEC-F15.2-A`
1. **Exception & Error-Preservation Audit (`pdf_extractor.py`, `jobs.py`, `document_service.py`):**
   - Confirm `jobs.TextTooLongError is pdf_extractor.TextTooLongError`.
   - Confirm `except TextTooLongError: raise` precedes `except Exception: raise_invalid_pdf` in BOTH `read_page_texts` and `read_page_layouts`, so text-limit overflow NEVER returns HTTP 400 `INVALID_OR_ENCRYPTED_PDF`!
   - Confirm `page_line_boxes` and `image_coverage` execute OUTSIDE the library `except Exception: raise_invalid_pdf` handler (preserving `pdf_extractor.py:112-113` discipline).
2. **Streaming Character Boundary & Early-Stop Audit:**
   - Verify exact `sep_len = 2 if idx > 0 else 0` (`"\n\n"` join) accounting in BOTH `read_page_texts` and `read_page_layouts`, including `len(p1) == max_text_chars` + empty page 2 triggering `TextTooLongError` BEFORE extracting page 2!
   - Verify all 3 PDF routes (`/api/v1/documents/extract`, `/api/v1/comparisons/pdf`, `/api/v1/comparisons/structured/pdf`) enforce streaming `MAX_TEXT_CHARS` and preserve old/new filename attribution in `detail` + flat `{"error_code", "detail"}` body.
   - Verify early stop: 20-page PDF exceeding limit on page 2 never extracts pages 3..20.
3. **Real Resource & Cache Eviction Audit (`SEC-1`, `SEC-4`, `N-A1`):**
   - Verify `_close_page(page)` calls `page.close()` inside `finally:` on every page in BOTH `read_page_texts` and `read_page_layouts`.
   - Independently run `pytest -v -p no:cacheprovider tests/test_pdf_streaming_limit.py` (in `C:\Users\Admin\contract-diff-sec15a`) confirming real `page.get_textmap.cache_info().currsize == 0` BEFORE `pdf.close()` exits AND live retained memory `< 1 MiB` at 25 unpadded pages!
   - Verify no regression on `tests/test_comparison_service.py`, `tests/test_layout_cleaner.py`, `tests/test_process_isolation.py`, `tests/test_structured_comparison.py`, and Phase A compatibility (`14/14` vs `4cb6259`).
4. **Isolation & Clean-Merge Check:**
   - Verify `git -C C:\Users\Admin\contract-diff-sec15a status --short` lists ONLY the 4 allowed files, zero file overlap with H3a8's changed files, and `C:\Users\Admin\contract-diff` (demo + frozen pilot `output/`) remains 100% untouched.

---

## 3. Required Output Format (`.orchestration/reviews/H3a8-SEC15A-R-codex.md`)
Write `.orchestration/reviews/H3a8-SEC15A-R-codex.md` containing:
1. **Top-Level Separate Verdicts (clearly separated for independent commits & Quality Gates!):**
   - `VERDICT_H3A8: APPROVED` or `VERDICT_H3A8: CHANGES_REQUIRED`
   - `VERDICT_SEC15A: APPROVED` or `VERDICT_SEC15A: CHANGES_REQUIRED`
2. **Verified SHA-256 Tables** for BOTH H3a8 and SEC-F15.2-A.
3. **Part 1 (H3a8) Closure Table (`H7-B1`, `H7-B2`, `H7-B3`, `H7-N1`)** + independent adversarial probe results + executed commands/results.
4. **Part 2 (SEC-F15.2-A) Verification Table** (streaming boundaries, all 3 routes, early stop, `page.close()` `currsize==0` & live `< 1 MiB`, error contract, clean-merge isolation) + executed commands/results.
5. **Any New Blocking or Non-Blocking Findings** (classified clearly per task).
6. End with the exact sentinel line: `AEDD-DONE`
