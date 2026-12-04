### Wall/RSS/status per pair x mode
| pair | mode | result | wall s | peak RSS MB | nodes old/new | tripped / reason | stages (extract, align, other) |
|---|---|---|---|---|---|---|---|
| real_100 | prod_direct | AlignmentBudgetError | 21.5 | 532 | -/- | STAGE1_ARTICLE: score_work 5002325 > 5000000 | 20.711, 0.532, 0.2 |
| real_100 | prod_worker | AlignmentBudgetError | 21.9 | 593 | -/- | STAGE1_ARTICLE: score_work 5002325 > 5000000 | -, -, 0 |
| real_100 | raised | PARTIAL | 23.5 | 608 | 261/248 | SEMANTIC_ANALYSIS_INCOMPLETE B3 entity pairing limit exceeded | 21.508, 1.381, 0.6 |
| real_100 | raised1000 | COMPLETE | 23.0 | 609 | 261/248 |   | 20.382, 1.369, 1.3 |
| real_200 | prod_direct | PDFPageLimitError | 0.0 | 47 | -/- | Tệp PDF vượt quá 100 trang | 0.044, -, 0 |
| real_200 | prod_worker | PDFPageLimitError | 0.4 | 67 | -/- | Tệp PDF vượt quá 100 trang | -, -, 0 |
| real_200 | raised | COMPLETE | 54.5 | 1007 | 597/579 |   | 49.005, 4.027, 1.5 |
| real_200 | raised1000 | COMPLETE | 56.2 | 1007 | 597/579 |   | 49.625, 4.899, 1.6 |
| real_50 | prod_direct | AlignmentBudgetError | 13.9 | 497 | -/- | STAGE1_ARTICLE: score_work 5000144 > 5000000 | 13.33, 0.447, 0.1 |
| real_50 | prod_worker | AlignmentBudgetError | 14.3 | 635 | -/- | STAGE1_ARTICLE: score_work 5000144 > 5000000 | -, -, 0 |
| real_50 | raised | PARTIAL | 14.6 | 497 | 155/154 | SEMANTIC_ANALYSIS_INCOMPLETE B3 entity pairing limit exceeded | 13.27, 0.934, 0.4 |
| real_50 | raised1000 | COMPLETE | 14.9 | 497 | 155/154 |   | 13.353, 0.919, 0.6 |
| real_500 | prod_direct | PDFPageLimitError | 0.1 | 48 | -/- | Tệp PDF vượt quá 100 trang | 0.055, -, 0 |
| real_500 | prod_worker | PDFPageLimitError | 0.6 | 68 | -/- | Tệp PDF vượt quá 100 trang | -, -, 0 |
| real_500 | raised | AlignmentBudgetError | 120.6 | 2357 | -/- | STAGE1_ARTICLE: score_work 100006791 > 100000000 | 107.57, 11.872, 1.0 |
| real_500 | raised1000 | COMPLETE | 143.0 | 2357 | 1471/1431 |   | 103.63, 34.943, 4.3 |
| synth_100 | prod_direct | AlignmentBudgetError | 12.0 | 205 | -/- | STAGE1_ARTICLE: pairs 72135 > 50000 | 10.526, 0.906, 0.5 |
| synth_100 | prod_worker | AlignmentBudgetError | 12.4 | 225 | -/- | STAGE1_ARTICLE: pairs 72135 > 50000 | -, -, 0 |
| synth_100 | raised | COMPLETE | 22.1 | 283 | 1822/1822 |   | 10.505, 9.104, 2.4 |
| synth_100 | raised1000 | COMPLETE | 21.5 | 281 | 1822/1822 |   | 10.318, 8.77, 2.4 |
| synth_200 | prod_direct | PDFPageLimitError | 0.0 | 42 | -/- | Tệp PDF vượt quá 100 trang | 0.025, -, 0 |
| synth_200 | prod_worker | PDFPageLimitError | 0.3 | 62 | -/- | Tệp PDF vượt quá 100 trang | -, -, 0 |
| synth_200 | raised | AlignmentBudgetError | 33.8 | 420 | -/- | STAGE1_ARTICLE: score_work 100000931 > 100000000 | 21.216, 11.426, 1.0 |
| synth_200 | raised1000 | COMPLETE | 57.3 | 586 | 3620/3620 |   | 21.002, 31.465, 4.7 |
| synth_50 | prod_direct | AlignmentBudgetError | 6.6 | 124 | -/- | STAGE1_ARTICLE: score_work 5000585 > 5000000 | 5.595, 0.772, 0.3 |
| synth_50 | prod_worker | AlignmentBudgetError | 7.3 | 144 | -/- | STAGE1_ARTICLE: score_work 5000585 > 5000000 | -, -, 0 |
| synth_50 | raised | COMPLETE | 9.0 | 150 | 918/918 |   | 5.347, 2.392, 1.2 |
| synth_50 | raised1000 | COMPLETE | 9.0 | 150 | 918/918 |   | 5.346, 2.402, 1.2 |
| synth_500 | prod_direct | PDFPageLimitError | 0.0 | 43 | -/- | Tệp PDF vượt quá 100 trang | 0.045, -, 0 |
| synth_500 | prod_worker | PDFPageLimitError | 0.4 | 62 | -/- | Tệp PDF vượt quá 100 trang | -, -, 0 |
| synth_500 | raised | AlignmentBudgetError | 60.4 | 1071 | -/- | STAGE1_ARTICLE: pairs 1767782 > 1000000 | 52.605, 4.955, 2.7 |
| synth_500 | raised1000 | COMPLETE | 308.7 | 2126 | 9139/9139 |   | 56.671, 239.423, 12.4 |

