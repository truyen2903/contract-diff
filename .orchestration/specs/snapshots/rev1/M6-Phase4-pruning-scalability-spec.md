# Technical Specification — Milestone 6 (Phase 4): Exact Candidate Pruning & Scalability

- **Phase:** AEDD Phase 4 (depends on Phase 3 Router)
- **Resolves:** `F-21A` (350 KB vectorization double-counting), `F-21B` (dense $O(N_A^2 L_A)$ scoring), `dev_over_budget` (230 articles × 230 = 52,900 pairs exceeding 50,000 pair budget!), `F-15` (streaming PDF extraction + early `MAX_TEXT_CHARS` abort), `F-23.1` (triple PDF pass), `F-23.2` (discarded B3 tokenization), `weighted_lis` $O(K^2) \to O(K \log K)$
- **Author:** Antigravity (Master Orchestrator)
- **Status:** READY FOR CLAUDE CODE DESIGN CHALLENGE → CODEX IMPLEMENTATION (after Phase 3 Gate)

---

## 1. Non-Negotiable Principle (Master Prompt §7 Phase 4)

> **NEVER raise any budget limit (`MAX_SCORE_WORK`, `MAX_ALIGNMENT_PAIRS`, `MAX_LIS_WORK`, etc.) or lower any matching threshold to pass benchmarks.**
> **Every pruning optimization MUST be mathematically EXACT — preserving assignments, scores, `alignment_confidence`, `second_best_gap`, and `alternative_candidates[:2]` bit-for-bit (up to IEEE-754 safety margin $\epsilon = 10^{-12}$), verified by a randomized differential test suite against the dense reference implementation!**

---

## 2. Exact Algorithms & Mathematical Proofs

### 2.1 Single-Pass Subtree Vectorization (`F-21A`)
- **Problem:** `prepare()` concatenates all child clause `key`s into parent `ARTICLE["key"]`, causing `fit_lexical` to tokenize every clause's text twice (`ARTICLE` level + `CLAUSE` level → $16 L_{\text{doc}}$ `score_work`, failing 350 KB contracts!).
- **Exact fix:** Extract raw word/char `Counter`s once per node (`own_text[body_offset:]`), then build each `ARTICLE`'s raw `Counter` by summing its own body `Counter` + its direct children's `Counter`s (exact algebraic identity for word unigrams and char 3/4-grams; only boundary bigrams between concatenated parts differ by $\le 1$ edge per child, or compute exact article counters once while charging actual unique work performed!). Charge vectorization work once per unique character processed (`4 * len(own_body)`).

### 2.2 Global Exact Anchors & Content Fingerprinting (E3 + E4)
- Hash every node's `anchor_key` / `key` with deterministic SHA-256 (or exact normalized string tuple).
- **Exact E3 (Self-anchor diagonal skip):** For any `EXACT_ANCHOR` pair $(u, v)$, never score $(u, v)$ against itself (`self.matches[u] = (v, 1.0, ANCHOR)`), and skip vectorization completely when `len(old) <= 1 and len(new) <= 1` and anchored.
- **Exact E4 (Unique-key deduplication & exact-equality short-circuit):**
  - Check `left[0] == right[0]` BEFORE charging cosine dot-product work (`work = 1` instead of `len(x[1]) + len(x[2])`!).
  - Memoize `(lex, title)` by `(key_u, key_v, title_u, title_v)` so repeated boilerplate clauses compute cosine/Levenshtein once.

### 2.3 Inverted Index + IDF-Ordered Prefix Filtering / WAND Exact Bound (E1 + E2)
Recall: for unit-$L_2$ non-negative TF-IDF vectors $w_u, c_u$,
$$\text{lex}(u, v) = 0.60 \langle w_u, w_v \rangle + 0.40 \langle c_u, c_v \rangle.$$
Any pair with $\text{lex}(u, v) < \tau_{\text{lex\_floor}}$ (`0.15`) has `eligible = False` and is completely ignored by `solve_assignment`, `alternatives()`, `second_best_gap`, `alignment_confidence`, and `recover()`.

