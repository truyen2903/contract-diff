# Technical Specification — Milestone 2 (P2.a): Multi-Dimensional Change Evidence, Shared `b3-v2` Contract & Cross-Reference Fixes

- **Phase:** AEDD Phase 2 (P2.a; depends on `H3a6` + `SEC-F15.2`, prerequisite for `M3`–`M9`)
- **Shared Contract:** Conforms strictly to `.orchestration/specs/SHARED-DATA-MODEL.md`
- **Resolves:** `P2-LABEL`, `F-07.1`, `F-07.2`, `F-07.3`, `F-07.4`, `F-07.5`, plus Claude Design Challenge findings `M2-1`, `M2-2`, `M2-3`, `M2-4`, `M2-5`, `M2-6`, `M2-7`, `C-1`, `C-3`
- **Author:** Antigravity (Master Orchestrator) — Revision 2 (post-Claude Design Challenge)
- **Status:** `DESIGN_CHALLENGE_REQUIRED` (batched into Claude Master Package #02)

---

## 1. Problem Statement & Root Causes

1. **Lost number-label evidence (`P2-LABEL`):** `AlignedPair` emits one scalar `category` and body-only `word_changes`, dropping label evidence whenever a node is renumbered + edited (`dev_article_renumber_edit`, `dev_clause_renumber_edit`) and lacking structured `label_change` spans even on pure renumbers (`4/4` dev `LABEL` cases score `0/1`).
2. **Inconsistent label equality (`M2-1`, `M2-2`, `F-07.4`):** Comparing raw `old.number_label == new.number_label` marks case/format-only edits (`Điều 2` → `ĐIỀU 2`, `Khoản 1` → `1.`) as `RENUMBERED` and creates contradictions between `category`, `change_types`, and `alignment.py:316-317`.
3. **Cross-reference defects (`F-07.1`–`F-07.5`, `M2-7`):**
   - `renumbered_targets` omits renumbered-and-edited rows (`F-07.3`), duplicates `"KHOẢN"` (`F-07.5`), and includes self-mappings (`F-07.4`).
   - `_CROSS_REF` omits `đ` in `[a-z]` (`F-07.1`) and dotted clause numbers `khoản \d+(?:\.\d+)?` (`M2-7`).
   - Unresolved cross-ref delta keys collapse distinct unresolved phrases (`F-07.2`) and need NFC + whitespace collapse (`M2-7`).
4. **Missing opposite-side anchors (`M2-4`) & null-field bloat (`M2-6`):** One-sided insert/delete opcodes lack opposite-side anchors in backend & frontend (`evidence.ts`), while naively serializing `"old_anchor":null,"new_anchor":null` on 50,000 opcodes would add ~1.7 MB toward the 8 MiB `MAX_COMPACT_BYTES` cap.
5. **Schema versioning & shared multi-node base (`M2-3`, `C-1`, `C-3`):** New invariants break stored `b3-v1` payloads unless version-gated under `b3-v2`; M5/M7/M8 need the canonical `EvidenceRef` / `NodeRelation` contract landed once in M2.

---

## 2. Mathematical Formulation & Unified `b3-v2` Contract

### 2.1 Single Canonical Label Equivalence Relation $\kappa(\ell)$ (Resolves `M2-1`, `M2-2`)
Given `number_label` $\ell \in \Sigma^* \cup \{\text{None}\}$:
1. **Number token extraction** $\nu(\ell)$:
   - Normalize Unicode NFC, strip surrounding whitespace and trailing `.`, `)`, `:`.
   - Strip optional Vietnamese structural keyword prefix `^(?:Điều|Khoản|Mục|Phần|Chương|Phụ\s+lục)\s+` (case-insensitive).
   - Return remaining token $n$ (e.g. `"3"`, `"3a"`, `"III"`, `"2.1"`), or `None` if empty.
2. **Canonical key** $\kappa(\ell) = \text{NFC}(n).\text{casefold}()$ (or `None` if $\nu(\ell)$ is `None`).
   - Example: $\kappa(\text{"Điều 2"}) = \kappa(\text{"ĐIỀU 2"}) = \text{"2"}$; $\kappa(\text{"Khoản 1"}) = \kappa(\text{"1."}) = \text{"1"}$.
3. **Node-level `number_span` helper (`extract_number_span(own_text, number_label, body_offset)`):**
   - Computes the exact span of the number token $n$ strictly inside `own_text[:body_offset]` (handling BOM `\ufeff`, leading whitespace, structural prefix), stored on `CompactNode.number_span` (`SHARED-DATA-MODEL.md §2.3`).
   - Safety invariant: returns `None` if $\ell$ is `None`, `body_offset == 0`, span crosses `"\n"`, or `NFC(own_text[start:end]).casefold() != kappa(label)`. **Never guesses.**
4. **Unified derivation of BOTH `category` and `change_types` from $\kappa$ (Resolves `M2-1`, `M2-2`, `M2-5`):**
   - Let `label_num_changed = (kappa_old != kappa_new)` (with `renumbered = (kappa_old is not None and kappa_new is not None and kappa_old != kappa_new)`).
   - Let `label_format_only = (not label_num_changed) and (old.number_label != new.number_label)` (e.g., `Điều 2` → `ĐIỀU 2`, `Khoản 1` → `1.`).
   - Let `body_format_only = paired and bool(word_changes) and all_non_punct_opcodes_covered_by_formatting_only_deltas` (e.g., `100.000 đồng` → `100.000 VND`, using punctuation-stripped residue check shared with M3 `F-03C`!).
   - **`category` (both producer `clause_aligner.py:259` AND validator `alignment.py:316-317` updated identically!):**
     - If paired, not moved, and body tokens identical (`not word_changes`):
       - `RENUMBERED` **iff** `kappa_old != kappa_new`
       - `UNCHANGED` **iff** `kappa_old == kappa_new` (so `Điều 2` → `ĐIỀU 2` AND `Khoản 1` → `1.` are `UNCHANGED`, never `RENUMBERED`!)
   - **`change_types` (sorted unique list of `ChangeType`):**
     - Unpaired: `["DELETED"]` or `["ADDED"]`.
     - Paired:
       - `"CONTENT_MODIFIED"` iff `bool(word_changes)` and not `body_format_only`.
       - `"FORMAT_CHANGED"` iff `body_format_only` OR `label_format_only` (explicitly defined! Resolves `M2-5`).
       - `"RENUMBERED"` iff `renumbered` (both $\kappa$ non-null and unequal).
       - `"MOVED"` iff `u in moved` or `parent_status == "CHANGED"`.
       - `"PARENT_CHANGED"` iff `parent_status == "CHANGED"`.
   - **`label_change` (`LabelChange | None`):**
     - Unpaired rows: strictly `None`.
     - Paired rows with `kappa_old == kappa_new`: strictly `None` (even when `label_format_only` is True, so `"FORMAT_CHANGED"` is emitted without inventing a renumber span!).
     - Paired rows with `kappa_old != kappa_new`: mandatory non-null `LabelChange(old_label=..., new_label=..., old_canonical=kappa_old, new_canonical=kappa_new, old_number_span=old.number_span, new_number_span=new.number_span, kind="RENUMBERED" | "ADDED" | "DELETED")`.

### 2.2 Version-Gated Schema (`b3-v1` vs `b3-v2`) & Shared Base Models (Resolves `M2-3`, `M2-6`, `C-1`, `C-3`)
1. **Schema version bump & dual validation:**
   - `StructuredComparisonResponse.b3_schema_version: Literal["b3-v1", "b3-v2"] = "b3-v2"` (default for newly produced responses).
   - Frozen `b3-v1` JSON responses pass `StructuredComparisonResponse.model_validate()` via the `b3-v1` validation branch (zero regressions on stored v1 fixtures!).
   - All new M2 invariants run **strictly when `b3_schema_version == "b3-v2"`**:
     - `category` ↔ `change_types` consistency matrix (per `SHARED-DATA-MODEL.md`).
     - `category in ("UNCHANGED", "RENUMBERED")` validates `(kappa(old.number_label) == kappa(new.number_label)) == (category == "UNCHANGED")` (`M2-1`).
     - `RENUMBERED` or `kappa_old != kappa_new` requires non-null `label_change`; `kappa_old == kappa_new` or unpaired requires `label_change is None`.
     - Paired `insert` requires exact `old_anchor`; paired `delete` requires exact `new_anchor`; `replace` and unpaired rows require both anchors `None`.
     - Base `EvidenceRef`, `RelationMember`, `NodeRelation`, `AlignedPair.relation_ids`, and `StructuredComparisonResponse.relations` models & validators from `SHARED-DATA-MODEL.md §1` are defined and validated (initially `relations == []` in M2, ready for M5/M7/M8 without breaking changes).
2. **Wire compactness (Resolves `M2-6`):**
   - Serialize additive optional fields (`old_anchor`, `new_anchor`, `label_change`, `number_span`, `relation_ids`) ONLY when non-null / non-empty in dict builders & JSON/pickle output (`model_dump` / builder omits `None` keys for optional `b3-v2` fields; Pydantic defaults restore `None`/`[]` on validation).
   - Result: 50,000 `replace` opcodes add **0 bytes**; insert/delete opcodes add at most ~18 bytes on the one empty side only (well under `MAX_COMPACT_BYTES = 8 MiB`).

### 2.3 Cross-Reference Extraction & Risk Fixes (`F-07.1`–`F-07.5`, `M2-7`)
1. **`renumbered_targets` (`compact_alignment.py:118-133`):**
   - Collect from **every** paired row with `"RENUMBERED" in row["change_types"]` (not just `category == "RENUMBERED"`, fixing `F-07.3`).
   - Format keys from canonical $\nu(\ell)$ (never duplicating `"KHOẢN"`, fixing `F-07.5`):
     - Article: `f"ĐIỀU {nu(label).upper()}"`
     - Clause: `f"KHOẢN {nu(clause_label).upper()} ĐIỀU {nu(article_label).upper()}"`
   - Skip if `old_target == new_target` (prevents `F-07.4`).
2. **Regex fixes (`app/engines/entity_extractor.py:34-38`):**
   - Update point pattern `[a-z]` → `[a-zđ]` (`F-07.1`).
   - Update clause pattern `khoản\s+\d+` → `khoản\s+\d+(?:\.\d+)?` (`M2-7`, so `khoản 2.1 Điều 2` matches `KHOẢN 2.1 ĐIỀU 2`).
3. **Unresolved cross-ref delta key (`app/engines/entity_delta.py:35`):**
   - When `signal_type == "CROSS_REF"` and `cross_ref_target is None`: key includes `unicodedata.normalize("NFC", " ".join(entity["raw_text"].split())).casefold()` (`F-07.2` + `M2-7`: `"khoản nêu trên"` ≠ `"điều này"`, while `"khoản  này"` == `"khoản này"`!).

### 2.4 Unified Frontend Evidence with Zero-Length Anchors (`frontend/src/evidence.ts`, Resolves `M2-4`)
- Implement `buildEvidenceSegments(row, node, side, relations)` returning ordered segments with `kind: 'equal' | 'insert' | 'delete' | 'replace' | 'anchor' | 'label' | 'format'`.
- Zero-length anchors (`old_anchor` on insert, `new_anchor` on delete) emit a segment `{ text: '', kind: 'anchor', offset }` cleanly at **any** valid offset including `0` and `len(own_text)`!
- **Single rendering source:** Both `DiffPane.tsx` and `report.ts` call `buildEvidenceSegments()` and render identical `<mark class="diff-mark ...">` and `<span class="diff-anchor" aria-label="Vị trí chèn/xóa"></span>` markup with 100% `escapeHtml` + intact CSP (`default-src 'none'; style-src 'unsafe-inline'`).
- Render localized Vietnamese `change_types` badges (including `FORMAT_CHANGED` → `"Đổi định dạng"`).
- `api.ts` accepts both `b3-v1` and `b3-v2`.

---

## 3. Global Safety-Net Invariant Preservation (`C-2`)
- `change_guard.unexplained_changes()` runs identically on all paired modified rows regardless of `change_types` (`RENUMBERED`, `FORMAT_CHANGED`, etc.).
- Dedicated regression test confirms renumber+body-number-change (`Điều 3` → `Điều 4` + `"mã 17"` → `"mã 29"`) emits BOTH `label_change` (`"3"`→`"4"`) AND `UNEXPLAINED_NUMBER_CHANGE` (`needs_review=True`).

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_change_evidence.py`:**
   - Case-only (`Điều 2` → `ĐIỀU 2`) and label-format-only (`Khoản 1` → `1.`) through `compare_structured_texts` AND `StructuredComparisonResponse.model_validate`: `category == "UNCHANGED"`, `change_types == ["FORMAT_CHANGED"]`, `label_change is None`, zero `INTERNAL_CROSS_REFERENCE_RISK` (`M2-1`, `M2-2`, `M2-5`).
   - Body formatting-only (`100.000 đồng` → `100.000 VND`): `change_types == ["FORMAT_CHANGED"]` (`M2-5`).
   - All 7 `category` values validated against `change_types` coupling invariant (`M2-2`).
   - Frozen `b3-v1` JSON snapshot validates cleanly without error under `StructuredComparisonResponse.model_validate` (`M2-3`).
   - Near-8 MiB stress test with 50,000 opcodes confirms omitted null anchors do NOT trigger `RESULT_TOO_LARGE` (`M2-6`).
   - Dotted clause cross-ref (`khoản 2.1 Điều 2` renumbered + edited) raises `INTERNAL_CROSS_REFERENCE_RISK`; `điểm đ` extracted; `"khoản  này"` vs `"khoản này"` equal while `"khoản nêu trên"` vs `"điều này"` changed (`F-07.1`–`F-07.5`, `M2-7`).
   - Safety-net invariant test: renumbered + edited number/negation clause triggers `needs_review=True` (`C-2`).
2. **Frontend Vitest (`evidence.test.ts`, `report.test.ts`):**
   - Identical markup including zero-length anchor markers at offset `0`, mid-text, and `len(own_text)` in both `DiffPane` and `buildHtmlReport` (`M2-4`).
   - Loads both `b3-v1` and `b3-v2` payloads; escapes XSS payloads cleanly.
3. **Benchmark Harness (`--repeat 3`):** `4/4` `LABEL` dev cases flip `0/1 → 1/1`; `14/14` Phase A compat; zero regression; Claude Gate 6 `APPROVED`.
