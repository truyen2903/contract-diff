# Brief cho Antigravity (AGy): màn hình kết quả, Bản gốc mới và giao diện OCR

Người điều phối: Claude. Worktree: `~/contract-diff-bangoc-ui`, nhánh `aedd/bangoc-ocr-ui`.
Chỉ commit cục bộ. KHÔNG push, KHÔNG merge. Chỉ sửa `frontend/` (và tài liệu trong `docs/` nếu cần).
Claude làm phần backend OCR song song ở worktree khác, theo đúng hợp đồng dữ liệu bên dưới.

Chạy thử: backend `~/contract-diff/.venv/bin/python -m uvicorn app.main:app --port 8020` từ thư mục gốc worktree;
frontend `CONTRACTDIFF_API_TARGET=http://127.0.0.1:8020 npm --prefix frontend run dev -- --port 5190 --strictPort`.
Dữ liệu mẫu: `tests/fixtures/contract_old.pdf` và `tests/fixtures/contract_new.pdf`
(Tạo lần so sánh mới → PDF kỹ thuật số → chọn hai file → Phân tích phiên bản).
Kiểm tra: `npm --prefix frontend run typecheck`, `npm --prefix frontend run lint`, `npm --prefix frontend test`.

## 1. Chỉ giữ hai tab
Trong `frontend/src/App.tsx`, tab chế độ hiển thị chỉ còn **Bản gốc** (`layout`) và **Song song** (`side-by-side`).
Bỏ Gộp, Toàn văn và Overlay khỏi `DIFF_MODE_OPTIONS`. Có thể giữ file component, nhưng không còn đường nào
để mở các chế độ đó. Mặc định: Bản gốc khi cả hai bên là PDF, Song song khi so sánh văn bản dán
(Bản gốc chỉ dùng cho PDF; với văn bản dán thì ẩn hoặc vô hiệu hoá tab Bản gốc và ghi rõ lý do).
Kiểm tra lại cây điều khoản, bộ lọc Cần xem và báo cáo xuất ra để không phụ thuộc vào `full-document`.
Sửa các test hiện có cho phù hợp; không xoá test chỉ vì nó khó sửa, phải chuyển nó sang kiểm tra hành vi tương ứng.

## 2. Thiết kế lại Bản gốc (`components/LayoutView.tsx`, `.css`, `layoutMarks.ts`)
Vấn đề hiện tại (ảnh chụp: `docs/screenshots/bangoc-before-*.png`):
(a) vùng tô và khung outline đè lên chữ; caret vị trí xoá rộng 16px che mất ký tự đầu dòng;
(b) mô tả thay đổi (`layout-detail`) chèn một dòng phía trên PDF, đẩy trang xuống và có thể rất dài;
(c) đổi Bản cũ/Bản mới thì remount và mất vị trí, không có cách nhảy sang vị trí tương ứng ở bản kia;
(d) không thấy rõ đang ở trang nào và thay đổi nào.

Yêu cầu:
- **Đánh dấu không che chữ**: chỉ dùng nền tint trong suốt thấp (multiply) cộng gạch chân 2px theo màu loại thay đổi.
  Thay đổi đang chọn dùng `outline` có `outline-offset` ra ngoài dòng chữ (không đè glyph), hoặc làm mờ nhẹ
  phần còn lại của trang. Vị trí đã xoá/được thêm (caret) là vạch dọc 2px, nhãn ▾/▴ đặt ở lề trái hoặc phía trên,
  không phủ lên ký tự. Thêm **thanh đánh dấu ở lề trang** (change bar giống Word) cho mỗi dòng có thay đổi,
  bấm được.
- **Không để mô tả chiếm chỗ PDF**: bỏ `layout-detail` phía trên PDF. Thêm **thẻ chi tiết thay đổi**:
  khi vùng Bản gốc rộng (≥ khoảng 1100px) thì là cột phải cố định khoảng 320px, cuộn độc lập;
  khi hẹp thì là bottom sheet nổi trong vùng cuộn, tối đa 40% chiều cao, có nút thu gọn.
  Thẻ gồm loại thay đổi, Điều/Khoản, văn bản cũ → mới (chỉ tô phần khác), lý do cần xem lại,
  và nội dung dài được kẹp còn khoảng 6 dòng kèm nút "Xem thêm". Kích thước PDF không thay đổi khi chọn thay đổi.
- **Điều hướng**: thanh công cụ gồm [Bản cũ | Bản mới], nút **"Đối chiếu bản cũ/mới"** (phím tắt `x`)
  để chuyển sang bản kia và cuộn đến đúng vị trí tương ứng của CÙNG thay đổi (nếu bên kia chỉ là vị trí
  bị xoá/được thêm thì cuộn đến caret đó và nháy sáng), nút ‹ › thay đổi trước/sau kèm "3/12" (phím `j`/`k`),
  "Trang 2/5" và thu phóng (mặc định vừa khung, kèm các mức %). Giữ tài liệu cả hai bên trong bộ nhớ
  để chuyển bên không phải đọc lại. Khi chọn một thay đổi (từ cây điều khoản, từ ‹ ›, hay bấm vào trang)
  thì cuộn đến đúng trang, đặt vùng thay đổi ở giữa và vẽ hiệu ứng nhấn mạnh ngắn.
- Mỗi trang có nhãn số trang nhỏ ở góc. Giữ khả năng truy cập: mark là `button` có `aria-label`,
  thẻ chi tiết dùng `role="region"` có tiêu đề, điều hướng được bằng bàn phím.

