# Technical Specification — Milestone 5 (`P3-ROUTER`, Revision 4): Two-Stage Adaptive Router with Certified Shortcut Preconditions

- **Revision ID:** `rev4`
- **Previous Revision:** `.orchestration/specs/snapshots/rev3/M5-Phase3-router-spec.md` (`410607be2a66`) + `.orchestration/specs/snapshots/rev2/M5-Phase3-router-spec.md` (`b85b81f558db`)
- **Depends On:** `M4` (`P1`)
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 4: defines `RouteClass`, `RoutingDecision`, `RoutingMetadata` in §1.1, and Invariant S8 in §3)
- **Author:** Antigravity (Master Orchestrator) — 100% Self-Contained Revision 4
- **Approval Status:** `RESOLVED_PENDING_REVIEW` (delta re-review by Claude Code)
- **Change Log (Rev 3 → Rev 4):**
  - Resolves **`M5-1` (LOW/Blocking Equivalence Claim)**: Tightened `CERTIFIED_SHORTCUT` precondition so it executes **ONLY when every node in the region is a certified `EXACT_ANCHOR`** (`len(content_key(body).lower()) >= 20` and strictly unique per `node_type` under case-insensitive `content_key`) OR an exact case-insensitive duplicate-body group handled identically with `AMBIGUOUS_CLAUSE_ALIGNMENT` (`second_best_gap = 0.0`, `needs_review = True`)! Short keys (`< 20` chars, e.g., `"Bản gốc"`, `"BẢN GỐC"`, `"Bản Gốc"`) or non-anchor nodes fall through to `FULL_STRUCTURED` so `warnings`/`needs_review`/`review_priority` are **provably 100% identical**!
  - Resolves **`R3-X1`**: `RoutingMetadata`, `RoutingDecision`, and `RouteClass` are explicitly defined in `SHARED-DATA-MODEL.md` Rev 4 §1.1.
- **Preserved Already-CLOSED Items:** `M5-2` (wrap-invariant `PARAGRAPH_MOVE` using ONLY M4 `line_index`-gap `paragraph_boundaries`), per-document parse independence, non-circular 2-stage separation, `processing_status: Literal["COMPLETE", "PARTIAL"]`.

---

## 1. Explicit 5-Class Router Equivalence Taxonomy (`M5-1` FIXED)

Every `RoutingDecision` declares an explicit `route_class` (`SHARED-DATA-MODEL.md` Rev 4 §1.1):

| `route_class` | Exact Precondition & Mathematical Guarantee vs Full Pipeline | Concrete Example |
|---|---|---|
| **`EXACT_FAST_PATH`** | Identical full-metadata SHA-256 `(node_type, kappa, raw_label, title, section_context, own_text)` AND `len(nodes) <= 1`. **Provably bit-identical** on ALL fields including `alternative_candidates == []` and `second_best_gap == 1.0`. | Single-node identical document/region. |
| **`CERTIFIED_SHORTCUT`** | Identical full-metadata SHA-256 per index $k$ (`len(nodes) >= 2`) **AND** for every `node_type` group in the region, every node satisfies **EITHER**: (a) `len(content_key(body).lower()) >= 20` and its lower-cased `content_key(body).lower()` is strictly unique within that `node_type` (a true `EXACT_ANCHOR`!), **OR** (b) `Counter(content_key(body).lower())[k] > 1` (explicitly receives `AMBIGUOUS_CLAUSE_ALIGNMENT`, `second_best_gap = 0.0`, `needs_review = True`). Any region containing a non-duplicate short body (`len < 20`, e.g., `"1. Bản gốc / 2. BẢN GỐC / 3. Bản Gốc"` where case-insensitive keys collide or short keys are not anchors!) **falls through to `FULL_STRUCTURED`**! Under this precondition, **pairings (`k ↔ k`), `category`, `change_types`, `warnings`, `needs_review`, `entity_deltas`, and `review_priority` are provably identical** to full scoring, while **explicitly omitting** non-identical sibling `alternative_candidates` (`score_work = 0`, `alternative_candidates = []`). | `dev_identical` and identical multi-clause contracts whose clauses are unique `>= 20`-char anchors or exact case-insensitive duplicates. |
| **`FULL_STRUCTURED`** | Full exact hierarchical alignment (`STRUCTURED_DIFF` / `TABLE_DIFF` / `TEXT_DIFF`) with full scoring and `alternatives`. | Standard non-identical contracts, OR identical docs with short (`< 20` char) non-anchor clauses. |
| **`HEURISTIC_ROUTE`** | Evidence-based structural heuristic (governed by Invariant S8; never claimed identical to flat 1:1 alignment). | `PARAGRAPH_MOVE_DETECTION` (M5), `RECOVERY` (M7). |
| **`BUDGET_LIMITED`** | Explicitly degraded due to resource caps; sets `processing_status = "PARTIAL"` and `limitations[]` (Invariant S3). | `INCOMPLETE_BUDGET`, `RECOVERY_BUDGET_EXCEEDED`, `TABLE_BUDGET_EXCEEDED`, `DIFF_SEGMENT_APPROXIMATED`. |

---

## 2. Two-Stage Routing Model & Per-Document Parse Independence

