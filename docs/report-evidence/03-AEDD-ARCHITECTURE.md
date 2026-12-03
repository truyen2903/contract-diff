# 03. Kiến trúc Hệ thống AEDD (AEDD Architecture)

> **Mục đích tài liệu:** Trình bày chi tiết kiến trúc tổng thể sau chu kỳ cải tiến **AEDD (Architecture- & Evidence-Driven Development, Phases 1–7, Milestones M2–M9 + H3a8 + SEC-F15.2-A/B)**, mô hình dữ liệu chuẩn `b3-v2`, hệ thống 8 bất biến an toàn (`S1`–`S8`), cơ chế cách ly tiến trình và kiểm kê toàn bộ các module phần mềm để phục vụ Chương 3 báo cáo đồ án.

---

## 1. Sơ đồ Kiến trúc Đường ống Tổng thể (End-to-End Pipeline)

```mermaid
flowchart TD
    UI["React/TypeScript Review UI & Offline HTML Exporter (CSP <= 4 MiB)"]
    API["FastAPI Layer + RequestBodyLimitMiddleware (31 MiB) + safe_filename (3/3 routes)"]
    POOL["Worker Admission Control (BoundedSemaphore MAX_ACTIVE_WORKERS=2, 30s Unified Deadline)"]

    subgraph WORKER["Isolated Spawned Worker Process (Layer A: Win Job 768 MiB / Linux RLIMIT_DATA 768 MiB + RLIMIT_AS 1536 MiB + 25ms VmHWM Watchdog)"]
        EXT["1. PDF Extraction & 3-Layer DoS Preflight (SEC-F15.2-A/B, M4 O((W+L)log(W+L)) page_line_words)"]
        CLN["2. Layout Cleaner & Unicode Guard (Soft-mask Header/Footer, NFC, A-N7 <=16 combining marks)"]
        PRS["3. Unified Document IR Parser (M4: HFSM, P1-NOSPACE, 4-rule heading, paragraph_boundaries, table_grids)"]
        RTR["4. Stage 1 Adaptive Diff Router (M5: EXACT_FAST_PATH / CERTIFIED_SHORTCUT / FULL_STRUCTURED)"]
        ALN["5. Two-Stage Clause Aligner (M3 F-02+F-19 L2^2 + M6 Subtree Vec, E1-E5 Pruning, Fenwick LIS)"]
        TBL["6. Structure-Aware Table Diff (M8: PIPE/TAB/PDF_GEOMETRY, Isolated 4k cells / 2048 entities, I-M8-1)"]
        LDF["7. Local Word Diff (M9 F-16 Anchor Patience + Capped Myers + Coarse S3 Fallback + F-09 NFC)"]
        SEM["8. Semantics, Pairing & Safety Net (H1-H2 Linear Numbers, M9 F-20 Symmetric Hungarian, H3a8 change_guard, S8 Floor)"]
        REC["9. Stage 2/3 Relationship Recovery (M5 PARAGRAPH_MOVE + M7 SPLIT/MERGE/M:N/CROSS_TYPE, Rule 5 & I-M7-1)"]
        SER["10. Wire-Exact b3-v2 Validation & Serialization (M2 SDM-1..4, MAX_COMPACT_BYTES=8 MiB)"]
    end

    UI <--> API
    API --> POOL
    POOL --> EXT
    EXT --> CLN --> PRS --> RTR --> ALN --> TBL --> LDF --> SEM --> REC --> SER
    SER --> POOL --> API
```

---

## 2. Kiến trúc Cách ly Tiến trình và Phòng thủ Tài nguyên Đa tầng

*(Nguồn: `docs/implementation/process-isolation-design.md`, `app/core/worker.py`, `app/extractors/pdf_extractor.py`, đặc tả khóa `SEC-F15-2B-pdf-dos-hardening-spec.md`, và addendum `I-SB-4` phê chuẩn trong `SEC15B-LINUX-NB1-claude.md`)*