### Accuracy (synthetic, injected edits)
| pair | mode | numeric found | all found | per type | FP clause rows | FP word chg | FP table rows | FP cells |
|---|---|---|---|---|---|---|---|---|
| synth_100 | raised | 30/30 | 50/50 | prosenumeric:20/20, tablenumeric:10/10, clausemoved:2/2, clausedeleted:4/4, clauseadded:4/4, rowadded:4/4, rowdeleted:4/4, rowreordered:2/2 | 0 | 0 | 2 | 0 |
| synth_100 | raised1000 | 30/30 | 50/50 | prosenumeric:20/20, tablenumeric:10/10, clausemoved:2/2, clausedeleted:4/4, clauseadded:4/4, rowadded:4/4, rowdeleted:4/4, rowreordered:2/2 | 0 | 0 | 2 | 0 |
| synth_200 | raised1000 | 54/60 | 93/100 | prosenumeric:37/40, tablenumeric:17/20, clausemoved:3/4, clausedeleted:8/8, clauseadded:8/8, rowadded:8/8, rowdeleted:8/8, rowreordered:4/4 | 7 | 0 | 0 | 0 |
| synth_50 | raised | 15/15 | 27/27 | prosenumeric:10/10, tablenumeric:5/5, clausemoved:2/2, clausedeleted:2/2, clauseadded:2/2, rowadded:2/2, rowdeleted:2/2, rowreordered:2/2 | 0 | 0 | 0 | 0 |
| synth_50 | raised1000 | 15/15 | 27/27 | prosenumeric:10/10, tablenumeric:5/5, clausemoved:2/2, clausedeleted:2/2, clauseadded:2/2, rowadded:2/2, rowdeleted:2/2, rowreordered:2/2 | 0 | 0 | 0 | 0 |
| synth_500 | raised1000 | 114/150 | 178/250 | prosenumeric:98/100, tablenumeric:16/50, clausemoved:9/10, clausedeleted:20/20, clauseadded:20/20, rowadded:6/20, rowdeleted:7/20, rowreordered:2/10 | 45 | 2 | 3 | 0 |

### Real-PDF page-level accuracy
real_100.raised probe recall deleted: 0.16666666666666666 deleted|modified: 1.0 {'UNCHANGED': 241, 'MODIFIED': 6, 'DELETED': 14, 'ADDED': 1} {}
real_100.raised1000 probe recall deleted: 0.16666666666666666 deleted|modified: 1.0 {'UNCHANGED': 241, 'MODIFIED': 6, 'DELETED': 14, 'ADDED': 1} {}
real_200.raised probe recall deleted: 0.25 deleted|modified: 0.7083333333333334 {'UNCHANGED': 554, 'MODIFIED': 15, 'DELETED': 23, 'MOVED': 5, 'ADDED': 5} {}
real_200.raised1000 probe recall deleted: 0.25 deleted|modified: 0.7083333333333334 {'UNCHANGED': 554, 'MODIFIED': 15, 'DELETED': 23, 'MOVED': 5, 'ADDED': 5} {}
real_50.raised probe recall deleted: 0.3333333333333333 deleted|modified: 1.0 {'UNCHANGED': 139, 'MODIFIED': 4, 'MOVED': 10, 'DELETED': 2, 'ADDED': 1} {}
real_50.raised1000 probe recall deleted: 0.3333333333333333 deleted|modified: 1.0 {'UNCHANGED': 139, 'MODIFIED': 4, 'MOVED': 10, 'DELETED': 2, 'ADDED': 1} {}
real_500.raised1000 probe recall deleted: 0.3577981651376147 deleted|modified: 0.8715596330275229 {'UNCHANGED': 1354, 'MODIFIED': 36, 'DELETED': 42, 'MOVED': 35, 'MOVED_AND_MODIFIED': 4, 'ADDED': 2} {'PARAGRAPH_MOVE': 1}

