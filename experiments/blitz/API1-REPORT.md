# API Additive Part 1 — Implementation & Verification Report

Status: **CANDIDATE READY FOR REVIEW** (do not treat as approved; owner/independent review required).

## 1. Environment, Scope & Guardrails (`VERIFIED`)

- **Repository / Branch (`VERIFIED`)**: `/home/truien/contract-diff-api` on branch `aedd/api-additive` from commit `8c8c718`.
- **Command Denial Log (`VERIFIED`)**: **0 commands denied** during execution. Note: running `/home/truien/contract-diff/.venv/bin/pytest` directly without `-m` exited with `ModuleNotFoundError: No module named 'app'` due to Python's default `sys.path[0]`, whereas `/home/truien/contract-diff/.venv/bin/python -m pytest ...` succeeded cleanly with `cwd` on `sys.path`.
- **Holdout Isolation (`VERIFIED`)**: Blind holdout pairs `25`–`48` were never opened, listed, or inspected. All rule design and diagnostics used only DEV pairs (`01`–`24` and `49`–`60`) and synthetic unit fixtures; `run_eval.py` was invoked exclusively with `--aggregate-holdout`.
- **Rejected Candidate Non-Reuse (`VERIFIED`)**: Commit `abe7447` (`aedd/edge-col-guard-rejected`) was never checked out, viewed, or copied; no column-unpairing or crossing rule is used.
- **Files Written (Allow-List Check, `VERIFIED`)**:
  - `app/services/document_service.py`
  - `app/services/comparison_service.py`
  - `app/services/structured_comparison_service.py`
  - `app/engines/table_diff.py`
  - `app/schemas/alignment.py`
  - `tests/test_api_additive.py`
  - `tests/test_column_counterexamples.py`
  - `docs/API-ADDITIVE.md`
  - `experiments/blitz/API1-REPORT.md`
  - `experiments/blitz/results/api1-before.md`, `experiments/blitz/results/api1-before.json`
  - `experiments/blitz/results/api1-after.md`, `experiments/blitz/results/api1-after.json`

---

## 2. Summary of Changes (`VERIFIED`)

### Part (A): Optional `side` on Upload Errors
- **`app/services/document_service.py` (`VERIFIED`)**:
  - `http_error(status_code, error_code, detail, side=None)` adds `"side": side` to the flat error body (`{"error_code", "detail", "side"}`) only when `side in ("old", "new")`, omitting `"side"` otherwise.
  - `validate_pdf_stream(filename, file_stream, side=None)` and `document_error(filename, error, side=None)` forward `side` to `http_error`.
  - `extract_document` (single-file `/api/v1/documents/extract`) keeps `side=None`.
- **`app/services/comparison_service.py` (`VERIFIED`)**:
  - `compare_document` (`/api/v1/comparisons/pdf`) passes `side="old"` then `side="new"` to `validate_pdf_stream` and forwards `error.side` to `document_error`.
  - `compare_text` (`/api/v1/comparisons/text`) keeps `side=None`.
- **`app/services/structured_comparison_service.py` (`VERIFIED`)**:
  - `compare_structured_document` (`/api/v1/comparisons/structured/pdf`) passes `side="old"` then `side="new"` to `validate_pdf_stream` and `sided=True` to `run_structured`, forwarding `error.side` on both `DOCUMENT_ERRORS` and sided `ALIGNMENT_ERRORS` (`StructureTooLargeError`) while omitting `side` when `error.side is None` (`AlignmentBudgetError`, `AlignmentResultTooLargeError`).
  - `compare_structured_text` (`/api/v1/comparisons/structured/text`) passes `sided=False` so text endpoints never emit `side` while preserving `detail` text (`"new: structure exceeds ..."`).
- **OpenAPI / Error Schema Check (`VERIFIED`)**:
  - Inspected `app/schemas/*.py`, `app/api/routes/*.py`, and `app/main.py`: no custom OpenAPI HTTP error schema exists in the codebase (`SemanticStageError` in `app/schemas/alignment.py` is an in-body HTTP 200 field). Routes `app/api/routes/{structured,comparisons,documents}.py` therefore required no edits.