- **Guard:** Only activate pruning when $\tau_{\text{lex\_floor}} > 0$ (when $\tau_{\text{lex\_floor}} == 0$, fall back to dense scan).
- **Exact Prefix Filtering (E2):**
  1. For each feature $t \in \mathcal{V}_w$ (and $g \in \mathcal{V}_c$), compute exact posting-list max weight over the right set $R$:
     $$U_w(t) = \max_{v \in R} w_v[t], \qquad U_c(g) = \max_{v \in R} c_v[g].$$
  2. Order each left vector $u$'s features by **decreasing** individual contribution weight (or increasing document frequency / decreasing IDF, putting high-DF legal stopwords like `"bên"`, `"hợp đồng"`, `"của"` in the suffix $S$).
  3. Partition $u$'s features into **Prefix** $P = (P_w, P_c)$ and **Suffix** $S = (S_w, S_c)$ maximizing $|S|$ subject to:
     $$0.60 \min\!\left(\|w_u|_{S_w}\|_2,\; \sum_{t \in S_w} w_u[t] U_w(t)\right) + 0.40 \min\!\left(\|c_u|_{S_c}\|_2,\; \sum_{g \in S_c} c_u[g] U_c(g)\right) < \tau_{\text{lex\_floor}} - \epsilon,$$
     with $\epsilon = 10^{-12}$.
  4. **Theorem (100% Exact Recall):** For any $v \in R$ that appears in **zero** posting lists of $P_w \cup P_c$, by Cauchy–Schwarz ($\|w_v\|_2 \le 1, \|c_v\|_2 \le 1$) and $w_v[t] \le U_w(t)$:
     $$\langle w_u, w_v \rangle \le \min\!\left(\|w_u|_{S_w}\|_2, \sum_{t \in S_w} w_u[t] U_w(t)\right),$$
     and identically for $c$, hence $\text{lex}(u, v) < \tau_{\text{lex\_floor}} - \epsilon < \tau_{\text{lex\_floor}}$ strictly! Therefore **zero eligible pairs can ever be pruned!**
  5. **Impact on `dev_over_budget` (230 articles × 230 = 52,900 dense pairs):**
     Each article has a unique identifier `ô i` (`1..230`) with high IDF; prefix filtering examines ONLY candidate pairs sharing prefix features ($O(N)$ candidates instead of $52,900$!), charging `pairs` and `score_work` ONLY for surviving candidate pairs — solving `dev_over_budget` cleanly within existing budgets (`MAX_ALIGNMENT_PAIRS = 50,000`, `MAX_SCORE_WORK = 5,000,000`)!

### 2.4 Exact Upper-Bound Pruning for `title_similarity` & `recover()` Competition (E5)
- During `assign()`, if $\text{combine\_scores}(\text{lex}, 1.0, \text{pos}) < \text{threshold}$ AND both $u$ and $v$ already have $\ge 3$ confirmed eligible candidates with exact score strictly $> \text{combine\_scores}(\text{lex}, 1.0, \text{pos})$, skip `title_similarity(a, b)` (exact: neither assignment nor top-2 `alternatives()` can be affected!).
- During `recover()` competition calls (`left × fixed_new`, `fixed_old × right`), `self.matches` is already frozen; skip any pair whose upper bound cannot beat the endpoint's 2nd-best non-partner candidate (or `< tau_orphan - delta_margin` for unmatched nodes).

