# API Additive Part 2 — Implementation & Verification Report

Status: **CANDIDATE READY FOR REVIEW** (do not treat as approved; owner/independent review required).

## 1. Environment, Scope & Guardrails (`VERIFIED`)

- **Repository / Branch (`VERIFIED`)**: `/home/truien/contract-diff-api` on branch `aedd/api-additive` from commit `361c446`.
- **Command Denial Log (`VERIFIED`)**:
  - **1 command denied**: `git ls-files app` (not in the allowed `git` subcommand set; replaced with `find` / `ls`).
  - **Import-path note (`VERIFIED`)**: Running `/home/truien/contract-diff/.venv/bin/pytest -q ...` directly exited with `ModuleNotFoundError: No module named 'app'` due to script `sys.path[0]`; running `/home/truien/contract-diff/.venv/bin/python -m pytest -q ...` placed `/home/truien/contract-diff-api` on `sys.path` and succeeded cleanly.
- **Holdout Isolation (`VERIFIED`)**: Blind holdout pairs `25`–`48` were never opened, listed, or inspected. All development and diagnostics used only DEV pairs (`01`–`24` and `49`–`60`) and synthetic unit fixtures; `run_eval.py` was invoked exclusively with `--aggregate-holdout`.
- **Rejected Branch Non-Reuse (`VERIFIED`)**: `aedd/edge-col-guard-rejected` was never checked out, viewed, or copied.
- **No Case-Specific Lists & No Weakened Assertions (`VERIFIED`)**: Zero case-specific header or word lists were introduced; zero existing test assertions were weakened or deleted (`0` existing test files modified).
- **Files Written (Allow-List Check, `VERIFIED`)**:
  - `app/engines/table_diff.py`
  - `app/engines/text_diff.py`
  - `app/engines/compact_alignment.py`
  - `app/engines/relationship_recovery.py`
  - `app/schemas/alignment.py`
  - `experiments/blitz/run_eval.py`
  - `tests/test_api_additive2.py`
  - `tests/test_table_cross_node.py`
  - `tests/test_text_moved.py`
  - `docs/API-ADDITIVE.md`
  - `experiments/blitz/API2-REPORT.md`
  - `experiments/blitz/results/api2-before.md`, `experiments/blitz/results/api2-before.json`
  - `experiments/blitz/results/api2-after.md`, `experiments/blitz/results/api2-after.json`

---

## 2. Summary of Changes (`VERIFIED`)

### Part (C): `TableDiffResult.new_node_id` & Bounded Cross-Node Table Pairing

1. **Schema & Wire Compatibility (`app/schemas/alignment.py`, `VERIFIED`)**:
   - Added optional `new_node_id: NodeID | None = None` to `TableDiffResult` (`old` side continues to resolve via the owning `AlignedPair.old_node_id`).
   - In `_strip_default_v2_optionals`, `new_node_id: None` is omitted on the JSON wire **only** inside `TableDiffResult` dicts (`"table_status" in obj`), keeping intra-node table diffs byte-identical on the wire while preserving explicit `"new_node_id": null` on `DELETED` `AlignedPair` rows.
   - `validate_pair` enforces:
     - `b3-v1` payloads cannot set `TableDiffResult.new_node_id`;
     - Cross-node `new_node_id` requires a valid `old_node_id`, must exist in `new_document.nodes`, and must differ from `row.new_node_id` (intra-pair table diffs must omit `new_node_id`);
     - Every non-refused `TableDiffResult` resolves `td_new = nodes["new"][td.new_node_id or row.new_node_id]` and verifies `table_index`, `new_table_index`, every `old_row_span` / `new_row_span` against `og.rows` / `ng.rows`, and every `cell_diffs` span inside its owning row span — structurally forbidding a table diff from ever pointing at the wrong article's grid.
