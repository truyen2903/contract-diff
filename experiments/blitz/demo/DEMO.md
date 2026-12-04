# ContractDiff product demo (candidate vs baseline) - run book

Candidate = contract-diff-table-diff @ fd14bc2. Baseline = contract-diff-int @ cfee62a. All numbers below come from `results.json`
(captured from the exact API payload the UI received) and screenshots in `screenshots/` (`<pair>_<cand|base>_<d|m><step>_<name>.png`;
d = desktop 1440, m = mobile 390; steps: d0 form, 1 overview, 1b full page, 2 evidence row, 2b evidence panes, 3 table grid (or `_nogrid`), 4 navigation, 5 exported HTML report).
Exported HTML reports: `reports/<pair>_<cand|base>.html`.

## Start (candidate)
    cd /home/truien/contract-diff-table-diff
    /home/truien/contract-diff/.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8100
    cd frontend && CONTRACTDIFF_API_TARGET=http://127.0.0.1:8100 ./node_modules/.bin/vite --host 127.0.0.1 --port 5273 --strictPort
    open http://127.0.0.1:5273   (frontend calls relative /api, vite proxies to CONTRACTDIFF_API_TARGET)
Baseline: same from /home/truien/contract-diff-int with ports 8200/5373.
UI flow: "So sanh moi" -> tab "PDF ky thuat so" -> pick old.pdf and new.pdf -> "Phan tich phien ban" -> result page -> click tree rows -> "Xuat bao cao" (confirm dialog) downloads contractdiff-report.html.
There is no diff-mode selector: the pipeline routes automatically (structured / table). Text tab = paste text.
Regenerate pairs: `/usr/bin/python3 gen_demo.py` (cairo). Re-run UI capture: `python ui_demo.py <pair> cand base`, errors: `python ui_errors.py`, all: `./run_all.sh`.

## Per pair: upload `pairs/<pair>/{old,new}.pdf`

| pair | baseline | candidate | talking point / evidence |
|---|---|---|---|
| 01-text-semantic (6p) | 18 changed (11 CRIT, 6 HIGH, 1 MED), 12 numeric/date/money nodes | 18 changed (11 CRIT, 7 HIGH), same 12 | No regression: all money/percent/negation CRITICAL, dates HIGH. Only delta: "04->02 ban" MEDIUM -> HIGH. `01-text-semantic_cand_d2_evidence.png`, `_d5_export.png` |
| 02-structured-moves (6p) | 60 changed (42 renumbered, 5 moved, 3 added, 2 deleted), 23 review | identical | Parity on structure; 4 CRITICAL. (Candidate additionally exposes 2 unchanged annex tables in grid.) |
| 03-table-heavy-noise (2p) | 1 changed node = whole table as a paragraph blob, 8 numeric deltas lumped, word-salad diff (`03_base_d2_evidence`) | table grid: 25 rows (14 mod, 5 add, 6 del), 55 cells, column map (1 del/1 moved/1 added), rows 21 HIGH / 3 MED / 1 CRIT (`03_cand_d3_table_grid`, mobile `m3`) | Headline demo of Table Diff |
| 04-mixed-annex-moved (6p) | 16 changed incl. 2 spurious ADDED/DELETED clause; 7 tables, 13 rows listed, no grid in UI (`_d3_table_nogrid`) | 14 changed, 9 tables / 24 rows with grid, 4 modified cells, 3 cross-ref signals | Annex swap is NOT recognised as a move by either (2 MODIFIED annexes) - say so |
| 05-long-contract (31p, 20 tables) | 145 changed, semantic INCOMPLETE_BUDGET (all UNASSESSED, 482 review), 12 tables/11 rows | 145 changed, same INCOMPLETE_BUDGET; 20 tables/256 rows (15 mod, 3 add, 7 del) | Both hit token budget 20021>20000; table grid still available in candidate |
| 09-long-20pages-complete (20p) | INCOMPLETE_BUDGET (70 changed all UNASSESSED, 212 review), 12 tables / 12 rows | COMPLETE: priorities 7 CRIT/14 HIGH/5 MED/44 LOW, 33 review, 20 tables / 260 rows | Best "scale" demo: candidate completes where baseline degrades |
| 06-table-borderless-multipage (2p) | 1 blob, 15 numeric deltas lumped | 51 rows (10 mod, 6 add, 4 del, 5 moved), 7 CRIT rows | table grid |
| 07-table-wide-14col (1p) | 1 blob, 6 deltas | 8 rows (4 mod, 4 add), 28 cells, 3 CRIT rows, scroll region | wide-grid on mobile scrolls horizontally |
| 08-table-grouped-header (1p) | 2 changes (DELETED+ADDED blobs), 27 deltas | 1 table: 21 rows (2 mod, 18 add, 1 del), 18 CRIT rows, 5 cell money/percent deltas | grouped header handled as one table |

Analysis time was 0.5-7 s for every pair on both systems.

## Extra checks to show
- Errors (`results_errors.json`, `screenshots/err_*`): corrupt / 0-byte / .txt / truncated -> 400 shown as inline alert; >15 MiB, missing file blocked client side; same file twice works; empty text.
- Responsive: no horizontal page overflow at 390 or 1440 in any result view or export (`overflow_x` in results.json); tables scroll inside `.table-diff-scroll`.
- Keyboard: only native Tab/Enter on tree buttons; no ArrowDown/j/n shortcuts, no "next change" button.

## UI defects found (same on baseline unless noted) - see final report
1. Raw backend error codes shown to users: `corrupt.pdf: khong phai tep PDF (INVALID_OR_ENCRYPTED_PDF)`. Repro: upload a 0-byte or random .pdf.
2. Untranslated/raw strings: tree rows show `PREAMBLE`, `CLAUSE`, `MODIFIED`, `UNCHANGED`, node ids such as `n0003`; stat labels "Semantic"/"Review"; exported HTML shows `MODIFIED · CRITICAL`, `MONEY_CHANGE`.
3. Tree opens on the first (UNCHANGED) node, not the first change; no next/previous-change control, no keyboard shortcuts; 2 tab stops per tree row (482 rows on long contract, no roving tabindex).
4. In the incomplete-semantic state every UNCHANGED row also shows a warning triangle (482 of 482).
5. Annex swap reported as two MODIFIED annexes, not MOVED.
6. Table-grid view of a wide table (14 cols) is only reachable by horizontal scroll in a card that is clipped at 390px (by design, but no scroll hint).
7. Server returns console "Failed to load resource 400" for invalid PDFs (expected, noted only).