### Self-compare
real_100.raised.self COMPLETE 22.7s {'changed_alignment_rows': 0, 'changed_table_rows': 0, 'relations': 0, 'total_changes': 0} 
real_200.raised.self COMPLETE 51.0s {'changed_alignment_rows': 0, 'changed_table_rows': 0, 'relations': 0, 'total_changes': 0} 
real_50.raised.self COMPLETE 14.3s {'changed_alignment_rows': 0, 'changed_table_rows': 0, 'relations': 0, 'total_changes': 0} 
real_500.raised.self AlignmentBudgetError 122.9s None STAGE1_ARTICLE: score_work 100000366 > 100000000
synth_100.raised.self COMPLETE 12.5s {'changed_alignment_rows': 0, 'changed_table_rows': 0, 'relations': 0, 'total_changes': 0} 
synth_200.raised.self COMPLETE 25.3s {'changed_alignment_rows': 0, 'changed_table_rows': 0, 'relations': 0, 'total_changes': 0} 
synth_200.raised1000.self COMPLETE 24.8s {'changed_alignment_rows': 0, 'changed_table_rows': 0, 'relations': 0, 'total_changes': 0} 
synth_50.raised.self COMPLETE 6.4s {'changed_alignment_rows': 0, 'changed_table_rows': 0, 'relations': 0, 'total_changes': 0} 
synth_500.raised.self PARTIAL 65.2s {'changed_alignment_rows': 0, 'changed_table_rows': 0, 'relations': 0, 'total_changes': 0} 
synth_500.raised1000.self COMPLETE 61.9s {'changed_alignment_rows': 0, 'changed_table_rows': 0, 'relations': 0, 'total_changes': 0} 

### Exponents (raised1000 non-self runs)
synth wall 50->100: exponent 1.26 (9.0 -> 21.5)
synth align 50->100: exponent 1.87 (2.4 -> 8.8)
synth extract 50->100: exponent 0.95 (5.3 -> 10.3)
synth rss 50->100: exponent 0.91 (149.5 -> 281.5)
synth wall 100->200: exponent 1.41 (21.5 -> 57.3)
synth align 100->200: exponent 1.84 (8.8 -> 31.5)
synth extract 100->200: exponent 1.03 (10.3 -> 21.0)
synth rss 100->200: exponent 1.06 (281.5 -> 586.3)
synth wall 200->500: exponent 1.84 (57.3 -> 308.7)
synth align 200->500: exponent 2.21 (31.5 -> 239.4)
synth extract 200->500: exponent 1.08 (21.0 -> 56.7)
synth rss 200->500: exponent 1.41 (586.3 -> 2125.5)
synth wall log-log fit slope over [50, 100, 200, 500] 1.54
synth align log-log fit slope over [50, 100, 200, 500] 1.99
synth rss log-log fit slope over [50, 100, 200, 500] 1.15
real wall 50->100: exponent 0.63 (14.9 -> 23.0)
real align 50->100: exponent 0.57 (0.9 -> 1.4)
real extract 50->100: exponent 0.61 (13.4 -> 20.4)
real rss 50->100: exponent 0.29 (497.5 -> 608.6)
real wall 100->200: exponent 1.29 (23.0 -> 56.2)
real align 100->200: exponent 1.84 (1.4 -> 4.9)
real extract 100->200: exponent 1.28 (20.4 -> 49.6)
real rss 100->200: exponent 0.73 (608.6 -> 1007.5)
real wall 200->500: exponent 1.02 (56.2 -> 143.0)
real align 200->500: exponent 2.14 (4.9 -> 34.9)
real extract 200->500: exponent 0.80 (49.6 -> 103.6)
real rss 200->500: exponent 0.93 (1007.5 -> 2356.6)
real wall log-log fit slope over [50, 100, 200, 500] 1.01
real align log-log fit slope over [50, 100, 200, 500] 1.62
real rss log-log fit slope over [50, 100, 200, 500] 0.69

