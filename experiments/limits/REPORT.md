# Large-document budgets and worker measurements

The standard resource defaults are unchanged. Automatic increases apply to digital PDF comparisons when both documents have enough substantive, varied content. The selected volume and alignment tiers and the effective budget overrides are available only in the worker's INFO log and are not returned in the comparison response.

## Tier qualification

A page needs at least 150 unmasked non-whitespace characters and at least ten document-unique four-word sequences, covering at least 9% of its sequences. The volume gate counts qualifying pages and sums their non-whitespace characters. A node needs at least 20 non-whitespace characters, including at least 12 in the body after the structural label. The body must have at least one document-unique four-word sequence, covering at least 8% of its sequences. The alignment gate also counts the pages on which qualifying bodies start. Sequence counts are local to each document and are computed separately for pages and bodies.

The scan casefolds words and retains identifiers and quantities used in schedules. It runs in time proportional to the amount of text scanned. A single changed word affects at most four adjacent sequences. The minimum counts and percentages reduce the credit for copied text with sparse edits. Regression cases cover one-number page variants, two-word clause variants, and varied pages padded with near-duplicate clauses. A generated document with sufficiently varied content can still qualify, so qualification shares responsibility with work, time and memory limits.

Pair budgets use the lower eligible tier of the two documents. Alignment eligibility is capped by the pair's volume tier. Parser table-cell limits are resolved independently for each document.

| Budget | Standard | Medium | Large | XLarge ceiling |
|---|---:|---:|---:|---:|
| Qualifying pages and characters | — | 10 / 3,000 | 35 / 10,500 | 60 / 20,000 |
| Alignment bodies and start pages | — | 150 / 10 | 300 / 25 | 500 / 45 |
| Parser table cells per document | 4,000 | 4,000 or 6,000¹ | 8,000 | 12,000 |
| Table diff cells per pair | 4,000 | 8,000 | 16,000 | 24,000 |
| Table entities | 2,048 | 3,072 | 4,096 | 6,144 |
| B3 entities per pair | 512 | 2,500 | 5,000 | 8,000 |
| B3 entities per node | 64 | 128 | 160 | 160 |
| B3 candidate pairs per row² | 256 | 8,192 | 16,384 | 16,384 |
| B3 candidate pairs per comparison | 100,000 | 150,000 | 200,000 | 250,000 |
| B3 token operations | 20,000 | 60,000 | 120,000 | 200,000 |
| Recovery work | 500,000 | 600,000 | 750,000 | 1,000,000 |
| Alignment score work | 5,000,000 | 10,000,000 | 25,000,000 | 48,000,000 |
| Alignment candidate pairs | 50,000 | 50,000 | 60,000 | 75,000 |

¹ The 6,000-cell parser budget requires 20 qualifying pages and 6,000 qualifying characters.

² Each Hungarian entity subproblem also has a 1,024-cell cap. The aggregate row counter can include unchanged entities even when pairing is skipped.

Each worker reads and validates its environment when it imports configuration. A valid explicit value, including the standard default, pins that field. Before automatic tiering, only `MAX_PARSE_TABLE_CELLS` was configurable through the environment. It retains its range of 1 to 400,000. Automatic tiering added environment support for `MAX_ALIGNMENT_PAIRS`, `MAX_SCORE_WORK`, `MAX_RECOVERY_WORK`, `MAX_B3_ENTITIES_PER_NODE`, `MAX_B3_ENTITIES_TOTAL`, `MAX_B3_PAIR_CANDIDATES`, `MAX_B3_PAIR_CANDIDATES_TOTAL`, `MAX_B3_TOKEN_OPERATIONS`, `MAX_TABLE_CELLS_TOTAL`, and `MAX_TABLE_ENTITIES_TOTAL`. The upper bounds for `MAX_B3_ENTITIES_TOTAL` and `MAX_B3_PAIR_CANDIDATES` are 100,000 and 65,536 respectively. The other new variables are bounded by their automatic ceilings. Programmatic `config.MAX_*` values that differ from the built-in defaults also take precedence within that process.

