# Technical Specification — Milestone 7 (`P5-RECOVERY`, Revision 5): Evidence-Validated Relationship Recovery & S8 Risk Preservation

- **Revision ID:** `rev5`
- **Previous Revision:** `.orchestration/specs/snapshots/rev4/M7-Phase5-relationship-recovery-spec.md` (`b49b9a0bfffc`)
- **Depends On:** `M6` (`P4-PRUNING`, APPROVED) — strictly prerequisite BEFORE `M8` (`P6-TABLES`)!
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 4, LOCKED `7e3308682434`: `SDM-1` 8 invariants, §1.3 truth table, §3 Invariant **S8**, `MAX_RECOVERY_WORK = 500_000`)
- **Author:** Antigravity (Master Orchestrator) — 100% Self-Contained Revision 5
- **Approval Status:** `RESOLVED_PENDING_REVIEW` (micro-delta re-review by Claude Code on `R4-M7-1` & `R4-M7-2` ONLY)
- **Change Log (Rev 4 → Rev 5):**
  - Resolves **`R4-M7-1` (CRITICAL — Strict Verbatim-Only Rule 5):** Restricted §3 rule 5 (`review_priority = "MEDIUM"`, `evidence_basis = "VERBATIM_POSITIONAL_SPLIT_MATCH"`) strictly to splits/merges where **EVERY non-verbatim residual opcode consists EXCLUSIVELY of structural label/numbering prefixes, whitespace, and sentence punctuation** (ZERO added/deleted/replaced lexical words!). Any added/deleted/replaced lexical word (including scope exceptions such as `"trừ lỗi bên thuê"` or `"trừ trường hợp bất khả kháng"`) keeps **`max(P_sem, P_base(L, R))`** (computed via exact production unpaired `pair_entities`!) and `needs_review = True`! Added BOTH Claude exception counterexamples to §4!
  - Resolves **`R4-M7-2` (MEDIUM — Honest Shared-Suffix Test Expectation):** Updated §2.4(3) & §4 so the shared-suffix pair (`Công ty bảo mật dữ liệu …` / `Công ty sửa mái …`, where both residues retain `"công ty"` with cosine `0.322 >= 0.25`) expects **either rejection by the common-run residue check OR recovery with `review_priority >= max(P_base)` (using production unpaired `pair_entities`) + `AMBIGUOUS_CLAUSE_ALIGNMENT` + `needs_review = True`**, proving S8 eliminates risk downgrade!
- **Preserved Already-CLOSED Items:** `M7-1` (S8 floor), `M7-2`, `M7-3`, `SDM-3`, `R3-X1`, `N-M7-1`.

---

## 1. Unified Stage 3 Corpus & Bounded Candidate Generation (`M7-3`, `R3-X1` Restored)

1. **Unified Stage 3 TF-IDF Corpus (`M7-3` — CLOSED in Rev 3):**
   Fit ONE unified TF-IDF corpus (`fit_lexical_with_idf`) across all nodes of both documents, returning `(keys, word_vecs, char_vecs, word_idf, char_idf)`. Every cross-type pair (`PARAGRAPH ↔ CLAUSE`) and every concatenated split/merge group `concat(L)` projects onto `(word_idf, char_idf)` in linear time without refitting IDF!
2. **Exact Trigger Criteria & Bounded Candidate Generation (`app/engines/relationship_recovery.py`):**
   Stage 3 **NEVER** releases M3's evidenced matches blindly. It generates candidate groups ONLY from:
   - **`ONE_TO_ONE` / `CROSS_TYPE_MATCH`:** Unmatched nodes (`ADDED` / `DELETED`) with body length $\ge 15$ chars, generating candidate partners via M6's **exact inverted index** (`E1`/`E2` over the unified Stage 3 TF-IDF vectors — NOT $O(U^2)$ Cartesian pairs!).
   - **Anchored local `ONE_TO_MANY_SPLIT` / `MANY_TO_ONE_MERGE` windows ($2 \le k \le 4$):**
     - A paired base `(u, v_1)` with a large one-sided body diff (`deleted_content_tokens >= 3` for `SPLIT`, or `inserted_content_tokens >= 3` for `MERGE`) adjacent in document order to `1..3` consecutive unmatched neighbor nodes (`v_2..v_k` or `u_2..u_k`, `k <= 4`) between nearest exact anchors, **OR**
     - An unmatched source `u` adjacent to `2..4` consecutive unmatched targets `v_1..v_k` between nearest exact anchors (and symmetrically for `MERGE`).
   - **Residual local `MANY_TO_MANY_RESTRUCTURE` cluster:** Contiguous unmatched block between nearest exact anchors with `2 <= |L| <= 4` and `2 <= |R| <= 4`.
   - **Budget enforcement:** Every candidate evaluation and concatenated projection charges `budget.charge("recovery_work", ...)` against `max_recovery_work = 500_000`. On overflow, stop evaluating remaining candidates, preserve all Stage 1/2 alignments and already-accepted relations intact, emit `RECOVERY_BUDGET_EXCEEDED` + `needs_review = True`, and set `routing_metadata.processing_status = "PARTIAL"`.

