# 11. Danh mục Chỉ mục Bằng chứng & Truy vết (Evidence Index)

> **Lưu ý bảo mật kho lưu trữ công khai (Public Repository Notice):** Do repository GitHub `truyen2903/contract-diff` đang ở chế độ **public** (`private: false`), toàn bộ tài liệu trong `docs/report-evidence/` chỉ tham chiếu đường dẫn tương đối trong kho mã nguồn và mã định danh/SHA-256 của các tệp bằng chứng. Toàn bộ bản gốc thư mục nội bộ `.orchestration/` (`runs/`, `reviews/`, `specs/`, `decisions.md`, `known-issues.md`, `quality-gates.json`, `benchmark-summary.json`) **không** được đưa lên repository công khai mà được đóng gói riêng thành tệp chuyển máy ngoại tuyến (`contract-diff-internal-evidence-handoff-20261203.tar.gz`) kèm mã kiểm tra SHA-256.

---

## 1. Tài liệu Nền tảng & Báo cáo Giai đoạn trong Repository (`docs/`, `data/`, `README.md`)

| Mã | Đường dẫn tương đối trong Repo | Nội dung & Vai trò bằng chứng |
|---|---|---|
| `DOC-01` | `README.md` | Tổng quan hệ thống, API, hướng dẫn chạy và *Phases 1–7 Support Matrix & Operational Boundaries*. |
| `DOC-02` | `docs/ke-hoach-trien-khai-do-an-v2.md` | Kế hoạch triển khai đồ án v2, phát biểu bài toán, `RQ1–RQ4`, `H1–H3b`, thiết kế 2 tầng sau phản biện. |
| `DOC-03` | `docs/phan-bien/codex-phuong-phap-ky-thuat.md` | Phản biện phương pháp kỹ thuật (`F01–F38`, `M01–M06`) làm cơ sở hoàn thiện thuật toán. |
| `DOC-04` | `docs/phan-bien/antigravity-argon-hoi-dong.md` | Phản biện góc nhìn hội đồng (13 phát hiện + 8 câu hỏi bảo vệ trọng tâm). |
| `DOC-05` | `docs/implementation/phase-a-report.md` | Báo cáo Phase A Hardening (`126/126` pytest, `14/14` compat, kiểm chứng Uvicorn `H1`). |
| `DOC-06` | `docs/implementation/process-isolation-design.md` | Thiết kế cách ly tiến trình worker (`R-LOOP`, `R-CPU`, `MAX_ACTIVE_WORKERS = 2`, hợp đồng `503/504/500`). |
| `DOC-07` | `docs/implementation/mission7-report.md` | Báo cáo Mission #7 RC (`383` pytest, `9` Vitest, Chrome 5 viewport, xuất HTML ngoại tuyến). |
| `DOC-08` | `docs/implementation/optimization-stage-status.md` | Trạng thái tối ưu Option 1 (caching + `tau_lex_floor`) và Option 4 (`INCOMPLETE_BUDGET`). |
| `DOC-09` | `data/mission7-research-workflow.md` | Quy trình thu thập dữ liệu nghiên cứu khoa học `8/7/15` và nguyên tắc tách tập holdout. |

---

## 2. Gói Tập Baseline Pilot v1 Đóng băng (`output/contractdiff-pilot-v1/`)

- **Git Tree OID (xác minh 0 byte sai khác trên mọi nhánh so với `6dd3d8c`):** `8f7f122516be0328ca3d8b1e8e9e7e7804e572bb` (`372` tệp).
- `output/contractdiff-pilot-v1/README.md`: Mô tả gói pilot (`6` cặp `N01–N03`, `T01–T03`, `127` vùng rà soát).
- `output/contractdiff-pilot-v1/evaluation/run-20261130-02/report.md`: Kết quả chạy baseline trước AEDD (text cấu trúc `4/6` đạt, `2/6` lỗi 422 `N01`/`N02`; PDF cấu trúc `0/3` đạt; bảng `T01` mất cấu trúc).
- `output/contractdiff-pilot-v1/CHECKSUMS.sha256`: Khóa toàn vẹn (`dataset.json` tiền tố SHA-256 `116991d24710`).

