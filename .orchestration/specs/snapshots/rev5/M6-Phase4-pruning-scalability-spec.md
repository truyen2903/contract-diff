# Technical Specification — Milestone 6 (`P4-PRUNING`, Revision 3): Exact Candidate Pruning, Source-Verified Subtree Vectorization & Fenwick LIS

- **Phase:** AEDD Phase 4 (depends on `M5`; differential reference is **post-M3 + post-M5** dense matcher)
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 3)
- **Already Verified Sound by Claude (DO NOT REWORK):**
  - Equal-Key Hash Join for empty/identical keys (`M6-1` rev 1)
  - E2 dual-channel Cauchy–Schwarz / $U(t)$ exact prefix bound for unequal keys (`dev_over_budget`: `4,003` pairs, `0` eligible missed VERIFIED)
  - Missing pruned entry default (`None` in `assign()`)
  - Exact Fenwick Tree `weighted_lis` tie-breaking (`0/20,000` permutations VERIFIED!)
- **Revision 3 Fixes:** Resolves Claude Package #02 findings **`M6-1` (CRITICAL)** and **`M6-2` (MEDIUM)** + User Directive §9 (*Exact Pruning Re-Derivation from Actual Tokenization*)
- **Author:** Antigravity (Master Orchestrator) — Revision 3
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)

---

## 1. Source-Verified Bit-Exact Single-Pass Subtree Vectorization (Resolves `M6-1` CRITICAL)

Re-derived directly from **`app/engines/similarity.py:38-55`** (inspected verbatim):
- `word_features(text)`: extracts `words = re.findall(r"\w+", text)` and counts unigrams + consecutive pairs `zip(words, words[1:])`.
- `char_features(text)`: iterates `for word in text.split(): padded = " " + word + " "` and counts 3-grams and 4-grams **strictly inside each whitespace-separated word**!

### Exact Algebraic Identities for `joined = content_key(" ".join(parts)).lower()`
Let $p_0, p_1, \dots, p_k$ be the normalized lowercase `content_key` strings of an article's own body and its direct child clauses:
1. **`char_features` Identity (NO boundary char n-grams!):**
   Because `" ".join(parts).split()` equals the flat concatenation `[w for p in parts for w in p.split()]`, and `char_features` processes each whitespace-delimited word independently:
   $$\text{char\_features}(\text{joined}) \equiv \sum_{r=0}^{k} \text{char\_features}(p_r).$$
   *(Adding synthetic boundary char 3/4-grams was WRONG and is DELETED!)*
2. **`word_features` Identity (Boundary Bigrams Across Word-Bearing Parts ONLY!):**
   Let $W(p_r) = \text{re.findall}(\text{r"\textbackslash w+"}, p_r)$. Keep only the subsequence of **word-bearing** parts $q_0, q_1, \dots, q_m$ with $|W(q_j)| \ge 1$ (skipping empty `""` AND punctuation-only `"..."` parts!). Then the concatenated word list of `joined` is $W(q_0) + W(q_1) + \dots + W(q_m)$, so:
   $$\text{word\_features}(\text{joined}) \equiv \sum_{r=0}^{k} \text{word\_features}(p_r) + \sum_{j=0}^{m-1} \mathbf{1}_{\big(W(q_j)[-1],\; W(q_{j+1})[0]\big)}.$$
   *(Counterexample verified: `parts = ["bên a", "...", "giao"]` → word-bearing parts are `["bên a", "giao"]` → adds exact boundary bigram `("a", "giao")`, matching `word_features("bên a ... giao")` key-for-key and count-for-count!)*
3. **Complexity & Budget:** Compute `word_features(p_r)` and `char_features(p_r)` once per leaf/body node, charging `score_work` once per unique character (`4 * len(own_body)`) + `O(m)` boundary bigrams. Solves `F-21A` (361 KB contract) bit-exactly!

---

## 2. Complete Exact Pruning Suite (`E1`–`E5`) & Restated E5 Condition (Resolves `M6-2` MEDIUM)

