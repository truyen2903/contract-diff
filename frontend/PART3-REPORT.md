# Part 3 Frontend Implementation Report (`aedd/api-additive`)

> Status note: Implementation and automated frontend verification only. **Not approved** for production or legal-advice use; awaits independent review and browser verification.

## 1. Summary of Changes

All edits are confined to `/home/truien/contract-diff-api/frontend`:

1. **Part (A) — Sided Pair-Upload Errors (`side: "old" | "new"`)**
   - `src/api.ts`: Extended `ApiError` and `UserFacingError` with optional `side?: 'old' | 'new'`. `parseResponse` extracts `body.side` only when `'old'` or `'new'` (ignoring absent or malformed values). `formatApiError(caught, pickedFiles)` formats sided errors as `"Phiên bản cũ (<tệp đã chọn>): ..."` or `"Phiên bản mới (<tệp đã chọn>): ..."` using the file selected in that slot, while preserving the exact existing generic message and zero filename-guessing heuristics when `side` is absent.
   - `src/components/ComparisonForm.tsx`, `src/components/ui.tsx`, `src/index.css`: Highlighted only the failing PDF drop slot (`.file-drop-error`, `data-side`, `data-invalid="true"`, `aria-invalid="true"`, `aria-describedby`) and cleared stale slot error state when the user replaces or clears that slot's file.

2. **Part (C) — Cross-Node Table Pairing (`TableDiffResult.new_node_id`)**
   - `src/types.ts`, `src/semanticStage.ts`, `src/tableDiff.ts`: Added `new_node_id?: string | null` on `TableDiffResult` and `resolveTableNewNode` / `resolveTableNewNodeId` so every table diff resolves its `new` grid strictly from `table.new_node_id` when present, falling back to `row.new_node_id` only when `table.new_node_id` is absent. When `table.new_node_id` names an unavailable node, resolution returns `null` rather than reading cells from another node's grid.
   - `src/components/TableDiffView.tsx`, `src/components/DiffPane.tsx`, `src/components/AnalysisPanel.tsx`, `src/components/StructuralTree.tsx`, `src/App.tsx`, `src/report.ts`:
     - Displayed `"Bảng đã chuyển sang <điều khoản>"` with a keyboard-accessible jump button (`"Đi tới <điều khoản>"`) on the source table card and `"Bảng chuyển đến từ <điều khoản>"` with a return jump button on the destination `DiffPane` (`side="new"`).
     - Included cross-node table target pages in `AnalysisPanel` page provenance.
     - Auto-expanded collapsed parent articles in `StructuralTree` and focused/scrolled the target tree item on jump while respecting `prefers-reduced-motion`.
     - Updated `buildHtmlReport` (`src/report.ts`) to resolve cross-node `new_node_id` grids and emit `#alignment-*` fragment jump links.

3. **Part (B) — Header-Only Column Pairing Warning (`COLUMN_ALIGNMENT_AMBIGUOUS`)**
   - `src/semanticStage.ts`, `src/tableDiff.ts`, `src/components/TableDiffView.tsx`, `src/report.ts`: Mapped `COLUMN_ALIGNMENT_AMBIGUOUS` to `"Ghép cột chỉ dựa vào tiêu đề, cần kiểm tra"` and rendered it next to the affected table (as well as in row/document review warnings) in both the UI and exported HTML report while keeping all cell-level `<del>`/`<ins>` diffs visible.

4. **Part (D) — Moved Text Cross-Links (`moved_text` & `TEXT_MOVED_ELSEWHERE`)**
   - `src/types.ts`, `src/semanticStage.ts`, `src/components/AnalysisPanel.tsx`, `src/report.ts`: Added `MovedTextLink` (`from_node_id`, `to_node_id`, `similarity`), mapped `TEXT_MOVED_ELSEWHERE` to `"Nội dung chuyển sang vị trí khác trong tài liệu"` (and `PROSE_TEXT_MODIFICATION` to `"Chỉnh sửa nội dung văn bản"`), and rendered `"Đã chuyển sang <điều khoản>"` on the source row and `"Chuyển đến từ <điều khoản>"` on the destination row with jump actions in both the UI and HTML export. Underlying `DELETED` / `ADDED` / `MODIFIED` categories, word diff highlights, and dynamically derived summary counts remain unchanged.

