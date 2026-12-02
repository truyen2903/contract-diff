# Technical Specification — Milestone 7 (Phase 5): Relationship Recovery

- **Phase:** AEDD Phase 5 (depends on Phase 4 Exact Candidate Pruning & Scalability)
- **Resolves:** `dev_split` (`MOVE 0/1 → 1/1`, `LABEL 0/1 → 1/1`), `dev_merge` (`MOVE 0/1 → 1/1`, `LABEL 0/1 → 1/1`), heavily rewritten clauses, cross-type realignments (`PARAGRAPH ↔ CLAUSE`, `ARTICLE ↔ CLAUSE`), suspicious low-margin matches
- **Author:** Antigravity (Master Orchestrator)
- **Status:** READY FOR CLAUDE CODE DESIGN CHALLENGE → CODEX IMPLEMENTATION (after Phase 4 Gate)

---

## 1. Core Principle (Master Prompt §7 Phase 5)

> *"Kiểm tra lại cả node chưa ghép và node đã ghép nhưng có dấu hiệu đáng ngờ. Hỗ trợ có giới hạn One-to-One, One-to-Many, Many-to-One, Many-to-Many, Cross-type Alignment. Không ép xác lập quan hệ khi bằng chứng không đủ."*

---

## 2. Suspicious Candidate Trigger Criteria

A node or paired edge enters the Recovery Stage iff at least one trigger fires:
1. **Unmatched (`ADDED` / `DELETED`)** with body length $\ge 15$ characters.
2. **Ambiguous / low-margin match:** `second_best_gap < delta_margin (0.08)` or `similarity_score < tau_high (0.65)`.
3. **Unreliable input boundary:** carries parser warning (`AMBIGUOUS_CLAUSE_CANDIDATE`, `UNCERTAIN_HEADING`, `NUMBERING_PARENT_MISMATCH`, `CLAUSE_STRUCTURE_MISMATCH`).
4. **Inconsistent parent relationship:** `parent_status in ("CHANGED", "UNKNOWN")`.
5. **Split / merge length ratio signal:** paired row has large one-sided insertion or deletion (`len(inserted_tokens) >= 6` or `len(deleted_tokens) >= 6`) adjacent to an unmatched sibling/neighbor node!

---

## 3. Multi-Signal Evidence Model

For any candidate group $(L, R)$ where $L \subseteq V_{\text{old}}, R \subseteq V_{\text{new}}$ with $1 \le |L| \le 4, 1 \le |R| \le 4$:

1. **Heading similarity** $s_{\text{head}}(L, R)$: `title_similarity` over normalized heading spans.
2. **Body lexical similarity** $s_{\text{body}}(L, R)$: TF-IDF cosine between concatenated body text of $L$ and concatenated body text of $R$ (in document order).
3. **Subspan containment similarity** $s_{\text{sub}}(u, v)$:
   - Fraction of non-space tokens/sentences of shorter side covered by contiguous matching blocks (exact/high-similarity sentences from Phase 1 `sentence_spans`) inside the longer side.
   - Crucial for `SPLIT` (`1 old clause → 2 new clauses`) and `MERGE` (`2 old clauses → 1 new clause`): each child fragment must achieve subspan coverage $\ge \tau_{\text{sub}} = 0.70$ inside the combined side, AND disjoint fragments must partition the combined body without double-counting the same span!
4. **Parent context** $s_{\text{parent}}(L, R)$: $1.0$ if all nodes belong to paired parent articles, $0.5$ if adjacent articles, $0.0$ otherwise.
5. **Neighbor context** $s_{\text{nbr}}(L, R)$: Jaccard similarity of preceding/following matched anchor neighbors in document order.
6. **Order consistency** $s_{\text{ord}}(L, R)$: monotonic index consistency relative to nearest surrounding exact anchors.

---

## 4. Bounded Cardinality Recovery Rules (Deterministic, Non-Forcing)

