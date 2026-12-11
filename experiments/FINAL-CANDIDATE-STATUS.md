# Final Candidate Status (`aedd/final-candidate`)

## Branch and commit provenance

- **Branch**: `aedd/final-candidate` (not yet merged into `main`; independent approval of the release candidate as a whole is pending).
- **Base of reviewed diff**: `95aabb5` (`95aabb53c63dc58937346d4839950a029cfca862`).
- **Documentation verification revision**: `27cfb7d`, with results below.
- **OCR measurement revision**: `6223526` (`aedd/ui-fix`). The Experimental OCR UI label was added afterward on `aedd/ocr-label`. The release verifier records the commit hash of the label branch tip in [Verification on final commit](#verification-on-final-commit).
- **Private snapshot base**: `a872915b057b5a8275e5655e9e84e1b81d684f23` (snapshot parent), rebuilt from candidate `2a4d24977309253813426bdd247c54a9f3684cd1`.

## Code provenance since `6223526`

`app/`, `tests/`, `requirements.txt`, and the frontend dependency manifests are unchanged since `6223526`. Changes under `frontend/src/` are limited to the Experimental OCR label and its tests.

## Evidence by tested revision

- **EXPERIMENTAL OCR measurements (`6223526`)**: Measured on `6223526` with Tesseract 5.5.0 (`vie+eng`) and Python 3.14.4 (recorded in `experiments/ocr/real/RESULTS-CANDIDATE.md` in the `6223526` measurement worktree), summarized in [docs/PRODUCT-LIMITS.md](../docs/PRODUCT-LIMITS.md#experimental-ocr-measurements-and-practical-advice) and [README.md](../README.md#experimental-ocr-limits-measurements-and-practical-advice).
- **Browser Final Acceptance (`42e56dc`)**: **APPROVED** on `42e56dc` (`Merge: 6223526 7114dd7`; headless Chromium via Playwright, scenarios `S1–S8` PASS, `0` BLOCKER, `0` MAJOR, `2` non-blocking MINOR observations `D-06` and `D-07`; prior defects `D-01`–`D-05` closed).
- **Demo walkthrough verification (`42e56dc`)**: Scenarios 1–7 in [docs/DEMO.md](../docs/DEMO.md) were verified against `42e56dc` via the real FastAPI multipart route and comparison workers over an in-process ASGI transport, a React DOM harness, local pdf.js rendering on a local canvas, and an offline Vite build.
- **Automated suites, clean-clone install, and release scans**: The tested revisions are listed in [Verification on final commit](#verification-on-final-commit).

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

## Verification on cf14978 (Experimental OCR label)

Verification used a fresh local clone at `cf14978` on 2026-12-11.

| Check | Result | Commit | Date |
| --- | --- | --- | --- |
| Backend suite (`pytest`) | PASS, 2,239 passed, 6 skipped, 2 warnings (212.94 s reported) | `cf14978` | 2026-12-11 |
| Frontend `vitest` (`npm --prefix frontend test`) | PASS, 228 tests in 20 files (4.89 s reported) | `cf14978` | 2026-12-11 |
| Frontend `tsc` (`npm --prefix frontend run typecheck`) | PASS (1.33 s wall time) | `cf14978` | 2026-12-11 |
| Frontend `oxlint` (`npm --prefix frontend run lint`) | PASS (0.32 s wall time) | `cf14978` | 2026-12-11 |
| Frontend `build` (`npm --prefix frontend run build`) | PASS, 2,347 modules transformed (3.68 s wall time) | `cf14978` | 2026-12-11 |
| Clean-clone install | PASS, venv 1.684 s + pip 38.017 s, npm ci 2.353 s | `cf14978` | 2026-12-11 |
| Live API smoke, plain text | PASS, HTTP 200, 100,000,000 → 120,000,000 VND | `cf14978` | 2026-12-11 |
| Live API smoke, fixture PDFs | PASS, HTTP 200, 12,000,000 → 15,000,000 VND with page 1 evidence on both sides | `cf14978` | 2026-12-11 |
| Offline headless Chromium, image-only PDFs | PASS, **OCR thử nghiệm (Experimental)** visible in the result summary. OCR response status was `FAILED` with `OCR_FAILED` and `OCR_LOW_QUALITY_PAGE`. | `cf14978` | 2026-12-11 |
| Offline headless Chromium, digital PDF fixtures | PASS, zero OCR label matches and both expected values rendered | `cf14978` | 2026-12-11 |

The OCR measurements remain from `6223526`, `app/` is unchanged since that revision, and `frontend/src/` changed only for the label and its tests (`git diff --stat 6223526 cf14978 -- app/ frontend/src/` shows 20 files, all in `frontend/src/`, with 511 insertions and 48 deletions).
