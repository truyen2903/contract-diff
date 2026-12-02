# M4 R3 Micro-Delta Review (Claude Code) — F-M4-2 / F-M4-3 @ `fb440b7`

- Reviewer: Claude Code (independent of the implementer). Date: 2026-12-02.
- Worktree: `C:\Users\Admin\contract-diff-staging`, `aedd/staging-m3-m9`, HEAD `fb440b7739944f5d1cada2a29a5fc1c739bf0941` (VERIFIED; `git status` clean before and after: 0 modified files).
- No production code, tests, specs or Git state were modified. No external agents were called. All scratch scripts live outside the repo.

## VERDICTS

VERDICT_M4: APPROVED
VERDICT_CROSS_MILESTONE_INTEGRATION: APPROVED

Integration condition (prerequisite gate, not an M4 defect): the package states no merge may occur until `reviews/SEC15B-R3-codex.md` also approves. That report was not part of this review and was not read; this verdict covers only the M4 delta and the seams it touches. The `6c4fe42` SEC-B2 pre-scan hunk in `pdf_extractor.py` belongs to the Codex review and was not audited here.

Prior approvals M3, M5, M6, M7, M8, M9 STAND (see section 1).

## 1. Scope and artifact identity (VERIFIED, run by me)

`git diff --name-only f85334b..fb440b7` returns exactly 3 files:
`app/extractors/pdf_extractor.py`, `tests/test_pdf_dos_hardening.py`, `tests/test_unified_document.py`.

`git diff --name-only 6c4fe42..fb440b7` returns exactly 2 files:
`app/extractors/pdf_extractor.py`, `tests/test_unified_document.py`.

The `6c4fe42..fb440b7` hunks in `pdf_extractor.py` are the `heapq` and `bisect_left` imports plus the `page_line_words` rewrite. Nothing under alignment, router, pruning, relationship, table-diff, similarity or hardening code changed, so the M3/M5/M6/M7/M8/M9 approvals stand, provided the reviewed artifacts and assumptions are unchanged. That is true for the files diffed.

| Artifact | SHA-256 (matches package) |
|---|---|
| `app/extractors/pdf_extractor.py` | `c65c02cbfbc2ede80d757f1f1cef6b6f9b4969d4b0426e7ee6cb9e0fd82945af` |
| `tests/test_pdf_dos_hardening.py` | `50907650ecc2fce9bb3871218019b065f2af021946cffe006dba8523f250392d` |
| `tests/test_unified_document.py` | `6e29e8586a585cffe1e833869161cdc76bd1a6d0bf973eabc0fbb52c78da0634` |
| `runs/after-m4-r3-staging-verify.json` | `4efbc6e4197eacdeff62076539b1cef46795103be2373e172b8ea3dca2d8318a` |
| `runs/r3-delta-benchmarks.json` | `520cf0cfbe8464e664a7ccb733f8ac9527842a0c4256e7ea76da65deabf99e12` |
| `runs/security-audit-m4-r3-staging.json` | `bdacc2dc411234e521b2411807284676c29942fe2edd49c11e9c45129e422cd0` |

6/6 hashes match (VERIFIED). The content of the three evidence JSON files was hash-checked only and not re-derived; their claims are REPORTED unless restated below.

## 2. Mathematical review of `page_line_words` (`pdf_extractor.py:723-913`) — VERIFIED by reading plus differential execution

Specification (the b7e892d scan): word `w` with `mid = (top+bottom)/2` is assigned to the box minimizing `|mid - center|` among boxes with `top-2 <= mid <= bottom+2` (closed interval), ties going to the smallest `line_idx`.

