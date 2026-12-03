# 06. Đo đạc Hiệu năng và Thử nghiệm Trường hợp Xấu nhất (Performance Benchmarks)

> **Mục đích tài liệu:** Tổng hợp đầy đủ các số đo hiệu năng, độ trễ, tiêu thụ bộ nhớ và khả năng chịu tải ở trường hợp xấu nhất (worst-case hardness) giữa phiên bản Baseline và phiên bản sau AEDD, gắn chặt nguồn tệp JSON/báo cáo và phân loại tính xác thực (`VERIFIED` / `REPORTED`) cho Chương 5 báo cáo đồ án.

---

## 1. Benchmark Thuật toán Diff, Regex và Xử lý Chuỗi Độc hại

| Bài đo (Workload) | Baseline (`6dd3d8c`) | Sau AEDD (`cfee62a`) | Mức cải thiện / Giới hạn | Nguồn & Trạng thái |
|---|---|---|---|---|
| **F-14 Digit-Run ReDoS** — 2k / 4k / 8k chữ số | `2,1s` / `8,1s` / `33,5s` | **`0,00s` / `0,01s` / `0,01s`** | `>3.000×` ở 8k chữ số ($O(N^2)\to O(N)$) | **REPORTED** (`known-issues.md` L12; `audit-p02-after-m9-staging.txt` L37–39); **VERIFIED** (`H-R4-agy.md`) |
| **F-16 Alternating Tokens** — 200 token | — | **`0,0111s`** (trung vị 3 lượt, `approx=False`, `100` opcode) | Chính xác | **REPORTED** (`m9-hardening-benchmarks.json#alternating_tokens[0]`) |
| **F-16 Alternating Tokens** — 400 token (200 cặp) | `0,522s` | **`0,0469s`** (`approx=False`, `200` opcode) | **`11,1×`** | **REPORTED** (`known-issues.md` L79; `m9-hardening-benchmarks.json#alternating_tokens[1]`) |
| **F-16 Alternating Tokens** — 800 token (400 cặp) | `4,401s` (`8,43×` bậc ba) | **`0,1907s`** (`approx=False`, `400` opcode) | **`23,1×`** | **REPORTED** (`known-issues.md` L79; `m9-hardening-benchmarks.json#alternating_tokens[2]`) |
| **F-16 Alternating Tokens** — 1.400 token | Treo / quá tải | **`0,3091s`** (`approx=True`, `1` opcode thô + `HIGH` + `PARTIAL`) | Bị chặn `< 0,5s` | **REPORTED** (`m9-hardening-benchmarks.json#alternating_tokens[3]`); **VERIFIED** (Claude: `100k` nhị phân ngẫu nhiên = `0,65s`, `M3-M9-STAGING-R` §5 M9) |
| **Điều khoản 3.000 token (sửa 1 từ)** | HTTP 422 (`product > 2M`) | **`0,2544s`**, `approx=False`, `COMPLETE` (Claude: `0,73s`) | Hết từ chối oan | **REPORTED** (`m9-hardening-benchmarks.json#structured_3000_single_edit`); **VERIFIED** (`M3-M9-STAGING-R` L134) |
| **Văn xuôi 3.000 token + Bảng PIPE (sửa 1 từ)** | HTTP 422 (`9.012.004 > 2M`, R1 `F-M9-1`) | **HTTP 200 `COMPLETE` trong `1,897s`** (Claude in-process `0,47s`) | Đóng `F-M9-1` (M9 R2) | **REPORTED** (`r2-delta-benchmarks.json`); **VERIFIED** (`M4-M9-R2-claude.md` §4) |
| **Phase A 20.000 token (sửa 1 từ)** | Chậm bậc hai | **`0,0390s`**, `approx=False`, `1` opcode (Claude: `0,045s`) | Rất nhanh | **REPORTED** (`m9-hardening-benchmarks.json#phase_a_20000_single_edit`); **VERIFIED** (`M3-M9-STAGING-R` §5 M9) |
| **A-N7 Combining-Mark DoS** (`40.000` dấu tổ hợp) | `~3,5s` `_tokens` / `~13,9s` pipeline | **HTTP 422 `INVALID_TEXT_COMBINING_RUN` trong `0,20s`** | `~70×` chặn sớm | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M9; `known-issues.md` L101) |
| **H3a8 `change_guard` Mở rộng tuyến tính** (`5k → 100k` ký tự, 7 biên dạng) | — | Tỷ lệ thời gian `20,6×–20,8×` khi ký tự tăng `20,1×` (`0,466s–0,487s` ở `100k`) | Tuyến tính $O(N)$ | **REPORTED** (`fuzz-h3a8-report.json` L1344–1428) |

