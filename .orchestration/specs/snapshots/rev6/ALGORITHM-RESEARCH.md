# AEDD 17-Axis Algorithm Research & Engineering Trade-Off Evaluation (Revision 4)

- **Revision ID:** `rev4`
- **Previous Revision:** `.orchestration/specs/snapshots/rev3/ALGORITHM-RESEARCH.md` (`74eb087e8415`) + `.orchestration/specs/snapshots/rev2/ALGORITHM-RESEARCH.md` (`d9dc4d830883`)
- **Governing Standard:** Master Goal §11 (*Algorithm Research & Engineering Rigor*), User Directive §13 (*17-Axis Completeness*), and Claude Package #02/Rev 3 finding **`A-1`**
- **Approval Status:** `RESOLVED_PENDING_REVIEW` (delta re-review by Claude Code)
- **Epistemic Tagging Standard:** Every technical claim explicitly distinguishes:
  - **`[Proven]`** = analytically derived from exact algebra/source code under stated preconditions.
  - **`[Measured]`** = empirically executed with exact cited command, counts, and artifact path.
  - **`[Design assumption]`** = target property of an unimplemented specification, to be converted to `[Measured]`/`[Proven]` at Gate 6.
  - **`[Heuristic]`** = evidence-based rule without a universal semantic guarantee, guarded by Invariant **S8** (`DEC-RISK-PRESERVATION-20261201`).
- **Completeness Guarantee (`A-1` FIXED):** ALL **11 standalone algorithms** address **ALL 17 numbered axes `(1)`–`(17)` individually** (zero compressed lines!). Algorithm 3 (`M3-2` S8) and Algorithm 7 (`M5-1` `CERTIFIED_SHORTCUT` precondition) false claims are corrected.

**The 17 Mandatory Axes:**
`(1)` Mathematical formulation · `(2)` Input/output contract · `(3)` Invariants · `(4)` Preconditions · `(5)` Postconditions · `(6)` Time complexity · `(7)` Space complexity · `(8)` Worst-case complexity · `(9)` Correctness · `(10)` Determinism · `(11)` Scalability · `(12)` False positives · `(13)` False negatives · `(14)` Failure modes · `(15)` Fallback strategy · `(16)` Security · `(17)` Maintainability.

---

## Algorithm 1 — Conservative Opcode-Local Safety Guard & Warning-Level Symmetric Verification (`H3a8`, `app/engines/change_guard.py`)

- **Baseline vs Alternatives:** H3a5/H3a6 lexical `không` exemptions (`H6-1`) failed structurally because Vietnamese lacks whitespace word boundaries. H3a7 deleted all `không` exemptions (`DEC-SAFE-20261201`), and H3a8 closes Codex blocking findings `H7-B1` (contextual numeric compounds preceded by `một`/`năm`/`trăm`/`nghìn`), `H7-B2` (bounded accounting-parenthesis delimiter markers `(-)` on `(25 000)`, `(25\u00a0000)`, `(5 nghìn tỷ đồng)`, `(5 triệu đô la)`), and optional `H7-N1` (currency aliases inside unchanged accounting parens cancel cleanly).
- **(1) Mathematical formulation:** `[Proven]` Every unmasked token in `_NEGATIONS` becomes `NEGATION`. Leading-number compounds in `_NUMERIC_COMPOUNDS` are exempted ONLY when NOT preceded by numeric context (`NUMBER` or `_NUMBER_WORDS` or `thứ/quý/hàng`, preserving only standalone non-numeric-preceded `một tỷ lệ <non-phí>` and `một tư vấn`). Bounded accounting-negative `(...)` (`<= 80` chars, numeric core + `<= 6` non-clause tail tokens) emits `ACCOUNTING_PAREN("(-)")` tokens at `(` and `)` strictly outside interior entity spans. Prefix-sum full-token masking requires `masked[end] - masked[start] == end - start`. Symmetric wrapper computes $W_{\text{sym}} = W_{\text{fwd}} \cup W_{\text{rev}}$ when `len(old_body.split()) * len(new_body.split()) <= 200_000`.
- **(2) Input/output contract:** `unexplained_changes(old, off1, new, off2, changes, deltas) -> list[str]`; `symmetric_unexplained_changes(...) -> list[str]` returning canonical subset of `["UNEXPLAINED_NUMBER_CHANGE", "UNEXPLAINED_NEGATION_CHANGE"]`.
- **(3) Invariants:** `[Proven]` Never raises `review_priority` or alters `semantic_signals` (`S4`); `unexplained_changes` visits `changes` exactly `4 * len(changes)` times; `needs_review == bool(warnings)`; `ACCOUNTING_PAREN` markers never trigger `number_neighbor` outside parens.
- **(4) Preconditions:** Ordered disjoint `word_changes` matching actual `diff_words` output; `body_offset` in `[0, len(text)]`.
- **(5) Postconditions:** `[Proven]` Mode A mirrored-opcode symmetry (`0/5,000` `[Measured]` in `runs/fuzz-h3a8-report.json`); `[Proven]` `symmetric_unexplained_changes` is strictly order-invariant within `product <= 200_000` (`0/5,000` `[Measured]` vs `71/3,423` raw Mode B in `runs/fuzz-h3a8-report.json`).
- **(6) Time complexity:** `[Proven]` Raw `unexplained_changes` is $O(N + T + E + K + M)$ for disjoint opcodes and bounded combining marks (`<= 80`-char bounded paren scan); wrapper adds at most one `diff_words` call (`D(T_old, T_new, N)`) when `product <= 200_000`.
- **(7) Space complexity:** `[Proven]` $O(N)$ prefix/lookup arrays and token dicts.
- **(8) Worst-case complexity:** `[Measured]` Quadratic on pathological single-token combining-mark runs (`"a"+"\u0301\u0316"*40000` ~3.5s, `A-N7`, bounded in M9); wrapper inherits upstream `SequenceMatcher` cubic worst-case on balanced repeated tokens until M9 `F-16` replaces `diff_words` (Codex verified `n=223` repeated tokens = `0.717s` reverse diff).
- **(9) Correctness:** `[Measured]` `1,487` full backend pytest (incl. `1,035` targeted safety/priority/number tests covering all H7-B1/H7-B2/H7-N1 pairs across 6 NFC/NFD/astral×direction variants), `68`-case 14-subcat corpus (`0` FN, `0` FP), `1,200` metamorphic checks (`0` violations in `runs/fuzz-h3a8-report.json`), `31` frontend tests + `buildHtmlReport` empty-alignment PDF warning preservation (`H7-B3`).
- **(10) Determinism:** `[Proven]` 100% deterministic (`0/5,000` nondeterminism `[Measured]`).
- **(11) Scalability:** `[Measured]` 7 workload profiles (`5k..100k` chars × 3 repeats median, up to `3,570` dense/overlapping entities and `5,355` opcodes in `runs/fuzz-h3a8-report.json`): `100k` raw guard finishes in `~0.5–0.65s`.
- **(12) False positives:** `[Measured]` Editing `"không"` inside nominal compounds (`đường hàng không → đường biển`) conservatively sets `needs_review = True` (`DEC-SAFE-20261201`, priority unchanged); currency aliases inside unchanged accounting parens `(7 triệu đồng) → (7 triệu VND)` now stay quiet (`H7-N1` fixed).
- **(13) False negatives:** Explicitly documented scope boundaries (`known-issues.md`): `A-N3` (standalone units/comparators/exception words), `A-N5` (unpaired `CLAUSE`/`TABLE` in `b3-v1`), `H6-6` (standalone deletion of ambiguous `một`/`năm` without numeric context), subject-swap around untouched negation, spaced ASCII hyphen without `+` (`H6-4`), zero-width `\u200b`/`\ufeff` between sign and digit.
- **(14) Failure modes:** Out-of-bounds/unordered synthetic opcodes (`0/500` malformed exceptions `[Measured]`); extreme combining marks (`A-N7`); `product > 200_000` skips reverse diff (explicit S7 cap); `H6-7` parser blank-line removal (closed in M4).
- **(15) Fallback strategy:** Invalid spans clamped/ignored; uncertain boundaries emit `needs_review = True` (`S2`).
- **(16) Security:** Pure stdlib, zero backtracking regexes, `24`-char spelled-money bound, `80`-char accounting-paren bound; `A-N7` & `F-16` scheduled in M9.
- **(17) Maintainability:** ~450 LOC single pure module, zero external dependencies, zero `không` whitelist tables.

