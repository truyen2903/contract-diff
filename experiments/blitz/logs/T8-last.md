Implemented the merged table diff on the results screen and in the standalone HTML report. The grid shows row and column statuses, old and new values side by side, and numeric review badges. It defaults to changes plus one row of context on each side, with expandable unchanged runs and a **Tất cả hàng** toggle.

Refused and incomplete tables show a warning and retain any added or deleted row text supplied by the backend. The report includes all available rows and repeats column headers when printed.

- `npm run typecheck` passed
- `npm run lint` passed
- `npm test` passed, 49 tests across 9 files

Browser verification at 1280px and 390px is pending with the orchestrator.

**Files changed**

- `frontend/src/`: `App.tsx`, `App.test.tsx`, `index.css`, `report.ts`, `report.test.ts`, `tableDiff.ts`, `types.ts`
- `frontend/src/components/`: `DiffPane.tsx`, `TableDiffView.tsx`, `TableDiffView.test.tsx`