---

## 3. Mã nguồn & Bộ Kiểm thử Đối chiếu Trực tiếp (`app/`, `frontend/`, `experiments/`, `tests/`)

| Nhóm | Đường dẫn tương đối | Nội dung kiểm chứng |
|---|---|---|
| Hằng số & Isolation | `app/core/config.py`, `app/core/worker.py`, `app/core/jobs.py` | Toàn bộ giới hạn ngân sách, Windows Job Object / Linux `RLIMIT_DATA` + `RLIMIT_AS` + watchdog `25 ms` + `_ProcessCloseGuard` (trên `3c9c10a`). |
| Trích xuất & Phân tích | `app/extractors/pdf_extractor.py`, `layout_cleaner.py`, `app/parsers/contract_parser.py`, `sentence_splitter.py` | Preflight 3 tầng, `page.close()`, Segment Tree `page_line_words`, `A-N7`, `P1-NOSPACE`, `paragraph_boundaries`, `table_grids`. |
| Động cơ thuật toán | `app/engines/{change_guard,similarity,assignment,clause_aligner,diff_router,relationship_recovery,table_diff,text_diff,entity_extractor,entity_delta,review_priority,compact_alignment}.py` | Toàn bộ công thức và thuật toán `H1-H2`, `H3a8`, `M2`–`M9`, `S1–S8`, `I-M7-1`, `I-M8-1`. |
| Lược đồ & Giao diện | `app/schemas/alignment.py`, `frontend/src/{evidence,report,semanticStage,App}.ts(x)`, `components/StructuralTree.tsx` | Lược đồ `b3-v2`, 8 bất biến `SDM-1`, 40+ nhãn tiếng Việt, xuất HTML CSP `<= 4 MiB`, `F-13`. |
| Công cụ đo lường | `experiments/aedd/{cases,harness}.py`, `experiments/check_phase_a_compat.py` | Bộ đo đóng băng `aedd-dev-v2` (27 ca) và kiểm chứng tương thích ngược Phase A (`14/14` SHA-256). |
| Bộ kiểm thử trọng yếu | `tests/test_safety_invariants.py`, `tests/test_pdf_dos_hardening.py`, `tests/test_process_isolation.py`, `tests/test_unified_document.py`, `tests/test_table_diff.py`, `tests/test_production_hardening.py` | Kiểm chứng `S1–S8`, bom PDF V1–V4, Linux R1–R7, `page_line_words`, `I-M8-1`, `F-16`/`F-17`/`F-18`/`F-20`/`A-N7`. |

---

## 4. Đặc tả Khóa (`13/13` + Ledger, trong Gói Chuyển máy Nội bộ `.orchestration/specs/`)

Xác minh khớp `14/14` SHA-256 qua `specs/snapshots/rev6/MANIFEST.json` (SHA-256 `63a35e5dc3ee...`):
- `SEC-F15-2A-hotfix-spec.md` (`c55d2bb3ed8b`, Rev 3)
- `SEC-F15-2B-pdf-dos-hardening-spec.md` (`e7c052d74c80`, Rev 4; điều kiện `I-SB-1..4`)
- `SHARED-DATA-MODEL.md` (`7e3308682434`, Rev 4)
- `M2-P2a-spec.md` (`e25406e79bf5`, Rev 4)
- `M3-alignment-correctness-spec.md` (`8308f7398724`, Rev 5)
- `M4-Phase1-unified-doc-spec.md` (`d1e8d4406abb`, Rev 4)
- `M5-Phase3-router-spec.md` (`43bd509c3bbd`, Rev 4)
- `M6-Phase4-pruning-scalability-spec.md` (`2024aecc737c`, Rev 3)
- `M7-Phase5-relationship-recovery-spec.md` (`cc72d4ecb1ff`, Rev 5; điều kiện `I-M7-1`)
- `M8-Phase6-table-diff-spec.md` (`0b4b4576a13b`, Rev 6; điều kiện `I-M8-1`)
- `M9-Phase7-hardening-spec.md` (`e7f55118386e`, Rev 3)
- `TRACEABILITY-MATRIX.md` (`821945275506`, Rev 3)
- `ALGORITHM-RESEARCH.md` (`cb9fb190d5fd`, Rev 6)
- `REVISION-6-FINDING-LEDGER.md` (`14483ca902a4`)