```mermaid
sequenceDiagram
    participant C as Client / React UI
    participant F as FastAPI Parent Process
    participant S as Worker Slot (Semaphore=2)
    participant W as Spawned Worker Child
    participant WD as OS Cap / Linux 25ms VmHWM Watchdog

    C->>F: POST /comparisons/structured/pdf (<= 31 MiB)
    F->>F: Validate magic bytes, safe_filename, combining marks (A-N7)
    F->>S: Acquire slot (non-blocking -> 503 if full)
    F->>W: Spawn fresh worker + temp dir + .contractdiff-worker.json (F-17)
    F->>WD: Attach Windows Job Object (768 MiB) OR start Linux 25ms VmHWM Watchdog
    W->>W: Install Linux RLIMIT_DATA (768 MiB) & RLIMIT_AS (1536 MiB) before open(job)
    WD-->>W: Send READY handshake after verifying containment active (N-B3)
    W->>W: Layer B (32/64 MiB stream) -> Layer C (100k/1.5M ops, 200k chars/p) -> AEDD Pipeline
    alt Exceeds OS Memory Cap / Preflight Budget
        WD-->>F: Kill worker / MemoryError chain -> PDFResourceLimitError (I-SB-1)
        F-->>C: HTTP 422 PDF_RESOURCE_LIMIT_EXCEEDED (with .side)
    else Exceeds 30.0s Deadline
        F->>W: Terminate / Kill worker tree
        F-->>C: HTTP 504 PROCESSING_TIMEOUT
    else Normal Completion
        W->>W: Linux pre-send strict VmHWM check (require_hwm=True)
        W-->>F: Wire-exact JSON bytes (<= 32 MiB pipe / <= 8 MiB compact)
        F->>S: Cleanup temp dir (refuse symlinks/junctions) & release slot
        F-->>C: HTTP 200 StructuredComparisonResponse (b3-v2)
    end
```

### Nguyên tắc phòng thủ theo chiều sâu (Defense-in-Depth)
1. **Tầng biên HTTP (`app/main.py`, `app/api/routes/*`):** Giới hạn tổng thân yêu cầu (`31 MiB`), kích thước mỗi tệp (`15 MiB`), chặn ký tự tổ hợp độc hại (`<= 16` dấu/ký tự — `A-N7`), lọc tên tệp `safe_filename()` trên `3/3` route upload (`F-18`), và xóa nội dung đầu vào khỏi lỗi `RequestValidationError`.
2. **Tầng A — Cách ly tiến trình & Giới hạn RAM cấp OS (`app/core/worker.py`):** Bảo đảm an ninh chính (*primary security boundary*). Chặn treo CPU bằng deadline hợp nhất `30,0s`, chặn tranh chấp tài nguyên bằng `MAX_ACTIVE_WORKERS = 2` (trả `503` ngay, không xếp hàng), chặn rò rỉ tệp tạm bằng cơ chế quét có dấu chủ sở hữu và từ chối symlink/junction (`F-17`), giới hạn RAM cứng `768 MiB` (Job Object trên Windows; `RLIMIT_DATA = 768 MiB` + `RLIMIT_AS = 1.536 MiB` + watchdog `25 ms` `VmHWM` + kiểm tra `VmHWM` trước khi gửi trên Linux theo `I-SB-4`).
3. **Tầng B & C — Kiểm soát giải nén & thông dịch PDF (`app/extractors/pdf_extractor.py`):** Chặn sớm trước khi cấp phát lớn: `32 MiB`/luồng, `64 MiB` tổng luồng phi ảnh (bỏ qua `/Subtype /Image`), `200.000` ký tự giải mã/trang (`N-B2`), `100.000` toán tử/trang, `1.500.000` tổng toán tử (`I-SB-3`), độ sâu Form XObject `<= 16` và tổng lượt gọi `<= 10.000` chia sẻ qua `subinterp()` (`I-SB-2`), kèm `page.close()` giải phóng toàn bộ cache mỗi trang (`SEC-F15.2-A`).

---

## 3. Thiết kế Mô hình Dữ liệu Chuẩn `b3-v2` (`SHARED-DATA-MODEL`, `M2`)

*(Nguồn: `app/schemas/alignment.py`, `app/schemas/structure.py`, đặc tả `SHARED-DATA-MODEL.md` Rev 4 và `M2-P2a-spec.md`)*

### 3.1 Nguyên lý tương thích ngược và tuần tự hóa chính xác mức byte (Wire-Exact)
- Mọi trường `b3-v1` bắt buộc được giữ nguyên; các trường mở rộng `b3-v2` (`change_types`, `label_change`, `relations`, `routing`, `table_diffs`, `processing_status`, `limitations`, `evidence_basis`) có tính cộng thêm (*additive*) và bị lược bỏ khi rỗng/mặc định qua hàm chuẩn hóa duy nhất `serialize_structured_response()`.
- Nhờ đó, kích thước kiểm tra trong worker (`check_compact_size <= 8 MiB`) và chuỗi byte HTTP trả ra từ FastAPI khớp nhau **100% từng byte** (`SDM-2`).

