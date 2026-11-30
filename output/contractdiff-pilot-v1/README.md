# ContractDiff pilot — duyệt thay đổi văn bản

**Đã chốt nhãn và chạy pilot hệ thống hiện tại.** Bản tác giả đã chốt nằm trong
`reviewed/`, với 17 vùng người xác nhận và 110 vùng nguồn AI. Kết quả và giới hạn
đo được xem tại [báo cáo đánh giá](evaluation/run-20261130-02/report.md).
Chỉnh sửa tiếp trên trang duyệt không tự thay bản nhãn đã chốt.

Mở `review.html` bằng Chrome/Edge hoặc tải lại đúng trang đang mở trong cùng
trình duyệt. Trang hoạt động offline, không gọi LLM hoặc API bên ngoài.

## Tiêu chí hiện tại: có thay đổi văn bản không?

Ô chính **Có thay đổi văn bản không?** dùng để rà soát việc phát hiện thay đổi:

| Trường hợp | Cờ văn bản | Loại gợi ý |
|---|---|---|
| Nhà thầu → Bên nhận thầu | Có | MODIFIED |
| Chủ đầu tư → Bên giao thầu | Có | MODIFIED |
| Chỉ khác viết hoa/khoảng trắng | Có | FORMAT_ONLY |
| Thêm hoặc xóa chữ, số, điều khoản, hàng bảng | Có | Nhãn tương ứng |
| Di chuyển hoặc đánh số lại | Có | MOVED / RENUMBERED |
| Hai bản giữ nguyên nội dung và vị trí | Không | UNCHANGED |

Không dùng sự tương đương ngữ nghĩa để đổi cờ văn bản thành Không. N01-C011,
N01-C018 và N01-C019 đều có thay đổi văn bản, dù vẫn có thể cùng nghĩa.
Nhãn được rà lại: **126 mục Có, 1 mục Không**. Mục Không là T03, ca đối chứng
giữ nguyên. Đây là các mục/vùng duyệt, không phải 126 sự kiện ngữ nghĩa độc lập.

Phần **Ngữ nghĩa tham khảo — không dùng để chấm** được thu gọn riêng.
Giữ các cờ và nhận xét ngữ nghĩa cũ ở đó; có thể chọn Chưa đánh giá mà vẫn
chốt được nhãn văn bản. Hệ thống hiện tại không được chấm bằng cờ tham khảo này.

## Cách duyệt và giữ tiến độ

1. Bấm **Lưu tiến độ JSON** trước khi tải lại, để có một bản sao ngoài trình duyệt.
2. Nhập tên/mã người duyệt. Nên bắt đầu với T01 nếu muốn xem bảng trước.
3. Với từng mục, kiểm tra hai đoạn, trang nguồn, loại thay đổi và cờ văn bản.
4. **Chấp nhận gợi ý / Xác nhận nhãn AI đang xem** giữ đúng các giá trị đang hiển thị.
5. Sửa loại/cờ/mô tả hoặc thêm nhiều sự kiện trong một vùng, ghi lý do, rồi
   bấm **Lưu nhãn đã sửa**. Trích dẫn có thể lấy trong toàn văn cùng cặp.
6. **Đánh dấu chưa chắc** giữ mục ở trạng thái nháp; không ép chốt khi chưa rõ.
7. **Loại cặp khỏi đánh giá** cần lý do; loại một mục sẽ loại cả cặp khỏi chấm.
   Đầu vào vẫn giữ nguyên để không âm thầm bỏ lỗi.
8. Sau mỗi buổi lưu JSON; dùng **Nhập tiến độ** để khôi phục.
9. Xong tất cả các mục, bấm **Xuất bản duyệt hoàn tất**.

### Chuyển từ các bản duyệt cũ

Dataset, SHA-256 đầu vào, đường dẫn, khóa bộ nhớ và 127 ID được giữ nguyên.
Khi tải lại hoặc nhập JSON cũ, trang chuyển sang `text-change-v1`:

- Tính cờ `text_changed` theo khác biệt chữ hoặc nhãn thay đổi vị trí/cấu trúc;
  **không sao chép cờ đổi nghĩa cũ sang cờ văn bản**.
- Chuyển cờ và mô tả ngữ nghĩa cũ vào `semantic_review`; không xóa thông tin cũ.
- Giữ ghi chú, nguồn duyệt, quyết định đã chốt, mục loại và bản nháp.
- Bản ghi trước chuyển nằm trong `text_review.previous_record`; có thêm bản sao
  trình duyệt tại khóa `:before-text-change-v1`.
