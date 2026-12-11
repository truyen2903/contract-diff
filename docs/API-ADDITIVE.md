# Additive Backward-Compatible API Changes (Parts 1 & 2)

This document describes the four additive, backward-compatible API extensions implemented on branch `aedd/api-additive`:

1. **Part (A)**: Optional `"side": "old" | "new"` field on pair-upload HTTP error bodies when a specific uploaded PDF caused the failure.
2. **Part (B)**: Additive `"COLUMN_ALIGNMENT_AMBIGUOUS"` warning/review code on `TableDiffResult` (and owning alignment/response warning sets) when a table column is paired solely by header label without supporting body evidence.
3. **Part (C)**: Optional `"new_node_id": str | None = None` field on `TableDiffResult` when a bounded document-wide second pass pairs residual table grids across different alignment rows.
4. **Part (D)**: Additive `"moved_text": [{"from_node_id", "to_node_id", "similarity"}]` links (omitted on the wire when empty) and `"TEXT_MOVED_ELSEWHERE"` warning/review code on alignment rows when a `DELETED` node's text matches an inserted span of another node or an `ADDED` node.

---

## Part (A): `side` on Pair-Upload Error Responses

### What Was Added

`http_error(status_code, error_code, detail, side=None)` in `app/services/document_service.py` now includes `"side": "old" | "new"` in the flat JSON error payload **only** when `side` is known (`"old"` or `"new"`), omitting the key otherwise.

| Endpoint | Error Class | `side` Present? | Notes |
| --- | --- | --- | --- |
| `POST /api/v1/comparisons/pdf` | Stream validation (`400 INVALID_OR_ENCRYPTED_PDF`, `413 PAYLOAD_TOO_LARGE`) | Yes (`"old"` or `"new"`) | `old_file` is validated before `new_file`; if both are invalid, `"side": "old"` is returned. |
| `POST /api/v1/comparisons/pdf` | Worker `DOCUMENT_ERRORS` (`400`, `422`) | Yes (`"old"` or `"new"`) | Uses `error.side` recorded by the worker (`compare_pdf_files_with_meta`). |
| `POST /api/v1/comparisons/structured/pdf` | Stream validation (`400`, `413`) & worker `DOCUMENT_ERRORS` (`400`, `422`) | Yes (`"old"` or `"new"`) | Uses call-site side in `validate_pdf_stream` and `error.side` in `run_structured`. |
| `POST /api/v1/comparisons/structured/pdf` | Sided `ALIGNMENT_ERRORS` (`422 STRUCTURE_TOO_LARGE`) | Yes (`"old"` or `"new"`) | `StructureTooLargeError` sets `error.side` during per-document parsing. |
| `POST /api/v1/comparisons/structured/pdf` | Pair-level `ALIGNMENT_ERRORS` (`422 ALIGNMENT_BUDGET_EXCEEDED`, `422 RESULT_TOO_LARGE`) | Omitted | Pairwise resource limits are not attributable to one upload. |
| `POST /api/v1/documents/extract` | Any error (`400`, `413`, `422`, `5xx`) | Omitted | Single-file endpoint has no `old`/`new` slot. |
| `POST /api/v1/comparisons/text`, `POST /api/v1/comparisons/structured/text` | Any error (`422`, `5xx`) | Omitted | Text endpoints never include `side` (even when `detail` retains `"old: ..."` / `"new: ..."`). |
| All endpoints | Worker infrastructure (`500`, `503`, `504`) & FastAPI request validation (`422`) | Omitted | Server/envelope errors are not upload-side errors. |

### Compatibility Notes