### Part (B): Safe Column Pairing + `COLUMN_ALIGNMENT_AMBIGUOUS`
- **`app/engines/table_diff.py` (`VERIFIED`)**:
  - Preserved all existing column pairings in `_align_columns` (via `_align_columns_with_meta`, which also records `(old_col, new_col)` pairs matched in Pass 1 / Pass 1b by header label).
  - Added `_is_header_only_ambiguous_column` with named constants (`_COL_EVIDENCE_SAMPLE_LIMIT = 32`, `_COL_NUMERIC_VALUE_RATIO = 0.50`, `_COL_TOKEN_SIMILARITY_MIN = 0.50`):
    - Extracts distinct normalized non-placeholder cell values strictly in row-index order (`_distinct_col_values_in_order`), ignoring blanks, non-alphanumeric placeholders (`-`, `—`, `...`), and standard null markers (`N/A`, `NA`, `N.A.`, `None`, `Null`, `Nil`, `TBD`, `TBA`).
    - Emits `COLUMN_ALIGNMENT_AMBIGUOUS` (with `review_priority >= "HIGH"` and `needs_review = True`) when both sides are populated, not consecutive ordinals, not non-generic pure-numeric value columns, and share neither an exact cell value nor `>= 0.50` token similarity across the first 32 index-ordered distinct values.
  - Added `_is_non_identifying_header` inspecting both the full header and the leaf after `"/"` (`"Parent / Leaf"`), used in both `_classify_identifying_cols` and `_is_header_only_ambiguous_column` so merged headers like `"Giao hàng / Ghi chú"` do not bypass generic-header treatment.
- **`app/schemas/alignment.py` (`VERIFIED`)**:
  - Imported `COLUMN_ALIGNMENT_AMBIGUOUS` and `TABLE_REVIEW_WARNING_CODES` from `app.engines.table_diff`.
  - Added `TableDiffResult.check_review_warnings` (`needs_review` required when any `TABLE_REVIEW_WARNING_CODES` entry is present) and `validate_pair` propagation check (`COLUMN_ALIGNMENT_AMBIGUOUS` on `table_diffs` must appear in owning `AlignedPair.warnings` and `AlignedPair.review_reasons` when `semantic_stage` is `COMPLETE`).

---

## 3. Test Verification (`VERIFIED`)

1. **Test-First Red Phase (`VERIFIED`)**:
   - Before editing `app/`, `tests/test_api_additive.py` (`9 failed`) and `tests/test_column_counterexamples.py` (`7 failed`) were executed against `8c8c718` and failed at the expected missing `side` and missing `COLUMN_ALIGNMENT_AMBIGUOUS` assertions.
2. **Focused New Test Suites (`VERIFIED`)**:
   - `tests/test_api_additive.py`: **`10 passed`** — covers `http_error` unit cases, stream `400`/`413` (`old`, `new`, both-invalid -> `old`), worker `DOCUMENT_ERRORS` (`400`, `422`), structured PDF `STRUCTURE_TOO_LARGE` (`side="old"`/`"new"`) vs pair-level `ALIGNMENT_BUDGET_EXCEEDED` (no `side`), single-file `/documents/extract` (no `side`), text endpoints including sided worker `STRUCTURE_TOO_LARGE` (no `side`), worker `503`/`504`/`500` (no `side`), success shape parity, and legacy client compatibility.
   - `tests/test_column_counterexamples.py`: **`8 passed`** — covers all 7 required counterexamples:
     - (1) Adjacent `Mã`/`ĐVT` swap with in-place rewritten `Ghi chú`: edits stay visible on `MODIFIED` rows + `COLUMN_ALIGNMENT_AMBIGUOUS`.
     - (2) Two fully rewritten text columns swapped: all 4 cell edits stay visible + `COLUMN_ALIGNMENT_AMBIGUOUS`.
     - (3) Shared `'N/A'` placeholder in unrelated `'Notes'` column: `COLUMN_ALIGNMENT_AMBIGUOUS` still fires (and control with real shared note suppresses it).
     - (4) Merged header `'Giao hàng / Ghi chú'` (2-row grouped and explicit slash): does not bypass `non_id_cols` or `COLUMN_ALIGNMENT_AMBIGUOUS`.
     - (5) Blank template column next to rewritten column across reorder: no column split, edits stay visible.
     - (6) Subprocess determinism across `PYTHONHASHSEED=1,2,3` with 64 distinct values (`none`, `in_sample` at index 5, `past_sample` at index 50): byte-identical serialized JSON across all seeds.
     - (7) Dev5 pair `57-xoa-cot-them-cot-cung-tieu-de`: paired `Ghi chú` `(2, 5)` keeps all 5 row cell changes visible and carries `COLUMN_ALIGNMENT_AMBIGUOUS`.
     - (8) Schema validation invariants for `COLUMN_ALIGNMENT_AMBIGUOUS`.
