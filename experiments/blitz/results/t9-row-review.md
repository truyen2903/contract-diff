# T9 row review before and after

Both runs called `jobs.compare_structured_pdf_files` on the same PDFs. Row indices are zero-based within the table body. The table number is the order in the comparison result.

An added or deleted column carries its own table-level review. The row's changed-cell count covers mapped columns.

## 10-giao-nhan

Vải địa kỹ thuật changes from 620 to 680 in Khối lượng. The added Hạn giao column is reviewed at table level.

| Table | Row | Old → new index | Status | Changed cells | Before priority | Before warnings | After priority | After warnings |
| ---: | --- | --- | --- | ---: | --- | --- | --- | --- |
| 1 | Vải địa kỹ thuật | 0 → 1 | MODIFIED | 1 | HIGH | DATE_OR_DURATION_CHANGE, UNEXPLAINED_NUMBER_CHANGE | HIGH | DATE_OR_DURATION_CHANGE, UNEXPLAINED_NUMBER_CHANGE |
| 1 | Bu lông neo | 1 → 4 | MOVED | 0 | HIGH | TABLE_REQUIRES_MANUAL_REVIEW, UNEXPLAINED_NUMBER_CHANGE | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Cát đệm | 2 → — | DELETED | 0 | HIGH | TABLE_REQUIRES_MANUAL_REVIEW | HIGH | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Sơn chống gỉ | 3 → 0 | MOVED | 0 | HIGH | TABLE_REQUIRES_MANUAL_REVIEW, UNEXPLAINED_NUMBER_CHANGE | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Gioăng cao su | 4 → 3 | UNCHANGED | 0 | HIGH | UNEXPLAINED_NUMBER_CHANGE | LOW | — |
| 1 | Băng chống thấm | — → 2 | ADDED | 0 | HIGH | TABLE_REQUIRES_MANUAL_REVIEW | HIGH | TABLE_REQUIRES_MANUAL_REVIEW |
| 2 | Độ kín | 0 → 0 | UNCHANGED | 0 | LOW | — | LOW | — |
| 2 | Độ ẩm | 1 → 1 | UNCHANGED | 0 | LOW | — | LOW | — |
| 2 | Ngoại quan | 2 → 2 | UNCHANGED | 0 | LOW | — | LOW | — |

## 12-doi-soat

| Table | Row | Old → new index | Status | Changed cells | Before priority | Before warnings | After priority | After warnings |
| ---: | --- | --- | --- | ---: | --- | --- | --- | --- |
| 1 | Lớp phủ | 0 → 0 | MODIFIED | 2 | CRITICAL | CRITICAL_PRIORITY_CHANGE, UNEXPLAINED_NUMBER_CHANGE | CRITICAL | CRITICAL_PRIORITY_CHANGE, UNEXPLAINED_NUMBER_CHANGE |
| 1 | Bột lọc | 1 → 1 | MODIFIED | 2 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Chiết khấu | 2 → 2 | MODIFIED | 2 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 2 | Chạy thử có tải | 0 → 0 | MODIFIED | 1 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 2 | Chạy thử nguội | 1 → 1 | UNCHANGED | 0 | LOW | — | LOW | — |
| 2 | Đo áp lực | 2 → 2 | UNCHANGED | 0 | LOW | — | LOW | — |

## 17-lai-chau-ha-tang

Nhà kho and Phòng sấy each gain four values in mapped columns. Both rows retain `UNEXPLAINED_NUMBER_CHANGE` and `HIGH` priority. The added Thuế GTGT column contains the new 8% values and the table remains `CRITICAL`.

| Table | Row | Old → new index | Status | Changed cells | Before priority | Before warnings | After priority | After warnings |
| ---: | --- | --- | --- | ---: | --- | --- | --- | --- |
| 1 | Văn phòng làm việc | 0 → 11 | MOVED | 0 | HIGH | TABLE_REQUIRES_MANUAL_REVIEW, UNEXPLAINED_NUMBER_CHANGE | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Ban giám đốc | 1 → 12 | MOVED | 0 | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Phòng kế toán, hành chính | 2 → 13 | MOVED | 0 | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Nhà kho, nhà xưởng | 3 → 0 | UNCHANGED | 0 | HIGH | UNEXPLAINED_NUMBER_CHANGE | LOW | — |
| 1 | Nhà kho | 4 → 1 | MODIFIED | 4 | CRITICAL | CRITICAL_PRIORITY_CHANGE, UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Xưởng sơ chế | 5 → 2 | UNCHANGED | 0 | HIGH | UNEXPLAINED_NUMBER_CHANGE | LOW | — |
| 1 | Làm khô | 6 → 3 | UNCHANGED | 0 | HIGH | UNEXPLAINED_NUMBER_CHANGE | LOW | — |
| 1 | Phòng sấy | 7 → 4 | MODIFIED | 4 | CRITICAL | CRITICAL_PRIORITY_CHANGE, UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Sân phơi | 8 → — | DELETED | 0 | HIGH | TABLE_REQUIRES_MANUAL_REVIEW | HIGH | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Xưởng chế biến | 9 → 5 | UNCHANGED | 0 | HIGH | UNEXPLAINED_NUMBER_CHANGE | LOW | — |
| 1 | Khác | 10 → 6 | UNCHANGED | 0 | HIGH | UNEXPLAINED_NUMBER_CHANGE | LOW | — |
| 1 | Hệ thống điện | 11 → 7 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Hệ thống cấp nước | 12 → 8 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Hệ thống xử lý chất thải | 13 → 9 | MODIFIED | 1 | MEDIUM | — | MEDIUM | — |
| 1 | Rãnh thoát nước | — → 10 | ADDED | 0 | CRITICAL | CRITICAL_PRIORITY_CHANGE, TABLE_REQUIRES_MANUAL_REVIEW | CRITICAL | CRITICAL_PRIORITY_CHANGE, TABLE_REQUIRES_MANUAL_REVIEW |

