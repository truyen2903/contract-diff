# Technical Specification — Milestone 4 (`P1`, Revision 4): Unified Document Representation

- **Revision ID:** `rev4`
- **Previous Revision:** `.orchestration/specs/snapshots/rev3/M4-Phase1-unified-doc-spec.md` (`a9e36a1ce070`) + `.orchestration/specs/snapshots/rev2/M4-Phase1-unified-doc-spec.md` (`917a04034564`)
- **Depends On:** `M3` (`M3-ALIGN`)
- **Shared Contract:** Conforms verbatim to `.orchestration/specs/SHARED-DATA-MODEL.md` (Revision 4: `LayoutBBox`, span-only `TableGridCell`/`TableGridRow`/`TableGrid`, optional additive `b3-v2` fields per `SDM-4`)
- **Author:** Antigravity (Master Orchestrator) — 100% Self-Contained Revision 4
- **Approval Status:** `RESOLVED_PENDING_REVIEW` (delta re-review by Claude Code)
- **Change Log (Rev 3 → Rev 4):**
  - Resolves **`R3-X1` (HIGH)**: Restored 100% of dropped Revision 2 specifications verbatim — full `P1-NOSPACE` grammar, currency/extension/ReDoS guards, `PIPE`/`TAB`/`PDF_GEOMETRY` grid detection rules, exact 2-column signature & bilingual parallel-prose refusal thresholds, and complete test matrix (zero dangling `"Identical to Revision 2"` references!).
  - Resolves **`N-M4-1`**: Rule 2 inline heading `". "` delimiter now explicitly excludes the shared case-insensitive abbreviation set (`_VI_ABBREVIATIONS`, e.g., `Q.`, `TP.`, `Tp.`, `P.`, `TNHH.`) so `"Điều 1. Chi nhánh tại Q. Bình Thạnh..."` never truncates at `Q.`!
  - Resolves **`N-M4-2`**: Explicitly documents page-break boundary limitation (same-page `line_index` gap + vertical gap only; page breaks without extra spacing are not fabricated into paragraph splits) AND wires `paragraph_boundaries` explicitly into `change_guard` modal adjacency in M4 (closing `H6-7` cleanly for same-page blank-line paragraphs!).
- **Preserved Already-CLOSED Items from Rev 3:** `M4-1` (`line_index`-gap + PDF vertical-gap `paragraph_boundaries` before blank-line filter), `M4-2` (span-only `TableGridCell` + `MAX_PARSE_TABLE_CELLS = 4_000` cap), `M4-3` (strictly ordered 4-rule heading precedence + `table_grids: list[TableGrid]`), NBSP/BOM `heading_span`, `has_inline_body`.

---

## 1. Sub-Task P1.a — Missing-Space Boundary Recognition & Deterministic Inline Heading Split (`app/parsers/contract_parser.py`)

### 1.1 Missing-Space Numbered Clause Grammar (`P1-NOSPACE` — Complete Self-Contained Rules)
- `SIMPLE_CLAUSE`: `^(?P<number>[0-9]+)(?P<delim>[.)])(?P<sep>[ \t]*)(?P<body>\S.*)$`
- `DOTTED_CLAUSE`: `^(?P<prefix>[0-9]+)\.(?P<number>[0-9]+)(?![0-9]|\.[0-9])(?P<delim>\.?)(?P<sep>[ \t]*)(?P<body>\S.*)$`
- **Strict guard when `sep == ""` (zero whitespace after delimiter):**
  1. For `DOTTED_CLAUSE`, a trailing `.` or `)` delimiter MUST be present (`2.75`, `1.2abc` rejected).
  2. `body[0]` MUST be an uppercase Unicode letter (`body[0].isalpha() and body[0].isupper()`), guaranteeing `2.75`, `07.11.2034`, `6.240.000` NEVER match.
  3. Reject currency / unit starts: `CURRENCY_START` explicitly includes `USD`, `VND`, `VNĐ`, `VNÐ` (U+00D0), `EUR`, `JPY`, `GBP`, `AUD`, `SGD`, `CNY`, `RMB`, `Đồng`, `đồng`, `%` (rejecting `1.JPY`, `2.Đồng`, `3.VNÐ`!).
  4. Reject standalone file-extension / ASCII acronym tokens: if `sep == ""` and `body` starts with an ASCII all-caps extension token (`PDF`, `DOC`, `DOCX`, `XLS`, `XLSX`, `JPG`, `PNG`, `TXT`, `XML`, `CSV`, `ZIP`) immediately followed by end-of-string, whitespace, or punctuation, reject cleanly.
  5. Require `has_boundary(previous)` (same boundary gate as spaced clauses).
