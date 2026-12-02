# SHARED-DATA-MODEL (Revision 4) — Unified Cross-Milestone Schema, Safety & Budget Contract

- **Revision ID:** `rev4`
- **Previous Revision:** `.orchestration/specs/snapshots/rev3/SHARED-DATA-MODEL.md` (`ac0315af8545`)
- **Author:** Antigravity (Master Orchestrator)
- **Approval Status:** `RESOLVED_PENDING_REVIEW` (delta re-review by Claude Code)
- **Change Log (Rev 3 → Rev 4):**
  - Resolves **`SDM-3` (CRITICAL)** & **`M2-2` (HIGH)**: Updated `ChangeType` (`+ "RESTRUCTURED"`, `+ "LABEL_CHANGED"`), added explicit per-relation member `change_types` rules (`DELETED`/`ADDED` legally carry `SPLIT`/`MERGED`/`RESTRUCTURED`), and allowed `UNCHANGED` to carry `label_change(kind="ADDED"|"DELETED")` + `LABEL_CHANGED` when exactly one $\kappa$ is `None` (exhaustive truth table verified programmatically!).
  - Resolves **`R3-X1` (HIGH)**: Defined ALL shared milestone types verbatim in this single contract (`LayoutBBox`, `TableGridCell`, `TableGridRow`, `TableGrid`, `RouteClass`, `RoutingDecision`, `RoutingMetadata`, `TableStatus`, `TableColumnMapping`, `TableCellDiff`, `TableRowDiff`, `TableDiffResult`, `AlignedPair.cross_type_match`, `new_node_type`, `table_diffs`, `evidence_basis`).
  - Resolves **`R3-X2` (HIGH)** via **`DEC-RISK-PRESERVATION-20261201`**: Added Formal Safety Invariant **S8 (Heuristic Risk Preservation)** centrally in §3.
  - Resolves **`N-SDM-1`**: Explicitly permitted `start == end` on empty table cell spans (`TableGridCell` / `TableCellDiff`) and required `serialize_structured_response()` to validate dict inputs into `StructuredComparisonResponse` before encoding.
- **Preserved Already-CLOSED Items from Rev 3:** `SDM-1` (8 relation invariants), `SDM-2` (exact `alignment_budget.py:24-33` names + FastAPI raw `Response`), `SDM-4` (additive-optional evolution + frozen M2 fixture), `X-1` (`tests/test_safety_invariants.py`), `X-2` (sequential DAG + `"COMPLETE"`/`"PARTIAL"` only).

---

## 1. Unified Schema Contract (`app/schemas/alignment.py`, `extra="forbid", strict=True`)

### 1.1 Complete Canonical Core & Extension Types (Resolves `R3-X1`, `SDM-3`, `M2-2`, `N-SDM-1`)