2. **Bounded Document-Wide Second Pass (`app/engines/table_diff.py`, `VERIFIED`)**:
   - Pass 1 runs intra-row `_pair_grids(old_node, new_node, budget)` on aligned node pairs unchanged.
   - Pass 2 (`_pair_residual_grids_cross_node`) collects residual unpaired `old` and `new` grids across different alignment rows (capped at `_MAX_CROSS_NODE_RESIDUAL_GRIDS = 128` per side, charging `AlignmentBudget` `score_work`), prefilters candidates via an inverted index over substantive non-unit/non-ordinal tokens (`_MAX_CROSS_CANDIDATES_PER_GRID = 12`), scores candidate pairs using `_grid_pair_score` with global inverse-frequency feature weights across all residual grids, and selects only unambiguous mutual-best pairs (`margin >= _GRID_MATCH_MARGIN = 0.05`, score `>= _CROSS_NODE_MATCH_THRESHOLD = 0.45`).
   - **Positive substantive evidence guard (`_substantive_cross_profile`)**: Requires positive body feature overlap (`w_body > 0`) and, whenever alphabetic/alphanumeric text tokens exist beyond pure numbers, ordinals, and measurement/currency units (`_UNIT_OR_ORDINAL_TOKEN_RE`), requires `text_overlap >= 0.40` and inverse-frequency `distinctive_text_overlap >= 0.25` (plus `>= 2` shared multi-token row descriptions when both tables have multiple multi-token text rows). Unrelated schedules sharing only boilerplate headers, ordinals, units, quantities, or summary rows are refused.
3. **Internal Consumer & Evaluator Fixes (`VERIFIED`)**:
   - `app/engines/table_diff.py`: Attaches cross-node `TableDiffResult(new_node_id=target_new_nid)` to the `old` node's row, routes `exclude_old` to `old` row and `exclude_new` to `target_new_ridx` (so the destination article neither emits a spurious `REFUSED_IRREGULAR` stub nor double-extracts table entities as prose), and attaches cross-node `TABLE_ROW_MOVE` `relation_ids` to both rows (SDM-1 Invariant 6).
   - `app/engines/compact_alignment.py`: Attaches `row["table_diffs"]` only when `tinfo["table_diffs"]` is non-empty so target rows receiving `exclude_new` / `relation_ids` do not carry empty `table_diffs`.
   - `app/engines/relationship_recovery.py`: Pre-populates `claimed_restructure` with cross-node `table_diffs` endpoints (`("old", r["old_node_id"])` and `("new", td["new_node_id"])`) and preserves `table_diffs` priority floors in `_recompute_member_row_for_verbatim_rule5`.
   - `app/engines/text_diff.py`: `detect_moved_text` resolves `td.get("new_node_id") or row.get("new_node_id")` when masking paired table spans out of prose moved-text candidates.
   - `experiments/blitz/run_eval.py`: `collect()` resolves `new` table grounding via `diff.get("new_node_id") or alignment.get("new_node_id")` and skips cross-node paired grids during unmatched-node collection under `scorer_version >= 2`.

### Part (D): `moved_text` Links & `TEXT_MOVED_ELSEWHERE`

1. **Schema & Wire Compatibility (`app/schemas/alignment.py`, `VERIFIED`)**:
   - Added `MovedTextLink(from_node_id, to_node_id, similarity)` and `moved_text: list[MovedTextLink] = Field(default_factory=list)` on `AlignedPair`.
   - Added `"moved_text"` to `_OMIT_IF_NULL_OR_EMPTY_V2_KEYS` so unaffected rows omit `"moved_text"` on the wire.
   - Enforced symmetric link validation across `DELETED` source rows and `ADDED` / `MODIFIED` / `MOVED_AND_MODIFIED` target rows, plus mandatory `"TEXT_MOVED_ELSEWHERE"` propagation in `warnings` and `review_reasons` (and top-level `StructuredComparisonResponse.warnings`).
2. **Bounded Post-Pass (`detect_moved_text` in `app/engines/text_diff.py`, `VERIFIED`)**:
   - Runs once at the end of `build_result` when `semantic_stage.status == "COMPLETE"`.
   - Indexes inserted target fragments (`ADDED` nodes and `insert` / net-insertion `replace` spans of `MODIFIED` / `MOVED_AND_MODIFIED` `word_changes`) using exact normalized word-tuple hashes and 3-word shingles (`_MOVED_SHINGLE_K = 3`, `_MAX_SHINGLE_POSTINGS = 32`, `_MAX_CANDIDATES_PER_SOURCE = 16`, `_MAX_MOVED_CANDIDATE_EVALS = 4096`).
   - Links unambiguous mutual-best (`margin >= 0.05`) `DELETED` sources (`>= 6` words and `>= 20` alphanumeric chars) with either exact normalized equality (`similarity = 1.0`) or high similarity (`SequenceMatcher.ratio() >= 0.85` and document-internal `idf_cosine >= 0.85`, specific-token coverage `>= 0.50`, no `>= 4`-word disjoint topic replacement, and not verbatim boilerplate repeated across `>= 2` nodes on the same side).
   - **Never hides or downgrades changes**: `category`, `review_priority`, `change_types`, `word_changes`, `entity_deltas`, and counts are strictly untouched.