### 3.2 Các thực thể dữ liệu cốt lõi mới trong `b3-v2`
1. **Chứng cứ thay đổi đa chiều (`change_types` + `LabelChange`):** Thay vì ép mỗi dòng vào một nhãn đơn trị dễ mất thông tin khi một điều khoản vừa bị đánh số lại vừa bị sửa nội dung, `b3-v2` tách bạch:
   - `change_types`: tập nhãn đa chiều (ví dụ `CONTENT_CHANGED`, `RENUMBERED`, `FORMAT_CHANGED`, `MOVED`, `PARENT_CHANGED`).
   - `label_change` (`DEC-M2-LABEL-SPAN-20261201`): lưu tường minh `old_label`, `new_label`, `kind` (`RENUMBERED` / `ADDED` / `DELETED`), `old_span`, `new_span` dựa trên khóa tương đương chuẩn hóa $\kappa(\ell)$ (`Điều 2` và `ĐIỀU 2` có cùng $\kappa = \text{"2"}$ nên không báo giả `RENUMBERED`, nhưng vẫn hiển thị làm nổi định dạng `M2-B2`).
2. **Quan hệ bậc cao (`NodeRelation`) & 8 bất biến `SDM-1`:** Biểu diễn thống nhất cho `PARAGRAPH_MOVE` (`M5`), `ONE_TO_MANY_SPLIT`, `MANY_TO_ONE_MERGE`, `MANY_TO_MANY_RESTRUCTURE`, `ONE_TO_ONE` / `CROSS_TYPE_MATCH` (`M7`), và `TABLE_ROW_MOVE` (`M8`). Bộ kiểm tra `app/schemas/alignment.py` cưỡng chế cả 8 bất biến `SDM-1`:
   - (1) `relation_id` duy nhất; (2) bản số vai trò hợp lệ (`SOURCE`/`PART`/`TARGET`); (3) thành viên không trùng lặp; (4) mọi span chứng cứ phải là tập con hợp lệ của nút sở hữu (với `TABLE_CELL_CHANGE`, span độ rộng 0 chỉ hợp lệ trên ô rỗng đã xác thực trong `node.table_grids` — `M2-B3`); (5) `paired_with_index` đối xứng; (6) `relation_ids` hai chiều và mỗi nút thuộc đúng 1 quan hệ; (7) tính loại trừ quyền sở hữu span; (8) tổng hợp cảnh báo và `needs_review` nhất quán.
3. **Biểu diễn tài liệu thống nhất (`M4` `structure.py`):** Bổ sung `heading_span`, `paragraph_boundaries` (dựa trên khoảng trống `line_index` trước khi lọc dòng trống, đóng lỗ hổng `H6-7`), và `table_grids` chỉ lưu tọa độ span (không nhân đôi văn bản thô, giới hạn `4.000` ô/tài liệu).
4. **Siêu dữ liệu định tuyến (`RoutingMetadata`, `M5`) & Kết quả bảng (`TableDiff`, `M8`):** Công khai tuyến xử lý (`EXACT_FAST_PATH`, `CERTIFIED_SHORTCUT`, `FULL_STRUCTURED`, `HEURISTIC_ROUTE`, `BUDGET_LIMITED`), trạng thái hoàn chỉnh (`COMPLETE` / `PARTIAL`), trạng thái phân tích bảng (`COMPLETE` / `REFUSED_IRREGULAR` / `INCOMPLETE_BUDGET`) và danh sách `limitations[]`.

---

## 4. Hệ thống 8 Bất biến An toàn Hình thức (`S1`–`S8`) & 6 Điều kiện Bắt buộc

*(Nguồn: `H3a7-safety-redesign-spec.md`, `SHARED-DATA-MODEL.md` Rev 4 §3, kiểm thử tự động trong `tests/test_safety_invariants.py`)*

