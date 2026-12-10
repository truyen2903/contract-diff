# Final Candidate Status (`aedd/final-candidate`)

## Branch and commit provenance

- **Branch**: `aedd/final-candidate` (not yet merged into `main`; independent approval of the release candidate as a whole is pending).
- **Base of reviewed diff**: `95aabb5` (`95aabb53c63dc58937346d4839950a029cfca862`).
- **Final documentation commit**: Pending during this working-tree review; once committed, the final commit hash and verification results will be recorded by the release verifier in [Verification on final commit](#verification-on-final-commit).
- **Last application-code commit**: `6223526` (`aedd/ui-fix`). Every subsequent commit on `aedd/final-candidate` (`42e56dc`, `7b815d8`, `95aabb5`) and the uncommitted documentation diff on top of `95aabb5` modify documentation files only.

## Code parity since `6223526`

`app/`, `frontend/`, `tests/`, and `requirements.txt` are byte-identical between `6223526` and the docs-only commits after it on `aedd/final-candidate`.

- Verified command: `git diff --stat 6223526 HEAD -- app frontend tests requirements.txt`
- Result at `95aabb5`: empty output (`0` files changed).
- Working-tree check after documentation-only edits (`git diff --stat 6223526 -- app frontend tests requirements.txt`): empty output (`0` files changed).

## Evidence by tested revision

- **EXPERIMENTAL OCR measurements (`6223526`)**: Measured on `6223526` with Tesseract 5.5.0 (`vie+eng`) and Python 3.14.4 (recorded in `experiments/ocr/real/RESULTS-CANDIDATE.md` in the `6223526` measurement worktree), summarized in [docs/PRODUCT-LIMITS.md](../docs/PRODUCT-LIMITS.md#experimental-ocr-measurements-and-practical-advice) and [README.md](../README.md#experimental-ocr-limits-measurements-and-practical-advice).
- **Browser Final Acceptance (`42e56dc`)**: **APPROVED** on `42e56dc` (`Merge: 6223526 7114dd7`; headless Chromium via Playwright, scenarios `S1–S8` PASS, `0` BLOCKER, `0` MAJOR, `2` non-blocking MINOR observations `D-06` and `D-07`; prior defects `D-01`–`D-05` closed).
- **Demo walkthrough verification (`42e56dc`)**: Scenarios 1–7 in [docs/DEMO.md](../docs/DEMO.md) were verified against `42e56dc` via the real FastAPI multipart route and comparison workers over an in-process ASGI transport, a React DOM harness, local pdf.js rendering on a local canvas, and an offline Vite build.
- **Automated suites, clean-clone install, and release scans (pending final commit)**: Not claimed against `6223526`; see [Verification on final commit](#verification-on-final-commit) below, which the release verifier fills with measured results on the final documentation commit.

## Verification on final commit

Verification used a fresh local clone checked out at final documentation commit `27cfb7d` (diff based on `95aabb5`).

| Check | Result | Commit | Date |
| --- | --- | --- | --- |
| Backend suite (`pytest`) | PASS, 2,239 passed, 6 skipped, 2 warnings (210.55 s reported) | `27cfb7d` | 2026-12-11 |
| Frontend `vitest` (`npm --prefix frontend test`) | PASS, 211 tests in 20 files (3.67 s reported) | `27cfb7d` | 2026-12-11 |
| Frontend `tsc` (`npm --prefix frontend run typecheck`) | PASS (0.61 s wall time) | `27cfb7d` | 2026-12-11 |
| Frontend `oxlint` (`npm --prefix frontend run lint`) | PASS (0.14 s wall time) | `27cfb7d` | 2026-12-11 |
| Frontend `build` (`npm --prefix frontend run build`) | PASS, 2,345 modules transformed (2.56 s wall time) | `27cfb7d` | 2026-12-11 |
| Clean-clone install | PASS, venv 1.35 s + pip 43.59 s (44.94 s backend), npm ci 1.79 s | `27cfb7d` | 2026-12-11 |
| Live API smoke, plain text | PASS, HTTP 200, 100,000,000 → 120,000,000 VND | `27cfb7d` | 2026-12-11 |
| Live API smoke, fixture PDFs | PASS, HTTP 200, 12,000,000 → 15,000,000 VND with page evidence | `27cfb7d` | 2026-12-11 |
| Secret scan | 0 secrets found (0 private-key markers, 0 provider token formats, 0 credential assignments/URL literals, 0 owner email variants); 524 absolute home-path mentions in 35 files (512 under `docs/`, mostly `docs/implementation/reviews/`, 12 in retained experiment scripts) — not secrets, left unedited, acceptable for the Private repository, must be removed before any public release | `917beb8` | 2026-12-11 |
| Third-party scan | 21 distinct file/indicator pairs in 10 files (all provenance references or generic license status literals); no original PDF filename, source URL, or tender document passage matched (22 occurrences in 11 files are two overlapping windows of a standard contract-counterparts boilerplate sentence also in pilot source S06) | `917beb8` | 2026-12-11 |

The secret and third-party scans were run on snapshot commit `917beb8` (child of `268073b`, filtered from candidate `24272fd` to 507 tracked files).
