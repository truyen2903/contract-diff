## A. Production limits (default config; prod_worker = run_in_worker 30 s / 768 MiB / 1.5 GiB AS; prod_direct = no OS caps)

| pair | tree | prod_worker result | wall s | prod_direct result | wall s | self (prod_direct) |
|---|---|---|---|---|---|---|
| synth_10 | old | PARTIAL | 2.0 | PARTIAL | 1.6 | COMPLETE (0 changes) |
| synth_10 | new | PARTIAL | 2.0 | PARTIAL | 1.7 | COMPLETE (0 changes) |
| synth_25 | old | PARTIAL | 4.3 | PARTIAL | 4.0 | PARTIAL (0 changes) |
| synth_25 | new | PARTIAL | 4.3 | PARTIAL | 3.9 | PARTIAL (0 changes) |
| synth_50 | old | AlignmentBudgetError score_work 5,000,841 > 5,000,000 | 7.9 | AlignmentBudgetError score_work 5,000,841 > 5,000,000 | 7.5 | PARTIAL (0 changes) |
| synth_50 | new | AlignmentBudgetError score_work 5,000,608 > 5,000,000 | 8.0 | AlignmentBudgetError score_work 5,000,608 > 5,000,000 | 7.5 | PARTIAL (0 changes) |
| synth_75 | old | AlignmentBudgetError score_work 5,000,320 > 5,000,000 | 11.0 | AlignmentBudgetError score_work 5,000,320 > 5,000,000 | 10.7 | PARTIAL (0 changes) |
| synth_75 | new | AlignmentBudgetError score_work 5,000,433 > 5,000,000 | 11.5 | AlignmentBudgetError score_work 5,000,433 > 5,000,000 | 11.1 | PARTIAL (0 changes) |
| synth_100 | old | AlignmentBudgetError score_work 5,000,766 > 5,000,000 | 13.3 | AlignmentBudgetError score_work 5,000,766 > 5,000,000 | 12.9 | PARTIAL (0 changes) |
| synth_100 | new | AlignmentBudgetError score_work 5,000,805 > 5,000,000 | 13.8 | AlignmentBudgetError score_work 5,000,805 > 5,000,000 | 13.3 | PARTIAL (0 changes) |
| synth_150 | old | PDFPageLimitError (page cap 100) | 0.4 | n/a | - |  |
| synth_150 | new | PDFPageLimitError (page cap 100) | 0.4 | n/a | - |  |
| synth_500 | old | PDFPageLimitError (page cap 100) | 0.5 | n/a | - |  |
| synth_500 | new | PDFPageLimitError (page cap 100) | 0.5 | n/a | - |  |
| real_50 | old | AlignmentBudgetError score_work 5,000,049 > 5,000,000 | 10.1 | AlignmentBudgetError score_work 5,000,049 > 5,000,000 | 9.6 |  |
| real_50 | new | PARTIAL | 10.0 | PARTIAL | 9.9 |  |
| real_100 | old | AlignmentBudgetError score_work 5,005,123 > 5,000,000 | 16.9 | AlignmentBudgetError score_work 5,005,123 > 5,000,000 | 15.7 |  |
| real_100 | new | PARTIAL | 16.8 | PARTIAL | 16.3 |  |
| real_200 | old | PDFPageLimitError (page cap 100) | 0.5 | n/a | - |  |
| real_200 | new | PDFPageLimitError (page cap 100) | 0.5 | n/a | - |  |

## B. Isolated raised-limit runs (budgets x1000, PDF caps x20, pages 2000, timeout 7200 s; child RLIMIT_AS 12 GiB)

