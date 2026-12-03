# Flaky tests investigation (read-only; nothing under app/ or tests/ edited)

Python: /home/truien/contract-diff/.venv/bin/python -m pytest. RAM available ~24 GiB throughout.

## Headline
Neither test is order-polluted. Both are intrinsically nondeterministic and also fail alone / in-file at some rate.
"Passes alone" was luck, not a different state. No RLIMIT_DATA/env/global leak found (grep: no RLIMIT_DATA anywhere; worker uses spawn).

## 1. test_layer_a_os_memory_limit_enforced_before_job_execution -> RACE vs RSS watchdog poll
Full run (-x): `Failed: DID NOT RAISE PDFResourceLimitError` at tests/test_pdf_dos_hardening.py:448 (1 failed, 1452 passed).
Alone, 6 consecutive runs: 5 FAILED, 1 passed (same DID NOT RAISE). Whole-file run passed once (luck).

Mechanism (app/core/worker.py):
- On Linux the `memory_limit_bytes=128MiB` arg only feeds the parent-side RSS watchdog (`_start_posix_rss_watchdog`),
  polling /proc/<pid>/statm every RSS_POLL_INTERVAL_SECONDS = 0.1 s (line 36). The in-child RLIMIT_AS comes from
  `as_limit_bytes` (default MAX_WORKER_AS_BYTES = 1536 MiB), which the test does not pass, so 160 MiB never hits it.
- `_allocate_memory_job` (tests/test_pdf_dos_hardening.py:273) allocates and touches 160 MiB in a few ms and returns.
  If the job finishes and the result is sent before the next 0.1 s poll sees RSS>128 MiB, status=="ok", no raise.
  Whether the poll lands inside the few-ms window is a coin flip. (Windows Job Object enforces it synchronously, so test is deterministic there only.)

Proof (script /tmp/claude-1000/s/042016737737/scratchpad/race.py calling run_in_worker with the same args, 15 trials):
  test job (allocate, return)          raised PDFResourceLimitError 2 / 15
  same job + time.sleep(0.5) after alloc  raised 5 / 5
Only the job duration changed -> timing race, not state.

### Proposed minimal fix (not applied)
Passing `as_limit_bytes=128MiB` is NOT viable (below a spawned python's baseline VM; fails at startup).
Preferred: make `_allocate_memory_job` hold the allocation until the watchdog can fire, e.g. after touching pages
`time.sleep(1.0)` (cheap, deterministic given 0.1 s poll; watchdog kills -> oom_killed -> PDFResourceLimitError).
Production-side alternative: in worker_main derive RLIMIT_AS floor from memory_limit_bytes (e.g. baseline_vm + memory_limit)
so the cap is kernel-enforced rather than poll-based. Same sleep change would harden the sibling tests at lines ~508 and ~850
that use memory_limit_bytes=128MiB (they passed in these runs but share the design).

## 2. test_f_m4_2_and_f_m4_3_..._real_tall_glyph_pdf -> wall-clock ratio assertion too tight
Error text (captured from file run, and from running the single test alone):
  tests/test_unified_document.py:565  AssertionError: Overlapping tall-box doubling ratio too high: 2.52x (0.0681s -> 0.1713s)
  (alone, run 4 of 8: `2.55x (0.0586s -> 0.1497s)`; other 7 of 8 passed; full-suite run #2 passed it.)
Sibling test_f_m4_1_page_line_words_subquadratic_and_2400_line_single_page_pdf also failed in one file run (same family, timing).
Cause: `assert ratio <= 2.5` compares median-of-3 perf_counter timings of 2500 vs 5000 lines (~60 ms vs ~150 ms) for an
O(n log n) algorithm whose ideal doubling ratio is already ~2.1-2.3; ms-scale jitter (GC, CPU scheduling/frequency, other
processes e.g. the 16-core box running other jobs) pushes it over 2.5 intermittently. Not caused by test order: 1/8 failure alone.

### Proposed minimal fix (not applied)
Make the benchmark robust, test-side: disable GC around timing and use min of more samples, and loosen bound to the
subquadratic intent, e.g. in `_bench_overlap`: `for _ in range(7)` and `return min(runs)`, plus `gc.disable()/enable()`;
change `ratio <= 2.5` to `ratio <= 3.2` (quadratic would be ~4.0). Same treatment for the m4_1 test.

## Commands
- full run: `pytest -x -q` -> layer_a failed at 87%, 1452 passed, 15.7 s (suite is ~15-85 s here, not 105 s)
- full run no -x: `1 failed, 1631 passed, 5 skipped in 83s` (only layer_a failed; m4_2 passed that time)
- `pytest tests/test_unified_document.py` x7 -> 1 fail (m4_2 ratio 2.52x), once m4_1 + m4_2 both failed, 5 clean
- `pytest <m4_2 alone>` x8 -> 7 pass, 1 fail (2.55x)