```python
ChangeType = Literal[
    "ADDED",
    "DELETED",
    "CONTENT_MODIFIED",
    "RENUMBERED",
    "LABEL_CHANGED",    # M2-2: one-sided None <-> non-None kappa (cross-type pairs)
    "MOVED",
    "PARENT_CHANGED",
    "FORMAT_CHANGED",
    "SPLIT",
    "MERGED",
    "RESTRUCTURED",     # SDM-3: MANY_TO_MANY_RESTRUCTURE member marker
]


class Span(CompactModel):
    start: Offset
    end: Offset  # start < end for content spans; start == end allowed ONLY for CONTENT_ANCHOR and empty table cells (N-SDM-1)


class LabelChange(CompactModel):
    """Emitted ONLY when canonical kappa(old_label) != kappa(new_label). Never emitted for format-only label edits."""
    old_label: str | None = None
    new_label: str | None = None
    old_canonical: str | None = None          # kappa(old_label)
    new_canonical: str | None = None          # kappa(new_label)
    old_number_span: Span | None = None       # strictly inside [0, old.body_offset)
    new_number_span: Span | None = None       # strictly inside [0, new.body_offset)
    kind: Literal["RENUMBERED", "ADDED", "DELETED"]


# --- M4 Additive Node Geometry & Span-Only Table Grid Types (optional on CompactNode) ---

class LayoutBBox(CompactModel):
    page: int = Field(ge=1)
    x0: float = Field(allow_inf_nan=False)
    top: float = Field(allow_inf_nan=False)
    x1: float = Field(allow_inf_nan=False)
    bottom: float = Field(allow_inf_nan=False)


class TableGridCell(CompactModel):
    col_index: Offset
    span: Span              # span ONLY into owning node.own_text (start == end allowed for empty cell)


class TableGridRow(CompactModel):
    row_index: Offset
    span: Span
    cells: list[TableGridCell] = Field(min_length=2)


class TableGrid(CompactModel):
    delimiter: Literal["PIPE", "TAB", "PDF_GEOMETRY"]
    span: Span
    col_count: int = Field(ge=2)
    rows: list[TableGridRow] = Field(min_length=2)


# --- Shared Multi-Node Evidence & Relation Types (M2 base, populated in M5/M7/M8) ---

class TableCellRef(CompactModel):
    table_index: Offset = 0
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
    "RESTRUCTURE_PART",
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
    label_change: LabelChange | None = None   # M7: carries split/merge target label evidence (ADDED/DELETED)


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
    evidence_basis: str | None = None         # S8: rationale if risk reclassification was authorized


# --- M5 Additive Routing Metadata Types (optional on StructuredComparisonResponse) ---

RouteClass = Literal[
    "EXACT_FAST_PATH",
    "CERTIFIED_SHORTCUT",
    "FULL_STRUCTURED",
    "HEURISTIC_ROUTE",
    "BUDGET_LIMITED",
]


class RoutingDecision(CompactModel):
    scope: str = Field(min_length=1)
    route_class: RouteClass
    stage1_strategy: Literal["EXACT_MATCH", "TABLE_DIFF", "STRUCTURED_DIFF", "TEXT_DIFF"]
    stage2_actions: list[Literal[
        "GLOBAL_ALIGNMENT",
        "PARAGRAPH_MOVE_DETECTION",
        "RECOVERY",
        "UNRESOLVED_FALLBACK",
    ]] = Field(default_factory=list)
    reason: str = Field(min_length=1)
    old_node_ids: list[NodeID] = Field(default_factory=list)
    new_node_ids: list[NodeID] = Field(default_factory=list)


class RoutingMetadata(CompactModel):
    processing_status: Literal["COMPLETE", "PARTIAL"]  # HTTP 200 only; hard failures return HTTP 422
    decisions: list[RoutingDecision] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)


# --- M8 Additive Table Diff Types (optional on AlignedPair) ---

TableStatus = Literal["COMPLETE", "INCOMPLETE_BUDGET", "REFUSED_IRREGULAR"]


class TableColumnMapping(CompactModel):
    old_col: Offset | None = None
    new_col: Offset | None = None
    old_header: str | None = None
    new_header: str | None = None
    status: Literal["MATCHED", "MOVED", "ADDED", "DELETED"]


class TableCellDiff(CompactModel):
    col_index_old: Offset | None = None
    col_index_new: Offset | None = None
    column_header: str | None = None
    old_span: Span | None = None              # start == end allowed for empty cell (N-SDM-1)
    new_span: Span | None = None              # start == end allowed for empty cell (N-SDM-1)
    word_changes: list[WordChange] = Field(default_factory=list)
    entity_deltas: list[EntityDelta] = Field(default_factory=list)
    review_priority: ReviewPriority = "LOW"
    warnings: list[str] = Field(default_factory=list)
    needs_review: bool = False


class TableRowDiff(CompactModel):
    row_key: str | None = None
    old_row_index: Offset | None = None
    new_row_index: Offset | None = None
    old_row_span: Span | None = None
    new_row_span: Span | None = None
    status: Literal["UNCHANGED", "MODIFIED", "MOVED", "MOVED_AND_MODIFIED", "ADDED", "DELETED"]
    review_priority: ReviewPriority = "LOW"
    cell_diffs: list[TableCellDiff] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    needs_review: bool = False


class TableDiffResult(CompactModel):
    table_index: Offset = 0                   # index into owning node.table_grids
    table_status: TableStatus
    has_header: bool = False
    key_columns: list[Offset] = Field(default_factory=list)
    columns: list[TableColumnMapping] = Field(default_factory=list)
    rows: list[TableRowDiff] = Field(default_factory=list)
    review_priority: ReviewPriority = "HIGH"  # propagated to owning AlignedPair (R3-M8-1)
    warnings: list[str] = Field(default_factory=list)
    needs_review: bool = True
```

