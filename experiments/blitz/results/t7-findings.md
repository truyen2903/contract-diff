# T7 table-diff findings

All 24 pairs are DEV. The same fixture and truth hashes were verified across the historical result, integration baseline, archived pre-T7 engine, and T7 candidate. The historical T6b column uses scorer v1. All other columns use scorer v2.

| DEV pairs | Historical T6b F1 | Integration F1 | Pre-T7 F1 | T7 F1 | T7 precision | T7 recall | T7 TP / FP / FN |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 01–16 | 0.954 | 0.336 | 0.988 | 0.988 | 0.976 | 1.000 | 647 / 16 / 0 |
| 17–24 | 0.766 | 0.000 | 0.833 | 0.919 | 0.909 | 0.930 | 211 / 21 / 16 |

[Historical T6b](t6b-iter2.md) · [Integration baseline](baseline-int-t7-v2.md) · [Pre-T7 rerun](t6-before-t7-v2.md) · [Candidate T7](candidate-t7.md)

## Page evidence and attribution

The page images were rendered from the fixture PDFs with pypdfium2 at 1.25×. Page numbers are one-based.

| Pairs | Layer | Observation |
| --- | --- | --- |
| 12, 16 | Scorer coverage | Each old page 2 contains a retired three-row, three-column table. Each new page 2 contains an introduced three-row, four-column table. The structured job reports the owning articles as deleted and added, respectively. Scorer v2 counts the 9 deleted and 12 added populated body cells in each pair. The pre-T7 engine already supplies these grids. [12 old p2](t7-evidence/12-old-2.png), [12 new p2](t7-evidence/12-new-2.png), [16 old p2](t7-evidence/16-old-2.png), [16 new p2](t7-evidence/16-new-2.png) |
| 17, 18, 22, 23 | Scorer grounding | Word boxes are absent for single-cell lines. The line box still grounds “Sân phơi” in the item column, “…” in the ordinal column, the numbered kiosk steps in the description column, and “….” in the goods column. Scorer v2 uses the line box only when the predicted span covers the full line and the box fits wholly inside one column. [17 old p1](t7-evidence/17-old-1.png), [18 old p1](t7-evidence/18-old-1.png), [22 old p3](t7-evidence/22-old-3.png), [23 old p1](t7-evidence/23-old-1.png) |
| 18 | Row alignment | The unique, unchanged “..” placeholder between matched section anchors pairs with its counterpart, eliminating the spurious row deletion and addition. Entirely blank ruled rows provide no text to the parser, so only 11 of 14 row mappings match despite exact cell scoring. [18 old p1](t7-evidence/18-old-1.png) |
| 22 | Grid parse and row alignment | On old page 3, the left label for feature 13 wraps across the independent baselines of steps 2 and 3. The parser now retains those physical steps and attaches the wrapping label text to its owner. The engine aligns steps within the matched feature, so repeated process steps under other features cannot take the edited step’s match. [22 old p3](t7-evidence/22-old-3.png) |
| 24 | Row and header handling | The first page contains full-width section banners and the second repeats the column labels. The pre-T7 parser already joins those particular panels. T7 keeps the banners aligned and treats technical specifications as editable values, recovering changes including `10 → 12` and `8GB (2 x 4GB) → 16GB (2 x 8GB)`. Header detection now uses positive label evidence on each PDF side. A separate regression covers repeated column labels with optional numbering on only one panel. [24 old p1](t7-evidence/24-old-1.png), [24 old p2](t7-evidence/24-old-2.png) |
| 20, 23 | Row alignment limit | Pair 20’s rewritten “Thiếu minh chứng…” row is reordered and has no surviving identity. Pair 23’s old blank-ID template lines “Hàng hoá thứ 1” and “Hàng hoá thứ n” have no unique textual or keyed link to the filled quotes on the new page. These rows remain DELETE+ADD with review. Pair 23’s independently evidenced column deletion, addition and move remain visible. [20 old p1](t7-evidence/20-old-1.png), [20 new p1](t7-evidence/20-new-1.png), [23 old p1](t7-evidence/23-old-1.png), [23 new p1](t7-evidence/23-new-1.png) |

## Reproduction

Scorer v2 reuses the production comparison job and the v1 oracle. The pre-T7 run used an archive of the `app` tree at `ef57a17`. The scorer ran from this worktree for all three v2 runs.

```sh
PY=/home/truien/contract-diff/.venv/bin/python
mkdir -p .t7/ef57a17
git archive ef57a17 app | tar -x -C .t7/ef57a17
"$PY" -B experiments/blitz/run_eval.py --tree /home/truien/contract-diff-int --label baseline-int-t7-v2 --scorer-version 2
"$PY" -B experiments/blitz/run_eval.py --tree "$PWD/.t7/ef57a17" --label t6-before-t7-v2 --scorer-version 2
"$PY" -B experiments/blitz/run_eval.py --tree "$PWD" --label candidate-t7 --scorer-version 2
```
