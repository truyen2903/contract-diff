# 10. Trạng thái Hiện tại của Dự án & Bảng Nghiệm thu (Current Project Status)

> **Ngày chốt trạng thái:** `2026-12-03`  
> **Nguyên tắc công bố:** Trung thực tuyệt đối — không tự phê duyệt, không hợp nhất nhánh ứng viên chưa đạt Gate 6, không fast-forward nhánh demo và không đánh dấu hoàn thành mục tiêu khi chưa đủ điều kiện.

---

## 1. Tóm tắt Trạng thái Quản trị Tổng thể

| Tham số trạng thái | Giá trị hiện hành | Ý nghĩa |
|---|---|---|
| **`FINAL_ACCEPTANCE`** | **`HOLD`** | Chưa mở nghiệm thu cuối (Phase E). |
| **`GOAL_ACHIEVED`** | **`false`** | Chưa đủ điều kiện đóng mục tiêu tổng thể. |
| **`DEMO_FAST_FORWARD`** | **`PROHIBITED`** | Nhánh demo `phase-a-hardening` giữ nguyên tại `07d9d2d`. |
| **`DESIGN_LOCK`** | **`13/13 DESIGN_APPROVED_AND_LOCKED`** + **`I-SB-4`** | Toàn bộ 13 đặc tả khóa tại `specs/snapshots/rev6/MANIFEST.json` + 6 điều kiện bắt buộc (`I-SB-1..4`, `I-M7-1`, `I-M8-1`). |
| **`WINDOWS_INTEGRATION`** | **`10/10` Gate 6 `APPROVED`** (`cfee62a`) | Toàn bộ `SEC-F15.2-B` (Win) và `M2`–`M9` đã đạt đánh giá độc lập và tích hợp tuần tự lên `aedd/integration`. |
| **`SEC15B_LINUX_GATE`** | **`CHANGES_REQUIRED` (R7 — Blocker `R7-1`)** | Nhánh `aedd/sec15b-linux-gate` (`3c9c10a`) đã hoàn tất thiết kế `I-SB-4` (`APPROVED` bởi Claude), nhưng kiểm toán mã R7 độc lập của OpenAI Codex (`SEC15B-LINUX-R7-codex.md`) trả `CHANGES_REQUIRED` do 1 blocker `R7-1`. |
| **`FROZEN_PILOT_OUTPUT`** | **`INTACT` (`0` byte diff)** | Tree OID `8f7f122516be0328ca3d8b1e8e9e7e7804e572bb` (`372` tệp) đồng nhất trên mọi nhánh so với `6dd3d8c`. |
| **`EXECUTION_MODE`** | **`MODE_B — MANUAL_HANDOFF`** | Mọi phê duyệt Gate 6 phải đến từ reviewer độc lập; `MIN_AVAILABLE_RAM_GIB = 8.0`. |

---

## 2. Bảng Trạng thái các Nhánh Git và Thẻ Rollback

| Nhánh / Tag | Commit ID (rút gọn / đầy đủ) | Vai trò & Trạng thái |
|---|---|---|
| `main` (`origin/main`) | `6dd3d8c` (`6dd3d8c2d8628d587590ee83e3db9199897a3edf`) | Mốc Baseline Pilot v1 đóng băng trước AEDD (`checkpoint-opt14-20261130`). Không thay đổi. |
| `phase-a-hardening` (local demo) | `07d9d2d` (`07d9d2d2d7b6b5b1e3d467c5208dbfc512603553`) | Nhánh demo ổn định đã duyệt (`H1-H2` + `P0.3` + `H3a8` + `SEC-F15.2-A`, `1.495/1.495` pytest). **Không chạm tới** trong đợt bàn giao này. |
| `origin/phase-a-hardening` | `ecb81e7` (`ecb81e7c3171fb9600282746be6c9fbdf0fb1d91`) | Mốc Mission #7 trên remote. Không thay đổi. |
| **`aedd/integration`** (`origin/aedd/integration`) | **`cfee62a`** (`cfee62a0b6438b382e7d088e325c8ae5fc0046d0`) | Nhánh tích hợp chính chứa đủ 10 mốc đã duyệt trên Windows (`M2` → `SEC-F15.2-B` → `M3`..`M9`). Chờ hợp nhất nhánh Linux sau khi đạt Gate 6 + chạy Phase E. |
| **`aedd/sec15b-linux-gate`** *(candidate)* | **`3c9c10a`** (`3c9c10a72985bb80b0c3aa6e34a543a0b2ebfbb4`) | Nhánh ứng viên khắc phục Linux Layer A R1–R7 (chỉ sửa `app/core/worker.py` và `tests/test_pdf_dos_hardening.py`). **Trạng thái: `CHANGES_REQUIRED` (Blocker `R7-1`) — CHƯA ĐƯỢC PHÊ DUYỆT, KHÔNG MERGE.** |
| **`handoff/windows-word`** | Tách từ `cfee62a` | Nhánh bàn giao 12 tài liệu bằng chứng báo cáo Word (`docs/report-evidence/01..12.md`), đã lọc sạch đường dẫn cục bộ và thông tin nội bộ phù hợp với repository public. |
| Rollback tags | `checkpoint-opt14-20261130` (`6dd3d8c`), `rollback-pre-h3a8` (`4cb6259`), `rollback-pre-sec15a` (`2239b82`) | Các điểm khôi phục đã xác minh. (`rollback-pre-aedd-final` tại `07d9d2d` sẽ tạo trong Phase E.) |