---

## 3. Test Verification (`VERIFIED`)

1. **Test-First Red Phase (`VERIFIED`)**:
   - Executed `/home/truien/contract-diff/.venv/bin/python -m pytest -q tests/test_api_additive2.py tests/test_table_cross_node.py tests/test_text_moved.py` against clean `361c446` prior to implementation: **`11 failed, 3 passed`**, failing directly on the expected missing `new_node_id` and `moved_text` assertions.
2. **Focused Part 2 Test Suites (`VERIFIED`)**:
   - Re-ran `/home/truien/contract-diff/.venv/bin/python -m pytest -q tests/test_api_additive2.py tests/test_table_cross_node.py tests/test_text_moved.py`: **`14 passed` in `7.41s`**.
   - Coverage includes:
     - `tests/test_table_cross_node.py` (`6 passed`): Dev5 Pair `53` strict evaluator PASS (`2/2` tables, `8/8` rows, `10/10` cols, `1/0/0` cells, F1 `1.000`); Pair `52` intra-node wire omission of `new_node_id`; refusal of unrelated tables sharing boilerplate headers (`STT | Hạng mục | ĐVT | Khối lượng | Đơn giá`), ordinals, units, quantities, and `"Tổng cộng"`; direct wrong-article invariant tests (cross-node move when `new` `Điều 2` gains an unrelated table, schema rejection of forged wrong-article `new_node_id`, refusal of ambiguous duplicate destination tables, and peeling-trap refusal); `AlignmentBudget` charging and graceful degradation; `PYTHONHASHSEED=1,2,3` byte-exact determinism.
     - `tests/test_text_moved.py` (`4 passed`): `edge_probe.py` scenarios `P1` and `M1` on a 10-chapter contract (verifying `moved_text` + `TEXT_MOVED_ELSEWHERE` with zero change to categories, priorities, `word_changes`, or counts); exact and slightly edited (`0.85 <= similarity < 1.0`) moves into both `MODIFIED` and `ADDED` nodes; rejection of verbatim repeated boilerplate sentences and near-identical legal templates; `PYTHONHASHSEED=1,2,3` byte-exact determinism; 5,000-clause synthetic document performance bound.
     - `tests/test_api_additive2.py` (`4 passed`): HTTP `/api/v1/comparisons/structured/pdf` and `/api/v1/comparisons/structured/text` wire serialization, preservation of `"new_node_id": null` on `DELETED` `AlignedPair` rows, wire omission of empty `moved_text`, frozen `b3-v2` fixture compatibility, and schema rejection of asymmetric or unpropagated `moved_text` links.
3. **Full Repository Pytest Suite (`VERIFIED`)**:
   - Command: `/home/truien/contract-diff/.venv/bin/python -m pytest -q`
   - Result: **`1,972 passed, 5 skipped, 0 failed` in `102.98s`**.

---

## 4. Benchmark Evaluation: `api2-before` vs `api2-after` (`VERIFIED`)

Command (`scorer_version = 2`, `--aggregate-holdout`):
```sh
/home/truien/contract-diff/.venv/bin/python -B experiments/blitz/run_eval.py --tree /home/truien/contract-diff-api --label api2-{before,after} --scorer-version 2 --aggregate-holdout
```

### Aggregate Metrics & Holdout Guard (`VERIFIED`)

