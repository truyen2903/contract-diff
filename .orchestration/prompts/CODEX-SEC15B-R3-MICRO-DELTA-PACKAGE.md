# OpenAI Codex Micro-Delta Gate 6 Re-Review Package (R3) — `SEC-F15.2-B` ONLY (`SEC-B2` Lexical Pre-Scan)

- **Status:** `READY_FOR_MICRO_DELTA_GATE6_RE_REVIEW` (`DEC-DELTA-REVIEW-20261201`)
- **Date:** `2026-12-02`
- **Execution Mode:** `MODE_B = MANUAL_HANDOFF`
- **Prior Review Report:** `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\SEC15B-M2-R2-codex.md`
  - **`M2` (`P2.a`):** ALREADY `VERDICT_M2: APPROVED` (now committed & integrated onto `aedd/integration` as `5c4f88b90844f1c694f3ea5a88a786df366486f7` — **DO NOT re-review `M2`**).
  - **`SEC-B1`:** ALREADY `CLOSED` in R2 (`app/core/worker.py` is **100% byte-identical** to R2).
  - **SOLE OPEN ITEM:** **`SEC-B2`** (valid PDF punctuated Name false rejection in `_fast_prescan_stream_ops`).

---

## 0. Scope, Delta Governance & Strict Write Boundary
- **Reviewer:** OpenAI Codex (independent of Antigravity, who implemented the R3 fix).
- **Micro-Delta Scope (`DEC-DELTA-REVIEW-20261201`):** Audit **ONLY** the 2 files modified since R2 (`app/extractors/pdf_extractor.py` and `tests/test_pdf_dos_hardening.py`) to verify closure of **`SEC-B2`** (`_FAST_OP_TOKEN_RE` / `_fast_prescan_count_ops` / `_fast_prescan_stream_ops`) and confirm the other 6 `SEC-F15.2-B` files remain byte-identical to R2.
- **Worktree Under Review:** `C:\Users\Admin\contract-diff-aedd`, branch `aedd/sec-f15-2b` (off `07d9d2d2d7b6b5b1e3d467c5208dbfc512603553`).
- **Authoritative Locked Spec:** `C:\Users\Admin\contract-diff-aedd\.orchestration\specs\SEC-F15-2B-pdf-dos-hardening-spec.md` (`e7c052d74c80`, plus `I-SB-1`, `I-SB-2`, `I-SB-3`).
- **STRICT WRITE BOUNDARY:** Do **NOT** edit any source file, test file, spec, git index, or commit. Do **NOT** invoke external agents. Write **ONLY**:
  `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\SEC15B-R3-codex.md`

---

