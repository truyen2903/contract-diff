# Technical Specification — Milestone 5 (`P3-ROUTER`, Revision 3): Two-Stage Adaptive Router with Honest Route Taxonomy

- **Phase:** AEDD Phase 3 (depends on `M4`)
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 3; `b3-v2` optional additive `routing_metadata` per `SDM-4`)
- **Already Verified Sound by Claude:** Schema-legal `PARAGRAPH_MOVE` via `NodeRelation` (`M5-1` rev 1), non-circular 2-stage separation, per-document parse independence.
- **Revision 3 Fixes:** Resolves Claude Package #02 findings **`M5-1` (CRITICAL)**, **`M5-2` (MEDIUM)**, **`X-2`** (status honesty), and User Directive §8 (*Router Equivalence Taxonomy*)
- **Author:** Antigravity (Master Orchestrator) — Revision 3
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)

---

## 1. Explicit 5-Class Router Equivalence Taxonomy (Resolves `M5-1` CRITICAL & User §8)

Never claim a shortcut is "identical to full scoring" without mathematical proof! Every `RoutingDecision` declares an explicit `route_class`:

| `route_class` | Mathematical Guarantee vs Full Pipeline | Concrete Example in ContractDiff |
|---|---|---|
| **`EXACT_FAST_PATH`** | **Provably bit-identical** on ALL fields including `alternative_candidates` and `second_best_gap`. | Identical document/region with `len(nodes) <= 1` (zero siblings exist, so `alternatives == []` and `second_best_gap == 1.0` are mathematically provable!). |
| **`CERTIFIED_SHORTCUT`** | **Provably identical** on pairings (`k ↔ k`), `category`, `change_types`, `warnings`, `needs_review`, `entity_deltas`, `review_priority`, and safety checks; **explicitly omits** non-identical sibling scoring (`score_work = 0`, `alternative_candidates = []`, `second_best_gap = 0.0` if duplicate key exists else `1.0`). | Identical multi-node document/region (`EXACT_MATCH` with `len(nodes) >= 2` where every index $k$ matches full-metadata SHA-256 `(node_type, kappa, raw_label, title, section_context, own_text)`). Runs exact duplicate-key check (`Counter(key)[k] > 1` -> `AMBIGUOUS_CLAUSE_ALIGNMENT`, `needs_review=True`), cross-ref unresolved check, B3 ambiguity check, and preserves all parser/page warnings! |
| **`FULL_STRUCTURED`** | Full exact hierarchical alignment (`STRUCTURED_DIFF` / `TABLE_DIFF` / `TEXT_DIFF`) with full scoring and `alternatives`. | Standard non-identical contracts. |
| **`HEURISTIC_ROUTE`** | Evidence-based structural heuristic (never claimed identical to flat 1:1 alignment). | `PARAGRAPH_MOVE_DETECTION` (M5), `RECOVERY` (M7). |
| **`BUDGET_LIMITED`** | Explicitly degraded due to resource caps; surfaces `processing_status = "PARTIAL"` and explicit `limitations[]` (Invariant S3). | `INCOMPLETE_BUDGET`, `RECOVERY_BUDGET_EXCEEDED`, `TABLE_BUDGET_EXCEEDED`, `DIFF_SEGMENT_APPROXIMATED`. |

---

## 2. Two-Stage Routing Model & Strict Schema (`b3-v2`)

1. **Stage 1 (Pre-Alignment Pure Input Precedence):**
   1. `EXACT_MATCH` (`route_class = "EXACT_FAST_PATH"` if `len(nodes) <= 1`, else `"CERTIFIED_SHORTCUT"`): full-metadata SHA-256 equality per index $k$.
   2. `TABLE_DIFF`: both scopes carry validated `table_grids` (M8 enabled; before M8, routes cleanly to Priority 3/4 + `TABLE_REQUIRES_MANUAL_REVIEW`).
   3. `STRUCTURED_DIFF`: both scopes contain `ARTICLE`/`CLAUSE` hierarchy.
   4. `TEXT_DIFF`: prose-only / `PARAGRAPH` blocks.
2. **Stage 2 (Post-Alignment Actions & Honest Status, Resolves `X-2`):**
   - `stage2_actions`: subset of `["GLOBAL_ALIGNMENT", "PARAGRAPH_MOVE_DETECTION", "RECOVERY", "UNRESOLVED_FALLBACK"]`.
   - `processing_status: Literal["COMPLETE", "PARTIAL"]` (hard budget failures return HTTP 422 JSON error envelopes, never `"FAILED"` inside a 200 payload!).
3. **Wrap-Invariant Paragraph Move Detection (Resolves `M5-2` MEDIUM):**
   - Split multi-paragraph paired `PARAGRAPH`/`PREAMBLE`/clause-free `ARTICLE` nodes **STRICTLY using M4's `line_index`-gap / vertical-gap `paragraph_boundaries`** — NEVER splitting on raw physical `"\n"` line wraps!
   - If a node has zero recorded `paragraph_boundaries` (`len == 0`), it is a single logical paragraph (even if wrapped across 10 physical PDF lines!), so re-wrapping produces **0** spurious `PARAGRAPH_MOVE` relations!
   - When `>= 2` genuine paragraphs exist on both sides and `weighted_lis` detects reordered paragraphs (`lex >= 0.80`), emit valid `NodeRelation(relation_type="PARAGRAPH_MOVE")` conforming to all 8 `SDM-1` invariants, running H3a7 `change_guard` on any modified moved paragraph (`S1`/`S7`).

---

## 3. Verification & Acceptance Criteria
1. **`tests/test_diff_router.py`:**
   - Differential test of `CERTIFIED_SHORTCUT` (`EXACT_MATCH`) vs full `STRUCTURED_DIFF` on: (a) identical doc with two similar-but-distinct clauses (explicitly verifying `CERTIFIED_SHORTCUT` sets `score_work=0, alternatives=[]` while matching pairings, categories, warnings, `needs_review`, and `review_priority` 100%!), (b) identical doc with exact duplicates (`AMBIGUOUS_CLAUSE_ALIGNMENT`, `second_best_gap=0.0`, `needs_review=True`), (c) identical doc with unresolved cross-ref & parser warnings (`M5-1`).
   - Re-wrap invariance test: same single paragraph wrapped differently across physical lines produces **0** `PARAGRAPH_MOVE` relations (`M5-2`).
   - `dev_moved_paragraph`: `MOVE typed 1/1`, passes all 8 `SDM-1` relation invariants.
   - `dev_identical` (`score_work == 0`), `dev_no_articles` (`TEXT_DIFF`), frozen M2 `b3-v2` non-regression (`SDM-4`), `tests/test_safety_invariants.py` (`X-1`).
2. Full pytest + `14/14` compat + `27/27` harness + Gate 6 `APPROVED`.
