# Claude Code Focused Revision 3 Design Re-Challenge Package

## 0. Scope, Role & Efficiency Rules
- **Your Role:** Mathematical Architect & Independent Design Challenger for **Revision 3 AEDD Specifications**.
- **DO NOT review H3a7 code:** Per `DEC-REVIEWER-H3a7-20261201`, OpenAI Codex is independently performing Gate 6 code review of H3a7 (`prompts/CODEX-H3a7-REVIEW-PACKAGE.md` → `reviews/H3a7-R-codex.md`). Do NOT duplicate H3a7 code review here.
- **DO NOT re-challenge already-approved items:** In Package #02 (`reviews/M2-M9-rechallenge-claude.md`), you ALREADY verified and approved:
  - F-19 quantized $L_2^2$ (`0/370` layouts & `0/194,040` tie matrices)
  - Fenwick LIS tie-breaking (`0/20,000` permutations)
  - F-22 scorer bound (`MAX_TITLE_LEVENSHTEIN_WORK = 65_536`)
  - F-03A, F-10, M4 NBSP/BOM heading span, M6 Equal-Key Hash Join for empty keys, M8 ordinal `STT` exclusion, M9 raw-span NFC (`F-09`), M9 owner-marker temp sweep (`F-17`).
  - Focus **100%** of your effort on the **Revision 3 changes** resolving your Package #02 findings (`SEC-1..4`, `SDM-1..4`, `M2-1..3`, `M3-1..4`, `M4-1..3`, `M5-1..2`, `M6-1..2`, `M7-1..3`, `M8-1..3`, `M9-1..4`, `X-1..2`, `T-1`, `A-1`).
- **Workspace:** `C:\Users\Admin\contract-diff-aedd` (`aedd/integration`).
- **STRICT WRITE BOUNDARY:**
  - **DO NOT** edit any source, test, frontend, or spec file.
  - Write **ONLY** one file: `C:\Users\Admin\contract-diff-aedd\.orchestration\reviews\REV3-design-challenge-claude.md`.
  - **DO NOT** run `git commit` or touch `C:\Users\Admin\contract-diff`.

---

## 1. Exact Revision 3 Documents & SHA-256 Hashes to Review
Start with `.orchestration/specs/REVISION-3-FINDING-LEDGER.md` (`bb553dc909d7`), then inspect each revised spec against the actual repository source code (`app/...`) to verify mathematical correctness, edge-case soundness, and cross-document consistency:

| Document | SHA-256 Prefix | Findings Addressed |
|---|---|---|
| `.orchestration/specs/REVISION-3-FINDING-LEDGER.md` | `bb553dc909d7` | Complete audit trail (`H6-1..A-1`) |
| `.orchestration/specs/SEC-F15-2A-hotfix-spec.md` | `c55d2bb3ed8b` | `SEC-1`, `SEC-4` (`DEC-SEC15-SPLIT-20261201`) |
| `.orchestration/specs/SEC-F15-2B-pdf-dos-hardening-spec.md` | `b6487a440b32` | `SEC-2`, `SEC-3`, `SEC-4`, `M9-4` |
| `.orchestration/specs/SHARED-DATA-MODEL.md` | `ac0315af8545` | `SDM-1..4`, `M2-1`, `M2-2`, `X-1`, `X-2` |
| `.orchestration/specs/M2-P2a-spec.md` | `101735a7c8b1` | `M2-1`, `M2-2`, `M2-3`, `SDM-2` |
| `.orchestration/specs/M3-alignment-correctness-spec.md` | `c279fd325191` | `M3-1`, `M3-2`, `M3-3`, `M3-4`, `M2-3` |
| `.orchestration/specs/M4-Phase1-unified-doc-spec.md` | `a9e36a1ce070` | `M4-1`, `M4-2`, `M4-3`, `H6-7` |
| `.orchestration/specs/M5-Phase3-router-spec.md` | `410607be2a66` | `M5-1`, `M5-2`, `X-2` |
| `.orchestration/specs/M6-Phase4-pruning-scalability-spec.md` | `2024aecc737c` | `M6-1`, `M6-2` |
| `.orchestration/specs/M7-Phase5-relationship-recovery-spec.md` | `347b807d111c` | `M7-1`, `M7-2`, `M7-3`, `SDM-3` |
| `.orchestration/specs/M8-Phase6-table-diff-spec.md` | `bf90fad63bcf` | `M8-1`, `M8-2`, `M8-3` |
| `.orchestration/specs/M9-Phase7-hardening-spec.md` | `e7f55118386e` | `M9-1`, `M9-2`, `M9-3`, `M9-4` |
| `.orchestration/specs/TRACEABILITY-MATRIX.md` | `821945275506` | `T-1` |
| `.orchestration/specs/ALGORITHM-RESEARCH.md` | `74eb087e8415` | `A-1` |