1. **Per-document parse independence:** `parse_contract_pages()` builds `old_document` and `new_document` strictly independently — modifying or reordering lines in `new_document` NEVER alters `old_document.nodes`, `node_id`s, or parse decomposition.
2. **Stage 1 (Pre-Alignment Pure Input Precedence — Strictly Ordered):**
   1. `EXACT_MATCH` (`route_class = "EXACT_FAST_PATH"` if `len(nodes) <= 1`, else `"CERTIFIED_SHORTCUT"` iff §1 anchor/duplicate precondition holds; otherwise falls through to Priority 2/3/4!). Still runs cross-ref unresolved check, B3 entity ambiguity check, and preserves ALL parser/page warnings!
   2. `TABLE_DIFF`: both scopes carry validated `table_grids` (M8 enabled; before M8, falls through cleanly to Priority 3/4 + `TABLE_REQUIRES_MANUAL_REVIEW`).
   3. `STRUCTURED_DIFF`: both scopes contain `ARTICLE` / `CLAUSE` structural hierarchy.
   4. `TEXT_DIFF`: prose-only / `PARAGRAPH` blocks.
3. **Stage 2 (Post-Alignment Actions & Status):**
   - `stage2_actions`: subset of `["GLOBAL_ALIGNMENT", "PARAGRAPH_MOVE_DETECTION", "RECOVERY", "UNRESOLVED_FALLBACK"]`.
   - `processing_status: Literal["COMPLETE", "PARTIAL"]` (HTTP 200 only; hard failures return HTTP 422 JSON error envelopes).

---

## 3. Wrap-Invariant Schema-Legal `PARAGRAPH_MOVE` (`M5-2` — CLOSED in Rev 3, Preserved)

1. For any paired `PARAGRAPH`, `PREAMBLE`, or clause-free `ARTICLE` node with non-empty `word_changes` where **both** sides have `len(node.paragraph_boundaries) >= 1` (`>= 2` genuine logical paragraphs):
   - Segment strictly using M4's recorded `line_index`-gap / PDF-vertical-gap `paragraph_boundaries` — **NEVER** splitting on raw physical `"\n"` line wraps! (A single paragraph wrapped across 10 PDF lines has `paragraph_boundaries == []` and emits **0** `PARAGRAPH_MOVE` relations!)
   - Hash normalized paragraph units; match identical / high-similarity (`lex >= 0.80`) units via quantized $L_2^2$ assignment + Fenwick `weighted_lis`.
   - For every matched paragraph outside the stable LIS (reordered!):
     - Emit `NodeRelation(relation_type="PARAGRAPH_MOVE")` conforming to ALL 8 `SDM-1` invariants (`PARAGRAPH_UNIT` spans, symmetric `PARAGRAPH_MOVE_SOURCE ↔ PARAGRAPH_MOVE_TARGET` `EvidenceRef`s, bidirectional `relation_ids`).
     - Keep the owning `AlignedPair` row strictly schema-legal (`category = "MODIFIED"` on `PARAGRAPH` — NEVER illegal `"PARAGRAPH MOVED"`!).
     - Run H3a8 `symmetric_unexplained_changes` on any modified moved paragraph and preserve Invariant S8 (never lowering owning row `review_priority`!).
2. Zero over-fragmentation: if no paragraphs changed relative order, emit `0` `PARAGRAPH_MOVE` relations.

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_diff_router.py`:**
   - **Claude's `M5-1` Counterexample Test:** Identical docs `Điều 1. Hồ sơ / 1. Bản gốc / 2. BẢN GỐC / 3. Bản Gốc` (short case-variant keys `< 20` chars) MUST preserve `AMBIGUOUS_CLAUSE_ALIGNMENT`, `second_best_gap == 0.0`, and `needs_review == True` identically to `FULL_STRUCTURED`!
   - Differential test of `CERTIFIED_SHORTCUT` vs forced `FULL_STRUCTURED` on: (a) identical doc with `>= 20`-char unique similar clauses (`score_work == 0, alternatives == []` while pairings, categories, warnings, `needs_review`, and `review_priority` match 100%!), (b) identical doc with `>= 20`-char exact duplicates (`AMBIGUOUS_CLAUSE_ALIGNMENT`, `needs_review = True`), (c) identical doc with unresolved cross-ref & parser warnings.
   - Hash sensitivity: changing ONLY `title`, `number_label`, or `section_context` does NOT trigger `EXACT_MATCH`.
   - Per-document independence: editing/reordering `new_text` produces bit-identical `old_document`.
   - Re-wrap invariance (`M5-2`): same single paragraph wrapped differently across physical lines emits **0** `PARAGRAPH_MOVE` relations.
   - `dev_moved_paragraph`: `MOVE typed 1/1`, passes all 8 `SDM-1` invariants; moved paragraph with number/negation change sets `needs_review = True` and preserves S8.
   - `dev_identical` (`score_work == 0`), `dev_no_articles` (`TEXT_DIFF`), frozen M2 `b3-v2` fixture (`SDM-4`), `tests/test_safety_invariants.py` (`S1`–`S8`).
2. Full pytest + `14/14` Phase A compat + `27/27` harness + Gate 6 `APPROVED`.
