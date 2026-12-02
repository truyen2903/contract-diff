# Technical Specification — Milestone 5 (Phase 3): Adaptive Diff Router

- **Phase:** AEDD Phase 3 (depends on Phase 1 `P1.b` Unified Document Representation)
- **Author:** Antigravity (Master Orchestrator)
- **Status:** READY FOR CLAUDE CODE DESIGN CHALLENGE → CODEX IMPLEMENTATION (after Phase 1 Gate)

---

## 1. Architecture & Routing Principle

Per Master Prompt §6 & §7 Phase 3:
> *"Bảo toàn nội dung và bằng chứng; chọn thuật toán đơn giản nhất đáp ứng yêu cầu; chỉ tăng độ phức tạp khi có dấu hiệu chưa đủ tin cậy. Không phân loại cứng toàn bộ tài liệu theo một loại. Phải xét đồng thời đặc điểm của cả hai phiên bản."*

The router operates **per aligned region / structural level** on the Unified Document Representation (`CompactDocument` + unified spans), NEVER forcing a single global mode over heterogeneous documents (e.g., an unstructured preamble + structured articles + a table appendix + prose paragraphs).

---

## 2. Joint Dual-Version Profiling & Routing Rules

Given `(old_tree, new_tree)` and `AlignmentBudget`:

| Condition (evaluated jointly on old & new region/nodes) | Selected Strategy | Output Contract / Notes |
|---|---|---|
| Identical normalized document/region hash (`sha256(normalized_text)` + identical structure) | `EXACT_MATCH` | Fast-path $O(N)$ identical alignment; emits `UNCHANGED` rows with `EXACT_ANCHOR` (`similarity=1.0`, `confidence=1.0`), zero TF-IDF scoring |
| Both sides have clear `ARTICLE`/`CLAUSE` hierarchy | `STRUCTURED_DIFF` | Hierarchical alignment (`ARTICLE` → `LOCAL CLAUSE` → `ORPHAN` → `BLOCK`) |
| One or both sides are prose-only (`NO_STRUCTURE_DETECTED` / `PARAGRAPH` blocks) with ordered paragraphs/sentences | `TEXT_DIFF` (Paragraph/Sentence Block Alignment) | Splits multi-paragraph unstructured or within-article prose into paragraph/sentence units using Phase 1 `sentence_spans`, aligns with exact anchors + order-preserving matching + move detection (solves `dev_moved_paragraph`!) |
| Verified rectangular `TABLE` nodes on both sides (Phase 6 enabled & verified) | `TABLE_DIFF` | Delegates to verified Table Diff engine (before Phase 6 passes Gate, routes conservatively to `STRUCTURED_DIFF` + `TABLE_REQUIRES_MANUAL_REVIEW`) |
| Reordered content across blocks/sections (`moved` non-empty or cross-parent displacement) | `GLOBAL_ALIGNMENT` | Full bipartite matching across levels with `weighted_lis` move attribution |
| Ambiguous / low-confidence / unmatched pairs with suspicious similarity or boundary warnings | `RECOVERY` | Invokes Phase 5 Relationship Recovery (before Phase 5, flags `AMBIGUOUS_CLAUSE_ALIGNMENT` cleanly) |
| Insufficient evidence (`score < tau_min` and no recovery proof) | `UNRESOLVED` | Explicit `DELETED`/`ADDED` or `UNRESOLVED` limitation; **never** forces a match |
| Resource limit reached (`AlignmentBudgetError`, `AlignmentResultTooLargeError`) | `PARTIAL` / `FAILED` | Explicit structured `error_code` + `limitations[]` (preserves B2 text results if B3 exceeds budget; fails cleanly with explicit reason if B2 exceeds budget) |

---

## 3. Unified Result Contract (Additive, Backward-Compatible)

Add optional additive diagnostics on `StructuredComparisonResponse` (defaulted for backward compatibility):
- `routing_summary: list[RoutingDecision]` where `RoutingDecision = {scope: str, strategy: Literal["EXACT_MATCH", "TEXT_DIFF", "STRUCTURED_DIFF", "TABLE_DIFF", "GLOBAL_ALIGNMENT", "RECOVERY", "UNRESOLVED"], reason: str, old_node_ids: list[str], new_node_ids: list[str]}`
- `limitations: list[str]` (explicit machine-readable limitation codes when partial, unresolved, or fallback strategies applied).

---

## 4. Paragraph-Level Move Handling (`dev_moved_paragraph`)

- In `contract_parser.py` / router: when an `ARTICLE` (or `PARAGRAPH` block) contains multiple body lines/paragraphs without numbered clauses and significant line/paragraph reordering is detected between old & new (same line/paragraph hashes appearing in different order, `exact_anchor` match on $\ge 1$ moved unit), decompose or align at paragraph granularity so moved paragraphs emit explicit `MOVED` / `MOVED_AND_MODIFIED` evidence rather than delete + insert word opcodes!
- **Guardrail:** Preserve 100% of existing single-node `ARTICLE` behavior when lines are NOT reordered (no over-fragmentation of ordinary edited articles!).

---

## 5. Complexity, Determinism & Acceptance Criteria

- **Complexity:** Routing profile is $O(N)$ linear in total nodes and text length; `EXACT_MATCH` fast-path reduces identical document runtime to $O(N)$.
- **Determinism:** Purely deterministic decision tree with explicit tie-breakers.
- **Acceptance Criteria:**
  1. `dev_identical`: takes `EXACT_MATCH` fast path (`score_work == 0`).
  2. `dev_no_articles`: takes `TEXT_DIFF` strategy cleanly (`CONTENT typed 1/1`).
  3. `dev_moved_paragraph`: `MOVE typed 0/1 → 1/1` with exact source offsets and zero over-marking.
  4. Mixed document (preamble + articles + prose + table) records per-region routing decisions cleanly.
  5. Budget overflow produces explicit `limitations` and deterministic `PARTIAL`/`FAILED` status.
  6. 100% backward compatible with all existing API/schema/frontend tests.