| pair | tree | result | wall s | peak RSS MB | extract s | align_documents s | tables s | pairs | score_work | index_postings | prune_work | nodes old/new | table-diffs (status) |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| synth_10 | old | COMPLETE | 1.8 | 68 | 1.363 | 0.188 | 0.008 | 1,544 | 1,002,562 | 37,349 | None | 140/141 | {'COMPLETE': 7, 'REFUSED_IRREGULAR': 3} |
| synth_10 | new | COMPLETE | 1.9 | 69 | 1.342 | 0.162 | 0.024 | 1,816 | 1,032,531 | 42,585 | 0 | 139/142 | {'COMPLETE': 6} |
| synth_25 | old | COMPLETE | 4.3 | 90 | 3.097 | 0.638 | 0.015 | 4,620 | 3,919,091 | 97,019 | None | 343/343 | {'COMPLETE': 17, 'REFUSED_IRREGULAR': 2} |
| synth_25 | new | COMPLETE | 4.3 | 94 | 3.126 | 0.545 | 0.035 | 4,972 | 3,857,153 | 101,751 | 0 | 344/345 | {'COMPLETE': 10} |
| synth_50 | old | COMPLETE | 13.6 | 133 | 9.853 | 2.242 | 0.021 | 14,287 | 14,601,757 | 166,608 | None | 749/750 | {'COMPLETE': 33, 'REFUSED_IRREGULAR': 4} |
| synth_50 | new | COMPLETE | 9.9 | 131 | 6.626 | 1.736 | 0.044 | 14,335 | 13,030,844 | 182,037 | 449221 | 742/744 | {'COMPLETE': 17, 'REFUSED_IRREGULAR': 3} |
| synth_75 | old | COMPLETE | 15.9 | 183 | 9.585 | 4.475 | 0.029 | 38,198 | 29,426,834 | 474,827 | None | 1073/1073 | {'COMPLETE': 46, 'REFUSED_IRREGULAR': 3} |
| synth_75 | new | COMPLETE | 15.0 | 178 | 9.348 | 3.346 | 0.059 | 37,934 | 26,746,652 | 495,767 | 773527 | 1066/1066 | {'COMPLETE': 24, 'REFUSED_IRREGULAR': 6} |
| synth_100 | old | COMPLETE | 20.3 | 230 | 11.222 | 6.692 | 0.044 | 59,304 | 44,936,384 | 677,093 | None | 1392/1394 | {'COMPLETE': 79, 'REFUSED_IRREGULAR': 2} |
| synth_100 | new | COMPLETE | 18.3 | 228 | 11.234 | 4.53 | 0.097 | 62,376 | 41,385,668 | 761,471 | 1114443 | 1389/1391 | {'COMPLETE': 40} |
| synth_150 | old | COMPLETE | 36.1 | 337 | 18.953 | 13.403 | 0.064 | 139,561 | 95,976,608 | 1,659,956 | None | 2048/2051 | {'COMPLETE': 109, 'REFUSED_IRREGULAR': 6} |
| synth_150 | new | COMPLETE | 30.3 | 327 | 17.663 | 8.701 | 0.128 | 146,342 | 89,025,502 | 1,899,666 | 2085432 | 2046/2049 | {'COMPLETE': 56, 'REFUSED_IRREGULAR': 4} |
| synth_200 | old | COMPLETE | 53.1 | 459 | 22.721 | 25.569 | 0.077 | 228,613 | 177,792,792 | 2,225,810 | None | 2811/2814 | {'COMPLETE': 131, 'REFUSED_IRREGULAR': 5} |
| synth_200 | new | COMPLETE | 44.6 | 435 | 23.215 | 16.212 | 0.136 | 228,986 | 164,888,995 | 2,333,204 | 3605198 | 2812/2815 | {'COMPLETE': 57, 'REFUSED_IRREGULAR': 7} |
| synth_300 | old | COMPLETE | 93.9 | 731 | 34.515 | 52.04 | 0.118 | 507,468 | 372,450,485 | 4,746,008 | None | 4116/4122 | {'COMPLETE': 191, 'REFUSED_IRREGULAR': 15} |
| synth_300 | new | COMPLETE | 76.4 | 660 | 33.993 | 34.82 | 0.134 | 524,177 | 349,527,138 | 5,367,451 | 6586994 | 4117/4122 | {'COMPLETE': 61} |
| synth_500 | old | COMPLETE | 215.9 | 1509 | 57.868 | 145.97 | 0.115 | 1,664,100 | 1,063,866,581 | 18,943,153 | None | 7048/7051 | {'COMPLETE': 193, 'REFUSED_IRREGULAR': 6} |
| synth_500 | new | PARTIAL | 167.8 | 1331 | 58.383 | 99.773 | 0.143 | 1,731,958 | 1,016,037,256 | 20,706,808 | 16505040 | 7049/7050 | {'COMPLETE': 60, 'REFUSED_IRREGULAR': 2} |
| real_50 | old | COMPLETE | 9.4 | 123 | 8.204 | 0.738 | 0.001 | 4,463 | 7,948,867 | 143,054 | None | 151/147 | {'COMPLETE': 1} |
| real_50 | new | COMPLETE | 9.0 | 122 | 8.153 | 0.158 | 0.027 | 409 | 1,030,022 | 16,661 | 0 | 45/44 | {'COMPLETE': 31, 'REFUSED_IRREGULAR': 2} |
| real_100 | old | COMPLETE | 15.6 | 165 | 13.951 | 0.946 | 0.001 | 6,481 | 9,467,250 | 224,703 | None | 173/168 | {'COMPLETE': 1} |
| real_100 | new | COMPLETE | 15.9 | 175 | 14.324 | 0.298 | 0.101 | 545 | 1,881,312 | 13,613 | 0 | 48/51 | {'COMPLETE': 87, 'REFUSED_IRREGULAR': 8} |
| real_200 | old | COMPLETE | 31.1 | 263 | 27.422 | 1.376 | 0.001 | 7,512 | 11,298,521 | 317,843 | None | 178/181 | {'COMPLETE': 1} |
| real_200 | new | PARTIAL | 32.4 | 256 | 27.133 | 0.55 | 0.26 | 578 | 3,265,704 | 53,041 | 0 | 50/49 | {'COMPLETE': 205, 'REFUSED_IRREGULAR': 48} |