**Additive Optional Fields Summary (strictly `None` / `[]` / `False` defaults per `SDM-4`):**
- On `CompactNode`: `number_span: Span | None = None`, `label_span: Span | None = None`, `heading_span: Span | None = None`, `body_span: Span | None = None`, `layout_bbox: LayoutBBox | None = None`, `paragraph_boundaries: list[Offset] = Field(default_factory=list, max_length=256)`, `table_grids: list[TableGrid] = Field(default_factory=list)`.
- On `WordChange`: `old_anchor: Offset | None = None`, `new_anchor: Offset | None = None`.
- On `AlignedPair`: `change_types: list[ChangeType] = Field(default_factory=list)`, `label_change: LabelChange | None = None`, `relation_ids: list[str] = Field(default_factory=list)`, `cross_type_match: bool = False`, `new_node_type: Kind | None = None`, `table_diffs: list[TableDiffResult] = Field(default_factory=list)`, `evidence_basis: str | None = None`.
- On `StructuredComparisonResponse`: `relations: list[NodeRelation] = Field(default_factory=list)`, `routing_metadata: RoutingMetadata | None = None`.

### 1.2 Strict Relation Validators & Legal Composition Rules (`SDM-1` — CLOSED in Rev 3, Preserved)
Every `b3-v2` response with non-empty `relations` MUST pass ALL 8 invariants:
1. **Unique `relation_id`** across `result.relations`.
2. **Per-Type Member Role Cardinalities:**
   - `ONE_TO_MANY_SPLIT`: `1` `(old, "SOURCE")` and `2..4` `(new, "PART")`; zero other roles.
   - `MANY_TO_ONE_MERGE`: `2..4` `(old, "PART")` and `1` `(new, "TARGET")`; zero other roles.
   - `MANY_TO_MANY_RESTRUCTURE`: `2..4` `(old, "PART")` and `2..4` `(new, "PART")`; zero other roles.
   - `CROSS_TYPE_MATCH`: `1` `(old, "PRIMARY")` and `1` `(new, "PRIMARY")` with `nodes["old"][o].node_type != nodes["new"][n].node_type`.
   - `PARAGRAPH_MOVE`: `1` `(old, "PARAGRAPH_UNIT", span!=None)` and `1` `(new, "PARAGRAPH_UNIT", span!=None)`.
   - `TABLE_ROW_MOVE`: `1` `(old, "PRIMARY", span!=None)` and `1` `(new, "PRIMARY", span!=None)`.
