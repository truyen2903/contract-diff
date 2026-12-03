# 08. Cải tiến Bảo mật và Khả năng Chịu lỗi (Security Improvements)

> **Mục đích tài liệu:** Trình bày chi tiết các lỗ hổng bảo mật/từ chối dịch vụ (DoS) đã được phát hiện trên phiên bản Baseline, kiến trúc phòng thủ nhiều lớp đã triển khai trong AEDD (`SEC-F15.2-A`, `SEC-F15.2-B`, `H1-H2`, `M9`, và nhánh Linux `I-SB-4` R1–R7), kết quả kiểm toán tĩnh, và các giới hạn tồn dư minh bạch để đưa vào Chương 3, 4 và 5 báo cáo đồ án.

---

## 1. Bảng Đối chiếu Cải tiến Bảo mật (Trước vs. Sau AEDD)

| Mối đe dọa / Lớp kiểm soát | Trước AEDD (`6dd3d8c` / `security-audit-baseline.json`) | Sau AEDD (`cfee62a` & `3c9c10a` / `security-audit-aedd-integration-cfee62a.json`) | Nguồn & Trạng thái |
|---|---|---|---|
| **1. `SEC-F15.2-A`: Tràn chữ PDF & Rò rỉ bộ nhớ cache trang** | `/api/v1/documents/extract` không áp dụng `MAX_TEXT_CHARS`; toàn bộ `<= 100` trang bị đọc vào RAM trước khi kiểm tra; `flush_cache()` bỏ sót `get_textmap` `lru_cache` gây rò rỉ tuyến tính theo số trang. | Áp dụng đếm streaming `MAX_TEXT_CHARS = 500.000` (tính cả dấu nối `"\n\n"`) trên cả `3/3` route PDF, dừng ngay ở trang 2 nếu tràn; gọi `page.close()` trong `finally:` giải phóng `_layout`/`_objects`/`get_textmap` (đỉnh cấp phát Python ở 25 trang còn `165,9–183,3 KiB < 1 MiB`). | **VERIFIED** (`H3a8-SEC15A-R-codex.md` §3, `16/16` tiêu chí) |
| **2. `SEC-F15.2-B`: Bom tài nguyên PDF & Trần RAM cấp OS (Windows)** | Không giới hạn tỷ lệ bung nén `FlateDecode` (`299 KiB → 602 MiB`), phình `ToUnicode` (`8k → 1,6M` ký tự), bom `100k` toán tử đồ họa (`398 MiB / 51,7s`), đệ quy Form XObject hay trần RAM của tiến trình worker. | Phòng thủ 3 tầng: **Layer A** Windows Job Object (`768 MiB`, fail-closed `SEC-B1`) + ánh xạ chuỗi `MemoryError` → HTTP 422 `.side` (`I-SB-1`); **Layer B** bung nén theo khối `64 KiB` giới hạn `32 MiB`/luồng & `64 MiB` tổng luồng phi ảnh; **Layer C** pre-scan lexer chính xác + giới hạn `100k` ops/trang, `1,5M` tổng ops (`I-SB-3`), `200k` ký tự/trang, XObject depth `16` / calls `10.000` chia sẻ qua `subinterp()` (`I-SB-2`), deadline → HTTP 504. Toàn bộ bom V1–V4 bị chặn `< 128 MiB`. | **VERIFIED** (`SEC15B-M2-R2-codex.md` §SEC-B1, `SEC15B-R3-codex.md` §SEC-B2) |
| **3. `SEC-F15.2-B` Linux Native Containment (`I-SB-4`, R1–R7)** | Trên Ubuntu Linux, `cfee62a` không đặt `RLIMIT_DATA` (`unlimited`), khởi động watchdog `100 ms` `VmRSS` sau `READY` → cấp phát `160 MiB` lọt lưới (`3/10–5/10` lần fail) hoặc vọt `243,9 MiB`. | Đã phê chuẩn thiết kế **`I-SB-4`** (`SEC15B-LINUX-NB1-claude.md`): đặt `RLIMIT_DATA = 768 MiB` + `RLIMIT_AS = 1.536 MiB` trước `open(job)` (`160 MiB` dưới `128 MiB` lỗi `MemoryError` đồng bộ sau **`0,03 ms`**, `VmHWM +0,01 MiB`); watchdog `25 ms` đọc `max(VmHWM, VmRSS)` trước `READY` (`MAP_SHARED` `160 MiB` bị chặn trong `479 ms`); kiểm tra `VmHWM > 0` trước khi trả kết quả; tách 3 pha đóng tiến trình R7 bảo toàn thu hồi FD #2. **Minh bạch trạng thái:** còn **Blocker `R7-1` OPEN** (`CHANGES_REQUIRED`, mục 3 bên dưới). | Thiết kế `I-SB-4` **VERIFIED** (Claude); mã R7 **VERIFIED `CHANGES_REQUIRED` (`R7-1`)** (Codex); Windows/non-Linux POSIX **`NOT_VERIFIED`** trên máy Linux |
| **4. `F-14`: Lỗ hổng Regex ReDoS** | Chuỗi `8.000` chữ số mất `33,5s`, chỉ cần 2 yêu cầu song song làm cạn 2 worker slot (`503`). | Quét tuyến tính $O(N)$ + lượng từ sở hữu `*+`/`++`: `8.000` chữ số chạy trong **`0,01s`** (`>3.000×`). | **VERIFIED** (`quality-gates.json#H1-H2`, `audit-p02-after-m9-staging.txt`) |
| **5. `F-16`: Tấn công CPU bậc ba khi Diff** | Chuỗi `800` token xen kẽ mất `4,401s` (`8,43×`), Phase A không có giới hạn bước. | Diff dẫn hướng neo Patience + Myers chặn cứng `2.000.000` bước + dự phòng thô an toàn (`HIGH` + `PARTIAL`): `800` token = `0,1907s`, `1.400` token = `0,3091s`, `100k` nhị phân ngẫu nhiên = `0,65s`. | **VERIFIED** (`M3-M9-STAGING-R` §5 M9, `M4-M9-R2-claude.md` §4) |
| **6. `A-N7`: Tấn công dấu tổ hợp Unicode (Combining-Mark DoS)** | `40.000` dấu tổ hợp liên tiếp gây `~13,9s` bậc hai trong `unicodedata.normalize("NFC")`. | Giới hạn `MAX_COMBINING_MARKS_PER_CHAR = 16` từ chối `40.000` dấu bằng HTTP 422 `INVALID_TEXT_COMBINING_RUN` trong **`0,20s`** (`~70×`). | **VERIFIED** (`M3-M9-STAGING-R` §5 M9) |
| **7. `F-17`: Rò rỉ tệp hợp đồng tạm & Tấn công Symlink/Junction** | Thư mục tạm `contractdiff-*` (`job.pickle`, `0.pdf`, `1.pdf`) bị rò rỉ vĩnh viễn khi worker sập hoặc bị khóa tệp. | Quét dọn khởi động theo dấu chủ sở hữu `.contractdiff-worker.json` (`sweep_stale_worker_temp_dirs`), từ chối tuyệt đối symlink và Windows junction trên thư mục/mục con/marker, chỉ xóa tệp đã biết, thử lại 3 lần, bỏ qua tiến trình chủ đang sống. | **VERIFIED** (`M3-M9-STAGING-R` §5 M9) |
| **8. `F-18`: Lọc tên tệp chống Path Traversal / CRLF** | Chỉ **`1/3`** route upload (`structured.py`) lọc tên tệp; `/documents/extract` và `/comparisons/pdf` phản chiếu nguyên chuỗi `../../../etc/passwd`. | Dùng chung `safe_filename()` trên **`3/3`** route upload (`documents.py`, `comparisons.py`, `structured.py`): tước `/` và `\`, ký tự điều khiển, `.`/`..`, cắt tối đa `128` ký tự. | **VERIFIED** (`security-audit-aedd-integration-cfee62a.json`, `M3-M9-STAGING-R` §5 M9) |
| **9. Bảo mật Web, Xuất HTML & Rò rỉ đầu vào** | `entry.page` chưa escape trong HTML report; chưa có trần dung lượng HTML; `URL.revokeObjectURL` đồng bộ. | `escapeHtml` trên 100% điểm chèn (gồm `entry.page` & `table_diffs`); CSP `default-src 'none'; style-src 'unsafe-inline'` + `no-referrer` + `object-src 'none'` + `base-uri 'none'`; trần `MAX_B3_HTML_BYTES = 4 MiB` có thông báo cắt; hoãn `URL.revokeObjectURL` `60s`; `RequestBodyLimitMiddleware` (`31 MiB`) & tước nội dung đầu vào trong `RequestValidationError`. | **VERIFIED** (`security-audit-aedd-integration-cfee62a.json`, `H3a8-SEC15A-R-codex.md`, `M3-M9-STAGING-R`) |

---

## 2. Kết quả Kiểm toán Bảo mật Tĩnh (`security-audit-aedd-integration-cfee62a.json`)

Kiểm toán tự động trên mốc tích hợp `aedd/integration` (`cfee62a0b6438b382e7d088e325c8ae5fc0046d0`):
- **Quét lộ khóa / thông tin nhạy cảm (`secret_hits`):** **`0`** phát hiện trên toàn bộ mã nguồn theo dõi.
- **Quét primitive nguy hiểm Python (`dangerous_py_hits`: `shell=True`, `os.system`, `eval`, `exec`):** **`0`** phát hiện.
- **Quét sink XSS Frontend (`frontend_xss_hits`: `dangerouslySetInnerHTML`, `innerHTML`, `outerHTML`, `document.write`, `eval`, `new Function`):** **`0`** phát hiện.
- **Tuyến upload sử dụng `safe_filename`:** **`3/3`** (`documents.py: true`, `comparisons.py: true`, `structured.py: true`).
- **Tính toàn vẹn tập Pilot v1 đóng băng (`frozen_pilot_intact`):** **`true`** (tree OID `8f7f122516be0328ca3d8b1e8e9e7e7804e572bb` khớp 100%).
- **Khóa đặc tả thiết kế (`locked_specs_all_match`):** **`true`** (`14/14` tệp khớp SHA-256).

---

## 3. Phân tích Minh bạch các Giới hạn Bảo mật Còn lại & Blocker `R7-1`

1. **Blocker `R7-1` trên nhánh Linux Gate (`aedd/sec15b-linux-gate` @ `3c9c10a`):**
   - Trong `_transition_guard_to_failed()` (`app/core/worker.py`), nếu tiêm lỗi `MemoryError` vào cả hai bước ghi weak-registry và strong-fallback, lần gọi `release_worker()` tiếp theo không tìm thấy failed guard và gọi lại `process.close()` rồi trả thành công giả; lỗi `MemoryError` ở riêng weakref đẩy tiến trình hỗ trợ weakref sang strong fallback; và `KeyboardInterrupt` tại bước tạo weakref thoát `finally` thay thế `OSError(EIO)`.
   - Tác động thực tế ngoài production là `NOT_VERIFIED`, nhưng nhánh này **chưa được merge** vào `aedd/integration` và giữ nguyên trạng thái `CHANGES_REQUIRED` chờ bản sửa R8 + kiểm toán Codex R8.
2. **Ranh giới containment trên hạt nhân Linux (`I-SB-4` §5 mục 4–6):**
   - `RLIMIT_DATA` (`768 MiB`) chặn đồng bộ vùng nhớ riêng có thể ghi (`VmData`), còn các ánh xạ `MAP_SHARED` / `shmem` / file-backed dựa vào `RLIMIT_AS` (`1.536 MiB`), watchdog `25 ms` `VmHWM` và kiểm tra trước khi gửi (có thể vọt nhẹ trong 1 chu kỳ `25 ms`).
   - Nếu máy chủ Linux khởi động với tham số kernel `ignore_rlimit_data`, `RLIMIT_DATA` chỉ mang tính khuyến nghị và hệ thống lùi về watchdog `25 ms` + pre-send `VmHWM` (đã xác minh `/proc/cmdline` trên máy Ubuntu thử nghiệm có `kernel_ignore_rlimit_data_set = false`).
   - Tuyệt đối không truyền `memory_limit_bytes=0` hay `as_limit_bytes=0` trong môi trường production (chỉ dành cho unit test).
3. **Kiểm toán CVE phụ thuộc trực tuyến (`NOT_VERIFIED` ngoại tuyến):**
   - Môi trường `.venv` cục bộ gồm `74` gói Python (không cài sẵn `pip-audit`) và `frontend/package-lock.json`; lệnh `pip-audit` và `npm audit` cần được chạy trên CI trực tuyến có quyền truy cập cơ sở dữ liệu lỗ hổng.
4. **Ranh giới mô hình đe dọa:** Cách ly tiến trình worker bảo vệ tính sẵn sàng (availability) và chặn cạn RAM/CPU, nhưng tiến trình con vẫn chạy dưới cùng tài khoản người dùng OS (chưa phải sandbox cấp container/seccomp/AppArmor cho môi trường multi-tenant công khai).
