# Technical Specification — Milestone 4 (Phase 1): Unified Document Representation (`P1.a` + `P1.b`)

- **Phase:** AEDD Phase 1 (depends on P0.4; independent of P2.a, prerequisite for Phase 3–6)
- **Resolves:** `P1-NOSPACE` (`2.Tên` without space), `dev_heading_no_space` (`structure_ok: false → true`), inline title vs body separation, unified source/label/heading/body/sentence/table spans
- **Author:** Antigravity (Master Orchestrator)
- **Status:** READY FOR CLAUDE CODE DESIGN CHALLENGE → CODEX IMPLEMENTATION

---

## 1. Scope & Requirements (from Original AEDD Master Prompt §7 Phase 1)

Preserve without loss or corrupted source mapping:
1. Raw text, physical lines, page index, bounding box (when available from PDF geometry).
2. Disjoint/ordered `source_spans`, `label_span`, `heading_span`, `body_span`.
3. Parent–child hierarchy (`ARTICLE > CLAUSE`, plus root blocks `PREAMBLE`, `PARAGRAPH`, `SIGNATURE`, `TABLE`).
4. Paragraph and sentence boundaries (`sentence_spans`).
5. Conservative `TABLE` region, row, and cell metadata when reliably recognized (never guessing broken layouts).
6. Strict separation between raw/clean source text and normalized matching text (`content_key`).
7. General handling of:
   - Headings missing whitespace (`2.Tên người nhận`, `1.2.Nội dung`, `Điều 1.Nội dung`) without false-splitting decimals (`2.75 milimét`), dates (`07.11.2034`), or grouped numbers (`6.240.000 đồng`).
   - Inline heading concatenated with body text (`Điều 1. Quyền và nghĩa vụ: Bên A...` vs `Điều 1. <long prose sentence>`).
   - Line-wrapped and page-broken clauses/paragraphs.
   - Inconsistent numbering (preserving warnings without dropping content).

---

## 2. Sub-Task P1.a — Boundary Recognition (`app/parsers/contract_parser.py`)

### 2.1 Missing-Space Numbered Clause Grammar (`P1-NOSPACE`)

Current `SIMPLE_CLAUSE` (`contract_parser.py:23`) and `DOTTED_CLAUSE` (`contract_parser.py:24`) require `[ \t]+` after `.` or `)`.

- **Revised deterministic grammar:**
  - `SIMPLE_CLAUSE`: `^(?P<number>[0-9]+)(?P<delim>[.)])(?P<sep>[ \t]*)(?P<body>\S.*)$`
  - `DOTTED_CLAUSE`: `^(?P<prefix>[0-9]+)\.(?P<number>[0-9]+)(?![0-9]|\.[0-9])(?P<delim>\.?)(?P<sep>[ \t]*)(?P<body>\S.*)$`
  - **Strict guard when `sep == ""` (zero whitespace after delimiter):**
    1. For `DOTTED_CLAUSE`, a trailing `.` or `)` delimiter MUST be present if `sep == ""` (so `2.75` or `1.2abc` is rejected immediately).
    2. `body[0]` (after `lstrip(OPENING_MARKS)` ONLY when `sep != ""`; when `sep == ""`, check `match["body"][0]` directly!) MUST be an uppercase Unicode letter (`body[0].isalpha() and body[0].isupper()`).
    3. Reject if `CURRENCY_START.match(body)` (e.g. `1.USD`, `2.VND`, `3.EUR`, `4.%`) or common file/domain/unit tokens (`2.PDF`, `1.DOCX`).
    4. Require `has_boundary(previous)` (same boundary gate as spaced clauses).
    5. Verify `not body.startswith(("0", "1", "2", "3", "4", "5", "6", "7", "8", "9"))` (redundant with `isalpha()`, guarantees `2.75`, `07.11.2034`, `6.240.000` NEVER match!).
- **Proof of safety on numeric non-headings:**
  - `2.75 milimét`: `body[0] = '7'` → `isalpha()` is `False` → REJECTED.
  - `07.11.2034`: `body[0] = '1'` → REJECTED.
  - `6.240.000 đồng`: `body[0] = '2'` → REJECTED.
  - `2.Tên người nhận`: `number = '2'`, `delim = '.'`, `sep = ''`, `body = 'Tên người nhận'`, `'T'.isalpha() and 'T'.isupper()` is `True`, `has_boundary(previous)` is `True` → ACCEPTED as `CLAUSE`, `number_label = "2"`!
- **Sync `similarity.body_start()`:** Ensure `body_start("2.Tên người nhận", "2")` returns offset `2` (`"Tên người nhận"`), NOT `0` (`LABEL_NOT_AT_START`)! Verify current regex at `similarity.py:21`: `r"(?![\w]|\.\d)\s*(?:[.):–—-]\s*)?"` — on `"2.Tên"`, `2` is followed by `.` (not `\w` and not `\.\d`), then `\.` consumes `.`, returning index `2`! Add explicit unit test verifying `body_start("2.Tên người nhận", "2") == (2, None)`!
- **Sync `ARTICLE` missing-space delimited heading (`Điều 1.Tên`):** Already matched by `ARTICLE` (`^(?P<word>Điều|ĐIỀU)[ \t]+(?P<number>...)(?!\w|\.[0-9])(?P<rest>.*)$`) + `DELIMITED_REST` (`^[ \t]*[.:\-–—][ \t]*(?P<title>.*)$`) — fix `DELIMITED_REST` quadratic backtracking (`known-issues.md:49`) using possessive quantifiers `^[ \t]*+[.:\-–—][ \t]*+(?P<title>.*)$`!

