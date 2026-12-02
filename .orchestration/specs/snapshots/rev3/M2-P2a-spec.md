# Technical Specification — Milestone 2 (`P2.a`, Revision 3): Multi-Dimensional Change Evidence & Shared `b3-v2` Base

- **Phase:** AEDD Phase 2 (`P2.a`; depends on `H3a7` + `SEC-F15.2-A`)
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 3)
- **Resolves:** `P2-LABEL`, `F-07.1`–`F-07.5`, plus Claude Package #02 findings **`M2-1`, `M2-2`, `M2-3`, `SDM-1`, `SDM-2`, `SDM-3`, `SDM-4`**
- **Author:** Antigravity (Master Orchestrator) — Revision 3
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)

---

## 1. Unified Canonical Label Equivalence $\kappa(\ell)$ (Resolves `M2-1`, `M2-2`)

1. **Number token extraction $\nu(\ell)$ & canonical key $\kappa(\ell)$:**
   - NFC normalize, strip whitespace & trailing `.`, `)`, `:`, strip optional Vietnamese structural prefix `^(?:Điều|Khoản|Mục|Phần|Chương|Phụ\s+lục)\s+` (case-insensitive).
   - $\kappa(\ell) = \text{NFC}(\nu(\ell)).\text{casefold}()$ (or `None` if empty).
   - Single definition of **`renumbered`**: `kappa_old is not None and kappa_new is not None and kappa_old != kappa_new` (used identically for `category`, `change_types`, `label_change`, and `renumbered_targets`!).
   - Single definition of **`label_format_only`**: `kappa_old == kappa_new and old.number_label != new.number_label` (e.g., `Điều 2 → ĐIỀU 2`, `Khoản 1 → 1.`).
2. **Exact `label_change` rule (reconciled 100% with `SHARED-DATA-MODEL.md §1.1 & §1.3`, resolves `M2-1`):**
   - When `kappa_old == kappa_new` (including `label_format_only`!): `AlignedPair.label_change` is **strictly `None`**! (`LabelChange.kind` is `Literal["RENUMBERED", "ADDED", "DELETED"]` — `"FORMAT_ONLY"` removed from both documents!).
   - When `kappa_old != kappa_new` on a paired row: `label_change` is mandatory non-null (`kind="RENUMBERED"` when both non-null; `kind="ADDED"` or `"DELETED"` when one-sided, e.g., cross-type M7 pair!).
   - Unpaired rows (`ADDED`/`DELETED`): `AlignedPair.label_change` is strictly `None`.
   - `CompactNode.number_span` computed once inside `[0, body_offset)` by `extract_number_span`; returns `None` if unlocatable (never guesses).
3. **Complete `category ↔ change_types` Consistency Matrix (`M2-2`):**
   - Strictly implements the full exhaustive truth table in `SHARED-DATA-MODEL.md §1.3`, enforced in `validate_pair` (`b3-v2`)!
   - Specifically resolves both `M2-2` counterexamples:
     - One-sided `None` $\kappa$ (e.g. cross-type pair with identical body): `renumbered` is `False` (NOT both non-null!) -> `category` is NOT `RENUMBERED`; `label_change(kind="ADDED"|"DELETED")` records the added/removed label without contradicting `change_types`!
     - `100.000 đồng → 100.000 VND`: `category = "MODIFIED"`, `change_types = ["FORMAT_CHANGED"]` — explicitly permitted by the truth table!

---

## 2. Polarity-Safe `FORMAT_CHANGED` & Incomplete-Semantics Rule (Resolves `M2-3`)