## 3. OCR trong Bản gốc và Song song (hợp đồng dữ liệu, backend do Claude làm)
Thêm vào `types.ts`:
```ts
export type OcrPageStatus = 'ok' | 'low_confidence' | 'failed' | 'timeout'
export interface OcrLine {
  id: string                 // ví dụ "p3-l12", duy nhất trong một tài liệu
  text: string               // văn bản đang dùng để so sánh (đã sửa nếu corrected = true)
  bbox: [number, number, number, number]  // [x0, top, x1, bottom], điểm PDF, gốc TRÊN-TRÁI của CropBox, chưa xoay
  confidence: number         // 0..1
  needs_review: boolean      // độ tin cậy thấp hoặc có số/ngày/tiền/phủ định đọc không chắc
  corrected: boolean
  ocr_text?: string          // văn bản OCR gốc khi corrected = true
}
export interface OcrPage {
  page_number: number
  status: OcrPageStatus
  engine: string
  mean_confidence: number | null
  width: number; height: number           // điểm PDF, như page_dimensions
  lines: OcrLine[]
  message?: string                        // lý do khi failed/timeout
}
// trong DocumentResult (old_document/new_document): ocr_pages?: OcrPage[]  (chỉ các trang đã OCR)
export type OcrCorrections = { old: Record<string, string>; new: Record<string, string> }  // line id -> text
```
API: `comparePdf(oldFile, newFile, signal?, corrections?: OcrCorrections)`; nếu có corrections thì thêm
form field `ocr_corrections` = JSON.stringify(corrections). Kết quả trả về là StructuredResult mới.
Cảnh báo mới trong `result.warnings`: `OCR_PAGES:old=1,2;new=3`, `OCR_FAILED_PAGES:old=..;new=..`,
`OCR_LOW_CONFIDENCE:old=..;new=..` (cùng định dạng với DIGITAL_IMAGE_PAGES); thêm nhãn tiếng Việt trong menu cảnh báo.

Hành vi:
- Trang scan không có text layer, nên `getTextContent()` trả về rỗng. Với các trang có trong `ocr_pages`,
  dựng `PageTextItem` từ các dòng OCR: `str = line.text`; `transform = [h,0,0,h, view[0]+x0, view[3]-bottom]`
  với `h = bottom-top`, `width = x1-x0`, `height = h`, trong đó `view` là `page.view` của pdf.js.
  Nhờ vậy `locateChanges` định vị được thay đổi trên trang scan mà không phải viết lại thuật toán.
- Nhãn trạng thái ở đầu mỗi trang OCR: "OCR · tin cậy 93%", "OCR · 4 dòng cần đối chiếu" (màu hổ phách),
  hoặc trang failed/timeout có lớp sọc và "Chưa xử lý được trang này (OCR lỗi/quá thời gian)", kèm message.
- Dòng `needs_review` có khung chấm màu hổ phách, khác hẳn kiểu đánh dấu thay đổi. Có công tắc
  "Hiện dòng cần đối chiếu" (mặc định bật).
- Thanh tóm tắt "Trang cần xử lý": danh sách trang failed/timeout và số dòng cần đối chiếu theo bên;
  bấm vào để nhảy đến trang đó.
- Thẻ chi tiết, khi thay đổi (hoặc dòng cần đối chiếu được bấm) nằm trên dòng OCR: hiện độ tin cậy,
  nút **"Mở vùng ảnh gốc"** (cắt vùng bbox kèm lề từ canvas đã render ở độ phân giải cao, phóng to, cho phép
  so trực tiếp với chữ nhận dạng), ô sửa chữ nhận dạng (textarea, giá trị ban đầu là `line.text`),
  "Lưu sửa" (đưa vào danh sách sửa đang chờ, đánh dấu dòng là đã sửa), và nút
  **"Cập nhật so sánh (n sửa)"** ở thanh công cụ. Nút này gọi `onRecompare(corrections)` lên App;
  App gọi lại `comparePdf` với cùng hai File và corrections tích luỹ (gồm cả các sửa trước đó),
  hiện tiến trình, thay kết quả và giữ tab cùng thay đổi đang chọn nếu còn.
  Dòng đã sửa hiển thị pill "Đã sửa tay".
- Song song: banner cảnh báo tóm tắt trang OCR / trang lỗi / dòng cần đối chiếu, có nút
  "Mở trong Bản gốc"; hàng điều khoản có nội dung nằm trên dòng OCR `needs_review` thì có pill "Cần đối chiếu OCR"
  (nếu xác định được qua văn bản dòng; làm theo khả năng, không bắt buộc chính xác tuyệt đối).
- Viết test vitest có mock cho dựng item từ OCR, trạng thái trang, sửa và cập nhật so sánh (gửi đúng form field),
  bảng trang cần xử lý, chuyển bên giữ thay đổi, và chỉ còn hai tab.

## 4. Kiểm chứng và bàn giao
- Chạy typecheck, lint và test; tất cả phải qua. Ghi lại lệnh và kết quả thật.
- Chụp ảnh sau khi sửa (Playwright với Chromium tại `~/.cache/ms-playwright/chromium-1248/chrome-linux64/chrome`;
  playwright JS có ở `~/.npm/_npx/9833c18b2d85bc59/node_modules`), độ rộng 1440 và 1024, lưu vào
  `docs/screenshots/bangoc-after-*.png`. Với OCR, tạo PDF scan bằng cách rasterize `tests/fixtures/contract_new.pdf`
  (`pdftoppm -r 200` rồi ghép ảnh vào PDF bằng Pillow) và dùng mock kết quả hoặc backend thật nếu đã có.
- Không gửi nội dung repo ra dịch vụ bên ngoài.
- Commit cục bộ với thông điệp rõ ràng. Cuối cùng in tóm tắt gồm: đã làm gì, file nào, lệnh kiểm tra
  kèm kết quả, và việc còn dở.
