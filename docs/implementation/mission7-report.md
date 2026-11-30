# ContractDiff Mission #7 release candidate

Recorded 2026-11-21 on `phase-a-hardening` at `e2df6c2dfeed7ca3531d82dc917a56bcca903b15`.

The local Windows release candidate passed regression and the real browser delivered standalone HTML reports from PDF and text comparisons. The scientific admission gate now requires sourced families and independent evidence. Fresh Linux and remote CI remain open release gates.

## Repository and native Codex reviews

The [initial Git inventory](mission7-initial-git.txt) captures the full starting state. The index still contains eleven staged Python cache deletions. The scoped credential scan returned no matches and the only checked office/document binaries were the two controlled PDF fixtures. The [commit plan](mission7-commit-plan.md) records exact baseline paths, commit order and exclusions.

- `m7_release` reproduced tree-key collisions with real comparison results and showed CRLF conversion would change all 12 transcript and gold digests.
- `m7_ci` reviewed worker, request-size, timeout, CSP and dependency controls and ran 99 targeted Windows tests. No new critical security defect was confirmed.
- `m7_dataset` checked official form sources, reviewed the final admission gate and ran 19 governance and alignment tests.
- `m7_browser` executed the comparison and download scenarios and reran the repository browser harness successfully.

The native runtime allowed three concurrent investigations. The fourth was started when a slot opened.

## Fixes

- Added and deleted articles could share local IDs and therefore shared disclosure state. The component test reproduced duplicate keys and incorrect collapse behavior. Using both IDs fixed the case.
- Raw-byte dataset hashes could drift after Windows checkout. Git now pins LF for the current hashed text files and manifest. `git check-attr eol` returned `lf` for the manifest, transcript and gold samples.
- The scientific gate accepted a locked, nominally approved manifest without source or adjudication evidence. A failing test reproduced it. The gate now requires sourced contracts, verified independence, independent annotation and three evidence references while preserving engineering-only validation.
- The demo documentation now describes the same-origin proxy. Frontend environment overrides are ignored by Git, with the example retained. Cross-origin hosting requires CSP and CORS review.

## Browser vertical slice

Run both terminal commands from the repository root, then run the harness in a third terminal. Playwright must be installed in a location resolvable by the harness or supplied as an absolute module path via `CONTRACTDIFF_PLAYWRIGHT_MODULE`. The verified runner used Playwright 1.66.0-alpha-2026-11-18 and Chrome 157.0.8103.79.

```powershell
& .venv/Scripts/python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 18071
```

```powershell
$env:CONTRACTDIFF_API_TARGET='http://127.0.0.1:18071'
npm --prefix frontend run dev -- --host 127.0.0.1 --port 15171
```

```powershell
node frontend/scripts/release-browser-check.cjs
```

- **VERIFIED_BROWSER_SYNTHETIC_EVENT**. Chrome dispatched PDF `DataTransfer` events with fixture bytes to both drop zones. Both filenames appeared, the actual structured PDF POST returned 200, and the UI displayed 10 structural nodes and `Trang 1`. The event reported `isTrusted=false`.
- **VERIFIED_REAL_BROWSER**. Chrome accepted the export confirmation and saved one report per comparison mode. Strict UTF-8 decoding, old and new source pages, VND values, priority labels, markup escaping and restrictive CSP checks passed. Both files opened offline and made zero HTTP(S) requests. The runner used approved execution after Chrome renderer failures under default sandbox permissions. Chromium's own sandbox remained enabled.
- PDF report was 4,976 bytes, SHA-256 `962c7ece2ba7c15cb98af4ade24238412d9676d184df5650b2a31f428182c7a3`. Text report was 1,982 bytes, SHA-256 `05bd6f1a4289fcd9bc15773e37ca4a6d7fe56340c77a81b95a33dc58733cfa6b`.
- At 1440×900, 1024×768, 768×1024, 390×844 and 320×568 the PDF results fit the viewport with no visible main button or article crossing its bounds.
- Invalid PDF browser handling was verified in Mission #6. Operating-system-native file drag was outside this browser-generated check. Maximum-volume UI rendering remains unmeasured.

## Regression and CI

| Check | Observed result |
| --- | --- |
| `python -m pytest -q -p no:cacheprovider --basetemp <unique writable path> --tb=short` | Exit 0, 383 passed in 60.38 s |
| `npm --prefix frontend test` | Exit 0, 9 passed in 4 files |
| Frontend `typecheck`, `lint` and `build` | All exit 0 |
| `python -m experiments.check_phase_a_compat` | Exit 0, 14/14 matched |
| `python -m experiments.check_alignment_data` | Exit 0, zero transcript/gold hash mismatches, six pending, ineligible |
| Structure pilot and alignment engineering smoke | Completed. Alignment explicitly reported `research_eligible=false` |
| `python -m pip check` | Exit 0 |
| `npm --prefix frontend audit --omit=dev --fetch-retries=0 --fetch-timeout=7000` | Exit 1, registry advisory request failed |
| CI YAML | Windows/Linux Python 3.14 and Ubuntu Node 24 jobs verified by inspection and parser. Remote candidate run unverified |
| Linux | WSL distribution unavailable and Docker pipe access denied. Mission #6 observed 380 passed and 2 skipped on Python 3.12.3 |

## Research intake

The inventory holds six engineering families at 6/0/0. All six are ineligible for scientific use. The `8/7/15` scientific split is unlocked. The [intake and experiment workflow](../../data/mission7-research-workflow.md) ranks construction, housing and public-sector contract forms, defines family lineage, and records permissions, provenance and annotation steps. The ranked register contains metadata only and the dataset manifest retains its original bytes.

RQ1 and RQ2 engineering evaluators are executable. Before scientific evaluation, authenticate family and transcript membership against the locked manifest, require the lock for holdout use, and verify the RQ3 semantic scorer. The author must approve source permissions, privacy screening, gold and adjudication, and the final split and publication.

## Release disposition

Local Windows and browser gates passed. Cross-platform release certification remains pending fresh Linux and remote verification. The planned commit boundaries are ready for author inspection. The current branch and index were preserved. No commit or push was performed.
