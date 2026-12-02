# Heavy Verification Queue Runbook (Gated Strictly by `FreeGiB >= 8.0 GiB`, `MAX_CONCURRENT_HEAVY_TASKS = 1`)

Execute sequentially ONLY after verifying host `FreeGiB >= 8.0 GiB` via Win32 `Win32_OperatingSystem` / `GlobalMemoryStatusEx`. NEVER run Tasks A, B, and C concurrently. NEVER alter production limits.

---

## Task A — Combined `07d9d2d` (`H3a8 + SEC-F15.2-A`) Full Regression, Demo Fast-Forward & Safe `contract-diff-sec15a` Cleanup
1. Create detached temp worktree at `07d9d2d` (`git -C C:\Users\Admin\contract-diff-aedd worktree add --detach $tmpComb 07d9d2d`).
2. Run full backend regression (`pytest -q -p no:cacheprovider`, expect `1,495+` passed, exit 0) with external `$env:PYTEST_DEBUG_TEMPROOT` and `PYTHONDONTWRITEBYTECODE=1`.
3. Verify `14/14` Phase A API compat vs `4cb6259` and `27/27` AEDD harness `--repeat 3`.
4. Verify frozen pilot `output/` untouched (`git -C C:\Users\Admin\contract-diff diff 6dd3d8c -- output` empty, 372 files).
5. Fast-forward `C:\Users\Admin\contract-diff` (`phase-a-hardening`) from `2239b82` → `07d9d2d` (`git -C C:\Users\Admin\contract-diff merge --ff-only 07d9d2d`; NEVER push remote!).
6. Run demo smoke test (`/health`, `/api/v1/comparisons/structured/text`, `/api/v1/documents/extract`, blank PDF warning check) & re-verify `output/` untouched.
7. Update `quality-gates.json` & `task-board.json` (`SEC-F15.2-A = COMPLETED`, `demo_fast_forwarded = true`).
8. Re-verify `C:\Users\Admin\contract-diff-sec15a` has `HEAD=c78da2c`, `0` modified tracked files, `0` untracked/ignored files, and remove via `git -C C:\Users\Admin\contract-diff-aedd worktree remove C:\Users\Admin\contract-diff-sec15a`.

---

## Task B — `SEC-F15.2-B` (`C:\Users\Admin\contract-diff-aedd`, branch `aedd/sec-f15-2b`)
1. Run empirical calibration with valid near-limit fixtures (`<= 100` pages, `490k..500k` extracted chars), separate over-limit controls, and separate pathological DoS fixtures:
   ```powershell
   & C:\Users\Admin\contract-diff\.venv\Scripts\python.exe .orchestration/repro/calibrate_sec15b_memory.py
   ```
   - Inspect `.orchestration/runs/sec-f15-2b-calibration.json`: verify `old_pages <= 100`, `new_pages <= 100`, `490_000 <= extracted_chars <= 500_000`, `structured_500k_under_prod_cap.outcome == "OK"`, `configured_meets_formula == true` (if `recommended > 768 MiB`, update `MAX_WORKER_MEMORY_BYTES` in `app/core/config.py` per the locked formula and re-run calibration!).
2. Run full backend pytest (`pytest -q -p no:cacheprovider`, expect `1,510+` passed, exit 0) including `tests/test_pdf_dos_hardening.py`, `tests/test_pdf_streaming_limit.py`, `tests/test_process_isolation.py`, `tests/test_safety_invariants.py`.
3. Re-verify `14/14` Phase A compat + `27/27` AEDD harness `--repeat 3` (`runs/after-sec15b-verify.json`) if `config.py` changed.

---

## Task C — `M2` / `P2.a` (`C:\Users\Admin\contract-diff-m2`, branch `aedd/m2-p2a`)
1. Run full backend pytest (`pytest -q -p no:cacheprovider`, expect `1,520+` passed, exit 0) including `tests/test_change_evidence.py`, `tests/test_safety_invariants.py`, `tests/test_structured_jobs.py`, `tests/test_comparisons_api.py`, `tests/test_aedd_harness.py`.
2. In TEMP copy of `C:\Users\Admin\contract-diff-m2\frontend` with junction to `C:\Users\Admin\contract-diff\frontend\node_modules` (remove junction via `cmd /c rmdir` before temp cleanup!):
   - `npx vitest run` (expect `36/36` passed)
   - `npx tsc -b` (exit 0)
   - `npx oxlint src` (0 warnings / 0 errors)
   - `npx vite build` (production bundle succeeds, exit 0)
3. Verify wire-exact HTTP E2E + HTML report evidence consistency + `14/14` Phase A compat + `27/27` AEDD harness `--repeat 3` (`4/4` direct LABEL `1/1`, `runs/after-m2-verify.json`) + `git apply --check` onto `SEC-F15.2-B`.

---

## Post-Queue Dispatch Gate (`CODEX-SEC15B-M2-REVIEW-PACKAGE.md`)
1. Recompute final exact SHA-256 hashes of all 8 `SEC-F15.2-B` files + `runs/sec-f15-2b-calibration.json` and all 22 `M2` files.
2. Remove the `[DRAFT — HOLD ...]` banner from `.orchestration/prompts/CODEX-SEC15B-M2-REVIEW-PACKAGE.md`, record exact verified test counts and calibration numbers, update `quality-gates.json`, `task-board.json`, and `handoff.md`.
3. Emit a single Mode B Handoff notification (`MAX_HANDOFF_NOTIFICATION = 1`) for OpenAI Codex Gate 6 independent review (`reviews/SEC15B-M2-R-codex.md`) with separate `VERDICT_SEC15B` and `VERDICT_M2`.
4. Upon receiving valid independent review verdict(s): commit & integrate each `APPROVED` task separately (never make an approved task wait on an unrelated task!), then immediately begin **M3 → M4 → M5 → M6 → M7 → M8 → M9** strictly in canonical DAG order under the `13/13 DESIGN_APPROVED_AND_LOCKED` specifications!