## Compatibility and guardrails

- Retained-competition pruning, cached alignment keys, reused heading and masking work, and the one-to-one entity shortcut remain in place. The worker validates the structured result and measures its exact serialized JSON size again. The pickle size check also remains in force.
- The automatic XLarge alignment caps fell from 55 million to 48 million score-work units and from 100,000 to 75,000 candidate pairs. For jobs using automatic comparison increases, the worker checks a cutoff about 26 seconds after the job starts. It shares the extraction clock and reserves time for serialization and result transfer. An exhausted cutoff returns `ALIGNMENT_BUDGET_EXCEEDED`.
- Exceeding parser or table diff budgets produces explicit table limitations and `PARTIAL` when a result can be returned. B3 budget failures report `SEMANTIC_ANALYSIS_INCOMPLETE` and leave affected rows unassessed.
- The outer limits remain 30 seconds, 768 MiB RSS, 1.5 GiB virtual address space, 100 PDF pages, 500,000 extracted characters per document, 3,000 structure nodes per document and 8 MiB for the compact result. PDF extraction runs before pair classification and can exhaust its own guards. The measurements below describe specific workloads. CPU cost varies between PDFs with the same page and work counts.

## Worker measurements

Measurements use `run_in_worker` with the production PDF job, process watchdogs and limits. Wall time includes process startup, file staging, extraction and receiving the result or error. Peak RSS is the Linux child-process high-water mark from `getrusage(RUSAGE_CHILDREN)` in a fresh runner process.

### PDF preflight residual (F1)

At `5b50988` (the same tree as `b040fa5`), the preflight stops operator padding that produces no output once the page or document budget is exhausted. Cheap fake text or graphics output can earn enough credit for padding to pass. Antigravity measured about 13–17 seconds per file for these inputs, or about 27–34 seconds of extraction work for two files. The credit mechanism provides no tighter time or memory bound. The worker stops the comparison at 30 seconds, with memory capped at 768 MiB RSS and 1.5 GiB address space. A legitimate 100-page file with dense rulings and short text at about 16,000 operators per page took a comparable 12.7 seconds. The credit design cannot distinguish these workloads by their cost.

Round 3 (`f32f7a7`) tried to close this gap by charging at least half of every page's operators to the 32,768-unit document budget. The resulting 65,536-operator cap refused the previous padding probes in 0.06–1.12 seconds per file. It also falsely refused the Cairo Vietnamese `synth_50`, `synth_75`, and `synth_100` contracts at roughly pages 46–47 with `PDF_RESOURCE_LIMIT_EXCEEDED`. The measured files had 72,461, 104,116, and 140,501 operators respectively. The 100-page example extracted 246,077 characters on `b040fa5`. A 100-page ReportLab schedule with 22 × 6 bordered cells per page was also falsely refused. `5b50988` reverted round 3, and the output-credit residual remains.

### Existing benchmark PDFs

The baseline column records the failures before automatic tiering. Current samples use the PDFs in the ignored `data/` directory. The external `real_50` pair was unavailable in this worktree. A separate generated PDF test exercises the raised B3 budget through the worker without relying on the local benchmark files.

| Pair | Prior baseline | Current worker result | Wall s | Peak RSS MiB | Score work | Alignment pairs |
|---|---|---|---:|---:|---:|---:|
| `synth_25` | Semantic `PARTIAL` | **COMPLETE** | 3.78 | 92.9 | 3,810,610 | 4,698 |
| `synth_50` | `ALIGNMENT_BUDGET_EXCEEDED` | **COMPLETE** | 8.79 | 135.0 | 13,699,060 | 14,371 |
| `synth_75` | `ALIGNMENT_BUDGET_EXCEEDED` | **COMPLETE** | 13.18 | 174.9 | 27,195,520 | 36,472 |
| `synth_100` | `ALIGNMENT_BUDGET_EXCEEDED` | **COMPLETE** | 18.82 | 225.1 | 42,612,483 | 63,363 |