- **HTTP status codes, `error_code` values, and `detail` strings are unchanged** (including the sanitized filename prefix `<filename>: ...`), so existing clients that ignore unknown JSON keys or parse `detail` continue to work without modification.
- **Success (`200 OK`) response payloads are byte-identical in shape and serialization** across all endpoints (`/health`, `/documents/extract`, `/comparisons/text`, `/comparisons/pdf`, `/comparisons/structured/text`, `/comparisons/structured/pdf`).
- **OpenAPI schema**: The application defines no custom OpenAPI HTTP error model (only FastAPI's built-in `HTTPValidationError` for request validation and the in-body `SemanticStageError` inside HTTP 200 partial results), so existing OpenAPI schemas remain compatible without overriding `422` validation schemas.
- **Strict key-set contract tests**: Any test asserting `set(resp.json().keys()) == {"error_code", "detail"}` on a sided pair-PDF error (specifically `tests/test_pdf_dos_hardening.py:500` on `PDF_RESOURCE_LIMIT_EXCEEDED` for `evil_new.pdf`) will observe the new `"side"` key (`{"error_code", "detail", "side"}`) and should allow `"side"` when updated.

### Examples

**Sided pair-upload error (`POST /api/v1/comparisons/structured/pdf`, HTTP 400):**

```json
{
  "error_code": "INVALID_OR_ENCRYPTED_PDF",
  "detail": "contract.pdf: không phải tệp PDF",
  "side": "new"
}
```

**Sided structured node-limit error (`POST /api/v1/comparisons/structured/pdf`, HTTP 422):**

```json
{
  "error_code": "STRUCTURE_TOO_LARGE",
  "detail": "annex_b.pdf: structure exceeds 3000 nodes",
  "side": "old"
}
```

**Pair-level or text-mode error (`side` omitted, HTTP 422):**

```json
{
  "error_code": "ALIGNMENT_BUDGET_EXCEEDED",
  "detail": "STAGE1_ARTICLE: pairs 50625 > 50000"
}
```

---

## Part (B): `COLUMN_ALIGNMENT_AMBIGUOUS` Warning on Header-Only Column Pairing

### What Was Added

- Added `"COLUMN_ALIGNMENT_AMBIGUOUS"` to `TABLE_REVIEW_WARNING_CODES` in `app/engines/table_diff.py` and imported it into `app/schemas/alignment.py` (`TableDiffResult.check_review_warnings` and `validate_pair`).
- **Safe pairing invariant preserved**: `_align_columns` never silently unpairs or drops header-matched columns, so cell-level edits remain visible in `TableDiffResult.rows[*].cell_diffs` even when neighboring columns swap or text columns are rewritten in full.
- **Ambiguity detection rule**: When a column pair `(old_col, new_col)` is matched **only** by header label (Pass 1 exact unique label or Pass 1b header core / header-token overlap) and:
  1. Both column bodies contain at least one meaningful non-placeholder value (ignoring blanks, punctuation-only placeholders such as `-` / `—` / `...`, and null markers `N/A`, `NA`, `N.A.`, `None`, `Null`, `Nil`, `TBD`, `TBA`),
  2. Not both consecutive ordinal sequences (`1, 2, 3, ...`),
  3. Share **no** exact normalized cell value across the column and **no** pair with `_cell_token_similarity >= 0.50` across the first 32 distinct values sampled deterministically in row-index order, and
  4. Are not non-generic pure-numeric value columns on both sides (`>= 50%` of the 32-item index-ordered sample matching `_PURE_NUM_RE`),
  then `_diff_single_grid` emits `"COLUMN_ALIGNMENT_AMBIGUOUS"` on `TableDiffResult.warnings`, sets `needs_review = True` and `review_priority >= "HIGH"`, and propagates `"COLUMN_ALIGNMENT_AMBIGUOUS"` to the owning `AlignedPair.warnings`, `AlignedPair.review_reasons`, and top-level `StructuredComparisonResponse.warnings`.
- **Merged header handling**: `_is_non_identifying_header` inspects both the full header and the leaf segment after `"/"` (e.g. `"Giao hàng / Ghi chú"` or `"Delivery / Notes"`), preventing grouped/merged headers from bypassing generic-header treatment in either row-key classification or column ambiguity detection.
- **Determinism**: Distinct column values are collected strictly in row-index first-seen order (`0, 1, ...`); sets are used only for `O(1)` membership lookup and never iterated to slice samples, guaranteeing identical output across `PYTHONHASHSEED` values.

### Compatibility Notes

- No structural fields were removed or renamed; `TableColumnMapping`, `TableRowDiff`, and `TableCellDiff` shapes are unchanged.
- `warnings` and `review_reasons` are existing `list[str]` collections in `b3-v1` and `b3-v2`. Clients that render `warnings` generically or fall back to raw codes continue to work, while updated UIs can surface a dedicated message when `"COLUMN_ALIGNMENT_AMBIGUOUS"` is present on a `TableDiffResult`.
- Legacy `b3-v1` payloads and frozen `b3-v2` fixtures continue to pass `StructuredComparisonResponse.model_validate`.

### Example (`TableDiffResult` Excerpt on Pair 57)

```json
{
  "table_index": 0,
  "table_status": "COMPLETE",
  "has_header": true,
  "key_columns": [0],
  "columns": [
    {"old_col": 0, "new_col": 0, "old_header": "Hạng mục", "new_header": "Hạng mục", "status": "MATCHED"},
    {"old_col": 1, "new_col": 1, "old_header": "Vị trí", "new_header": "Vị trí", "status": "MATCHED"},
    {"old_col": 2, "new_col": 5, "old_header": "Ghi chú", "new_header": "Ghi chú", "status": "MOVED"},
    {"old_col": 3, "new_col": 2, "old_header": "ĐVT", "new_header": "ĐVT", "status": "MATCHED"},
    {"old_col": 4, "new_col": 3, "old_header": "Khối lượng", "new_header": "Khối lượng", "status": "MATCHED"},
    {"old_col": 5, "new_col": 4, "old_header": "Đơn giá", "new_header": "Đơn giá", "status": "MATCHED"}
  ],
  "review_priority": "HIGH",
  "warnings": [
    "COLUMN_ALIGNMENT_AMBIGUOUS",
    "TABLE_REQUIRES_MANUAL_REVIEW",
    "UNEXPLAINED_NUMBER_CHANGE"
  ],
  "needs_review": true
}
```

---

## Part (C): `new_node_id` on `TableDiffResult` (Cross-Node Table Pairing)

### What Was Added

- **Schema (`app/schemas/alignment.py`)**:
  - `TableDiffResult` adds optional `new_node_id: NodeID | None = None` (`old` side continues to resolve through the owning `AlignedPair.old_node_id`).
  - When a table diff is paired within an aligned node pair (`old_node_id` and `new_node_id` on the same `AlignedPair`), `new_node_id` is `None` on the validated Pydantic model and **omitted on the JSON wire** via `_strip_default_v2_optionals` (which strips `new_node_id: null` only inside `TableDiffResult` objects where `"table_status"` is present, preserving explicit `"new_node_id": null` on `DELETED` `AlignedPair` rows).
  - When a table diff is paired across different alignment rows, the `TableDiffResult` is attached to the `old` node's owning `AlignedPair`, `new_node_id` is set to the `CompactNode.node_id` that owns the matched `new` grid, and `new_table_index` is set whenever `new_idx != table_index`.
- **Bounded Document-Wide Second Pass (`app/engines/table_diff.py`)**:
  - Pass 1 runs intra-row `_pair_grids(old_node, new_node, budget)` on each aligned node pair exactly as before.
  - Pass 2 (`_pair_residual_grids_cross_node`) collects residual unpaired `old` and `new` grids across different alignment rows (charging `AlignmentBudget` `score_work` and capping residual grids at `_MAX_CROSS_NODE_RESIDUAL_GRIDS = 128` per side), prefilters candidates via inverted index over substantive non-unit/non-ordinal tokens (`_MAX_CROSS_CANDIDATES_PER_GRID = 12`), reuses `_grid_pair_score` with global inverse-frequency feature weights, and enforces strict mutual-best selection (`margin >= _GRID_MATCH_MARGIN`, threshold `>= _CROSS_NODE_MATCH_THRESHOLD = 0.45`).
  - **Positive substantive evidence guard**: Cross-node candidates must share substantive body overlap (`w_body > 0`) and, when alphabetic/alphanumeric text tokens exist beyond pure numbers, ordinals, and measurement/currency units (`_UNIT_OR_ORDINAL_TOKEN_RE`), must share substantive text overlap (`text_overlap >= 0.40` and `distinctive_text_overlap >= 0.25`, with `>= 2` shared multi-token row descriptions when both sides have multiple multi-token text rows). Unrelated schedules sharing only boilerplate headers (`STT | Hạng mục | ĐVT | Khối lượng | Đơn giá`), ordinals, units, quantities, or summary labels (`Tổng cộng`) are refused.
- **Downstream Consumer Updates**:
  - `evaluate_table_diffs` excludes matched `old` grid spans on the `old` owning row, excludes matched `new` grid spans on the `target_new_node`'s owning row (preventing spurious `REFUSED_IRREGULAR` stubs and duplicate prose entity extraction on the destination article), and attaches cross-node `TABLE_ROW_MOVE` `relation_ids` to both rows (preserving SDM-1 Invariant 6).
  - `app/schemas/alignment.py` (`validate_pair`) resolves the `new` grid via `td.new_node_id or row.new_node_id` and verifies that `table_index`, `new_table_index`, `old_row_span`, `new_row_span`, and `cell_diffs` spans belong to the exact `old` and `new` `TableGrid`s — directly preventing any `TableDiffResult` from pointing at the wrong article's grid.
  - `app/engines/relationship_recovery.py` reserves cross-node `table_diffs` endpoints in `claimed_restructure` so Stage 3 recovery cannot overwrite or drop cross-node table evidence.
  - `app/engines/text_diff.py` (`detect_moved_text`) resolves `td.get("new_node_id") or row.get("new_node_id")` when masking paired table spans out of prose moved-text detection.
  - `experiments/blitz/run_eval.py` (`collect`) resolves `new` table grounding through `diff.get("new_node_id") or alignment.get("new_node_id")` and skips cross-node paired grids during unmatched-node collection under `scorer_version >= 2`.

### Compatibility Notes

- Intra-node table diffs omit `"new_node_id"` on the wire; existing responses without cross-node table moves are unchanged.
- Legacy clients that ignore unknown optional fields on `TableDiffResult` continue to deserialize responses cleanly; updated clients should resolve the `new` side of a `TableDiffResult` via `td.new_node_id ?? alignment.new_node_id` (and `td.new_table_index ?? td.table_index`).

### Example (`TableDiffResult` Excerpt on Pair 53 — Table Moved `Điều 2` -> `Điều 3`)

```json
{
  "table_index": 1,
  "new_node_id": "n0004",
  "table_status": "COMPLETE",
  "has_header": true,
  "key_columns": [0, 1],
  "columns": [
    {"old_col": 0, "new_col": 0, "old_header": "Hạng mục", "new_header": "Hạng mục", "status": "MATCHED"},
    {"old_col": 1, "new_col": 1, "old_header": "Khu vực lắp đặt", "new_header": "Khu vực lắp đặt", "status": "MATCHED"},
    {"old_col": 2, "new_col": 2, "old_header": "ĐVT", "new_header": "ĐVT", "status": "MATCHED"},
    {"old_col": 3, "new_col": 3, "old_header": "Khối lượng", "new_header": "Khối lượng", "status": "MATCHED"},
    {"old_col": 4, "new_col": 4, "old_header": "Đơn giá (VNĐ)", "new_header": "Đơn giá (VNĐ)", "status": "MATCHED"}
  ],
  "review_priority": "HIGH",
  "warnings": [
    "TABLE_REQUIRES_MANUAL_REVIEW",
    "UNEXPLAINED_NUMBER_CHANGE"
  ],
  "needs_review": true
}
```

---

## Part (D): `moved_text` Links & `TEXT_MOVED_ELSEWHERE` Warning/Reason

### What Was Added

- **Schema (`app/schemas/alignment.py`)**:
  - Added `MovedTextLink(CompactModel)` with fields:
    - `from_node_id: NodeID` (`old_document` node ID of the `DELETED` source node)
    - `to_node_id: NodeID` (`new_document` node ID of the `ADDED`, `MODIFIED`, or `MOVED_AND_MODIFIED` destination node)
    - `similarity: Score` (`0.0..1.0`, rounded to 6 decimals; `1.0` for exact normalized matches)
  - Added `moved_text: list[MovedTextLink] = Field(default_factory=list)` on `AlignedPair`.
  - `"moved_text"` is included in `_OMIT_IF_NULL_OR_EMPTY_V2_KEYS`, so alignment rows with `moved_text == []` **omit `"moved_text"` on the JSON wire** while defaulting to `[]` on `AlignedPair`.
  - Schema invariants enforce endpoint existence in `old_document`/`new_document`, bidirectional link symmetry between source (`DELETED`) and destination (`ADDED` / `MODIFIED` / `MOVED_AND_MODIFIED`) rows, and propagation of `"TEXT_MOVED_ELSEWHERE"` to `warnings`, `review_reasons`, and top-level `StructuredComparisonResponse.warnings`.
- **Bounded Post-Pass (`detect_moved_text` in `app/engines/text_diff.py`)**:
  - Runs once at the end of `build_result` (`app/engines/compact_alignment.py`) when `semantic_stage.status == "COMPLETE"`.
  - Indexes candidate inserted fragments from `ADDED` nodes and `insert` / net-insertion `replace` spans of `MODIFIED` / `MOVED_AND_MODIFIED` `word_changes` using exact normalized word-tuple hashes and 3-word shingles (`_MOVED_SHINGLE_K = 3`, `_MAX_SHINGLE_POSTINGS = 32`, `_MAX_CANDIDATES_PER_SOURCE = 16`, `_MAX_MOVED_CANDIDATE_EVALS = 4096`).
  - Links a `DELETED` source node (`>= 6` words and `>= 20` alphanumeric characters) to a destination row when they are unambiguous mutual-best matches (`margin >= 0.05`) with either exact normalized equality (`similarity = 1.0`) or high similarity (`SequenceMatcher.ratio() >= 0.85` AND document-internal `idf_cosine >= 0.85`, with specific-token coverage `>= 0.50`, no multi-word disjoint topic replacement, and not verbatim boilerplate already repeated across `>= 2` nodes on the same side).
  - **Strict non-suppression guarantee**: `detect_moved_text` **never** modifies `category`, `review_priority`, `change_types`, `word_changes`, `entity_deltas`, or row/change counts, and never hides underlying deletions or insertions. It only appends symmetric `MovedTextLink` entries and adds `"TEXT_MOVED_ELSEWHERE"` to `warnings` and `review_reasons` on both rows (plus `needs_review = True`).

### Compatibility Notes

- Rows without moved text omit `"moved_text"` on the wire; existing non-move responses are byte-identical.
- Categories (`DELETED`, `MODIFIED`, `ADDED`), `review_priority` values, `word_changes`, and `entity_deltas` are completely unchanged, so existing clients continue to render the full deletion and insertion while updated UIs can surface a `"Moved from / Moved to"` cross-link when `moved_text` / `"TEXT_MOVED_ELSEWHERE"` is present.

### Example (`AlignedPair` Excerpts — Sub-Clause Moved into Another Clause)

```json
{
  "old_node_id": "n0003",
  "new_node_id": null,
  "node_type": "CLAUSE",
  "category": "DELETED",
  "review_priority": "HIGH",
  "warnings": [
    "TEXT_MOVED_ELSEWHERE"
  ],
  "review_reasons": [
    "CLAUSE_OR_TABLE_ADD_DELETE",
    "TEXT_MOVED_ELSEWHERE"
  ],
  "needs_review": true,
  "moved_text": [
    {
      "from_node_id": "n0003",
      "to_node_id": "n0005",
      "similarity": 1.0
    }
  ]
}
```

```json
{
  "old_node_id": "n0005",
  "new_node_id": "n0005",
  "node_type": "CLAUSE",
  "category": "MODIFIED",
  "review_priority": "MEDIUM",
  "warnings": [
    "TEXT_MOVED_ELSEWHERE"
  ],
  "review_reasons": [
    "PROSE_TEXT_MODIFICATION",
    "TEXT_MOVED_ELSEWHERE"
  ],
  "needs_review": true,
  "moved_text": [
    {
      "from_node_id": "n0003",
      "to_node_id": "n0005",
      "similarity": 1.0
    }
  ]
}
```