3. **Phase A Snapshot Compatibility (`VERIFIED`)**:
   - `experiments/check_phase_a_compat.py --revision 8c8c718`: **`14/14` matched** (status code and response SHA-256 identical).
4. **Full Pytest Suite (`VERIFIED`)**:
   - Command: `/home/truien/contract-diff/.venv/bin/python -m pytest -q` (after `-q -x`).
   - Result: **`1,957 passed, 5 skipped, 1 failed`**.
   - **Single Expected Contract-Test Failure (`VERIFIED`)**: `tests/test_pdf_dos_hardening.py:500` (`test_compare_and_structured_pdf_routes_return_422_with_side_attribution`) asserts `set(data.keys()) == {"error_code", "detail"}` when posting `evil_new.pdf` to `/api/v1/comparisons/pdf` and `/api/v1/comparisons/structured/pdf`. Because Part (A) adds `"side": "new"` on sided pair-PDF `PDF_RESOURCE_LIMIT_EXCEEDED` errors, `set(data.keys())` is now `{"error_code", "detail", "side"}` (as anticipated in `ERROR-SIDE-DESIGN.md`: *"contract tests that compare the full error body need the key added"*). `tests/test_pdf_dos_hardening.py` was left untouched because it is outside the write allow-list.

---

## 4. Benchmark Evaluation: `api1-before` vs `api1-after` (`VERIFIED`)

Command (`scorer_version = 2`, `--aggregate-holdout`):
```sh
/home/truien/contract-diff/.venv/bin/python experiments/blitz/run_eval.py --tree /home/truien/contract-diff-api --label api1-{before,after} --scorer-version 2 --aggregate-holdout
```

### Aggregate Metrics (`VERIFIED`)

| Split | Metric | `api1-before` (`8c8c718`) | `api1-after` | Delta |
| --- | --- | ---: | ---: | ---: |
| `dev` (36 pairs: `01`–`24`, `49`–`60`) | Precision | `0.949836` | `0.949836` | `0.000000` |
| `dev` (36 pairs: `01`–`24`, `49`–`60`) | Recall | `0.924628` | `0.924628` | `0.000000` |
| `dev` (36 pairs: `01`–`24`, `49`–`60`) | F1 | `0.937063` | `0.937063` | `0.000000` |
| `holdout` (aggregate guard only) | Precision | `0.885621` | `0.885621` | `0.000000` |
| `holdout` (aggregate guard only) | Recall | `0.615210` | `0.615210` | `0.000000` |
| `holdout` (aggregate guard only) | F1 | `0.726055` | `0.726055` | `0.000000` |

### Per-DEV-Pair Comparison & Ambiguity Emission (`VERIFIED`)

- **Per-pair score regressions across all 36 DEV pairs (`VERIFIED`)**: **`0` worsened, `0` changed** across `tables`, `rows`, `columns`, `cells`, and `pass` verdicts (`19/36` strict PASS before and after).
- **DEV pairs emitting `COLUMN_ALIGNMENT_AMBIGUOUS` (`VERIFIED`)**:
  - `57-xoa-cot-them-cot-cung-tieu-de`: Emits `COLUMN_ALIGNMENT_AMBIGUOUS` on the header-only paired `Ghi chú` column `(old_col=2, new_col=5)` while retaining all 5 row cell diffs (`VERIFIED`).
  - `23-khanh-hoa-chao-gia`: Emits `COLUMN_ALIGNMENT_AMBIGUOUS` where columns in a replaced bid schedule pair only by header label with disjoint body rows (`VERIFIED`).
  - All other `34/36` DEV pairs: `0` `COLUMN_ALIGNMENT_AMBIGUOUS` warnings emitted (`VERIFIED`).
- **Downstream UI Usage (`HYPOTHESIS`)**: Surfacing `side` directly on upload form fields and rendering a dedicated banner/badge for `COLUMN_ALIGNMENT_AMBIGUOUS` in the frontend will eliminate filename-normalization heuristics and alert reviewers when header-matched columns share no body support.
