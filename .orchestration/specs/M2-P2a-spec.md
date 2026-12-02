# Technical Specification — Milestone 2 (`P2.a`, Revision 4): Multi-Dimensional Change Evidence & Shared `b3-v2` Base

- **Revision ID:** `rev4`
- **Previous Revision:** `.orchestration/specs/snapshots/rev3/M2-P2a-spec.md` (`101735a7c8b1`) + `.orchestration/specs/snapshots/rev2/M2-P2a-spec.md` (`ea3438fd26d0`)
- **Depends On:** `H3a8` (Codex Gate 6 APPROVED) + `SEC-F15.2-A` (Gate 6 APPROVED)
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 4)
- **Author:** Antigravity (Master Orchestrator) — Self-Contained Revision 4
- **Approval Status:** `RESOLVED_PENDING_REVIEW` (delta re-review by Claude Code)
- **Change Log (Rev 3 → Rev 4):**
  - Resolves **`M2-2` (HIGH)** & **`SDM-3` (CRITICAL)**: Synchronized verbatim with `SHARED-DATA-MODEL.md` Rev 4 §1.3 truth table (`UNCHANGED` + `LABEL_CHANGED` + `LabelChange(ADDED|DELETED)` for one-sided `None` $\kappa$; `ADDED`/`DELETED` legally carrying `SPLIT`/`MERGED`/`RESTRUCTURED`).
  - Restored full self-contained cross-reference (`F-07.1..5`) and frontend `evidence.ts` specifications (no dangling Rev 2 references!).
- **Preserved Already-CLOSED Items from Rev 3:** `M2-1` (single $\kappa$ contract, `FORMAT_ONLY` removed), `M2-3` (polarity-safe `FORMAT_CHANGED` blocked by `change_guard` / `INCOMPLETE_BUDGET`), `SDM-1` (8 relation invariants), `SDM-2` (wire-exact FastAPI serializer), `SDM-4` (frozen M2 `b3-v2` fixture).

---

## 1. Unified Canonical Label Equivalence $\kappa(\ell)$ & Truth Table (`M2-1`, `M2-2`, `SDM-3`)

1. **Number Token Extraction $\nu(\ell)$ & Canonical Key $\kappa(\ell)$ (`app/engines/similarity.py`):**
   - `canonical_label_key(label: str | None) -> str | None`:
     1. Return `None` if `label is None` or blank after strip.
     2. NFC normalize, collapse internal whitespace, strip leading/trailing whitespace and trailing punctuation `[.):–—-]+`.
     3. Strip optional leading Vietnamese structural prefix `^(?:Điều|Khoản|Mục|Phần|Chương|Phụ\s+lục)\s+` (case-insensitive).
     4. Return `unicodedata.normalize("NFC", token).casefold()` (or `None` if empty).
   - `extract_number_span(own_text: str, number_label: str | None, body_offset: int) -> Span | None`:
     - Searches strictly inside `own_text[0:body_offset]` for the exact number token $\nu(\text{number\_label})$ (handling NBSP/BOM cleanly without shifting offsets). Returns `Span(start, end)` with `0 <= start < end <= body_offset`, or `None` if unlocatable (never guesses!).
2. **Canonical Label Predicates:**
   - `renumbered = (kappa_old is not None and kappa_new is not None and kappa_old != kappa_new)`
   - `label_one_sided = (kappa_old is None) != (kappa_new is None)` *(reachable via M7 `CROSS_TYPE_MATCH`)*
   - `label_format_only = (kappa_old == kappa_new) and (old.number_label != new.number_label)` *(e.g. `Điều 2 → ĐIỀU 2`, `Khoản 1 → 1.`)*
   - `AlignedPair.label_change` is **strictly `None`** whenever `kappa_old == kappa_new` (including `label_format_only`!) and on all unpaired rows (`ADDED`/`DELETED`).
   - `AlignedPair.label_change` is **mandatory non-null** on paired rows iff `kappa_old != kappa_new`: `kind="RENUMBERED"` when both non-null, `kind="ADDED"` when `kappa_old is None`, `kind="DELETED"` when `kappa_new is None`.
