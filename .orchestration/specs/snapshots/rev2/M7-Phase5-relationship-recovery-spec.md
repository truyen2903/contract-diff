# Technical Specification — Milestone 7 (Phase 5): Relationship Recovery

- **Phase:** AEDD Phase 5 (depends on `M6` Exact Candidate Pruning & Scalability)
- **Shared Contract:** Conforms strictly to `.orchestration/specs/SHARED-DATA-MODEL.md` (`b3-v2` `NodeRelation` + `RelationMember` + `EvidenceRef` + `MAX_RECOVERY_WORK`)
- **Resolves:** `dev_split` (`MOVE 1/1`, `LABEL 1/1`), `dev_merge` (`MOVE 1/1`, `LABEL 1/1`), asymmetric splits, cross-type matches (`PARAGRAPH ↔ CLAUSE`, `ARTICLE ↔ CLAUSE`), plus Claude Design Challenge findings `M7-1`, `M7-2`, `M7-3`, `M7-4`, `M7-5`, `C-1`, `C-2`, `C-4`
- **Author:** Antigravity (Master Orchestrator) — Revision 2 (post-Claude Design Challenge)
- **Status:** `DESIGN_CHALLENGE_REQUIRED` (batched into Claude Master Package #02)

---

## 1. Core Principles (Master Prompt §7 Phase 5)
1. Recover genuine `ONE_TO_ONE` (cross-type / heavily rewritten), `ONE_TO_MANY` (`SPLIT`), `MANY_TO_ONE` (`MERGE`), and bounded `MANY_TO_MANY` (`<= 4 × 4`) relationships without forcing weak matches (`dev_unrelated` must stay 0 false matches!).
2. Use the shared `NodeRelation` / `RelationMember` / `EvidenceRef` schema from `SHARED-DATA-MODEL.md §1` — preserving **exactly-once node ownership** in `result.alignments` (`M7-2`, `M7-3`).
3. Never release evidenced M3 same-parent matches blindly (`M7-5`), and run net-diff `change_guard` over every `NodeRelation` (`C-2`).

---

## 2. Exact Trigger Criteria & Bounded Candidate Generation (Resolves `M7-5`)

Stage 3 (`app/engines/relationship_recovery.py`) NEVER releases M3's evidenced matches blindly. It generates candidate groups ONLY from:
1. **Unmatched nodes (`ADDED` / `DELETED`)** with body length $\ge 15$ characters:
   - Candidate `ONE_TO_ONE` (including `CROSS_TYPE`) partners are generated via M6's **exact inverted index** (`E1`/`E2` over fitted TF-IDF vectors — NOT $O(U^2)$ Cartesian pairs!), charging `budget.charge("recovery_work", ...)` against `MAX_RECOVERY_WORK = 500_000`.
2. **Anchored local split/merge windows:**
   - A paired base `(u, v_1)` with a large one-sided body diff (`deleted_content_tokens >= 3` for `SPLIT`, or `inserted_content_tokens >= 3` for `MERGE`) adjacent in document order to `1..3` consecutive unmatched sibling/neighbor nodes (`v_2..v_k` or `u_2..u_k`, `k <= 4`) between nearest exact anchors, **OR**
   - An unmatched source `u` adjacent to `2..4` consecutive unmatched targets `v_1..v_k` between nearest exact anchors (and symmetrically for `MERGE`).
3. **Residual local `MANY_TO_MANY` cluster:** Contiguous unmatched block between exact anchors with `2 <= |L| <= 4` and `2 <= |R| <= 4`.
4. **Budget overflow fallback (`C-4`):** If `MAX_RECOVERY_WORK` is reached, stop evaluating remaining recovery candidates, retain all Stage 1/2 alignments and already-accepted relations intact, emit warning `RECOVERY_BUDGET_EXCEEDED` and `needs_review = True`, and set `routing_metadata.processing_status = "PARTIAL"`.

---

## 3. Exact Computable Multi-Signal Score Formula (Resolves `M7-1`, `M7-5`)

### 3.1 Meaningful Content Tokens & Shared IDF Scoring
- **Meaningful content tokens:**
  $$\mathcal{T}(x) = \{t \in \text{norm\_words}(x) \mid |t| \ge 2 \land t \notin \mathcal{S}_{\text{vi-legal}}\}$$
  where $\mathcal{S}_{\text{vi-legal}}$ is the shared closed Vietnamese legal stopword set from M3 (`bên, hợp, đồng, của, và, các, theo, quy, định, trong, tại, với, cho, về, là, có, này, đó, được, phải, sẽ, nếu, khi, hoặc, hay, từ, đến, kể, ngày, như, sau, trên, dưới, để, do, bởi, một, những, mọi, toàn, bộ, nội, dung, điều, khoản`).
  *(Counterexample check: two unrelated clauses sharing only `"bên"`, `"hợp"`, `"đồng"` have $|\mathcal{T}(u) \cap \mathcal{T}(v)| = 0 < 3$ -> REJECTED immediately!)*
- **Shared IDF vector scoring (`M7-5`):** Concatenate texts of $L$ (and $R$) in document order and project onto the **existing fitted TF-IDF vocabulary & IDF weights** from Stage 1/2 (NEVER refitting IDF on concatenated texts!), applying identical $L_2$ normalization so $s_{\text{body}}(L, R) \in [0, 1]$ is directly comparable to Stage 1/2 lexical similarity!

### 3.2 Exact Component Signals (all in $[0, 1]$)
1. $s_{\text{body}}(L, R) = \text{lexical\_similarity}(\text{vec}_{\text{fitted}}(\text{concat}(L)), \text{vec}_{\text{fitted}}(\text{concat}(R)))$.
2. $s_{\text{sub}}(L, R)$ (disjoint subspan coverage with overlap penalty):
   - For each fragment $f_m$ on the multi-node side (in document order), find its best contiguous span `[a_m, b_m)` inside the single combined side $C$ maximizing matched content tokens of $f_m$ without reusing tokens already assigned to earlier fragments (using M4 internal `segment_sentences` + token LCS windows).
   - Fragment coverage $c_m = \frac{|\mathcal{T}(f_m) \cap \mathcal{T}(C[a_m:b_m])|}{\max(1, |\mathcal{T}(f_m)|)}$.
   - Let $\rho_{\text{ov}}$ = fraction of matched $C$ tokens overlapping across two fragment spans (must be $\le 0.10$, else group rejected!).
   - Define $s_{\text{sub}}(L, R) = \frac{|\bigcup_m (\mathcal{T}(f_m) \cap \mathcal{T}(C[a_m:b_m]))|}{\max(1, |\mathcal{T}(C)|)} \cdot (1 - \rho_{\text{ov}})$.
   - For `ONE_TO_ONE`: $s_{\text{sub}}(u, v) = \frac{|\mathcal{T}(u) \cap \mathcal{T}(v)|}{\min(|\mathcal{T}(u)|, |\mathcal{T}(v)|)}$.
3. $s_{\text{head}}(L, R)$: `title_similarity(title(L[0]), title(R[0]))` when both non-null, else `None`.
4. $s_{\text{parent}}(L, R)$: `1.0` if all nodes share paired parent articles; `0.5` if adjacent articles; `0.0` otherwise.
5. $s_{\text{nbr}}(L, R)$: Jaccard similarity of the 2 nearest matched anchor neighbors (1 before, 1 after) on left vs right.
6. $s_{\text{ord}}(L, R)$: `1.0` if group lies strictly between the same pair of surrounding exact anchors in monotonic order, `0.5` if one anchor matches, `0.0` otherwise.

### 3.3 Exact Closed-Form Composite Score $S(L, R)$
- When $s_{\text{head}}$ is `None`:
  $$S(L, R) = 0.50\,s_{\text{body}} + 0.25\,s_{\text{sub}} + 0.10\,s_{\text{parent}} + 0.08\,s_{\text{nbr}} + 0.07\,s_{\text{ord}}$$
- When $s_{\text{head}}$ is present:
  $$S(L, R) = 0.45\,s_{\text{body}} + 0.20\,s_{\text{sub}} + 0.12\,s_{\text{head}} + 0.09\,s_{\text{parent}} + 0.07\,s_{\text{nbr}} + 0.07\,s_{\text{ord}}$$
  *(Weights sum strictly to `1.00`; thresholds justified on dev set and verified against `dev_split`, `dev_merge`, `dev_unrelated`, and cross-type tests.)*

---

## 4. Exact Acceptance Rules & Deterministic Set Packing (Resolves `M7-1`, `M7-4`, `M7-5`)

| Relation Type | Exact Acceptance Conditions | Schema Representation (`SHARED-DATA-MODEL.md §1`) |
|---|---|---|
| **`ONE_TO_ONE` / `CROSS_TYPE_MATCH`** | Unmatched $u \in \text{old}, v \in \text{new}$; $|\mathcal{T}(u) \cap \mathcal{T}(v)| \ge 3$; $s_{\text{body}}(u, v) \ge 0.40$; $S(\{u\}, \{v\}) \ge 0.55$; margin over 2nd-best candidate $\ge 0.08$. | Updates owning `AlignedPair` to paired row with `alignment_stage = "STAGE3_RECOVERY"`, `cross_type_match = (u.type != v.type)`, `new_node_type = v.type` (if cross-type), warning `CROSS_TYPE_ALIGNMENT` (if cross-type) + `AMBIGUOUS_CLAUSE_ALIGNMENT` if `S < 0.65`. Also records `NodeRelation(relation_type="CROSS_TYPE_MATCH")` if types differ. |
| **`ONE_TO_MANY_SPLIT`** | $|L|=1, 2 \le |R| \le 4$; every fragment $v_m \in R$ has $|\mathcal{T}(v_m)| \ge 3$ and disjoint coverage $c_m \ge 0.70$ inside $u$; overlap $\rho_{\text{ov}} \le 0.10$; combined $S(L, R) \ge 0.75$; **asymmetric-split safe (`M7-5`):** if base pair `(u, v_1)` existed, every added fragment $v_2..v_k$ covers $\ge 0.70$ of its own tokens inside $u$'s **deleted/unmatched portion** AND $s_{\text{body}}(u, \text{concat}(R)) \ge s_{\text{body}}(u, v_1) + 0.02$ (replaces broken `+0.15` gain rule!). | Owning `AlignedPair` rows stay intact (1:1 primary pair + `ADDED` sibling rows, or `DELETED`+`ADDED`), each referencing `relation_id` in `AlignedPair.relation_ids`. Emits `NodeRelation(relation_type="ONE_TO_MANY_SPLIT")` with paired `EvidenceRef(SPLIT_SOURCE/SPLIT_PART, MOVE_SOURCE/MOVE_TARGET)` spans AND `RelationMember.label_change = LabelChange(old_label=None, new_label=v_m.number_label, new_number_span=v_m.number_span, kind="ADDED")` (`M7-4`!). |
| **`MANY_TO_ONE_MERGE`** | Exact symmetric mirror of `ONE_TO_MANY_SPLIT` ($2 \le |L| \le 4, |R|=1$, `kind="DELETED"` on merged-away `RelationMember.label_change`). | Emits `NodeRelation(relation_type="MANY_TO_ONE_MERGE")` with `MERGE_PART`/`MERGE_TARGET` `EvidenceRef` spans and deleted `RelationMember.label_change`. |
| **`MANY_TO_MANY_RESTRUCTURE`** | Residual unmatched cluster $2 \le |L| \le 4, 2 \le |R| \le 4$; $S(L, R) \ge 0.80$; every node covered $\ge 0.70$ with overlap $\le 0.10$. | Emits `NodeRelation(relation_type="MANY_TO_MANY_RESTRUCTURE")`, `needs_review = True`, warning `COMPLEX_RESTRUCTURING`. |
| **`UNRESOLVED`** | Fails any condition above or ties without clear winner. | Kept as `DELETED`/`ADDED` with zero forced links. |

- **Deterministic Set Packing Order (`M7-1`):**
  Sort all qualifying candidate groups by:
  `(-round(S * 10**9), -total_covered_content_tokens, relation_type, tuple(sorted(old_ids)), tuple(sorted(new_ids)))`.
  Accept greedily iff no member node is already claimed by a previously accepted `NodeRelation` (100% deterministic and permutation-invariant!).
- **Global Safety-Net Invariant (`C-2`):**
  For every accepted `NodeRelation`, run `change_guard` on the relation's **net unmoved diff** (comparing unmatched/edited source spans against unmatched/edited target spans, excluding verbatim moved spans). A number moved verbatim into a split child triggers **0 false alarms**; a number or negation modified/dropped during a split or merge triggers `UNEXPLAINED_NUMBER_CHANGE` / `UNEXPLAINED_NEGATION_CHANGE` and sets `relation.needs_review = True`!

---

## 5. Verification & Acceptance Criteria
1. **`tests/test_relationship_recovery.py`:**
   - `dev_split` & `dev_merge`: `MOVE typed 1/1`, `LABEL typed 1/1`, valid `NodeRelation` + `RelationMember.label_change` passing `StructuredComparisonResponse.model_validate` (`M7-2`, `M7-4`).
   - Asymmetric split (95% in child 1, 5% sentence split into child 2) recovers cleanly (`M7-5`).
   - Unrelated clauses sharing `"bên"`, `"hợp"`, `"đồng"` boilerplate + `dev_unrelated`: **0 forced matches** (`M7-1`).
   - `2×2` bounded restructure + astral Unicode offsets inside sub-node spans (`M7-2`).
   - Cross-type `PARAGRAPH ↔ CLAUSE` passes `b3-v2` validator with `cross_type_match=True`, `STAGE3_RECOVERY`, `CROSS_TYPE_ALIGNMENT` (`M7-3`).
   - Negative schema tests: double node ownership, dangling `relation_id`, invalid `cross_type_match` rejected by validator (`M7-3`).
   - Permutation determinism test: shuffling candidate evaluation order yields bit-identical relations (`M7-1`).
   - Safety invariant (`C-2`): verbatim number moved into split child = quiet; altered number inside split child = `UNEXPLAINED_NUMBER_CHANGE` + `needs_review=True`!
   - Budget test: `MAX_RECOVERY_WORK` overflow degrades cleanly to `RECOVERY_BUDGET_EXCEEDED` without failing Stage 1/2!
2. Full pytest + `14/14` Phase A compat + `27/27` benchmark harness + Claude Gate 6 `APPROVED`.