3. **Member Uniqueness:** No duplicate `(side, node_id, span)` inside `relation.members`; no duplicate `(side, node_id)` inside `ONE_TO_MANY_SPLIT`, `MANY_TO_ONE_MERGE`, `MANY_TO_MANY_RESTRUCTURE`, or `CROSS_TYPE_MATCH`.
4. **Evidence Subset of Members:** Every `(ev.side, ev.node_id)` matches at least one `m in relation.members`; if both spans present, `m.span.start <= ev.span.start <= ev.span.end <= m.span.end`; `ev.kind != "CONTENT_ANCHOR"` and non-empty-cell requires `span.start < span.end <= len(node.own_text)`.
5. **Symmetric `paired_with_index`:** If `ev[k].paired_with_index == j`, then `0 <= j < len(evidence)`, `j != k`, `ev[j].paired_with_index == k`, and `ev[k].side != ev[j].side`.
6. **Bidirectional Row Links & Exactly-Once Ownership:** Every `CompactNode` appears in **exactly one** owning `AlignedPair` row in `result.alignments`. `rel.relation_id in row.relation_ids` **iff** `("old", row.old_node_id)` or `("new", row.new_node_id)` appears in `rel.members`.
7. **Span-Claim Exclusivity & Legal Compositions:**
   - Each `(side, node_id)` belongs to **at most ONE** restructuring relation (`ONE_TO_MANY_SPLIT`, `MANY_TO_ONE_MERGE`, `MANY_TO_MANY_RESTRUCTURE`).
   - On any `(side, node_id)`, `PARAGRAPH_MOVE` member spans are mutually disjoint.
   - Restructuring relations MAY coexist with `RENUMBERED` / `MOVED` / `CONTENT_MODIFIED` / `ADDED` / `DELETED` on owning `AlignedPair` rows; `CROSS_TYPE_MATCH` MAY coexist with `CONTENT_MODIFIED` / `RENUMBERED` / `LABEL_CHANGED`; `TABLE_ROW_MOVE` MAY coexist with `table_diffs`.
8. **Review & Warning Aggregation:** `rel.needs_review == bool(rel.warnings)`; `rel.review_priority == "CRITICAL"` implies `rel.needs_review is True`; `result.warnings` equals sorted union of document, row, and relation warnings (+ `SEMANTIC_ANALYSIS_INCOMPLETE` if incomplete).

### 1.3 Complete Contradiction-Free `category ↔ change_types ↔ label_change ↔ relation` Truth Table (Resolves `SDM-3`, `M2-2`)

**Single Canonical Definitions:**
- `kappa_old = canonical_label_key(old.number_label)` (`str | None`), `kappa_new = canonical_label_key(new.number_label)` (`str | None`).
- `renumbered = (kappa_old is not None and kappa_new is not None and kappa_old != kappa_new)`
- `label_one_sided = (kappa_old is None) != (kappa_new is None)` *(reachable on paired rows via M7 `CROSS_TYPE_MATCH`!)*
- `label_format_only = (kappa_old == kappa_new) and (old.number_label != new.number_label)` *(e.g., `Điều 2 → ĐIỀU 2`, `Khoản 1 → 1.`)*

**Per-Relation Member Marker Rule (Deterministic & Exact — Resolves `SDM-3`):**
For any owning `AlignedPair` row participating in a restructuring relation `rel` in `result.relations`:
- If `rel.relation_type == "ONE_TO_MANY_SPLIT"` → row MUST include `"SPLIT"` in `change_types` (applies to ALL roles: `SOURCE` whether paired or `DELETED`, AND every `PART` whether paired or `ADDED`!).
- If `rel.relation_type == "MANY_TO_ONE_MERGE"` → row MUST include `"MERGED"` in `change_types` (applies to ALL roles: every `PART` whether paired or `DELETED`, AND `TARGET` whether paired or `ADDED`!).
- If `rel.relation_type == "MANY_TO_MANY_RESTRUCTURE"` → row MUST include `"RESTRUCTURED"` in `change_types` (applies to ALL roles: every `old`/`new` `PART`, whether paired, `DELETED`, or `ADDED`!).
- Conversely, `"SPLIT"` / `"MERGED"` / `"RESTRUCTURED"` may appear in `row.change_types` **iff** a matching `NodeRelation` exists in `row.relation_ids`! (Denote `R_markers = {"SPLIT", "MERGED", "RESTRUCTURED"}`.)

**Exhaustive 7-Category State Machine (`b3-v2` Validator Enforces EVERY Row):**