| Relation Type | Trigger & Exact Acceptance Condition | Output Representation |
|---|---|---|
| `ONE_TO_ONE` (Heavily Rewritten / Cross-Type) | Unmatched $u \in \text{old}$, unmatched $v \in \text{new}$ (even if `node_type` differs, e.g. `PARAGRAPH ↔ CLAUSE`) where composite multi-signal score $\ge \tau_{\text{rec}} = 0.55$, margin over 2nd best $\ge 0.08$, and shared meaningful content tokens $\ge 3$ (prevents matching `dev_unrelated`!) | Paired row with `alignment_stage = "STAGE3_RECOVERY"`, `relation_type = "ONE_TO_ONE"`, `cross_type_match = (u.type != v.type)`, warning `CROSS_TYPE_ALIGNMENT` if types differ |
| `ONE_TO_MANY` (`SPLIT`) | Paired base $(u, v_1)$ with large deleted tail (or unmatched $u$) + 1..3 adjacent unmatched new nodes $v_2, \dots, v_k$ ($k \le 4$) such that concatenating $(v_1, \dots, v_k)$ raises body similarity to $u$ by $\ge +0.15$ AND reaches combined score $\ge 0.75$, and each $v_m$ covers a distinct non-overlapping subspan of $u$ with coverage $\ge 0.70$ | Emits `relation_type = "ONE_TO_MANY"`, `SPLIT` in `change_types`, linked `related_new_node_ids = [v_1..v_k]`, subspan move/content evidence + inserted label span on split children (`dev_split`: `MOVE 1/1`, `LABEL 1/1`!) |
| `MANY_TO_ONE` (`MERGE`) | Symmetric to `ONE_TO_MANY`: $2..4$ adjacent old nodes $(u_1, \dots, u_k)$ matching one new node $v$ with gain $\ge +0.15$, combined score $\ge 0.75$, disjoint subspan coverage $\ge 0.70$ each | `relation_type = "MANY_TO_ONE"`, `MERGED` in `change_types`, `related_old_node_ids = [u_1..u_k]`, deleted label span (`dev_merge`: `MOVE 1/1`, `LABEL 1/1`!) |
| `MANY_TO_MANY` (Bounded) | Only on residual unresolved local cluster between exact anchors with $|L| \le 4, |R| \le 4$, combined similarity $\ge 0.80$, disjoint subspan partition | `relation_type = "MANY_TO_MANY"`, explicit `needs_review = True`, warning `COMPLEX_RESTRUCTURING` |
| `UNRESOLVED` | Evidence below thresholds or ambiguous tie without clear winner | Kept `DELETED`/`ADDED` with explicit `limitations` / `AMBIGUOUS_CLAUSE_ALIGNMENT`; **never** force a match! |

---

## 5. Schema, Complexity & Acceptance Criteria

- **Additive schema fields on `AlignedPair`:**
  - `relation_type: Literal["ONE_TO_ONE", "ONE_TO_MANY", "MANY_TO_ONE", "MANY_TO_MANY", "UNMATCHED"] = ...`
  - `related_old_node_ids: list[NodeID] = Field(default_factory=list)`
  - `related_new_node_ids: list[NodeID] = Field(default_factory=list)`
  - Node coverage invariant updated cleanly: every `old` and `new` node appears in at least one alignment record (and never inconsistently duplicated outside declared multi-node relations).
- **Complexity:** Bounded candidate fan-out ($k \le 4$ contiguous neighbors between exact anchors) keeps recovery $O(U \cdot C_{\text{local}})$ linear/bounded; respects all existing `AlignmentBudget` caps.
- **Acceptance Criteria:**
  1. `dev_split`: `MOVE typed 1/1`, `LABEL typed 1/1`, `SPLIT` in `change_types`.
  2. `dev_merge`: `MOVE typed 1/1`, `LABEL typed 1/1`, `MERGED` in `change_types`.
  3. `dev_unrelated`: ZERO false alignments (`ADD 1/1`, `DELETE 1/1`, zero forced matches).
  4. Cross-type test (`PARAGRAPH` ↔ `CLAUSE` when heading formatting changes): paired cleanly with `CROSS_TYPE_ALIGNMENT` warning and exact word diff.
  5. Deterministic across repeated runs; zero regression in all earlier milestones.
