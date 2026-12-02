# Technical Specification — Milestone 5 (Phase 3): Two-Stage Adaptive Diff Router & Paragraph Move Relations

- **Phase:** AEDD Phase 3 (depends on `M4` Phase 1 Unified Document Representation)
- **Shared Contract:** Conforms strictly to `.orchestration/specs/SHARED-DATA-MODEL.md` (`b3-v2`)
- **Resolves:** `dev_identical` fast path, `dev_no_articles`, `dev_moved_paragraph` (`MOVE 0/1 → 1/1`), plus Claude Design Challenge findings `M5-1`, `M5-2`, `M5-3`, `M5-4`, `C-1`, `C-2`
- **Author:** Antigravity (Master Orchestrator) — Revision 2 (post-Claude Design Challenge)
- **Status:** `DESIGN_CHALLENGE_REQUIRED` (batched into Claude Master Package #02)

---

## 1. Architecture Principle & Per-Document Independence (Resolves `M5-4`)

1. **Per-document parse independence (`M5-4`):** `parse_contract_pages()` produces `old_document` and `new_document` **strictly independently** — editing or reordering lines in `new_document` NEVER alters `old_document.nodes`, `node_id`s, or parse decomposition!
2. **Per-region joint routing:** The Adaptive Router (`app/engines/diff_router.py`) operates per aligned structural region on `(old_document, new_document)`, never forcing a single global strategy across mixed contracts (preamble + articles + prose + tables).
3. **Zero safety/warning suppression (`M5-2`, `C-2`):** Every fast path may skip redundant similarity scoring **only**; it MUST preserve 100% identical duplicate warnings (`AMBIGUOUS_CLAUSE_ALIGNMENT`), cross-reference warnings, ambiguous entity warnings, parser warnings, and safety-net guard execution!

---

## 2. Non-Circular Two-Stage Routing Model with Explicit Precedence (Resolves `M5-3`)

Pre-alignment strategy selection (Stage 1) and post-alignment execution actions/status (Stage 2) are strictly separated so no condition depends on its own output!

### 2.1 Stage 1 — Pre-Alignment Region Strategy (Strictly Ordered Precedence)
For each document/region scope, select **exactly one** `stage1_strategy` using strict top-down precedence:

| Priority | Condition (Pure Input Property of `old_scope` & `new_scope`) | `stage1_strategy` | Exact Behavior |
|---|---|---|---|
| **1** | **Full-Metadata Exact Hash Match:** Identical node count, and for every index $k$: `sha256((node_type, kappa(number_label), number_label, title, section_context, own_text))` matches (`M5-4` — includes labels, titles, and `section_context`!) | `EXACT_MATCH` | Skips TF-IDF vectorization & Hungarian scoring (`score_work = 0`), pairs index $k \leftrightarrow k$ with `EXACT_ANCHOR`, **AND** still runs exact duplicate-body check (`Counter(key)[k] > 1` → `AMBIGUOUS_CLAUSE_ALIGNMENT`, `needs_review=True`), cross-ref unresolved check, B3 entity ambiguity check, and preserves all parser/page warnings (`M5-2`)! |
| **2** | Both scopes contain verified rectangular `table_grid` metadata (and Phase 6 Table Diff module is enabled) | `TABLE_DIFF` | Delegates to Phase 6 `table_diff` engine; before M8 lands, falls through cleanly to Priority 3/4 + `TABLE_REQUIRES_MANUAL_REVIEW` |
| **3** | Both scopes contain `ARTICLE` / `CLAUSE` structural hierarchy | `STRUCTURED_DIFF` | Standard hierarchical alignment (`ARTICLE` → `LOCAL CLAUSE` → `ORPHAN` → `BLOCK`) |
| **4** | Otherwise (one or both sides prose-only / `NO_STRUCTURE_DETECTED` / `PARAGRAPH` blocks) | `TEXT_DIFF` | Block/paragraph alignment using M4 `paragraph_boundaries` + internal `segment_sentences` |

### 2.2 Stage 2 — Post-Alignment Actions & Status (Recorded After Execution)
After Stage 1 executes on a region, Stage 2 records deterministic post-alignment actions and explicit processing status:
- `stage2_actions: list[Literal["GLOBAL_ALIGNMENT", "PARAGRAPH_MOVE_DETECTION", "RECOVERY", "UNRESOLVED_FALLBACK"]]`
  - `"GLOBAL_ALIGNMENT"`: recorded if cross-article/global orphan assignment or weighted-LIS move attribution executed.
  - `"PARAGRAPH_MOVE_DETECTION"`: recorded if sub-node paragraph move detection ran on multi-paragraph paired nodes (see §3).
  - `"RECOVERY"`: recorded if Phase 5 Relationship Recovery executed (M7+).
  - `"UNRESOLVED_FALLBACK"`: recorded if any node remained unmatched (`ADDED`/`DELETED`) or ambiguous (`AMBIGUOUS_CLAUSE_ALIGNMENT`).
- `processing_status: Literal["COMPLETE", "PARTIAL", "FAILED"]`:
  - `"COMPLETE"`: both alignment and semantic stages finished within budget.
  - `"PARTIAL"`: alignment completed but semantic stage (or M7 recovery / M8 table budget) degraded cleanly (`INCOMPLETE_BUDGET` / `RECOVERY_BUDGET_EXCEEDED` / `TABLE_BUDGET_EXCEEDED`).
  - `"FAILED"`: alignment budget exceeded (HTTP 422 error envelope with explicit `error_code` and `limitations`).

### 2.3 Strict Schema Contract (`b3-v2`, Declared on `StructuredComparisonResponse`)
```python
class RoutingDecision(CompactModel):
    scope: str
    stage1_strategy: Literal["EXACT_MATCH", "TABLE_DIFF", "STRUCTURED_DIFF", "TEXT_DIFF"]
    stage2_actions: list[Literal["GLOBAL_ALIGNMENT", "PARAGRAPH_MOVE_DETECTION", "RECOVERY", "UNRESOLVED_FALLBACK"]] = Field(default_factory=list)
    reason: str
    old_node_ids: list[NodeID] = Field(default_factory=list)
    new_node_ids: list[NodeID] = Field(default_factory=list)


class RoutingMetadata(CompactModel):
    processing_status: Literal["COMPLETE", "PARTIAL", "FAILED"]
    decisions: list[RoutingDecision] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
```
Declared as `routing_metadata: RoutingMetadata | None = None` on `StructuredComparisonResponse` (`extra="forbid"` compliant; omitted in `b3-v1`).

---

## 3. Schema-Legal Paragraph Move Detection (`dev_moved_paragraph`, Resolves `M5-1`, `M5-4`)

- **Why prior draft failed (`M5-1`):** `alignment.py:277-278` forbids `category in ("MOVED", "MOVED_AND_MODIFIED")` on `PARAGRAPH` nodes, and mutating doc A's parser split based on doc B violates per-document independence (`M5-4`).
- **Clean Solution via `SHARED-DATA-MODEL.md §1` `NodeRelation`:**
  1. Both `old_document` and `new_document` are parsed **independently** (each node keeps its own `paragraph_boundaries` from M4!).
  2. For any paired `PARAGRAPH`, `PREAMBLE`, or clause-free `ARTICLE` node whose `word_changes` are non-empty AND both sides contain `>= 2` paragraphs (split by `paragraph_boundaries`, or physical non-empty line blocks when `own_text` has `>= 2` newline-separated paragraphs):
     - Hash normalized paragraph units on `old` and `new`.
     - Match identical / high-similarity (`lex >= 0.80`) paragraph units using quantized $L_2^2$ assignment + Fenwick `weighted_lis` over paragraph indices.
     - For every matched paragraph unit outside the stable LIS (reordered!):
       - Emit a `NodeRelation(relation_type="PARAGRAPH_MOVE", ...)` in `result.relations` with:
         - `members = [RelationMember(side="old", node_id=old_id, role="PARAGRAPH_UNIT", span=old_para_span), RelationMember(side="new", node_id=new_id, role="PARAGRAPH_UNIT", span=new_para_span)]`
         - `evidence = [EvidenceRef(side="old", node_id=old_id, span=old_para_span, kind="PARAGRAPH_MOVE_SOURCE", paired_with_index=1), EvidenceRef(side="new", node_id=new_id, span=new_para_span, kind="PARAGRAPH_MOVE_TARGET", paired_with_index=0)]`
         - Link `relation_id` in owning `AlignedPair.relation_ids`.
       - Keep the owning `AlignedPair` row's `category` strictly legal (`"MODIFIED"` for `PARAGRAPH` — NEVER illegal `"PARAGRAPH MOVED"`!), while `evidence.ts` and the benchmark evaluator read `PARAGRAPH_MOVE` `EvidenceRef` spans cleanly!
     - **Safety-net check (`C-2`):** If a moved paragraph also has internal edits (`MOVED_AND_MODIFIED` sub-paragraph), run `change_guard` on that paragraph's local diff and propagate any unexplained number/negation warning to `relation.warnings` and `relation.needs_review = True`!
  3. **Zero over-fragmentation guardrail:** When paragraphs are in the same relative order (`moved_paragraphs == empty`), emit zero `PARAGRAPH_MOVE` relations (identical to normal prose diff).

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_diff_router.py`:**
   - **Differential `EXACT_MATCH` vs full pipeline (`M5-2`):** Run BOTH `EXACT_MATCH` fast path and forced `STRUCTURED_DIFF` on: (a) identical doc with two duplicate clauses (asserts `AMBIGUOUS_CLAUSE_ALIGNMENT` and `needs_review=True` preserved!), (b) identical doc with unresolved cross-reference (`UNRESOLVED_CROSS_REFERENCE` preserved!), (c) identical doc with parser warnings (`DUPLICATE_CLAUSE_NUMBER` / `UNCERTAIN_HEADING` preserved!). Assert 100% identical rows, warnings, alternatives, and `needs_review`!
   - **Hash sensitivity (`M5-4`):** Changing ONLY `title`, `number_label`, or `section_context` does NOT trigger `EXACT_MATCH`.
   - **Per-document independence (`M5-4`):** Reordering lines in `new_text` produces bit-identical `old_document` nodes and `node_id`s.
   - **Precedence & determinism (`M5-3`):** Mixed contract (preamble + moved article + prose + table) yields exactly one `stage1_strategy` per scope and deterministic `stage2_actions` / `processing_status`.
   - **`dev_moved_paragraph` (`M5-1`):** Passes `StructuredComparisonResponse.model_validate()`, emits `PARAGRAPH_MOVE` `NodeRelation` with exact source spans, scores `MOVE typed 1/1` with zero over-marking!
   - **Safety invariant (`C-2`):** Moved paragraph with edited number/negation flags `needs_review=True`.
2. `dev_identical` takes `EXACT_MATCH` (`score_work == 0`); `dev_no_articles` takes `TEXT_DIFF` (`CONTENT 1/1`); full pytest + `14/14` Phase A compat + `27/27` harness + Claude Gate 6 `APPROVED`.