- Những chỉnh sửa đã thực hiện theo schema mới không bị ghi đè khi tải lại.
- Gói `ai-review.json` chỉ bổ sung các ID còn trống. Không thay tiến độ người dùng.

Nếu mở một bản sao ở đường dẫn/trình duyệt khác, nhập JSON tiến độ đã lưu.
Thông tin trong bộ nhớ trình duyệt không tự đồng bộ giữa các bản sao.
Các bản meaning-v2 và quy tắc tương đương trước đây chỉ còn phục vụ lịch sử;
trang hiện tại không tự chạy lại việc sửa cờ ngữ nghĩa.

## Phạm vi pilot

| ID | Nội dung | Mục duyệt |
|---|---|---:|
| N01 | Mẫu thi công xây dựng 2011 → 2016 | 60 |
| N02 | Mẫu tư vấn xây dựng 2016 → 2023 | 18 |
| N03 | Mẫu điện mặt trời nối lưới 2017 → 2020 | 37 |
| T01 | Sửa 7 ô, thêm/xóa/di chuyển mỗi loại 1 hàng | 10 |
| T02 | Cùng dữ liệu bảng, TSV → Markdown | 1 |
| T03 | Hai bản giữ nguyên | 1 |

N01–N03 là sửa đổi tự nhiên của các mẫu công bố, không phải lịch sử thương
lượng một hợp đồng đã ký. T01–T03 dựa trên khung bảng ở trang vật lý 58 của
S02; toàn bộ tên công việc và số liệu là giả định. STT giữ nguyên khi di chuyển
hàng. T02 kiểm tra biểu diễn văn bản, không phải thay layout PDF thực tế.

N02-C014 đã tách thành 28 sự kiện, N02-C018 thành 143 sự kiện; 15 đoạn giữ nguyên
được ghi riêng trong `n02-decomposition.json`. Mỗi sự kiện là một tiêu đề, khoản,
điểm hoặc một quan hệ viết lại không thể chia độc lập; không phải mỗi ký tự sửa
là một sự kiện. Tổng pilot vẫn có 127 vùng duyệt, hiện chứa 296 sự kiện nhãn
(295 Có, 1 Không); 126/127 vùng có thay đổi. Các vùng khác vẫn giữ mức chi tiết
nhãn trước đó, chưa phải gold sự kiện nguyên tử đồng nhất cho toàn bộ pilot.
Bản chốt tác giả có thêm một sự kiện ở N03-C001: tổng 297 bản ghi, 296 nhóm
trích dẫn phân biệt. Hai sự kiện N03-C001 dùng cùng trích dẫn với nhãn khác nhau;
báo cáo ghi rõ điểm này, không sửa ngầm bản đã chốt.
Ba cặp bảng cùng họ xây dựng; cả pilot chỉ có
hai cụm bảo thủ A-PPA và B-CONSTRUCTION, không phải sáu họ độc lập.

### Duyệt bản tách N02

- Tải lại đúng `review.html`: nhãn cũ có nguồn AI được cập nhật, giữ bản trước
  trong `annotation_history`. Nhãn/bản nháp người dùng không tự bị thay thế.
- Nếu đã sửa hai vùng bằng tay, mở vùng và bấm **Dùng bản tách sự kiện** nếu muốn
  áp dụng bản mới. Ghi chú và quyết định trước đó được giữ trong lịch sử; nhãn
  mới ghi nguồn AI cho đến khi bạn xác nhận. Bản nháp vẫn chưa chốt.
- Mở từng dòng `N02-C014-E...` / `N02-C018-E...` để xem trích dẫn và trang PDF;
  vùng diff lớn ban đầu được thu gọn. Các sự kiện được lưu trong JSON chung.
- `coverage` ghi khoảng ký tự thuộc hai vùng; `old_location`/`new_location` ghi
  chính xác trích dẫn. Đoạn ngoài hai vùng chỉ làm ngữ cảnh, không tính lại vào
  phần bao phủ của hai vùng. Thay trích dẫn bằng tay sẽ bỏ vị trí cũ của phía đó,
  đánh dấu `human_excerpt_changed`, không giữ một chứng nhận vị trí đã lỗi thời.
- 15 đoạn giữ nguyên và các quan hệ tách ở cấp điều chỉ là đối chiếu bổ sung,
  không cộng thêm vào 171 sự kiện. Đổi trang PDF đơn thuần không được coi là MOVED.
