## baseline-int-h2

| Pair | Split | Job | Verdict | Tables | Rows | Cols | Cell TP / FP / FN | F1 | Wall s | Peak MiB |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 01-khoi-luong-tram-bom | dev | OK | FAIL | 3/3 | 11/32 | 17/20 | 45 / 180 / 25 | 0.305 | 0.55 | 59.4 |
| 02-bao-gia-hvac | dev | OK | FAIL | 1/3 | 1/32 | 6/20 | 47 / 214 / 23 | 0.284 | 0.56 | 59.3 |
| 03-tien-do-cau | dev | OK | FAIL | 1/3 | 6/32 | 8/20 | 47 / 151 / 23 | 0.351 | 0.56 | 59.6 |
| 04-duong-ong | dev | OK | FAIL | 3/3 | 11/32 | 17/20 | 36 / 160 / 34 | 0.271 | 0.55 | 59.5 |
| 05-bao-tri-dien | dev | OK | FAIL | 1/3 | 1/32 | 6/20 | 35 / 133 / 35 | 0.294 | 0.57 | 59.3 |
| 06-holdout-mat-duong | dev | OK | FAIL | 1/3 | 1/32 | 6/20 | 41 / 182 / 29 | 0.280 | 0.56 | 59.4 |
| 07-holdout-may-phat | dev | OK | FAIL | 3/3 | 12/32 | 16/20 | 49 / 196 / 21 | 0.311 | 0.55 | 59.5 |
| 08-holdout-tien-do-xuong | dev | OK | FAIL | 1/3 | 3/32 | 7/20 | 39 / 136 / 31 | 0.318 | 0.57 | 59.2 |
| 09-hieu-chuan | dev | OK | FAIL | 1/1 | 1/4 | 3/3 | 0 / 10 / 0 | 0.000 | 0.25 | 57.1 |
| 10-giao-nhan | dev | OK | PASS | 2/2 | 9/9 | 10/10 | 21 / 0 / 0 | 1.000 | 0.29 | 57.6 |
| 11-du-tru-kho | dev | OK | FAIL | 4/4 | 12/14 | 16/16 | 2 / 0 / 0 | 1.000 | 0.44 | 58.6 |
| 12-doi-soat | dev | OK | FAIL | 1/4 | 1/12 | 12/25 | 2 / 12 / 26 | 0.095 | 0.35 | 57.6 |
| 13-thiet-bi-do | dev | OK | FAIL | 5/5 | 13/15 | 19/19 | 3 / 8 / 1 | 0.400 | 0.33 | 58.0 |
| 14-lay-mau | dev | OK | FAIL | 1/1 | 22/24 | 5/5 | 4 / 20 / 0 | 0.286 | 0.40 | 58.4 |
| 15-ban-giao | dev | OK | FAIL | 2/2 | 4/8 | 7/7 | 0 / 11 / 2 | 0.000 | 0.31 | 57.9 |
| 16-nghiem-thu-vat-tu | dev | OK | FAIL | 4/7 | 11/21 | 19/32 | 3 / 0 / 23 | 0.207 | 0.40 | 58.0 |

| Split | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| dev | 0.209289 | 0.578053 | 0.307313 |
| holdout | 0.000000 | 0.000000 | 0.000000 |
