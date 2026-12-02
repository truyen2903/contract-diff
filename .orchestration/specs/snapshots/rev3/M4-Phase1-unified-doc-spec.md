# Technical Specification — Milestone 4 (`P1`, Revision 3): Unified Document Representation

- **Phase:** AEDD Phase 1 (depends on `M3`)
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 3; non-breaking additive `b3-v2` fields per `SDM-4`)
- **Already Verified Sound by Claude (DO NOT REWORK):** NBSP/BOM normalized `heading_span` (`M4-1`), `has_inline_body` (`M4-3`), owning-node tree preservation (`M4-2`), zero-space `2.Tên` currency/extension guards.
- **Revision 3 Fixes:** Resolves Claude Package #02 findings **`M4-1` (HIGH)**, **`M4-2` (HIGH)**, and **`M4-3` (MEDIUM)**
- **Author:** Antigravity (Master Orchestrator) — Revision 3
- **Status:** `RESOLVED_PENDING_REVIEW` (awaiting Claude Revision 3 Design Re-Challenge)

---

## 1. Boundary Recognition & Deterministic Heading Precedence (Resolves `M4-3`)

1. **Missing-space clause grammar (`P1-NOSPACE`):** Identical to Revision 2 (uppercase guard, `CURRENCY_START` incl. `JPY`, `VNÐ`, `VNĐ`, `Đồng`, file-extension guard, possessive `DELIMITED_REST`, `body_start` synced).
2. **Strictly Ordered Inline Article Heading Precedence (Eliminates Case 2 / Case 3 Overlap — Resolves `M4-3`):**
   Evaluate `read_heading()` on `Điều N.<tail>` in **exact top-down precedence**:
   - **Rule 1 (Empty tail):** `tail == ""` → `title = None, has_inline_body = False` (`expecting_title = True`, classic 2-line title).
   - **Rule 2 (Concise heading + explicit body delimiter):** If `tail` matches `^(?P<head>.{1,80}?)(?P<sep>:\s+|\s+[—–]\s+|\.\s+)(?P<body>\S.{9,})$` (explicit delimiter list `": "`, `" — "`, `" – "`, `". "` with heading `<= 80` chars AND trailing body `>= 10` chars — e.g. `Điều 1. Thanh toán: Bên mua thanh toán trong 30 ngày`!): → `title = head.strip(), has_inline_body = True`!
   - **Rule 3 (Concise standalone title):** Else if `len(tail) <= 120` → `title = tail, has_inline_body = False` (e.g., `Điều 1. Thanh toán: 30 ngày` has trailing `"30 ngày"` len 7 < 10 -> deterministically matches Rule 3 ONLY, zero overlap!).
   - **Rule 4 (Long inline prose body):** Else (`len(tail) > 120`, e.g. `dev_long_inline` / `F-22`) → `title = None, has_inline_body = True` (`expecting_title = False`, zero false `ARTICLE_TITLE_UNRESOLVED`!).

---

## 2. True `line_index`-Gap Paragraph Boundaries & Wrap-Invariant Sentence Splitting (Resolves `M4-1` HIGH)

- **Root cause (`M4-1`):** `contract_parser.py:395` filters blank lines (`line["text"].strip()`) before `finalize_node` joins lines with `"\n"`, so `own_text` never contains `"\n\n"`.
- **Exact Fix (`app/parsers/contract_parser.py`):**
  1. Each line in `layout["lines"]` (from `layout_cleaner.py`) already has its original 0-based `line_index` and `page_number` (plus `bbox` for PDFs) BEFORE blank-line filtering!
  2. Inside `finalize_node(node, ...)`, walk consecutive surviving lines `prev_line, cur_line` in `node["_lines"]` while building `own_text` offsets:
     - Record a true paragraph boundary at `cur_line`'s start offset inside `own_text` whenever:
       - `cur_line["page_number"] == prev_line["page_number"]` AND `cur_line["line_index"] > prev_line["line_index"] + 1` (at least one blank or masked separator line existed between them in the original source!), **OR**
       - PDF geometry is available (`prev_line.get("bbox")` and `cur_line.get("bbox")` on same page) AND vertical spacing `cur_box["top"] - prev_box["bottom"] > 1.5 * median_line_height`!
     - Store sorted strictly increasing offsets in `CompactNode.paragraph_boundaries` (capped at `256` per node, omitted when empty).
  3. **Internal Sentence Splitter (`app/parsers/sentence_splitter.py`):** Accepts `(own_text, body_offset, paragraph_boundaries)`. Treats physical `"\n"` inside a paragraph as whitespace (wrap-invariant!), breaks sentences strictly at `paragraph_boundaries` and true sentence terminators (`.`, `!`, `?`, `…` excluding decimals, dates, abbreviations `TP.`, `Q.`, `P.`, `TNHH.`, `CP.`, `v.v.`, `Stt.`, `Số.`, `Mr.`, `Ms.`, `QĐ.`, `NĐ.`, `TT.`, `BLDS.`, and line-start clause labels — NOT mid-sentence `"… Điều 5. Bên B …"`!). Sentence spans remain **internal** (zero JSON wire bloat!).
  4. **H6-7 Synergy:** `change_guard` remains compatible (`paragraph_boundaries` can be wired to break modal adjacency across blank-line paragraphs cleanly in M4!).

