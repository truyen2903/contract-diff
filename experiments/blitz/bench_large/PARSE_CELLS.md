# Table-cell budget sizing

A fresh child measured production table parsing and structured table diff with parse and table-diff cell limits set to admit the sample. Templates came from seven-column tables in the 100- and 200-page final synthetic PDFs. The sweep rendered those grids as pipe-delimited text, repeated them to the requested cell count, and changed the first quantity in each new table. Each replica had its own article, and the driver supplied the known corresponding node pair to table diff. Each row is one sample. Counts are per document, and times cover both sides. The child checked that all cells were parsed and charged by table diff.

| Cells per document | Tables per document | Parse s | Table diff s | Parse peak RSS MiB | Combined peak RSS MiB |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 4,004 | 58 | 0.060 | 0.159 | 30.6 | 32.0 |
| 12,047 | 178 | 0.239 | 0.464 | 43.5 | 46.8 |
| 40,019 | 598 | 0.806 | 1.759 | 88.6 | 98.5 |
| 120,008 | 1,795 | 2.175 | 5.066 | 215.7 | 245.5 |
| 400,001 | 5,985 | 7.798 | 16.377 | 661.3 | 759.0 |

[Raw samples](results/parse-cells-t20.json). Reproduce with:

```sh
/home/truien/contract-diff/.venv/bin/python experiments/blitz/bench_large/bench_parse_cells.py
```

The sweep isolates cell load. Its parse time includes document parsing, and its high-water RSS also includes the input, compact node conversion, and table-diff output. It excludes native PDF extraction, full alignment, B3, and response serialization. Each child ran sequentially with 12 GiB AS and a MemAvailable floor of 8 GiB. At 400k cells per document these stages alone used 24.2 s and 759 MiB, close to the full job envelope of 30 s and 768 MiB RSS.

The native [100-page raised sample](results/final-new-synth_100.raised.json) took 18.3 s end to end at 228 MiB peak RSS, including 0.485 s for parsing and 0.097 s for table diff. The native [200-page raised sample](results/final-new-synth_200.raised.json) already took 44.6 s at 435 MiB, including 0.986 s for parsing and 0.136 s for table diff. These runs used the historical 4,000-cell parser cap. Final synthetic documents have roughly 0.4 seven-column tables per page at 100–500 pages, or about 27 cells per page at the measured mean table size.

**Recommended rate for a future page-scaled policy: 40 cells per page per document, with a 4,000-cell floor to preserve the existing allowance for short, dense documents.** This covers the measured grid density with roughly 50% headroom and stays at 4,000 cells per document through the current 100-page production cap. That cell workload took 0.219 s and 32 MiB in the isolated sweep. The 200-page result bounds the recommendation to currently supported jobs. End-to-end support at higher page counts would require separate evidence for extraction and alignment. The table-diff budget independently counts cells across both documents. This change ships the fixed 4,000-cell parser default and an explicit environment override.