---

## 3. Ma trận Trạng thái từng Mốc Triển khai (`P0` → `M9` → `SEC15B Linux R7`)

| Mốc | Commit tích hợp / ứng viên | Reviewer độc lập & Kết quả Gate 6 | Đã lên Demo (`phase-a-hardening`)? | Ghi chú ngắn gọn |
|---|---|---|---|---|
| **P0** (Audit + Harness + Supervisor) | `4cb6259` | Claude & Antigravity — **`PASSED`** | Có | `aedd-dev-v2` đóng băng, kiểm toán P0.2 hoàn tất. |
| **H1-H2** (`F-01`, `F-14`) | `f24137a` | Antigravity — **`PASSED`** (`H-R4-agy.md`) | Có | `1.019` pytest, đóng ReDoS `33,5s → 0,01s`. |
| **H3a8** (`change_guard`) | `2239b82` | OpenAI Codex — **`APPROVED`** (`H3a8-SEC15A-R-codex.md`) | Có | `1.487` pytest, `31` Vitest, `0/5.000` bất đối xứng Mode B. |
| **SEC-F15.2-A** (PDF Streaming Hotfix) | `07d9d2d` | OpenAI Codex — **`APPROVED`** (`H3a8-SEC15A-R-codex.md`) | Có | `1.495` pytest kết hợp, `page.close()` giải phóng cache. |
| **M2 / P2.a** (`b3-v2`, `LabelChange`) | `5c4f88b` | OpenAI Codex (R2) — **`APPROVED`** (`SEC15B-M2-R2-codex.md`) | Chưa (`HOLD`) | Đóng `M2-B1..3`, `1.522` pytest, `38` Vitest. |
| **SEC-F15.2-B** (PDF DoS — Windows) | `979cc8c` | OpenAI Codex (R3) — **`APPROVED`** (`SEC15B-R3-codex.md`, Win) | Chưa (`HOLD`) | Đóng `SEC-B1/B2`, `2×94p` HTTP 200 `21,425s`; POSIX chuyển sang Linux Gate. |
| **M3** (Alignment `F-02` + `F-19` + `S8`) | `8ca82b6` | Claude Code — **`APPROVED`** (`M3-M9-STAGING-R-independent.md`) | Chưa (`HOLD`) | $L_2^2$ siêu mô-đun (`0/800` cắt chéo), F-02 một pha. |
| **M4 / P1** (Unified IR, `page_line_words`) | `2950cd7` | Claude Code (R3) — **`APPROVED`** (`M4-R3-claude.md`) | Chưa (`HOLD`) | Segment Tree `0/160.000` sai khác, `2×3.200L` HTTP 200 `10,361s`. |
| **M5 / P3** (Router 5 lớp, `PARAGRAPH_MOVE`) | `b9f90a4` | Claude Code — **`APPROVED`** | Chưa (`HOLD`) | `0/150` lệch shortcut, `0/60` báo giả khi đổi ngắt dòng. |
| **M6 / P4** (Pruning `E1–E5`, Fenwick LIS) | `ff7e4ea` | Claude Code — **`APPROVED`** | Chưa (`HOLD`) | `dev_over_budget` `52.900→4.003` cặp (`0,536s`), `0/20.000` lệch LIS. |
| **M7 / P5** (Stage 3 Recovery, `I-M7-1`) | `269d055` | Claude Code — **`APPROVED`** | Chưa (`HOLD`) | `dev_split`/`dev_merge` khớp `1/1`, Luật 5 nguyên văn chặt. |
| **M8 / P6** (Table Diff, `I-M8-1`) | `7e824b3` | Claude Code — **`APPROVED`** | Chưa (`HOLD`) | Ngân sách bảng cách ly `4.000` ô / `2.048` thực thể, bắt Case E `CRITICAL`. |
| **M9 / P7** (`F-16`, `F-20`, Hardening) | `cfee62a` | Claude Code (R2) — **`APPROVED`** (`M4-M9-R2-claude.md`) | Chưa (`HOLD`) | `23,1×` tăng tốc `F-16`, `0/6.000` bất đối xứng `F-20`, `42` Vitest, `0 px` tràn Chrome. |
| **SEC15B Linux `I-SB-4`** (Thiết kế) | `MANIFEST.json` | Claude Code — **`APPROVED & ADOPTED`** (`SEC15B-LINUX-NB1-claude.md`) | N/A | Phê chuẩn thiết kế `RLIMIT_DATA` + `25 ms` `VmHWM` watchdog + pre-send `VmHWM`. |
| **SEC15B Linux Gate R1–R7** (Mã nguồn) | **`3c9c10a`** | OpenAI Codex (R7) — **`CHANGES_REQUIRED`** (`SEC15B-LINUX-R7-codex.md`) | **KHÔNG (BLOCKED)** | Đạt `9/9` bài kiểm tra tuần tự tác giả (`1.658` pytest, `100/100` Layer A); còn **Blocker `R7-1`** ở đường ghi failed-registry khi tiêm lỗi `MemoryError`/`KeyboardInterrupt`. |