---

## 2. Benchmark Hình học PDF `page_line_words` (M4 R1 → R2 → R3)

*(Nguồn: `r2-delta-benchmarks.json`, `r3-delta-benchmarks.json`, `reviews/M4-M9-R2-claude.md` §3.1, và `reviews/M4-R3-claude.md` §3.)*

| Bài đo | Base `07d9d2d` | M4 R1 ($O(W\cdot L)$) | M4 R2 (Sweep-Heap) | M4 R3 (Segment Tree + Heaps) | Nguồn & Trạng thái |
|---|---|---|---|---|---|
| Rời rạc **1.250 dòng / 16.250 từ** | — | `1,22s` (ở 1.200L/9,6kW) | `0,0240s` | **`0,0335s`** (trung vị) | **REPORTED** (`r2`/`r3-delta-benchmarks.json`) |
| Rời rạc **2.500 dòng / 32.500 từ** | — | `8,69s` (Claude) | `0,0748s` (Claude `0,05s`) | **`0,0694s`** (tỷ lệ gấp đôi **`2,072×`**) | **REPORTED** (`r3-delta-benchmarks.json`); R2 **VERIFIED** (`M4-M9-R2-claude.md`) |
| **Hộp cao chồng lấn** 2.500L / 32.500W | — | Bậc hai | `2,55–2,80s` (Claude `F-M4-2`) | **`0,1748s`** (Claude `~0,2s`) | **REPORTED** (`r3-delta-benchmarks.json`); **VERIFIED** (`M4-R3-claude.md` §3) |
| **Hộp cao chồng lấn** 5.000L / 65.000W | — | Bậc hai | `9,9–11,7s` (Claude `F-M4-2`) | **`0,3721s`** (tỷ lệ gấp đôi **`2,129×`**) | **REPORTED** (`r3-delta-benchmarks.json`); **VERIFIED** (`M4-R3-claude.md` §3: 40.000L `tall_half=5,27s`, `tall_all=4,71s`, `nested=4,50s`) |
| **HTTP `2×2.400L` PDF dày** (`/structured/pdf`) | `200` (`9,9s`) | **`504` (`30,3s`)** | `200` (`7,963s`; Claude `6,3s`) | **`200` (`6,921s`)** | **REPORTED** (`r2`/`r3-delta-benchmarks.json`); R2 **VERIFIED** (`M4-M9-R2-claude.md`) |
| **`3.200L` PDF ký tự cao** (`extract_pdf_lines`) | `8,44s` (Claude) | — | `22,8s` (`17,7s` trong `page_line_words`) | **`4,10s`** (tác giả; **Claude `4,38s` VERIFIED**) | **VERIFIED** (`M4-R3-claude.md` §3); **REPORTED** (`r3-delta-benchmarks.json`) |
| **HTTP `2×3.200L` PDF ký tự cao** (`/structured/pdf`) | `200` (`17,5s`, Claude) | — | **`504` (`30,3s`)** (`F-M4-2`) | **`200` (`10,361s`)** (nhanh hơn base 41%) | **REPORTED** (`r3-delta-benchmarks.json`) |
| **HTTP PDF tên có dấu câu `>200 KB`** (`/documents/extract`) | — | — | `422` từ chối nhầm (`SEC-B2`) | **`200` (`1,931s`)** | **REPORTED** (`r3-delta-benchmarks.json`, ghi nhận tại `SEC15B-R3-codex.md` L61) |

---

## 3. Benchmark Khả năng Mở rộng M6 (`aedd-dev-v2` & Fenwick LIS)