---

## 5. Báo cáo Đánh giá Độc lập (`.orchestration/reviews/` — Gói Nội bộ)

- **Kiểm toán & Harness:** `P0.2-agy.md`, `P0.3-R-agy.md`, `P0.5-V4-agy.md`.
- **Phản biện thiết kế (Claude Code):** `M2-M9-design-challenge-claude.md`, `M2-M9-rechallenge-claude.md`, `REV3..REV6-*-claude.md`, `SEC15B-LINUX-NB1-claude.md` (`845ca97364fa`, `APPROVED` `I-SB-4`).
- **Kiểm toán mã nguồn Gate 6:**
  - `H-R4-agy.md` (`H1-H2` `PASSED`), `H3a8-SEC15A-R-codex.md` (`H3a8` & `SEC-F15.2-A` `APPROVED`).
  - `SEC15B-M2-R2-codex.md` (`M2` `APPROVED`), `SEC15B-R3-codex.md` (`SEC-F15.2-B` Windows `APPROVED`).
  - `M3-M9-STAGING-R-independent.md` (`M3/M5/M6/M7/M8` `APPROVED`), `M4-M9-R2-claude.md` (`M9` `APPROVED`), `M4-R3-claude.md` (`M4` & Cross-Milestone `APPROVED`).
  - `SEC15B-LINUX-MIGRATION-REVIEW.md` (R1) → `SEC15B-LINUX-R6-codex.md` (`4eeffdb678da`) → **`SEC15B-LINUX-R7-codex.md`** (`CHANGES_REQUIRED`, Blocker `R7-1`).

---

## 6. Tệp Số liệu Chạy Thực nghiệm & Bảo mật (`.orchestration/runs/` — Gói Nội bộ)

- **Tiến triển `aedd-dev-v2`:** `before-6dd3d8c-v2.json` → `after-07d9d2d-combined-verify.json` → `after-sec15b-r3-verify.json` → `after-m2-r2-verify.json` → `after-m4-staging-verify.json` → `after-m6-staging-verify.json` → `after-m9-r2-staging-verify.json` → `after-m4-r3-staging-verify.json` → `after-sec15b-linux-r7-verify.json` (`1e5568b5f330...`).
- **Chấm quan hệ mở rộng `b3-v2`:** `b3v2-extended-dev-scoring-m9.json`.
- **Benchmarks & Hiệu chuẩn:** `m9-hardening-benchmarks.json`, `r2-delta-benchmarks.json`, `r3-delta-benchmarks.json`, `sec-f15-2b-calibration.json`, `sec15b-linux-r7-verification.json` (`889922adbbfc...`).
- **Kiểm chứng an toàn, fuzz, bảo mật & Chrome E2E:** `eval-h3a8-corpus-report.json`, `fuzz-h3a8-report.json`, `audit-p02-after-m9-staging.txt`, `adversarial-probes-m3-m9-staging.txt`, `security-audit-baseline.json`, `security-audit-aedd-integration-cfee62a.json`, `m9-responsive-e2e-chrome.json`.
- **Quản trị:** `decisions.md` (`9168594abc0e...`), `known-issues.md` (`765291a68dbd...`), `quality-gates.json`, `benchmark-summary.json`.
