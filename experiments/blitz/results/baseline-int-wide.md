## baseline-int-wide

| Pair | Split | Job | Verdict | Tables | Rows | Cols | Cell TP / FP / FN | F1 | Wall s | Peak MiB |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 01-khoi-luong-tram-bom | dev | OK | FAIL | 3/3 | 11/32 | 17/20 | 45 / 180 / 25 | 0.305 | 0.63 | 58.9 |
| 02-bao-gia-hvac | dev | OK | FAIL | 1/3 | 1/32 | 6/20 | 47 / 214 / 23 | 0.284 | 0.67 | 58.9 |
| 03-tien-do-cau | dev | OK | FAIL | 1/3 | 6/32 | 8/20 | 47 / 151 / 23 | 0.351 | 0.65 | 59.1 |
| 04-duong-ong | dev | OK | FAIL | 3/3 | 11/32 | 17/20 | 36 / 160 / 34 | 0.271 | 0.64 | 58.9 |
| 05-bao-tri-dien | dev | OK | FAIL | 1/3 | 1/32 | 6/20 | 35 / 133 / 35 | 0.294 | 0.67 | 59.4 |
| 06-holdout-mat-duong | dev | OK | FAIL | 1/3 | 1/32 | 6/20 | 41 / 182 / 29 | 0.280 | 0.64 | 58.9 |
| 07-holdout-may-phat | dev | OK | FAIL | 3/3 | 12/32 | 16/20 | 49 / 196 / 21 | 0.311 | 0.63 | 59.3 |
| 08-holdout-tien-do-xuong | dev | OK | FAIL | 1/3 | 3/32 | 7/20 | 39 / 136 / 31 | 0.318 | 0.64 | 59.8 |
| 09-hieu-chuan | dev | OK | FAIL | 1/1 | 1/4 | 3/3 | 0 / 10 / 0 | 0.000 | 0.29 | 56.3 |
| 10-giao-nhan | dev | OK | PASS | 2/2 | 9/9 | 10/10 | 21 / 0 / 0 | 1.000 | 0.35 | 57.8 |
| 11-du-tru-kho | dev | OK | FAIL | 4/4 | 12/14 | 16/16 | 2 / 0 / 0 | 1.000 | 0.53 | 58.5 |
| 12-doi-soat | dev | OK | FAIL | 1/4 | 1/12 | 12/25 | 2 / 12 / 26 | 0.095 | 0.41 | 57.4 |

| Split | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| dev | 0.209436 | 0.595745 | 0.309919 |
| holdout | 0.204082 | 0.277778 | 0.235294 |