### 2.2 Inline Heading vs. Long Body Separation

- For delimited inline `ARTICLE` (`Điều 1. <rest>`):
  - If `len(tail) <= 120` and single-line title (no mid-string sentence-ending `". "` followed by body prose): `title = tail`.
  - If `tail` contains a concise heading followed by `:` / `. ` / `—` before a longer body (e.g., `Điều 1. Thanh toán: Bên mua thanh toán...` where heading $\le 80$ chars): `title = heading_part`, `heading_span` covers heading, `body_span` covers body; `own_text` remains 100% verbatim!
  - If `len(tail) > 120` with no concise heading delimiter (e.g., `dev_long_inline` / `F-22`): `title = None` (full prose body starts after `Điều 1.`), eliminating quadratic `title_work` while preserving 100% of `own_text`!

---

## 3. Sub-Task P1.b — Unified Spans & Structure Metadata (`app/parsers/`, `app/engines/compact_alignment.py`, `app/schemas/alignment.py`)

### 3.1 Additive Fields on `CompactNode` (Backward-Compatible Optional/Defaulted)

```python
label_span: Span | None = None      # Exact span of number_label inside own_text[:body_offset]
heading_span: Span | None = None    # Exact span of title inside own_text (if title is present)
body_span: Span | None = None       # Exact span of body text [body_offset, len(own_text)) (or after heading if separate)
sentence_spans: list[Span] = Field(default_factory=list)  # Ordered, disjoint sentence spans in own_text
```

- **Mathematical Invariants (validated in `CompactNode.check_mapping`):**
  1. If `label_span is not None`: `0 <= label_span.start < label_span.end <= body_offset`.
  2. If `heading_span is not None`: `body_offset <= heading_span.start < heading_span.end <= len(own_text)` and `own_text[heading_span.start:heading_span.end].strip() == title` (when inline or 2nd-line title).
  3. If `body_span is not None`: `0 <= body_span.start <= body_span.end <= len(own_text)`.
  4. `sentence_spans`: strictly ordered non-overlapping spans inside `[body_offset, len(own_text))`; every non-whitespace body character is covered by at least one sentence span (no dropped text!).
  5. Deterministic Vietnamese sentence splitter ($O(N)$ linear scan, zero ReDoS): splits on `[.!?…](?=\s+|$)` or `\n` EXCEPT after numeric decimals (`\d\.\d`), dates (`\d{1,2}\.\d{1,2}\.\d{2,4}`), clause labels (`\d+\.`), and Vietnamese abbreviations (`TP.`, `TNHH.`, `CP.`, `Mr.`, `Ms.`, `Stt.`, `Số.`).
  6. Raw text & physical line ledger (`source_segments`) remain 100% lossless (`raw_offsets_exact` preserved; `content_key` strictly separated from `own_text`).

### 3.2 Conservative Table Region Recognition (Groundwork for Phase 3 & Phase 6)

- Detect contiguous runs of $\ge 2$ lines inside an article/root with consistent column structure:
  - Pipe-delimited (`|` with identical column count $\ge 2$ across $\ge 2$ consecutive lines, e.g., `dev_table_reorder`), OR
  - Tab-delimited (`\t` with consistent column count $\ge 2$), OR
  - PDF multi-column geometry (when `bbox` available and column x-intervals are consistently separated across $\ge 2$ rows).
- Emit node with `node_type = "TABLE"` (already a valid `Kind` in `alignment.py:14` and `review_priority.py:42`!) plus optional structured `table_grid` metadata (`rows`, `cells`, each with exact `own_text` span) ONLY when rectangular integrity holds; irregular layouts fall back to ordinary text/clause lines with warning, never guessing cells!

---

## 4. Complexity, Failure Modes & Acceptance Criteria

- **Time / Space:** Strictly $O(N)$ linear in total document characters and lines. Zero backtracking regexes.
- **Acceptance Criteria:**
  1. `dev_heading_no_space`: `structure_ok` flips `false → true` (`[ARTICLE Điều 1, CLAUSE 1, CLAUSE 2]`).
  2. `dev_numeric_non_headings`: `structure_ok` stays `true` (`[ARTICLE Điều 1, CLAUSE 1]`).
  3. `dev_long_inline`: parses cleanly with zero budget blowup and exact `body_span`.
  4. Every `CompactNode` passes strict span/coverage invariants across all 27 dev cases + all publication fixtures + full backend suite.
  5. Zero regression in `check_phase_a_compat` (14/14) and existing structure evaluation metrics (`tests/test_contract_parser.py`, `tests/test_structure_metrics.py`).