5. **Runtime Validation & Safe Escaping**
   - `src/api.ts`: Validated `warnings`, `review_reasons`, `table_diffs` (including `new_node_id`), and `moved_text` (`from_node_id`, `to_node_id`, finite `similarity` in `[0, 1]`), rejecting malformed shapes with `ApiError(..., 502, 'INVALID_RESPONSE')` while normalizing omitted fields for backward compatibility (`b3-v1` and `b3-v2`). Unknown warning codes pass validation and render as plain text in React and HTML-escaped text in `buildHtmlReport`.
   - `src/report.ts`: Passed all document-derived labels, titles, cells, row keys, and warning strings through `escapeHtml`.
   - `src/apiAdditive.test.tsx`: Added 29 new tests covering Items 1–5 with and without the additive fields; all 10 existing test files remain untouched.

## 2. Verification Results (`VERIFIED` vs `HYPOTHESIS`)

- **VERIFIED** (`npx tsc -b`): Exited with code `0` and zero TypeScript diagnostics.
- **VERIFIED** (`npx oxlint`): Exited with code `0` (`0` warnings, `0` errors).
- **VERIFIED** (`npx vitest run`): Exited with code `0` — `11` test files passed, `90` tests passed (`61` pre-existing + `29` new in `src/apiAdditive.test.tsx`), `0` existing tests modified or weakened.
  - **VERIFIED**: Two PDF uploads with identical filenames (`contract.pdf`) highlight only the slot indicated by `error.side` and name `"Phiên bản cũ (contract.pdf)"` vs `"Phiên bản mới (contract.pdf)"`; unsided errors highlight neither slot and apply no filename-guessing heuristic.
  - **VERIFIED**: Cross-node `TableDiffResult.new_node_id` reads cell spans strictly from the engine-named `new` node (ignoring decoy grids on `row.new_node_id` and refusing fallback when the named node is absent), renders the Vietnamese moved-table note, and navigates between source and destination rows in UI and HTML export.
  - **VERIFIED**: `COLUMN_ALIGNMENT_AMBIGUOUS` displays `"Ghép cột chỉ dựa vào tiêu đề, cần kiểm tra"` next to the table in UI and HTML export while keeping all changed cell values visible.
  - **VERIFIED**: `moved_text` + `TEXT_MOVED_ELSEWHERE` render `"Đã chuyển sang ..."` and `"Chuyển đến từ ..."` with working jump controls on both rows (including auto-expanding collapsed parent articles and keyboard `{Enter}` activation) without hiding or reclassifying `DELETED`/`MODIFIED` changes.
  - **VERIFIED**: `api.ts` accepts additive and legacy payloads, rejects 15 malformed additive field shapes with `INVALID_RESPONSE`, ignores malformed `error.side` values, and `buildHtmlReport` escapes `<script>`, `<img onerror>`, `<svg onload>`, attributes, and unknown warning strings (`DOMParser` confirms zero `script`/`img`/`svg` elements).
- **VERIFIED** (`npx vite build`): Exited with code `0`, producing production assets in `dist/`.
- **HYPOTHESIS** (390px pixel-level layout & live backend E2E): CSS uses `flex-wrap: wrap`, `min-width: 0`, `max-width: 100%`, and `overflow-wrap: anywhere` on `.move-link-row` and `.jump-btn` plus `@media (prefers-reduced-motion: reduce)` rules, which should prevent horizontal overflow at `390px`; however, Vitest runs in JSDOM without a real layout engine, so real-browser viewport geometry and live FastAPI server round-trips remain a hypothesis until verified with Chromium/Playwright against a running backend.

## 3. Limitations

- **Static HTML export under strict CSP (`default-src 'none'`)**: Jump actions in exported HTML use native fragment anchors (`<a href="#alignment-N">`). If a report exceeds the `4 MiB` cap (`MAX_B3_HTML_BYTES`) and a lower-priority target `<article>` is omitted during priority truncation, the anchor link to that omitted article is stripped so no broken `#alignment-N` link remains, leaving the plain Vietnamese move note text.
- **JSDOM test environment**: JSDOM does not compute CSS box geometry (`scrollWidth` / `getBoundingClientRect`), so pixel overflow checks at `390px` require a real browser check.
- **Command denials**: None (all executed commands succeeded under the workspace shell rules).