---

## 2. Exact Computable 6-Signal Formula & Discriminative Content Gate (`M7-1`, `M7-3`, `R3-X1` Restored)

### 2.1 Distinctive Content Tokens (Enumerated Identically to M3 §1.2)
Let $\mathcal{S}_{\text{vi-legal}}$ and `_VI_LEGAL_SCAFFOLD_PHRASES` be the exact enumerated closed sets defined in `M3-alignment-correctness-spec.md §1.2`. For any text $x$, strip `_VI_LEGAL_SCAFFOLD_PHRASES` on token boundaries, then define distinctive content tokens:
$$D(x) = \{t \in \text{norm\_words}(x) \mid |t| \ge 2 \land t \notin \mathcal{S}_{\text{vi-legal}}\}.$$
Let $\cos_w^{\text{dist}}(L, R)$ be the cosine similarity of $D(\text{concat}(L))$ and $D(\text{concat}(R))$ weighted by the unified Stage 3 `word_idf`.

### 2.2 Exact Component Signals (All Total Functions in $[0, 1]$)
1. **$s_{\text{body}}(L, R)$:** `lexical_similarity(vec_unified(concat(L)), vec_unified(concat(R)))` using the unified Stage 3 `(word_idf, char_idf)` projection.
2. **$s_{\text{sub}}(L, R)$, fragment coverage $c_m$, and overlap $\rho_{\text{ov}}$:**
   - For `ONE_TO_MANY_SPLIT` ($L=\{u\}, R=\{v_1,\dots,v_k\}$; symmetrically for `MERGE` with $C = v$):
     For each fragment $f_m$ in document order, find its best contiguous sentence/token span $[a_m, b_m)$ inside combined text $C$ (using M4 internal `segment_sentences` + token LCS windows) maximizing matched distinctive tokens of $f_m$ without reusing tokens claimed by earlier fragments:
     $$c_m = \frac{|D(f_m) \cap D(C[a_m:b_m])|}{\max(1, |D(f_m)|)}.$$
     Let $\rho_{\text{ov}}$ be the fraction of matched $C$ distinctive tokens falling inside $\ge 2$ fragment spans $[a_m, b_m)$ (must satisfy $\rho_{\text{ov}} \le 0.10$, else reject!). Define:
     $$s_{\text{sub}}(L, R) = \frac{\big|\bigcup_m (D(f_m) \cap D(C[a_m:b_m]))\big|}{\max(1, |D(C)|)} \cdot (1 - \rho_{\text{ov}}).$$
   - For `ONE_TO_ONE` / `CROSS_TYPE_MATCH`:
     $$s_{\text{sub}}(u, v) = \frac{|D(u) \cap D(v)|}{\max(1, \min(|D(u)|, |D(v)|))}.$$
   - For `MANY_TO_MANY_RESTRUCTURE`: compute fragment coverage symmetrically on both sides against the opposite concatenation and take the minimum coverage and maximum overlap.
3. **$s_{\text{head}}(L, R)$:** `title_similarity(title(L[0]), title(R[0]))` when BOTH `L[0].title` and `R[0].title` are non-null; else `None`.
4. **$s_{\text{parent}}(L, R)$:** `1.0` if all members share paired parent articles; `0.5` if parents are adjacent articles; `0.0` otherwise.
5. **$s_{\text{nbr}}(L, R)$ (`M7-3`):** Let $N_L, N_R$ be the sets of up to 2 nearest matched exact-anchor neighbor pairs `(old_anchor_id, new_anchor_id)` bracketing $L$ and $R$. If $N_L \cup N_R = \emptyset$, define **`s_nbr(L, R) = 0.0`** explicitly; else $|N_L \cap N_R| / |N_L \cup N_R|$.
6. **$s_{\text{ord}}(L, R)$ (`M7-3`):** `1.0` if $L$ and $R$ lie strictly between the same pair of surrounding exact anchors in monotonic order; `0.5` if one surrounding anchor matches OR (when no anchors exist) normalized relative document positions agree within `0.25`; `0.0` otherwise.

