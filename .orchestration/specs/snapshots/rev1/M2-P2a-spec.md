# Technical Specification — Milestone 2 (P2.a): Multi-Dimensional Change Evidence & Number Labels

- **Phase:** AEDD Phase 2 (P2.a — Independent of P1 per `.orchestration/architecture.md`)
- **Resolves:** `P2-LABEL`, `F-07.1`, `F-07.2`, `F-07.3`, `F-07.4`, `F-07.5` (all runtime-reproduced)
- **Author:** Antigravity (Master Orchestrator)
- **Status:** READY FOR CLAUDE CODE DESIGN CHALLENGE → CODEX IMPLEMENTATION

---

## 1. Problem Statement & Root Cause

In the current engine (`app/engines/clause_aligner.py:254-259`, `app/engines/compact_alignment.py:118-133`), each `AlignedPair` emits only one scalar `category` (`UNCHANGED | RENUMBERED | MODIFIED | MOVED | MOVED_AND_MODIFIED | ADDED | DELETED`) and word-diff evidence strictly from `own_text[body_offset:]`.

Consequently:
1. **Lost number evidence (`P2-LABEL`):** When an article or clause is both renumbered AND body-edited (e.g. `Điều 3` → `Điều 4` plus a body edit), `category` becomes `MODIFIED` (or `MOVED_AND_MODIFIED`), emitting **zero** evidence for the number change (`dev_article_renumber_edit`, `dev_clause_renumber_edit` score `LABEL typed 0/1`, and even pure renumbers `dev_article_renumber_only`, `dev_clause_renumber_only` score `LABEL typed 0/1` because `label_change` is absent!).
2. **Missed cross-reference risk (`F-07.3`):** `add_semantic_entities` (`compact_alignment.py:120`) builds `renumbered_targets` ONLY when `item["category"] == "RENUMBERED"`. Renumbered-and-edited rows are omitted, letting stale citations pass silently without `INTERNAL_CROSS_REFERENCE_RISK`.
3. **Case-only false risk (`F-07.4`):** `clause_aligner.py:259` compares raw `old["number_label"] == new["number_label"]`, marking `Điều 2` → `ĐIỀU 2` as `RENUMBERED` and poisoning `renumbered_targets["ĐIỀU 2"] = "ĐIỀU 2"`.
4. **Double `"KHOẢN"` key bug (`F-07.5`):** `compact_alignment.py:130` formats `f"KHOẢN {before['number_label']} ..."` even when `before['number_label']` is already `"Khoản 2"`, producing `"KHOẢN KHOẢN 2 ĐIỀU 2"` which never matches `"KHOẢN 2 ĐIỀU 2"`.
5. **Cross-reference regex & unresolved delta defects (`F-07.1`, `F-07.2`):** `_CROSS_REF` uses `[a-z]` instead of `[a-zđ]`, dropping `điểm đ`; `_key` in `entity_delta.py:35` collapses distinct unresolved references (`"khoản nêu trên"` → `"điều này"`) into `FORMATTING_ONLY` because `cross_ref_target` is `None` for both.
6. **Zero-length insertion/deletion anchors missing:** `WordChange` has `old_span = None` on `insert` and `new_span = None` on `delete` with no opposite-side anchor position.
7. **Divergent UI vs HTML export highlighting:** `DiffPane.tsx` highlights `word_changes`, while `report.ts` dumps unhighlighted `<pre>` text.

---

## 2. Mathematical Formulation & Contracts

### 2.1 Canonical Number Extraction & Label Span Location

Let $t = \text{own\_text}$ and $b = \text{body\_offset} \in [0, |t|]$.
Given `number_label` $\ell \in \Sigma^*$ (or `None`):

1. **Number part extraction** $\nu(\ell)$:
   - Strip leading/trailing whitespace and trailing delimiter punctuation `.`, `)`.
   - Strip optional Vietnamese structural keyword prefix matching `^(?:Điều|Khoản|Mục|Phần|Chương|Phụ\s+lục)\s+` (case-insensitive, Unicode NFC).
   - Return the remaining token $n$ (e.g., `"3"` from `"Điều 3"`, `"3a"` from `"Điều 3a"`, `"III"` from `"Điều III"`, `"2.1"` from `"2.1"`, `"2"` from `"Khoản 2"`). If empty, return `None`.
