# 07. Kết quả Kiểm thử Tự động, Property/Fuzz, Differential và E2E (Testing Results)

> **Mục đích tài liệu:** Tổng hợp toàn bộ bằng chứng kiểm thử qua 10 hạng mục kỹ thuật (Unit, Integration, HTTP/PDF E2E, Regression, Property-Based, Differential, Performance, Stress, Security, Adversarial), phân tách rõ kết quả `VERIFIED` (do reviewer độc lập chạy lại) và `REPORTED` (do tác giả chạy theo kịch bản tuần tự), phục vụ Chương 5 báo cáo đồ án.

---

## 1. Tiến triển Quy mô Bộ Kiểm thử Tự động qua các Mốc

| Giai đoạn / Mốc | Backend `pytest` | Frontend `Vitest` & Công cụ tĩnh | Tương thích ngược Phase A | Nguồn & Trạng thái |
|---|---:|---|---:|---|
| Phase A (`e2df6c2`) | `126 passed` (~44s) | — | `14/14` | **REPORTED** (`docs/implementation/phase-a-report.md`) |
| Mission #7 RC (`ecb81e7`) | `383 passed` (`60,38s`) | `9 passed` (`4` tệp) + `tsc`/`lint`/`build` | `14/14` | **REPORTED** (`docs/implementation/mission7-report.md`) |
| H1-H2 (`4cb6259`) | `1.019 passed` | — | `14/14` | **VERIFIED** (`quality-gates.json#H1-H2`) |
| SEC-F15.2-A (cô lập) | `1.027 passed` (`120,63s`) | — | `14/14` vs `4cb6259` | **VERIFIED** (`H3a8-SEC15A-R-codex.md` L263–267) |
| H3a8 (`2239b82`) | `1.487 passed` (`101,84s`) | `31 passed` (`7` tệp) + `tsc`/`oxlint`/`vite` | `14/14` | **VERIFIED** (`H3a8-SEC15A-R-codex.md` L178–182) |
| **Demo `07d9d2d`** (`H3a8+SEC-A`) | **`1.495 passed`** (`119,94s`) | `31 passed` (`7` tệp) | `14/14` | **REPORTED** (`quality-gates.json#SEC-F15.2-A`) |
| M2 R2 (`5c4f88b`) | `1.522 passed` (`124,00s`) | `38 passed` (`8` tệp) + `tsc`/`oxlint`/`vite` | `14/14` vs `07d9d2d` | Full **REPORTED**; Codex **VERIFIED** `502` ca đích (`SEC15B-M2-R2-codex.md`) |
| M3–M9 Staging R1 (`b7e892d`) | **`1.602 passed`** (`217,94s`) | **`40 passed`** (`8` tệp) + `tsc`/`oxlint`/`vite` (`270,99 kB` JS) | **`14/14`** vs `07d9d2d` | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §1) |
| M9 R2 Staging (`f85334b`) | **`1.609 passed`, `1 skipped`** (`193,26s`) | **`42 passed`** (`8` tệp) + `tsc`/`oxlint`/`vite` | **`14/14`** vs `07d9d2d` | **VERIFIED** (`M4-M9-R2-claude.md` §6; ca skip được đóng tại R3 bằng hàm tạo 94p nội tuyến) |
| M4 R3 Staging (`fb440b7`) | `128/128` targeted (`0 skipped`) | — | `14/14` vs `07d9d2d` | **REPORTED** (`quality-gates.json#P1`); Claude **VERIFIED** `160k` differential |
| **Linux R7 (`3c9c10a`, Ubuntu)** | **`1.658 passed`, `0 failed`, `5 Windows skips`** (`134,16s`, `1.663` collected) | *(frontend không đổi)* | **`14/14`** vs `07d9d2d` (`2,641s`) | Full **REPORTED** (`sec15b-linux-r7-verification.json`); Codex R7 **VERIFIED** `12/12` targeted (`11,36s`, `SEC15B-LINUX-R7-codex.md`) |

*(Ghi chú cảnh báo phụ thuộc ghi nhận nguyên văn trên Linux Python `3.14.4`: `StarletteDeprecationWarning: Using httpx with starlette.testclient is deprecated; install httpx2 instead.` — giữ nguyên không nâng cấp gói để tránh trôi môi trường.)*

---

## 2. Kết quả Kiểm chứng Property-Based, Fuzzing và Differential Oracles

Đây là lớp bằng chứng cốt lõi khẳng định độ đúng toán học và tính tất định của các thuật toán `H3a8`, `SEC-F15.2-B` và `M3`–`M9`:

| Hạng mục kiểm chứng | Phạm vi thử nghiệm | Kết quả chính xác | Nguồn & Trạng thái |
|---|---|---|---|
| **H3a8 Corpus tổng hợp** (`DEC-SAFE-20261201`) | `68` ca tổng hợp trên `14` nhóm kịch bản *(không phải chỉ số accuracy thực tế)* | `total_fn = 0`, `total_fp = 0` so với nhãn tác giả | **REPORTED** (`eval-h3a8-corpus-report.json`) |
| **H3a8 Fuzzing 5.000 ca** | `5.000` ca ngẫu nhiên (`3.423` không delta, `1.577` có delta, `1.736` NFD, `519` astral, `500` opcode lỗi) | `0` ngoại lệ, `0` bất tất định, Mode A đối xứng **`0/5.000`**, `symmetric_unexplained_changes` Mode B **`0/5.000`** *(ghi nhận minh bạch: hàm thô `unexplained_changes` có `71/3.423` bất đối xứng do `SequenceMatcher` chọn biên khác nhau khi đảo chiều)* | **REPORTED** (`fuzz-h3a8-report.json`) |
| **H3a8 Metamorphic Safety Oracle** | `300` ca × `4` tính chất = **`1.200` ca** (xóa phủ định, đổi số, xóa hệ số tỷ/triệu, bỏ ngoặc âm) | **`0` vi phạm** (`0,438s`) | **VERIFIED** độc lập bởi Codex (`H3a8-SEC15A-R-codex.md` L180) |
| **H3a8 Codex Independent Probes** | `38` cặp gốc × `6` biến thể = **`228` ca có cấu trúc** + **`264` ca kiểm tra che phủ** | **`0` lỗi** | **VERIFIED** (`H3a8-SEC15A-R-codex.md` L78, L179) |
| **SEC-F15.2-B R3 Lexer Differential** | So sánh `_fast_prescan_stream_ops` với `PDFContentParser` chuẩn | Codex: **`0/2.000`** sai khác; Tác giả: **`0/10.006`** non-deferred (trong `15.000` ca 1–2 luồng) + **`0/1.536`** kiểm tra vị trí byte | **VERIFIED** (`SEC15B-R3-codex.md` L53) & **REPORTED** |
| **M3 Hungarian & Không cắt chéo (`F-19`)** | Ma trận vét cạn & bố cục trùng lặp | **`0/1.500`** lệch nghiệm từ điển vét cạn; **`0/800`** cắt chéo bố cục trùng lặp | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M3) |
| **M4 R3 `page_line_words` Differential** | Đối chiếu Segment Tree với oracle `b7e892d` trên `80.000` ca hữu hạn + `80.000` ca hữu hạn+NaN | **`0/160.000`** sai khác; `5/5` hình lớn (`L=400, W=5.200`) khớp hoàn toàn | **VERIFIED** (`M4-R3-claude.md` §3) |
| **M5 Router & Bất biến ngắt dòng** | So sánh `CERTIFIED_SHORTCUT` vs `FULL_STRUCTURED` & tái ngắt dòng | **`0/150`** sai khác (62 dùng shortcut); **`0/60`** báo giả `PARAGRAPH_MOVE` khi đổi ngắt dòng; **`0/60`** bỏ sót hoán đổi thật | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M5) |
| **M6 Cắt tỉa `E1–E5` & Fenwick LIS** | So sánh cắt tỉa với vét cạn & Fenwick LIS với DP gốc/vét cạn | **`0/710`** (`530+180`) sai lệch cắt tỉa; **`0/20.000`** sai lệch Fenwick LIS vs `07d9d2d` + **`0/3.000`** vs vét cạn | **VERIFIED** (`M3-M9-STAGING-R-independent.md` §5 M6) |
| **M9 Replay Diff, Seam Fuzz & `F-20`** | Kiểm tra replay opcode, mối nối bảng–văn xuôi & đối xứng ghép thực thể | **`0/3.000`** chuỗi opcode không hợp lệ; **`300/300`** seam fuzz hợp lệ (`27/27` dòng xấp xỉ giữ đủ cờ `S3`/`S8`); **`0/6.000`** bất đối xứng `F-20` trên opcode đối chiếu | **VERIFIED** (`M3-M9-STAGING-R` §5 M9; `M4-M9-R2-claude.md` §4) |
| **Bất biến an toàn `S1`–`S8` & Probes đối kháng** | `tests/test_safety_invariants.py` + `runs/adversarial-probes-m3-m9-staging.txt` | **100% PASSED**; **`23/23`** probe đối kháng xuyên `M3–M9`, `I-M7-1`, `I-M8-1`, `N4-1`, `F-18`, `A-N7`, `F-09` đạt | **REPORTED** (`adversarial-probes-m3-m9-staging.txt`) & **VERIFIED** trong `pytest` |

---

## 3. Kiểm thử Trình duyệt Thực tế (Headless Chrome E2E & Responsive)

*(Nguồn: `runs/m9-responsive-e2e-chrome.json` trên `f85334b`, `REPORTED`; và xác minh độc lập của Codex cho H3a8 blank-PDF upload/HTML/print-PDF tại `reviews/H3a8-SEC15A-R-codex.md` L152–157, `VERIFIED`.)*