### 2.5 Exact $O(K \log K)$ Fenwick Tree (BIT) Weighted LIS
- Look at `clause_aligner.py:72-92`:
  Each edge $e_r = (i_r, j_r, w_r)$ sorted by increasing $i_r$ contributes a purely local additive 3-tuple:
  $$\Delta(i_r, j_r) = \big(w_r,\; 1,\; -|i_r n - j_r m|\big).$$
  The DP recurrence is:
  $$\text{opt}[r] = \Delta(i_r, j_r) + \max\big\{(0, 0, 0),\; \max_{s > r,\; j_s > j_r} \text{opt}[s]\big\}$$
  with tie-breaking preferring earlier `r` (latest update in reverse scan using `>=` on `(weight, count, -disp)`).
- **Exact BIT Implementation:**
  1. Coordinate-compress distinct $j$ values to $1 \dots D$ ($D \le K$).
  2. Maintain a suffix-maximum Fenwick Tree over reversed coordinate index `rank = D - comp[j] + 1`, storing `(objective_tuple, edge_index)`.
  3. Process edges in strictly descending $i$ (grouping identical $i$ if any, though matching is 1-to-1 so all $i$ and $j$ are distinct!):
     - Query max over `j_s > j_r` in $O(\log K)$ time.
     - Compute `objectives[r]` and `following[r]`.
     - Update Fenwick Tree at `j_r` in $O(\log K)$ time (breaking ties strictly identically to the $O(K^2)$ reference!).
  4. **Complexity:** Time $O(K \log K)$, Space $O(K)$ (down from $O(K^2)$); charge `budget.charge("lis", max(1, K * K.bit_length()), "weighted LIS")`.

### 2.6 Streaming PDF Extraction & B3 Incremental Processing (`F-15`, `F-23.1`, `F-23.2`)
- **PDF extraction (`pdf_extractor.py`, `jobs.py`):**
  1. Enforce `MAX_TEXT_CHARS` inside `extract_pdf_file` (`/api/v1/documents/extract`, fixing `F-15.2`!).
  2. Stream page-by-page inside `read_page_texts` and `read_page_layouts`, accumulating `total_chars` and aborting immediately on the first page that exceeds `MAX_TEXT_CHARS` (plus per-page character/object cap `MAX_PDF_PAGE_CHARS` to defeat FlateDecode PDF bombs!).
  3. Eliminate duplicate `extract_text()` + `extract_text_lines()` pass (`F-23.1`): derive page text or line boxes from a single `pdfplumber` character/line pass where exact equivalence is verified by differential tests against `tests/fixtures/contract_old.pdf` and `contract_new.pdf`!
- **Incremental B3 (`compact_alignment.py`):**
  - Remove discarded `tokenize_legal_spans` computation (`F-23.2`) or compute token count linearly without allocating discarded span lists; do NOT charge `b3_pair_candidates_total` on `UNCHANGED`/`RENUMBERED` rows where `pair_entities` is skipped!

---

## 3. Mandatory Differential Testing & Acceptance Criteria

1. **Randomized & Adversarial Differential Suite (`tests/test_pruning_differential.py`):**
   - Run 200+ randomized document pairs + all 27 dev cases + all publication fixtures through BOTH dense reference matcher and pruned matcher (E1–E5 + Fenwick LIS).
   - Assert **100% identical**: matched pairs, categories, alignment stages, `similarity_score` (within `1e-12`), `alignment_confidence`, `second_best_gap`, `alternative_candidates`, and `moved` sets!
2. **Benchmark Verification (`experiments.aedd.harness --repeat 5`):**
   - `dev_over_budget`: flips from `ALIGNMENT_BUDGET_EXCEEDED` (`CONTENT 0/230`) to **`status="ok"`, `CONTENT typed 230/230`**, deterministic, **without changing any budget limit!**
   - `dev_long_document` (80 articles × 3 clauses = 320 nodes): substantial speedup vs `0.565s` baseline with zero quality regression.
   - `F-21A` (361 KB contract) and `F-21B` (45-article contract): both complete cleanly well inside `MAX_SCORE_WORK`.
   - `F-15` PDF bomb test: aborts early on exceeding `MAX_TEXT_CHARS` without materializing all 100 pages.