| Split | Metric | `api2-before` (`361c446`) | `api2-after` | Delta |
| --- | --- | ---: | ---: | ---: |
| `dev` (`36` pairs: `01`–`24`, `49`–`60`) | Strict Pair PASS | `19 / 36` | **`20 / 36`** | **`+1`** (`53` fixed) |
| `dev` (`36` pairs: `01`–`24`, `49`–`60`) | Cell TP / FP / FN | `871 / 46 / 71` | **`872 / 46 / 70`** | `+1 TP, 0 FP, -1 FN` |
| `dev` (`36` pairs: `01`–`24`, `49`–`60`) | Precision | `0.949836` | **`0.949891`** | `+0.000055` |
| `dev` (`36` pairs: `01`–`24`, `49`–`60`) | Recall | `0.924628` | **`0.925690`** | `+0.001062` |
| `dev` (`36` pairs: `01`–`24`, `49`–`60`) | F1 | `0.937063` | **`0.937634`** | **`+0.000571`** |
| `holdout` (blind aggregate guard only) | Precision | `0.885621` | `0.885621` | `0.000000` |
| `holdout` (blind aggregate guard only) | Recall | `0.615210` | `0.615210` | `0.000000` |
| `holdout` (blind aggregate guard only) | F1 | `0.726055` | `0.726055` | `0.000000` |

### Per-DEV-Pair Comparison Table (`api2-before` vs `api2-after`, `VERIFIED`)

**Summary**: **`0` DEV pairs worsened**; **`53-chuyen-dieu-hai-bang-gan-giong` flipped FAIL -> PASS** (`0/2 -> 2/2` tables, `0/8 -> 8/8` rows, `0/10 -> 10/10` cols, `0/0/1 -> 1/0/0` cells, F1 `0.000 -> 1.000`); all other `35` DEV pairs are identical across every metric.

