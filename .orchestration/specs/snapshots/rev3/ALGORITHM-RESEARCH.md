# AEDD 17-Axis Algorithm Research & Engineering Trade-Off Evaluation (Revision 3)

- **Governing Standard:** Master Goal §11 (*Algorithm Research & Engineering Rigor*) & Claude Package #02 finding **`A-1`**
- **Epistemic Discipline Rule (resolves `A-1`):** EVERY quantitative or correctness statement below carries an explicit evidence tag:
  - **`[Proven]`** = verified analytically from exact code/algebra across all branches of the stated preconditions.
  - **`[Measured]`** = empirically executed with exact cited command and artifact path.
  - **`[Design assumption]`** = planned property of an unimplemented Revision 3 specification — MUST be converted to `[Measured]`/`[Proven]` during milestone implementation and Gate 6 verification!
- **Note:** Former Algorithm 10 is split cleanly into **Algorithm 10 (Anchor-Guided Local Diff)** and **Algorithm 11 (Symmetric Entity Pairing DP)** per Claude's Package #02 feedback.

**The 17 Mandatory Axes:**
`(1)` Math · `(2)` I/O · `(3)` Invariants · `(4)` Preconditions · `(5)` Postconditions · `(6)` Time · `(7)` Space · `(8)` Worst-case · `(9)` Correctness · `(10)` Determinism · `(11)` Scalability · `(12)` False positives · `(13)` False negatives · `(14)` Failure modes · `(15)` Fallback · `(16)` Security · `(17)` Maintainability.

---

## Algorithm 1 — Conservative Opcode-Local Safety Guard & Warning-Level Symmetric Verification (`H3a7`, `app/engines/change_guard.py`)

- **Baseline vs Alternatives:** *Option A (H3a6 3-gate trigram exemption)* failed structurally (`H6-1`: Vietnamese has no whitespace word boundaries, so local n-grams repeatedly suppressed genuine polarity flips). *Option B+C Unified (H3a7, `DEC-SAFE-20261201`)* deletes ALL `không` compound exemptions, adds a universal preceding-number guard on `_NUMERIC_COMPOUNDS`, and enforces `symmetric_unexplained_changes` (`S7`).
- **(1) Math:** Every unmasked word in `_NEGATIONS` becomes `NEGATION`. Numeric compounds in `_NUMERIC_COMPOUNDS` are exempted ONLY when NOT preceded by numeric context (`NUMBER` / `_STANDALONE_NUMBER_WORDS` / `thứ` / `quý` / `hàng`). Full-token prefix-sum masking requires `masked[end] - masked[start] == end - start`. Pipeline guard computes $W_{\text{sym}} = W_{\text{fwd}} \cup W_{\text{rev}}$ over forward & reverse minimal diffs when `len(old.split()) * len(new.split()) <= 200_000`.
- **(2) I/O:** `unexplained_changes(old, off1, new, off2, changes, deltas) -> list[str]`; `symmetric_unexplained_changes(...) -> list[str]`.
- **(3) Invariants:** `[Proven]` Never alters `review_priority` or `semantic_signals`; `unexplained_changes` visits `changes` exactly `4 * len(changes)` times; `needs_review == bool(warnings)` (`S4`).
- **(4) Preconditions:** Ordered disjoint `word_changes`; `body_offset` in `[0, len(text)]`.
- **(5) Postconditions:** `[Proven]` Mode A mirrored-opcode symmetry (`0/5000` `[Measured]` in `runs/fuzz-h3a7-report.json`); `[Proven]` `symmetric_unexplained_changes` is strictly order-invariant within `max_product <= 200_000` (`0/5000` `[Measured]` vs `72/3423` raw Mode B in `runs/fuzz-h3a7-report.json`).
- **(6) Time:** `[Proven]` `unexplained_changes` is $O(N + E + C + \sum |\text{span}|)$ for disjoint opcodes and bounded combining marks; `symmetric_unexplained_changes` adds at most one `diff_words` call when `product <= 200_000` and an unflagged numeric/negation token exists.
- **(7) Space:** `[Proven]` $O(N)$ prefix/lookup arrays and token dicts.
- **(8) Worst-case:** `[Measured]` Quadratic on pathological combining-mark runs (`"a" + "\u0301\u0316"*40000` ~3.5s in `_tokens`, `A-N7`, bounded in M9); $O(N \cdot C)$ if caller violates disjoint-opcode precondition.
- **(9) Correctness:** `[Measured]` `328` guard tests + `18` S1–S7 invariant tests + `68` 13-category corpus cases (`0` FN, `0` FP under `DEC-SAFE-20261201`) + `600` metamorphic oracle checks (`0` violations) (`pytest tests/test_change_guard.py tests/test_safety_invariants.py`, `eval_h3a7_corpus.py`, `fuzz_change_guard.py`).
- **(10) Determinism:** `[Proven]` 100% deterministic (`0/5000` nondeterminism `[Measured]`).
- **(11) Scalability:** `[Measured]` 7 workload profiles (no-entity, sparse, dense `3,570` entities, overlapping `3,570` entities, `5,355` opcodes, long repeated, pathological NFD+oversized spelled), 5 sizes `5k..100k` × 3 repeats median in `runs/fuzz-h3a7-report.json`: `100k` completes in `0.485–0.624s` (`15.0×–29.8×` for `20.1×` chars).
- **(12) False positives:** `[Measured]` Editing `"không"` directly inside nominal compounds (`đường hàng không → đường biển`) conservatively flags `UNEXPLAINED_NEGATION_CHANGE` (`needs_review=True`, priority unchanged — explicitly accepted under `DEC-SAFE-20261201`); unedited nominal compounds stay quiet.
- **(13) False negatives:** Explicitly bounded & documented (`known-issues.md`): `A-N3` (units/comparators), `A-N5` (unpaired `CLAUSE`/`TABLE` in `b3-v1`), `H6-6` (standalone deletion of single ambiguous word without unit), subject-swap around untouched negation, spaced ASCII hyphen without `+` (`H6-4`).
- **(14) Failure modes / (15) Fallback:** Invalid/OOB spans clamped safely (`0/500` malformed exceptions `[Measured]`); parser blank-line filtering (`H6-7`) errs conservatively on the side of flagging until M4 `paragraph_boundaries`; uncertain boundaries default to `needs_review=True` (`S2`).
- **(16) Security:** Pure stdlib, zero backtracking regexes, bounded `24`-char spelled-money search; `A-N7` combining-mark DoS scheduled in M9.
- **(17) Maintainability:** ~305 LOC pure module, zero `không` whitelist tables.