*(Giữ nguyên 100% giới hạn cũ trong `app/core/config.py`: `MAX_ALIGNMENT_PAIRS=50.000`, `MAX_SCORE_WORK=5.000.000`, `MAX_LIS_WORK=1.000.000` — **VERIFIED** bởi Claude.)*

| Ca thử nghiệm | Chỉ số | Trước M6 (`before-6dd3d8c-v2.json`) | Sau M6–M9 (`after-m6`/`after-m9-r2`/`after-sec15b-linux-r7`) | Ghi chú |
|---|---|---|---|---|
| **`dev_over_budget`** | Trạng thái & `pairs` | `422` (`52.900 > 50.000`) | **`ok`**, `pairs = 4.003` (**giảm `13,2×`**) | `0` cặp đúng bị mất (`0/710` sai lệch differential) |
| **`dev_over_budget`** | Tài nguyên & thời gian | Hủy bỏ (`CONTENT 0/230`) | `score_work = 510.421`, `index_postings = 5.631`, `lis = 2.070`, `0,536s` (M6 Win) / `0,646s` (M9 R2 Win) / **`0,278s`** (Linux R7), peak `11,52 MiB` | `CONTENT 230/230` |
| **`dev_long_document`** | `pairs` / `score_work` / `lis` | `7.120` / `1.828.811` / `7.120` | `6.802` / `1.716.424` / **`1.040`** (`lis` giảm **`6,85×`**) | Wall `0,565s` (Win base) → `0,340s` (Linux R7) |
| **`dev_long_inline`** | `score_work` & wall | `56.036` (`14,29 ms`) | **`2.213`** (**giảm `25,3×`**; `5,49 ms` Win / `2,80 ms` Linux R7) | Đóng `F-22` |
| **Fenwick `weighted_lis`** | Mở rộng theo $K$ | $O(K^2)$ | $K=2.000$: **`0,006s`**; $K=20.000$: **`0,089s`**; $K=200.000$: **`1,82s`** | **VERIFIED** (`M3-M9-STAGING-R` §5 M6) |
| **Tài liệu 247 KB / 2.000 khoản** | End-to-end | Lỗi ngân sách | Hoàn tất trong **`2,3s`** | **VERIFIED** (`M3-M9-STAGING-R` §5 M6) |

---

## 4. Hiệu chuẩn Thực nghiệm PDF & Chịu tải Bom Tài nguyên (`SEC-F15.2-B`: Windows vs. Ubuntu Linux)

### 4.1 Hiệu chuẩn trên Windows 11 (`runs/sec-f15-2b-calibration.json`, Python `3.14.3`, Windows Job Object `768 MiB`)
| Mẫu thử / Vector tấn công | Kết quả | Thời gian (s) | Đỉnh RAM riêng (MiB) | Nguồn & Trạng thái |
|---|---|---:|---:|---|
| Hợp đồng hợp lệ **94 trang / 497.908 ký tự** (`/documents/extract`) | **HTTP 200** | `10,336` | (trần `768 MiB`) | **REPORTED** (`sec-f15-2b-calibration.json`) |
| **`2×94` trang** có cấu trúc (thăm dò trần `2048 MiB`) | **OK** (`22` align, `INCOMPLETE_BUDGET`) | `18,075` | **`111,05`** | **REPORTED** |
| **`2×94` trang** có cấu trúc (trần prod `768 MiB`) | **OK** (`22` align, `INCOMPLETE_BUDGET`) | `18,445` | **`110,66`** | Thỏa công thức $\lceil\max(768, 2.5\times 111.05)\rceil_{64} = 768$ MiB |
| **`2×94` trang** `/comparisons/structured/pdf` HTTP E2E | **HTTP 200** (`1.060.936 B`) | **`21,425`** *(Codex `24,391`; Claude `23,9–29,2`)* | (trần `768 MiB`) | **VERIFIED** (`SEC15B-M2-R2-codex.md`, `M4-M9-R2-claude.md`) |
| **8 trang nhiều ảnh A4 (69,6 MB)** | **OK** | `1,467` *(Codex `0,624`)* | `58,68` | **VERIFIED** (`SEC15B-M2-R2-codex.md`) |
| **5 trang định vị từng ký tự (per-glyph)** | **OK** | `2,440` | `91,43` | **REPORTED** |
| Vượt trang **101 trang** / Vượt chữ **96 trang (508.456 ký tự)** | `PDFPageLimitError` / `TextTooLongError` | `1,959` / `9,959` | `59,16` / `100,24` | **REPORTED** |
| **V1a** bom Flate lồng `40 MB` (tệp `793 B`) | `PDFResourceLimitError` | `1,804` | `121,81` (`< 128 MiB`) | **REPORTED**; Codex `0,656–1,293s` |
| **V2a** phình `ToUnicode` (`1.842 B`) & **V2b** `bfrange` 48 dải | `PDFResourceLimitError` | `1,860` / `2,131` (Codex) | `89,78` | V2b **VERIFIED** (`SEC15B-M2-R2-codex.md` L112) |
| **V3** `110k` toán tử không vẽ (`3.383 B`) & **V4 (`I-SB-2`)** XObject rộng (`2.724 B`) | `PDFResourceLimitError` | `1,909` / `2,343` | `91,21` / `63,89` | **REPORTED** (`sec-f15-2b-calibration.json`) |

