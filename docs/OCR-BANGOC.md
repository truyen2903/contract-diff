# Bản gốc 2 tab và OCR trong luồng so sánh

Nhánh: `aedd/bangoc-ocr`. Chưa push, chưa merge vào `main`.

**Phạm vi đo:** mọi số dưới đây là số kỹ thuật trên dữ liệu tổng hợp tự sinh, không phải chuẩn khoa học.

**Nền tảng đã chạy:** chỉ Ubuntu 26.04 (kernel 7.0, Ryzen 7 H 260, 16 luồng, 30 GiB RAM), Python 3.14, Node 24, Tesseract 5.5.0. **Chưa chạy trên Windows.** Phần Windows bên dưới mới là hướng dẫn, chưa được kiểm chứng.

## 1. Có gì mới

**Kết quả chỉ còn 2 tab: Bản gốc và Song song.**

**Bản gốc:**
- Thay đổi hiện bằng thanh ở lề, khung viền mảnh và gạch chân, không phủ màu đặc lên chữ. Chỗ bị xoá hiện bằng một dấu nhỏ đặt trên dòng chữ.
- Mô tả thay đổi nằm ở ngăn "Chi tiết thay đổi" bên phải. Ở màn hẹp, ngăn này thành tấm trượt dưới đáy và không đẩy trang PDF xuống.
- Bấm một thay đổi sẽ cuộn tới đúng trang và đúng vùng. Nút "Xem vị trí ở bản cũ/mới" chuyển sang vị trí tương ứng ở bản kia mà vẫn giữ lựa chọn. Có nút Trước/Sau và bộ đếm.

**OCR (offline, CPU):**
- Trang không có chữ (dưới 20 ký tự) mà có ảnh được render ở 300 DPI rồi nhận dạng bằng Tesseract `vie`.
- Trang đọc yếu được đọc lại sau khi chỉnh nghiêng và nhị phân Sauvola; hệ thống giữ bản đọc tốt hơn.
- Dòng có số, %, ngày hoặc từ phủ định (không, chưa, chẳng, cấm, trừ, được, phải) được cắt riêng và đọc lại lần hai. Nếu hai lần đọc lệch nhau ở những từ này, dòng được đánh dấu **Cần đối chiếu**.
- PDF hỗn hợp: chỉ OCR các trang quét; trang có chữ số giữ nguyên.

**Trong giao diện:**
- Dải "Trang cần xử lý" liệt kê trang OCR hỏng, quá thời gian hoặc có dòng cần đối chiếu. Bấm vào để tới đúng trang.
- Dòng OCR cần đối chiếu được viền riêng. Bấm vào dòng sẽ hiện độ tin cậy, lần đọc lại (nếu khác) và chữ OCR gốc (nếu đã sửa).
- "Mở vùng ảnh gốc" phóng to đúng vùng ảnh của dòng đó.
- "Sửa chữ nhận dạng" → "Lưu sửa" → "Cập nhật so sánh (N sửa)" gửi bản sửa lên và so sánh lại. Dòng đã sửa có nhãn "Chữ OCR đã sửa".
- Mọi thay đổi chạm chữ OCR chưa sửa/xác nhận đều có đúng một lý do trong `ocr_review` (quy tắc ở mục 5b):
  - `ocr_variant` (có thể chỉ do OCR đọc nhầm) và `ocr_low_confidence` (nằm trên dòng cần đối chiếu): nhãn nổi bật "Cần đối chiếu bản gốc";
  - `ocr_source` (chữ lấy từ OCR, không thuộc hai loại trên): chỉ ghi nguồn "OCR" kín đáo trong ngăn chi tiết.
  - Không thay đổi nào bị ẩn.
- Nội dung một bên không có cặp vì trang tương ứng bên kia OCR lỗi hiện là "Chưa so sánh được (trang OCR lỗi, …)" (category `UNCOMPARED`), không phải Thêm/Xoá.