## 1. Exact Root Cause & R3 Fix (`SEC-B2`)
- **R2 Root Cause:** The previous `_FAST_OP_SCAN_RE` used `rb"/[A-Za-z0-9#._+\-]+"`, which stopped prematurely on valid PDF Name punctuation characters (e.g., `:`, `!`, `$`, `;`, `=`, `?`, `@`, `'`, `"`, `,`, `~`, `|`, `\`), causing the keyword group to miscount substrings of a single valid PDF Name literal as separate operators. In addition, it did not track container nesting (`[...]` / `<<...>>` / `{...}`) or verify contiguous byte coverage.
- **R3 Fix (`app/extractors/pdf_extractor.py`):**
  - Replaced `_FAST_OP_SCAN_RE` with an **exact contiguous lexical matcher** `_FAST_OP_TOKEN_RE` (`re.DOTALL`) derived directly from `pdfminer.psparser.PSBaseParser` / `PSStackParser`:
    - Exact PDF Name literal `rb"/[^/%\[\]()<>{}\s]*"` matching `PSBaseParser._parse_literal` + `_parse_literal_hex` verbatim across all valid name punctuation and `#XX` hex escapes.
    - Explicit delimiter stack (`<<`→`>>`, `[`→`]`, `{`→`}`) so keywords inside arrays/dicts/procs (`stack` non-empty) are NEVER counted as top-level `PSKeyword` operators, and any mismatched/unclosed delimiter immediately returns `None` (defers to exact bounded `PDFContentParser`).
    - Multi-stream boundary guard: if `len(chunks) > 1` and any non-final stream does not end on whitespace (`" \t\r\n\x0c"`), returns `None` (defers cleanly to `PDFContentParser` so stream-boundary token joining cannot diverge).
    - Catch-all final `rb"(.)"` group: ANY construct outside the verified simple subset (nested `(`, unclosed `<`, inline image `BI`/`ID`/`EI`, stray `#`, unrecognized byte) immediately returns `None` and defers to the exact bounded `PDFContentParser` loop.
    - Exposed `_fast_prescan_count_ops(chunks, *, stop_at=None)` for direct differential testing against `PDFContentParser`.
- **R3 Regressions (`tests/test_pdf_dos_hardening.py`):**
  - Added `test_sec_b2_prescan_valid_punctuated_pdf_name_and_lexical_equivalence`:
    1. Valid 1-page PDF with `> 200 KB` punctuated PDF Name `/a:a:a:...` + `/F!a:b$c;d=e?f@g'h"i,j~k|m\n#20#2F##z` and only 7 actual ops → verified `extract_pdf()`, `POST /api/v1/documents/extract`, and `POST /api/v1/comparisons/structured/pdf` all return **HTTP `200`** with exact text (`1.931s`).
    2. Container-nested keywords (`[` + `re n × 55,000` + `]`) count `0` top-level ops.
    3. Exhaustive `256 × 6 = 1,536` byte-position tests + `1,000`-case randomized differential fuzz against `pdfminer.pdfinterp.PDFContentParser`: **0 discrepancies** whenever pre-scan does not defer.
  - Inlined self-contained `_build_near_limit_contract_pdf()` directly into `tests/test_pdf_dos_hardening.py` so `test_sec_b2_valid_near_500k_structured_pdf_passes_http_200_under_production_limits` runs unconditionally (`0 skipped`) in every checkout/worktree.

---

## 2. Exact Artifact Identity (R3 Verified SHA-256 Hashes — `C:\Users\Admin\contract-diff-aedd`)

| File | R3 Delta? | SHA-256 |
|---|---|---|
| `app/core/config.py` | Unchanged vs R2 | `5613e3af094af8024c1afafebbd304124f320ac70d5e1e6c9a90ebed27b74c27` |
| `app/core/jobs.py` | Unchanged vs R2 | `13656e9afa440b2a1544a728c0bace254d184d807231fbe4e56ce0e9ecd5f064` |
| `app/core/worker.py` | Unchanged vs R2 (`SEC-B1 CLOSED`) | `76c862df5c4fc64847f2546ad2cb2470c8672648923c39fe1e73c0a2f1b756bf` |
| `app/extractors/pdf_extractor.py` | **CHANGED (SEC-B2 R3)** | `a9e19e982fe8a70268f57eb2a1457a5cb6bd7cb31b1b62c8442a81ba11600d5e` |
| `app/services/comparison_service.py` | Unchanged vs R2 | `aa6c9a0c9c3c747f19abffab27a80ec1cd86b998d5048c029d1d2c125fe07746` |
| `app/services/document_service.py` | Unchanged vs R2 | `7003f671ac1412d6bb0c068bc055b86be4019e57bfca77a0773f63d67314f425` |
| `app/services/structured_comparison_service.py` | Unchanged vs R2 | `8a444c752add3b80eccba6119ec306a030b42263ce99009b064dc310c699d147` |
| `tests/test_pdf_dos_hardening.py` | **CHANGED (SEC-B2 R3)** | `50907650ecc2fce9bb3871218019b065f2af021946cffe006dba8523f250392d` |
| `.orchestration/repro/calibrate_sec15b_memory.py` | Unchanged vs R2 | `733c0b333246c007909fdd9570a272411ba8902921fcdd1abeb5ccdff0cf9007` |
| `.orchestration/runs/sec-f15-2b-calibration.json` | R2 Bound Calibration (unchanged prod limits) | `c321dd4ecac1fe170d43255c8552cfa94b80e9aca290ed0398c852a9edb25fb4` |
| `.orchestration/runs/after-sec15b-r3-verify.json` | **NEW (R3)** | `a63a01da4f4250c1c1470fae8c22713f45dfe874759f0c09d6e9aeddf03e0d65` |

---

## 3. Orchestrator R3 Verification Evidence (Honest RAM-Gate Disclosure)
- **Targeted SEC/PDF/Isolation/Safety Regression (`C:\Users\Admin\contract-diff-aedd`):** **`114 passed, 0 failed, 0 skipped`** (`100.50s` — `test_pdf_dos_hardening.py` `20/20`, `test_pdf_streaming_limit.py` `8/8`, `test_comparison_service.py` `37/37`, `test_process_isolation.py` `33/33`, `test_safety_invariants.py` `16/16`).
- **Differential Lexical Fuzz (standalone):** `15,000` random 1- and 2-stream PDF payloads (`10,006` non-deferred) + `1,536` exhaustive byte-position checks (`0x00..0xFF` × 6 contexts): **`0` mismatches** against `PDFContentParser`.
- **Phase A API Compat vs true base `--revision 07d9d2d`:** **`14/14` exact SHA-256 match**.
- **AEDD Harness `--repeat 3`:** `27/27` expected pre-M6 outcomes, `27/27` deterministic (`runs/after-sec15b-r3-verify.json`).
- **Patch Compatibility with Approved `M2` (`5c4f88b`):** binary `git diff 07d9d2d..5c4f88b` passes `git apply --check` (`exit 0`) cleanly on R3 `SEC-F15.2-B`.
- **Honest RAM-Gate Disclosure:** Host `AvailPhys` was `4.67–4.79 GiB < 8.0 GiB` (`MIN_AVAILABLE_RAM_GIB = 8`) during R3 verification, so the heavy full `1,515`-test backend suite and full `calibrate_sec15b_memory.py` rerun were NOT executed under the RAM gate (all `114` PDF/worker/safety tests, including the live `2 × 94p` HTTP `200` test and all `< 2.0s` operator-bomb tests, ran and passed; the full combined post-integration regression will run at `AvailPhys >= 8.0 GiB` before demo fast-forward).

---

## 4. Required Output Format & Exact Verdict Line
Write your micro-delta review report ONLY to:
`C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\SEC15B-R3-codex.md`

Include:
1. Verification of the 11 SHA-256 bindings above (confirming 9 files unchanged vs R2 and exact hashes of the 2 changed R3 files).
2. Explicit closure status (`CLOSED` / `OPEN`) for **`SEC-B2`** with independent verification of valid punctuated PDF names and operator-bomb containment.
3. Exact standalone verdict line:
   - `VERDICT_SEC15B: APPROVED` (or `CHANGES_REQUIRED`)
4. End the file with `AEDD-DONE`.
