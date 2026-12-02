# Technical Specification — Milestone 7 (`P5-RECOVERY`, Revision 3): Evidence-Validated Relationship Recovery

- **Phase:** AEDD Phase 5 (depends on `M6`; prerequisite gate BEFORE `M8` Phase 6 Table Diff!)
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 3: strict `SDM-1` 8-invariant `NodeRelation`, `SDM-3` relation-aware split/merge re-evaluation, `MAX_RECOVERY_WORK = 500_000`)
- **Revision 3 Fixes:** Resolves Claude Package #02 findings **`M7-1` (CRITICAL)**, **`M7-2` (HIGH)**, **`M7-3` (HIGH)**, **`SDM-3`**, and User Directive §10 (*Relationship Evidence*)
- **Author:** Antigravity (Master Orchestrator) — Revision 3
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)

---

## 1. Unified Recovery Corpus & Explicit Undefined-Quantity Fixes (Resolves `M7-3` HIGH)

1. **Single Unified Recovery TF-IDF Corpus (`M7-3`):**
   Because `clause_aligner.py` fits separate per-`node_type` corpora (`ARTICLE`, `CLAUSE`, `PARAGRAPH`), Stage 3 fits **ONE unified TF-IDF corpus (`fit_lexical_with_idf`)** across all nodes of both documents (returning `(keys, word_vecs, char_vecs, word_idf, char_idf)`!).
   - Guarantees cross-type `PARAGRAPH ↔ CLAUSE` and concatenated split/merge texts share the **exact same IDF table**!
   - Vectorizing any concatenated group `concat(L)` projects onto `(word_idf, char_idf)` in linear time without refitting IDF!
2. **Explicit Empty-Set Definitions (`M7-3`):**
   - `s_nbr(L, R)`: let $N_L, N_R$ be the sets of up to 2 nearest matched exact-anchor neighbor pairs `(old_anchor_id, new_anchor_id)` bracketing $L$ and $R$. If $N_L \cup N_R = \emptyset$ (no anchors in document), define **`s_nbr(L, R) = 0.0`** explicitly (never `0/0`!).
   - `s_ord(L, R)`: if no surrounding anchors exist, define **`s_ord(L, R) = 0.5`** if normalized relative positions agree within `0.25`, else `0.0`.

---

## 2. Discriminative Evidence Gate Blocking Shared-Preamble False Matches (Resolves `M7-1` CRITICAL & User §10)

- **Why Revision 2 failed (`M7-1`):** `… về việc bảo mật dữ liệu.` vs `… về việc sửa chữa mái.` sharing a long legal preamble scored `7` shared syllable tokens, `s_body = 0.657`, `s_sub = 0.70`, `S = 0.674 >= 0.55` and falsely aligned!
- **Exact Discriminative Content Gate (Required BEFORE accepting ANY `ONE_TO_ONE`, `SPLIT`, `MERGE`, or `MANY_TO_MANY` relationship):**
  1. Strip closed `_VI_LEGAL_SCAFFOLD_PHRASES` and `_VI_LEGAL_STOPWORDS` (shared with M3!) to obtain distinctive words $D(x)$ and distinctive IDF-weighted cosine $\cos_w^{\text{dist}}(L, R)$ computed using the unified recovery `word_idf`!
  2. **Distinctive Content Floor:**
     - **Shared high-IDF distinctive terms:** `|D(L) ∩ D(R)| >= 3` AND at least `2` shared terms have `word_idf[t] >= median_idf` (boilerplate preamble words appearing across multiple clauses have LOW IDF and cannot pass!).
     - **Distinctive cosine floor:** $\cos_w^{\text{dist}}(L, R) \ge 0.40$ (for `ONE_TO_ONE` / `CROSS_TYPE`) and $\ge 0.50$ per fragment inside its matched subspan (for `SPLIT` / `MERGE`).
     - **Non-contradictory distinctive residue check (`User §10`):** Compute the unmatched distinctive tail ratio `tail_conflict = |D_tail(L) \ D(R)| / max(1, |D_tail(L)|)` after removing common leading prefix! If two clauses share ONLY a leading preamble (`prefix_len >= 50%` of shorter clause) AND their post-prefix distinctive tails have `< 0.25` IDF cosine overlap (as in `"… về việc bảo mật dữ liệu."` vs `"… về việc sửa chữa mái."`, where post-prefix overlap is **0.00**!), **REJECT immediately** (stays `UNRESOLVED` / `DELETED`+`ADDED`!)!
  3. **Empirical Threshold Calibration Gate:** Validate thresholds on a labeled calibration test set inside `tests/test_relationship_recovery.py` containing: shared-preamble negatives, duplicate-clause splits, `dev_split`, `dev_merge`, asymmetric 95/5 split, `dev_unrelated`, and cross-type `PARAGRAPH ↔ CLAUSE` (asserting **0 false positives** on all shared-preamble negatives and **100% recall** on valid splits/merges!).

