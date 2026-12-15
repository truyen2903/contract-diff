# Benchmark OCR tiếng Việt offline

Benchmark cho ContractDiff chạy trên Linux bằng CPU. Corpus tự viết gồm 24 trang `dev`, 10 trang `holdout` và 15 cặp PDF gồm 30 tài liệu hai trang, tổng cộng 60 trang trong bộ cặp. Bộ cặp có 4 cặp cùng nội dung, 6 cặp scan có sửa, 3 cặp lai và 2 cặp số. Mỗi trang OCR độc lập có PNG, PDF scan một trang và đáp án trong `truth.json`. Bộ cặp dùng `answer.json` với nguồn chữ từng trang và các thay đổi có nhãn. Bộ sinh tái sử dụng bố cục, biến đổi hộp và cách ghi PDF scan của `experiments/ocr/generate.py`. Phần chấm tái sử dụng chuẩn hóa NFC, Levenshtein, căn chỉnh và chấm cụm của `experiments/ocr/metrics.py`, từ bộ đánh giá ở commit `287d038`.

## Chạy lại từ gốc repo

Máy đo dùng Ubuntu 26.04.1 LTS, Python 3.12.16, Tesseract 5.5.0 với traineddata `4.00.00alpha` (`synth20170629`), GNU Time, font DejaVu Serif/Sans và Noto Serif. Cần `uv`, `curl` và `sha256sum`. Trên Ubuntu, các dependency hệ thống có thể cài bằng:

```bash
sudo apt-get install -y tesseract-ocr tesseract-ocr-vie tesseract-ocr-eng time fonts-dejavu-core fonts-noto-core libgl1 libglib2.0-0t64
```

Cài các môi trường riêng và tải model công khai trước khi chạy offline. Có thể cài lại riêng môi trường gặp lỗi bằng cách truyền tên `bench rapid paddle viet easy doctr` tương ứng cho `setup.sh`.

```bash
bash experiments/ocr_bench/setup.sh
PY=experiments/ocr_bench/.venvs/bench/bin/python
"$PY" -m experiments.ocr_bench.corpus --group dev
"$PY" -m experiments.ocr_bench.pairs
"$PY" -m experiments.ocr_bench.run_bench --group dev
"$PY" -m experiments.ocr_bench.corpus --group holdout
"$PY" -m experiments.ocr_bench.run_bench --group holdout --top 3
"$PY" -m experiments.ocr_bench.run_pairs
"$PY" -m experiments.ocr_bench.report
(cd experiments/ocr_bench/data && sha256sum --check SHA256SUMS)
```

`--top 3` chọn theo kết quả dev đã ghi, lưu lựa chọn rồi mới chạy holdout. `run_pairs` đo ba ứng viên đã chốt, hoặc nhận `--engine` để đo riêng. Chạy tuần tự để so thời gian. `run_bench --engine tess-vie-psm3` chạy lại một cấu hình trên dev. Chỉ định `--results /đường/dẫn` khi muốn ghi báo cáo thử vào thư mục khác. `TESSDATA_PREFIX` có thể trỏ đến thư mục chứa model Tesseract.

Gọi trực tiếp adapter bằng interpreter tương ứng. Hộp đầu ra là pixel trong ảnh đầu vào, kể cả khi adapter deskew và upscale ảnh.

```bash
"$PY" -m experiments.ocr_bench.engines.tesseract \
  --image experiments/ocr_bench/data/dev/dev-01.png --dpi 300 --out /tmp/ocr-page.json
```

## Phạm vi và cách đọc kết quả