| `category` | Endpoints & Body/Move Condition | Mandatory `change_types` | Optional Allowed `change_types` | `AlignedPair.label_change` |
|---|---|---|---|---|
| **`ADDED`** | `old is None, new is not None` | `"ADDED"` | `r in R_markers` (matching `row.relation_ids`) | Strictly `None` *(split/restructure target label lives on `RelationMember.label_change`)* |
| **`DELETED`** | `old is not None, new is None` | `"DELETED"` | `r in R_markers` (matching `row.relation_ids`) | Strictly `None` *(merge/restructure source label lives on `RelationMember.label_change`)* |
| **`UNCHANGED`** | Paired, body identical, not moved, NOT `renumbered` | `"LABEL_CHANGED"` **iff** `label_one_sided`; `"FORMAT_CHANGED"` **iff** `label_format_only` (mutually exclusive with `label_one_sided`) | `r in R_markers` (matching `row.relation_ids`) | Mandatory `LabelChange(kind="ADDED"|"DELETED")` **iff** `label_one_sided` (`M2-2`!); strictly `None` when `kappa_old == kappa_new` |
| **`RENUMBERED`** | Paired, body identical, not moved, `renumbered` (`kappa_old != kappa_new`, both non-null) | `"RENUMBERED"` | `r in R_markers` (matching `row.relation_ids`) | Mandatory `LabelChange(kind="RENUMBERED")` |
| **`MODIFIED`** | Paired, body changed (`bool(word_changes)`), not moved | Exactly one of `"CONTENT_MODIFIED"` OR `"FORMAT_CHANGED"` (never both; `"CONTENT_MODIFIED"` whenever non-format edit exists or `INCOMPLETE_BUDGET` or `change_guard` fires!) | `"RENUMBERED"` (iff `renumbered`), `"LABEL_CHANGED"` (iff `label_one_sided`), `r in R_markers` | Mandatory non-null (`RENUMBERED` / `ADDED` / `DELETED`) iff `kappa_old != kappa_new`; strictly `None` if `kappa_old == kappa_new` |
| **`MOVED`** | Paired (`ARTICLE`/`CLAUSE`), body identical, moved | `"MOVED"` | `"PARENT_CHANGED"` (iff `parent_status == "CHANGED"`), `"RENUMBERED"` (iff `renumbered`), `"LABEL_CHANGED"` (iff `label_one_sided`), `"FORMAT_CHANGED"` (iff `label_format_only`), `r in R_markers` | Mandatory non-null iff `kappa_old != kappa_new`; strictly `None` if `kappa_old == kappa_new` |
| **`MOVED_AND_MODIFIED`** | Paired (`ARTICLE`/`CLAUSE`), body changed, moved | `"MOVED"` AND exactly one of `"CONTENT_MODIFIED"` OR `"FORMAT_CHANGED"` | `"PARENT_CHANGED"` (iff `parent_status == "CHANGED"`), `"RENUMBERED"` (iff `renumbered`), `"LABEL_CHANGED"` (iff `label_one_sided`), `r in R_markers` | Mandatory non-null iff `kappa_old != kappa_new`; strictly `None` if `kappa_old == kappa_new` |

**Additional Cross-Cutting Validator Invariants (`b3-v2`):**
- `change_types` is strictly sorted and deduplicated.
- `parent_status == "CHANGED"` **iff** `"PARENT_CHANGED" in change_types`.
- `cross_type_match is True` **iff** `paired and nodes["old"][old_id].node_type != nodes["new"][new_id].node_type`, requiring `alignment_stage == "STAGE3_RECOVERY"` and `new_node_type == nodes["new"][new_id].node_type`.
- `alignment.py:315-317` (which previously compared raw `old.number_label == new.number_label`) is updated in `b3-v2` to check `kappa` per the table above while keeping `b3-v1` untouched!

---

## 2. Schema Versioning & Wire-Exact Compact Serialization (`SDM-2`, `SDM-4`, `N-SDM-1`)

1. **Strict Non-Breaking Evolution (`SDM-4` — CLOSED in Rev 3):**
   - `b3-v1` payloads validate with exact legacy rules forever.
   - `b3-v2` core invariants are frozen at M2; every post-M2 field (`label_span`, `heading_span`, `body_span`, `layout_bbox`, `paragraph_boundaries`, `table_grids`, `routing_metadata`, `table_diffs`, `new_node_type`, `cross_type_match`, `evidence_basis`) is strictly optional with safe defaults, validated ONLY when present/non-default.
   - Frozen M2-era `b3-v2` JSON fixture MUST pass `StructuredComparisonResponse.model_validate()` across M4–M9.