### 2.3 Single Unambiguous Closed-Form Composite Score $S(L, R)$
- **Branch 1 (`s_head is None`):**
  $$S(L, R) = 0.50\,s_{\text{body}} + 0.25\,s_{\text{sub}} + 0.10\,s_{\text{parent}} + 0.08\,s_{\text{nbr}} + 0.07\,s_{\text{ord}}$$
- **Branch 2 (`s_head is not None`):**
  $$S(L, R) = 0.45\,s_{\text{body}} + 0.20\,s_{\text{sub}} + 0.12\,s_{\text{head}} + 0.09\,s_{\text{parent}} + 0.07\,s_{\text{nbr}} + 0.07\,s_{\text{ord}}$$
*(Weights sum strictly to `1.00` in both branches — zero ambiguity!)*

### 2.4 Discriminative Content Gate & Common-Run Residue Check (`M7-1`)
Before accepting ANY candidate group `(L, R)`:
1. **Shared High-IDF Distinctive Terms:** $|D(L) \cap D(R)| \ge 3$ AND at least `2` shared terms have `word_idf[t] >= median_idf`.
2. **Distinctive Cosine Floor:** $\cos_w^{\text{dist}}(L, R) \ge 0.40$ (`ONE_TO_ONE`/`CROSS_TYPE`) and $\ge 0.50$ per fragment inside its matched subspan (`SPLIT`/`MERGE`/`MANY_TO_MANY`).
3. **Common-Run Residue Conflict Check (`M7-1`, `R4-M7-2` — handles BOTH shared prefixes AND shared suffixes!):**
   For `ONE_TO_ONE` / `CROSS_TYPE` candidates, find the **longest contiguous common word run** (anywhere in the clause — prefix, suffix, OR interior, NOT just index 0!) between normalized word lists of $u$ and $v$. If that single common run accounts for $\ge 50\%$ of the shorter clause's words, compute distinctive word sets $D_{\text{res}}(u), D_{\text{res}}(v)$ on the tokens **outside** that common run: if BOTH residuals are non-empty and their IDF cosine overlap is `< 0.25` (e.g., altered-first-word preamble `"Suốt <same preamble> … sửa chữa mái"`), **REJECT immediately**!
4. **Honest Disclosure (`M7-1`, `R4-M7-2`):** Lexical gates cannot semantically distinguish every unrelated clause sharing complex multi-segment boilerplate or proper nouns (e.g., a shared-suffix pair where both residues still contain `"công ty"` giving residual cosine `0.322 >= 0.25`). **Zero risk downgrade is guaranteed unconditionally by §3 Invariant S8 below** (using production unpaired `pair_entities` for `P_base`)!

---

## 3. Acceptance Rules, `SHARED-DATA-MODEL` Rev 4 Schema Mapping & S8 Risk Preservation (`M7-1`, `M7-2`, `SDM-3`, `N-M7-1`)