## C. Accuracy vs injected truth (synthetic, raised mode). found/total

| size | tree | prose num | prose neg | table num | clause add/del/move | annex move | row ops | simultaneous | FP clause rows | FP other rows | FP word chg | FP table rows | FP cells | clause-row precision |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| 10 | old | 8/8 | 7/7 | 4/16 | 6/6 | 2/2 | 0/6 | 6/12 | 2 | 0 | 3 | 12 | 0 | 0.889 |
| 10 | new | 8/8 | 7/7 | 16/16 | 6/6 | 1/2 | 6/6 | 12/12 | 4 | 0 | 3 | 1 | 0 | 0.800 |
| 25 | old | 8/8 | 7/7 | 8/16 | 6/6 | 2/2 | 4/6 | 9/12 | 3 | 0 | 0 | 1 | 4 | 0.857 |
| 25 | new | 8/8 | 7/7 | 16/16 | 6/6 | 2/2 | 6/6 | 12/12 | 3 | 0 | 0 | 0 | 0 | 0.864 |
| 50 | old | 13/13 | 8/8 | 7/17 | 6/6 | 2/2 | 2/6 | 9/12 | 6 | 0 | 1 | 8 | 0 | 0.812 |
| 50 | new | 13/13 | 8/8 | 14/17 | 6/6 | 2/2 | 6/6 | 12/12 | 2 | 0 | 1 | 0 | 0 | 0.941 |
| 75 | old | 18/18 | 10/10 | 9/22 | 8/8 | 2/2 | 0/8 | 9/15 | 10 | 0 | 0 | 16 | 0 | 0.787 |
| 75 | new | 18/18 | 10/10 | 16/22 | 8/8 | 1/2 | 7/8 | 12/15 | 1 | 1 | 0 | 0 | 0 | 0.979 |
| 100 | old | 24/24 | 14/14 | 18/32 | 9/10 | 2/2 | 3/10 | 17/20 | 9 | 0 | 0 | 13 | 0 | 0.847 |
| 100 | new | 24/24 | 14/14 | 32/32 | 9/10 | 2/2 | 10/10 | 20/20 | 0 | 0 | 0 | 1 | 0 | 1.000 |
| 150 | old | 36/36 | 21/21 | 15/47 | 15/15 | 2/2 | 5/15 | 18/30 | 17 | 0 | 2 | 8 | 0 | 0.807 |
| 150 | new | 36/36 | 21/21 | 46/47 | 15/15 | 2/2 | 15/15 | 30/30 | 17 | 2 | 1 | 0 | 0 | 0.838 |
| 200 | old | 48/48 | 28/28 | 27/64 | 19/20 | 2/2 | 5/20 | 28/40 | 24 | 0 | 6 | 25 | 0 | 0.793 |
| 200 | new | 48/48 | 28/28 | 47/64 | 19/20 | 2/2 | 15/20 | 37/40 | 3 | 0 | 4 | 0 | 0 | 0.975 |
| 300 | old | 72/72 | 42/42 | 41/96 | 27/30 | 2/2 | 8/30 | 36/60 | 33 | 4 | 1 | 35 | 0 | 0.823 |
| 300 | new | 72/72 | 42/42 | 48/96 | 27/30 | 2/2 | 16/30 | 42/60 | 31 | 5 | 1 | 0 | 0 | 0.842 |
| 500 | old | 120/120 | 70/70 | 39/160 | 46/50 | 2/2 | 13/50 | 52/100 | 75 | 1 | 6 | 7 | 4 | 0.756 |
| 500 | new | 113/120 | 62/70 | 44/160 | 47/50 | 1/2 | 16/50 | 54/100 | 85 | 2 | 6 | 0 | 0 | 0.738 |