Note: `specs/SEC-F15-2-pdf-hotfix-spec.md` has been replaced by a superseding redirect stub pointing to `A` and `B`.

---

## 2. Specific High-Priority Mathematical & Engineering Challenges to Stress-Test

Please actively try to construct concrete counterexamples against these specific Revision 3 designs:

1. **`SEC-F15.2-A` & `SEC-F15.2-B` (`SEC-1..4`, `M9-4`):**
   - Verify against installed `pdfplumber 0.11.10` and `pdfminer.six 20260107` that `page.close()` truly clears both `flush_cache()` and `get_textmap.cache_clear()` without breaking subsequent pages on the same `pdfplumber.PDF` instance.
   - Challenge `SEC-F15.2-B` V1–V4 caps (FlateDecode streaming `zlib.decompressobj` 32/64 MiB, ToUnicode `len(font.to_unichr(cid))` cap, vector/rect op cap 25k/100k, calibrated OS worker RAM cap): can a PDF craft another cheap bomb (e.g., XObject Do recursion, inline images `BI..EI`, Type3 fonts, deeply nested `q/Q` or malformed xref) that still slips past V1–V4 before the worker RAM cap catches it? Is the empirical calibration rule for valid 500k PDFs unambiguous and testable?
2. **`SHARED-DATA-MODEL.md` & `M2` (`SDM-1..4`, `M2-1..3`, `X-1..2`):**
   - Check all 8 `SDM-1` relation invariants for contradictions or over-constraint (e.g., can a valid `MANY_TO_MANY_RESTRUCTURE` or `PARAGRAPH_MOVE` + `TABLE_ROW_MOVE` in the same document accidentally violate span-claim exclusivity or `paired_with_index`?).
   - Check `SDM-2`: compare exact budget field names against `app/engines/alignment_budget.py:24-33` and check the wire-exact `@model_serializer` strategy with FastAPI (`app/api/routes/structured.py`) — does FastAPI's `response_model` or `jsonable_encoder` re-expand omitted fields if not handled carefully?
   - Check `M2-1`/`M2-2` 7-row `category ↔ change_types` truth table and `M2-3` `FORMAT_CHANGED` safety guard against `b3-v1` backward compatibility and frozen `b3-v2` core (`SDM-4`).
3. **`M3` Single-Pass Unified F-02 Recovery (`M3-1..4`):**
   - **Critical mathematical stress-test:** Run a small Python script (in memory, no repo files left behind) testing the single-pass quantized $L_2^2$ recovery objective with `alpha_rec = 0.25` across adversarial 2×2 and 3×3 score matrices!
   - Does `alpha_rec = 0.25` handle:
     - `0.59 + 0.59` vs `0.61` (your M3-1 counterexample)?
     - `0.40 + 0.40` vs `0.70` (cross-parent strong move vs two weak locals)?
     - `audit_p02 F-02` (`0.4241`)?
     - Any new adversarial matrix where a weak same-parent pair + another pair beats a legitimately superior cross-parent pair, or vice versa?
   - Challenge `M3-2` boilerplate-stripped distinctive IDF (`>= 0.25` + `>= 2` distinctive words + `>= 1` above `median_idf`) and severity floor `>= HIGH` when `lex < 0.50`: can boilerplate still leak through, or does it reject valid heavily edited clauses (like `audit_p02 F-02`)?
   - Challenge `M3-3` `_extract_clause_phrase` regex on `TP.`, `Q.`, `P.`, `TNHH.`, decimals, and numbered sub-clauses (`Điều 1.2`).
