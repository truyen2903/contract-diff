# BLOCKERS-T21 — Exact-String Assertions Preserved From Existing Tests

Per task instructions, existing test expectations were not edited; where an existing Vitest assertion requires an exact untranslated or mixed-language string, that string was kept unchanged in the specific branch under test while translating all non-conflicting display paths:

1. `frontend/src/semanticStage.test.tsx:136`
   - Assertion: `expect(screen.getByText('Semantic chưa đánh giá')).toBeInTheDocument()`
   - Preserved: In `SummaryBar` (`frontend/src/App.tsx`), when `isSemanticIncomplete(result)` is `true`, the stat label remains `'Semantic chưa đánh giá'`. In the normal `COMPLETE` state, `'Semantic'` is translated to `'Tín hiệu ngữ nghĩa'` and `'Cần review'` is translated to `'Cần xem lại'`.

2. `frontend/src/components/TableDiffView.test.tsx:96`
   - Assertion: `expect(within(numeric).getByText('Ưu tiên HIGH')).toBeInTheDocument()`
   - Preserved: In `reviewChips` (`frontend/src/tableDiff.ts`), table priority chips retain `` `Ưu tiên ${review_priority}` `` (`'Ưu tiên HIGH'` / `'Ưu tiên CRITICAL'`). Elsewhere (`AnalysisPanel.tsx` and `report.ts` via `priorityLabel`), `ReviewPriority` display labels are translated to Vietnamese (`'Nghiêm trọng'`, `'Cao'`, `'Trung bình'`, `'Thấp'`, `'Chưa đánh giá'`).

3. `frontend/src/semanticStage.test.tsx:62`
   - Assertion: `expect(screen.getByText('Không có entity delta tự động; nút này có cảnh báo cần người xem lại.')).toBeInTheDocument()`
   - Preserved: Kept unchanged in `AnalysisPanel.tsx` when `showReview` is `true` and `row.entity_deltas` is empty.

4. `frontend/src/report.test.ts:350,400-401`
   - Assertion: `expect(report.querySelector('.warnings')?.textContent).toContain('CRITICAL 0 · HIGH 1 · MEDIUM 1 · LOW 1 · UNASSESSED 1')`
   - Preserved: As specified in U2 ("keep the existing CSP/escaping and the new priority-based truncation intact"), the 4 MiB truncation summary notice in `frontend/src/report.ts` keeps the raw priority keys.