---

## 3. Span-Only Bounded `table_grids: list[TableGrid]` (Resolves `M4-2` HIGH & `M4-3` MEDIUM)

- **Root cause (`M4-2`):** Storing `TableGridCell.text` duplicated `own_text` and lacked a parser-time cell cap, so a 500 KB table with 125k 3-char cells could add ~10 MB JSON and trigger `RESULT_TOO_LARGE`!
- **Root cause (`M4-3`):** Scalar `table_grid` couldn't represent an `ARTICLE` containing two separate tables!
- **Exact Fix:**
  ```python
  class TableGridCell(CompactModel):
      col_index: Offset
      span: Span              # span ONLY — text read via own_text[span.start:span.end]! Zero text duplication!

  class TableGridRow(CompactModel):
      row_index: Offset
      span: Span
      cells: list[TableGridCell] = Field(min_length=2)

  class TableGrid(CompactModel):
      delimiter: Literal["PIPE", "TAB", "PDF_GEOMETRY"]
      span: Span
      col_count: int = Field(ge=2)
      rows: list[TableGridRow] = Field(min_length=2)
  ```
  - On `CompactNode`: `table_grids: list[TableGrid] = Field(default_factory=list)` (omitted when empty on wire; supports 1, 2, or more disjoint rectangular tables inside a single `ARTICLE`!).
  - **Parser-time cell cap (`MAX_PARSE_TABLE_CELLS = 4_000` per document):** Track total parsed table cells across all `table_grids`. If adding a candidate grid would exceed `MAX_PARSE_TABLE_CELLS`, set `table_grids` to omit that oversized grid and emit warning `TABLE_GRID_TOO_LARGE` + `TABLE_REQUIRES_MANUAL_REVIEW` (guarantees near-500 KB table documents NEVER overflow `MAX_COMPACT_BYTES = 8 MiB`!).
  - Retain explicit refusal rules for irregular column counts, 2-column signature blocks, and bilingual parallel prose.
  - Additive optional fields (`label_span`, `heading_span`, `body_span`, `layout_bbox`, `paragraph_boundaries`, `table_grids`) enforce their validators ONLY when present/non-empty (frozen M2 `b3-v2` fixture stays 100% valid per `SDM-4`!).

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_unified_document.py`:**
   - Blank-line paragraph recovery on BOTH plain text (`"Đoạn một\n\nĐoạn hai"`) and PDF vertical gap -> verifies exact `paragraph_boundaries` offsets even after blank-line filtering (`M4-1`).
   - Near-500 KB dense table document (e.g., 10,000 small cells) caps `table_grids` cleanly at `MAX_PARSE_TABLE_CELLS = 4_000`, stays well under `MAX_COMPACT_BYTES = 8 MiB`, returns HTTP 200 with `TABLE_GRID_TOO_LARGE` (`M4-2`).
   - Heading precedence test (`Điều 1. Thanh toán: 30 ngày` vs `Điều 1. Thanh toán: Bên mua thanh toán trong 30 ngày` vs `>120` char inline body) AND article with TWO disjoint tables (`len(node.table_grids) == 2`) (`M4-3`).
   - NBSP/BOM `heading_span`, `dev_heading_no_space`, `dev_numeric_non_headings`, `1.JPY`/`2.Đồng`/`3.VNÐ`, 2-col signature & bilingual refusal, wrap-invariant sentence splitting, frozen M2 `b3-v2` fixture non-regression (`SDM-4`), `tests/test_safety_invariants.py` (`X-1`).
2. Full pytest + `14/14` compat + `27/27` harness + Gate 6 `APPROVED`.