4. **`M4` (`M4-1..3`):**
   - Verify `line_index`-gap `paragraph_boundaries` against `app/parsers/contract_parser.py:360-420` (including when headers/footers are stripped between lines!).
   - Verify span-only `TableGridCell` + `table_grids: list[TableGrid]` + `MAX_PARSE_TABLE_CELLS = 4_000` + 4-rule heading precedence.
5. **`M5` (`M5-1..2`):**
   - Verify the 5-class route taxonomy (`EXACT_FAST_PATH` for `<= 1` node vs `CERTIFIED_SHORTCUT` documenting `alternatives=[]` while preserving warnings/reviews/priorities) and wrap-invariant `PARAGRAPH_MOVE`.
6. **`M6` (`M6-1..2`):**
   - Verify the plain-sum `char_features` + word-bearing boundary bigram algebraic identity directly against `app/engines/similarity.py:38-55` (run a quick randomized Python test if helpful!).
   - Verify the restated 3-condition E5 title-skip rule + lazy `recover()` recompute preserves exact assignment and top-2 `alternatives()`.
7. **`M7` (`M7-1..3`, `SDM-3`):**
   - Challenge the boilerplate-stripped IDF + post-prefix tail conflict gate (`< 0.25` overlap), the unified Stage 3 TF-IDF corpus + `s_nbr = 0.0`, and relation-aware verbatim-span reclassification (`SPLIT_MOVED_UNCHANGED` vs altered `CRITICAL` split): can an adversarial split smuggle a polarity or monetary edit inside a "verbatim" span?
8. **`M8` (`M8-1..3`):**
   - Challenge span-excluded row-level B3 (`exclude_spans`), localized per-table fair-share budget + `table_status = "INCOMPLETE_BUDGET"`, numeric/money key exclusion + `agree == 0` refusal, and added/deleted row safety in in-article tables.
9. **`M9` (`M9-1..4`):**
   - Verify `diff_words_with_meta` forcing `DIFF_SEGMENT_APPROXIMATED` + `needs_review=True` + `processing_status="PARTIAL"` and removal of `compact_alignment.py:101-104` product gate; check Patience/SequenceMatcher calibration (`non_stop_max_freq <= 32`, `max_any_freq <= 64`, step caps `500k/2M`); verify `F-20` symmetric 1D DP objective tuple preserves non-crossing under prefix inserts AND strict reversal invariance (`0` asymmetries).
10. **`TRACEABILITY-MATRIX.md` & `ALGORITHM-RESEARCH.md` (`T-1`, `A-1`):**
    - Check epistemic honesty (`[Proven]` / `[Measured]` / `[Design assumption]` tags), accurate evidence citations, and zero overstated statuses.

---

## 3. Required Output Format (`.orchestration/reviews/REV3-design-challenge-claude.md`)
Write `.orchestration/reviews/REV3-design-challenge-claude.md` containing:
1. **Per-Document Verdict Table:** `SEC-F15.2-A`, `SEC-F15.2-B`, `SHARED-DATA-MODEL`, `M2`, `M3`, `M4`, `M5`, `M6`, `M7`, `M8`, `M9`, `TRACEABILITY-MATRIX`, `ALGORITHM-RESEARCH` — each marked **`APPROVED`** or **`CHANGES_REQUIRED`** (and clearly note if any milestone is ready to implement immediately while another needs a tiny tweak).
2. **Package #02 Finding Resolution Table (`SEC-1..A-1`):** Mark each finding **`CLOSED`** (for spec readiness) or **`REMAINING`** with concrete counterexample.
3. **New Blocking / Non-Blocking Findings (if any):** Exact spec section, mathematical/code counterexample, and minimal fix required.
4. **Verification Scripts Run (if any):** Brief record of any Python checks executed against source code.
5. End the file with the exact sentinel line: `AEDD-DONE`