3. **Exhaustive Validator Enforcement (`app/schemas/alignment.py` `validate_pair` under `b3-v2`):**
   - Enforces every cell of the 7-category truth table in `SHARED-DATA-MODEL.md` Rev 4 §1.3:
     - `ADDED` / `DELETED` legally carry `"SPLIT"`, `"MERGED"`, or `"RESTRUCTURED"` iff linked to a matching `NodeRelation` in `row.relation_ids`.
     - `UNCHANGED` with `label_one_sided` carries `"LABEL_CHANGED"` + `LabelChange(kind="ADDED"|"DELETED")`, resolving the `M2-2` cross-type identical-body counterexample with zero category contradiction!
     - `100.000 đồng → 100.000 VND`: `category = "MODIFIED"`, `change_types = ["FORMAT_CHANGED"]`.
     - `Điều 2 → ĐIỀU 2` (same body): `category = "UNCHANGED"`, `change_types = ["FORMAT_CHANGED"]`, `label_change = None`.

---

## 2. Polarity-Safe `FORMAT_CHANGED` & Zero-Length Anchor Opcodes (`M2-3`, `M2-4`)

1. **Polarity-Safe Body `FORMAT_CHANGED` (`M2-3` — CLOSED in Rev 3):**
   A paired `MODIFIED` / `MOVED_AND_MODIFIED` row emits `"FORMAT_CHANGED"` (instead of `"CONTENT_MODIFIED"`) for its body **iff ALL FOUR hold:**
   1. `semantic_stage.status == "COMPLETE"`, AND
   2. `entity_deltas` is non-empty and EVERY delta has `not is_value_changed`, AND
   3. `change_guard` emitted **zero** warnings (`UNEXPLAINED_NUMBER_CHANGE` / `UNEXPLAINED_NEGATION_CHANGE` absent!), AND
   4. Every `word_changes` opcode on both sides has zero non-formatting residue outside formatting-only entity spans **WITHOUT stripping `(` `)` or sign/polarity chars `+ - − – ±` adjacent to digits** (only benign sentence punctuation `. , ; : ! ? “ ” ‘ ’ " '` stripped).
2. **Zero-Length Opposite-Side Anchors on `WordChange` (`app/engines/text_diff.py` & `compact_alignment.py`):**
   - For every `"insert"` opcode (`old_span is None, new_span is not None`), compute exact char insertion offset `old_anchor` in `old.own_text` (`old.body_offset <= old_anchor <= len(old.own_text)`).
   - For every `"delete"` opcode (`old_span is not None, new_span is None`), compute exact char deletion offset `new_anchor` in `new.own_text` (`new.body_offset <= new_anchor <= len(new.own_text)`).
   - For `"replace"` opcodes: BOTH `old_anchor` and `new_anchor` are `None` (and omitted on wire!).

---

## 3. Version-Gated `b3-v2`, Wire-Exact Serializer & Shared Base Models (`SDM-1`, `SDM-2`, `SDM-4`)

1. Implement all canonical base models & all 8 `SDM-1` relation validators from `SHARED-DATA-MODEL.md` Rev 4 §1.1–1.2 under `b3_schema_version == "b3-v2"` while preserving 100% `b3-v1` validation.
2. Implement `serialize_structured_response()` (validating `dict` inputs into `StructuredComparisonResponse` first per `N-SDM-1`, omitting null/empty/False additive `b3-v2` optional keys while preserving all `b3-v1` required keys) and wire BOTH `check_compact_size()` (`app/core/jobs.py`) AND FastAPI routes (`app/api/routes/structured.py` returning `Response(content=encoded, media_type="application/json")`).
3. Freeze an M2-era `b3-v2` JSON fixture under `tests/fixtures/` for M4–M9 non-regression (`SDM-4`).

---

## 4. Cross-Reference Fixes (`F-07.1`–`F-07.5` — Full Self-Contained Specification)

1. **`F-07.1` (`app/engines/entity_extractor.py`):**
   - Point reference regex accepts Vietnamese `đ`/`Đ` (`[a-zđ]`, case-insensitive) so `"điểm đ khoản 2 Điều 4"` extracts cleanly.
   - Dotted clause reference regex accepts `khoản\s+(\d+(?:\.\d+)?)` so `"khoản 2.1 Điều 3"` does NOT truncate at `"2"`.