| Relation Type | Exact Acceptance Thresholds | Owning `AlignedPair` `change_types` (`SHARED` Rev 4 §1.3!) | S8 Risk Preservation & Safety Rules (`DEC-RISK-PRESERVATION-20261201`) |
|---|---|---|---|
| **`ONE_TO_ONE` / `CROSS_TYPE_MATCH`** | Unmatched $u, v$; §2.4 passes; $s_{\text{body}} \ge 0.40$; $S \ge 0.60$; margin over 2nd-best $\ge 0.08$. | Paired `AlignedPair` (`STAGE3_RECOVERY`; if cross-type: `cross_type_match=True`, `new_node_type=v.type`, `CROSS_TYPE_ALIGNMENT`, plus `NodeRelation(CROSS_TYPE_MATCH)`; if body identical & one-sided `None` $\kappa$: `category="UNCHANGED"`, `change_types=["LABEL_CHANGED"]`, `label_change(ADDED\|DELETED)`!). | **`row.review_priority = max(P_sem, P_base(u, v))`** AND `AMBIGUOUS_CLAUSE_ALIGNMENT` + **`needs_review = True`** ALWAYS! |
| **`ONE_TO_MANY_SPLIT`** | $|L|=1, 2 \le |R| \le 4$; §2.4 passes; every $v_m \in R$ has $|D(v_m)| \ge 3$ & $c_m \ge 0.70$; $\rho_{\text{ov}} \le 0.10$; $S \ge 0.75$; **asymmetric-split safe:** if base pair `(u, v_1)` existed, every added $v_2..v_k$ covers $\ge 0.70$ of its tokens inside $u$'s unmatched/deleted portion AND $s_{\text{body}}(u, \text{concat}(R)) \ge s_{\text{body}}(u, v_1) + 0.02$. | Every member row (`SOURCE` whether paired or `DELETED`, AND every `PART` whether paired or `ADDED`) adds **`"SPLIT"`** to `change_types` and links `relation_id` in `relation_ids`! `RelationMember.label_change` carries target `ADDED` label! | **Positional 1-to-1 Verbatim Reclassification (`N-M7-1`):** See rule below! Always keeps **`needs_review = True`** (`SPLIT_RESTRUCTURE_REVIEW`)! |
| **`MANY_TO_ONE_MERGE`** | Exact symmetric mirror of `ONE_TO_MANY_SPLIT` ($2 \le |L| \le 4, |R|=1$, `kind="DELETED"` on merged-away `RelationMember.label_change`). | Every member row (`PART` whether paired or `DELETED`, AND `TARGET` whether paired or `ADDED`) adds **`"MERGED"`** to `change_types` and links `relation_id`! | Exact symmetric mirror of `ONE_TO_MANY_SPLIT` positional 1-to-1 verbatim rule; always keeps **`needs_review = True`**! |
| **`MANY_TO_MANY_RESTRUCTURE`** | $2 \le |L| \le 4, 2 \le |R| \le 4$; §2.4 passes; $S \ge 0.80$; every node covered $\ge 0.70$, $\rho_{\text{ov}} \le 0.10$. | Every member row (`old`/`new`, paired, `DELETED`, or `ADDED`) adds **`"RESTRUCTURED"`** to `change_types` and links `relation_id`! | **`relation.review_priority = max(P_sem, P_base(L, R))`**, `COMPLEX_RESTRUCTURING` + **`needs_review = True`** ALWAYS! |