1. **Preconditions & Fallback:** E1–E2 prefix filtering activates ONLY when `tau_lex_floor > 0`; when `tau_lex_floor == 0`, execute exact dense scan.
2. **Equal-Key Hash Join (before E2):** For every `u in left`, unconditionally add ALL `v in right_by_key.get(key(u), ())` to `candidates[u]` (covers `key == ""`, punctuation-only, short identical keys `< 20`).
3. **E1–E2 Dual-Channel IDF Prefix Filtering:** Suffix $(S_w, S_c)$ maximizes $|S|$ subject to $0.60 \min(\|w_u|_{S_w}\|_2, \sum_{S_w} w_u[t] U_w(t)) + 0.40 \min(\|c_u|_{S_c}\|_2, \sum_{S_c} c_u[g] U_c(g)) < \tau_{\text{lex\_floor}} - 10^{-12}$.
   - **Budget names (`SHARED-DATA-MODEL.md §4`):** Add `max_index_postings: int = config.MAX_INDEX_POSTINGS` (`2_000_000`) to `AlignmentBudget`; charge `"index_postings"` on posting traversal; charge `"pairs"` for post-E2 surviving candidate pairs (explicit owner-visible budget semantic update!); treat missing pruned entries `self.scores[u].get(v)` cleanly as `None` in `assign()`.
4. **E3 (Exact Anchor Skip) & E4 (Unique-Key Memoization):** Unchanged from Revision 2.
5. **E5 Exact Title Skip Condition (Restated Explicitly — Resolves `M6-2`):**
   During `assign()` for candidate `(u, v)` with lexical score `lex >= tau_lex_floor`:
   - Compute exact upper bound `ub = combine_scores(lex, 1.0, pos)` (since `title_similarity <= 1.0`).
   - **Exact Skip Condition:** Skip evaluating `title_similarity(a, b)` **iff ALL THREE hold:**
     1. `ub < threshold` (so `(u, v)` CANNOT be eligible for Hungarian assignment!), **AND**
     2. `u` already has `>= 3` confirmed eligible candidates in the current scope with exact score **strictly `> ub`**, **AND**
     3. `v` already has `>= 3` confirmed eligible candidates in the current scope with exact score **strictly `> ub`**!
     *(Proof: `alternatives()` keeps only top-2 non-partner candidates; with 3 strictly higher candidates on both endpoints, `(u, v)` can affect neither assignment, nor top-2 alternatives, nor `second_best_gap`!)*
   - Mark skipped pairs `title_pending = True`; if `(u, v)` later enters `recover()` (different score formula without `position`), evaluate `title_similarity` lazily unless the exact skip condition ALSO holds under the `recover()` formula!
6. **Exact Fenwick Tree `weighted_lis` (Preserved Untouched — Verified `0/20,000` Permutations!):**
   Store `((weight, count, -disp), -edge_index)` in suffix-max BIT; charge `budget.charge("lis", max(1, K * K.bit_length()), "weighted LIS")`.
7. **`F-23.1` & `F-23.2`:** Single-pass PDF layout where differential-verified on `contract_old.pdf`/`contract_new.pdf` (keeping `SEC-F15.2-A` `page.close()`!); remove discarded `tokenize_legal_spans` allocation.

---

## 3. Exhaustive & Differential Verification (User §9 & `M6-1`, `M6-2`)
1. **`tests/test_pruning_differential.py`:**
   - **Subtree Counter exactness test (`M6-1`):** 500 randomized part tuples including empty `""`, punctuation-only `"..."`, `"---"`, 1-char words, Unicode/NFD asserting `summed_word_features == word_features(joined)` AND `summed_char_features == char_features(joined)` key-for-key!
   - **Exhaustive candidate-completeness oracle (User §9):** Verify 0 missed eligible pairs across all branches (`key == ""`, `tau_lex_floor == 0`, unequal keys, near-threshold `tau_lex_floor ± 1e-11`).
   - **Differential test WITH and WITHOUT E5 (`M6-2`)** against post-M3 + post-M5 dense reference across 200+ random pairs + all 27 dev cases + publication fixtures: 100% identical pairings, scores (`<= 1e-12`), `alignment_confidence`, `second_best_gap`, `alternative_candidates[:2]`, and `moved` sets.
   - **Fenwick LIS differential test:** 20,000 randomized permutations asserting 0 mismatches vs $O(K^2)$ reference.
   - `dev_over_budget` flips to `status="ok"`, `CONTENT 230/230` without raising existing limits; multi-point empirical runtime curve recorded for LIS and pruning; `tests/test_safety_invariants.py` (`X-1`); Gate 6 `APPROVED`.