| Pair | Before Verdict | After Verdict | Before Tables | After Tables | Before Rows | After Rows | Before Cols | After Cols | Before TP/FP/FN | After TP/FP/FN | Before F1 | After F1 | Change |
| --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| `01-khoi-luong-tram-bom` | FAIL | FAIL | 3/3 | 3/3 | 32/32 | 32/32 | 20/20 | 20/20 | 70/2/0 | 70/2/0 | 0.986 | 0.986 | Unchanged |
| `02-bao-gia-hvac` | FAIL | FAIL | 3/3 | 3/3 | 32/32 | 32/32 | 20/20 | 20/20 | 70/2/0 | 70/2/0 | 0.986 | 0.986 | Unchanged |
| `03-tien-do-cau` | FAIL | FAIL | 3/3 | 3/3 | 32/32 | 32/32 | 20/20 | 20/20 | 70/2/0 | 70/2/0 | 0.986 | 0.986 | Unchanged |
| `04-duong-ong` | FAIL | FAIL | 3/3 | 3/3 | 32/32 | 32/32 | 20/20 | 20/20 | 70/2/0 | 70/2/0 | 0.986 | 0.986 | Unchanged |
| `05-bao-tri-dien` | FAIL | FAIL | 3/3 | 3/3 | 32/32 | 32/32 | 20/20 | 20/20 | 70/2/0 | 70/2/0 | 0.986 | 0.986 | Unchanged |
| `06-holdout-mat-duong` | FAIL | FAIL | 3/3 | 3/3 | 32/32 | 32/32 | 20/20 | 20/20 | 70/2/0 | 70/2/0 | 0.986 | 0.986 | Unchanged |
| `07-holdout-may-phat` | FAIL | FAIL | 3/3 | 3/3 | 32/32 | 32/32 | 20/20 | 20/20 | 70/2/0 | 70/2/0 | 0.986 | 0.986 | Unchanged |
| `08-holdout-tien-do-xuong` | FAIL | FAIL | 3/3 | 3/3 | 32/32 | 32/32 | 20/20 | 20/20 | 70/2/0 | 70/2/0 | 0.986 | 0.986 | Unchanged |
| `09-hieu-chuan` | PASS | PASS | 1/1 | 1/1 | 4/4 | 4/4 | 3/3 | 3/3 | 0/0/0 | 0/0/0 | 0.000 | 0.000 | Unchanged |
| `10-giao-nhan` | PASS | PASS | 2/2 | 2/2 | 9/9 | 9/9 | 10/10 | 10/10 | 21/0/0 | 21/0/0 | 1.000 | 1.000 | Unchanged |
| `11-du-tru-kho` | FAIL | FAIL | 4/4 | 4/4 | 12/14 | 12/14 | 16/16 | 16/16 | 2/0/0 | 2/0/0 | 1.000 | 1.000 | Unchanged |
| `12-doi-soat` | PASS | PASS | 4/4 | 4/4 | 12/12 | 12/12 | 25/25 | 25/25 | 28/0/0 | 28/0/0 | 1.000 | 1.000 | Unchanged |
| `13-thiet-bi-do` | PASS | PASS | 5/5 | 5/5 | 15/15 | 15/15 | 19/19 | 19/19 | 4/0/0 | 4/0/0 | 1.000 | 1.000 | Unchanged |
| `14-lay-mau` | PASS | PASS | 1/1 | 1/1 | 24/24 | 24/24 | 5/5 | 5/5 | 4/0/0 | 4/0/0 | 1.000 | 1.000 | Unchanged |
| `15-ban-giao` | PASS | PASS | 2/2 | 2/2 | 8/8 | 8/8 | 7/7 | 7/7 | 2/0/0 | 2/0/0 | 1.000 | 1.000 | Unchanged |
| `16-nghiem-thu-vat-tu` | PASS | PASS | 7/7 | 7/7 | 21/21 | 21/21 | 32/32 | 32/32 | 26/0/0 | 26/0/0 | 1.000 | 1.000 | Unchanged |
| `17-lai-chau-ha-tang` | PASS | PASS | 1/1 | 1/1 | 15/15 | 15/15 | 7/7 | 7/7 | 18/0/0 | 18/0/0 | 1.000 | 1.000 | Unchanged |
| `18-lai-chau-vat-lieu` | FAIL | FAIL | 1/1 | 1/1 | 11/14 | 11/14 | 9/9 | 9/9 | 40/0/0 | 40/0/0 | 1.000 | 1.000 | Unchanged |
| `19-lang-son-hoa-canh` | PASS | PASS | 1/1 | 1/1 | 34/34 | 34/34 | 9/9 | 9/9 | 59/0/0 | 59/0/0 | 1.000 | 1.000 | Unchanged |
| `20-lang-son-tieu-chi` | FAIL | FAIL | 1/1 | 1/1 | 4/5 | 4/5 | 4/4 | 4/4 | 9/3/2 | 9/3/2 | 0.783 | 0.783 | Unchanged |
| `21-nghe-an-bao-gia-kiosk` | PASS | PASS | 1/1 | 1/1 | 6/6 | 6/6 | 7/7 | 7/7 | 22/0/0 | 22/0/0 | 1.000 | 1.000 | Unchanged |
| `22-nghe-an-chuc-nang-kiosk` | PASS | PASS | 1/1 | 1/1 | 67/67 | 67/67 | 4/4 | 4/4 | 35/0/0 | 35/0/0 | 1.000 | 1.000 | Unchanged |
| `23-khanh-hoa-chao-gia` | FAIL | FAIL | 1/1 | 1/1 | 3/5 | 3/5 | 9/9 | 9/9 | 12/18/14 | 12/18/14 | 0.429 | 0.429 | Unchanged |
| `24-khanh-hoa-may-tinh` | PASS | PASS | 1/1 | 1/1 | 47/47 | 47/47 | 3/3 | 3/3 | 16/0/0 | 16/0/0 | 1.000 | 1.000 | Unchanged |
| `49-dong-trong-giua-bang` | PASS | PASS | 1/1 | 1/1 | 5/5 | 5/5 | 6/6 | 6/6 | 0/0/0 | 0/0/0 | 0.000 | 0.000 | Unchanged |
| `50-lech-mot-o-sang-trai` | PASS | PASS | 1/1 | 1/1 | 5/5 | 5/5 | 6/6 | 6/6 | 2/0/0 | 2/0/0 | 1.000 | 1.000 | Unchanged |
| `51-doi-cho-hai-dong-khong-ma` | PASS | PASS | 1/1 | 1/1 | 5/5 | 5/5 | 5/5 | 5/5 | 1/0/0 | 1/0/0 | 1.000 | 1.000 | Unchanged |
| `52-doi-cho-hai-bang-gan-giong` | PASS | PASS | 2/2 | 2/2 | 8/8 | 8/8 | 10/10 | 10/10 | 1/0/0 | 1/0/0 | 1.000 | 1.000 | Unchanged |
| **`53-chuyen-dieu-hai-bang-gan-giong`** | **FAIL** | **PASS** | **0/2** | **2/2** | **0/8** | **8/8** | **0/10** | **10/10** | **0/0/1** | **1/0/0** | **0.000** | **1.000** | **FIXED (`+1.000` F1)** |
| `54-gop-nhom-thay-bang-lap-nhan` | FAIL | FAIL | 0/1 | 0/1 | 0/5 | 0/5 | 0/5 | 0/5 | 0/0/0 | 0/0/0 | 0.000 | 0.000 | Unchanged |
| `55-doi-cho-hai-cot` | PASS | PASS | 1/1 | 1/1 | 5/5 | 5/5 | 6/6 | 6/6 | 1/0/0 | 1/0/0 | 1.000 | 1.000 | Unchanged |
| `56-bang-khong-vien-ngat-trang` | PASS | PASS | 1/1 | 1/1 | 24/24 | 24/24 | 5/5 | 5/5 | 1/0/0 | 1/0/0 | 1.000 | 1.000 | Unchanged |
| `57-xoa-cot-them-cot-cung-tieu-de` | FAIL | FAIL | 1/1 | 1/1 | 5/5 | 5/5 | 5/7 | 5/7 | 0/5/10 | 0/5/10 | 0.000 | 0.000 | Unchanged |
| `58-tach-mot-dong-thanh-hai` | FAIL | FAIL | 1/1 | 1/1 | 4/6 | 4/6 | 6/6 | 6/6 | 6/4/12 | 6/4/12 | 0.429 | 0.429 | Unchanged |
| `59-thay-bang-khac-loai-cung-dieu` | FAIL | FAIL | 0/2 | 0/2 | 0/8 | 0/8 | 0/8 | 0/8 | 0/0/32 | 0/0/32 | 0.000 | 0.000 | Unchanged |
| `60-thay-doi-do-rong-cot-xuong-dong` | PASS | PASS | 1/1 | 1/1 | 4/4 | 4/4 | 6/6 | 6/6 | 1/0/0 | 1/0/0 | 1.000 | 1.000 | Unchanged |