Table-numeric recall by kind and cause of misses (raised mode):

| size | tree | by kind found/total | miss causes |
|---|---|---|---|
| 10 | old | price 1/3, qty 1/5, note_date 0/1, note_months 1/2, note_negation 1/5 | {'table_refused:REFUSED_IRREGULAR': 5, 'node_paired_no_table_diff': 6, 'table_complete_row_missing_in_diff': 1, 'row:table_refused:REFUSED_IRREGULAR': 3, 'row:table_complete_row_missing_in_diff': 1, 'row:node_paired_no_table_diff': 2} |
| 10 | new | price 3/3, qty 5/5, note_date 1/1, note_months 2/2, note_negation 5/5 | {} |
| 25 | old | price 2/5, qty 2/3, note_date 0/1, note_percent 2/2, note_negation 2/5 | {'node_paired_no_table_diff': 6, 'table_refused:REFUSED_IRREGULAR': 1, 'table_complete_row_present_status_UNCHANGED': 1, 'row:table_refused:REFUSED_IRREGULAR': 1, 'row:table_complete_row_missing_in_diff': 1} |
| 25 | new | price 5/5, qty 3/3, note_date 1/1, note_percent 2/2, note_negation 5/5 | {} |
| 50 | old | qty 2/6, price 2/3, note_percent 1/2, note_months 0/1, note_negation 2/5 | {'node_paired_no_table_diff': 5, 'table_complete_row_missing_in_diff': 5, 'row:table_refused:REFUSED_IRREGULAR': 3, 'row:node_paired_no_table_diff': 1} |
| 50 | new | qty 6/6, price 3/3, note_percent 1/2, note_months 1/1, note_negation 3/5 | {'table_node_unpaired:DELETED': 3} |
| 75 | old | price 2/6, qty 3/7, note_percent 1/1, note_months 2/2, note_negation 1/6 | {'node_paired_no_table_diff': 7, 'table_complete_row_present_status_UNCHANGED': 1, 'table_complete_row_missing_in_diff': 4, 'table_refused:REFUSED_IRREGULAR': 1, 'row:table_complete_row_missing_in_diff': 5, 'row:table_refused:REFUSED_IRREGULAR': 1, 'row:node_paired_no_table_diff': 2} |
| 75 | new | price 4/6, qty 6/7, note_percent 1/1, note_months 2/2, note_negation 3/6 | {'table_refused:REFUSED_IRREGULAR': 6, 'row:table_refused:REFUSED_IRREGULAR': 1} |
| 100 | old | price 6/9, qty 5/9, note_date 0/2, note_percent 1/1, note_months 2/2, note_negation 4/9 | {'node_paired_no_table_diff': 6, 'table_complete_row_missing_in_diff': 5, 'table_complete_row_present_status_UNCHANGED': 1, 'table_complete_row_present_status_DELETED': 1, 'table_refused:REFUSED_IRREGULAR': 1, 'row:node_paired_no_table_diff': 4, 'row:table_complete_row_missing_in_diff': 3} |
| 100 | new | price 9/9, qty 9/9, note_date 2/2, note_percent 1/1, note_months 2/2, note_negation 9/9 | {} |
| 150 | old | price 6/15, qty 3/12, note_date 0/3, note_months 2/2, note_percent 1/2, note_negation 3/13 | {'table_complete_row_missing_in_diff': 11, 'node_paired_no_table_diff': 16, 'table_complete_row_present_status_UNCHANGED': 2, 'table_refused:REFUSED_IRREGULAR': 3, 'row:table_complete_row_missing_in_diff': 4, 'row:table_refused:REFUSED_IRREGULAR': 3, 'row:node_paired_no_table_diff': 3} |
| 150 | new | price 15/15, qty 11/12, note_date 3/3, note_months 2/2, note_percent 2/2, note_negation 13/13 | {'table_refused:REFUSED_IRREGULAR': 1} |
| 200 | old | qty 11/20, price 8/16, note_months 3/6, note_percent 1/3, note_date 0/1, note_negation 4/18 | {'node_paired_no_table_diff': 17, 'table_complete_row_missing_in_diff': 16, 'table_complete_row_present_status_DELETED': 1, 'table_refused:REFUSED_IRREGULAR': 3, 'row:table_complete_row_missing_in_diff': 7, 'row:node_paired_no_table_diff': 6, 'row:table_refused:REFUSED_IRREGULAR': 2} |
| 200 | new | qty 16/20, price 13/16, note_months 3/6, note_percent 1/3, note_date 1/1, note_negation 13/18 | {'node_paired_no_table_diff': 11, 'table_refused:REFUSED_IRREGULAR': 6, 'row:node_paired_no_table_diff': 3, 'row:table_refused:REFUSED_IRREGULAR': 2} |
| 300 | old | price 13/31, qty 8/23, note_percent 6/8, note_date 0/3, note_months 2/4, note_negation 12/27 | {'node_paired_no_table_diff': 27, 'table_complete_row_missing_in_diff': 10, 'table_complete_row_present_status_UNCHANGED': 3, 'table_refused:REFUSED_IRREGULAR': 9, 'table_complete_row_present_status_DELETED': 6, 'row:node_paired_no_table_diff': 10, 'row:table_complete_row_missing_in_diff': 7, 'row:table_refused:REFUSED_IRREGULAR': 5} |
| 300 | new | price 14/31, qty 12/23, note_percent 5/8, note_date 1/3, note_months 1/4, note_negation 15/27 | {'node_paired_no_table_diff': 47, 'table_complete_row_present_status_UNCHANGED': 1, 'row:node_paired_no_table_diff': 14} |
| 500 | old | qty 14/54, price 12/36, note_percent 2/9, note_months 2/8, note_date 0/8, note_negation 9/45 | {'node_paired_no_table_diff': 94, 'table_complete_row_missing_in_diff': 14, 'table_complete_row_present_status_UNCHANGED': 8, 'table_refused:REFUSED_IRREGULAR': 3, 'table_complete_row_present_status_MODIFIED': 1, 'table_complete_row_present_status_DELETED': 1, 'row:table_refused:REFUSED_IRREGULAR': 2, 'row:table_complete_row_missing_in_diff': 6, 'row:node_paired_no_table_diff': 29} |
| 500 | new | qty 15/54, price 12/36, note_percent 1/9, note_months 2/8, note_date 2/8, note_negation 12/45 | {'table_node_unpaired:DELETED': 25, 'node_paired_no_table_diff': 83, 'table_refused:REFUSED_IRREGULAR': 2, 'table_complete_row_present_status_UNCHANGED': 5, 'table_complete_row_present_status_MODIFIED': 1, 'row:node_paired_no_table_diff': 24, 'row:table_node_unpaired:DELETED': 10} |

