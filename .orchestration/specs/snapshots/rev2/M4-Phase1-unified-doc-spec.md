# Technical Specification — Milestone 4 (Phase 1): Unified Document Representation (`P1.a` + `P1.b`)

- **Phase:** AEDD Phase 1 (depends on `M3` per `SHARED-DATA-MODEL.md §5`; prerequisite for `M5`–`M8`)
- **Shared Contract:** Conforms strictly to `.orchestration/specs/SHARED-DATA-MODEL.md` (`b3-v2`)
- **Resolves:** `P1-NOSPACE` (`2.Tên`), `F-22` parser inline title split (with `has_inline_body`), `dev_heading_no_space`, `dev_long_inline`, plus Claude Design Challenge findings `M4-1`, `M4-2`, `M4-3`, `M4-4`, `M4-5`, `C-3`
- **Author:** Antigravity (Master Orchestrator) — Revision 2 (post-Claude Design Challenge)
- **Status:** `DESIGN_CHALLENGE_REQUIRED` (batched into Claude Master Package #02)

---

## 1. Scope & Requirements (Master Prompt §7 Phase 1)

Preserve without loss or corrupted source mapping:
1. Raw text, physical lines, page index, and `layout_bbox` (when PDF geometry is available without `LINE_GEOMETRY_UNAVAILABLE`).
2. Disjoint/ordered `source_segments`, canonical `number_span` (M2), `label_span`, `heading_span`, and single-definition `body_span`.
3. Existing 2-level hierarchy (`ARTICLE > CLAUSE`, plus root `PREAMBLE`, `PARAGRAPH`, `SIGNATURE`, `TABLE`) preserved cleanly without breaking `CompactDocument.check_tree`.
4. Explicit `paragraph_boundaries` on `CompactNode` (capped at 256 per node) and wrap-invariant **internal** sentence segmentation (NOT serialized to JSON, avoiding 8 MiB `MAX_COMPACT_BYTES` bloat — `M4-4`).
5. Conservative `table_grid` metadata stored on the **owning node** (`TABLE`, `ARTICLE`, or `CLAUSE`) with explicit refusal rules for irregular, two-column signature, and bilingual parallel layouts (`M4-2`, `M4-5`).
6. Strict separation between lossless `own_text` and normalized matching text (`content_key`).

---

## 2. Sub-Task P1.a — Boundary Recognition & Inline Title Split (`app/parsers/contract_parser.py`)

### 2.1 Missing-Space Numbered Clause Grammar (`P1-NOSPACE`, Resolves `M4-5`)
- `SIMPLE_CLAUSE`: `^(?P<number>[0-9]+)(?P<delim>[.)])(?P<sep>[ \t]*)(?P<body>\S.*)$`
- `DOTTED_CLAUSE`: `^(?P<prefix>[0-9]+)\.(?P<number>[0-9]+)(?![0-9]|\.[0-9])(?P<delim>\.?)(?P<sep>[ \t]*)(?P<body>\S.*)$`
- **Strict guard when `sep == ""` (zero whitespace after delimiter):**
  1. For `DOTTED_CLAUSE`, a trailing `.` or `)` delimiter MUST be present (`2.75`, `1.2abc` rejected).
  2. `body[0]` MUST be an uppercase Unicode letter (`body[0].isalpha() and body[0].isupper()`), guaranteeing `2.75`, `07.11.2034`, `6.240.000` NEVER match.
  3. Reject currency / unit starts: `CURRENCY_START` explicitly includes `USD`, `VND`, `VNĐ`, `VNÐ` (U+00D0), `EUR`, `JPY`, `GBP`, `AUD`, `SGD`, `CNY`, `RMB`, `Đồng`, `đồng`, `%` (`M4-5`: `1.JPY`, `2.Đồng`, `3.VNÐ` rejected!).
  4. Reject standalone file-extension / ASCII acronym tokens: if `sep == ""` and `body` starts with an ASCII all-caps extension token (`PDF`, `DOC`, `DOCX`, `XLS`, `XLSX`, `JPG`, `PNG`, `TXT`, `XML`, `CSV`, `ZIP`) immediately followed by end-of-string, whitespace, or punctuation, reject cleanly.
  5. Require `has_boundary(previous)` (same boundary gate as spaced clauses).
- **Sync `similarity.body_start()`:** Add unit test confirming `body_start("2.Tên người nhận", "2") == (2, None)` and `body_start("1.2.Nội dung", "1.2") == (4, None)`.
- **ReDoS fix (`known-issues.md:49`):** Replace `DELIMITED_REST` with possessive / non-backtracking regex `^[ \t]*+[.:\-–—][ \t]*+(?P<title>.*)$` (or linear strip helper if Python `< 3.11`; repo uses Python 3.11+ which supports `*+`).

### 2.2 Inline Heading vs. Long Body Separation with `has_inline_body` Flag (Resolves `M4-3`, `M3-4`, `C-3`)
- In `read_heading()` (`contract_parser.py:69-79`), return an explicit boolean `has_inline_body`:
  - **Case 1 (No inline tail after `Điều N.`):** `title = None`, `has_inline_body = False` -> `expecting_title = True` (existing 2-line title behavior unchanged!).
  - **Case 2 (Concise inline title `len(tail) <= 120` with no mid-tail sentence break):** `title = tail`, `has_inline_body = False`.
  - **Case 3 (Concise heading + delimiter + body, e.g. `Điều 1. Thanh toán: Bên mua...` with heading `<= 80` chars):** `title = heading_part`, `has_inline_body = True`.
  - **Case 4 (Long inline prose body `len(tail) > 120` with no concise heading delimiter, e.g. `dev_long_inline` / `F-22`):** `title = None`, `has_inline_body = True`!
- Update `contract_parser.py:279`:
  `expecting_title = (article_heading["title"] is None and not article_heading["has_inline_body"])`!
- **Result (`M4-3`):** Long inline articles NEVER emit a false `ARTICLE_TITLE_UNRESOLVED` warning, NEVER swallow a following ALL-CAPS line as a title, and preserve 100% of `own_text` verbatim!

---

## 3. Sub-Task P1.b — Unified Spans, Geometry, Paragraph Boundaries & Owning-Node `table_grid`

### 3.1 Additive Fields on `CompactNode` (`b3-v2`, Omitted When Null/Empty on Wire)
Per `SHARED-DATA-MODEL.md §2.3`:
```python
class LayoutBBox(CompactModel):
    page: int = Field(ge=1)
    x0: float = Field(allow_inf_nan=False)
    top: float = Field(allow_inf_nan=False)
    x1: float = Field(allow_inf_nan=False)
    bottom: float = Field(allow_inf_nan=False)


class TableGridCell(CompactModel):
    col_index: Offset
    span: Span              # exact char span inside owning node.own_text
    text: str               # own_text[span.start:span.end]


class TableGridRow(CompactModel):
    row_index: Offset
    span: Span              # exact char span of full row line inside owning node.own_text
    cells: list[TableGridCell] = Field(min_length=2)


class TableGrid(CompactModel):
    delimiter: Literal["PIPE", "TAB", "PDF_GEOMETRY"]
    span: Span              # exact span covering all table rows inside owning node.own_text
    col_count: int = Field(ge=2)
    rows: list[TableGridRow] = Field(min_length=2)
```
Additive optional fields on `CompactNode`:
- `number_span: Span | None = None` (from M2; strictly inside `[0, body_offset)`).
- `label_span: Span | None = None` (entire label prefix inside `[0, body_offset)`; invariant: when both non-null, `label_span.start <= number_span.start < number_span.end <= label_span.end`).
- `heading_span: Span | None = None` (exact span of `title` inside `own_text`).
  - **Normalized Invariant (Resolves `M4-1`):** `layout_cleaner.recognition_text(own_text[heading_span.start:heading_span.end]).strip() == title`! Handles NBSP (`\u00a0`), BOM (`\ufeff`), and internal whitespace normalization identically to title extraction — never crashes HTTP 500 on PDF NBSP titles!
- `body_span: Span | None = None` (**single canonical definition**, resolves `M4-5`): `Span(start=body_offset, end=len(own_text))` when `body_offset < len(own_text)` else `None`.
- `layout_bbox: LayoutBBox | None = None` (union of `line_boxes` on the node's primary/first page when PDF geometry is available without `LINE_GEOMETRY_UNAVAILABLE`; `None` for plain text — resolves `M4-5`).
- `paragraph_boundaries: list[Offset] = Field(default_factory=list, max_length=256)` (strictly increasing char offsets inside `[body_offset, len(own_text))` marking blank-line or explicit visual paragraph starts — resolves `M4-5`).
- `table_grid: TableGrid | None = None` (structured rectangular table metadata stored directly on the **owning node**!).

### 3.2 Wrap-Invariant Internal Sentence Segmentation (Resolves `M4-4`)
- Provide pure linear helper `segment_sentences(text: str, start: int = 0) -> list[tuple[int, int]]` inside `app/parsers/sentence_splitter.py` (used internally by M5/M7; **NOT** serialized into `CompactNode` JSON so 500 KB documents add 0 JSON bytes toward `MAX_COMPACT_BYTES`!).
- **Line-wrap invariance:** Physical single newlines `"\n"` inside a paragraph are treated as **spaces**, NOT sentence terminators! Paragraph breaks (`"\n\n"` or `"\n \n"`) DO terminate sentences.
- **Terminators:** `.`, `!`, `?`, `…` followed by whitespace/end, **excluding**:
  - Numeric decimals (`\d\.\d`) and dotted dates (`\d{1,2}\.\d{1,2}\.\d{2,4}`).
  - Vietnamese/legal abbreviations (`TP.`, `TNHH.`, `CP.`, `Mr.`, `Ms.`, `Mrs.`, `Dr.`, `Stt.`, `STT.`, `Số.`, `v.v.`, `QĐ.`, `NĐ.`, `TT.`, `BLDS.`).
  - Leading clause labels (`^\s*\d+\.`) ONLY at the start of a line/segment — NOT mid-sentence citations like `"… Điều 5. Bên B phải …"` (fixes `M4-4` over-suppression!).

### 3.3 Owning-Node Conservative Table Detection & Explicit Refusal Rules (Resolves `M4-2`, `M4-5`)
- **Tree integrity preserved (`M4-2`):** Do NOT create nested `TABLE` children under `ARTICLE` or `CLAUSE` (which would violate `CompactDocument.check_tree` `alignment.py:123-129` and split `own_text` ownership!).
  - Standalone root-level tables remain `node_type = "TABLE"` with `parent_id = None` and populate `node.table_grid`.
  - Rectangular table regions inside an `ARTICLE` or `CLAUSE` (e.g., `dev_table_reorder`) keep 100% of their lines in the owning `ARTICLE`/`CLAUSE`'s `own_text` AND populate `node.table_grid` with exact `Span` offsets into `own_text`!
  - Validator in `CompactNode.check_mapping` (`b3-v2`): every `row.span` and `cell.span` lies strictly within `table_grid.span` inside `[0, len(own_text))`, `len(row.cells) == table_grid.col_count`, and `cell.text == own_text[cell.span.start:cell.span.end]`.
- **Explicit refusal rules (`M4-5` — set `table_grid = None`, never guess):**
  1. Non-uniform column count across contiguous candidate rows (`min_cols != max_cols` or `< 2` rows or `< 2` cols).
  2. **Two-column signature block refusal:** If `col_count == 2` and any row matches signature cues (`ĐẠI DIỆN BÊN`, `BÊN A`, `BÊN B`, `Ký, ghi rõ họ tên`, `Giám đốc`, `Tổng Giám đốc`) without a tabular data header, refuse `table_grid`.
  3. **Bilingual parallel-prose refusal:** If `col_count == 2`, there is no short header row (Row 0 cell lengths `> 40` chars), and median cell length exceeds `60` chars with mixed Vietnamese-diacritic / pure-ASCII-English column contrast, refuse `table_grid`.

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_unified_document.py`:**
   - `dev_heading_no_space` (`structure_ok: true`), `dev_numeric_non_headings` (`structure_ok: true`), `1.JPY`, `2.Đồng`, `3.VNÐ`, `1.PDF` rejected (`M4-5`).
   - NBSP (`\u00a0`) and BOM (`\ufeff`) inside and around article titles pass `heading_span` validation cleanly (`M4-1`).
   - Table at root, inside `ARTICLE` (`dev_table_reorder`), inside `CLAUSE`, and between clauses all pass `CompactDocument.check_tree` and `table_grid` span invariants; two-column signature and bilingual parallel prose refuse `table_grid` safely (`M4-2`, `M4-5`).
   - Long inline article (`> 120` chars) followed by an ALL-CAPS line emits ZERO `ARTICLE_TITLE_UNRESOLVED` warning and does NOT swallow the next line (`M4-3`).
   - Sentence splitter wrap-invariance test (wrapped PDF lines produce identical logical sentences to unwrapped text), `"… Điều 5. Bên B …"` splits properly, and near-500 KB document stays well below `MAX_COMPACT_BYTES` (`M4-4`).
   - PDF fixture populates `layout_bbox` and `paragraph_boundaries` cleanly (`M4-5`).
   - Safety-net invariant (`C-2`): `2.Tên` missing-space clause with unexplained number/negation change triggers `needs_review=True`.
2. Full backend pytest + `14/14` Phase A compat + `27/27` benchmark harness (`--repeat 3`) + Claude Gate 6 `APPROVED`.