2. **Wire-Exact Serialization (`SDM-2`, `N-SDM-1`):**
   - `serialize_structured_response(payload: StructuredComparisonResponse | dict) -> bytes`:
     - **Always validates** `dict` inputs into `StructuredComparisonResponse.model_validate(payload)` first (`N-SDM-1`) so worker `check_compact_size()` and FastAPI routes (`/api/v1/comparisons/structured/{text,pdf}` returning `Response(content=encoded, media_type="application/json")`) emit **100% byte-identical JSON**!
     - Omits ONLY `None`/empty/False additive `b3-v2` optional keys (`old_anchor`, `new_anchor`, `label_change`, `number_span`, `label_span`, `heading_span`, `body_span`, `layout_bbox`, `paragraph_boundaries`, `table_grids`, `relation_ids`, `relations`, `table_diffs`, `routing_metadata`, `new_node_type`, `cross_type_match=False`, `evidence_basis`), while ALWAYS preserving every `b3-v1` required key!

---

## 3. Formal Safety Invariants (`S1`–`S8`) — Including Global Risk Preservation (`DEC-RISK-PRESERVATION-20261201`, Resolves `R3-X2`)

1. **Invariants `S1`–`S7`:** Preserved verbatim from `.orchestration/specs/H3a7-safety-redesign-spec.md §3` (as hardened in `H3a8`) and enforced programmatically via **`tests/test_safety_invariants.py`** at EVERY milestone M2–M9!
2. **Formal Invariant S8 — Heuristic Risk Preservation (`DEC-RISK-PRESERVATION-20261201`, Resolves `R3-X2`, `M3-2`, `M7-1`, `R3-M8-1`):**
   > **STATEMENT (S8):** Across every heuristic or structural alignment/recovery mechanism (`M3` F-02 recovery, `M5` paragraph alignment & heuristic routing, `M7` 1:1/split/merge/restructure/cross-type recovery, `M8` table row/cell matching & grid-span exclusion, `M9` approximate diff fallback), **no heuristic pairing or relationship lacking strong verified confirming evidence may lower `review_priority` or clear `needs_review` below the unpaired baseline evaluation under the active `review_priority` contract!**

   - **Strict Concept Separation:**
     1. **Baseline Risk (`P_base`):** `max(classify(DELETED u_i), classify(ADDED v_j))` evaluated over every involved node/row/cell independently under `review_priority.py` (priority order: `LOW < MEDIUM < HIGH < CRITICAL`).
     2. **Alignment Confidence:** Match/recovery score (`alignment_confidence`, `relation.confidence`); informational ONLY — high heuristic score NEVER alone cancels material baseline risk.
     3. **Confirmed Semantic Risk (`P_sem`):** Priority computed from paired `entity_deltas`, `table_diffs`, and `warnings`.
     4. **Uncertainty & Review Warning:** Explicit warnings (`AMBIGUOUS_CLAUSE_ALIGNMENT`, `SPLIT_RESTRUCTURE_REVIEW`, `TABLE_REQUIRES_MANUAL_REVIEW`, `TABLE_BUDGET_EXCEEDED`, `DIFF_SEGMENT_APPROXIMATED`) + `needs_review = True`.
     5. **Evidence Rationale (`evidence_basis`):** Persisted ONLY when an explicit approved rule authorizes evaluating a paired/restructured unit below `P_base`.
   - **Exact Enforcement Matrix (NO unconditional inflation — exact narrow authorization rules):**
     - **M3 F-02 Recovery (`lex < tau_orphan`):** `effective_priority = max(P_sem, P_base)` AND `AMBIGUOUS_CLAUSE_ALIGNMENT` + `needs_review = True`. (Unrelated boilerplate with party names or equal-amount clauses can NEVER drop `HIGH → MEDIUM` or `CRITICAL → HIGH`!)
     - **M5 `CERTIFIED_SHORTCUT` / `PARAGRAPH_MOVE`:** Shortcut runs ONLY where warnings/reviews/priorities are provably identical (`M5-1` Rev 4); `PARAGRAPH_MOVE` never lowers owning row priority and runs H3a8 `change_guard` on modified paragraphs.
     - **M7 Stage 3 `ONE_TO_ONE` / `CROSS_TYPE` / `MANY_TO_MANY`:** `effective_priority = max(P_sem, P_base)` AND `needs_review = True`!
     - **M7 `ONE_TO_MANY_SPLIT` / `MANY_TO_ONE_MERGE`:**
       - *Authorized narrowing rule:* Reclassification of an entity inside a verbatim moved span (`SPLIT_MOVED_UNCHANGED`) is permitted **ONLY** when the source and target entities occupy **exact positionally mapped 1-to-1 verbatim spans** (consumed 1-to-1, `N-M7-1`!) with identical normalized value/unit/currency AND zero net polarity/scope/number edit in the surrounding clause; `evidence_basis = "VERBATIM_POSITIONAL_SPLIT_MATCH"` is persisted, and **`needs_review = True`** (`SPLIT_RESTRUCTURE_REVIEW`) ALWAYS remains set (because structural split can still alter legal scope!).
       - Any non-verbatim / altered / unmatched entity or guard warning retains `max(P_sem, P_base)` (`CRITICAL` for altered money/modality!).
     - **M8 Table Diff & Grid-Span Exclusion (`R3-M8-1`):**
       - Owning row priority = `max(row_prose_priority, max(t.review_priority for t in row.table_diffs))`; owning row `warnings = union(row_prose_warnings, table_warnings)`.
       - Exclude a `table_grid` span from row-level B3 **ONLY** when BOTH sides of that grid are paired and fully assessed (`table_status == "COMPLETE"`). Any unpaired, `REFUSED_IRREGULAR`, or `INCOMPLETE_BUDGET` grid stays in row B3 (or enforces `>= max(P_base, HIGH)` + `needs_review = True`, NEVER dropping a price edit below `CRITICAL`!).
     - **M9 Approximate Diff Fallback:** `approximated=True` unconditionally forces `DIFF_SEGMENT_APPROXIMATED` + `needs_review = True` + `processing_status = "PARTIAL"` and `effective_priority >= max(P_sem, HIGH)`.
   - **Test Mandate:** `tests/test_safety_invariants.py` adds `test_invariant_s8_heuristic_risk_preservation_*` expanded at M3, M5, M7, M8, and M9!

