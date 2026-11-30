# Tối ưu điểm ghép và trạng thái B3 chưa hoàn tất

Triển khai phương án 1 và 4, kiểm chứng ngày 30/11/2026 trên dữ liệu phát triển
tổng hợp riêng. Không sửa hoặc chạy lại bộ pilot đã chốt trong đợt này.

## Tái sử dụng điểm thành phần

`MatchingLevel` lưu điểm lexical/title theo cặp nút trong phạm vi một cấp ghép
của một yêu cầu. Điểm vị trí vẫn được kết hợp theo từng giai đoạn; ngưỡng ghép,
trọng số và cách tính confidence giữ nguyên. Không có cache toàn cục.

Chỉ tính title khi lexical đạt `tau_lex_floor` hiện có. Cặp dưới ngưỡng này vốn
không được chọn vào assignment hoặc danh sách ứng viên tính confidence, nên bỏ
title không thay đổi quyết định ghép. Ngân sách `score_work` tính công việc thực
sự thực hiện; các giới hạn cặp, ma trận, thời gian và tài nguyên khác giữ nguyên.

## Kết quả văn bản khi B3 vượt giới hạn

Sau khi B2 và word diff hoàn tất, B3 xử lý trên bản ghi tạm. Chỉ công bố toàn bộ
kết quả B3 nếu giai đoạn này thành công. Nếu B3 phát sinh `AlignmentBudgetError`
hoặc `AlignmentResultTooLargeError`, bỏ toàn bộ kết quả B3 tạm và trả kết quả
văn bản đã hoàn tất kèm trạng thái rõ ràng:

```json
{
  "semantic_stage": {
    "status": "INCOMPLETE_BUDGET",
    "error": {
      "error_code": "ALIGNMENT_BUDGET_EXCEEDED",
      "detail": "Mô tả giới hạn đã chạm"
    }
  }
}
```

Mã lỗi cũng có thể là `RESULT_TOO_LARGE`. Mọi hàng có
`review_priority="UNASSESSED"`, `needs_review=true`, cảnh báo và lý do
`SEMANTIC_ANALYSIS_INCOMPLETE`. Các danh sách thực thể, delta và tín hiệu ngữ
nghĩa để trống, mang nghĩa **chưa đánh giá**, không mang nghĩa không có thay đổi.
Nội dung, phân loại thay đổi văn bản, bằng chứng word diff, điểm ghép và
confidence B2 được giữ lại.

Kết quả đầy đủ có `semantic_stage={"status":"COMPLETE","error":null}`.
Schema vẫn chấp nhận phản hồi cũ thiếu trường này và coi là `COMPLETE`.
Đây là metadata thực thi bổ sung; phiên bản quy tắc B3 không thay đổi.
Client dùng enum ưu tiên đóng cần hỗ trợ giá trị mới `UNASSESSED`.

Giao diện hiển thị “Chưa đánh giá”, bộ đếm ngữ nghĩa là “—”, cùng thông báo
phân tích tín hiệu chưa hoàn tất. Báo cáo HTML tải xuống giữ thông báo này.
Schema và client từ chối kết quả chưa hoàn tất có ưu tiên LOW hoặc còn tín hiệu
B3 tạm. Các lỗi B2, lỗi lập trình B3 ngoài hai loại trên, timeout của worker và
giới hạn kích thước phản hồi tổng vẫn đi qua luồng lỗi hiện có.

## Bằng chứng và giới hạn

Xem [báo cáo phát triển](../../output/optimization-dev/report.md), dữ liệu trước/
sau, kiểm tra tương đương và mã kiểm pilot trong cùng thư mục. Các ca này kiểm
chứng cơ chế và giới hạn tài nguyên; không dùng để tuyên bố độ chính xác trên
hợp đồng thực tế. `COMPLETE` chỉ xác nhận hoàn tất bộ quy tắc hiện có, không xác
nhận đã hiểu đầy đủ ngữ nghĩa hợp đồng.