| Mã | Tên bất biến / Điều kiện | Nội dung hình thức & Cơ chế cưỡng chế |
|---|---|---|
| **S1** | Không bỏ sót im lặng số / phủ định | Mọi chỉnh sửa chưa được giải thích 100% chạm tới số, dấu/ngoặc kế toán `(25 000)`, hoặc từ phủ định trong cặp dòng đã ghép BẮT BUỘC bật `needs_review = True` kèm mã cảnh báo tường minh. |
| **S2** | Bất định không được làm im lặng cảnh báo | Thiếu bằng chứng khử nhập nhằng không bao giờ là bằng chứng "không đổi nghĩa" (`DEC-SAFE-20261201`: xóa sạch danh sách miễn trừ từ `"không"`). |
| **S3** | Suy thoái & dự phòng an toàn | Timeout, vượt ngân sách (`INCOMPLETE_BUDGET`), từ chối bảng (`REFUSED_IRREGULAR`), hay diff thô xấp xỉ (`approximated=True`) không bao giờ được xóa cảnh báo hoặc báo cáo là `COMPLETE` / `LOW` / `needs_review=False`. |
| **S4** | Lưới an toàn không làm méo ưu tiên | `change_guard` không được nâng `review_priority` hay sửa `semantic_signals`; `needs_review == bool(warnings)`; `priority_rules_version == "b3-priority-v2"`. |
| **S5** | Lan truyền cảnh báo & bản địa hóa đầu cuối | Mọi mã cảnh báo từ Backend lan truyền nhất quán sang API → React UI → báo cáo HTML/PDF với 100% nhãn tiếng Việt (`frontend/src/semanticStage.ts`), `escapeHtml` và CSP chặt. |
| **S6** | Bảo toàn tọa độ span & Unicode | Tối ưu hóa, chuẩn hóa NFC/NFD (`F-09`) hay ký tự ngoài BMP không làm sai lệch tọa độ gốc trên văn bản đầu vào. |
| **S7** | Bất biến theo thứ tự đối xứng `(old, new)` | Đảo chiều `(old, new) ↔ (new, old)` phải bảo toàn tập cảnh báo an toàn (`symmetric_unexplained_changes`: $W_{\text{sym}} = W_{\text{fwd}} \cup W_{\text{rev}}$; `F-20` Hungarian đối xứng). |
| **S8** | Bảo toàn rủi ro toàn cục (`DEC-RISK-PRESERVATION-20261201`) | Không một bước ghép heuristic nào (`M3` F-02, `M5`, `M7`, `M8`, `M9`) thiếu bằng chứng xác nhận mạnh được phép hạ `review_priority` thấp hơn sàn đánh giá chưa ghép $P_{\text{base}} = \max(\text{classify}(\text{DELETED } u), \text{classify}(\text{ADDED } v))$. |
| **I-SB-1..4** | 4 điều kiện phòng thủ PDF & Linux OS | `I-SB-1`: ánh xạ chuỗi `MemoryError` → HTTP 422 `.side`; `I-SB-2`: chia sẻ `_PreflightBudget` qua `subinterp()`; `I-SB-3`: `MAX_PDF_TOTAL_OPS = 1.500.000` & deadline → HTTP 504; `I-SB-4`: Linux `RLIMIT_DATA` + `25 ms` `VmHWM` watchdog + pre-send `VmHWM`. |
| **I-M7-1** | Sàn dòng thành viên Stage 3 (`M7`) | Chỉ cho phép phân loại lại entity delta trên các dòng thành viên split/merge khi thỏa 100% Luật 5 nguyên văn chặt chẽ; ngược lại giữ nguyên đầy đủ `entity_deltas`, `review_priority` và `warnings` của từng dòng thành viên. |
| **I-M8-1** | Hoàn chỉnh & cách ly bảng biểu (`M8`) | Phần 1: chạy sàn an toàn toàn dòng (B3 + H3a8) trên MỌI cặp dòng bảng khớp có `old_line != new_line` bất kể `TableRowDiff.status` (bắt trường hợp xóa cột `Tiền tệ`); Phần 2: bắt tràn giới hạn B3 cục bộ trong `table_diff` thành `INCOMPLETE_BUDGET` + sàn `CRITICAL` mà không làm hỏng các điều khoản văn xuôi bên ngoài. |

---

## 5. Kiểm kê Kiến trúc Module Phần mềm (`aedd/integration` @ `cfee62a`)