---

## 4. Exact `AlignmentBudget` Resource Registry (`SDM-2` — CLOSED in Rev 3, Preserved)

| Exact `budget.charge()` Resource Name | `AlignmentBudget` Field | Config Constant | Owner Stage | Degraded / Failure Behavior |
|---|---|---|---|---|
| *(parser check)* | — | `MAX_STRUCTURE_NODES = 3_000` | Parser (`jobs.py:70`, `clause_aligner.py:39`) | HTTP 422 `STRUCTURE_TOO_LARGE` |
| `"pairs"` | `max_pairs` | `MAX_ALIGNMENT_PAIRS = 50_000` | Stage 1/2 (`clause_aligner.py`; post-E2 survivors in M6) | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"score_work"` | `max_score_work` | `MAX_SCORE_WORK = 5_000_000` | Vectorization & scoring (`clause_aligner.py`) | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"dimension"` | `max_dimension` | `MAX_ASSIGNMENT_DIMENSION = 256` | Connected component cap (`assignment.py:131`) | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"cubic"` | `max_cubic` | `MAX_ASSIGNMENT_CUBIC = 256**3` | Hungarian solver (`assignment.py:133`) | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"lis"` | `max_lis` | `MAX_LIS_WORK = 1_000_000` | Weighted LIS (`clause_aligner.py:230`; Fenwick in M6) | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"diff_total"` | `max_diff_total` | `MAX_DIFF_TOTAL_WORK = 10_000_000` | Local diff (`compact_alignment.py`; table-aware in M8; step-budgeted in M9) | M9: coarse fallback + `DIFF_SEGMENT_APPROXIMATED` (`needs_review=True`) |
| `"b3_entities"` | `max_b3_entities` | `MAX_B3_ENTITIES_TOTAL = 512` | Non-table B3 extraction (`compact_alignment.py:150`) | `semantic_stage.status = "INCOMPLETE_BUDGET"` (`UNASSESSED`, `needs_review=True`) |
| `"b3_pair_candidates"` | `max_b3_pair_candidates` | `MAX_B3_PAIR_CANDIDATES = 256` | Per-row entity pairing (`entity_delta.py:78`) | `INCOMPLETE_BUDGET` |
| `"b3_pair_candidates_total"` | `max_b3_pair_candidates_total` | `MAX_B3_PAIR_CANDIDATES_TOTAL = 100_000` | Total B3 pairing (`compact_alignment.py:156`) | `INCOMPLETE_BUDGET` |
| `"b3_token_ops"` | `max_b3_token_ops` | `MAX_B3_TOKEN_OPERATIONS = 20_000` | B3 tokenization (`compact_alignment.py:145`) | `INCOMPLETE_BUDGET` |
| `"index_postings"` *(NEW M6)* | `max_index_postings` | `MAX_INDEX_POSTINGS = 2_000_000` | M6 inverted index traversal | HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `"recovery_work"` *(NEW M7)* | `max_recovery_work` | `MAX_RECOVERY_WORK = 500_000` | M7 Stage 3 recovery | Graceful: `RECOVERY_BUDGET_EXCEEDED` (`needs_review=True`, `processing_status="PARTIAL"`) |
| `"table_cells"` *(NEW M8)* | `max_table_cells` | `MAX_TABLE_CELLS_TOTAL = 4_000` | M8 table diff (isolated from B3!) | Localized: table `INCOMPLETE_BUDGET` + `TABLE_BUDGET_EXCEEDED`; non-table clauses stay `COMPLETE` |
| `"table_entities"` *(NEW M8)* | `max_table_entities` | `MAX_TABLE_ENTITIES_TOTAL = 2_048` | M8 cell entities (isolated from `b3_entities`!) | Localized: table `INCOMPLETE_BUDGET` + `TABLE_BUDGET_EXCEEDED`; `processing_status="PARTIAL"` |
| *(wire check)* | — | `MAX_COMPACT_BYTES = 8 * 1024 * 1024` | `check_compact_size()` (`jobs.py:44`) | HTTP 422 `RESULT_TOO_LARGE` |

---

## 5. Canonical Sequential Milestone Dependency DAG (`X-2` — CLOSED in Rev 3, Preserved)

```mermaid
flowchart LR
    H3a8["H3a8 Safety Net (Codex Gate 6)"] --> SEC_A["SEC-F15.2-A Streaming & page.close() [DESIGN APPROVED]"]
    SEC_A --> SEC_B["SEC-F15.2-B Multi-Layer PDF Isolation"]
    SEC_A --> M2["M2 Multi-Dim Evidence + b3-v2 Base"]
    M2 --> M3["M3 Alignment Correctness (Joint F-02+F-19 + S8)"]
    M3 --> M4["M4 Unified Document IR"]
    M4 --> M5["M5 Adaptive Router (2-Stage)"]
    M5 --> M6["M6 Exact Pruning & Fenwick LIS [DESIGN APPROVED]"]
    M6 --> M7["M7 Relationship Recovery (Phase 5 + S8)"]
    M7 --> M8["M8 Table Diff (Phase 6 — STRICTLY AFTER P5 + S8)"]
    M8 --> M9["M9 Integration, F-16 Diff & Phase 7 [DESIGN APPROVED]"]
    SEC_B --> M9
```

- `M8` strictly depends on `M7`.
- Approved designs (`SEC-F15.2-A`, `M6`, `M9`, `TRACEABILITY-MATRIX`) are locked at their Revision 3 hashes (`snapshots/rev3/MANIFEST.json`) per `DEC-INC-APPROVAL-20261201`.