**API (bổ sung, không phá vỡ API cũ):**
- Form field `ocr_corrections`, dạng `{"old": {"p1-l3": "chữ đúng"}, "new": {...}}`.
- Response thêm `old_document.ocr_pages` / `new_document.ocr_pages`. Mỗi trang có các trường: `page_number`, `status` (ok | low_confidence | failed | timeout), `engine`, `mean_confidence`, `width`, `height`, `lines` và `message`.
- Mỗi dòng có: `id`, `text`, `bbox` (pt, gốc trên-trái CropBox, chưa xoay), `confidence`, `needs_review`, `corrected`, `ocr_text`, `second_reading`.
- Response cũng có `ocr_review` (danh sách `{row, change, reason}`, reason `ocr_variant` | `ocr_low_confidence` | `ocr_source`) và các cảnh báo. Ở tài liệu: mã có bên `OCR_PAGES:old=1,2`, `OCR_FAILED_PAGES:new=3`, `OCR_LOW_CONFIDENCE:...`, `OCR_UNAVAILABLE:old|new`; ở top-level: gộp hai bên `OCR_PAGES:old=1,2;new=1`.
- Hàng `UNCOMPARED` có `uncompared: {failed_side, pages}` và cảnh báo `OCR_PAGE_UNCOMPARED`.

## 2. Chạy demo (Linux, đã kiểm chứng)

Cài Tesseract:

```bash
sudo apt install tesseract-ocr tesseract-ocr-vie
```

Chạy backend:

```bash
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Chạy frontend (terminal thứ hai):

```bash
npm --prefix frontend ci
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5173 --strictPort
```

Mở http://127.0.0.1:5173, chọn **Tạo lần so sánh mới** → **PDF kỹ thuật số**, rồi tải cặp tệp.

**Tệp demo** (tổng hợp; sinh lại được, xem mục 5):

| Loại | Bản cũ | Bản mới |
|---|---|---|
| PDF số | `tests/fixtures/contract_old.pdf` | `tests/fixtures/contract_new.pdf` |
| Bản quét, 4 thay đổi | `experiments/ocr_bench/data/pairs/chg-06-old.pdf` | `.../chg-06-new.pdf` |
| PDF hỗn hợp | `experiments/ocr_bench/data/pairs/hyb-01-old.pdf` | `.../hyb-01-new.pdf` |

**Các bước demo với cặp quét:**
1. Bấm một thay đổi trong cây.
2. Bấm "Xem vị trí ở bản cũ".
3. Bấm chip "Bản mới · Trang 2" trong dải "Trang cần xử lý".
4. Bấm dòng được viền → "Mở vùng ảnh gốc".
5. Sửa chữ → "Lưu sửa" → "Cập nhật so sánh".

**Tuỳ chọn:** để bộ đọc lại dùng model tốt hơn, tải `vie.traineddata` và `eng.traineddata` từ repo `tesseract-ocr/tessdata_best` (Apache-2.0) vào một thư mục, rồi đặt `CONTRACTDIFF_TESSDATA_BEST=<thư mục>`. Thư mục này cũng cần `osd.traineddata`, chép từ bản cài hệ thống.

## 3. Windows (chưa chạy thử)

1. Cài Tesseract 5 cho Windows, bản build UB-Mannheim, và chọn thêm gói "Vietnamese" khi cài.
2. Nếu `tesseract.exe` không nằm trong PATH, đặt `CONTRACTDIFF_TESSERACT=C:\Program Files\Tesseract-OCR\tesseract.exe`.
3. Các bước Python và Node giống mục 2, dùng `.venv\Scripts\python`.

Những điểm cần kiểm chứng khi chạy trên Windows:
- subprocess OCR có timeout (`app/extractors/ocr_lite/runner.py` chạy qua `python -m`);
- đo RSS;
- đường dẫn tạm có dấu tiếng Việt.

## 4. Biến môi trường

| Biến | Mặc định | Ý nghĩa |
|---|---|---|
| `CONTRACTDIFF_OCR` | 1 | 0 = tắt OCR (hành vi như `main`) |
| `CONTRACTDIFF_OCR_ENGINE` | tesseract-adaptive | engine trong `ENGINES` của `engines.py` |
| `CONTRACTDIFF_OCR_DPI` | 300 | DPI render |
| `CONTRACTDIFF_OCR_PAGE_TIMEOUT` / `_TOTAL_TIMEOUT` | 60 / 600 s | thời gian tối đa mỗi trang / cả tệp |
| `CONTRACTDIFF_OCR_MAX_PAGES` | 30 | số trang OCR tối đa mỗi tệp |
| `CONTRACTDIFF_OCR_WORKERS` | 2 | số tệp OCR chạy song song |
| `CONTRACTDIFF_OCR_VERIFY` / `_VERIFY_THREADS` | 1 / 4 | bật lần đọc lại cho dòng quan trọng / số luồng |
| `CONTRACTDIFF_OCR_POSTPROCESS` | 1 | sửa từ khoá tiêu đề ("ĐIỂU" → "ĐIỀU") và phân loại thay đổi do OCR |
| `CONTRACTDIFF_OCR_LOW_CONF` / `_CRITICAL_CONF` | 0.70 / 0.90 | ngưỡng đánh dấu cần đối chiếu |
| `CONTRACTDIFF_OCR_CACHE` | thư mục tạm | cache theo sha256 của tệp + engine + DPI + phiên bản |
| `CONTRACTDIFF_TESSERACT` | PATH | đường dẫn `tesseract` |
| `CONTRACTDIFF_TESSDATA_BEST` | (trống) | thư mục tessdata_best cho bộ đọc lại |

## 5. Benchmark và kết quả

**Dữ liệu** (sinh tất định; ảnh và PDF không commit, chỉ commit đáp án và kết quả):
- **dev:** 24 trang. Văn bản hợp đồng tiếng Việt tự viết, 12 điều kiện quét (DPI 150–300, nghiêng, mờ, nhiễu, JPEG, tương phản thấp).
- **holdout cũ:** 10 trang (seed mặc định). Đã bị nhìn thấy khi thiết kế tiền xử lý, nên không còn mù.
- **holdout-b:** 10 trang mới (seed 904117), chưa dùng để chỉnh gì. Cùng kiểu mẫu tổng hợp với dev.
- **cặp so sánh dev:** 15 cặp × 2 trang (4 giống nhau, 6 có 14 thay đổi, 3 hỗn hợp có 6 thay đổi, 2 PDF số có 4 thay đổi).
- **cặp holdout-b** (`pairs.py --holdout`): cùng cấu trúc, nhưng số liệu, chủ đề và seed nhiễu khác. Cả hai bên đều là bản quét, bên mới quét khó hơn.
- **ca review** (`cases_review.py`, đáp án `data/review/answer.json`): 6 cặp × 2 trang.
  - `q-same` / `q-chg`: cùng nội dung quét 300 DPI sạch so với 150 DPI nghiêng, mờ, nhiễu, JPEG.
  - 5 thay đổi dễ bị coi là lỗi OCR: 12.500.000 → 125.000.000 đồng, 1,5% → 15%, bỏ "không", thuê → thuế, 60 → 90 ngày. Có thêm bản quét sạch (`c-chg`) và PDF số (`d-chg`) để đối chứng.
  - `h-fail-new` / `h-fail-old`: PDF hỗn hợp có một trang quét trắng không đọc được. Thay đổi trên trang đó có `expect: "uncompared"`.

**Giới hạn:**
- một cột, phông máy;
- không có dấu mộc, chữ ký, chữ viết tay hay bảng phức tạp;
- không có tài liệu thật.

**Lệnh chạy:**

```bash
bash experiments/ocr_bench/setup.sh                       # venv cho các engine thử + venv sinh dữ liệu (.venvs/bench)
BENCH=experiments/ocr_bench/.venvs/bench/bin/python       # có pymupdf, reportlab: dùng để SINH dữ liệu
$BENCH -m experiments.ocr_bench.corpus --group all
$BENCH -m experiments.ocr_bench.pairs
$BENCH -m experiments.ocr_bench.cases_review              # ca review -> experiments/ocr_bench/data/review/
.venv/bin/python -m experiments.ocr_bench.run_bench --group dev
$BENCH -m experiments.ocr_bench.corpus --group holdout --seed 904117 --root /tmp/holdout-b
.venv/bin/python -m experiments.ocr_bench.run_bench --group holdout --data /tmp/holdout-b \
    --results experiments/ocr_bench/results-holdout-b \
    --final tess-vie-psm3 tess-vie-psm3-sauvola app-tesseract app-tesseract-adaptive app-tesseract-best-adaptive