- RapidOCR và PaddleOCR dùng detector mobile PP-OCRv5 và model nhận dạng Latin. Paddle dùng CPU với MKL-DNN tắt. VietOCR dùng `vgg_transformer` trên vùng dòng do Tesseract `vie` PSM 3 phát hiện. EasyOCR dùng CRAFT và Latin generation 2 với ngôn ngữ `vi`.
- Dev dùng seed `81239`, holdout dùng `622307`, mẫu câu và tổ hợp suy giảm riêng. Độ phân giải nguồn là 150, 200 hoặc 300 DPI. Điều kiện gồm nghiêng ±1–3°, JPEG chất lượng thấp, blur, nhiễu, tương phản thấp, ba font hỗ trợ dấu tiếng Việt và hai bảng có kẻ khung mỗi nhóm. Bảng chấm theo nội dung ô theo thứ tự hàng. Hộp dòng của trang bảng tương ứng từng ô có chữ.
- Các cặp `same-*` dùng scan sạch 300 DPI ở bản cũ. Bản mới có 150–200 DPI, JPEG, nghiêng và nhiễu. Các bản scan của `chg-*` và `hyb-*` dùng cùng dải điều kiện. Trang chữ PDF do ReportLab tạo. Kích thước trang 504 × 648 pt. Tất cả văn bản là dữ liệu tổng hợp tự viết, gồm một cột và định dạng ngày, tiền, tỷ lệ có kiểm soát.
- Bộ đo cặp gọi worker so sánh PDF theo từ của ContractDiff. Adapter tạm thời chỉ thêm chữ và hộp OCR vào trang có ảnh mà phần trích xuất văn bản để trống. Raster hóa bằng PyMuPDF ở DPI suy ra từ ảnh phủ trang. Trích xuất và OCR được chuẩn bị trước khi gọi worker diff để phép đo áp dụng timeout 120 giây riêng cho mỗi trang. Kiểm tra `dig-*` gọi worker gốc, đối chiếu toàn bộ phản hồi và kiểm đếm lượt gọi OCR. Phép đo cặp chưa bao phủ API HTTP, luồng đối sánh cấu trúc, PDF có lớp chữ ẩn lỗi hoặc ảnh lẫn chữ trên cùng một trang.
- Chấm khớp cụm theo vị trí tham chiếu. Gộp khoảng trắng, chuẩn hóa NFC và cho phép khác hoa/thường ở cụm phủ định. Ký tự số, định dạng số, dấu tiếng Việt và ký hiệu tiền tệ có ảnh hưởng đến điểm. Mất trang, lỗi và timeout vẫn tính toàn bộ chữ và cụm tham chiếu. Cột trang rỗng đếm các subprocess thành công nhưng trả về văn bản trống. Một dòng được tính thiếu khi tổng độ phủ theo chiều ngang dưới 25% bề rộng hộp tham chiếu, chỉ tính hộp OCR giao ít nhất 30% chiều cao tham chiếu. Trang lỗi đóng góp toàn bộ số dòng của nó. Đây là chỉ báo hình học nên một dòng đọc sai vẫn có thể có hộp.
- Thời gian trên trang có sẵn PNG gồm khởi động subprocess, nạp model và nhận dạng. Giá trị 300 DPI lấy riêng các trang nguồn 300 DPI trong cùng nhóm. Tesseract cơ bản nhận DPI nguồn, hai biến thể tiền xử lý nâng trang dưới 300 DPI lên 300 DPI. GNU Time đo RSS đỉnh theo lượt. Timeout 120 giây giết nhóm tiến trình. Mỗi engine học máy dùng tối đa bốn luồng tính toán theo cấu hình adapter, Tesseract giới hạn một luồng.
- Mỗi cặp `same-*` có kỳ vọng 0 cụm diff. Với cặp có sửa, một thay đổi được tính khi chuỗi cũ/mới khớp đúng ở vị trí được gióng trên trang và worker có cụm diff chạm vị trí đó. Một cụm diff có thể chạm nhiều mục đáp án. Số báo giả là số cụm diff thô ở cặp cùng nội dung.
- Ảnh và PDF sinh ra chiếm 74.013.307 byte, vượt mốc 40 MB. Repo lưu script, đáp án, SHA-256 và báo cáo. Lệnh kiểm tra hash yêu cầu đúng font và phiên bản thư viện sinh dữ liệu. Có thể so SHA-256 của model trong JSON kết quả để phát hiện thay đổi trọng số upstream. Các venv và cache model nằm dưới `.venvs/` và `.models/`.

Xem [RESULTS.md](RESULTS.md) để biết số đo, giấy phép và phiên bản engine.