2. **`F-07.2` (`app/engines/entity_delta.py`):**
   - Normalize unresolved cross-reference pairing key with `unicodedata.normalize("NFC", raw).casefold()` + collapsed whitespace (`" ".join(...split())`), so identical unresolved references differing only in line wrap or case pair as unchanged instead of bogus `ADDED`+`DELETED`.
3. **`F-07.3` (`app/engines/compact_alignment.py`):**
   - Build `renumbered_targets` from ALL paired rows with `"RENUMBERED" in row["change_types"]` (including `MODIFIED`, `MOVED`, and `MOVED_AND_MODIFIED` rows — not only `category == "RENUMBERED"`!).
4. **`F-07.4` (`app/engines/compact_alignment.py`):**
   - Never add self-mappings (`old_target == new_target`) into `renumbered_targets` (e.g., when a clause moves to a differently numbered parent or format-only label `Điều 2 → ĐIỀU 2` leaves $\kappa$ equal).
5. **`F-07.5` (`app/engines/compact_alignment.py`):**
   - Construct normalized clause target keys using canonical $\kappa$ (`f"KHOẢN {kappa_clause} ĐIỀU {kappa_article}".upper()`), eliminating `"KHOẢN KHOẢN 1 ĐIỀU 2"` double-prefix corruption!

---

## 5. Single-Source Frontend Evidence Projection (`frontend/src/evidence.ts`, `DiffPane.tsx`, `report.ts`, `api.ts`)

1. `frontend/src/api.ts`: Accept both `"b3-v1"` and `"b3-v2"`, defaulting missing `b3-v2` keys safely (`change_types: []`, `relation_ids: []`, `relations: []`, `table_diffs: []`, `routing_metadata: null`).
2. `frontend/src/evidence.ts`: Pure function `buildEvidenceSegments(node, side, row, relations)` producing sorted, non-overlapping segments of kinds `'equal' | 'insert' | 'delete' | 'replace' | 'anchor' | 'label' | 'move' | 'split_merge' | 'format' | 'entity'`:
   - Zero-length `'anchor'` segments render an explicit visible inline marker at exact code-point offsets (including offset `0` and `len(own_text)`, converting UTF-32 code-point indices to UTF-16 JS indices safely for astral emoji!).
   - Label highlights slice `number_span` / `label_change` cleanly.
   - Used identically by BOTH `DiffPane.tsx` AND `report.ts` (preserving 100% `escapeHtml` + CSP `default-src 'none'; style-src 'unsafe-inline'`!).

---

## 6. Verification & Acceptance Criteria

1. **`tests/test_change_evidence.py`:**
   - Exhaustive test of ALL 7 rows of `SHARED-DATA-MODEL.md` Rev 4 §1.3 (including `Điều 2 → ĐIỀU 2`, `Khoản 1 → 1.`, `100.000 đồng → 100.000 VND`, `UNCHANGED` + one-sided `None` $\kappa$ `LABEL_CHANGED`, and `ADDED`/`DELETED` + `SPLIT`/`MERGED`/`RESTRUCTURED`).
   - Polarity-safe `FORMAT_CHANGED`: `Số dư (5 triệu đồng) → Số dư 5 triệu VND` is NOT `FORMAT_CHANGED` and flags `needs_review=True`; `INCOMPLETE_BUDGET` emits `"CONTENT_MODIFIED"`.
   - Wire-exact HTTP test: `"old_anchor":null` absent on `replace` opcodes, and FastAPI HTTP response bytes == `check_compact_size` bytes byte-for-byte.
   - Negative `NodeRelation` validator tests for all 8 `SDM-1` invariants.
   - Frozen `b3-v1` fixture validates cleanly; freeze M2 `b3-v2` fixture (`SDM-4`).
   - All 5 `F-07` cross-reference tests (`điểm đ`, dotted `khoản 2.1`, unresolved NFC+ws, renumbered+modified row, no `"KHOẢN KHOẢN"`).
   - `4/4 LABEL` dev cases achieve `1/1`; `tests/test_safety_invariants.py` passes.
2. Frontend Vitest (`evidence.test.ts`, `report.test.ts`), `tsc -b`, `oxlint`, `vite build`, full backend pytest, `14/14` Phase A compat, `27/27` harness, Gate 6 `APPROVED`.