$BENCH -m experiments.ocr_bench.pairs --holdout --root /tmp/pairs-b
# Đo luồng app thật (dùng venv của app). --bodies lưu phản hồi để chấm lại bằng --rescore mà không chạy OCR lại.
CONTRACTDIFF_OCR_ENGINE=tesseract-adaptive .venv/bin/python -m experiments.ocr_bench.run_app_pairs \
    --data /tmp/pairs-b/pairs --out out.json --bodies /tmp/bodies-b
.venv/bin/python -m experiments.ocr_bench.run_app_pairs --data experiments/ocr_bench/data/review \
    --out review.json
.venv/bin/python -m experiments.ocr_bench.run_app_pairs --data /tmp/pairs-b/pairs --out out-v2.json \
    --rescore /tmp/bodies-b
```

Kiểm tra hồi quy và giao diện:

```bash
# PDF số: hai phiên bản backend phải trả JSON giống hệt (bỏ qua ocr_pages/ocr_review), 44 cặp
.venv/bin/python experiments/e2e/digital_regression.py --base-ref main --head-ref HEAD --out /tmp/reg.json
# Giao diện thật (frontend + backend đang chạy); kịch bản change | failed | timeout
NODE_PATH=~/.npm/_npx/9833c18b2d85bc59/node_modules \
CHROME_BIN=~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome \
node experiments/e2e/shoot_bangoc.cjs --url http://127.0.0.1:5173 \
    --old experiments/ocr_bench/data/pairs/chg-06-old.pdf --new experiments/ocr_bench/data/pairs/chg-06-new.pdf \
    --out /tmp/shots/chg06