### 4.2 Hiệu chuẩn & Đo Containment Hạt nhân trên Ubuntu Linux (`runs/sec15b-linux-r7-verification.json`, Linux `7.0.0-44-generic`, Python `3.14.4`, `RLIMIT_DATA=768 MiB`, `RLIMIT_AS=1536 MiB`, `25 ms` `VmHWM` watchdog, `kernel_ignore_rlimit_data_set=false`)
| Mẫu thử / Thăm dò hạt nhân | Kết quả | Thời gian | `VmPeak` / `VmHWM` / `VmData` (MiB) | Nguồn & Trạng thái |
|---|---|---:|---:|---|
| Worker rỗng chuẩn | `RLIMIT_AS=1536`, `RLIMIT_DATA=768` | — | `174,21` / `25,90` / `22,69` | **REPORTED** (`sec15b-linux-r7-verification.json`) |
| **Cấp phát `160 MiB` dưới trần `128 MiB` `RLIMIT_DATA`** | Đồng bộ `MemoryError` | **`0,03 ms`** | `VmHWM 25,79→25,80`, `VmData 22,69→22,83` | **REPORTED** (không vọt trần vật lý) |
| **`160 MiB` `MAP_SHARED` dưới trần `128 MiB`** | `PDFResourceLimitError` (watchdog) | `479,18 ms` | Bị bắt bởi watchdog `25 ms` `VmHWM` | **REPORTED** |
| **V1b** `/XRef` `160 MB` & **V2b** `bfrange` (dưới `128 MiB`) | `PDFResourceLimitError` | `0,526s` / `0,689s` | Chặn bởi Layer A | **REPORTED** |
| **8 trang nhiều ảnh (`69,6 MB`)** & **5 trang per-glyph** | **OK** | `0,007s` / `0,238s` | `VmHWM 40,43` / `42,79`; `VmData 33,25` / `67,11` | **REPORTED** |
| **`2×94` trang có cấu trúc** (worker trực tiếp, prod `768/1536 MiB`) | **OK** (`22` align, `INCOMPLETE_BUDGET`) | **`9,747s`** | **`198,11` / `83,44` / `90,10`** | **REPORTED** (các lượt HTTP 200 kiểm soát R3/R4 **VERIFIED** bởi Codex: `8,507s` / `17,858s`) |
| **`2×94` trang** (thăm dò `2048 MiB`) | **OK** | `9,927s` | `198,12` / `83,67` / `91,11` | Thỏa cả hai công thức khóa `768 / 1536 MiB` |

*(Ghi chú minh bạch: `semantic_stage = INCOMPLETE_BUDGET` trên cặp `2×94` trang phản ánh đúng ngân sách `MAX_B3_TOKEN_OPERATIONS = 20.000` không bị nới lỏng — hệ thống vẫn trả HTTP 200 với đủ diff cấu trúc B2 và gắn nhãn `UNASSESSED` theo bất biến `S3`.)*