## D. Self-compare (old file vs itself; raised): total reported changes must be 0

| pair | tree | result | wall s | RSS MB | changes |
|---|---|---|---|---|---|
| synth_10 | old | COMPLETE | 1.4 | 66 | 0 |
| synth_10 | new | COMPLETE | 1.4 | 67 | 0 |
| synth_25 | old | COMPLETE | 3.1 | 81 | 0 |
| synth_25 | new | COMPLETE | 3.2 | 87 | 0 |
| synth_50 | old | COMPLETE | 6.9 | 114 | 0 |
| synth_50 | new | COMPLETE | 7.0 | 117 | 0 |
| synth_75 | old | COMPLETE | 9.9 | 138 | 0 |
| synth_75 | new | COMPLETE | 9.9 | 140 | 0 |
| synth_100 | old | COMPLETE | 13.2 | 165 | 0 |
| synth_100 | new | COMPLETE | 13.4 | 168 | 0 |
| synth_150 | old | COMPLETE | 19.3 | 215 | 0 |
| synth_150 | new | COMPLETE | 19.5 | 216 | 0 |
| synth_200 | old | COMPLETE | 26.0 | 272 | 0 |
| synth_200 | new | COMPLETE | 26.5 | 275 | 0 |
| synth_300 | old | COMPLETE | 38.7 | 372 | 0 |
| synth_300 | new | COMPLETE | 39.4 | 356 | 0 |
| synth_500 | old | COMPLETE | 64.7 | 591 | 0 |
| synth_500 | new | COMPLETE | 68.0 | 565 | 0 |
| real_50 | old | COMPLETE | 9.1 | 122 | 0 |
| real_50 | new | COMPLETE | 8.5 | 123 | 0 |
| real_100 | old | COMPLETE | 15.2 | 167 | 0 |
| real_100 | new | COMPLETE | 14.5 | 173 | 0 |
| real_200 | old | COMPLETE | 29.0 | 264 | 0 |
| real_200 | new | COMPLETE | 26.5 | 257 | 0 |

