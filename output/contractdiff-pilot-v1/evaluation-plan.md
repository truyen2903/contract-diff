# Đánh giá pilot trên bản hệ thống hiện tại

1. Chốt nguyên bản JSON tác giả đã gửi, giữ nguồn người/AI và hash đầu vào.
2. Chạy dịch vụ structured text trên toàn bộ sáu cặp canonical với cấu hình mặc định.
   Chạy chế độ flat text riêng để đối chiếu. Lưu nguyên kết quả/lỗi/thời gian.
3. Thử ba cặp PDF nguồn đầy đủ để đo khả năng xử lý, không chấm chung với nhãn
   chỉ phủ phần thân hợp đồng.
4. Đo phát hiện thay đổi ở cấp cặp/vùng và kiểm tra định vị hai đầu sự kiện.
   Kết quả cấp sự kiện là độ bao phủ chẩn đoán vì mức chi tiết nhãn không đồng nhất.
5. Tách kết quả tự nhiên/bảng kiểm soát và nguồn người/AI. Báo lỗi mặc định thay
   vì đổi ngân sách hoặc sửa engine sau khi thấy dữ liệu test.
6. Kiểm thử phép chiếu vị trí/chấm điểm, xuất báo cáo cùng manifest để tái lập.

Không tính F1 cây RQ1, F1 cạnh RQ2, F1 sự kiện nguyên tử hoặc độ đúng ngữ nghĩa
từ bộ nhãn này. Một ca T03 không đủ ước lượng tỷ lệ báo sai tổng quát.