- **Sync `similarity.body_start()`:** Confirm `body_start("2.Tên người nhận", "2") == (2, None)` and `body_start("1.2.Nội dung", "1.2") == (4, None)`.
- **ReDoS fix (`known-issues.md:49`):** Replace `DELIMITED_REST` with possessive non-backtracking regex `^[ \t]*+[.:\-–—][ \t]*+(?P<title>.*)$` (Python 3.11+ possessive quantifiers).

### 1.2 Strictly Ordered 4-Rule Inline Article Heading Precedence with `has_inline_body` (`M4-3`, `N-M4-1`)
Evaluate `read_heading()` on `Điều N.<tail>` in **exact top-down precedence**:
1. **Rule 1 (Empty tail):** `tail == ""` → `title = None, has_inline_body = False` (`expecting_title = True`, classic 2-line title).
2. **Rule 2 (Concise heading + explicit body delimiter, abbreviation-safe `N-M4-1`):**
   Scan `tail` left-to-right for the first delimiter in `{": ", " — ", " – ", ". "}` where:
   - `1 <= len(head.strip()) <= 80`, AND
   - trailing body `len(body.strip()) >= 10`, AND
   - for delimiter `". "`, the word ending right before `.` is **NOT** a decimal digit AND **NOT** in the shared case-insensitive `_VI_ABBREVIATIONS` set (`tp.`, `q.`, `p.`, `tnhh.`, `cp.`, `v.v.`, `stt.`, `số.`, `mr.`, `ms.`, `mrs.`, `dr.`, `qđ.`, `nđ.`, `tt.`, `blds.`)!
   - If matched → `title = head.strip(), has_inline_body = True`!
   - *(Checks: `"Điều 1. Thanh toán: Bên mua thanh toán trong 30 ngày"` → Rule 2, `title="Thanh toán"`; `"Điều 1. Chi nhánh tại Q. Bình Thạnh TP. HCM"` → `Q.` excluded from Rule 2 → falls to Rule 3, keeps whole title!)*
3. **Rule 3 (Concise standalone title):** Else if `len(tail) <= 120` → `title = tail, has_inline_body = False` (e.g., `"Điều 1. Thanh toán: 30 ngày"` has trailing `"30 ngày"` len `7 < 10` → matches Rule 3 deterministically!).
4. **Rule 4 (Long inline prose body):** Else (`len(tail) > 120`, e.g., `dev_long_inline` / `F-22`) → `title = None, has_inline_body = True`.
- Update `contract_parser.py:279`: `expecting_title = (article_heading["title"] is None and not article_heading["has_inline_body"])` → zero false `ARTICLE_TITLE_UNRESOLVED`, never swallows following ALL-CAPS line!

---

## 2. Sub-Task P1.b — Unified Spans, Pre-Filter `paragraph_boundaries` & Internal Sentence Splitter (`M4-1`, `N-M4-2`)