Classifying the two already-parsed `synth_100` trees took a median of 346 ms across 20 calls (336–352 ms). This excludes PDF extraction and parsing.

### Generated 100-page stress pairs

The pairs add PDF operators, varied legal text, dense entity rows, changed grids or unmatched clauses to reach different stages. Each row reports one fresh worker run. A hard refusal stops later stages, so the counters come from separate workloads.

| Case | Worker result | Wall s | Peak RSS MiB | Highest targeted work observed |
|---|---|---:|---:|---|
| `ceiling_joint` | `RESULT_TOO_LARGE` | 23.11 | 294.5 | 47,674,475 score work, 24,000 table cells, 6,144 table entities, 6,000 B3 entities |
| `ceiling_slow_mixed` | Tier time cutoff | 26.15 | 188.8 | 47,674,475 score work, 24,000 table cells, 6,144 table entities, 3,150 B3 entities |
| `ceiling_deadline` | Tier time cutoff | 26.19 | 171.1 | Per-glyph PDF with 1.15 million extra graphics operators per side. The cutoff fired during alignment. |
| `ceiling_recovery_dense` | `RESULT_TOO_LARGE` | 11.19 | 266.6 | 965,560 recovery work, 21,600 table cells, 6,144 table entities |
| `ceiling_b3_exact` | Semantic `PARTIAL` | 19.89 | 174.2 | 12,000 parsed table cells per side, 7,996 B3 entities before attempting 8,002 |
| `ceiling_b3_candidates` | Semantic `PARTIAL` | 7.40 | 173.3 | 244,568 aggregate B3 pairs before attempting 250,968 |
| `ceiling_b3_tokens` | Semantic `PARTIAL` | 7.91 | 189.9 | 199,623 B3 token operations before attempting 200,718 |
| `ceiling_pairs` | `ALIGNMENT_BUDGET_EXCEEDED` | 4.50 | 172.4 | 65,185 alignment pairs before a batch would take the total to 83,062 |

The slowest measured refusal was 26.19 seconds. The highest measured peak RSS was 294.5 MiB on the separate mixed case that reached serialization. Other mixed variants with denser edited entity rows hit the existing two-million index-posting cap during alignment.

To reproduce, run these commands with the project interpreter. The optional worker counters record budget use and effective limits without changing scorer behavior. Generated PDF inputs remain local.

```sh
run_case() {
    case_name="$1"
    shift
    python experiments/limits/stress_pdfs.py "experiments/limits/data/$case_name" "$@"
    python experiments/limits/measure.py --pair "$case_name" --mode worker --worker-counters
}

run_case ceiling_joint --extra-ops 13200
run_case ceiling_slow_mixed --extra-ops 14500
run_case ceiling_deadline --clauses 13 --title-words 3 --dense-entities 8 --per-glyph --extra-ops 11500
run_case ceiling_recovery_dense --title-words 2 --clauses 8 --body-words 3 --semantic-changes 0 \
    --orphan-every 13 --preamble-pages 10 --preamble-lines 220
run_case ceiling_b3_exact --identical --dense-entities 65 --clauses 5 --body-words 5 \
    --padding-lines 14 --extra-ops 11000
run_case ceiling_b3_candidates --identical --dense-entities 80 --clauses 5 --body-words 5 --padding-lines 14
run_case ceiling_b3_tokens --identical --padding-lines 15
run_case ceiling_pairs --title-words 2 --clauses 6 --body-words 3 --dense-entities 31 \
    --table-rows 16 --semantic-changes 600
```

The full suite reported 1,994 passed and 5 skipped. Its local runner used anonymous pipes for asyncio wakeups because the sandbox blocks socket writes.
