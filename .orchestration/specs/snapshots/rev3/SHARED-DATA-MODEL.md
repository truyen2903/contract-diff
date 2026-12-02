# SHARED-DATA-MODEL (Revision 3) — Unified Cross-Milestone Schema, Safety & Budget Contract

- **Document ID:** `SHARED-DATA-MODEL` (Revision 3 — post-Claude Package #02 Re-Challenge)
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)
- **Author:** Antigravity (Master Orchestrator)
- **Resolves:** `SDM-1`, `SDM-2`, `SDM-3`, `SDM-4`, `X-1`, `X-2` (and preserves Package #01 resolutions `C-1..C-5`)
- **Authority:** Single canonical contract referenced by `SEC-F15.2-A/B` and `M2`–`M9`. No milestone spec may contradict or fork these types, invariants, or budget names.

---

## 1. Unified Evidence & Multi-Node Relation Model (Resolves `SDM-1`, `SDM-3`)

### 1.1 Canonical Core Types (`app/schemas/alignment.py`, `extra="forbid", strict=True`)

```python
ChangeType = Literal[
    "ADDED",
    "DELETED",
    "CONTENT_MODIFIED",
    "RENUMBERED",
    "MOVED",
    "PARENT_CHANGED",
    "FORMAT_CHANGED",
    "SPLIT",
    "MERGED",
]  # Restores SPLIT/MERGED per SDM-3 & Master Phase 2!


class Span(CompactModel):
    start: Offset
    end: Offset  # start < end for content spans; start == end allowed ONLY for CONTENT_ANCHOR


class LabelChange(CompactModel):
    """Emitted ONLY when canonical kappa(old_label) != kappa(new_label). Never emitted for format-only label edits."""
    old_label: str | None = None
    new_label: str | None = None
    old_canonical: str | None = None          # kappa(old_label)
    new_canonical: str | None = None          # kappa(new_label)
    old_number_span: Span | None = None       # strictly inside [0, old.body_offset)
    new_number_span: Span | None = None       # strictly inside [0, new.body_offset)
    kind: Literal["RENUMBERED", "ADDED", "DELETED"]  # FORMAT_ONLY removed per M2-1!


class TableCellRef(CompactModel):
    row_index: Offset
    col_index: Offset
    column_header: str | None = None


EvidenceKind = Literal[
    "LABEL",
    "CONTENT_INSERT",
    "CONTENT_DELETE",
    "CONTENT_REPLACE",
    "CONTENT_ANCHOR",          # zero-length span (start == end) for opposite-side anchor
    "MOVE_SOURCE",
    "MOVE_TARGET",
    "SPLIT_SOURCE",
    "SPLIT_PART",
    "MERGE_PART",
    "MERGE_TARGET",
    "PARAGRAPH_MOVE_SOURCE",
    "PARAGRAPH_MOVE_TARGET",
    "TABLE_CELL_CHANGE",
    "TABLE_ROW_MOVE",
    "TABLE_COLUMN_CHANGE",
    "FORMAT_CHANGE",
    "ENTITY_DELTA",
    "CONTEXT_SPAN",
]


class EvidenceRef(CompactModel):
    side: Side
    node_id: NodeID
    span: Span | None = None
    cell_ref: TableCellRef | None = None
    kind: EvidenceKind
    paired_with_index: Offset | None = None


class RelationMember(CompactModel):
    side: Side
    node_id: NodeID
    role: Literal["PRIMARY", "SOURCE", "TARGET", "PART", "PARAGRAPH_UNIT"]
    span: Span | None = None                  # sub-node char range in node.own_text (None = full node)
    label_change: LabelChange | None = None   # M7-4: carries split/merge target label evidence (ADDED/DELETED)


RelationType = Literal[
    "ONE_TO_MANY_SPLIT",
    "MANY_TO_ONE_MERGE",
    "MANY_TO_MANY_RESTRUCTURE",
    "CROSS_TYPE_MATCH",
    "PARAGRAPH_MOVE",
    "TABLE_ROW_MOVE",
]


class NodeRelation(CompactModel):
    relation_id: str = Field(min_length=1)
    relation_type: RelationType
    members: list[RelationMember] = Field(min_length=2)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    confidence: Score
    warnings: list[str] = Field(default_factory=list)
    needs_review: bool
    review_priority: ReviewPriority
    review_reasons: list[str] = Field(default_factory=list)
```

### 1.2 Strict Relation Validators & Legal Composition Rules (Resolves `SDM-1`)
Every `b3-v2` response with non-empty `relations` MUST pass ALL 8 invariants below (rejecting contradictory ownership, dangling IDs, and one-way links):

1. **Unique `relation_id`** across `result.relations`.
2. **Per-Type Member Role Cardinalities:**
   - `ONE_TO_MANY_SPLIT`: exactly `1` member `(side="old", role="SOURCE")` and `2..4` members `(side="new", role="PART")`; zero other roles.
   - `MANY_TO_ONE_MERGE`: `2..4` members `(side="old", role="PART")` and exactly `1` member `(side="new", role="TARGET")`; zero other roles.
   - `MANY_TO_MANY_RESTRUCTURE`: `2..4` members `(side="old", role="PART")` and `2..4` members `(side="new", role="PART")`; zero other roles.
   - `CROSS_TYPE_MATCH`: exactly `1` `(side="old", role="PRIMARY")` and `1` `(side="new", role="PRIMARY")` with `nodes["old"][o].node_type != nodes["new"][n].node_type`.
   - `PARAGRAPH_MOVE`: exactly `1` `(side="old", role="PARAGRAPH_UNIT", span!=None)` and `1` `(side="new", role="PARAGRAPH_UNIT", span!=None)`.
   - `TABLE_ROW_MOVE`: exactly `1` `(side="old", role="PRIMARY", span!=None)` and `1` `(side="new", role="PRIMARY", span!=None)`.
3. **Member Uniqueness:** No duplicate `(side, node_id, span)` inside `relation.members`; no duplicate `(side, node_id)` inside `ONE_TO_MANY_SPLIT`, `MANY_TO_ONE_MERGE`, `MANY_TO_MANY_RESTRUCTURE`, or `CROSS_TYPE_MATCH`.
4. **Evidence Subset of Members:** For every `ev in relation.evidence`, `(ev.side, ev.node_id)` MUST match at least one `m in relation.members`, and if `m.span is not None` and `ev.span is not None`, `m.span.start <= ev.span.start <= ev.span.end <= m.span.end`. Non-anchor kinds require `span.start < span.end <= len(node.own_text)`.
5. **Symmetric `paired_with_index`:** If `ev[k].paired_with_index == j`, then `0 <= j < len(evidence)`, `j != k`, `ev[j].paired_with_index == k`, and `ev[k].side != ev[j].side`.
6. **Bidirectional Row Links:** Every node STILL appears in **exactly one** owning `AlignedPair` row in `result.alignments`. For every `row` and every `rel in result.relations`:
   `rel.relation_id in row.relation_ids` **iff** `("old", row.old_node_id)` or `("new", row.new_node_id)` appears in `rel.members`! (Neither dangling links NOR omitted links are allowed!)
7. **Span-Claim Exclusivity & Legal Compositions:**
   - Every node `(side, node_id)` may belong to **at most ONE** restructuring relation (`ONE_TO_MANY_SPLIT`, `MANY_TO_ONE_MERGE`, `MANY_TO_MANY_RESTRUCTURE`), eliminating overlapping `SPLIT(old1 → new1, new2)` + `MERGE(old1, old2 → new2)`!
   - On any `(side, node_id)`, `PARAGRAPH_MOVE` member spans MUST be mutually disjoint (eliminating overlapping or contradictory self-reversing `A→B` + `B→A` sub-span claims).
   - **Legal compositions:** A restructuring relation (`SPLIT`/`MERGE`) MAY coexist with `RENUMBERED` / `MOVED` / `CONTENT_MODIFIED` on its owning `AlignedPair` rows; `CROSS_TYPE_MATCH` MAY coexist with `CONTENT_MODIFIED` / `RENUMBERED`; `TABLE_ROW_MOVE` MAY coexist with `table_diff` on the owning table row.
8. **Review & Warning Aggregation:** `rel.needs_review == bool(rel.warnings)`; `rel.review_priority == "CRITICAL"` implies `rel.needs_review is True`; `result.warnings` equals the sorted union of document, row, and relation warnings (+ `SEMANTIC_ANALYSIS_INCOMPLETE` if incomplete).

### 1.3 Canonical `category ↔ change_types ↔ label_change` Truth Table (Resolves `M2-1`, `M2-2`, `SDM-3`)
Single canonical label relation:
- `renumbered = (kappa(old.number_label) is not None and kappa(new.number_label) is not None and kappa(old.number_label) != kappa(new.number_label))`
- `label_one_sided = (kappa(old.number_label) is None) != (kappa(new.number_label) is None)` (possible on cross-type pairs in M7!)
- `label_format_only = (kappa(old.number_label) == kappa(new.number_label)) and (old.number_label != new.number_label)` (e.g. `Điều 2 → ĐIỀU 2`, `Khoản 1 → 1.`)

| `category` | Legal `change_types` (sorted unique) | `label_change` (on `AlignedPair`) |
|---|---|---|
| `ADDED` | `["ADDED"]` (plus `"SPLIT"` if part of `ONE_TO_MANY_SPLIT`) | Strictly `None` (split target label lives on `RelationMember.label_change`) |
| `DELETED` | `["DELETED"]` (plus `"MERGED"` if part of `MANY_TO_ONE_MERGE`) | Strictly `None` (merge source label lives on `RelationMember.label_change`) |
| `UNCHANGED` | `[]` OR `["FORMAT_CHANGED"]` (when `label_format_only`) — optionally `+ ["SPLIT"|"MERGED"]` if in relation | Strictly `None` (`kappa` equal!) |
| `RENUMBERED` | Must include `"RENUMBERED"`; MUST NOT include `"CONTENT_MODIFIED"`, `"MOVED"`, `"ADDED"`, `"DELETED"` | Mandatory non-null `LabelChange(kind="RENUMBERED")` |
| `MODIFIED` | Must include `"CONTENT_MODIFIED"` OR `"FORMAT_CHANGED"` (never both unless content + label format both changed -> `"CONTENT_MODIFIED"` wins for body); optionally `"RENUMBERED"`, `"SPLIT"`, `"MERGED"`; MUST NOT include `"MOVED"` | Non-null iff `kappa_old != kappa_new` (`RENUMBERED` / `ADDED` / `DELETED`); strictly `None` if `kappa` equal |
| `MOVED` | Must include `"MOVED"`; optionally `"PARENT_CHANGED"`, `"RENUMBERED"`, `"FORMAT_CHANGED"` (if `label_format_only`), `"SPLIT"`, `"MERGED"`; MUST NOT include `"CONTENT_MODIFIED"` | Non-null iff `kappa_old != kappa_new`; strictly `None` if `kappa` equal |
| `MOVED_AND_MODIFIED` | Must include `"MOVED"` AND (`"CONTENT_MODIFIED"` OR `"FORMAT_CHANGED"`); optionally `"PARENT_CHANGED"`, `"RENUMBERED"`, `"SPLIT"`, `"MERGED"` | Non-null iff `kappa_old != kappa_new`; strictly `None` if `kappa` equal |

- **Additional invariant:** `parent_status == "CHANGED"` **iff** `"PARENT_CHANGED" in change_types`.

---

## 2. Schema Versioning & Wire-Exact Compact Serialization (Resolves `SDM-2`, `SDM-4`)

### 2.1 Strict Non-Breaking Evolution Rule (`SDM-4`)
- **`b3-v1`:** Frozen baseline / H3a7 responses remain 100% validatable forever.
- **`b3-v2` (Introduced in M2):**
  - Core M2 invariants (`category ↔ change_types`, $\kappa$ label validation, opposite-side anchors on insert/delete, `relations` invariants when non-empty) are defined once in M2.
  - **Strict additive guarantee for M4, M5, M7, M8:** Every field added after M2 (`label_span`, `heading_span`, `body_span`, `layout_bbox`, `paragraph_boundaries`, `table_grids`, `routing_metadata`, `table_diff`, `new_node_type`, `cross_type_match`) MUST be **optional with a safe default (`None`/`[]`/`False`)**, and its validator MUST fire **ONLY when the field is explicitly present / non-default**!
  - **Mandatory Regression Gate:** A frozen M2-era `b3-v2` JSON fixture MUST pass `StructuredComparisonResponse.model_validate()` after M4, M5, M6, M7, M8, and M9 without error!

### 2.2 Wire-Exact Serialization Measuring the Real HTTP Payload (Resolves `SDM-2`)
- Claude VERIFIED FastAPI's `response_model=StructuredComparisonResponse` re-serializes `None`/`[]` defaults onto the HTTP wire (`{"old_anchor": null, "relation_ids": []}`), making `check_compact_size` measure a different payload than HTTP clients receive!
- **Exact Fix (implemented in M2):**
  1. Define explicit helper `serialize_structured_response(model_or_dict) -> bytes` using Pydantic's custom `@model_serializer` on `WordChange`, `CompactNode`, `AlignedPair`, and `StructuredComparisonResponse` that omits **ONLY** `None`/empty **additive `b3-v2` optional keys** (`old_anchor`, `new_anchor`, `label_change`, `number_span`, `label_span`, `heading_span`, `body_span`, `layout_bbox`, `paragraph_boundaries`, `table_grids`, `relation_ids`, `relations`, `table_diff`, `routing_metadata`, `new_node_type`, `cross_type_match=False`), while **ALWAYS preserving** every required `b3-v1` key (including nullable `old_node_id`, `new_node_id`, `parent_id`, `title`, `number_label`, `section_context`, `old_span`, `new_span`, `error`)!
  2. Both `check_compact_size()` (`jobs.py`) AND the FastAPI route (`/api/v1/comparisons/structured/{text,pdf}` returning `Response(content=encoded, media_type="application/json")` after `StructuredComparisonResponse.model_validate()`!) use the **exact same serialized JSON bytes**!
  3. Test asserts HTTP response body has zero `"old_anchor":null` bloat on `replace` opcodes AND matches `check_compact_size` byte-for-byte!

---

## 3. Formal Safety Invariants (`S1`–`S7`) & Relation-Aware Split/Merge Re-Evaluation (Resolves `SDM-3`, `X-1`)

- All milestones M2–M9 MUST preserve **Formal Safety Invariants `S1`–`S7`** defined in `.orchestration/specs/H3a7-safety-redesign-spec.md §3` (with exact honest exception list: `A-N3`, `A-N5`, `H6-6`, subject-swap, spaced ASCII hyphen without `+`) and MUST execute **`tests/test_safety_invariants.py`** (extended with milestone-specific metamorphic tests) as a mandatory Quality Gate!
- **Relation-Aware Split/Merge Re-Evaluation Contract (`SDM-3` & `M7-2`):**
  - When M7 accepts a `ONE_TO_MANY_SPLIT` or `MANY_TO_ONE_MERGE` `NodeRelation`, M7 explicitly computes exact verbatim moved spans between the source union and target union (`diff_words(concat_old, concat_new)` mapped back to member offsets).
  - Entities lying 100% inside a verbatim moved span matching an equal-value entity on the opposite side are reclassified as `SPLIT_MOVED_UNCHANGED` (never emitting false `CRITICAL MONEY_CHANGE` delete+add noise!), while member rows' `entity_deltas`, `review_priority`, and `change_guard` are re-evaluated on the **net non-verbatim residual diff**, and the relation itself carries `SPLIT_RESTRUCTURE_REVIEW` (`MEDIUM`, `needs_review=True`) for clean verbatim splits or `CRITICAL`/`HIGH` whenever ANY amount/rate/date/negation actually altered!

---

## 4. Exact `AlignmentBudget` Resource Registry (Verified Against `alignment_budget.py:24-33`, Resolves `SDM-2`)

| Exact `budget.charge()` Resource Name | `AlignmentBudget` Field | Config Constant | Owner Stage | Degraded / Failure Behavior |
|---|---|---|---|---|
| *(parser check, not `budget.charge`)* | — | `MAX_STRUCTURE_NODES = 3_000` | Parser (`jobs.py:70`, `clause_aligner.py:39`) | HTTP 422 `STRUCTURE_TOO_LARGE` |
| `"pairs"` | `max_pairs` | `MAX_ALIGNMENT_PAIRS = 50_000` | Stage 1/2 (`clause_aligner.py`; post-E2 survivors in M6 — owner-visible update) | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"score_work"` | `max_score_work` | `MAX_SCORE_WORK = 5_000_000` | Vectorization & scoring (`clause_aligner.py`) | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"dimension"` | `max_dimension` | `MAX_ASSIGNMENT_DIMENSION = 256` | Connected component cap (`assignment.py:131`) | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"cubic"` | `max_cubic` | `MAX_ASSIGNMENT_CUBIC = 256**3` | Hungarian solver (`assignment.py:133`) | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"lis"` | `max_lis` | `MAX_LIS_WORK = 1_000_000` | Weighted LIS (`clause_aligner.py:230`; Fenwick $K \lceil\log_2(K+1)\rceil$ in M6) | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"diff_total"` | `max_diff_total` | `MAX_DIFF_TOTAL_WORK = 10_000_000` | Local diff (`compact_alignment.py`; step-budgeted in M9) | M9: coarse fallback + `DIFF_SEGMENT_APPROXIMATED` (`needs_review=True`) |
| `"b3_entities"` | `max_b3_entities` | `MAX_B3_ENTITIES_TOTAL = 512` | Non-table B3 extraction (`compact_alignment.py:150`) | `semantic_stage.status = "INCOMPLETE_BUDGET"` (`UNASSESSED`, `needs_review=True`) |
| `"b3_pair_candidates"` | `max_b3_pair_candidates` | `MAX_B3_PAIR_CANDIDATES = 256` | Per-row entity pairing (`entity_delta.py:78`) | `INCOMPLETE_BUDGET` |
| `"b3_pair_candidates_total"` | `max_b3_pair_candidates_total` | `MAX_B3_PAIR_CANDIDATES_TOTAL = 100_000` | Total B3 pairing (`compact_alignment.py:156`) | `INCOMPLETE_BUDGET` |
| `"b3_token_ops"` | `max_b3_token_ops` | `MAX_B3_TOKEN_OPERATIONS = 20_000` | B3 tokenization (`compact_alignment.py:145`) | `INCOMPLETE_BUDGET` |
| `"index_postings"` *(NEW M6)* | `max_index_postings` | `MAX_INDEX_POSTINGS = 2_000_000` | M6 inverted index traversal | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"recovery_work"` *(NEW M7)* | `max_recovery_work` | `MAX_RECOVERY_WORK = 500_000` | M7 Stage 3 recovery | Graceful: `RECOVERY_BUDGET_EXCEEDED` (`needs_review=True`, `processing_status="PARTIAL"`) |
| `"table_cells"` *(NEW M8)* | `max_table_cells` | `MAX_TABLE_CELLS_TOTAL = 4_000` | M8 table diff (isolated from B3!) | Localized: table marked `TABLE_BUDGET_EXCEEDED` + `TABLE_REQUIRES_MANUAL_REVIEW`; non-table clauses stay `COMPLETE`! |
| `"table_entities"` *(NEW M8)* | `max_table_entities` | `MAX_TABLE_ENTITIES_TOTAL = 2_048` | M8 cell entities (isolated from `b3_entities`!) | Localized: table marked `TABLE_BUDGET_EXCEEDED`; `processing_status="PARTIAL"` |
| *(wire check, not `budget.charge`)* | — | `MAX_COMPACT_BYTES = 8 * 1024 * 1024` | `check_compact_size()` (`jobs.py:44`) | HTTP 422 `RESULT_TOO_LARGE` |

- **Status field honesty (`X-2`):** `RoutingMetadata.processing_status` is strictly `Literal["COMPLETE", "PARTIAL"]` on HTTP 200 responses (hard failures return HTTP 422 error JSON `{"error_code", "detail"}`, which does not contain `routing_metadata`).

---

## 5. Canonical Sequential Milestone Dependency DAG (Resolves `X-2` Strictly)

```mermaid
flowchart LR
    H3a7["H3a7 Conservative Safety Net (Codex Gate 6)"] --> SEC_A["SEC-F15.2-A Streaming & page.close()"]
    SEC_A --> SEC_B["SEC-F15.2-B PDF Bombs & Worker RAM Cap"]
    SEC_A --> M2["M2 Multi-Dim Evidence + b3-v2 Base"]
    M2 --> M3["M3 Alignment Correctness (Joint F-02+F-19)"]
    M3 --> M4["M4 Unified Document IR"]
    M4 --> M5["M5 Adaptive Router (2-Stage)"]
    M5 --> M6["M6 Exact Pruning & Fenwick LIS"]
    M6 --> M7["M7 Relationship Recovery (Phase 5)"]
    M7 --> M8["M8 Table Diff (Phase 6 — STRICTLY AFTER P5!)"]
    M8 --> M9["M9 Integration, F-16 Fallback Safety & Phase 7"]
    SEC_B --> M9
```

- **Strict M8 Gate (`X-2`):** `M8` (Phase 6 Table Diff) depends strictly on **`M7`** (Phase 5 Relationship Recovery) — NEVER parallel to M7!
- **`SEC-F15.2-B`** depends on `SEC-F15.2-A` (needs `page.close()` first to calibrate worker RAM cap) and must complete before M9 final sign-off (can run immediately after `SEC-F15.2-A` or in sequence before M9).