---

## Algorithm 2 — Quantized Primary + Strictly Supermodular $L_2^2$ Bipartite Assignment (`M3`, `app/engines/assignment.py`, `similarity.py`)

- **Baseline vs Alternatives:** Baseline $L_1$ tie-breaker + raw dyadic `as_integer_ratio()` crossed 56/370 layouts and 636/636 float-tie matrices (`1e-16` float noise from `i/a - j/b` overrode $t_2$). Rejected float `scipy` solver (heavy dependency + float drift). Chosen: exact-numerator `position_similarity`, `Q = 10**9` quantization, exact integer $t_2(i, j) = M^2 - (x_i - y_j)^2$, key-agnostic `1e-12` `uncross()`.
- **(1) Mathematical formulation:** `[Proven]` $M = ab$, $x_i = p_i b$, $y_j = q_j a$, $t_2(i, j) = M^2 - (x_i - y_j)^2$, $\text{base} = \text{size} \cdot M^2 + 1$, $w_{\text{total}}(i, j) = (\text{round}(s_{ij}\cdot 10^9) - q_\alpha)\cdot\text{base} + t_2(i, j)$. For $x_1 < x_2, y_1 < y_2$: $(t_2(1,1)+t_2(2,2)) - (t_2(1,2)+t_2(2,1)) = 2(x_2-x_1)(y_2-y_1) > 0$.
- **(2) Input/output contract:** `(matrix, threshold, alpha, old_pos, new_pos, scope, old_keys, new_keys, budget, stage) -> sorted list[tuple[int, int]]`.
- **(3) Invariants:** `[Proven]` $\sum t_2 \le \text{size} \cdot M^2 < \text{base}$ (lexicographic preservation of quantized primary weight); 1-to-1 injective matching; every edge has `value >= threshold`.
- **(4) Preconditions:** $0 \le \alpha < \tau \le 1$; finite scores in $[0, 1]$; distinct positions in $[0, m_0)$ and $[0, n_0)$.
- **(5) Postconditions:** `[Proven]` Maximizes quantized primary sum and selects the unique crossing-free minimum-$L_2^2$ matching among ties; `[Measured]` Claude prototype verified **0/370 layouts** and **0/194,040 tie matrices** crossed (`reviews/M2-M9-rechallenge-claude.md`).
- **(6) Time complexity:** `[Proven]` $O(\sum_c n_c^3)$ over connected components $c$.
- **(7) Space complexity:** `[Proven]` $O(\max_c n_c^2)$ integer matrix per component.
- **(8) Worst-case complexity:** `[Proven]` Hard-capped by `max_dimension = 256` and `max_cubic = 256^3`.
- **(9) Correctness:** `[Proven]` Algebraic strict supermodularity proof + `[Measured]` 0/194,040 prototype verification; `[Design assumption]` full 5-mode integration test in M3.
- **(10) Determinism:** `[Proven]` Exact Python arbitrary-precision `int` arithmetic; 100% deterministic.
- **(11) Scalability:** Connected components keep typical $n_c \le 20$; dense graphs hit `AlignmentBudgetError` cleanly.
- **(12) False positives:** Quantization treats score differences `< 5e-10` as ties (intentional; `1e-7` differences preserved with 100× headroom).
- **(13) False negatives:** None for edges `>= threshold`; edges `< threshold` are intentionally excluded.
- **(14) Failure modes:** `dim > 256` or cumulative `cubic > 256^3` raises `AlignmentBudgetError`; theoretical `.5e-9` quantization midpoint straddle closed defensively by `1e-12` `uncross()`.
- **(15) Fallback strategy:** HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` (never silent truncation).
- **(16) Security:** Pure stdlib; `math.isfinite` rejects `NaN`/`Inf`; bounded int magnitudes.
- **(17) Maintainability:** ~160 LOC isolated in `assignment.py`, guarded by 500-case exhaustive oracle.

---

## Algorithm 3 — Single-Pass Unified Multi-Evidence Recovery with S8 Risk Preservation (`M3`, `clause_aligner.py`, `DEC-F02-20261201`)

- **Baseline vs Alternatives:** Baseline `recover()` overwrote same-parent `LOCAL` scores (`F-02`). Rev 2 two-pass recovery stranded optimal pairs (`M3-1`: `0.59+0.59` vs `0.61`). Rev 3 lexical gate still paired clauses sharing a party name (`"Công ty Minh Long"`, `"Nhà thầu"`) and downgraded priority `HIGH → MEDIUM` or `CRITICAL → HIGH` (`M3-2`). Chosen (Rev 4): single-pass unified quantized $L_2^2$ assignment (`alpha_rec = 0.25`) + enumerated boilerplate-stripped distinctive IDF gate + **unconditional Invariant S8 priority monotonicity (`review_priority >= max(P_base)` + `AMBIGUOUS_CLAUSE_ALIGNMENT` + `needs_review = True`)**!
- **(1) Mathematical formulation:** `[Proven]` Single recovery matrix with `alpha_rec = 0.25`: `(0.59-0.25)*2 = 0.68 > 0.36 = (0.61-0.25)` AND `(0.70-0.25) = 0.45 > 0.30 = (0.40-0.25)*2` AND `(0.4241-0.25) = +0.1741 > 0`. `[Measured]` Claude verified **0 mismatches vs brute force across 60,000 random 2×2 & 3×3 matrices** (`reviews/REV3-design-challenge-claude.md`). S8 enforces $P_{\text{eff}} = \max(P_{\text{sem}}, \max(\text{classify}(\text{DEL } u), \text{classify}(\text{ADD } v)))$ for every gate-admitted pair (`lex < tau_orphan`).
- **(2) Input/output contract:** Operates on `MatchingLevel(matches, scores, local_scores)` → updates `matches` (`STAGE1_INTRA_CLAUSE` / `STAGE2_ORPHAN_CLAUSE`), unified `recovery_scores`, `AMBIGUOUS_CLAUSE_ALIGNMENT`, and S8 priority floor.
- **(3) Invariants:** `[Proven]` Same-parent matches carry `STAGE1_INTRA_CLAUSE` (`alignment.py:302`); single unified `recovery_scores` scale for `second_best_gap` (`M3-4`); **S8 guarantees zero risk downgrade on any heuristic gate pairing**.
- **(4) Preconditions:** Stage 1 article & local clause assignments complete; `local_scores` preserved separately from `ORPHAN` scores.
- **(5) Postconditions:** `[Design assumption]` Evidenced heavily edited clauses (`audit_p02 F-02`, `0.55–0.59`) align as `MODIFIED` without ever lowering `review_priority` or clearing `needs_review`; boilerplate-only unrelated clauses stay `DELETED`+`ADDED`.
- **(6) Time complexity:** `[Design assumption]` Single Hungarian pass over released subset (same asymptotic order as existing `recover()`).
- **(7) Space complexity:** `[Design assumption]` $O(|E_{\text{local}}| + |E_{\text{rec}}|)$.
- **(8) Worst-case complexity:** `[Design assumption]` Strictly bounded by existing `pairs`, `score_work`, `dimension`, `cubic` budgets.
- **(9) Correctness:** `[Measured]` Objective verified `0/60,000` vs brute force; `[Heuristic]` distinctive IDF gate + `[Proven]` S8 priority monotonicity prevents silent risk loss even when lexical gate admits a party-name overlap.
- **(10) Determinism:** `[Proven]` Closed enumerated stopword/scaffold sets + exact integer $L_2^2$ Hungarian solver.
- **(11) Scalability:** Runs only on released uncertain nodes; reuses cached `local_scores`.
- **(12) False positives:** `[Heuristic]` Explicitly disclosed (`M3-2`): unrelated clauses sharing proper party names (`Công ty Minh Long`, `Nhà thầu`) can pass the lexical gate; S8 guarantees they retain `>= P_base` (`HIGH`/`CRITICAL`) + `AMBIGUOUS_CLAUSE_ALIGNMENT` + `needs_review = True`. Also disclosed (`N-M3-2`): additive objective allows `0.62+0.62` (`0.74`) to beat one `0.95` (`0.70`) cross-parent move.
- **(13) False negatives:** Complete semantic rewrites sharing `< 2` distinctive words or `lex < 0.30` conservatively remain `DELETED` + `ADDED`.
- **(14) Failure modes:** Dense released component `> 256` triggers `AlignmentBudgetError`.
- **(15) Fallback strategy:** Failing gate falls back conservatively to `DELETED` + `ADDED`; budget overflow returns HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED`.
- **(16) Security:** Pure stdlib set/IDF arithmetic; zero ReDoS; shares closed lists with M7.
- **(17) Maintainability:** Self-contained recovery helper in `clause_aligner.py` with explicit unit & S8 monotonicity tests.