---

## 5. Large-Document Performance & Boundedness (`VERIFIED`)

Note: `experiments/blitz/bench_large/data` is git-ignored in this worktree, so we measured using `bench_large/gen_final.py`'s exact clause/boilerplate/7-column-table distributions at 25p, 100p, and 200p equivalents alongside a 5,000-clause document and a 90×90 table stress document (in-memory, zero scratch files written):

| Workload | Old / New Nodes | Tables (Old / New) | `evaluate_table_diffs` (s) | `detect_moved_text` (s) | Full `build_result` (s) | Notes |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| `bench_large` 25p equiv | `400 / 398` | `10 / 10` | `0.0153` | `0.0102` | `0.7453` | `4` `moved_text` rows linked |
| `bench_large` 100p equiv | `1,600 / 1,598` | `40 / 40` | `0.0593` | `0.0405` | `4.7518` | `4` `moved_text` rows linked |
| `bench_large` 200p equiv | `3,200 / 3,198` | `80 / 80` | `0.1214` | `0.0804` | `12.4301` | `4` `moved_text` rows linked |
| `5,000`-clause contract (`250` articles × `20` clauses) | `5,250 / 5,248` | `0 / 0` | `0.0006` | **`0.1076`** | `4.3517` | Exact + edited moves linked in `108 ms` |
| `90×90` cross-node table stress (`120` articles) | `120 / 120` | `90 / 90` | **`0.1139`** | `0.0012` | `0.5500` | `30` cross-node tables paired + `60` unrelated refused |
| `run_eval.py` Pair `53` (Cairo PDF worker) | `5 / 5` | `2 / 2` | — | — | `0.37` wall (`0.34` before) | `60.4 MiB` peak RSS (identical to before) |

---

## 6. Downstream UI Hypotheses (`HYPOTHESIS`)

- **Cross-node table rendering (`HYPOTHESIS`)**: Resolving `td.new_node_id ?? row.new_node_id` in the frontend table viewer will allow side-by-side rendering and highlight navigation when schedules move between articles or into appendices without altering existing intra-article rendering.
- **Moved-text badges (`HYPOTHESIS`)**: Displaying a bidirectional `"Moved to / Moved from"` jump link whenever `row.moved_text` and `"TEXT_MOVED_ELSEWHERE"` are present will explain cross-clause paragraph relocations to legal reviewers while preserving full visibility of the underlying deletion and insertion.