### Profile synth_200.raised1000.prof wall 169.5s status COMPLETE
- app/core/jobs.py:125(compare_structured_pdf_files)  ncalls=1 tot=0.012 cum=169.546
- app/core/jobs.py:83(structured_job)  ncalls=1 tot=0.002 cum=169.533
- experiments/blitz/bench_large/bench_child.py:39(w)  ncalls=14 tot=0.205 cum=169.467
- app/engines/compact_alignment.py:506(build_result)  ncalls=1 tot=0.008 cum=93.088
- app/engines/clause_aligner.py:905(align_documents)  ncalls=1 tot=0.065 cum=88.343
- app/engines/clause_aligner.py:449(assign)  ncalls=532 tot=1.083 cum=80.626
- app/extractors/pdf_extractor.py:980(extract_pdf_lines)  ncalls=2 tot=0.0 cum=71.343
- app/extractors/pdf_extractor.py:916(read_page_layouts)  ncalls=2 tot=0.108 cum=71.105
- ../contract-diff/.venv/lib/python3.14/site-packages/pdfminer/pdfinterp.py:1352(process_page)  ncalls=806 tot=0.002 cum=63.757
- ../contract-diff/.venv/lib/python3.14/site-packages/pdfminer/pdfinterp.py:1367(render_contents)  ncalls=806 tot=0.002 cum=63.75
- app/engines/clause_aligner.py:397(_compute_lex)  ncalls=354907 tot=0.686 cum=63.171
- ~:0(<built-in method math.fsum>)  ncalls=1488111 tot=13.605 cum=62.193
- app/engines/similarity.py:275(lexical_similarity)  ncalls=354910 tot=0.161 cum=62.107
- app/engines/similarity.py:269(cosine)  ncalls=709827 tot=0.471 cum=61.946
- app/engines/similarity.py:272(<genexpr>)  ncalls=230875245 tot=26.744 cum=48.234
- ../contract-diff/.venv/lib/python3.14/site-packages/pdfminer/psparser.py:573(nextobject)  ncalls=2897872 tot=5.399 cum=46.993
- app/extractors/pdf_extractor.py:141(_extract_page_fast)  ncalls=403 tot=0.774 cum=42.28
- ~:0(<built-in method builtins.hasattr>)  ncalls=1114673 tot=0.195 cum=35.988
- ../contract-diff/.venv/lib/python3.14/site-packages/pdfplumber/page.py:255(layout)  ncalls=806 tot=0.002 cum=35.86
- ../contract-diff/.venv/lib/python3.14/site-packages/pdfminer/pdfinterp.py:1387(execute)  ncalls=403 tot=1.529 cum=35.831
- ../contract-diff/.venv/lib/python3.14/site-packages/pdfminer/psparser.py:482(nexttoken)  ncalls=7689445 tot=7.816 cum=34.022
- app/extractors/pdf_extractor.py:599(_preflight_page)  ncalls=403 tot=0.002 cum=27.924
- app/extractors/pdf_extractor.py:515(execute)  ncalls=403 tot=1.459 cum=27.874
- ~:0(<method 'get' of 'dict' objects>)  ncalls=242063301 tot=22.338 cum=22.338
- app/engines/clause_aligner.py:415(_compute_title)  ncalls=100301 tot=0.158 cum=15.375
tottime top:
- /home/truien/contract-diff-table-diff/app/engines/similarity.py:272(<genexpr>)  ncalls=230875245 tot=26.744
- ~:0(<method 'get' of 'dict' objects>)  ncalls=242063301 tot=22.338
- ~:0(<built-in method math.fsum>)  ncalls=1488111 tot=13.605
- /home/truien/contract-diff-table-diff/app/engines/similarity.py:281(title_similarity)  ncalls=104507 tot=9.009
- /home/truien/contract-diff/.venv/lib/python3.14/site-packages/pdfminer/psparser.py:482(nexttoken)  ncalls=7689445 tot=7.816
- /home/truien/contract-diff/.venv/lib/python3.14/site-packages/pdfminer/psparser.py:256(_parse_main)  ncalls=8183523 tot=5.95
- /home/truien/contract-diff/.venv/lib/python3.14/site-packages/pdfminer/psparser.py:573(nextobject)  ncalls=2897872 tot=5.399
- ~:0(<method 'append' of 'list' objects>)  ncalls=74187365 tot=4.462
- ~:0(<built-in method builtins.min>)  ncalls=56415389 tot=3.33
- /home/truien/contract-diff/.venv/lib/python3.14/site-packages/pdfminer/psparser.py:347(_parse_number)  ncalls=2762989 tot=3.218
