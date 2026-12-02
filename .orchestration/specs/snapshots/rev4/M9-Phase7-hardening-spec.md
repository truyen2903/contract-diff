# Technical Specification — Milestone 9 (`P7-HARDENING`, Revision 3): Fallback-Safe Anchor-Guided Diff, Security & Production Hardening

- **Phase:** AEDD Phase 7 (depends on `M8` AND `SEC-F15.2-B` per `SHARED-DATA-MODEL.md §5`)
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 3) & Formal Safety Invariants `S1`–`S7`
- **Already Verified Sound by Claude:** `F-09` raw-span NFC comparison (`M9-2` rev 1), `F-17` owner-marker safe temp sweep (`M9-3` rev 1), `F-18` `safe_filename`, `F-13` `StructuralTree` parent map, `F-23.3` single parent-side validation.
- **Revision 3 Fixes:** Resolves Claude Package #02 findings **`M9-1` (CRITICAL)**, **`M9-2` (HIGH)**, **`M9-3` (MEDIUM)**, **`M9-4` (MEDIUM)**, and User Directive §12 (*Fallback Safety*)
- **Author:** Antigravity (Master Orchestrator) — Revision 3
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)

---

## 1. `F-16` Redesign — Fallback-Safe Anchor-Guided Local Diff & Removal of Structured Product Gate (Resolves `M9-1` CRITICAL, `M9-2` HIGH, Invariant S3)

### 1.1 Why Revision 2 Failed (`M9-1` & `M9-2`)
1. **Silent Negation-Swap Loss Under Coarse Fallback (`M9-1`):** On `A không được bán còn B được thuê → A được bán còn B không được thuê`, fine opcodes flag `UNEXPLAINED_NEGATION_CHANGE`, while a single coarse `replace` opcode sees identical ordered negation lists `[("không", "được")] == [("không", "được")]` and stays **SILENT**!
2. **Overlooked Structured Product Gate & Over-Aggressive Frequency Trigger (`M9-2`):** `compact_alignment.py:101-104` still rejected `product > MAX_DIFF_PAIR_WORK` BEFORE calling `diff_words`, so a 3,000-token valid clause with 1 edit still returned HTTP 422! And `max_freq > 16` fires on normal Vietnamese stopwords (`của`, `bên`, `hợp`) in ordinary few-hundred-token gaps!

### 1.2 Exact Fallback-Safe Algorithm (`app/engines/text_diff.py` + `app/engines/compact_alignment.py`)
1. **API returning explicit approximation metadata (`M9-1`):**
   - Implement `diff_words_with_meta(old_text, new_text, *, max_gap_steps=500_000, max_total_steps=2_000_000) -> tuple[list[dict], bool]` returning `(changes, approximated)`.
   - Keep `diff_words(old_text, new_text) -> list[dict]` as thin wrapper returning `diff_words_with_meta(...)[0]` for backward compatibility.
2. **Algorithm (strictly bounded, high quality on real prose):**
   - **Step 1 — Common Prefix & Suffix Trim ($O(\min(n, m))$):** Immediately trims a 20,000-token (or 3,000-token structured) single-edit contract down to a tiny local edit slice!
   - **Step 2 — Recursive Patience Unique-Token Anchor Splitting ($O(n + m + A \log A)$):** Split remaining tokens on LIS of unique tokens occurring once on each side (recursing up to depth 4 on newly exposed unique anchors inside sub-gaps — handles real Vietnamese clauses even when stopwords repeat > 16 times!).
   - **Step 3 — Local Gap Diff (calibrated trigger `M9-2`):**
     - Compute `non_stop_max_freq` (max token frequency excluding high-frequency Vietnamese function words, OR overall max frequency if `la * lb > 20_000`).
     - If `la * lb <= 20_000` AND `non_stop_max_freq <= 32` AND `max_any_freq <= 64`: use `SequenceMatcher(None, ga, gb, autojunk=False)` (preserves 100% `14/14` Phase A compat and high opcode quality on real prose!).
     - Else: run **step-capped Myers SES** (`max_gap_steps = 500_000`, cumulative `max_total_steps = 2_000_000`).
     - **Coarse Fallback ONLY when step cap is actually hit:** emit a single valid `replace` opcode for that gap AND set **`approximated = True`**!
3. **Hard Safety Invariant S3 Enforcement on `approximated == True` (`M9-1` CRITICAL):**
   - **Structured path (`compact_alignment.py`):**
     - **Remove** the pre-diff `product > config.MAX_DIFF_PAIR_WORK` rejection (`compact_alignment.py:101-104`) and charge actual diff steps against `budget.charge("diff_total", steps_used, "local diff")` (`M9-2`!).
     - Whenever `approximated is True` on ANY row: **UNCONDITIONALLY add `DIFF_SEGMENT_APPROXIMATED` to `row["warnings"]` and `row["review_reasons"]` AND force `row["needs_review"] = True`**, AND set `routing_metadata.processing_status = "PARTIAL"` + `limitations` containing `"DIFF_SEGMENT_APPROXIMATED"`!
     - **Result on Claude's `M9-1` counterexample:** Even if `A không được bán còn B được thuê → A được bán còn B không được thuê` is forced through coarse fallback, `DIFF_SEGMENT_APPROXIMATED` + `needs_review = True` + `processing_status = "PARTIAL"` are **guaranteed** — NEVER silently passing as fully assessed!
   - **Phase A paths (`/api/v1/comparisons/text`, `/api/v1/comparisons/pdf`):**
     - Add optional backward-compatible boolean field `diff_approximated: bool = False` (omitted or `False` on normal non-approximated calls — verified `14/14` Phase A compat identical!) and set `needs_review = True` on PDF comparison when `diff_approximated is True`!