- Các cờ ngữ nghĩa mới để Chưa đánh giá; nhận xét ngữ nghĩa tổng hợp trước đó
  vẫn nằm trong lịch sử. Nhãn xóa chỉ kết luận trong phạm vi thân hợp đồng đã chọn.

## Dữ liệu và hash

- `dataset.json`, `manifest.json`: đầu vào đóng băng; không sửa trực tiếp.
- `pairs/<id>/old.txt`, `new.txt`: văn bản canonical.
- `pairs/<id>/evidence.json`: nguyên văn theo trang, các dòng header bị loại,
  phần trước Điều 1 nằm ngoài phạm vi và ánh xạ đoạn → dòng/trang nguồn.
- `sources/S01.pdf`…`S06.pdf`: bản sao nguồn giữ nguyên byte; tên gốc có trong dataset.
- `ai-review.json`, `ai-review-summary.json`: nhãn văn bản và tham khảo ngữ nghĩa riêng.
- `n02-decomposition.json`: sự kiện, vị trí nguồn, đoạn giữ nguyên và quy ước bao phủ
  của hai vùng; `tools/n02_decomposition.py` lưu các quyết định gán nhãn tái lập được.
- `audit/`: các bản nhãn cũ để đối chiếu; `QA.json`: kiểm tra công cụ, không phải
  kết quả ContractDiff. Không có quyết định người dùng thật được lấy từ trình duyệt.

Trích xuất bằng PyMuPDF `get_text(sort=True)`, chuẩn hóa Unicode NFC/khoảng trắng,
nối dòng theo đoạn và ghi lại header Công báo bị loại. Diff độc lập dùng
`difflib.SequenceMatcher(autojunk=False)`, không gọi parser/aligner/semantic
detector của ContractDiff. Chưa bảo toàn khác biệt in đậm từ PDF trong text.
Nếu sửa transcript, cần tạo phiên bản/hash mới và duyệt lại phần bị ảnh hưởng.

## Chốt nhãn sau khi xuất JSON

Chạy từ thư mục pilot bằng Python 3.12 trở lên, không cần thư viện ngoài:

```powershell
python -X utf8 tools/finalize.py --decisions "C:/duong-dan/pilot-v1-review-complete.json" --check-only
python -X utf8 tools/finalize.py --decisions "C:/duong-dan/pilot-v1-review-complete.json"
```

Lệnh xác minh hash, ID, nguồn duyệt, trạng thái hoàn tất, trích dẫn và cờ văn bản.
Ngữ nghĩa không bắt buộc và không được dùng để quyết định đã duyệt xong hay chưa.
Lệnh thứ hai không ghi đè bản chốt cũ và tạo:

- `reviewed/reviewed_labels.json`: đầy đủ nhãn và nguồn AI/người dùng.
- `reviewed/review_decisions.json`: quyết định và lịch sử được xuất từ trang.
- `reviewed/evaluation_inputs.json`: chỉ các trường chấm thay đổi văn bản,
  `scoring_target: text_change`, `semantic_fields_scored: false`.
- `reviewed/semantic_reference.json`: nhận xét ngữ nghĩa riêng, `scored: false`.

**Đã chạy đánh giá pilot** tại `evaluation/run-20261130-02/`. Chưa có gold cây
RQ1 hoặc đầy đủ cạnh căn chỉnh RQ2;
không truyền thẳng gói sự kiện này vào CLI RQ1/RQ2 rồi gọi đó là F1 tương ứng.
Nguồn AI/người dùng được giữ riêng; nhãn AI hoặc nhãn một người xác nhận không
tự động trở thành gold gán nhãn độc lập. Dataset là `pilot_review`, không phải
holdout khoa học. Thông tin nguồn và quyền tái phân phối cần xác minh trước
khi chia sẻ; gói này chưa được đưa lên GitHub.

## Kiểm tra công cụ

```powershell
python -X utf8 tools/test_pilot.py
python -X utf8 tools/test_text_schema.py
python -X utf8 tools/test_n02_decomposition.py
python -X utf8 tools/verify_pilot.py
node tools/test_text_review.cjs
node tools/test_annotation_revision.cjs
```

Kiểm tra trình duyệt dùng `tools/browser_check.cjs` với Playwright trong hồ sơ
tạm riêng; `tools/browser_n02_check.cjs` kiểm tra riêng bản tách và bảo toàn tiến độ.
Các quyết định QA không phải xác nhận của tác giả và không được
ghi vào nhãn người dùng. Để dựng lại trong thư mục mới, sao chép `tools/`,
cài PyMuPDF ở môi trường dựng và chạy `build_pilot.py --source-root <thư-mục-PDF>`.