### 2.1 Additive Optional Fields on `CompactNode` (`SHARED-DATA-MODEL.md` Rev 4 §1.1)
- `number_span: Span | None = None` (from M2; inside `[0, body_offset)`).
- `label_span: Span | None = None` (entire label prefix inside `[0, body_offset)`; when both non-null: `label_span.start <= number_span.start < number_span.end <= label_span.end`).
- `heading_span: Span | None = None` (exact span of `title` inside `own_text`; normalized invariant: `layout_cleaner.recognition_text(own_text[heading_span.start:heading_span.end]).strip() == title`, NBSP `\u00a0` & BOM `\ufeff` safe!).
- `body_span: Span | None = None` (single canonical definition: `Span(start=body_offset, end=len(own_text))` when `body_offset < len(own_text)` else `None`).
- `layout_bbox: LayoutBBox | None = None` (union of `line_boxes` on node's primary/first page when PDF geometry available without `LINE_GEOMETRY_UNAVAILABLE`; `None` for plain text).
- `paragraph_boundaries: list[Offset] = Field(default_factory=list, max_length=256)` (strictly increasing offsets in `[body_offset, len(own_text))`, omitted when empty).
- `table_grids: list[TableGrid] = Field(default_factory=list)` (disjoint span-only grids inside `own_text`, omitted when empty).

### 2.2 True Pre-Filter `line_index`-Gap Paragraph Boundaries (`M4-1`, `N-M4-2`, `H6-7`)
1. Because `contract_parser.py:395` filters blank lines before joining `own_text`, `finalize_node()` walks consecutive surviving lines `prev_line, cur_line` in `node["_lines"]` (each carrying its original 0-based `line_index`, `page_number`, and optional PDF `bbox` from `layout_cleaner.build_lines` BEFORE filtering!):
   - Record `cur_line`'s start offset in `own_text` into `paragraph_boundaries` whenever:
     - `cur_line["page_number"] == prev_line["page_number"]` AND `cur_line["line_index"] > prev_line["line_index"] + 1` (at least one blank or masked separator line existed between them), **OR**
     - Same-page PDF geometry is available (`prev_line.get("bbox")` and `cur_line.get("bbox")`) AND vertical gap `cur_box["top"] - prev_box["bottom"] > 1.5 * median_line_height`.
   - **Documented boundary (`N-M4-2`):** Paragraph breaks coinciding exactly with a PDF page break are not inferred without same-page gap cues (disclosed in `known-issues.md`).
2. **H6-7 Direct Wiring (`N-M4-2`):** Pass `paragraph_boundaries` (optional default `()`) into `change_guard._adjacent()` (via `compact_alignment.py`) so a recorded paragraph boundary strictly breaks modal-tail adjacency across filtered blank lines!
3. **Internal Wrap-Invariant Sentence Splitter (`app/parsers/sentence_splitter.py`):**
   - Pure linear helper `segment_sentences(own_text, body_offset, paragraph_boundaries) -> list[tuple[int, int]]` (NOT serialized to JSON — 0 wire bytes!).
   - Treats physical `"\n"` inside a paragraph as whitespace; breaks at `paragraph_boundaries` and true terminators (`.`, `!`, `?`, `…` excluding decimals, dates, case-insensitive `_VI_ABBREVIATIONS`, and line-start clause labels — NOT mid-sentence `"… Điều 5. Bên B …"`!).

---

## 3. Owning-Node Conservative Table Grid Detection & Explicit Refusal Rules (`M4-2`, `M4-3`, `R3-X1` Restored)

### 3.1 Exact Grid Detection Rules (`PIPE`, `TAB`, `PDF_GEOMETRY`)
Scan contiguous non-empty lines inside each `TABLE`, `ARTICLE`, or `CLAUSE` node (preserving 2-level `CompactDocument.check_tree` — NEVER creating nested `TABLE` children under `ARTICLE`/`CLAUSE`!):
1. **`PIPE` delimiter:** A contiguous run of `>= 2` lines where every line contains `>= 1` unescaped `|` character (after stripping optional leading/trailing `|` border pipes and skipping Markdown separator rows matching `^[\s|:-]+$`), yielding uniform column count `C >= 2` across every data row! Each cell `Span(start, end)` maps the exact trimmed cell text inside `own_text` (allowing `start == end` for an empty cell per `SHARED-DATA-MODEL.md` Rev 4 `N-SDM-1`!).
2. **`TAB` delimiter:** A contiguous run of `>= 2` lines (not already claimed by `PIPE`) where every line contains `>= 1` `"\t"` character yielding uniform column count `C >= 2`.
3. **`PDF_GEOMETRY` delimiter:** On `PDF_DIGITAL` pages with available `line_boxes` / word x-coordinates (not already claimed by `PIPE`/`TAB`), a contiguous run of `>= 2` lines where every line splits cleanly into `C >= 2` horizontally separated column clusters (`gap >= 2.0 * median_space_width`) aligned consistently within `±6 pt` across all rows in the run!
4. **Multiple tables per node (`M4-3`):** Non-overlapping qualifying runs inside one `ARTICLE` / `CLAUSE` each append a `TableGrid` to `node.table_grids` in ascending `span.start` order (validator enforces pairwise disjointness and `row.span`/`cell.span` containment inside `grid.span`!).

### 3.2 Parser-Time Cell Cap & Explicit Refusal Rules (`M4-2` & `R3-X1` Restored)
1. **Parser-time cap (`MAX_PARSE_TABLE_CELLS = 4_000` per document):** Track cumulative parsed cells across all `table_grids` in the document. If adding a grid would exceed `MAX_PARSE_TABLE_CELLS`, omit that oversized grid from `node.table_grids` and attach `TABLE_GRID_TOO_LARGE` + `TABLE_REQUIRES_MANUAL_REVIEW` (`needs_review = True`) on the owning node!
2. **Explicit refusal rules (omit candidate grid cleanly — never guess!):**
   - Non-uniform column count (`min_cols != max_cols`) or `< 2` rows or `< 2` cols.
   - **Two-column signature block refusal:** If `col_count == 2` and any row matches signature cues (`ĐẠI DIỆN BÊN`, `BÊN A`, `BÊN B`, `Ký, ghi rõ họ tên`, `Giám đốc`, `Tổng Giám đốc`, case-insensitive) without a tabular data header row, refuse `TableGrid`.
   - **Bilingual parallel-prose refusal:** If `col_count == 2`, Row 0 has no short header cell (max Row 0 cell length `> 40` chars), AND median cell length exceeds `60` chars with mixed Vietnamese-diacritic vs pure-ASCII-English column contrast, refuse `TableGrid`.

---

## 4. Verification & Acceptance Criteria
1. **`tests/test_unified_document.py`:**
   - `dev_heading_no_space` & `dev_numeric_non_headings` `structure_ok=True`; `1.JPY`, `2.Đồng`, `3.VNÐ`, `1.PDF` rejected; `body_start("2.Tên...", "2") == (2, None)`; `DELIMITED_REST` linear on adversarial spaces.
   - Heading precedence: `Điều 1. Thanh toán: 30 ngày` (Rule 3) vs `Điều 1. Thanh toán: Bên mua thanh toán trong 30 ngày` (Rule 2) vs `Điều 1. Chi nhánh tại Q. Bình Thạnh TP. HCM` (abbreviation excluded from Rule 2 → Rule 3, `N-M4-1`!) vs `> 120` char inline body (Rule 4, zero `ARTICLE_TITLE_UNRESOLVED`).
   - NBSP/BOM `heading_span` validation; blank-line `paragraph_boundaries` on plain text AND PDF vertical gap + `H6-7` blank-line modal break test (`không\n\ncần → không\n\nxem` quiet when boundary recorded!).
   - `PIPE`, `TAB`, `PDF_GEOMETRY` grid detection; multi-table article (`len(node.table_grids) == 2`); near-500 KB dense table capped cleanly at `MAX_PARSE_TABLE_CELLS = 4_000` (`TABLE_GRID_TOO_LARGE`, HTTP 200, well under `8 MiB`); 2-col signature & bilingual parallel-prose refusal.
   - Wrap-invariant sentence splitter (`… Điều 5. Bên B …` splits properly); frozen M2 `b3-v2` fixture non-regression (`SDM-4`); `tests/test_safety_invariants.py` (`S1`–`S8`).
2. Full pytest + `14/14` Phase A compat + `27/27` harness + Gate 6 `APPROVED`.