## E. Real-PDF pairs (page-level truth: deleted / duplicated / swapped pages), raised mode

| pair | tree | result | wall s | RSS MB | deleted: strict / or-modified (probes) | duplicated: strict / or-modified (probes) | swapped: found-in-changed (probes) | changed rows | changed rows not near affected pages | relations |
|---|---|---|---|---|---|---|---|---|---|---|
| real_50 | old | COMPLETE | 9.4 | 123 | 16/16 (16) | 0/16 (16) | 11 (11) | 9 | 4 | {} |
| real_50 | new | COMPLETE | 9.0 | 122 | 8/16 (16) | 0/16 (16) | 11 (11) | 6 | 3 | {} |
| real_100 | old | COMPLETE | 15.6 | 165 | 8/32 (32) | 7/15 (16) | 16 (26) | 25 | 7 | {'PARAGRAPH_MOVE': 2} |
| real_100 | new | COMPLETE | 15.9 | 175 | 0/32 (32) | 7/15 (16) | 24 (26) | 14 | 6 | {'PARAGRAPH_MOVE': 2} |
| real_200 | old | COMPLETE | 31.1 | 263 | 0/59 (63) | 2/26 (26) | 62 (64) | 13 | 5 | {'PARAGRAPH_MOVE': 3} |
| real_200 | new | PARTIAL | 32.4 | 256 | 8/59 (63) | 0/26 (26) | 62 (64) | 7 | 2 | {} |