- **Kiểm tra đa kích thước màn hình (4 viewport):** `390×844` (di động), `768×1024` (máy tính bảng), `1024×768` (laptop nhỏ), `1440×900` (desktop):
  - Tràn ngang (`horizontal overflow`): **`0 px`** trên toàn bộ 3 chế độ Overview / Form / Results ở cả 4 viewport.
  - Lỗi console / lỗi trang chưa bắt / yêu cầu API thất bại: **`0` / `0` / `0`** (sau khi đóng lỗi favicon 404 ở R2).
  - Hiển thị thanh tóm tắt (`summary_visible`), nút xuất báo cáo (`export_visible`), cây cấu trúc (`tree_button_count = 8`): đều đạt trên cả 4 viewport; tải xuống báo cáo HTML (kiểm tra thẻ CSP và nội dung) xác minh trực tiếp tại `1440×900`.
- **Kiểm tra PDF rỗng trực tiếp (Blank PDF E2E):** Xác nhận khi `alignments = []`, giao diện vẫn hiện thanh tóm tắt (`summary_visible = true`), nút xuất HTML (`export_visible = true`) và khối cảnh báo trang (`alert_count = 1`), `0` lỗi console/trang.

---

## 4. Kết quả Kiểm chứng Tuần tự Linux R7 (`3c9c10a`) và Đánh giá Độc lập Codex R7

### 4.1 9/9 Hạng mục Chạy Tuần tự của Tác giả (`runs/sec15b-linux-r7-verification.json`, `REPORTED`, `MemAvailable = 21,892–22,255 GiB`)
1. `isolated_layer_a_100x`: **100/100 passed** (`140,806s`) — đóng triệt để lỗi chập chờn `3/10–5/10` ban đầu trên Linux.
2. `pdf_dos_hardening_10x`: **10/10 lượt đạt** (`43 passed, 0 failed, 3 Windows skips` mỗi lượt; tổng `400,461s`).
3. `r7_focused_r4_to_r7_10x`: **10/10 lượt đạt** (`12 passed, 34 deselected` mỗi lượt; tổng `111,417s`).
4. `process_isolation`: **31 passed, 0 failed, 2 Windows skips** (`30,78s`).
5. `streaming_safety_hardening`: **41 passed, 0 failed, 0 skipped** (`12,31s`).
6. `full_backend_pytest`: **1.658 passed, 0 failed, 5 Windows skips** (`134,16s`; `1.663` collected).
7. `phase_a_compat_07d9d2d`: **14/14 MATCH** (`rc=0`, `2,641s`).
8. `aedd_harness_repeat3` (`after-sec15b-linux-r7-verify.json`): **27/27 ok, 0 bất tất định** (`6,118s`, `dirty=false`, `36/36` hash mã nguồn khớp).
9. `linux_kernel_containment_evidence` & `linux_valid_workload_calibration`: tất cả đầu dò hạt nhân (`160 MiB` sync `MemoryError` `0,03 ms`, `MAP_SHARED` `479 ms`, `V1b`/`V2b`, `2×94p` `9,747s`) đều đạt.

### 4.2 Kiểm chứng Độc lập của OpenAI Codex R7 (`reviews/SEC15B-LINUX-R7-codex.md`, `VERIFIED`)
- **Đã xác nhận đạt:** `12/12` ca kiểm thử đích R4–R7 (`11,36s`), toàn bộ 18/18 SHA-256 bindings, 14/14 đặc tả rev6, 22/22 tệp lịch sử, 36/36 hash ứng dụng, `0` byte sai khác `output/` trên cả 3 worktree, đóng ca R6 gốc (lỗi formatter/diagnostic builder) trên cả sync và deferred Linux spawn.
- **Kết luận Gate 6 (`VERDICT_SEC15B_LINUX_R7: CHANGES_REQUIRED`):** Mở **1 blocker duy nhất `R7-1`** qua kỹ thuật tiêm lỗi bộ nhớ (*in-memory fault injection*): nếu đồng thời cả thao tác ghi weak-registry và strong-fallback trong `_transition_guard_to_failed()` đều ném `MemoryError`, lời gọi `release_worker()` lần thứ hai sẽ tra cứu ra `None` và gọi `process.close()` lại một lần nữa rồi trả thành công giả (ngoài ra lỗi `MemoryError` ở riêng nhánh weakref đẩy tiến trình hỗ trợ weakref sang fallback tham chiếu mạnh, và `KeyboardInterrupt` ở bước tạo weakref thoát khỏi `finally` làm thay thế `OSError(EIO)`). Tần suất thực tế ngoài production là `NOT_VERIFIED`, nhưng theo kỷ luật Gate 6 dự án giữ nguyên trạng thái `CHANGES_REQUIRED` / `HOLD` cho đến khi khắc phục `R7-1` và đánh giá lại ở R8.