1. **Sweep order.** Words are sorted by `mid`, which is non-decreasing. Boxes are sorted by `(start_y, idx)` and admitted while `start_y <= mid`. A box with `end_y < mid` at admission is skipped. This is correct because later words have `mid' >= mid` and can never be covered by it. Expiry pops `end_y < mid`, so both endpoints are closed. This matches the spec.
2. **Coordinate compression.** `distinct_centers` is the sorted set of centers. `center_to_rank` is a bijection, and equal centers share one rank. `n_centers >= 1` is guaranteed because `raw_boxes` is non-empty.
3. **Presence segment tree.** It is an iterative, power-of-two tree. `_seg_add` increments the leaf-to-root path, and `center_counts` gates it so that a leaf is toggled only on the 0 to 1 and 1 to 0 transitions. `_seg_find_le` and `_seg_find_ge` first test the leaf, then climb until they find a sibling subtree on the correct side with `count > 0`, then descend to its extreme leaf. I traced both for correctness, including the `seg_size == 1` degenerate case (a single distinct center), where the root is the leaf and the while loops are skipped. Each call is O(log L).
4. **Nearest-center reduction.** With `pos = bisect_left(distinct_centers, mid)`, `r_right = find_ge(pos)` is the smallest active center `>= mid`. `r_left = find_le(pos-1)` is the largest active center `< mid`. The nearest active center is one of the two. A center exactly equal to `mid` gives right distance 0, which beats any left. Floating-point `mid - c` and `c - mid` are exact negations, so `abs` in the oracle and the signed difference here agree bit-for-bit.
5. **Ties.**
   - Within one center, `_min_alive_idx` returns the smallest `line_idx` still alive. Each box has a unique idx, and lazy deletion pops only entries with `alive == False`. Heap non-emptiness holds because count > 0 implies at least one alive entry. Each entry is pushed once and popped at most once.
   - Across centers (equal distance left and right), the smaller of the two `_min_alive_idx` values wins. This equals the global smallest idx among all boxes at the minimal distance, because only those two centers can attain it.
6. **`len(active) == 1` fast path.** `active_by_end` has exactly one entry and it is the answer. This is correct.
7. **F-M4-3.** Words carry `w_ord` (raw index). Each line is sorted by `(x0, w_ord)`. The oracle appends in raw order and uses a stable sort by `x0`, so the orders are identical. This includes equal `x0`.
8. **Source mapping.** `w_ord` indexes the raw `words` list, so empty-text words are skipped but keep their original ordinals. Outputs are `(text, x0, x1)` tuples per `line_idx`. `None` boxes keep `None` slots. The `compact` retention rule is unchanged from the oracle.
9. **Worst-case time.** Sorting is O(W log W + L log L). Per word it does O(log L) for the bisect, two tree queries and one heap query, with O(1) amortized heap pops. Box admission and expiry are O(L log L) in total. The per-line sort and the gaps sort are O(W log W). Total is O((W+L) log(W+L)) on any geometry, because no step iterates over the active set. This is a proof by reading, not a benchmark.
10. **Memory.** The tree is O(L). Heaps are O(L). `per_line_indexed` and `sorted_words` are O(W), with W bounded by the page character limits upstream. Peak is O(W+L), same order as before. `compact` retains tuples only on candidate multi-column lines, so the memory rule is preserved.

## 3. Differential and scaling evidence

**My independent differential test (VERIFIED).** The oracle is the actual `b7e892d` `page_line_words` source, extracted from Git. It is compared against `fb440b7` by `repr` equality of the full result. Generators produce quantized coordinates, duplicate centers and `x0`, tall boxes up to 100 units, `None` boxes, empty or `None` word text, `start > end` boxes, and `boxes=None` or `words=[]`. NaN coordinates were included in some runs.

| Run | Cases | Mismatches |
|---|---|---|
| Finite only, 4 seeds (21-24) | 80,000 | **0** |
| Finite plus NaN, 4 seeds (11-14) | 80,000 | **0** |

The in-repo test (2,000 cases against an inline copy of the oracle) uses a different generator. I read it and it is a genuine parity check. The package's separate "40,000 raw" run was REPORTED and not re-run; my 160,000 cases stand in for it.

**One divergence found (LOW, informational, does not block).** With ±inf coordinates the new code differs from the b7e892d oracle. The finite guard drops a box or word with a non-finite top or bottom, whereas the old scan kept an inf-bottom box as covering. About 5% of the fuzz cases in my inf-enabled runs mismatched, all from this. NaN behaves identically. Whether a crafted PDF can yield ±inf coordinates through pdfplumber was NOT_VERIFIED. If reachable, the effect is that a word on a line with an inf coordinate loses column attribution, so the line falls back to non-column handling; no exception is raised. I classify it as non-blocking. A follow-up could clamp or document it.