2. **Canonical comparison key** $\kappa(\ell)$:
   - $\kappa(\ell) = \text{NFC}(n).\text{casefold}()$ (e.g. `"Điều 2"` and `"ĐIỀU 2"` both yield `"2"` → **not** renumbered!).
   - For two paired nodes with labels $\ell_{\text{old}}, \ell_{\text{new}}$:
     - **Label differs** iff $\kappa(\ell_{\text{old}}) \neq \kappa(\ell_{\text{new}})$ (where `None != str` counts as differing for `label_change`, while `RENUMBERED` in `change_types` requires BOTH $\kappa(\ell_{\text{old}}) \neq \text{None}$ AND $\kappa(\ell_{\text{new}}) \neq \text{None}$ AND $\kappa(\ell_{\text{old}}) \neq \kappa(\ell_{\text{new}})$).
3. **Exact `Span` localization inside `own_text[:body_offset]`**:
   - Search strictly inside the prefix $p = t[:b]$ (excluding BOM `\ufeff` while preserving original Python code-point indices into $t$, identical to `similarity.body_start`).
   - Match the structural prefix + whitespace + exact number token $n$ at the start of $p$ (matching `body_start`'s grammar), returning `[start, end)` covering **strictly the number token $n$** inside $t$ — NEVER `"Điều"`, `"Khoản"`, trailing `.` / `)` / `:`, or any byte at index $\ge b$.
   - **Precondition / Safety invariant:** If $\ell$ is `None`, or $b == 0$, or $n$ cannot be matched unambiguously inside $t[:b]$ with $0 \le \text{start} < \text{end} \le b$ and $\text{NFC}(t[\text{start}:\text{end}]).\text{casefold}() == \kappa(\ell)$, return `None` for that side. **Never guess a span.**

### 2.2 Schema Contract (`app/schemas/alignment.py`, Additive & Backward-Compatible)

1. **`LabelChange(CompactModel)`**:
   - `old_span: Span | None = None`
   - `new_span: Span | None = None`
   - Validator: each non-null span must satisfy `0 <= span.start < span.end <= node.body_offset`, and must not span newlines (`"\n"` not in `own_text[start:end]`).
   - On `AlignedPair`: `label_change: LabelChange | None = None`.
   - Invariant in `validate_pair`:
     - If unpaired (`old is None` or `new is None`), `label_change` MUST be `None`.
     - If paired and $\kappa(\text{old.number\_label}) == \kappa(\text{new.number\_label})$, `label_change` MUST be `None`.
     - If paired and $\kappa(\text{old.number\_label}) \neq \kappa(\text{new.number\_label})$, `label_change` MUST be non-null (`LabelChange`), with each side's span non-null iff its label exists and locates cleanly before `body_offset`, and `None` otherwise.
2. **`ChangeType` & `change_types`**:
   - `ChangeType = Literal["ADDED", "DELETED", "CONTENT_MODIFIED", "RENUMBERED", "MOVED", "PARENT_CHANGED", "SPLIT", "MERGED", "FORMAT_CHANGED"]`
   - On `AlignedPair`: `change_types: list[ChangeType] = Field(default_factory=list)` (sorted, strictly unique).
   - Deterministic computation in `clause_aligner.py` (for P2.a; `SPLIT`/`MERGED` added in Phase 5, `FORMAT_CHANGED` when formatting-only delta with no substantive content change if specified):
     - Unpaired old only → `["DELETED"]`
     - Unpaired new only → `["ADDED"]`
     - Paired:
       - `CONTENT_MODIFIED` iff `old["tokens"] != new["tokens"]`
       - `RENUMBERED` iff $\kappa(\ell_{\text{old}}) \neq \text{None} \land \kappa(\ell_{\text{new}}) \neq \text{None} \land \kappa(\ell_{\text{old}}) \neq \kappa(\ell_{\text{new}})$
       - `MOVED` iff `u in moved` (the aligner's weighted-LIS moved set) or `parent == "CHANGED"`
       - `PARENT_CHANGED` iff `parent == "CHANGED"`
     - `category` keeps its exact existing backward-compatible semantics — EXCEPT case-only label change (`Điều 2` → `ĐIỀU 2` with identical body) is now `UNCHANGED` rather than `RENUMBERED` (fixing `F-07.4`!).
3. **Zero-Length Anchors on `WordChange`**:
   - `old_anchor: Offset | None = None`
   - `new_anchor: Offset | None = None`
   - Semantics in `add_local_changes` (`compact_alignment.py`):
     - On unpaired rows (`ADDED` / `DELETED`): `old_anchor = None`, `new_anchor = None`.
     - On paired rows (`old` and `new` both exist):
       - For `type == "replace"`: `old_anchor = None`, `new_anchor = None`.
       - For `type == "insert"` (`old_span is None`, `new_span is not None`): `old_anchor` = `old_tokens[i1 - 1]["end"] + old_offset` if `i1 > 0` else `old_offset`; `new_anchor = None`.
       - For `type == "delete"` (`new_span is None`, `old_span is not None`): `new_anchor` = `new_tokens[j1 - 1]["end"] + new_offset` if `j1 > 0` else `new_offset`; `old_anchor = None`.
   - Invariant in `validate_edits`:
     - Verify `old_anchor` is non-null iff `paired and change.type == "insert"` and equals the exact end offset of the preceding unchanged old token (or `old.body_offset`).
     - Symmetrically verify `new_anchor` for `paired and change.type == "delete"`.

### 2.3 Cross-Reference Risk & Extraction Fixes (`compact_alignment.py`, `entity_extractor.py`, `entity_delta.py`)

1. **`renumbered_targets` (`compact_alignment.py:118-133`)**:
   - Include EVERY paired row where `"RENUMBERED"` is in `row["change_types"]` (regardless of `row["category"]` — fixing `F-07.3`!).
   - Normalize target key without duplicating `"KHOẢN"` (fixing `F-07.5`!):
     - Article target: `f"ĐIỀU {num}"` (uppercased canonical number).
     - Clause target: `f"KHOẢN {clause_num} ĐIỀU {article_num}"` (uppercased canonical numbers; never `"KHOẢN KHOẢN ..."`!).
   - Never add self-mapping `old_target == new_target` (prevents `F-07.4`!).
2. **`điểm đ` (`entity_extractor.py:35`)**:
   - Change `[a-z]` to `[a-zđ]` in `_CROSS_REF` (case-insensitive flag covers `Đ`), fixing `F-07.1`.
3. **Unresolved cross-ref delta key (`entity_delta.py:35`)**:
   - When `entity["signal_type"] == "CROSS_REF"` and `entity.get("cross_ref_target") is None`: include normalized `raw_text.casefold()` in `_key(entity)` so `"khoản nêu trên"` → `"điều này"` produces `is_value_changed=True` (`CHANGED`) rather than `FORMATTING_ONLY`, fixing `F-07.2`.

### 2.4 Unified Frontend Evidence (`frontend/src/evidence.ts`)

- Pure module `buildEvidenceSegments(row: AlignmentRow, node: CompactNode, side: 'old' | 'new'): EvidenceSegment[]`
  where `EvidenceSegment = { text: string; kind: null | 'inserted' | 'deleted' | 'modified' | 'renumbered' }`.
- Uses code-point → UTF-16 offset table (`codePointToUtf16Offsets`) so astral emojis and Vietnamese characters never drift.
- Combines `row.label_change?.[side === 'old' ? 'old_span' : 'new_span']` (kind `'renumbered'`) and `row.word_changes` spans (`'deleted'`/`'inserted'`/`'modified'`).
- Validates non-overlapping sorted intervals inside `[0, codePointLength]`; skips invalid/out-of-bounds spans safely.
- **Single source of truth:** Both `DiffPane.tsx` AND `report.ts` call `buildEvidenceSegments`. `report.ts` renders `<mark class="diff-mark ${kind}">${escapeHtml(seg.text)}</mark>` inside `<pre>`, preserving 100% `escapeHtml` and CSP `default-src 'none'; style-src 'unsafe-inline'`.
- Add CSS `.diff-mark.renumbered` in `index.css` and `report.ts` `<style>`.
- Render Vietnamese `change_types` chips in row heading (`CONTENT_MODIFIED` → `"Sửa nội dung"`, `RENUMBERED` → `"Đổi số"`, `MOVED` → `"Di chuyển"`, `PARENT_CHANGED` → `"Đổi điều cha"`, `ADDED` → `"Thêm mới"`, `DELETED` → `"Đã xóa"`).
- Backward compatibility: `label_change`, `change_types`, `old_anchor`, `new_anchor` are optional in `types.ts` and `api.ts` validator so older stored JSON responses remain loadable.

---

## 3. Complexity, Determinism, Security & Failure Modes

| Dimension | Guarantee |
|---|---|
| Time complexity | $O(|t|)$ per node for label span + $O(\text{opcodes})$ for anchors; zero additional quadratic passes; budget charging unchanged |
| Space complexity | $O(1)$ per `label_change`, $O(1)$ per `WordChange` anchor, $O(|t|)$ for frontend UTF-16 offset index |
| Determinism | Strictly deterministic (`change_types` sorted, regex/span matching deterministic) |
| Security | Zero new external deps; strict Pydantic validators (`extra="forbid"`); 100% `escapeHtml` + CSP in `report.ts` |
| Failure modes | Unparseable/non-prefix label → `span = None` (never guesses); older stored frontend JSON without `label_change`/`change_types` → safe default `[]` / `null` |

---

## 4. Verification & Acceptance Criteria

1. `tests/test_change_evidence.py` (new, invented Vietnamese text through `compare_structured_texts`):
   - Article renumber + edit (`Điều 3` → `Điều 4` + body edit): `label_change` covers `"3"`/`"4"` only, `change_types == ["CONTENT_MODIFIED", "RENUMBERED"]`.
   - Clause renumber + edit (including dotted `"2.1"` → `"2.2"` and explicit `"Khoản 1"` → `"Khoản 2"`).
   - Renumber only (`change_types == ["RENUMBERED"]`).
   - Moved + edited (`change_types == ["CONTENT_MODIFIED", "MOVED"]`), clause moved across articles (`PARENT_CHANGED` + `MOVED`).
   - Unchanged (`label_change is None`, `change_types == []`).
   - Case-only heading (`Điều 2` → `ĐIỀU 2`): `UNCHANGED`, `label_change is None`, no `INTERNAL_CROSS_REFERENCE_RISK`.
   - Added / deleted rows (`label_change is None`, `change_types == ["ADDED"]` / `["DELETED"]`, anchors `None`).
   - BOM (`\ufeff`) and leading spaces before label; astral (`😀`) and NFD text before/around spans.
   - Zero-length `old_anchor` on insert (at start of body and mid-body) and `new_anchor` on delete.
   - Cross-reference (`Điều 2`, `khoản 2 Điều 2`, `điểm đ khoản 2 Điều 5`, `khoản nêu trên` → `điều này`) to a renumbered AND edited target raises `INTERNAL_CROSS_REFERENCE_RISK`.
   - Schema rejects label span extending into body or crossing newline, or anchor on `replace`/unpaired row.
2. Frontend Vitest suite (`frontend/src/evidence.test.ts` + `report.test.ts`):
   - Identical highlighted segments between `DiffPane` and `buildHtmlReport` (including `renumbered`, `inserted`, `deleted`, `modified`, astral emoji, XSS payloads).
   - Backward compatibility loading stored responses lacking `label_change` and `change_types`.
3. Development harness (`experiments.aedd.harness --repeat 3`):
   - `dev_article_renumber_edit`: `LABEL typed 0/1 → 1/1`
   - `dev_article_renumber_only`: `LABEL typed 0/1 → 1/1`
   - `dev_clause_renumber_edit`: `LABEL typed 0/1 → 1/1`
   - `dev_clause_renumber_only`: `LABEL typed 0/1 → 1/1`
   - Zero over-marking increase; 27/27 deterministic; `check_phase_a_compat` 14/14 match; full backend + frontend suites pass.