## 24-khanh-hoa-may-tinh

| Table | Row | Old → new index | Status | Changed cells | Before priority | Before warnings | After priority | After warnings |
| ---: | --- | --- | --- | ---: | --- | --- | --- | --- |
| 1 | Bộ vi xử lý | 0 → 0 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Công nghệ CPU | 1 → 1 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Số nhân | 2 → 2 | MODIFIED | 1 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Số luồng | 3 → 3 | MODIFIED | 1 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Tốc độ CPU | 4 → 4 | MODIFIED | 1 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Tốc độ tối đa | 5 → 5 | MODIFIED | 1 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Bộ nhớ đệm | 6 → 6 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Bộ nhớ trong (RAM) | 7 → 7 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | RAM | 8 → 8 | MODIFIED | 1 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Loại RAM | 9 → 9 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Tốc độ Bus RAM | 10 → 10 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Số khe cắm | 11 → 11 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Hỗ trợ RAM tối đa | 12 → 12 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Ổ cứng | 13 → 19 | MOVED | 0 | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Dung lượng | 14 → 20 | MOVED | 0 | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Tốc độ vòng quay | 15 → 21 | MOVED | 0 | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Khe cắm SSD mở rộng | 16 → 22 | MOVED | 0 | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW | MEDIUM | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Ổ đĩa quang (ODD) | 17 → — | DELETED | 0 | HIGH | TABLE_REQUIRES_MANUAL_REVIEW | HIGH | TABLE_REQUIRES_MANUAL_REVIEW |
| 1 | Màn hình | 18 → 13 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Kích thước màn hình | 19 → 14 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Độ phân giải | 20 → 15 | MODIFIED | 1 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Tần số quét | 21 → 16 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Công nghệ màn hình | 22 → 17 | MODIFIED | 1 | CRITICAL | CRITICAL_PRIORITY_CHANGE, UNEXPLAINED_NUMBER_CHANGE | CRITICAL | CRITICAL_PRIORITY_CHANGE, UNEXPLAINED_NUMBER_CHANGE |
| 1 | Đồ Họa (VGA) | 23 → 23 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Card màn hình | 24 → 24 | UNCHANGED | 0 | MEDIUM | — | LOW | — |
| 1 | Kết nối (Network) | 25 → 25 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Wireless | 26 → 26 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | LAN | 27 → 27 | MODIFIED | 1 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Bluetooth | 28 → 28 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Bàn phím , Chuột | 29 → 29 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Kiểu bàn phím | 30 → 30 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Chuột | 31 → 31 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Giao tiếp mở rộng | 32 → 32 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Kết nối USB | 33 → 33 | UNCHANGED | 0 | MEDIUM | — | LOW | — |
| 1 | Kết nối HDMI/VGA | 34 → 34 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Tai nghe | 35 → 35 | UNCHANGED | 0 | MEDIUM | — | LOW | — |
| 1 | Camera | 36 → 36 | UNCHANGED | 0 | MEDIUM | — | LOW | — |
| 1 | Card mở rộng | 37 → 37 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | LOA | 38 → 38 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Kiểu Pin | 39 → 39 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Sạc pin | 40 → 40 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Hệ điều hành (bản quyền) đi kèm | 41 → 41 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Kích thước (Dài x Rộng x Cao) | 42 → 42 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Trọng Lượng | 43 → 43 | MODIFIED | 1 | HIGH | UNEXPLAINED_NUMBER_CHANGE | HIGH | UNEXPLAINED_NUMBER_CHANGE |
| 1 | Màu sắc | 44 → 44 | MODIFIED | 1 | MEDIUM | — | MEDIUM | — |
| 1 | Xuất Xứ | 45 → 45 | UNCHANGED | 0 | LOW | — | LOW | — |
| 1 | Bề mặt màn hình | — → 18 | ADDED | 0 | HIGH | TABLE_REQUIRES_MANUAL_REVIEW | HIGH | TABLE_REQUIRES_MANUAL_REVIEW |