4. **Empirical Quality & Performance Verification (`M9-2`):**
   - **Coarse-fallback rate gate:** Assert **`0%` coarse fallback** across all 27 dev cases, all publication fixtures, a 3,000-token structured clause with 1 edit, and a 20,000-token Phase A single-edit document!
   - **Adversarial timing gate:** Measure Claude's 4 alternating-token rows (`200, 400, 800, 1,400` tokens) empirically (recording actual timings — no unproven `<0.5s` assumption before measurement!) and assert bounded completion well below 30s timeout with `approximated=True` + `needs_review=True` whenever step-capped!

---

## 2. Complete `F-20` Reversal-Invariant Entity Pairing (Resolves `M9-3` MEDIUM)

Replace BOTH loops in `app/engines/entity_delta.py` (`lines 82-92` exact-key AND `lines 96-117` changed-entity matching):
1. **Exact-Key Group Matching:** Within each exact `_key(entity)` group (`|A|, |B| <= 64`), solve exact 1D max-cardinality min-distance DP maximizing `(cardinality, -sum |p_i - q_j|)` with tie-breaker: **lexicographically smallest sorted list of symmetric per-pair keys** `tuple(sorted((min(p_i, q_j), max(p_i, q_j), min(raw_i, raw_j), max(raw_i, raw_j)) for (i, j) in M))`!
2. **Changed-Entity Matching (Preserves Type & Opcode Co-Location — Resolves `M9-3`!):**
   Partition remaining unmatched entities by `signal_type` (preserving `old[i]["signal_type"] == new[j]["signal_type"]` strictly!). Within each `signal_type` group ($p, q \le 64$):
   - Edge cost vector for pair `(i, j)` (symmetric under mirrored opcodes!):
     1. `same_opcode_penalty = 0` if `old_idx is not None and old_idx == new_idx` else `1` (preserves same-opcode priority so long-prefix insertions NEVER cross two amounts!).
     2. `opcode_dist = abs(old_idx_or_end - new_idx_or_end)`.
     3. `char_dist = abs(old[i]["char_start"] - new[j]["char_start"])`.
   - Find maximum-cardinality minimum-total-cost matching via exact Hungarian/DP with tie-breaker: **lexicographically smallest sorted list of symmetric per-pair keys** `tuple(sorted((min(p_i, q_j), max(p_i, q_j), min(raw_i, raw_j), max(raw_i, raw_j)) for (i, j) in M))`!
   - **Reversal-invariance proof:** Every objective component (`cardinality`, `same_opcode_penalty`, `opcode_dist`, `char_dist`, and sorted symmetric pair keys) is strictly invariant under `(old, new, changes) ↔ (new, old, mirrored_changes)`!

---

## 3. Remaining Phase 7 Hardening Items (Resolves `M9-4` & Master §11/§16)

1. **`F-09` Raw-Span NFC Diff:** Compare `unicodedata.normalize("NFC", tok)` while reporting original raw `(start, end)` offsets (approved by Claude).
2. **`F-17` Owner-Marker Temp Sweep:** `.contractdiff-worker.json` marker, reparse-point/symlink refusal, known-file-only deletion + `rmdir`, 3× Windows lock retry (approved by Claude).
3. **`A-N7` Combining-Mark Run Cap:** Reject consecutive combining marks `> MAX_COMBINING_MARKS_PER_CHAR = 16` in O(N) at input boundary (`HTTP 422 INVALID_TEXT_COMBINING_RUN`), eliminating `"a" + "\u0301\u0316"*40000` 13.9s NFC quadratic DoS!
4. **Worker OS Memory Cap Calibration (`M9-4`):** Delivered in `SEC-F15.2-B` (depends on `SEC-F15.2-A` `page.close()`), explicitly verified here that a maximum-size valid `500,000`-char PDF succeeds HTTP 200 under the calibrated cap!
5. **`F-18` `safe_filename`**, **`F-23.3` single parent-side validation** (`structured_comparison_service.py` trust boundary preserved), **`F-13` `StructuralTree` parent map**, **`MAX_B3_HTML_BYTES` + deferred `URL.revokeObjectURL`**, **Master §11 dependency/secret/command-injection scans**, **responsive layout check (`390px..1440px`)**, **`README.md` support matrix**, and **14-section Master Prompt §16 Final Evidence Report**.

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_production_hardening.py`:**
   - **Fallback safety (`M9-1`):** Force `A không được bán còn B được thuê → A được bán còn B không được thuê` through coarse fallback (`max_gap_steps=1`) -> asserts `DIFF_SEGMENT_APPROXIMATED`, `needs_review=True`, `processing_status="PARTIAL"`!
   - **Large structured & Phase A docs (`M9-2`):** 3,000-token structured clause with 1 edit -> HTTP 200, `approximated=False`; 20,000-token Phase A doc with 1 edit -> HTTP 200, `approximated=False`; 200/400/800/1400 alternating tokens finish well under budget; differential opcode check on real contracts + `14/14` Phase A compat.
   - **`F-20` (`M9-3`):** Long-prefix insertion before two amounts does NOT cross them + 1,000-case randomized property test asserting `0` reversal asymmetries on BOTH exact and changed entities.
   - **`F-09`**, **`F-17`** (foreign dir, junction, live worker, dead marker), **`F-18`**, **`F-13`**, **`A-N7`** (`40,000` combining marks -> 422 in `<0.5s`), **`M9-4`** (valid 500k PDF under calibrated worker RAM cap), `tests/test_safety_invariants.py` (`S1`–`S7`), dependency & secret scans, all 12 Quality Gates + Final §16 Report + Gate 6 `APPROVED`.