- **Deterministic Set Packing Order:** Sort qualifying candidates by `(-round(S * 10**9), -distinctive_covered_tokens, relation_type, tuple(sorted(old_ids)), tuple(sorted(new_ids)))`; accept greedily iff no member node is already claimed by an earlier restructuring relation (`SDM-1` span-claim exclusivity!).
- **Positional 1-to-1 Verbatim Entity Reclassification for `SPLIT` / `MERGE` (`SDM-3`, `M7-2`, `N-M7-1`):**
  1. Compute exact verbatim moved spans via `diff_words(concat_old, concat_new)` mapped back to per-member `(node_id, span)` offsets.
  2. Build an **exact positional offset bijection** between each verbatim source span `[s_old, e_old)` and its target span `[s_new, e_new)`.
  3. An entity $e_{\text{old}}$ on a member row is reclassified as `SPLIT_MOVED_UNCHANGED` **if and only if**:
     - $e_{\text{old}}$ lies 100% inside a verbatim moved span, **AND**
     - There exists an **unconsumed** entity $e_{\text{new}}$ at the **exact mapped positional offset** inside the corresponding verbatim target span with identical `(signal_type, normalized_value, unit/currency)`, consuming `(e_old, e_new)` **strictly 1-to-1** (`N-M7-1`!).
  4. Re-run `classify_pair` and H3a8 `symmetric_unexplained_changes` on the **net non-verbatim residual opcodes** of the relation, AND compute `P_base(L, R)` via the **EXACT production unpaired path** (`classify_pair` with `pair_entities(old_entities, [], del_op)` / `pair_entities([], new_entities, add_op)` using non-empty whole-node `delete`/`insert` opcodes across all involved members, matching M3 §1.3!).
  5. **Strict Verbatim-Only Narrow Reclassification (`R4-M7-1`):** Reclassification to `review_priority = "MEDIUM"` with `relation.evidence_basis = "VERBATIM_POSITIONAL_SPLIT_MATCH"`, `SPLIT_RESTRUCTURE_REVIEW`, and **`needs_review = True`** applies **IF AND ONLY IF ALL hold:**
     - Every non-verbatim residual opcode across the split/merge consists **EXCLUSIVELY of structural label/numbering prefixes (`Điều`/`Khoản`/ordinal tokens), whitespace, and sentence punctuation** (i.e., **ZERO** added, deleted, or replaced lexical words outside structural labels & punctuation!), **AND**
     - Every extracted entity satisfies the strict 1-to-1 positional verbatim offset bijection in step 3 (zero unmatched entities!), **AND**
     - H3a8 `symmetric_unexplained_changes` returns `[]` on the net residual!
  6. **Non-Verbatim / Scope-Altered / Entity-Altered Splits (`R4-M7-1`):** If **ANY** non-label lexical word is added, deleted, or replaced (e.g., added exception `"trừ lỗi bên thuê"` or `"trừ trường hợp bất khả kháng"`, OR any entity/number/negation delta such as `"5 triệu đồng" → "8 triệu đồng"` or missing negation), step 5 MUST NOT apply: compute full confirmed severity (`P_sem`) and enforce **`relation.review_priority = max(P_sem, P_base(L, R))`** (`>= HIGH` for clause split/merge, **`CRITICAL`** if any entity/money/modality/article involved, adding `"CRITICAL_PRIORITY_CHANGE"` when `CRITICAL`) AND `needs_review = True`!

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_relationship_recovery.py`:**
   - **Schema validation of ALL 3 restructuring types (`SDM-3` / `M7-2`):** `ONE_TO_MANY_SPLIT` (both paired `MODIFIED+ADDED` AND unpaired `DELETED+ADDED+ADDED` receiving `"SPLIT"`), `MANY_TO_ONE_MERGE` (both paired AND unpaired `DELETED+DELETED+ADDED` receiving `"MERGED"`), and `MANY_TO_MANY_RESTRUCTURE` (receiving `"RESTRUCTURED"`), plus `CROSS_TYPE_MATCH` with identical body & one-sided `None` $\kappa$ (`UNCHANGED` + `LABEL_CHANGED`, `parent_status = None` per `N4-2`), ALL passing `StructuredComparisonResponse.model_validate()`!
   - **Claude's 3 `M7-1` shared-preamble / altered-first-word / shared-suffix counterexamples (`R4-M7-2`):** Each pair MUST be **either rejected by the common-run residue gate, OR (when proper nouns like `"công ty"` pass the lexical cosine bound) recovered ONLY with `review_priority >= max(P_base)` (using exact production unpaired `pair_entities`!) AND `AMBIGUOUS_CLAUSE_ALIGNMENT` + `needs_review = True`** (proving S8 guarantees zero risk downgrade!).
   - **Strict Verbatim-Only Split vs Scope-Exception Split Tests (`N-M7-1`, `R4-M7-1`):**
     - Clean verbatim split of `"Phí giữ là 5 triệu đồng."` (only structural labels/punctuation differ): emits `SPLIT_RESTRUCTURE_REVIEW` (`MEDIUM`, `needs_review = True`, `evidence_basis = "VERBATIM_POSITIONAL_SPLIT_MATCH"`, NO bogus `CRITICAL`).
     - **Exception-added splits (`R4-M7-1`):** Old `"Bên B bồi thường toàn bộ thiệt hại hàng hóa phát sinh tại kho lạnh trung tâm. Bên B bàn giao chứng từ vận chuyển cho bên A."` split in two where part 1 gains `"… trừ lỗi bên thuê."` OR `"… trừ trường hợp bất khả kháng."`: **MUST NOT** drop below `HIGH` (`>= P_base`, NOT `MEDIUM`, NOT `VERBATIM_POSITIONAL_SPLIT_MATCH`), AND keeps `needs_review = True`!
     - Duplicate amount where one copy is dropped CANNOT reuse the same matched target entity and fires `CRITICAL MONEY_CHANGE`; altered `"5 triệu → 8 triệu"` fires `CRITICAL MONEY_CHANGE`!
   - `dev_split` & `dev_merge` (`MOVE 1/1`, `LABEL 1/1`), asymmetric 95/5 split, `dev_unrelated` (`0` false matches), no-anchor split (`s_nbr = 0.0`), permutation determinism, `MAX_RECOVERY_WORK` graceful degradation, all 8 `SDM-1` negative tests, frozen M2 `b3-v2` compat (`SDM-4`), `tests/test_safety_invariants.py` (`S1`–`S8`).
2. Full pytest + `14/14` Phase A compat + `27/27` harness + Gate 6 `APPROVED`.