---

## 4. Lộ trình Khôi phục Chính xác khi Quay lại Ubuntu (Exact Resume Path)

1. **Bước 1 — Khắc phục Blocker `R7-1` trên `aedd/sec15b-linux-gate` (R8):**
   - Chỉnh `_transition_guard_to_failed()` và luồng `release_worker()` trong `app/core/worker.py` để: (a) bảo toàn nguyên lỗi close gốc và trạng thái terminal failed tra cứu được qua `release_worker()` ngay cả khi thao tác ghi weak/fallback gặp `MemoryError` hoặc bị ngắt; (b) không đẩy tiến trình vốn hỗ trợ weakref sang giữ tham chiếu mạnh khi chỉ tạo weakref gặp `MemoryError`.
   - Thêm regression test đi qua `release_worker()` lần thứ hai vào `tests/test_pdf_dos_hardening.py` (append-only).
2. **Bước 2 — Chạy xác minh tuần tự R8 (`MemAvailable >= 8 GiB`, `MAX_CONCURRENT_HEAVY_TASKS = 1`):**
   - Tạo mới `runs/sec15b-linux-r8-verification.json` và `runs/after-sec15b-linux-r8-verify.json` (không ghi đè bất kỳ artifact R1–R7 nào).
   - Chuẩn bị gói `prompts/CODEX-SEC15B-LINUX-R8-MICRO-DELTA-PACKAGE.md` theo `MODE_B` và chờ `reviews/SEC15B-LINUX-R8-codex.md` với `VERDICT_SEC15B_LINUX_R8: APPROVED` và `VERDICT_SEC15B_LINUX: APPROVED`.
3. **Bước 3 — Nghiệm thu cuối Phase E (chỉ sau khi Codex R8 `APPROVED`):**
   - Tích hợp commit Linux đã duyệt vào `aedd/integration`.
   - Chạy trọn bộ cổng kiểm định cuối (full backend pytest, frontend Vitest/tsc/oxlint/vite build, `14/14` Phase A compat `--revision 07d9d2d`, `27/27` harness `--repeat 3`, kiểm toán bảo mật, live HTTP + Headless Chrome E2E, xác minh `output/` nguyên vẹn).
   - Tạo tag `rollback-pre-aedd-final` tại `07d9d2d`, fast-forward `phase-a-hardening` cục bộ, cập nhật `FINAL-EVIDENCE-REPORT.md` và mới đánh dấu `GOAL_ACHIEVED = true`.