---

## Algorithm 2 — Quantized Primary + Strictly Supermodular $L_2^2$ Bipartite Assignment (`M3`, `app/engines/assignment.py`, `similarity.py`)

- **Baseline vs Alternatives:** Baseline $L_1$ tie-breaker + raw dyadic `as_integer_ratio()` crossed 56/370 layouts and 636/636 float-tie matrices (`1e-16` float noise from `i/a - j/b` overrode $t_2$). Chosen: exact-numerator `position_similarity = 1 - |ib - ja|/(ab)` + `Q=10**9` integer quantization + $t_2(i,j) = M^2 - (x_i - y_j)^2$ + key-agnostic `1e-12` `uncross()`.
- **(1) Math:** $w_{\text{total}}(i,j) = (\text{round}(s_{ij} \cdot 10^9) - q_\alpha) \cdot (\text{size} \cdot M^2 + 1) + (M^2 - (x_i - y_j)^2)$; `[Proven]` $(t_2(1,1)+t_2(2,2)) - (t_2(1,2)+t_2(2,1)) = 2(x_2-x_1)(y_2-y_1) > 0$.
- **(2) I/O:** `(matrix, threshold, alpha, old_pos, new_pos, scope, old_keys, new_keys, budget, stage) -> list[tuple[int, int]]`.
- **(3) Invariants / (4) Pre / (5) Post:** `[Proven]` Lexicographic optimality over quantized primary sum; `[Measured]` Claude scratch prototype achieved **0/370 layouts** and **0/194,040 matrices** crossed (`reviews/M2-M9-rechallenge-claude.md`). *(Empirical sweeps verify the algebraic proof; not a claim about differences `< 5e-10`.)*
- **(6) Time / (7) Space / (8) Worst-case:** `[Proven]` $O(\sum_c n_c^3)$ time, $O(\max_c n_c^2)$ space, hard-capped by `max_dimension=256` & `max_cubic=256^3`.
- **(9) Correctness / (10) Determinism / (11) Scalability:** `[Proven]` Exact Python arbitrary-precision `int` arithmetic; connected components isolate small blocks.
- **(12) FP / (13) FN / (14) Failure / (15) Fallback:** Score differences `< 5e-10` collapse into ties (desirable; `1e-7` preserved with 100× headroom); budget overflow raises HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED`.
- **(16) Security / (17) Maintainability:** `math.isfinite` guard; ~160 LOC isolated in `assignment.py`.

---

## Algorithm 3 — Single-Pass Unified Multi-Evidence Recovery (`M3`, `app/engines/clause_aligner.py`, `DEC-F02-20261201`)

- **Baseline vs Alternatives:** Baseline `recover()` overwrote same-parent `LOCAL` with `ORPHAN` (`F-02`). Revision 2 two-pass recovery stranded optimal pairs (`M3-1`: `0.59+0.59` vs `0.61`) and syllable counting paired unrelated boilerplate clauses (`M3-2`). Chosen (Rev 3): **single-pass** unified quantized $L_2^2$ assignment with internal recovery penalty `alpha_rec = 0.25` + boilerplate-stripped distinctive IDF gate + severity floor (`HIGH` when `lex < 0.50`).
- **(1) Math:** `[Proven]` In single-pass matrix with `alpha_rec = 0.25`: `(0.59-0.25)*2 = 0.68 > 0.36 = (0.61-0.25)` (`M3-1` fixed!) AND `(0.70-0.25) = 0.45 > 0.30 = (0.40-0.25)*2` (strong cross-parent move still beats weak locals!) AND `(0.4241-0.25) = 0.1741 > 0` (`audit_p02 F-02` aligns!).
- **(2) I/O / (3) Invariants / (4) Pre / (5) Post:** `[Design assumption]` Single unified `recovery_scores` scale fixes `M3-4`; boilerplate-stripped distinctive cosine `>= 0.25` + `>= 2` distinctive words (1 `>= median_idf`) blocks `M3-2` counterexample; severity floor prevents downgrading `HIGH`/`CRITICAL` deletions to `MEDIUM`.
- **(6) Time / (7) Space / (8) Worst-case:** `[Design assumption]` Single Hungarian pass over released subset, bounded by existing `pairs`/`score_work`/`cubic`.
- **(9) Correctness / (10) Determinism / (11) Scalability:** `[Design assumption]` Verified against exhaustive 2×2 & 3×3 brute-force oracle + labeled Vietnamese boilerplate dataset during M3 implementation.
- **(12) FP / (13) FN / (14) Failure / (15) Fallback:** Borderline recoveries (`s_local < 0.65`) always emit `AMBIGUOUS_CLAUSE_ALIGNMENT` (`needs_review=True`); zero-distinctive-content pairs fall back conservatively to `DELETED+ADDED`.
- **(16) Security / (17) Maintainability:** Pure stdlib set/IDF arithmetic; shares `_VI_LEGAL_SCAFFOLD_PHRASES` with M7.

---

## Algorithm 4 — Equal-Key Hash Join + Source-Verified Bit-Exact Vectorization + IDF Prefix Filtering (`M6`, `clause_aligner.py`)

- **Baseline vs Alternatives:** Baseline dense loop exceeded `50,000` pairs on `dev_over_budget` (`52,900`) and double-counted `F-21A`. Revision 2 invented nonexistent boundary char n-grams (`M6-1`!). Chosen (Rev 3): re-derived directly from `similarity.py:38-55`.
- **(1) Math:** `[Proven]` From `similarity.py:45-54`, `char_features(" ".join(parts))` $\equiv \sum_r \text{char\_features}(p_r)$ (exact plain sum — zero boundary char n-grams!); `word_features(" ".join(parts))` $\equiv \sum_r \text{word\_features}(p_r) + \sum$ 1 bigram `(last(q_j), first(q_{j+1}))` across consecutive **word-bearing** parts only! Candidate set $C(u) = \{v : \text{key}(v) = \text{key}(u)\} \cup \bigcup_{f \in P_w \cup P_c} \text{post}[f]$. E5 skips `title_similarity` iff `ub < threshold` and both endpoints have `>= 3` confirmed candidates strictly `> ub`.
- **(2) I/O / (3) Invariants / (4) Pre / (5) Post:** `[Proven]` Complete branch-level exact recall across both `left[0] == right[0]` and `0.6 cos_w + 0.4 cos_c` when `tau_lex_floor > 0` (dense fallback when `0`). `[Measured]` Claude verified E2 on `dev_over_budget` yields `4,003` pairs, `~467k` `score_work`, `0` eligible pairs missed (`reviews/M2-M9-design-challenge-claude.md`).
- **(6) Time / (7) Space / (8) Worst-case:** `[Proven]` $O(\text{nnz} + \sum_{P} |\text{post}| + |C|\bar{L})$, space $O(\text{nnz}_R + |C|)$; worst case (unique-but-similar clauses) bounded by `max_index_postings = 2,000,000` & `max_pairs = 50,000` (NOT $O(N)$!).
- **(9)–(17):** `[Design assumption]` 500-part Counter test, exhaustive oracle, and 200+ post-M3+M5 differential tests verified during M6; missing pruned entries default cleanly to `None`; owner-visible `pairs` semantic update documented in `SHARED-DATA-MODEL.md §4`.

---

## Algorithm 5 — Exact $O(K \log K)$ Suffix-Max Fenwick Tree Weighted LIS (`M6`, `clause_aligner.py`)

- **Baseline vs Alternatives:** Baseline $O(K^2)$ DP (`clause_aligner.py:72-92`). Chosen: coordinate-compressed suffix-max BIT storing `((weight, count, -disp), -edge_index)`.
- **(1) Math / (2) I/O / (3) Invariants / (4) Pre / (5) Post:** `[Proven]` Additive tuple DP with exact smallest-index successor tie (`-s`) and smallest-start tie (`>=` reverse scan). `[Measured]` Claude verified **0 mismatches vs $O(K^2)$ reference across 20,000 random permutations** (`reviews/M2-M9-rechallenge-claude.md`)!
- **(6) Time / (7) Space / (8) Worst-case:** `[Proven]` Strictly $O(K \log K)$ time, $O(K)$ space; charges `budget.charge("lis", max(1, K * K.bit_length()), ...)`.
- **(9)–(17):** `[Proven]` 100% deterministic, zero recursion, ~35 LOC pure stdlib; wall-clock timings for $K=50..3000$ to be `[Measured]` in M6 (no unverified millisecond claim!).

---

## Algorithm 6 — Deterministic Boundary Grammar, `line_index`-Gap Paragraphs & Bounded Span-Only `table_grids` (`M4`, `app/parsers/`)

- **Baseline vs Alternatives:** Baseline filtered blank lines before `own_text` (`M4-1`), risked 10 MB JSON bloat duplicating cell text (`M4-2`), and had overlapping heading cases (`M4-3`). Chosen (Rev 3): `line_index`-gap / PDF-vertical-gap `paragraph_boundaries` before filtering, strictly ordered 4-rule heading precedence + `has_inline_body`, span-only `TableGridCell` + `MAX_PARSE_TABLE_CELLS = 4_000` cap, `table_grids: list[TableGrid]`, NBSP/BOM normalized `heading_span`.
- **(1)–(17):** `[Design assumption]` Strictly $O(N)$ time & space with possessive regexes (`DELIMITED_REST`); wrap-invariant internal sentence splitter (`0` JSON bytes); explicit 2-col signature & bilingual refusal; all claims to be `[Measured]` in M4 `tests/test_unified_document.py`.

---

## Algorithm 7 — Canonical Label $\kappa(\ell)$ (`M2`) & 5-Class Two-Stage Adaptive Router (`M5`)

- **Baseline vs Alternatives:** Revision 2 falsely claimed `score_work = 0` produces identical `alternative_candidates` (`M5-1`) and fell back to physical lines for paragraph moves (`M5-2`). Chosen (Rev 3): unified $\kappa(\ell)$ truth table (`SHARED-DATA-MODEL.md §1.3`), polarity-safe `FORMAT_CHANGED` (`M2-3`), wire-exact serializer (`SDM-2`), explicit 5-class route taxonomy (`EXACT_FAST_PATH` vs `CERTIFIED_SHORTCUT` vs `FULL_STRUCTURED` vs `HEURISTIC_ROUTE` vs `BUDGET_LIMITED`), and wrap-invariant `PARAGRAPH_MOVE` strictly over M4 `paragraph_boundaries`.
- **(1)–(17):** `[Design assumption]` $O(N)$ routing profile; `EXACT_FAST_PATH` provably identical when `len(nodes) <= 1`; `CERTIFIED_SHORTCUT` provably identical on pairings/categories/warnings/needs_review/priority while explicitly documenting `alternatives=[]`; per-document parse independence; all claims verified in M2/M5 test suites.

---

## Algorithm 8 — Discriminative Unified-IDF Relationship Recovery & Relation-Aware Net-Diff Re-Evaluation (`M7`, `relationship_recovery.py`)

- **Baseline vs Alternatives:** Revision 2 paired unrelated shared-preamble clauses (`M7-1`), left bogus `CRITICAL MONEY_CHANGE` on verbatim splits (`M7-2`/`SDM-3`), and lacked a shared cross-type IDF table (`M7-3`). Chosen (Rev 3): unified recovery TF-IDF corpus, explicit empty-anchor `s_nbr = 0.0`, boilerplate-stripped distinctive IDF + post-prefix tail conflict gate, deterministic set packing into strict `SDM-1` `NodeRelation`, and relation-aware verbatim-span entity reclassification (`SPLIT_MOVED_UNCHANGED` + `SPLIT_RESTRUCTURE_REVIEW`).
- **(1)–(17):** `[Design assumption]` Bounded by `max_recovery_work = 500_000` (graceful `RECOVERY_BUDGET_EXCEEDED`, `processing_status="PARTIAL"`); exact calibration thresholds verified empirically on labeled shared-preamble negative + split/merge dataset during M7.

---

## Algorithm 9 — Localized-Budget Ordinal/Numeric-Excluded Hash-Join Table Diff (`M8`, `table_diff.py`)

- **Baseline vs Alternatives:** Revision 2 still ran global B3 over in-article `table_grid` text (`M8-1`), allowed price columns to become keys on swaps (`M8-2`), and missed added rows inside articles (`M8-3`). Chosen (Rev 3): span-excluded row-level B3 (`exclude_spans=[g.span]`), per-table fair share of isolated `table_cells` (`4,000`) / `table_entities` (`2,048`) budgets with localized `table_status = "INCOMPLETE_BUDGET"`, exclusion of BOTH ordinal AND non-identifier numeric/money/date columns from keys, added/deleted row+column safety review + H3a7 conservative cell guard.
- **(1)–(17):** `[Design assumption]` $O(RC + R \log R)$ per rectangular table; non-table clauses stay `COMPLETE` beside 30-row and 300-row tables; honest merged-cell plain-text detection boundary documented in `known-issues.md`; all verified in M8 `tests/test_table_diff.py`.

---

## Algorithm 10 — Fallback-Safe Anchor-Guided Local Diff & Raw-Span NFC (`M9` / `F-16` / `F-09`, `app/engines/text_diff.py`)

- **Baseline vs Alternatives:** Raw `SequenceMatcher` took **22.16s** (`[Measured]` by Claude) on `1,400` alternating tokens; naive `n*m` cap rejected valid 20k-token docs; Revision 2 coarse fallback silently dropped negation swaps (`M9-1`) and left `compact_alignment.py:101-104` product gate in place (`M9-2`). Chosen (Rev 3): prefix/suffix trim → recursive Patience unique-token anchor LIS → calibrated `SequenceMatcher` on benign gaps (`la*lb <= 20_000`, `non_stop_max_freq <= 32`, `max_any_freq <= 64`) → step-capped Myers SES (`max_gap_steps = 500_000`, `max_total_steps = 2_000_000`) → coarse `replace` fallback returning **`approximated = True`**, which **UNCONDITIONALLY forces `DIFF_SEGMENT_APPROXIMATED` + `needs_review = True` + `processing_status = "PARTIAL"`** (`S3`!). Raw spans preserved while comparing NFC token keys (`F-09`).
- **(1)–(17):** `[Design assumption]` Bounded strictly by `max_total_steps = 2_000_000` time and $O(n + m)$ space; removes `compact_alignment.py:101-104` product rejection; exact timings and `0%` real-contract coarse-fallback rate to be `[Measured]` during M9 (no pre-measurement `<0.5s` claim!).

---

## Algorithm 11 — Complete Reversal-Invariant 1D Entity Pairing DP (`M9` / `F-20`, `app/engines/entity_delta.py`)

- **Baseline vs Alternatives:** Greedy exact-key and changed-entity loops (`entity_delta.py:82-117`) were order-dependent (`['DELETED']` vs `['ADDED','PAIRED']` `[Measured]` by Claude). Revision 2 omitted multi-pair tie aggregation and dropped `signal_type` + same-opcode priority (`M9-3`). Chosen (Rev 3): exact max-cardinality min-cost matching per `_key` group (exact-key) AND per `signal_type` group (changed entities, preserving `same_opcode_penalty` primary, `opcode_dist` secondary, `char_dist` tertiary) with lexicographically smallest sorted list of symmetric pair keys `tuple(sorted((min(p,q), max(p,q), min(r1,r2), max(r1,r2))))`.
- **(1)–(17):** `[Proven]` Every objective & tie-breaker component is strictly invariant under `(old, new, changes) ↔ (new, old, mirrored_changes)`; `[Proven]` $O(p \cdot q)$ or $O(n^3)$ per group with $p, q \le 64$ (`MAX_B3_ENTITIES_PER_NODE`); `[Design assumption]` `0/1000` property asymmetries + long-prefix non-crossing verified in M9 `tests/test_production_hardening.py`.
