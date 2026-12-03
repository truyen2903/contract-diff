## baseline-int-final-v2

| Pair | Split | Job | Verdict | Tables | Rows | Cols | Cell TP / FP / FN | F1 | Wall s | Peak MiB |
| --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 01-khoi-luong-tram-bom | dev | OK | FAIL | 3/3 | 11/32 | 17/20 | 45 / 180 / 25 | 0.305 | 0.51 | 59.9 |
| 02-bao-gia-hvac | dev | OK | FAIL | 1/3 | 1/32 | 6/20 | 47 / 214 / 23 | 0.284 | 0.56 | 59.9 |
| 03-tien-do-cau | dev | OK | FAIL | 1/3 | 6/32 | 8/20 | 47 / 151 / 23 | 0.351 | 0.54 | 60.0 |
| 04-duong-ong | dev | OK | FAIL | 3/3 | 11/32 | 17/20 | 36 / 160 / 34 | 0.271 | 0.52 | 59.9 |
| 05-bao-tri-dien | dev | OK | FAIL | 1/3 | 1/32 | 6/20 | 35 / 133 / 35 | 0.294 | 0.53 | 60.1 |
| 06-holdout-mat-duong | dev | OK | FAIL | 1/3 | 1/32 | 6/20 | 41 / 182 / 29 | 0.280 | 0.53 | 60.1 |
| 07-holdout-may-phat | dev | OK | FAIL | 3/3 | 12/32 | 16/20 | 49 / 196 / 21 | 0.311 | 0.52 | 59.7 |
| 08-holdout-tien-do-xuong | dev | OK | FAIL | 1/3 | 3/32 | 7/20 | 39 / 136 / 31 | 0.318 | 0.53 | 60.2 |
| 09-hieu-chuan | dev | OK | FAIL | 1/1 | 1/4 | 3/3 | 0 / 10 / 0 | 0.000 | 0.22 | 57.2 |
| 10-giao-nhan | dev | OK | PASS | 2/2 | 9/9 | 10/10 | 21 / 0 / 0 | 1.000 | 0.27 | 57.6 |
| 11-du-tru-kho | dev | OK | FAIL | 4/4 | 12/14 | 16/16 | 2 / 0 / 0 | 1.000 | 0.43 | 58.9 |
| 12-doi-soat | dev | OK | FAIL | 3/4 | 7/12 | 19/25 | 23 / 12 / 5 | 0.730 | 0.33 | 58.1 |
| 13-thiet-bi-do | dev | OK | FAIL | 5/5 | 13/15 | 19/19 | 3 / 8 / 1 | 0.400 | 0.31 | 58.1 |
| 14-lay-mau | dev | OK | FAIL | 1/1 | 22/24 | 5/5 | 4 / 20 / 0 | 0.286 | 0.38 | 58.4 |
| 15-ban-giao | dev | OK | FAIL | 2/2 | 4/8 | 7/7 | 0 / 11 / 2 | 0.000 | 0.28 | 58.4 |
| 16-nghiem-thu-vat-tu | dev | OK | FAIL | 6/7 | 17/21 | 26/32 | 24 / 0 / 2 | 0.960 | 0.38 | 58.7 |
| 17-lai-chau-ha-tang | dev | OK | FAIL | 0/1 | 0/15 | 0/7 | 0 / 0 / 18 | 0.000 | 0.26 | 58.0 |
| 18-lai-chau-vat-lieu | dev | OK | FAIL | 0/1 | 0/14 | 0/9 | 0 / 0 / 40 | 0.000 | 0.26 | 57.8 |
| 19-lang-son-hoa-canh | dev | OK | FAIL | 0/1 | 0/34 | 0/9 | 0 / 0 / 59 | 0.000 | 0.85 | 61.3 |
| 20-lang-son-tieu-chi | dev | OK | FAIL | 0/1 | 0/5 | 0/4 | 0 / 0 / 11 | 0.000 | 0.25 | 57.4 |
| 21-nghe-an-bao-gia-kiosk | dev | OK | FAIL | 0/1 | 0/6 | 0/7 | 0 / 0 / 22 | 0.000 | 0.26 | 58.0 |
| 22-nghe-an-chuc-nang-kiosk | dev | OK | FAIL | 0/1 | 0/67 | 0/4 | 0 / 0 / 35 | 0.000 | 0.60 | 59.9 |
| 23-khanh-hoa-chao-gia | dev | OK | FAIL | 0/1 | 0/5 | 0/9 | 0 / 0 / 26 | 0.000 | 0.24 | 57.7 |
| 24-khanh-hoa-may-tinh | dev | OK | FAIL | 0/1 | 0/47 | 0/3 | 0 / 0 / 16 | 0.000 | 0.37 | 58.7 |

| Split | Precision | Recall | F1 |
| --- | ---: | ---: | ---: |
| dev | 0.227447 | 0.475973 | 0.307806 |
| holdout | 0.000000 | 0.000000 | 0.000000 |