---

## 3. Exact Acceptance Rules, Relation-Aware Net-Diff Re-Evaluation & `SDM-1` Compliance (Resolves `M7-2`, `SDM-3`)

1. **Composite score $S(L, R)$:** Closed-form weights from Revision 2 (`0.50 s_body + 0.25 s_sub + 0.10 s_parent + 0.08 s_nbr + 0.07 s_ord`, or reweighted with `0.12 s_head`), gated strictly by §2 Discriminative Content Gate AND exact thresholds (`>= 0.60` for `ONE_TO_ONE`/`CROSS_TYPE`, `>= 0.75` for `SPLIT`/`MERGE`, `>= 0.80` for `MANY_TO_MANY`; margin `>= 0.08`; disjoint fragment coverage `c_m >= 0.70`; overlap `<= 0.10`; asymmetric split improvement `>= +0.02`).
2. **Deterministic Set Packing (`SDM-1` Span-Claim Exclusivity):** Sort qualifying candidates by `(-round(S * 10**9), -distinctive_covered_tokens, relation_type, tuple(sorted(old_ids)), tuple(sorted(new_ids)))`; accept greedily iff no member node is already claimed by another restructuring relation.
3. **Relation-Aware Net-Diff Re-Evaluation (Resolves `M7-2` & `SDM-3`):**
   When a `ONE_TO_MANY_SPLIT` or `MANY_TO_ONE_MERGE` relation is accepted:
   - Compute exact verbatim moved spans between `concat(old_members)` and `concat(new_members)` via `diff_words(concat_old, concat_new)` mapped back to per-member `(node_id, span)` coordinates!
   - Populate `NodeRelation.evidence` with paired symmetric `SPLIT_SOURCE ↔ SPLIT_PART` / `MOVE_SOURCE ↔ MOVE_TARGET` `EvidenceRef`s (`paired_with_index` bidirectional per `SDM-1`!) and `RelationMember.label_change` (`ADDED`/`DELETED`).
   - Add `"SPLIT"` (or `"MERGED"`) to every member row's `change_types` and link `relation.relation_id` in every member row's `relation_ids` (bidirectional per `SDM-1`!).
   - **Re-evaluate member rows' semantic deltas & guard cleanly:**
     - Any entity lying 100% inside a verbatim moved span with an identical normalized counterpart on the opposite side is recorded as `SPLIT_MOVED_UNCHANGED` on the relation and **removed** from the member rows' bogus `DELETED`/`ADDED` `MONEY_CHANGE` deltas!
     - Re-run `classify_pair` and H3a7 `change_guard` on the **net residual non-verbatim opcodes** of the relation!
     - Result:
       - Moving `"Phí giữ là 5 triệu đồng."` **verbatim** into a split child: **NO bogus `CRITICAL MONEY_CHANGE`**; emits clean structural `SPLIT_RESTRUCTURE_REVIEW` (`MEDIUM`, `needs_review = True`)!
       - Altering `"5 triệu đồng" → "8 triệu đồng"` (or altering an unexplained number/negation) **during** the split: emits `CRITICAL MONEY_CHANGE` (or `UNEXPLAINED_NUMBER_CHANGE`) + `needs_review = True`!
4. **Budget:** Charge `budget.charge("recovery_work", ...)` against `max_recovery_work = 500_000`; overflow preserves Stage 1/2 intact and emits `RECOVERY_BUDGET_EXCEEDED` + `processing_status = "PARTIAL"`.

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_relationship_recovery.py`:**
   - Shared-preamble negative (`… về việc bảo mật dữ liệu.` vs `… về việc sửa chữa mái.`) + `dev_unrelated`: **0 forced matches** (`M7-1`).
   - Verbatim split of `"Phí giữ là 5 triệu đồng."` emits `SPLIT_RESTRUCTURE_REVIEW` (`MEDIUM`, NO false `CRITICAL MONEY_CHANGE`), whereas altered `"5 triệu → 8 triệu"` during split emits `CRITICAL MONEY_CHANGE` (`M7-2`, `SDM-3`).
   - Cross-type `PARAGRAPH ↔ CLAUSE` & no-anchor split execute cleanly using unified recovery IDF and explicit `s_nbr = 0.0` (`M7-3`).
   - `dev_split` & `dev_merge` (`MOVE 1/1`, `LABEL 1/1`), asymmetric 95/5 split, all 8 `SDM-1` relation invariants, `MAX_RECOVERY_WORK` graceful fallback, frozen M2 `b3-v2` non-regression (`SDM-4`), `tests/test_safety_invariants.py` (`X-1`).
2. Full pytest + `14/14` compat + `27/27` harness + Gate 6 `APPROVED`.
