# SHARED-DATA-MODEL — Unified Cross-Milestone Schema, Safety & Budget Contract (M2–M9)

- **Document ID:** `SHARED-DATA-MODEL`
- **Status:** `DESIGN_CHALLENGE_REQUIRED` (batched into Claude Master Package #02)
- **Author:** Antigravity (Master Orchestrator)
- **Resolves:** Claude Design Challenge Cross-Milestone findings `C-1`, `C-2`, `C-3`, `C-4`, `C-5`, plus `M2-3`, `M2-4`, `M2-6`, `M5-1`, `M7-2`, `M7-3`, `M7-4`, `M8-2`.
- **Authority:** Single canonical contract referenced by `M2`–`M9` specs. No milestone spec may contradict or fork these models, invariants, or budget rules.

---

## 1. Unified Evidence & Multi-Node Relation Model (Resolves `C-1`, `M2-4`, `M5-1`, `M7-2`, `M7-3`, `M7-4`, `M8-2`)

### 1.1 Why One Model
Prior drafts implicitly assumed one `AlignedPair` row = one `(old_node, new_node)` pair with flat body `word_changes`. That broke under:
- **M2:** zero-length insert/delete anchors on the opposite side (`M2-4`).
- **M5:** sub-node paragraph moves (`PARAGRAPH_MOVE`), forbidden on `PARAGRAPH` rows by `alignment.py:277-278` (`M5-1`).
- **M7:** 1:N splits, N:1 merges, N:M restructures, cross-type matches, and split-target label evidence (`M7-2`, `M7-3`, `M7-4`).
- **M8:** cell-level edits and row moves inside tables (`M8-2`, `M8-3`).

All four now share ONE minimal, strict Pydantic (`extra="forbid", strict=True`) model introduced in **M2 (`b3-v2`)** and progressively populated by **M5, M7, M8**.

### 1.2 Canonical Core Types

```python
class Span(CompactModel):
    start: Offset
    end: Offset  # start < end for content spans; start == end allowed ONLY for anchor kinds


class LabelChange(CompactModel):
    old_label: str | None = None
    new_label: str | None = None
    old_canonical: str | None = None          # kappa(old_label)
    new_canonical: str | None = None          # kappa(new_label)
    old_number_span: Span | None = None       # strictly inside [0, old.body_offset)
    new_number_span: Span | None = None       # strictly inside [0, new.body_offset)
    kind: Literal["RENUMBERED", "FORMAT_ONLY", "ADDED", "DELETED"]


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
    span: Span | None = None                  # char offsets into node.own_text
    cell_ref: TableCellRef | None = None
    kind: EvidenceKind
    paired_with_index: Offset | None = None   # optional index into sibling EvidenceRef in same relation


class RelationMember(CompactModel):
    side: Side
    node_id: NodeID
    role: Literal["PRIMARY", "SOURCE", "TARGET", "PART", "PARAGRAPH_UNIT"]
    span: Span | None = None                  # sub-node char range in node.own_text (None = full node)
    label_change: LabelChange | None = None   # M7-4: carries split/merge label evidence (e.g. None -> "2")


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

### 1.3 Exactly-Once Ownership + Relation Reference Invariant (Resolves `M7-3`)
To avoid weakening today's exact node coverage:
1. **Exactly-Once Ownership in `alignments`:** EVERY `CompactNode` in `old_document.nodes` and `new_document.nodes` STILL appears in **exactly one** `AlignedPair` row in `result.alignments` (its **owning row**). No node may appear in zero rows or in two rows.
2. **Multi-Node & Sub-Node Relations live in `result.relations: list[NodeRelation]`:**
   - Each participating `AlignedPair` carries `relation_ids: list[str]` (default empty; omitted when empty in wire JSON if `b3-v1`).
   - In a `ONE_TO_MANY_SPLIT` (`old_1 -> {new_1, new_2}`): the strongest primary pair (if kept 1:1) owns `(old_1, new_1)` and `new_2` owns its `AlignedPair(old=None, new=new_2, category="ADDED")` — OR if `old_1` was originally unmatched, `old_1` owns `DELETED` and `new_1, new_2` own `ADDED` — and the single `NodeRelation(relation_type="ONE_TO_MANY_SPLIT")` binds `old_1`, `new_1`, `new_2` together with exact sub-node `EvidenceRef` spans (`SPLIT_SOURCE` <-> `SPLIT_PART`, `MOVE_SOURCE` <-> `MOVE_TARGET`) and per-member `label_change` (`None -> "2"`).
   - In a `PARAGRAPH_MOVE` (M5): the owning `PARAGRAPH` `AlignedPair` rows remain valid under `alignment.py` (never emitting an illegal `PARAGRAPH MOVED` category!), while a `NodeRelation(relation_type="PARAGRAPH_MOVE")` carries the paired `PARAGRAPH_MOVE_SOURCE` and `PARAGRAPH_MOVE_TARGET` spans and sets `needs_review` / `review_priority` cleanly.
   - In a `CROSS_TYPE_MATCH` (M7): `AlignedPair` adds optional `new_node_type: Kind | None = None` and `cross_type_match: bool = False`. In `b3-v2`, `nodes["old"][old_id].node_type != nodes["new"][new_id].node_type` is legal **if and only if** `cross_type_match is True` and `alignment_stage == "STAGE3_RECOVERY"` and `new_node_type == nodes["new"][new_id].node_type`.
3. **Validator Invariants for `relations` (`b3-v2`):**
   - `relation_id` values are globally unique across `result.relations`.
   - Every `member.node_id` and `evidence.node_id` exists in `nodes[side]`.
   - Every `span` satisfies `0 <= span.start <= span.end <= len(node.own_text)`; non-anchor kinds (`kind != "CONTENT_ANCHOR"`) require `span.start < span.end`.
   - Every `rid` in any `AlignedPair.relation_ids` exists in `result.relations`, AND that `NodeRelation.members` contains at least one of `(old, row.old_node_id)` or `(new, row.new_node_id)`.
   - `relation.needs_review == bool(relation.warnings)` (and `relation.review_priority == "CRITICAL"` implies `relation.needs_review is True`).
   - `result.warnings` equals the sorted union of `old_document.warnings`, `new_document.warnings`, all `AlignedPair.warnings`, all `NodeRelation.warnings`, and (`"SEMANTIC_ANALYSIS_INCOMPLETE"` if incomplete).
   - `result.needs_review == bool(result.warnings or old_document.needs_review or new_document.needs_review)`.

### 1.4 Unified Frontend Evidence Projection (`frontend/src/evidence.ts`)
- Single pure function `buildEvidenceSegments(node, side, row, relations)` produces ordered, non-overlapping UI segments:
  ```ts
  export type EvidenceSegmentKind =
    | 'equal'
    | 'insert'
    | 'delete'
    | 'replace'
    | 'anchor'           // zero-length inline marker (resolves M2-4)
    | 'label'
    | 'move'
    | 'split_merge'
    | 'format'
    | 'entity'
  ```
- Used by **both** interactive `DiffPane` / `AnalysisPanel` AND `buildHtmlReport` (export) so inline edits, zero-length anchors (including offset `0` and `len(own_text)`), label highlights, paragraph moves, split/merge links, and table cell diffs render identically from ONE source of truth.

---

## 2. Schema Versioning, Wire Compactness & Field Ownership (Resolves `C-3`, `M2-3`, `M2-6`)

### 2.1 Explicit Dual-Version Contract (`b3-v1` vs `b3-v2`)
- **`b3-v1` (Frozen H3a6 / Baseline):** Validated with exact existing `b3-v1` rules. Stored `b3-v1` JSON fixtures MUST continue to pass `StructuredComparisonResponse.model_validate()` without modification!
- **`b3-v2` (Introduced in M2; extended additively in M4/M5/M7/M8):**
  - `b3_schema_version: Literal["b3-v1", "b3-v2"] = "b3-v2"` (default for new responses produced after M2; explicit `"b3-v1"` payloads trigger `b3-v1` validation branch).
  - All new invariants (`category` <-> `change_types` via $\kappa$, mandatory non-null `label_change` on `RENUMBERED`, mandatory opposite-side anchor on insert/delete opcodes, `relations` checks, `STAGE3_RECOVERY`, `cross_type_match`, `table_diff`) are **version-gated on `b3_schema_version == "b3-v2"`**.
- **Frontend compatibility (`frontend/src/api.ts`):** Accepts both `"b3-v1"` and `"b3-v2"`; defaults missing `b3-v2` fields (`relations: []`, `change_types: []`, `relation_ids: []`, `table_diff: null`, `routing_metadata: null`).

### 2.2 Wire Size Protection (Resolves `M2-6` & `M4-4`)
To prevent optional/null metadata from pushing near-limit results over `MAX_COMPACT_BYTES = 8 MiB`:
- On `WordChange` (`old_anchor`, `new_anchor`), `CompactNode` (`heading_span`, `label_span`, `number_span`, `body_span`, `layout_bbox`, `paragraph_boundaries`, `table_grid`), and `AlignedPair` (`label_change`, `new_node_type`, `table_diff`, `relation_ids`), **omit `None` / empty default fields when serializing JSON/pickle** (via helper `compact_dict` / `exclude_none=True` on additive optional keys while keeping all `b3-v1` required keys explicitly present).
  - Example: an equal/replace `WordChange` carries **0 extra bytes** (`old_anchor` and `new_anchor` omitted); only one-sided `insert` carries `old_anchor` and `delete` carries `new_anchor`.
- Sentence spans used internally by M5/M7 stay **internal engine structures** (NOT serialized into `CompactNode` JSON — resolves `M4-4` 5 MB JSON bloat!).

### 2.3 Canonical Field Ownership & Collision Resolution (Resolves `C-3` Table)

| Concept | Owner Milestone | Exact Definition & Non-Collision Rule |
|---|---|---|
| `CompactNode.number_span` | **M2** | Exact char span of the **number token only** inside `[0, body_offset)` (computed once by `extract_number_span(own_text, number_label, body_offset)`; `None` when uncertain — never guesses). |
| `CompactNode.label_span` | **M4** | Exact char span of the **whole label prefix** inside `[0, body_offset)` (e.g. `"Điều 2."`). Invariant: when both `label_span` and `number_span` are non-null, `label_span.start <= number_span.start < number_span.end <= label_span.end`. |
| `CompactNode.heading_span` | **M4** | Exact char span of the title text inside `own_text`. Validated after applying the **same** `recognition_text` normalization (NBSP `\u00a0`, BOM `\ufeff`, whitespace collapse) used to construct `title` (resolves `M4-1`). |
| `CompactNode.body_span` | **M4** | Single canonical definition: `Span(start=body_offset, end=len(own_text))` when `body_offset < len(own_text)` else `None`. (Replaces the two conflicting definitions in M4 draft — resolves `M4-5`.) |
| `CompactNode.layout_bbox` | **M4** | Optional aggregated page bounding box `{page, x0, top, x1, bottom}` computed from PDF `line_boxes` when `LINE_GEOMETRY_UNAVAILABLE` is absent; `None` for plain text or missing geometry (resolves `M4-5` & Master Phase 1). |
| `CompactNode.paragraph_boundaries` | **M4** | Optional list of `Offset` positions (char offsets in `own_text` where blank-line or explicit visual paragraph breaks occur, capped at 256 per node) — resolves `M4-5` & Master Phase 1 without JSON bloat. |
| `CompactNode.table_grid` | **M4** (data) / **M8** (diff) | Optional structured `TableGrid` metadata stored directly on the **owning node** (`TABLE`, `ARTICLE`, or `CLAUSE`) WITHOUT splitting the 2-level tree or changing `own_text` ownership (resolves `M4-2`). |
| Inline Article Title (`F-22`) | **M3** (scorer bound) / **M4** (parser) | M3 adds ONLY the defensive length bound inside `similarity.title_similarity()`. Parser `read_heading()` split + explicit `has_inline_body: bool` flag (preventing false `ARTICLE_TITLE_UNRESOLVED`) lands **once** in M4 (resolves `M3-4`, `M4-3`, `C-3`). |
| `AlignedPair.label_change` vs `RelationMember.label_change` | **M2** & **M7** | `AlignedPair.label_change` is non-null ONLY on paired rows with label change (`RENUMBERED` / `FORMAT_ONLY`); strictly `None` on unpaired rows. Split/merge added/deleted targets carry label evidence on `RelationMember.label_change` inside `NodeRelation` (resolves `M7-4`). |
| `AlignedPair.change_types` | **M2** | Sorted deduplicated subset of `["CONTENT_MODIFIED", "RENUMBERED", "MOVED", "PARENT_CHANGED", "FORMAT_CHANGED", "ADDED", "DELETED"]`. Derived from the exact same $\kappa(\text{number\_label})$ relation as `category` (resolves `M2-1`, `M2-2`, `M2-5`). |
| `AlignedPair.table_diff` | **M8** | Optional `TableDiffResult` on `AlignedPair` (`extra="forbid"` compliant — resolves `M8-2`). |
| `StructuredComparisonResponse.routing_metadata` | **M5** | Optional `RoutingMetadata{stage1_strategy, stage2_actions, processing_status, reasons}` (resolves `M5-3`). |

---

## 3. Global Safety-Net Invariant (Resolves `C-2`)

### 3.1 Invariant Statement
> **GLOBAL SAFETY INVARIANT:** Across every pipeline path (1:1 `AlignedPair`, M5 `PARAGRAPH_MOVE`, M7 `NodeRelation` split/merge/restructure, and M8 `TableDiffResult` cell edits), any unexplained change to a **number** (ASCII/Unicode digits, spelled Vietnamese number words, Roman ordinals, contrasting ambiguous number words), **polarity/sign marker** (glued `+-−–±`, spaced `+-−±`, accounting `(digits)`), or **negation / modal-scope token** MUST yield `needs_review == True` with an explicit warning and review reason — unless either:
> 1. The token is fully covered by a material entity delta (`MONEY_CHANGE`, `PERCENTAGE_CHANGE`, `MODALITY_SIGNAL_CHANGE`, `DATE_DURATION_CHANGE`, `CROSS_REF_CHANGE`) that itself forces `needs_review == True`, OR
> 2. The pattern is an explicitly documented scope limitation in `.orchestration/known-issues.md` (currently: `A-N3` standalone unit/comparator/exception-word swaps without number/negation change; `A-N5` unpaired `CLAUSE`/`TABLE` additions/deletions under `b3-v1` policy).

### 3.2 Enforcement Rules Per Milestone
- **H3a6 (Baseline Safety Net):** Paired `MODIFIED` / `MOVED_AND_MODIFIED` rows invoke `change_guard.unexplained_changes()` with 3-gate contextual Vietnamese disambiguation, extended sign/accounting-negative tokenization, contrasting ambiguous-word promotion, and one-sided negation-scope modifier detection. Guard NEVER alters `review_priority` or `semantic_signals`.
- **M2:** Guard runs identically on paired rows; `FORMAT_CHANGED` / `RENUMBERED` / `label_change` NEVER suppresses guard execution on body opcodes.
- **M3 / M4 / M5:** No fast path (`EXACT_MATCH` or any router branch) may skip safety checks or drop existing warnings (`M5-2`).
- **M6:** Exact pruning preserves bit-for-bit identical pairings on eligible pairs, so safety-net coverage is strictly invariant.
- **M7 (Split/Merge/Restructure):** Every `NodeRelation` executes a relation-level safety check comparing the source union's unexplained numbers/signs/negations against the target union's **net diff** (subtracting verbatim moved spans, checking edited/dropped/added spans). A number moved verbatim into a split child produces zero false alarm; a number altered or dropped during split/merge sets `UNEXPLAINED_NUMBER_CHANGE` / `UNEXPLAINED_NEGATION_CHANGE` and `relation.needs_review = True`.
- **M8 (Table Diff):** Every `MODIFIED` cell runs `change_guard.unexplained_changes()` on the cell's local word diff (using H3a6's 3-gate logic, NOT bare bigram compounds!). Any flagged cell sets `cell.needs_review = True` and propagates its guard warning to the owning `AlignedPair.warnings` and `AlignedPair.needs_review = True`.
- **Mandatory Gate:** Every milestone M2–M9 MUST include a dedicated test asserting this invariant on its new execution paths!

---

## 4. Unified `AlignmentBudget` & Resource Governance Table (Resolves `C-4`)

Every budgeted resource MUST have a matching `max_<resource>` field on `AlignmentBudget` (`app/engines/alignment_budget.py`) backed by `app/core/config.py`.

| Resource Name | Config Constant | Exact Charge Formula | Charging Stage | Limit Exceeded Behavior |
|---|---|---|---|---|
| `structure_nodes` | `MAX_STRUCTURE_NODES = 3_000` | `len(tree["nodes"])` per document | Parser (M4) | Hard HTTP 422 `STRUCTURE_TOO_LARGE` |
| `index_postings` *(new M6)* | `MAX_INDEX_POSTINGS = 2_000_000` | Total inverted-index posting visits across prefix filter + equal-key hash join | Stage 1/2 Pruning (M6) | Hard HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `pairs` | `MAX_ALIGNMENT_PAIRS = 50_000` | **Post-E2 surviving candidate pairs** (documented owner-visible semantic update from pre-M6 Cartesian `|U|*|V|`; still strictly bounds downstream memory & Hungarian input!) | Stage 1/2 Candidate Gen (M6) | Hard HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `score_work` | `MAX_SCORE_WORK = 5_000_000` | Vectorization tokens + posting dot-product ops + exact pair feature evaluations + title comparisons | Vectorization & Scoring (M3/M6) | Hard HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `assignment_cubic` | `MAX_ASSIGNMENT_CUBIC = 256**3` | `dim ** 3` per connected bipartite component (with `dim <= MAX_ASSIGNMENT_DIMENSION = 256`) | Assignment Solver (M3/M6) | Hard HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `lis_work` | `MAX_LIS_WORK = 1_000_000` | `K * ceil(log2(K + 1))` for Fenwick LIS | Move Detection (M6) | Hard HTTP 422 `ALIGNMENT_BUDGET_EXCEEDED` |
| `diff_work` | `MAX_DIFF_STEP_BUDGET = 2_000_000` / `MAX_DIFF_TOTAL_WORK = 10_000_000` | Bounded work steps inside Anchor-Guided Local Diff (M9/F-16), NOT raw `n*m` token product! | `text_diff.diff_words` (M9) | Graceful coarse-hunk fallback inside oversized unanchored gap + warning `DIFF_SEGMENT_APPROXIMATED` (or 422 only on extreme opcode overflow `> MAX_CHANGE_OPCODES`) |
| `recovery_work` *(new M7)* | `MAX_RECOVERY_WORK = 500_000` | Candidate group evaluations + concatenated-token scoring ops in Stage 3 | Relationship Recovery (M7) | Graceful degradation: stop evaluating remaining recovery candidates, keep Stage 1/2 alignments intact, emit warning `RECOVERY_BUDGET_EXCEEDED` + `needs_review=True` |
| `b3_entities` / `b3_pairs` / `b3_tokens` | `MAX_B3_ENTITIES_TOTAL = 512`, `MAX_B3_PAIR_CANDIDATES_TOTAL = 100_000`, `MAX_B3_TOKEN_OPERATIONS = 20_000` | Non-table clause/article entity extraction & pairing | B3 Semantic Stage | Graceful degradation: `semantic_stage.status = "INCOMPLETE_BUDGET"`, all rows `UNASSESSED` + `SEMANTIC_ANALYSIS_INCOMPLETE` |
| `table_cells` / `table_entities` *(new M8)* | `MAX_TABLE_CELLS_TOTAL = 4_000`, `MAX_TABLE_ENTITIES_TOTAL = 2_048` | Structured table cell comparisons & cell-level entities (**completely isolated** from global `MAX_B3_ENTITIES_TOTAL` — resolves `M8-2`!) | Table Diff (M8) | Graceful degradation per oversized table: emit `TABLE_BUDGET_EXCEEDED` + `TABLE_REQUIRES_MANUAL_REVIEW` (`HIGH`, `needs_review=True`) on that table ONLY; non-table clauses remain `COMPLETE`! |
| `compact_bytes` | `MAX_COMPACT_BYTES = 8 MiB` | `len(pickle.dumps(("ok", result)))` and UTF-8 compact JSON size | Final `check_compact_size` | Hard HTTP 422 `RESULT_TOO_LARGE` |

**Router interaction (M5):** Every executed path charges the exact work it performs. The `EXACT_MATCH` fast path charges `0` alignment pairs/Hungarian work because it performs zero bipartite matching (while STILL running duplicate/warning checks and charging `structure_nodes` and `compact_bytes`).

---

## 5. Canonical Milestone Dependency DAG & Differential Reference Rules (Resolves `C-5`)

```mermaid
flowchart LR
    H3a6["H3a6 Safety Net (Gate 6)"] --> SEC["SEC-F15.2 PDF Streaming Hotfix"]
    SEC --> M2["M2 Multi-Dim Evidence + b3-v2 Base"]
    M2 --> M3["M3 Alignment Correctness (F-02+F-19)"]
    M3 --> M4["M4 Unified Document IR"]
    M4 --> M5["M5 Adaptive Router (2-Stage)"]
    M5 --> M6["M6 Exact Pruning & Fenwick LIS"]
    M6 --> M7["M7 Relationship Recovery"]
    M6 --> M8["M8 Structure-Aware Table Diff"]
    M7 --> M9["M9 Security, F-16 Diff & Phase 7 Hardening"]
    M8 --> M9
```

1. **Dependency Consistency:** `M3` depends on `M2` (because M2 updates `category` / $\kappa$ / `b3-v2` schema validator); `.orchestration/architecture.md` and `task-board.json` MUST reflect this exact DAG (resolves `C-5`).
2. **Differential Reference Rule for M6:** M6's bit-exact differential equivalence test compares M6 (with E1–E6) against the **post-M3 + post-M5 dense reference** (incorporating quantized F-02+F-19 scoring, M3 `title_similarity` bound, and M4/M5 structure), NOT pre-M3 code.
3. **Optional Early Elevation of F-16:** `F-16` (Anchor-Guided Local Diff in `app/engines/text_diff.py`, fully specified in `M9-Phase7-hardening-spec.md`) is module-isolated and may be cherry-picked/elevated right after `SEC-F15.2` if needed before M6/M9 without disturbing the DAG.