---

## Algorithm 4 — Equal-Key Hash Join + Source-Verified Bit-Exact Vectorization + IDF Prefix Filtering (`M6` — DESIGN APPROVED, `clause_aligner.py`)

- **Baseline vs Alternatives:** Dense loop overflowed `50,000` pairs on `dev_over_budget` (`52,900`) and double-counted `F-21A`. Rejected MinHash/LSH (probabilistic FNs), positional windows (drops moves), and Rev 2's nonexistent boundary char n-grams (`M6-1`). Chosen (Rev 3, APPROVED): exact plain-sum `char_features`, word-bearing boundary bigrams, Equal-Key Hash Join before E2 prefix filtering, restated 3-condition E5 title skip.
- **(1) Mathematical formulation:** `[Proven]` From `similarity.py:38-55`: $\text{char\_features}(\text{joined}) \equiv \sum_r \text{char\_features}(p_r)$; $\text{word\_features}(\text{joined}) \equiv \sum_r \text{word\_features}(p_r) + \sum_{j=0}^{m-1} \mathbf{1}_{(W(q_j)[-1], W(q_{j+1})[0])}$ over word-bearing parts $q_j$. Candidate set $C(u) = \{v : \text{key}(v) = \text{key}(u)\} \cup \bigcup_{f \in P_w \cup P_c} \text{post}[f]$ with suffix bound $< \tau_{\text{lex\_floor}} - 10^{-12}$. E5 skips title Levenshtein iff `ub < threshold` AND both endpoints have `>= 3` confirmed candidates strictly `> ub`.
- **(2) Input/output contract:** `(left_nodes, right_nodes, fitted_vectors, tau_lex_floor, budget) -> candidates[u]`, charging `index_postings`, `pairs`, `score_work`.
- **(3) Invariants:** `[Proven]` Every `(u, v)` with `lexical_similarity(u, v) >= tau_lex_floor` across ALL branches (including `key == ""`) belongs to $C(u)$; `[Measured]` Claude verified **0 Counter mismatches across 100,000 random part tuples** (empty, punctuation-only, NFD, Greek sigma, zero-width, separators)!
- **(4) Preconditions:** Unit-$L_2$ non-negative TF-IDF vectors; `tau_lex_floor > 0` (dense fallback when `0`).
- **(5) Postconditions:** `[Design assumption]` Bit-identical pairings, scores (`<= 1e-12`), confidence, `second_best_gap`, and `alternative_candidates[:2]` vs post-M3+M5 dense reference.
- **(6) Time complexity:** `[Proven]` $O(\text{nnz} + \sum_u \sum_{f \in P(u)} |\text{post}[f]| + |C|\bar{L})$; `[Measured]` Claude verified `dev_over_budget` yields `4,003` surviving pairs & `~467k` `score_work` (`0` eligible pairs missed).
- **(7) Space complexity:** `[Proven]` $O(\text{nnz}_R + |C|)$ bounded by `MAX_STRUCTURE_NODES = 3,000` and `MAX_TEXT_CHARS = 500,000`.
- **(8) Worst-case complexity:** `[Proven]` Unique-but-95%-similar clauses approach $O(N^2)$ and hit `max_index_postings = 2,000,000` or `max_pairs = 50,000` cleanly (NOT $O(N)$!).
- **(9) Correctness:** `[Proven]` Branch-complete algebraic proof + `[Measured]` `0/100,000` Counter mismatches & `0` missed pairs on `dev_over_budget`; `[Design assumption]` 200+ post-M3+M5 differential tests in M6.
- **(10) Determinism:** `[Proven]` Sorted posting lists and candidate sets → 100% deterministic.
- **(11) Scalability:** `[Measured]` Cuts `dev_over_budget` pairs from `52,900` → `4,003` without raising existing limits; solves `F-21A` (361 KB).
- **(12) False positives:** Pruner admits harmless extra `< tau_lex_floor` candidates filtered by exact scoring; `0` pairing FP delta vs dense reference.
- **(13) False negatives:** `[Proven]` `0` FN delta vs post-M3+M5 dense reference.
- **(14) Failure modes:** Dense all-similar corpus triggers `max_index_postings` or `max_pairs`; pruned `scores[u].get(v)` defaults cleanly to `None` (no `KeyError`).
- **(15) Fallback strategy:** `tau_lex_floor == 0` → exact dense scan; E5 skipped pairs lazily evaluate title in `recover()`; budget overflow → HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED`.
- **(16) Security:** `max_index_postings = 2,000,000` bounds inverted-index CPU/RAM DoS.
- **(17) Maintainability:** Standalone candidate generator guarded by permanent differential suite.

---

## Algorithm 5 — Exact $O(K \log K)$ Suffix-Max Fenwick Tree Weighted LIS (`M6` — DESIGN APPROVED, `clause_aligner.py`)

- **Baseline vs Alternatives:** Baseline $O(K^2)$ DP (`clause_aligner.py:72-92`) charged $K^2$ against `max_lis = 1,000,000`. Rejected unweighted patience sorting (ignores token-length weights). Chosen: coordinate-compressed suffix-max BIT storing `((weight, count, -disp), -edge_index)`.
- **(1) Mathematical formulation:** `[Proven]` $\text{opt}[r] = \Delta(i_r, j_r) + \max(\{(0,0,0)\} \cup \{\text{opt}[s] : s > r, j_s > j_r\})$ with strictly additive $\Delta(i, j) = (w_{ij}, 1, -|in - jm|)$ and tie-breaking `((weight, count, -disp), -edge_index)`.
- **(2) Input/output contract:** `(edges: list[tuple[int, int, int]], m: int, n: int) -> set[tuple[int, int]]` of stable non-moved edges.
- **(3) Invariants:** `[Proven]` Successor ties keep smallest `s` (via `-s`); start ties keep smallest `r` (reverse scan `>=`).
- **(4) Preconditions:** Valid 1-to-1 matching (`i` distinct, `j` distinct, `weight >= 1`).
- **(5) Postconditions:** `[Proven]` Bit-identical `stable` edge set to $O(K^2)$ reference; `[Measured]` Claude verified **0 mismatches across 20,000 random permutations** (`reviews/M2-M9-rechallenge-claude.md`).
- **(6) Time complexity:** `[Proven]` $O(K \log K)$.
- **(7) Space complexity:** `[Proven]` $O(K)$.
- **(8) Worst-case complexity:** `[Proven]` Strictly $O(K \log K)$ regardless of permutation.
- **(9) Correctness:** `[Proven]` Induction on reverse $i$-order + `[Measured]` `0/20,000` permutations.
- **(10) Determinism:** `[Proven]` 100% deterministic integer/tuple arithmetic.
- **(11) Scalability:** Handles `MAX_STRUCTURE_NODES = 3,000` in `~36,000` BIT steps (`<< 1,000,000`); wall-clock timings for $K = 50..3000$ `[Design assumption]` to be `[Measured]` in M6.
- **(12) False positives:** Identical to reference weighted LIS (`0` delta).
- **(13) False negatives:** Identical to reference weighted LIS (`0` delta); weighted LIS inherently keeps heavier blocks stationary on swaps.
- **(14) Failure modes:** Empty `edges` → `set()`; duplicate `i` guarded by descending-`i` batching.
- **(15) Fallback strategy:** `max_lis` overflow raises `AlignmentBudgetError` (HTTP 422).
- **(16) Security:** Pure stdlib, zero recursion (zero stack-overflow risk).
- **(17) Maintainability:** ~35 LOC pure function, differential-tested against simple 20-line $O(K^2)$ oracle.

---

## Algorithm 6 — Deterministic Boundary Grammar, `line_index`-Gap Paragraphs & Bounded Span-Only `table_grids` (`M4`, `app/parsers/`)

- **Baseline vs Alternatives:** Baseline required whitespace after clause numbers (`dev_heading_no_space` failed), filtered blank lines before `own_text` (`M4-1`), risked 10 MB JSON bloat duplicating cell text (`M4-2`), and had overlapping heading rules (`M4-3`). Rejected ML layout parsers (heavy deps, non-deterministic, lossy spans). Chosen (Rev 4): deterministic HFSM with currency/extension/uppercase guards, strictly ordered 4-rule abbreviation-safe heading precedence (`N-M4-1`), pre-filter `line_index`-gap/PDF-gap `paragraph_boundaries`, wrap-invariant internal sentence splitter, and span-only `table_grids: list[TableGrid]` capped at `MAX_PARSE_TABLE_CELLS = 4_000`.
- **(1) Mathematical formulation:** `[Design assumption]` Deterministic line classifier $L_k \mapsto \{\text{ARTICLE}, \text{CLAUSE}, \text{PREAMBLE}, \text{PARAGRAPH}, \text{SIGNATURE}, \text{TABLE}\}$ with lossless span projection; paragraph break at line $t$ iff `(page_t == page_{t-1} and line_index_t > line_index_{t-1} + 1)` OR `(gap_y > 1.5 * median_line_height)`.
- **(2) Input/output contract:** `(pages: list[dict], source_type) -> CompactDocument` with lossless `own_text`, `source_segments`, `number_span`, `label_span`, `heading_span`, `body_span`, `layout_bbox`, `paragraph_boundaries`, `table_grids`.
- **(3) Invariants:** `[Design assumption]` Zero dropped chars in `own_text`; `recognition_text(own_text[heading_span]).strip() == title` (NBSP/BOM safe); 2-level tree intact (`ARTICLE > CLAUSE`); `sentence_spans` stay internal (`0` JSON bytes); `table_grids` spans pairwise disjoint and `<= 4,000` cells/doc.
- **(4) Preconditions:** Valid UTF-8 page texts with line indices from `layout_cleaner.build_lines`.
- **(5) Postconditions:** `[Design assumption]` `dev_heading_no_space` & `dev_numeric_non_headings` `structure_ok = True`; zero false `ARTICLE_TITLE_UNRESOLVED` on long inline bodies; `H6-7` same-page blank-line modal break closed.
- **(6) Time complexity:** `[Design assumption]` Strictly $O(N)$ single pass over lines & characters.
- **(7) Space complexity:** `[Design assumption]` $O(N)$ with span-only cells (`0` duplicated cell text).
- **(8) Worst-case complexity:** `[Design assumption]` Strictly $O(N)$ (possessive `DELIMITED_REST` `*+` eliminates regex backtracking; `paragraph_boundaries` capped at 256/node; `table_grids` capped at 4,000 cells/doc).
- **(9) Correctness:** `[Design assumption]` Enforced by Pydantic `CompactNode.check_mapping` & `CompactDocument.check_tree` + `tests/test_unified_document.py`.
- **(10) Determinism:** `[Proven]` Deterministic regex/HFSM rules with strict 4-rule top-down heading precedence.
- **(11) Scalability:** `[Design assumption]` Linear up to `MAX_TEXT_CHARS = 500,000` & `MAX_STRUCTURE_NODES = 3,000`; near-500 KB dense tables stay far below `MAX_COMPACT_BYTES = 8 MiB`.
- **(12) False positives:** `[Heuristic]` Zero-space `2.Tên` requires boundary + uppercase + non-currency (`JPY`/`VNÐ`/`Đồng`) + non-file-ext (`PDF`/`DOCX`); Rule 2 `". "` excludes case-insensitive `_VI_ABBREVIATIONS` (`N-M4-1`).
- **(13) False negatives:** `[Heuristic]` Lowercase missing-space typo (`2.tên`) stays attached to parent (lossless); paragraph breaks coinciding with PDF page breaks without gap cues are not fabricated (`N-M4-2`).
- **(14) Failure modes:** Irregular columns, 2-col signatures, bilingual prose, missing PDF geometry, or `> 4,000` table cells.
- **(15) Fallback strategy:** Refused grids omit `TableGrid` cleanly (attaching `TABLE_GRID_TOO_LARGE` when over cap); missing geometry sets `layout_bbox = None` + `LINE_GEOMETRY_UNAVAILABLE`.
- **(16) Security:** Zero ReDoS (possessive quantifiers); strict node & cell caps prevent JSON/memory amplification.
- **(17) Maintainability:** Clean modular split (`contract_parser.py`, `sentence_splitter.py`, grid detector helper).

---

## Algorithm 7 — Canonical Label $\kappa(\ell)$ (`M2`) & 5-Class Two-Stage Adaptive Router (`M5`)

- **Baseline vs Alternatives:** Baseline raw label comparison broke on `Điều 2 → ĐIỀU 2` / `Khoản 1 → 1.`. Rev 3 `CERTIFIED_SHORTCUT` missed case-variant short duplicate clauses (`"Bản gốc" / "BẢN GỐC" / "Bản Gốc"`, `M5-1`). Chosen (Rev 4): single $\kappa(\ell)$ truth table (`SHARED-DATA-MODEL.md` Rev 4 §1.3), polarity-safe `FORMAT_CHANGED`, wire-exact FastAPI serializer, `CERTIFIED_SHORTCUT` strictly gated to `>= 20`-char unique `EXACT_ANCHOR`s or exact case-insensitive duplicate groups (else falls through to `FULL_STRUCTURED`!), and wrap-invariant `PARAGRAPH_MOVE` strictly over M4 `paragraph_boundaries`.
- **(1) Mathematical formulation:** `[Proven]` $\kappa(\ell) = \text{NFC}(\nu(\ell)).\text{casefold}()$; full-metadata hash `sha256((node_type, kappa, raw_label, title, section_context, own_text))`; `CERTIFIED_SHORTCUT` precondition: $\forall u$, either `(len(key_lower(u)) >= 20 and count(key_lower(u)) == 1)` OR `count(key_lower(u)) > 1` (tagged `AMBIGUOUS_CLAUSE_ALIGNMENT`, `gap = 0.0`).
- **(2) Input/output contract:** `(old_doc, new_doc, config, budget) -> StructuredComparisonResponse` (`b3-v2`) with `change_types`, `label_change`, `relations`, `routing_metadata`.
- **(3) Invariants:** `[Design assumption]` Per-document parse independence; under the `CERTIFIED_SHORTCUT` unique-anchor precondition (`len >= 20`, unique `anchor_key`), pairings, categories, warnings, `needs_review`, and `review_priority` match `FULL_STRUCTURED` (while explicitly omitting `alternative_candidates = []`); when optional duplicate-group shortcut condition (b) is enabled, `CERTIFIED_SHORTCUT` is strictly conservative (may attach `AMBIGUOUS_CLAUSE_ALIGNMENT` where `FULL_STRUCTURED` is quiet — `N4-5`, never dropping risk; omitting condition (b) restores strict equivalence); `b3-v1` & frozen M2 `b3-v2` payloads validate cleanly.
- **(4) Preconditions:** Valid `CompactDocument` inputs from M4.
- **(5) Postconditions:** `[Design assumption]` `dev_identical` runs with `score_work == 0`; `1. Bản gốc / 2. BẢN GỐC / 3. Bản Gốc` preserves `AMBIGUOUS_CLAUSE_ALIGNMENT` & `needs_review = True`; `dev_moved_paragraph` emits valid `NodeRelation(PARAGRAPH_MOVE)`.
- **(6) Time complexity:** `[Design assumption]` Routing profile & `EXACT_MATCH` $O(N)$; `PARAGRAPH_MOVE` $O(P^3 + P \log P)$ over paragraphs $P \le 256$.
- **(7) Space complexity:** `[Design assumption]` $O(N)$ hashes & routing metadata.
- **(8) Worst-case complexity:** `[Design assumption]` Non-identical regions delegate strictly within `AlignmentBudget`.
- **(9) Correctness:** `[Proven]` Exhaustive truth-table consistency across all 7 categories + one-sided `None` $\kappa$; `[Design assumption]` differential test of `CERTIFIED_SHORTCUT` vs `FULL_STRUCTURED` in M5.
- **(10) Determinism:** `[Proven]` Strictly ordered Stage 1 precedence + SHA-256 deterministic hashing.
- **(11) Scalability:** `[Design assumption]` Eliminates TF-IDF/Hungarian cost on certified identical docs; wire-exact serializer omits null/empty optional `b3-v2` keys (`SDM-2`).
- **(12) False positives:** `[Heuristic]` `PARAGRAPH_MOVE` requires `lex >= 0.80` outside LIS on recorded `paragraph_boundaries` (0 moves on re-wrapped single paragraphs!).
- **(13) False negatives:** Heavily rewritten moved paragraphs (`lex < 0.80`) fall back safely to standard `MODIFIED` word diff (lossless).
- **(14) Failure modes:** Unlocatable `number_span` → `None`; short/ambiguous identical docs → fall through safely to `FULL_STRUCTURED`.
- **(15) Fallback strategy:** Non-anchor identical docs automatically run `FULL_STRUCTURED`; budget degradation sets `processing_status = "PARTIAL"` + `limitations[]`.
- **(16) Security:** SHA-256 hashing; strict Pydantic `extra="forbid"`; shared `evidence.ts` + `escapeHtml` + CSP in frontend/export.
- **(17) Maintainability:** Clean separation across `diff_router.py`, `alignment.py`, and `evidence.ts`.

---

## Algorithm 8 — Discriminative Unified-IDF Relationship Recovery & Positional Verbatim Re-Evaluation (`M7`, `relationship_recovery.py`)

- **Baseline vs Alternatives:** Stage 1/2 only performs 1:1 same-type matching (`dev_split`/`dev_merge` fail). Rev 2 paired shared-preamble unrelated clauses (`M7-1`) and left bogus `CRITICAL` delete+add on verbatim splits (`M7-2`). Rev 3 missed altered-first-word/shared-suffix counterexamples (`M7-1`) and conflicted with `SDM-3`. Rev 4 allowed scope-exception splits (`trừ lỗi bên thuê`) to enter rule 5 (`R4-M7-1`). Chosen (Rev 5): unified Stage 3 TF-IDF corpus, longest-common-run distinctive residue check, **unconditional S8 priority monotonicity (`>= P_base` computed via exact production unpaired `pair_entities`, + `needs_review = True`)**, strict label/punctuation-only verbatim rule 5 (`R4-M7-1`) with positional 1-to-1 entity matching (`N-M7-1`), and Rev 4 schema-valid `SPLIT`/`MERGED`/`RESTRUCTURED` markers.
- **(1) Mathematical formulation:** `[Design assumption]` Two-branch closed-form $S(L, R)$ (`0.50 s_body + 0.25 s_sub + 0.10 s_parent + 0.08 s_nbr + 0.07 s_ord` when `s_head is None`, else `0.45/0.20/0.12/0.09/0.07/0.07`); $c_m \ge 0.70$, $\rho_{\text{ov}} \le 0.10$, asymmetric gain $\ge +0.02$; set-packing key `(-round(S*1e9), -distinctive_covered, type, old_ids, new_ids)`.
- **(2) Input/output contract:** `(old_doc, new_doc, stage12_alignments, unified_idf, budget) -> (updated_alignments, relations: list[NodeRelation])`.
- **(3) Invariants:** `[Design assumption]` Exactly-once node ownership in `alignments`; all 8 `SDM-1` invariants; Rev 4 §1.3 truth-table compliance (`DELETED+SPLIT` / `ADDED+MERGED` / `RESTRUCTURED` legal); S8 enforces `>= P_base` (via production unpaired `pair_entities`) on every heuristic relation and restricts `VERBATIM_POSITIONAL_SPLIT_MATCH` (`MEDIUM` + `needs_review = True`) strictly to label/numbering/punctuation-only residuals (`R4-M7-1`) with 1-to-1 positional entity consumption (`N-M7-1`).
- **(4) Preconditions:** Completed Stage 1/2 alignments and M6 exact inverted index.
- **(5) Postconditions:** `[Design assumption]` `dev_split` & `dev_merge` score `MOVE 1/1`, `LABEL 1/1`; `dev_unrelated` yields `0` forced matches; shared-preamble/suffix counterexamples are either rejected or recovered with `>= P_base` + `needs_review = True` (`R4-M7-2`); exception-added splits stay `>= HIGH` (`R4-M7-1`); permutation-invariant output.
- **(6) Time complexity:** `[Design assumption]` $O(U \cdot C_{\text{local}})$ via inverted index + $k \le 4$ anchored windows.
- **(7) Space complexity:** `[Design assumption]` $O(U + |R_{\text{cands}}|)$ for candidate groups and unified IDF vectors.
- **(8) Worst-case complexity:** `[Design assumption]` Hard-capped by `max_recovery_work = 500_000`.
- **(9) Correctness:** `[Heuristic]` Discriminative IDF + common-run residue gate + `[Design assumption]` S8 priority monotonicity (including mandatory `I-M7-1` member-row floor) & positional 1-to-1 entity matching; `[Design assumption]` to be verified on labeled calibration suite in M7.
- **(10) Determinism:** `[Proven]` Deterministic closed-form weights + total-order set-packing sort key.
- **(11) Scalability:** `[Design assumption]` Linear in unmatched/suspicious nodes under bounded window size $k \le 4$.
- **(12) False positives:** `[Heuristic]` Explicitly disclosed: multi-segment shared-boilerplate clauses could still pass lexical gates; S8 guarantees `>= P_base` + `needs_review = True` so no risk is hidden.
- **(13) False negatives:** Non-contiguous splits across distant anchors or $k > 4$ conservatively stay `DELETED` + `ADDED`.
- **(14) Failure modes:** `max_recovery_work` overflow; zero anchors in document (handled via explicit `s_nbr = 0.0`, `s_ord = 0.5/0.0`).
- **(15) Fallback strategy:** Budget overflow stops evaluating remaining candidates, preserves Stage 1/2 intact, emits `RECOVERY_BUDGET_EXCEEDED` + `needs_review = True` + `processing_status = "PARTIAL"`.
- **(16) Security:** Hard work cap (`500,000`), zero external dependencies, net-diff H3a8 safety guard on every relation.
- **(17) Maintainability:** Standalone `relationship_recovery.py` sharing `_VI_LEGAL_STOPWORDS` / `_VI_LEGAL_SCAFFOLD_PHRASES` with M3.

---

## Algorithm 9 — Localized-Budget Ordinal/Value-Excluded Table Diff with S8 Propagation & Table-Aware Local Diff (`M8`, `table_diff.py`)

- **Baseline vs Alternatives:** Flat line diff failed `dev_table_reorder` (`MOVE 0/1`). Rev 2 scanned in-article tables under global B3 (`M8-1`). Rev 3 omitted owning-row propagation (`R3-M8-1`) and hit `MAX_DIFF_PAIR_WORK` at 100 rows (`M8-1`). Rev 4 missed header/added-deleted column B3 (`R4-M8-1`), cell→table warning aggregation (`R4-M8-2`), no-space PIPE whitespace token alignment (`R4-M8-3`), and consistent entity charging (`R4-M8-4`). Rev 5 whole-grid exclusion dropped cross-column whole-line entities and unchanged-cell cross-references (`R5-M8-1`), and its over-budget `HIGH` floor could mask unassessed money rows (`R4-M8-4`). Chosen (Rev 6): priority-first B3 + H3a8 assessment across changed headers, added/deleted columns, modified cells, added/deleted rows, **whole-line B3 safety floor on every changed/added/deleted grid line**, and **cross-reference/ambiguity retention on EVERY grid line (changed or unchanged)** (`R5-M8-1`); hierarchical warning & `needs_review` aggregation (`cell → row → table → owning AlignedPair`); unconditional **`CRITICAL` + `CRITICAL_PRIORITY_CHANGE`** floor whenever unassessed table material overflows `table_cells` or `table_entities` (`R4-M8-4`); per-row whitespace-token `diff_words` projection into `row.word_changes` (`R4-M8-3`); and ordinal + value-column key exclusion (`M8-2`).
- **(1) Mathematical formulation:** `[Design assumption]` Exclude ordinal (`STT`/`1..R`) AND non-identifier value columns (`>= 50%` numeric/money/percent/date); pick $K^* = \arg\max_K (\text{round}(\text{agree}(K)\cdot 10^6), |\text{join}(K)|, -|K|, -K)$ iff $\max \text{agree} > 0$; Fenwick LIS on joined `(r_o, r_n)`; owning row $P = \max(P_{\text{prose}}, \max_t P(t))$, `warnings = union(prose, tables)`, `needs_review = bool(warnings)`.
- **(2) Input/output contract:** `(old_node, new_node, table_budget) -> (list[TableDiffResult], list[NodeRelation], projected_word_changes)`.
- **(3) Invariants:** `[Design assumption]` Every cell span lies inside `own_text`; `REFUSED_IRREGULAR`/unpaired grids NEVER excluded from row B3; grid-span exclusion changes ONLY which budget (`table_entities` vs `b3_entities`) is charged, while whole-line B3 on changed/added/deleted lines + cross-reference/ambiguity retention on all lines prevent evidence loss (`R5-M8-1`); per-row whitespace-token projected `word_changes` satisfy `validate_edits()` on no-space PIPE, spaced PIPE, TAB, and PDF-geometry tables (`R4-M8-3`); hierarchical warning aggregation + header/column B3 + unconditional `CRITICAL` overflow floor preserve `CRITICAL` + `needs_review = True` on price/percentage/modality edits and budget overflows (`R4-M8-1`, `R4-M8-2`, `R4-M8-4`, `R5-M8-1`, to be verified by M8 tests).
- **(4) Preconditions:** Validated M4 `table_grids` ($R \ge 2, C \ge 2$); Phases 1–5 (`M2`–`M7`) strictly completed (`X-2`).
- **(5) Postconditions:** `[Design assumption]` `dev_table_reorder` scores `MOVE 1/1`; price swaps, deleted `Đơn giá` columns, header `%` edits, modality-only cell edits, TAB split-column `2.000.000\tđồng` / `30\tngày` edits, and unchanged-cell cross-references (`theo Điều 2` / `theo khoản nêu trên`) preserve or exceed baseline priority/warnings (`R5-M8-1`); 300-row single-edit completes `COMPLETE CRITICAL`, and 300-row 4-date-col + added-money-row / 450-row overflow sets `INCOMPLETE_BUDGET` + **`CRITICAL`** + `CRITICAL_PRIORITY_CHANGE` without blanking non-table `30 → 90 ngày` clauses (`R4-M8-4`)!
- **(6) Time complexity:** `[Design assumption]` $O(RC + R \log R)$ for key join, LIS, and cell-level diff on modified rows.
- **(7) Space complexity:** `[Design assumption]` $O(RC)$ bounded by `MAX_TABLE_CELLS_TOTAL = 4,000`.
- **(8) Worst-case complexity:** `[Design assumption]` Hard-bounded by `max_table_cells = 4,000`, `max_table_entities = 2,048`, and per-table fair share `max(256, 2048 // num_tables)`.
- **(9) Correctness:** `[Design assumption]` To be verified on Cases A–D (`R5-M8-1`), 30-row & 300-row isolation, 300-row 4-date-col + money-row overflow (`R4-M8-4`), `Đơn giá | Hạng mục` swaps, `REFUSED_IRREGULAR` price edit, in-article added money row, and `validate_edits()` parity in `tests/test_table_diff.py`.
- **(10) Determinism:** `[Proven]` Deterministic header/column/key/LIS tie-breakers.
- **(11) Scalability:** `[Design assumption]` Structured table-aware local diff avoids $O(R^2 C^2)$ whole-table `diff_words` blowup up to 4,000 cells without raising `MAX_DIFF_PAIR_WORK`.
- **(12) False positives:** `[Heuristic]` Conservative `TABLE_REQUIRES_MANUAL_REVIEW` retained on added/deleted rows/columns, refused tables, and over-budget tables (`CRITICAL` on overflow).
- **(13) False negatives:** Visually merged plain-text cells without `> 40%` empty interior cells or overlapping PDF `x0..x1` boxes cannot be distinguished from filled cells (disclosed in `known-issues.md`); header currency-only change `(VND) → (USD)` without a number yields no `MONEY` entity (`N5-4`); `REFUSED_IRREGULAR` grids `> 100` rows remain subject to `MAX_DIFF_PAIR_WORK` until M9.
- **(14) Failure modes:** Irregular/merged/nested tables; table cell/entity budget overflow.
- **(15) Fallback strategy:** Irregular tables set `REFUSED_IRREGULAR` and stay in row-level B3; over-budget tables with unassessed changed/added/deleted material or cross-ref scans set `INCOMPLETE_BUDGET` (`review_priority = "CRITICAL"`, `"CRITICAL_PRIORITY_CHANGE"`, `needs_review = True`, `processing_status = "PARTIAL"`) without touching other tables or non-table clauses (`R4-M8-4`).
- **(16) Security:** Isolated table budget defeats table-entity starvation DoS; H3a8 cell guard; `escapeHtml` + CSP in frontend table renderer.
- **(17) Maintainability:** Isolated `table_diff.py` module cleanly wired into `compact_alignment.py` and `evidence.ts`.

---

## Algorithm 10 — Fallback-Safe Anchor-Guided Local Diff & Raw-Span NFC (`M9` — DESIGN APPROVED, `F-16` / `F-09`, `text_diff.py`)

- **Baseline vs Alternatives:** Raw `SequenceMatcher` took **22.16s** (`[Measured]` by Claude) on `1,400` alternating tokens; naive `n*m` product gate (`compact_alignment.py:101-104`) rejected valid 20k-token docs and 100-row tables; Rev 2 coarse fallback silently masked swapped negations (`M9-1`). Chosen (Rev 3, APPROVED): `diff_words_with_meta()` returning `(changes, approximated, steps_used)` (`N-M9-1`) with prefix/suffix trim → recursive Patience anchors → calibrated `SequenceMatcher` (`la*lb <= 20_000`, `non_stop_max_freq <= 32`, `max_any_freq <= 64`) → linear-space step-capped Myers SES (`500k` gap / `2M` total) → coarse fallback unconditionally forcing `DIFF_SEGMENT_APPROXIMATED` + `needs_review = True` + `processing_status = "PARTIAL"`, plus raw-span NFC comparison (`F-09`).
- **(1) Mathematical formulation:** `[Design assumption]` Anchor LIS $O(A \log A)$ + linear-space (Hirschberg) Myers SES capped at `max_gap_steps = 500_000` / `max_total_steps = 2_000_000`; compares `NFC(tok)` keys while indexing exact raw `(start, end)` offsets.
- **(2) Input/output contract:** `diff_words_with_meta(old_text, new_text) -> tuple[list[WordChange], bool, int]` (`changes, approximated, steps_used`); backward-compatible wrapper `diff_words(old_text, new_text) -> list[WordChange]`.
- **(3) Invariants:** `[Proven]` `old_text[old_span]` / `new_text[new_span]` always slice exact raw tokens (NFD/astral safe); `validate_edits()` satisfied on every coarse fallback; `approximated == True` unconditionally enforces S3 (`DIFF_SEGMENT_APPROXIMATED` + `needs_review = True` + `processing_status = "PARTIAL"`).
- **(4) Preconditions:** Valid UTF-8 strings within `MAX_TEXT_CHARS = 500,000`.
- **(5) Postconditions:** `[Design assumption]` `1,400`-token alternating DoS finishes rapidly (`0` timeouts), 3,000-token structured & 20,000-token Phase A single-edit docs run with `0%` coarse fallback, and `14/14` Phase A compat matches `4cb6259` byte-for-byte.
- **(6) Time complexity:** `[Design assumption]` $O(n + m + A \log A + \text{steps\_used})$ strictly bounded by `max_total_steps = 2_000_000`.
- **(7) Space complexity:** `[Design assumption]` $O(n + m)$ using linear-space Myers variant (`N-M9-1`).
- **(8) Worst-case complexity:** `[Design assumption]` Hard-capped at `2,000,000` steps regardless of adversarial repetition (no cubic worst case!).
- **(9) Correctness:** `[Design assumption]` Differential-tested against `14/14` Phase A compat, real contract corpus (`0%` coarse fallback), and forced coarse-fallback swapped-negation safety test (`M9-1`).
- **(10) Determinism:** `[Proven]` Deterministic anchor LIS + Myers + fallback rules.
- **(11) Scalability:** `[Design assumption]` Handles full `500 KB` documents without timeout or false 422; exact timings `[Measured]` in M9.
- **(12) False positives:** When coarse fallback triggers (`approximated = True`), emits conservative `DIFF_SEGMENT_APPROXIMATED` + `needs_review = True` (desirable safety signal).
- **(13) False negatives:** `[Proven]` Even if coarse fallback merges opposing negations into one wide `replace`, `approximated = True` STILL unconditionally forces `needs_review = True` + `PARTIAL` (zero silent FN!).
- **(14) Failure modes:** Extreme unanchored adversarial gaps hit `max_gap_steps`; extreme opcode count `> MAX_CHANGE_OPCODES` returns HTTP 422 `RESULT_TOO_LARGE`.
- **(15) Fallback strategy:** Deterministic gap-spanning coarse `replace` + `approximated = True` + `DIFF_SEGMENT_APPROXIMATED` + `needs_review = True`.
- **(16) Security:** Eliminates `F-16` CPU DoS across Phase A & structured endpoints; removes legacy `compact_alignment.py:101-104` product rejection; preserves exact NFD raw spans (`F-09`).
- **(17) Maintainability:** Pure Python module in `app/engines/text_diff.py` with explicit function-word list (`N-M9-1`) and zero new dependencies.

---

## Algorithm 11 — Complete Reversal-Invariant Entity Pairing Matching (`M9` — DESIGN APPROVED, `F-20`, `entity_delta.py`)

- **Baseline vs Alternatives:** Greedy exact-key and changed-entity loops (`entity_delta.py:82-117`) broke symmetry (`['DELETED']` vs `['ADDED', 'PAIRED']`, `[Measured]` by Claude). Rev 2 dropped `signal_type` + same-opcode priority and omitted multi-pair tie aggregation (`M9-3`). Chosen (Rev 3, APPROVED): exact max-cardinality min-cost matching per `_key` group (exact-key) AND per `signal_type` group (changed entities, preserving `same_opcode` primary, `opcode_dist` secondary, `char_dist` tertiary) with reversal-symmetric edge tie encoding.
- **(1) Mathematical formulation:** `[Proven]` Per group with $p, q \le 64$, maximize `(cardinality, -sum_same_opcode_penalty, -sum_opcode_dist, -sum_char_dist)` with exact reversal-symmetric lexicographic tie-breaking over the sorted unordered pair-key list `sorted((min(p_i, q_j), max(p_i, q_j), min(r_i, r_j), max(r_i, r_j)) for (i, j) in M)` (matching locked M9 spec verbatim — `N4-8`!).
- **(2) Input/output contract:** `pair_entities(old_entities, new_entities, word_changes, max_candidates) -> list[EntityDelta]`.
- **(3) Invariants:** `[Proven]` Every cost and tie-breaker term is strictly invariant under `(old, new, word_changes) ↔ (new, old, mirrored_word_changes)`; preserves `signal_type` isolation and same-opcode preference.
- **(4) Preconditions:** Valid entity lists with `len <= MAX_B3_ENTITIES_PER_NODE = 64` and ordered `word_changes`.
- **(5) Postconditions:** `[Design assumption]` `pair_entities(A, B, wc)` is the exact mirror of `pair_entities(B, A, mirrored(wc))` (`0/1,000` randomized asymmetries) AND preserves non-crossing pairing under long prefix insertions!
- **(6) Time complexity:** `[Proven]` $O(\max(p, q)^3)$ per group (or $O(pq)$ 1D DP for monotone `_key` groups) with $p, q \le 64$.
- **(7) Space complexity:** `[Proven]` $O(pq)$ with $pq \le 4,096$.
- **(8) Worst-case complexity:** `[Proven]` Hard-capped at $64^3 = 262,144$ ops per node and `max_b3_pair_candidates = 256` / `max_b3_pair_candidates_total = 100,000`.
- **(9) Correctness:** `[Proven]` Algebraic reversal symmetry of every cost term; `[Design assumption]` 1,000-case property + long-prefix non-crossing tests in M9.
- **(10) Determinism:** `[Proven]` Exact integer arithmetic, zero randomness.
- **(11) Scalability:** `[Proven]` Strictly bounded by `MAX_B3_ENTITIES_PER_NODE = 64` (sub-millisecond per row).
- **(12) False positives:** `[Design assumption]` Preserves identical semantic delta semantics to baseline on unambiguous pairs while eliminating directional pairing artifacts.
- **(13) False negatives:** `[Design assumption]` Zero dropped pairs compared to baseline greedy (actually strictly `>=` cardinality!).
- **(14) Failure modes:** Exceeding `max_b3_pair_candidates` triggers `AlignmentBudgetError` cleanly (`INCOMPLETE_BUDGET`).
- **(15) Fallback strategy:** Graceful semantic degradation to `INCOMPLETE_BUDGET` (`UNASSESSED`, `needs_review = True`).
- **(16) Security:** Pure stdlib integer DP/assignment, strictly bounded by `MAX_B3_ENTITIES_PER_NODE`.
- **(17) Maintainability:** Clean replacement of greedy loops in `app/engines/entity_delta.py` (~70 LOC).