| Tầng | Module (đường dẫn tương đối) | Trạng thái AEDD | LOC (`cfee62a`) | Trách nhiệm chính |
|---|---|---|---:|---|
| **API** | `app/main.py`, `app/api/router.py`, `app/api/routes/{health,documents,comparisons,structured}.py` | Nâng cấp (`M2`, `M9`) | 176 | Middleware giới hạn 31 MiB, CSP, `safe_filename` (`3/3` routes), tuần tự hóa `b3-v2`, quét file tạm khi khởi động (`F-17`). |
| **Core** | `app/core/{config,jobs,worker}.py` | Nâng cấp (`SEC-A/B`, `M9`, `Linux R1–R7`) | 801 *(1.618 ở `3c9c10a`)* | Hằng số ngân sách tập trung, tiến trình worker cách ly, Job Object / `RLIMIT_DATA` + `RLIMIT_AS` + watchdog `25 ms`, dọn thư mục tạm an toàn. |
| **Extractors** | `app/extractors/{pdf_extractor,layout_cleaner}.py` | Nâng cấp (`H1-H2`, `SEC-A/B`, `M4`, `M9`) | 1.257 | Preflight PDF 3 tầng, `page.close()`, lexer toán tử nhanh `_FAST_OP_TOKEN_RE`, `page_line_words` Segment Tree $O((W+L)\log(W+L))$, soft-mask header/footer, chặn dấu tổ hợp `A-N7`. |
| **Parsers** | `app/parsers/{contract_parser,sentence_splitter}.py` | Nâng cấp (`M4`) + **Mới** | 1.105 | HFSM cấu trúc hợp đồng (`P1-NOSPACE`, 4 luật tiêu đề, `paragraph_boundaries`, `table_grids`) và bộ tách câu tiếng Việt bất biến ngắt dòng. |
| **Engines** | `app/engines/alignment_budget.py`, `assignment.py`, `clause_aligner.py`, `compact_alignment.py`, `similarity.py` | Nâng cấp (`M2`, `M3`, `M6`) | 2.159 | Quản lý ngân sách, Hungarian $L_2^2$ không cắt chéo, căn chỉnh 2 tầng + F-02 1 pha, vector hóa cây con 1 lượt, cắt tỉa `E1–E5`, Fenwick LIS $O(K\log K)$. |
| **Engines (Mới)** | `app/engines/{change_guard,diff_router,relationship_recovery,table_diff}.py` | **Mới (`H3a8`, `M5`, `M7`, `M8`)** | 4.169 | Lưới an toàn bảo thủ (`517` LOC), router thích nghi 5 lớp + `PARAGRAPH_MOVE` (`423` LOC), phục hồi quan hệ Stage 3 (`1.817` LOC), so sánh bảng biểu có cấu trúc (`1.412` LOC). |
| **Engines (Diff & Sem)** | `app/engines/{text_diff,text_mapping,entity_extractor,entity_delta,legal_tokens,review_priority}.py` | Nâng cấp (`H1-H2`, `H3a8`, `M2`, `M3`, `M9`) | 1.406 | Diff cục bộ `F-16` Patience + Myers + `F-09` NFC, trích xuất số tuyến tính `F-14`/`F-01`, ghép thực thể đối xứng `F-20`, bảng quyết định ưu tiên + sàn `S8`. |
| **Schemas & Services** | `app/schemas/*.py`, `app/services/*.py` | Nâng cấp (`M2`, `M4`, `SEC-A/B`, `M9`) | 1.456 | Lược đồ `b3-v2` + kiểm tra 8 bất biến `SDM-1`, tầng dịch vụ ánh xạ lỗi miền sang HTTP. |
| **Frontend** | `frontend/src/{App,api,types,evidence,report,semanticStage,entityFormat}.ts(x)` + `components/*.tsx` | Nâng cấp (`H3a8`, `M2`, `M8`, `M9`) | 2.136 *(gồm test)* | Một nguồn chân lý `evidence.ts`, hiển thị bảng `table_diffs`, làm nổi định dạng equal-$\kappa$, cây điều khoản theo `parent_id` (`F-13`), 40+ nhãn cảnh báo tiếng Việt, xuất HTML CSP `<= 4 MiB` không có sink XSS. |
| **Experiments** | `experiments/*.py` + `experiments/aedd/{cases,harness}.py` | Nâng cấp + **Mới (`P0.3`)** | — | Kiểm chứng tương thích ngược Phase A (`14/14`), đánh giá kỹ thuật RQ1/RQ2, bộ đo tổng hợp đóng băng `aedd-dev-v2` (27 ca). |
