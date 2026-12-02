# Technical Specification — Milestone 6 (Phase 4): Exact Candidate Pruning, Boundary-Exact Vectorization & Fenwick LIS

- **Phase:** AEDD Phase 4 (depends on `M5` Adaptive Router; differential reference is **post-M3 + post-M5** dense matcher per `C-5`)
- **Shared Contract:** Conforms strictly to `.orchestration/specs/SHARED-DATA-MODEL.md`
- **Resolves:** `F-21A`, `F-21B`, `dev_over_budget`, `F-23.1`, `F-23.2`, `weighted_lis` $O(K^2) \to O(K \log K)$, plus Claude Design Challenge findings `M6-1`, `M6-2`, `M6-3`, `M6-4`, `C-4`, `C-5`
- **Note on `F-15.2` (`M6-3`):** Streaming PDF `MAX_TEXT_CHARS`, `_GlyphBudgetDevice`, and `page.flush_cache()` are already delivered in early P0 hotfix `SEC-F15.2`! OS-level worker memory cap is scheduled in `M9`.
- **Author:** Antigravity (Master Orchestrator) — Revision 2 (post-Claude Design Challenge)
- **Status:** `DESIGN_CHALLENGE_REQUIRED` (batched into Claude Master Package #02)

---

## 1. Non-Negotiable Principle (Master Prompt §7 Phase 4)

> **NEVER raise any existing budget limit (`MAX_SCORE_WORK`, `MAX_ALIGNMENT_PAIRS`, `MAX_LIS_WORK`) or lower any matching threshold to pass benchmarks.**
> **Every pruning optimization MUST be mathematically exact across EVERY code branch (including empty keys, `tau_lex_floor == 0`, equal scores, and scope changes) — proved analytically and verified differentially against the post-M3 + post-M5 dense reference!**

---

## 2. Exact Algorithms & Proofs

### 2.1 Boundary-Exact Single-Pass Subtree Vectorization (`F-21A`, Resolves `M6-2`)
- **Root cause (`M6-2`):** Naive summation of child word/char `Counter`s drops cross-boundary word bigrams and char 3/4-grams spanning the `" "` join in `clause_aligner.py:66-68` (`content_key(" ".join(parts))`), violating bit-exactness.
- **Bit-exact single-pass construction:**
  1. For each leaf/clause node (and each article's own body), tokenize and extract its word unigram+bigram `Counter` AND char 3/4-gram `Counter` **once**, ALSO recording `(first_word, last_word)` and `(prefix_3chars, suffix_3chars)` of its non-empty `content_key`.
  2. For an `ARTICLE` with non-empty `parts = [p_0, p_1, ..., p_k]`:
     - Sum the precomputed child Counters.
     - For each adjacent pair `(p_r, p_{r+1})` joined by `" "` (exactly `k` boundaries total!):
       - Add the exact **1 boundary word bigram** `(last_word(p_r), first_word(p_{r+1}))`.
       - Add the exact **boundary char 3-grams and 4-grams** spanning the `" "` separator between `suffix_3chars(p_r)` and `prefix_3chars(p_{r+1})` (at most 5 n-grams per boundary!).
  3. **Exactness Proof:** Because `content_key(" ".join(parts))` joins normalized non-empty parts with a single ASCII space `" "`, every word unigram lies inside one `p_r`, every word bigram lies either inside one `p_r` or across one adjacent boundary `(p_r, p_{r+1})`, and every char 3/4-gram lies either inside one `p_r` or crosses the single space between `suffix_3chars(p_r)` and `prefix_3chars(p_{r+1})` (since single-char parts are handled by keeping boundary slice up to 3 chars concatenated across consecutive short parts!). Thus the summed+boundary Counter is **100% key-for-key, count-for-count identical** to tokenizing `" ".join(parts)` from scratch!
  4. Charge vectorization work once per unique body character (`4 * len(own_body)`) plus boundary joins (`O(k)`). Solves `F-21A` (361 KB contract) with zero double-counting!

### 2.2 Global Anchors, Unique-Key Deduplication & Equal-Key Hash Join (`E3`, `E4`, Resolves `M6-1`)
1. **E3 (Exact anchor skip):** Anchored pairs $(u, v)$ never score $(u, v)$ against themselves.
2. **E4 (Exact-equality short-circuit & memoization):** Check `left[0] == right[0]` BEFORE charging cosine dot-product work (`work = 1`), and memoize `(lex, title)` by `(key_u, key_v, title_u, title_v)`.
3. **MANDATORY Equal-Key Hash Join BEFORE E2 Prefix Filtering (Resolves `M6-1` CRITICAL):**
   - Look at `similarity.py:84-85`: `if left[0] == right[0]: return 1.0`.
   - When `key == ""` (empty or punctuation-only bodies like `Điều 5` → `Điều 7` with no title/body!), both feature vectors `w_u, c_u` are **empty**, so `(u, v)` appears in **zero** posting lists even though `lexical_similarity == 1.0`!
   - **Exact Fix:** Before running E2 prefix filtering, build `right_by_key: dict[str, list[NodeID]]` over `right`. For every `u in left`, unconditionally insert ALL `v in right_by_key.get(key(u), ())` into `candidates[u]`!
   - **Result:** Every equal-key pair — including empty bodies (`key == ""`), punctuation-only bodies, and short identical keys below anchor length 20 — is **100% guaranteed** to survive candidate generation!

### 2.3 Inverted Index + IDF-Ordered Dual-Channel Prefix Filtering (`E1` + `E2`, Resolves `M6-1`, `M6-4`)
- **Guard:** Activate ONLY when `tau_lex_floor > 0` (when `tau_lex_floor == 0`, execute exact dense scan).
- For every feature $t \in \mathcal{V}_w, g \in \mathcal{V}_c$, compute right posting list `post_w[t]`, `post_c[g]` and exact max weight $U_w(t) = \max_{v \in R} w_v[t]$, $U_c(g) = \max_{v \in R} c_v[g]$.
- Order features of each `u in left` by decreasing IDF (high-DF legal stopwords placed in suffix $S$).
- Maximize suffix $S = (S_w, S_c)$ subject to:
  $$0.60 \min\!\left(\|w_u|_{S_w}\|_2,\; \sum_{t \in S_w} w_u[t] U_w(t)\right) + 0.40 \min\!\left(\|c_u|_{S_c}\|_2,\; \sum_{g \in S_c} c_u[g] U_c(g)\right) < \tau_{\text{lex\_floor}} - 10^{-12}.$$
- **Complete Exactness Theorem (Covering ALL Branches of `lexical_similarity`):**
  For any pair `(u, v)`:
  - Branch 1 (`key(u) == key(v)`): unconditionally included by §2.2 Equal-Key Hash Join!
  - Branch 2 (`key(u) != key(v)` and `lex(u, v) >= tau_lex_floor`): since `key(u) != key(v)`, `lex(u, v) = 0.60 <w_u, w_v> + 0.40 <c_u, c_v>`. If `v` appeared in zero posting lists of $P_w \cup P_c$, then by Cauchy–Schwarz and $w_v[t] \le U_w(t)$, `lex(u, v) < tau_lex_floor - 1e-12 < tau_lex_floor`, contradiction! Therefore **ZERO eligible pairs can EVER be missed across ANY branch of `lexical_similarity`!**
- **Budget & Pruned-Entry Semantics (Resolves `M6-4` & `C-4`):**
  1. **Owner-visible budget refinement (documented in `SHARED-DATA-MODEL.md §4`):** `budget.charge("pairs", ...)` charges **post-E2 surviving candidate pairs** (on `dev_over_budget`: Claude already verified `4,003` survivors out of `52,900` dense pairs, `~467k` `score_work` well within `50,000` / `5,000,000`!), AND a new resource `index_postings` (`MAX_INDEX_POSTINGS = 2_000_000`) bounds posting-list traversal so dense all-identical-word adversarial inputs cannot bypass budgets!
  2. **Missing pruned entries in `assign()` (`clause_aligner.py:175`):** Read `entry = self.scores[u].get(v)`. If `entry is None`, append `None` to `matrix` (equivalent to `eligible=False`, zero `KeyError`!).
  3. **E5 Lazy Title Recomputation Across Scope Changes (`M6-4`):** Store `title_pending` flag when E5 upper-bound skips `title_similarity` during `LOCAL`; if a pair later enters `ORPHAN` (different formula without position) and its upper bound now meets the `ORPHAN` eligibility or top-2 alternative threshold, evaluate `title_similarity` lazily!

### 2.4 Exact $O(K \log K)$ Fenwick Tree `weighted_lis` (Resolves `M6-4`)
Match `clause_aligner.py:72-92` **bit-for-bit**, including BOTH tie-breaking rules:
- Coordinate-compress distinct `j` values to $1 \dots D$ ($D \le K$), reversed rank `rk = D - comp[j] + 1`.
- Store tuple `((weight, count, -disp), -edge_index)` in suffix-max BIT:
  1. **Successor tie rule (`clause_aligner.py:81` strict `>`):** Comparing `((obj_s), -s)` with standard `>` selects highest `obj_s`, and on exact tie selects largest `-s` = **smallest index `s`** (identical to scanning `s = r+1 .. K-1` with strict `>`!).
  2. **Start tie rule (`clause_aligner.py:86` `>=` in reverse scan):** Keep `best` updated with `objectives[r] >= objectives[best]` while scanning `r` from `K-1` down to `0`, choosing the **smallest start index `r`** on exact tie!
- Charge `budget.charge("lis", max(1, K * K.bit_length()), "weighted LIS")`.
- *(No unverified millisecond claim — actual empirical timings for $K = 50, 200, 500, 1500, 3000$ will be recorded in the benchmark report!)*

### 2.5 Remaining Redundant-Work Fixes (`F-23.1`, `F-23.2`)
- **`F-23.1`:** Where differential tests on `tests/fixtures/contract_old.pdf` and `contract_new.pdf` confirm exact equivalence, reuse `pdfplumber`'s single-pass layout extraction instead of extracting page text twice. (Keep strict `page.flush_cache()` from `SEC-F15.2`!)
- **`F-23.2`:** Eliminate discarded `tokenize_legal_spans` list allocation in `compact_alignment.py`; do not charge `b3_pair_candidates_total` when `pair_entities` is skipped on `UNCHANGED`/`RENUMBERED` rows.

---

## 3. Mandatory Differential Verification & Acceptance Criteria
1. **`tests/test_pruning_differential.py`:**
   - Differential suite comparing pruned matcher (E1–E5 + boundary-exact vectorization + Fenwick LIS) against the **post-M3 + post-M5 dense reference** on:
     - 200+ randomized document pairs
     - Empty bodies (`key == ""`) and punctuation-only bodies (`M6-1`)
     - Short identical keys (`len < 20`) (`M6-1`)
     - `tau_lex_floor == 0` fallback (`M6-4`)
     - Equal-score ties and `LOCAL → ORPHAN` scope transitions (`M6-4`)
     - All 27 dev cases + all publication fixtures
   - Assert **100% bit-exact**: article feature Counters (`M6-2`), matched pairs, categories, stages, `similarity_score` (`<= 1e-12`), `alignment_confidence`, `second_best_gap`, `alternative_candidates[:2]`, and `moved` sets!
2. **Fenwick LIS differential test:** 500 randomized permutations (including heavy weight/displacement ties) asserting 100% identical `stable` set vs $O(K^2)$ reference.
3. **Scalability & Benchmark Verification (`experiments.aedd.harness --repeat 5`):**
   - `dev_over_budget`: flips from `ALIGNMENT_BUDGET_EXCEEDED` to **`status="ok"`, `CONTENT typed 230/230`**, without raising any existing budget constant!
   - `F-21A` (361 KB contract) & `F-21B` (45-article contract) complete cleanly inside existing budgets.
   - Multi-point empirical runtime curve recorded for `weighted_lis` ($K = 50, 200, 500, 1500, 3000$) and prefix filtering.
   - Safety invariant (`C-2`), `14/14` Phase A compat, full pytest, Claude Gate 6 `APPROVED`.