**Large-parity check (VERIFIED).** At L=400, W=5,200, results are identical to the oracle in 5 of 5 shapes: plain, tall-half, tall-all, same-center and nested.

**Scaling (REPORTED by me as an experiment, not a proof).** I measured median-of-3 times for L = 2,500 / 5,000 / 10,000 / 20,000 / 40,000 at 13 words per line.

| Shape | Time at 40,000 lines | Doubling ratios |
|---|---|---|
| plain | 2.56 s | 1.64 to 2.16 |
| tall_half | 5.27 s | 1.97 to 2.67 |
| tall_all | 4.71 s | 2.09 to 2.60 |
| same_center | 1.62 s | 1.78 to 2.28 |
| nested | 4.50 s | 2.04 to 2.24 |

The ratios cluster near 2, consistent with O(n log n) rather than the former O(W·L) (the oracle's 2.55-2.80 s at 2,500 L falls to about 0.2 s here). This supports but does not prove the bound; section 2 item 9 is the proof.

**Real tall-glyph PDF (VERIFIED).** The package's 3,200-line PDF builder, 12,275 bytes, run through `extract_pdf_lines`, gives 1 page in **4.38 s** on this host. In R2 the same style of counterexample took 22.8 s, with 17.7 s in `page_line_words`. The live 2× HTTP structured endpoint call (package: 200 in 10.361 s) was NOT re-run because of the RAM gate.

## 4. Closure status

- **F-M4-2: CLOSED.** The residual O(W·A) active-set scan is replaced by tree and heap queries with a proof of O((W+L) log(W+L)) in section 2, backed by 160,000 differential cases at 0 mismatches and the scaling and real-PDF evidence above.
- **F-M4-3: CLOSED.** Equal-`x0` order now follows `(x0, raw word index)`, which is identical to the oracle's stable sort. My fuzz deliberately used repeated `x0` values; 0 mismatches.
- `tests/test_pdf_dos_hardening.py` (R2 N-1): the only remaining `skip` calls are platform-conditional (Windows Job Object tests, lines 523, 540, 809). The near-limit 94-page test now has a self-contained builder at line 604 and no external-file skip. The package's "0 skipped" on this Windows host is plausible (REPORTED; I did not re-run the file because of the RAM gate).

## 5. Findings

| ID | Severity | Item | Blocks? |
|---|---|---|---|
| N-R3-1 | LOW | Non-finite (±inf) coordinates are dropped by the new finite guard, unlike b7e892d. NaN matches. Reachability from real PDFs NOT_VERIFIED. | No |
| N-R3-2 | LOW | The in-repo test asserts wall-clock bounds (`t_2500 < 0.8`, ratio `<= 2.5`, extract `< 8 s`, HTTP `< 17 s`). These can flake on a loaded host. My measured ratios reached 2.67 at one doubling step in a different shape (the in-repo shape differs). | No |
| N-R3-3 | INFO | The package says "doubling ratio 2.129×" while its own assertion tolerates 2.5×. Both are consistent. | No |

## 6. Verification limitations (honest disclosure)

- **RAM gate.** Free physical memory on this host was about 5.47 GiB, below the 8 GiB threshold. I did not run the full backend suite (1,611 tests), the frontend suite, the 2× HTTP end-to-end, Chrome E2E, or `tests/test_pdf_dos_hardening.py` and `tests/test_unified_document.py` as pytest runs. Those results (128/128 targeted, 14/14 Phase A, 27/27 harness) are REPORTED by the package and not independently reproduced. The M4 verdict rests on code reading, my own oracle differential and scaling runs, and one real-PDF extraction (all VERIFIED here).
- Full post-integration regression remains deferred until the host has at least 8 GiB available.
- I did not read `SEC15B-R3-codex.md`, and I did not audit the SEC-B2 pre-scan hunks.
- The evidence JSON files were hash-verified, not content-re-derived.
- The scaling table is an experiment; the worst-case bound comes from the algorithmic argument.

AEDD-DONE