1. **Polarity-safe residue check (`M2-3`):**
   - A paired `MODIFIED` row qualifies as `body_format_only` (`change_types = ["FORMAT_CHANGED"]`) **iff**:
     1. `semantic_stage.status == "COMPLETE"` (NEVER emit `FORMAT_CHANGED` for body edits when semantics are `INCOMPLETE_BUDGET` — emit `"CONTENT_MODIFIED"`!), AND
     2. `deltas` is non-empty and every delta has `not is_value_changed`, AND
     3. `change_guard` emitted **zero** warnings (`UNEXPLAINED_NUMBER_CHANGE` / `UNEXPLAINED_NEGATION_CHANGE` absent!), AND
     4. Every `word_changes` opcode on both sides has zero non-formatting residue outside formatting-only entity spans **WITHOUT stripping parentheses `( )` or sign/polarity markers `+ - − – ±` adjacent to digits** (only stripping benign sentence/clause punctuation `. , ; : ! ? “ ” ‘ ’ " '`).
   - Counterexample check (`M2-3`): `Số dư (5 triệu đồng)` → `Số dư 5 triệu VND`: parentheses around `5 triệu đồng` are NOT stripped AND H3a7 `change_guard` flags `UNEXPLAINED_NUMBER_CHANGE` → NEVER misclassified as `FORMAT_CHANGED`!
   - Control check: `Giá là 100.000 đồng.` → `Giá là 100.000 VND.`: trailing `.` IS stripped, zero guard warnings → `FORMAT_CHANGED`, `LOW`!

---

## 3. Version-Gated `b3-v2`, Wire-Exact Serializer & Shared Base Models (Resolves `SDM-1`, `SDM-2`, `SDM-4`)

1. Implement all base models & validators from `SHARED-DATA-MODEL.md §1.1–1.2` (`ChangeType` incl. `SPLIT`/`MERGED`, `LabelChange`, `EvidenceRef`, `RelationMember`, `NodeRelation`, `AlignedPair.relation_ids`, `StructuredComparisonResponse.relations`) under `b3_schema_version == "b3-v2"`.
2. Preserve 100% validation of frozen `b3-v1` JSON payloads AND freeze an M2-era `b3-v2` fixture for M4–M9 non-regression (`SDM-4`).
3. Implement `serialize_structured_response()` (omitting null/empty additive `b3-v2` optional keys while preserving all required `b3-v1` nullable keys) and wire BOTH `check_compact_size()` AND `/api/v1/comparisons/structured/{text,pdf}` to emit that **exact byte sequence** (`SDM-2`!).
4. Cross-reference fixes unchanged from Rev 2 (already sound per Claude): `F-07.1` (`[a-zđ]`), `F-07.2` + `M2-7` (NFC + whitespace-collapsed unresolved key), `F-07.3` (all `"RENUMBERED" in change_types`), `F-07.4` (no self-mapping), `F-07.5` (no `"KHOẢN KHOẢN"`), dotted `khoản \d+(?:\.\d+)?`.
5. Unified `frontend/src/evidence.ts` with `'anchor'` zero-length segments used identically by `DiffPane.tsx` and `report.ts` (`escapeHtml` + CSP intact); `api.ts` accepts `b3-v1` and `b3-v2`.

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_change_evidence.py`:**
   - Every cell of the `SHARED-DATA-MODEL.md §1.3` `category ↔ change_types ↔ label_change` matrix, including `Điều 2 → ĐIỀU 2`, `Khoản 1 → 1.`, `100.000 đồng → 100.000 VND`, one-sided `None` $\kappa$ (`M2-1`, `M2-2`).
   - `Số dư (5 triệu đồng) → Số dư 5 triệu VND` is NOT `FORMAT_CHANGED` and flags `needs_review=True`; `INCOMPLETE_BUDGET` body edit emits `"CONTENT_MODIFIED"` (`M2-3`).
   - HTTP wire body test confirming `"old_anchor":null` is absent on `replace` opcodes and HTTP bytes == `check_compact_size` bytes (`SDM-2`).
   - Negative `NodeRelation` validator tests for all 8 `SDM-1` invariants (bad role cardinality, overlapping SPLIT+MERGE, evidence outside members, one-way `paired_with_index`, missing bidirectional `relation_ids`).
   - Frozen `b3-v1` fixture validates cleanly; freeze an M2 `b3-v2` fixture for downstream milestones (`SDM-4`).
   - Cross-reference fixes (`điểm đ`, dotted `khoản 2.1`, unresolved NFC+ws, renumber+edit) + `tests/test_safety_invariants.py` (`X-1`).
2. Frontend Vitest (`evidence.test.ts`, `report.test.ts`) + `4/4 LABEL` dev cases `1/1` + `14/14` Phase A compat + full pytest + Gate 6 `APPROVED`.