```

Kết quả nằm ở:
- `experiments/ocr_bench/results/` (Codex, dev + holdout cũ);
- `results-holdout-b/`;
- `results-app-pairs/{dev,holdout-b}/`.

### (a) Chất lượng nhận dạng: holdout-b, 10 trang, 96 dòng

| Cấu hình | CER | Tiền | Ngày | % | Phủ định | Dòng mất | s/trang | RAM đỉnh |
|---|---|---|---|---|---|---|---|---|
| Baseline: Tesseract vie PSM3 thô | 19,4% | 7/12 | 9/12 | 10/12 | 8/10 | 16/96 | 0,68 | 76 MiB |
| Tesseract + Sauvola (Codex) | 1,31% | 8/12 | 12/12 | 10/12 | 10/10 | 0/96 | 0,60 | 226 MiB |
| **Mới: tesseract-adaptive** | **1,03%** | 9/12 | 11/12 | 11/12 | 9/10 | **0/96** | 1,23 | 314 MiB |
| tesseract-best-adaptive | 0,78% | 8/12 | 11/12 | 11/12 | 9/10 | 0/96 | 1,43 | 314 MiB |

- Trên dev, tesseract-adaptive cho CER 0,39%.
- Các engine học sâu (Codex đo trên dev):
  - VietOCR: 88,4% cụm quan trọng, 10 s/trang, 873 MiB;
  - EasyOCR: 84%, 22 s/trang, 4,4 GiB;
  - Paddle: 66%;
  - Rapid: 59%.
- docTR không có checkpoint tiếng Việt.
- Lỗi tiền chủ yếu là "₫" đọc thành "đ".

### (b) Phát hiện thay đổi qua luồng app thật

FP = thay đổi giả. "(n đánh dấu)" = số thay đổi giả được gắn nhãn cần đối chiếu OCR. "Sau sửa" = sau khi sửa mọi dòng mà app đánh dấu cần đối chiếu hoặc nghi do OCR, bằng chữ đúng của đáp án; đây là mô phỏng người dùng sửa.

**Bộ chấm v2** (`run_app_pairs.py`, `scorer_version: 2`). Bảng ngay dưới đây là kết quả cuối, chấm bằng v2. Các bảng sau nó là số cũ chấm bằng v1, giữ lại để tham khảo. Thay đổi của v2:
- Hàng Thêm/Xoá nguyên khối không còn được tính là "tìm thấy" mọi thay đổi nằm bên trong. Nó chỉ khớp khi chính nó là dòng được thêm/xoá; các trường hợp khác là FP.
- Hàng `UNCOMPARED` không phải phát hiện, cũng không phải FP; được đếm riêng.
- So khớp theo token (bỏ dấu câu ở hai đầu), không theo chuỗi con.
- Mỗi chế độ (`auto`, `corrected`) báo riêng:
  - FP được đánh dấu nổi bật (`ocr_variant`/`ocr_low_confidence`), FP chỉ có `ocr_source`, FP không nhãn;
  - "thay đổi thật bị gắn nhãn OCR" = TP có `ocr_variant` (phải bằng 0), và TP có `ocr_low_confidence`.
- Chế độ `corrected` chỉ sửa những dòng mà giao diện hỏi nổi bật.
- Trên phản hồi đã lưu của cặp dev ở `242acd6`, v1 và v2 cho cùng con số. Trên ca review, v1 tính một hàng Xoá nguyên trang là "tìm thấy" việc bỏ chữ "không"; v2 tính đó là FP.


#### Kết quả cuối: trước (242acd6) → sau (nhánh `aedd/bangoc-ocr-fix`), bộ chấm v2

Engine mặc định, cache trống, chạy trên Linux. Kết quả gốc nằm trong `experiments/ocr_bench/results-fix/`.

| Bộ | Chế độ | Tìm đúng | Bỏ sót | FP | FP nhãn nổi | FP chỉ `ocr_source` | FP không nhãn | Hàng Xoá/Thêm nguyên khối giả | Chưa so sánh được | TP gắn `ocr_variant` | TP `ocr_low_confidence` |
|---|---|---|---|---|---|---|---|---|---|---|---|
| dev (15 cặp) | tự động | 23/24 → 23/24 | 1 → 1 | 19 → 19 | 19 → 17 | 0 → 2 | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 | 1 → 1 |
| dev | sau sửa | 24/24 → 24/24 | 0 → 0 | 0 → 2 | 0 → 0 | 0 → 2 | 0 → 0 | 0 → 0 | 0 → 0 | 0 → 0 | 1 → 1 |
| holdout-b (15 cặp) | tự động | 23/24 → 23/24 | 1 → 1 | 37 → 37 | 36 → 29 | 0 → 8 | 1 → 0 | 0 → 0 | 0 → 0 | 0 → 0 | 9 → 9 |
| holdout-b | sau sửa | 24/24 → 24/24 | 0 → 0 | 1 → 8 | 0 → 0 | 0 → 8 | 1 → 0 | 0 → 0 | 0 → 0 | 0 → 0 | 7 → 7 |
| ca review (6 ca) | tự động | 21/25 → 21/25 | 4 → 4 (*) | 5 → 3 | 3 → 1 | 0 → 2 | 2 → 0 | 2 → 0 | 0 → 2 | **4 → 0** | 0 → 0 |
| ca review | sau sửa | 21/25 → 21/25 | 4 → 4 (*) | 2 → 2 | 0 → 0 | 0 → 2 | 2 → 0 | 2 → 0 | 0 → 2 | **4 → 0** | 0 → 0 |

(*) Cả 4 thay đổi bỏ sót đều nằm trên trang scan không đọc được của ca `h-fail-*`. Đáp án ghi chúng là "chưa so sánh được". Trước bản sửa, chúng hiện thành 2 hàng Xoá/Thêm nguyên khối giả. Sau bản sửa, chúng là 2 hàng `UNCOMPARED`.

**Đọc bảng:**
- Thay đổi thật bị gắn "có thể OCR đọc nhầm" giảm từ 4 xuống 0: thuê→thuế và 1,5%→15% trên `q-chg` và `c-chg`.
- FP không nhãn và hàng Xoá/Thêm giả đều về 0.
- Đánh đổi:
  - Sau bản sửa, lỗi chỉ khác dấu thanh trên dòng OCR đọc chắc mang nhãn kín đáo `ocr_source` ("Nguồn: OCR"), không còn nhãn nổi "cần đối chiếu".
  - Người dùng mô phỏng chỉ sửa dòng có nhãn nổi, nên ở chế độ "sau sửa" còn 2 FP (dev) và 8 FP (holdout-b), tất cả mang `ocr_source`.
  - Nếu muốn, có thể cho `ocr_source` hiện rõ hơn. Đó là quyết định sản phẩm.
- Hồi quy PDF số: 44/44 cặp cho phản hồi giống hệt `main` 6daf132, bỏ qua `ocr_pages`/`ocr_review` (`results-fix/digital-regression.json`). Bộ cặp gồm 1 cặp fixtures, dig-01/02 và 41 cặp blitz.
- Thời gian và RAM: không đổi đáng kể. Cặp quét dev khoảng 2,6 s mỗi cặp 2+2 trang. Holdout-b: RAM đỉnh 360 MiB.

**Cặp dev — số cũ (bộ chấm v1, trước bản sửa review):**

| Cấu hình | Giống nhau: FP | Có thay đổi: tìm / FP | Hỗn hợp: tìm / FP | PDF số | Sau sửa: có thay đổi / hỗn hợp / giống nhau |
|---|---|---|---|---|---|
| `main` (không OCR) | 0 | 0/14 | 3/6 | 4/4, 0 FP | (không có gì để sửa) |
| Tesseract thô | 8 (0 đánh dấu) | 13/14 / 11 | 6/6 / 4 | 4/4, 0 FP | 14/14, 9 FP / 6/6, 4 FP / 8 FP |
| **Mới** | 6 (6 đánh dấu) | 13/14 / 9 (9 đánh dấu) | 6/6 / 4 (4 đánh dấu) | 4/4, 0 FP | **14/14, 0 FP / 6/6, 0 FP / 0 FP** |

**Cặp holdout-b — số cũ (bộ chấm v1, trước bản sửa review):**

| Cấu hình | Trang OCR hỏng | Giống nhau: FP | Có thay đổi: tìm / FP | Hỗn hợp: tìm / FP | Sau sửa: có thay đổi / hỗn hợp / giống nhau |
|---|---|---|---|---|---|
| `main` (không OCR) | – | 0 | 0/14 | 3/6 | – |
| Tesseract thô | 6 | 9 (3 đánh dấu) | 11/14 / 10 | 4/6 / 3 | 11/14, 8 FP / 4/6, 3 FP / 7 FP |
| Tesseract + Otsu + đọc lại | 6 | 6 (4) | 11/14 / 6 | 4/6 / 6 | 12/14, 2 FP / 4/6, 2 FP / 2 FP |
| Mới, bản đầu | **0** | 17 (12 đánh dấu) | 13/14 / 17 (16) | 6/6 / 10 (8) | 14/14, 1 FP / 6/6, 1 FP / 3 FP (2 đánh dấu) |
| **Mới, bản cuối** (lọc vết bẩn, mở rộng nhận dạng đọc nhầm) | **0** | **15 (15 đánh dấu)** | 13/14 / 16 (15) | 6/6 / 6 (6) | **14/14, 1 FP / 6/6, 0 FP / 0 FP** |
| best-adaptive | 0 | 17 (13) | 13/14 / 11 (11) | 5/6 / 13 (11) | 14/14, 0 FP / 6/6, 1 FP / 3 FP |

**Nhận xét:**
- Bản mới là cấu hình duy nhất không có trang hỏng trên holdout-b, và sau khi sửa thì tìm đủ 14/14 và 6/6.
- Điểm yếu thật: chế độ tự động trên bản quét khó còn nhiều thay đổi giả. Ở bản cuối, tất cả đều được đánh dấu trừ 1: "bộ." đọc thành "bệ.", từ quá ngắn nên không được coi là đọc nhầm. Người dùng vẫn phải đối chiếu các trang có nhãn "Cần đối chiếu".
- Bản cuối bỏ vết bẩn ở mép dòng, chỉ cho chữ OCR ("hàng. -", "lọc. |"). Bản đọc gốc vẫn giữ trong `ocr_text`. Dòng không có chữ hay số nào không được đưa vào so sánh, nhưng vẫn hiện trên trang.
- **Quy tắc `ocr_variant` (chặt, CONTRACT §4).** Một thay đổi chỉ được coi là "có thể do OCR đọc nhầm" khi:
  - hai bên không có chữ hay số nào (vết bẩn, dấu câu); hoặc
  - có chữ số, nhưng dãy số kèm dấu phân cách (. , / : %) giống hệt hai bên. Vì vậy 1,5% → 15%, 12.500.000 → 125.000.000, 60 → 90 ngày, 10,5 → 105 không bao giờ là variant;
  - và không thêm, bớt hay đổi từ nào trong danh sách cấm. Danh sách gồm:
    - cặp dễ đọc nhầm nhưng khác nghĩa: thuê/thuế, cấm/cầm, trừ/từ, lãi/lại, không/khống, phạt/phát, tăng/tầng, bán/bàn, năm/nằm, …;
    - từ phủ định, cho phép, bắt buộc và giới hạn: được, phải, chưa, chẳng, miễn, tối đa/tối thiểu, ngày, tháng, …
    - (Danh sách đầy đủ: `DENY_WORDS` trong `app/extractors/ocr_lite/service.py`.)
  - Trong phạm vi trên: chỉ khác chữ hoa/thường hoặc dấu câu thì là variant. Chỉ khác dấu thanh/dấu mũ, hoặc lệch một chữ cái trong từ từ 3 chữ trở lên, thì là variant CHỈ KHI dòng OCR "không chắc" (cần đối chiếu, hoặc độ tin cậy dòng dưới 0,90). Trên dòng đọc chắc, đó là thay đổi thật.
  - Bỏ hẳn một từ (ví dụ bỏ "không") không bao giờ là variant.
  - Thay đổi còn lại chạm chữ OCR có lý do `ocr_low_confidence` hoặc `ocr_source`. Không thay đổi nào bị ẩn.
- Có một trường hợp bản cũ bỏ sót đã thấy: baseline đọc "45 ngày" thành "43" mà không có cảnh báo. Bộ đọc lại của bản mới đánh dấu được dòng đó.

**Vì sao không chọn best-adaptive làm mặc định:** CER tốt hơn một chút, nhưng phát hiện thay đổi không tốt hơn (bỏ sót 1 thay đổi ở cặp hỗn hợp). Nó cũng cần tải thêm model 50 MB và chậm hơn khoảng 15%. Nó vẫn dùng được qua biến `CONTRACTDIFF_OCR_ENGINE`.

### (c) Luồng thật

Thời gian đo bằng TestClient, mỗi ca một tiến trình, cache OCR trống.

| Trường hợp | Thời gian mỗi cặp 2+2 trang | RAM đỉnh (tiến trình con) | Ghi chú |
|---|---|---|---|
| Cặp quét, dev | 2,9 s | 99 MiB | khoảng 0,7 s/trang |
| Cặp quét, holdout-b | 3,1–3,3 s | 361 MiB | Sauvola chạy trên trang khó |
| Cặp hỗn hợp | 1,9–2,8 s | 94–344 MiB | |
| So sánh lại sau sửa | 0,7–1,0 s | | dùng cache OCR |
| PDF số, OCR bật | 0,61 s | 91 MiB | |
| PDF số, OCR tắt | 0,52 s | 90 MiB | kết quả giống hệt (4/4, 0 FP); chi phí thêm khoảng 0,1 s |

- Trên trình duyệt (Playwright, Chromium), cặp quét chg-06 cho kết quả trong khoảng 3,3 s khi chưa có cache. Sau khi sửa một dòng và bấm "Cập nhật so sánh", số dòng cần đối chiếu giảm từ 2 xuống 1 và dòng hiện nhãn "Chữ OCR đã sửa".
- Trang hỏng hoặc quá thời gian hiện trong dải "Trang cần xử lý" với lý do bằng tiếng Việt. Ảnh minh hoạ: `docs/screenshots/bangoc-after-1440-ocr-failed.png`.

### Kiểm thử đã chạy (Linux)

- Bản sửa review (nhánh `aedd/bangoc-ocr-fix`):
  - Backend `pytest` toàn bộ: 2294 pass, 9 skip, 4 xfail, 0 lỗi.
  - Test mới:
    - `tests/test_ocr_failures.py`: 9 test API. Gồm timeout tổng, timeout từng trang, thiếu tesseract, MAX_PAGES, runner hỏng, trang scan không đọc được, PDF số giữ nguyên, và xác nhận không sửa.
    - `tests/test_ocr_review_rules.py`: 89 test.
    - `tests/test_number_safety_current.py`: 43 pass, 4 xfail. Các xfail là lỗ hổng đã ghi trong `docs/MERGE-IMPACT-OCR-LITE.md`.
    - `tests/test_bench_scorer_current.py`: 8 test.
  - Frontend: typecheck, lint, 273 test vitest (28 file) và build đều pass.
  - E2E Playwright (`experiments/e2e/shoot_bangoc.cjs`) chạy với backend mới:
    - Luồng đầy đủ ở 1440, 1024 và 390 px: chọn thay đổi → xem bản kia → mở ảnh gốc → sửa OCR → cập nhật so sánh. 0 bước lỗi.
    - Trang OCR lỗi (ca `h-fail-new`): có hàng "Chưa so sánh được", không có "quá 0 giây", 0 bước lỗi.
    - Timeout tổng (`CONTRACTDIFF_OCR_TOTAL_TIMEOUT=0.01`): dải chặn đỏ "Chưa nhận dạng được chữ cho bản cũ/mới", 0 bước lỗi.
    - Ảnh chụp: `docs/screenshots/fix-before-*` và `fix-after-*`.
  - **Chưa xác minh trên Windows.**

## 6. Ảnh giao diện

Thư mục `docs/screenshots/`:
- **Trước khi sửa:** `bangoc-before-*`.
- **Ảnh AGy chụp:** `bangoc-after-*`.
- **Ảnh tôi chụp qua backend OCR thật:** `bangoc-e2e-*`:
  - PDF số: bấm thay đổi, rồi đổi sang vị trí ở bản cũ;
  - bản quét: thay đổi, vùng ảnh gốc, sau khi sửa và cập nhật so sánh, tab Song song;
  - PDF hỗn hợp ở màn 1024 px.

## 7. Hỗ trợ từ công cụ ngoài

- **Codex:** benchmark engine và phản biện tĩnh (`CRITIQUE-CODEX.md`). Codex không mở được ChatGPT trên trình duyệt ("browser access host unavailable"), nên không có vòng phản biện với ChatGPT. Codex cũng không commit được trong sandbox của nó, nên tôi commit thay.
- **AGy:** giao diện Bản gốc (commit `fe33d14`).
- **Manus:** nghiên cứu engine và mẫu giao diện (`experiments/ocr_bench/RESEARCH-MANUS.md`).
- Không gửi tài liệu thật cho dịch vụ ngoài nào.

## 8. Việc còn mở

- Chạy thử trên Windows.
- Tài liệu thật: nhiều cột, bảng, dấu mộc, chữ ký.
- Giảm thay đổi giả tự động trên bản quét khó.
- Ký hiệu "₫".
- Nhãn OCR đã đổi từ "Đã sửa tay" thành "Chữ OCR đã sửa" để khỏi nhầm với nhãn loại thay đổi "Đã sửa".
- Ở ngăn chi tiết, khi cuộn xuống, tiêu đề điều khoản bị che một phần dưới thanh "Chi tiết thay đổi".
- Thay đổi giả do OCR đọc nhầm dấu trên dòng đọc chắc (ví dụ "dứt" → "đứt" ở ca review `q-same`) giờ chỉ có lý do `ocr_source` (hiện kín đáo), không có nhãn "Cần đối chiếu bản gốc". Bộ chấm v2 đếm loại này ở `false_positives_ocr_source_only`.
- Runner OCR render trang theo kích thước trang × DPI và chưa có giới hạn bộ nhớ hay số điểm ảnh (xem `docs/MERGE-IMPACT-OCR-LITE.md`).
