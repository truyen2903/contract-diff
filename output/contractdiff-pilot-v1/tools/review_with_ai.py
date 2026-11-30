"""Record Codex's delegated textual review; never impersonate the human reviewer.

The input transcripts and IDs stay frozen. These are reviewed region labels,
not independent node/edge gold and not ContractDiff predictions.
"""
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re

from pilot_lib import TEXT_SCHEMA, load_verified, normalize_text_event, validate_review, write_json
from n02_decomposition import apply_decomposition, review_summary

ROOT = Path(__file__).resolve().parents[1]

# Read against both canonical inputs and independent lexical deltas. Synonymous
# party naming is deliberately not classified as FORMAT_ONLY.
N01 = {
3: (True, ["MODIFIED"], "Khoản 1.13 viết lại định nghĩa chỉ dẫn kỹ thuật, bổ sung quy chuẩn, vật liệu, thiết bị và công tác thi công/giám sát/nghiệm thu. Các khoản 1.11, 1.12, 1.14 chỉ khác hoa/thường và khoảng trắng."),
7: (False, ["FORMAT_ONLY"], "Chỉ khác cách đặt dấu thanh hòa/hoà và viết hoa xã/Xã; không đổi chủ thể hay nội dung định nghĩa."),
8: (True, ["MODIFIED", "RENUMBERED", "CROSS_REF_CHANGE"], "Viết lại hồ sơ hợp đồng và danh mục tài liệu; thêm điều kiện chung, đổi thứ tự mục và khoản 2.2 thành 2.3; thay cơ chế thứ tự ưu tiên bằng dẫn chiếu khoản 2."),
9: (True, ["MODIFIED"], "Ngôn ngữ thứ ba từ tiếng Anh thành ngôn ngữ khác do các bên thỏa thuận; không phải thay định dạng."),
10: (True, ["MODIFIED", "ADDED", "CROSS_REF_CHANGE"], "Sửa bảo đảm/bảo lãnh và dẫn chiếu 48/2010 thành 37/2015, thay quy định liên danh bằng dẫn chiếu Điều 18; thêm danh mục công việc 5.1–5.14. Vùng có nhiều sự kiện nội dung."),
14: (True, ["MODIFIED", "DATE_DURATION_CHANGE"], "Thời hạn thỏa thuận nghiệm thu từ ô trống theo tiếng đồng hồ thành 01 ngày; phần còn lại chủ yếu đổi tên gọi các bên."),
15: (True, ["MODIFIED", "CROSS_REF_CHANGE"], "Bổ sung điều kiện nghiệm thu theo Điều 31 NĐ 46/2015, sửa quy trình thông báo/nghiệm thu và giới hạn thời gian khắc phục công việc tồn đọng."),
16: (True, ["MODIFIED", "DATE_DURATION_CHANGE"], "Bổ sung điều kiện phản đối chi phí sửa chữa và xử lý không sử dụng được công trình; hạn kiểm tra từ chỗ trống thành 30 ngày."),
22: (True, ["MODIFIED", "PERCENTAGE_CHANGE"], "Viết lại tạm ứng/thu hồi: bỏ một số điều kiện và ấn định thu hồi xong khi thanh toán đạt 80%; các điểm b/c/d cũng thay đổi."),
24: (True, ["MODIFIED", "CROSS_REF_CHANGE"], "Dẫn chiếu Điều 9 thành Điều 8 và đổi tên điều được dẫn chiếu; đây là thay dẫn chiếu theo chữ, chưa kết luận dẫn chiếu mới đúng hay sai."),
26: (False, ["FORMAT_ONLY"], "Chỉ đổi số dấu chấm/dấu ba chấm và khoảng trắng ở ô trống ghi ngoại tệ; không có giá trị tiền mới."),
29: (True, ["MODIFIED", "CROSS_REF_CHANGE", "PERCENTAGE_CHANGE"], "Thay phần chi tiết điều chỉnh giá 9.1–9.4 (có ngưỡng 20%/21%) bằng dẫn chiếu Điều 7 và TT 07/2016 thay TT 08/2010; đồng thời rút gọn phần mở đầu quyền/nghĩa vụ."),
34: (True, ["MODIFIED"], "Phần lớn là đổi tên gọi các bên; có câu đổi từ Nhà thầu sang Bên giao thầu trong vùng quyền/trách nhiệm tư vấn nên không được gộp toàn vùng thành định dạng hoặc diễn đạt tương đương."),
36: (True, ["MODIFIED"], "Câu về việc không miễn trách nhiệm sau chấp thuận của tư vấn đổi Nhà thầu thành Bên giao thầu. Đây là đổi chủ thể theo văn bản, ngoài các đổi tên gọi/viết tắt khác."),
45: (True, ["MODIFIED", "MODALITY_SIGNAL_CHANGE"], "Ở ngoại lệ điểm (d), quyền chấm dứt ngay đổi từ Nhà thầu sang Bên giao thầu; có thay đổi chủ thể được trao quyền, không chỉ đổi cách gọi."),
47: (True, ["MODIFIED", "DATE_DURATION_CHANGE"], "Hai thời hạn đang để trống được điền 21 ngày; các thay đổi tên gọi và xảy/xẩy không phải phần thay đổi giá trị chính."),
53: (True, ["MODIFIED", "CROSS_REF_CHANGE"], "Đổi Điều 43 thành Điều 44, NĐ 48/2010 thành 37/2015; thêm dẫn chiếu Điều 45 cho giải quyết tranh chấp."),
54: (False, ["MERGED", "MODIFIED"], "Bỏ ký hiệu điểm a) và nối câu sau tiêu đề 23.1; đổi Chủ đầu tư/Nhà thầu sang cách gọi tương ứng và thay dấu chấm ô trống. Chưa thấy đổi nghĩa nội dung câu."),
56: (False, ["RENUMBERED", "MODIFIED"], "Điểm b) thành c); nội dung thời hạn vẫn để trống và chỉ đổi Nhà thầu thành Bên nhận thầu. Đây là đổi ký hiệu cấu trúc, không phải điền thời hạn mới."),
60: (True, ["MODIFIED", "ADDED", "CROSS_REF_CHANGE"], "Thêm nghĩa vụ trả lời kiến nghị/đề xuất/yêu cầu của bên kia và dẫn mẫu tại Phụ lục 5; phần số bản/trang vẫn là ô trống."),
}
REWORD_N01 = {
11: "Đổi tên gọi chủ đầu tư/nhà thầu thành bên giao/nhận thầu trong yêu cầu chất lượng; yêu cầu thực chất giữ nguyên.",
12: "Đổi chủ đầu tư thành bên giao thầu và dấu ngắt câu trong thông báo nghiệm thu; không thấy đổi điều kiện.",
13: "Đổi tên các đại diện theo cặp giao/nhận thầu và khoảng trắng trước tên điền trống; không thay người cụ thể.",
17: "Đổi tên gọi nhà thầu, dấu câu và các ô trống ngày khởi công; chưa điền hoặc thay giá trị thời hạn.",
18: "Báo cáo tiến độ: Nhà thầu thành Bên nhận thầu; cùng bên thực hiện và cùng trách nhiệm báo cáo, không đổi nghĩa.",
19: "Đổi cách gọi hai bên trong điều chỉnh tiến độ; các điều kiện/nguyên nhân và ô trống thời hạn giữ nguyên.",
20: "Chỉ đổi cách gọi hai bên trong việc đẩy nhanh/điều chỉnh tiến độ; không thấy yêu cầu mới.",
21: "Đổi cách gọi nhà thầu, dấu câu và dấu chấm ô trống giá hợp đồng; chưa có số tiền thay đổi.",
23: "Đổi cách gọi chủ đầu tư, ký hiệu ô trống và dấu câu trong các lần thanh toán; tỷ lệ vẫn chưa điền.",
25: "Đổi tên gọi hai bên và khoảng trắng ô trống trong thời hạn thanh toán; không có số ngày mới.",
27: "Đổi tên gọi hai bên trong hồ sơ thanh toán; danh mục chứng từ giữ nguyên.",
28: "Đổi tên gọi giao/nhận thầu và hoa/thường nhà tư vấn; các loại chứng từ và phụ lục 4/1 giữ nguyên.",
30: "Chỉ thay cách gọi chủ đầu tư/nhà thầu bằng vai trò giao/nhận thầu trong nghĩa vụ chung.",
31: "Đổi cách gọi các bên, sửa từ lặp Nhà nhà thầu; quyền và điều kiện ở các câu hiển thị giữ nguyên.",
32: "Đổi tên gọi hai bên, vị trí dấu thanh khoẻ/khỏe và khoảng trắng ô trống ngày; không thấy đổi nghĩa.",
33: "Đổi tên gọi các bên và dấu kết thúc câu trong nghĩa vụ khắc phục sai sót; nội dung giữ nguyên.",
35: "Đổi tên gọi nhà thầu thành bên nhận thầu và dấu chấm ô trống; các trách nhiệm và thời hạn chưa điền giữ nguyên.",
37: "Đổi cách gọi hai bên trong điều khoản nhà thầu phụ; không thay nhà thầu phụ cụ thể hoặc điều kiện.",
38: "Rút gọn hợp đồng thi công xây dựng thành hợp đồng và đổi nhà thầu thành bên nhận thầu; cùng ngữ cảnh hợp đồng này.",
39: "Rút gọn tên hợp đồng, đổi cách gọi nhà thầu và dấu câu trong an toàn lao động; yêu cầu giữ nguyên.",
40: "Rút gọn tên hợp đồng và đổi cách gọi nhà thầu trong bảo vệ môi trường; không thấy nghĩa vụ mới.",
42: "Đổi cách gọi nhà thầu/chủ đầu tư và ngắt dòng trong điện, nước, an ninh công trường; nội dung giữ nguyên.",
43: "Đổi tên gọi hai bên, ngắt dòng và dấu chấm ô trống trong tạm ngừng; điều kiện và giá trị giữ nguyên.",
44: "Đổi cách gọi giao/nhận thầu, dấu câu và ô trống; không thấy đổi các điều kiện chấm dứt/nhận việc trong vùng này.",
46: "Đổi tên gọi hai bên và khoảng trắng trước dấu hai chấm; nội dung di dời/chuyển giao giữ nguyên.",
48: "Đổi cách gọi hai bên và sửa từ lặp Nhà nhà thầu trong trách nhiệm bất khả kháng; giữ nguyên nghĩa vụ.",
49: "Đổi tên gọi hai bên và ngắt dòng trong hệ quả bất khả kháng; nội dung giữ nguyên.",
50: "Sửa từ lặp khoản khoản thành khoản, đổi cách gọi các bên và khoảng trắng. Dẫn chiếu vẫn là khoản 20.1/20.5, thời hạn chưa điền.",
51: "Đổi tên gọi giao/nhận thầu và tùy/tuỳ; các khoản chi khi chấm dứt giữ nguyên.",
52: "Đổi tên gọi hai bên và dấu chấm/khoảng trắng ô trống thưởng/phạt; không có tỷ lệ tiền hoặc số ngày mới.",
55: "Chỉ đổi cách gọi chủ đầu tư/nhà thầu trong tài liệu quyết toán; nội dung giữ nguyên.",
57: "Đổi cách gọi hai bên, ngoặc và ô trống thời hạn thanh lý; chưa điền thời hạn hoặc sửa căn cứ.",
58: "Đổi cách gọi hai bên và cách biểu diễn ô trống ngày hiệu lực; không có ngày cụ thể mới.",
59: "Tiêu đề đại diện Nhà thầu thành đại diện Bên nhận thầu; cùng vai trò đại diện.",
}
N02 = {
1: (False, ["MODIFIED"], "Rút gọn tiêu đề Điều 1 và gọi rõ Nhà thầu tư vấn thay Nhà thầu; đổi độ dài dấu chấm ô trống, chưa thấy đổi chủ thể thực tế."),
2: (True, ["MODIFIED", "CROSS_REF_CHANGE"], "Dẫn chiếu định nghĩa hợp đồng từ Điều 2 thành Điều... để trống; phần còn lại đổi sang tên nhà thầu tư vấn và viết tắt HSMT/HSYC/HSDT/HSĐX."),
3: (True, ["MODIFIED", "ADDED", "RENUMBERED"], "Định nghĩa ngày làm việc đổi ngày nghỉ thành ngày chủ nhật; bỏ định nghĩa bất khả kháng tại vị trí này và thêm Điều 2 Loại hợp đồng, đẩy Hồ sơ hợp đồng thành Điều 3."),
4: (False, ["MODIFIED"], "Viết tắt Hồ sơ mời thầu/yêu cầu thành HSMT/HSYC; Bên giao thầu thành Chủ đầu tư trong cùng tài liệu."),
5: (False, ["MODIFIED"], "Viết tắt hồ sơ dự thầu/đề xuất thành HSDT/HSĐX; làm rõ Nhà thầu tư vấn thay Bên nhận thầu."),
6: (False, ["MODIFIED", "RENUMBERED"], "Điều 3/4 thành 4/5; chịu mọi hậu quả được diễn đạt thành chịu trách nhiệm. Vẫn cùng bên đổi địa chỉ mà không thông báo phải chịu trách nhiệm; người nhận thông báo vẫn là bên kia. Không có điều kiện hoặc giá trị mới trong vùng này."),
7: (True, ["MODIFIED", "MOVED", "RENUMBERED", "CROSS_REF_CHANGE"], "Điều luật/ngôn ngữ được đưa về ĐKCT; bảo đảm/bảo lãnh chuyển từ Điều 14 cũ lên Điều 6 mới và được sửa. Công việc khảo sát 5→7, dẫn Điều 13 NĐ46/2015→Điều27 NĐ15/2021."),
8: (True, ["MODIFIED", "RENUMBERED", "CROSS_REF_CHANGE"], "Sửa sản phẩm khảo sát và dẫn Điều15 NĐ46/2015→Điều29 NĐ15/2021; bỏ dòng các phụ lục; nội dung nghiên cứu khả thi 6→8 và bổ sung dẫn Luật62/2020."),
9: (False, ["MODIFIED"], "Làm rõ tên Nhà thầu tư vấn và đổi dấu chấm phẩy thành dấu chấm sau thiết kế cơ sở; sản phẩm không đổi."),
10: (True, ["MODIFIED", "RENUMBERED", "CROSS_REF_CHANGE", "MOVED", "SPLIT"], "Sửa các Điều thiết kế/giám sát/nghiệm thu, các dẫn chiếu NĐ46/2015 thành 06/2021 và Luật62/2020; thay chế độ báo cáo. Thời gian cũ Điều11 được chuyển sang Điều27 mới, phần nghiệm thu tách sang Điều12/26; không coi toàn bộ phần vắng ở đây là xóa."),
11: (True, ["MODIFIED", "CROSS_REF_CHANGE"], "Giá tiền và cách điều chỉnh giá được dẫn sang ĐKCT/Điều... thay ô tiền và Điều13 cũ; có sửa lỗi nôi dụng thành nội dung."),
12: (False, ["MODIFIED"], "Bên giao thầu thành Chủ đầu tư trong thành phần chi phí; không có số tiền thay đổi."),
13: (False, ["MODIFIED"], "Bên giao thầu thành Chủ đầu tư trong thành phần chi phí; nội dung giữ nguyên."),
14: (True, ["MODIFIED", "MOVED", "RENUMBERED", "SPLIT"], "Vùng ghép lớn: giá/tạm ứng/thanh toán của Điều12 cũ tách sang Điều13 và28; thời gian Điều11→27, quyết toán26→25 và nhiều phần được sắp lại. Điều14 mới còn viết lại cơ chế điều chỉnh. Đây là nhãn tổng hợp của vùng, không phải một sự kiện nguyên tử."),
15: (False, ["MODIFIED"], "Đổi tên Nhà thầu thành Nhà thầu tư vấn và thêm dấu chấm cuối trích dẫn; hồ sơ nghiệm thu giữ nguyên."),
16: (False, ["MODIFIED"], "Chỉ làm rõ Nhà thầu tư vấn trong bảng xác định giá trị công việc phát sinh; không đổi đơn giá/khối lượng."),
17: (False, ["MODIFIED", "CROSS_REF_CHANGE"], "Bổ sung tên mô tả Bảng tính đơn giá đã điều chỉnh cho phụ lục đang để trống; chưa thay số phụ lục hoặc giá trị tiền."),
18: (True, ["MODIFIED", "MOVED", "RENUMBERED", "SPLIT"], "Vùng ghép lớn, có nhiều nội dung chuyển sang vùng mới trước đó; phần cuối thêm ngoại lệ tạm ứng cho hợp đồng nhỏ, khiếu nại25→29, thưởng/phạt24→30, điều khoản chung27→31 và chuyển nhiều giá trị sang ĐKCT. Không suy luận toàn bộ đoạn dài là xóa."),
}
N03 = {
1: (True, ["MODIFIED", "ADDED", "DATE_DURATION_CHANGE", "CROSS_REF_CHANGE", "RENUMBERED"], "Sửa nhiều định nghĩa: điểm giao nhận/sản lượng, lãi suất có phương án dùng thời điểm gần nhất; hạn thanh toán 15 ngày thành dẫn Điều4; bổ sung điều kiện vận hành thương mại và định nghĩa hệ thống/vị trí đo đếm, bất khả kháng. Phụ lục B→C và đánh lại số một số mục."),
2: (True, ["DELETED", "RENUMBERED"], "Bỏ điểm b về trách nhiệm mua toàn bộ sản lượng tại vị trí này, điểm c cũ lùi thành b. Có thay nội dung hiện diện trong khoản, chưa kết luận nghĩa vụ tương tự có còn ở nơi khác."),
3: (True, ["MODIFIED", "CROSS_REF_CHANGE", "DATE_DURATION_CHANGE"], "Căn cứ giá mua điện đổi Quyết định11/Điều12 sang Quyết định13/Điều5; bỏ mốc 30/6/2019 và áp dụng20 năm ở đoạn này, thêm cách tính tiền Phụ lụcE và tỷ giá tại ngày xuất hóa đơn hoặc ngày gần nhất."),
4: (True, ["MODIFIED", "ADDED", "MODALITY_SIGNAL_CHANGE"], "Nêu công suất lớn nhất theo MW và thêm cấm đấu nối hệ thống phát điện ngoài dự án qua hệ thống đo đếm hiện hữu."),
5: (True, ["MODIFIED", "DELETED", "DATE_DURATION_CHANGE"], "Rút các yêu cầu biểu đồ phát điện, kế hoạch trước30/11 và lịch bảo dưỡng thành nghĩa vụ lập/thực hiện kế hoạch theo quy định điều độ; không chỉ đổi cách trình bày."),
6: (False, ["FORMAT_ONLY"], "Chỉ đổi dấu phẩy/chấm phẩy/dấu kết câu trong danh sách yêu cầu kỹ thuật; không thay từ chỉ hoạt động hoặc yêu cầu."),
7: (True, ["MODIFIED", "DELETED"], "Bỏ từ bảo dưỡng khỏi trường hợp không phù hợp quy định; phạm vi câu từ vận hành, bảo dưỡng thành vận hành."),
8: (True, ["MODIFIED"], "Viết lại trường hợp sự cố lưới/thiết bị đấu nối thành sự cố hệ thống điện kết nối tại điểm đấu nối; có thay phạm vi mô tả."),
9: (False, ["FORMAT_ONLY"], "Chỉ khác ngắt dòng điện/điện; chữ và nội dung giữ nguyên."),
10: (True, ["MODIFIED", "ADDED", "DATE_DURATION_CHANGE", "CROSS_REF_CHANGE"], "Bỏ dải hệ số công suất cụ thể ở đoạn này; thêm hồ sơ thử nghiệm trước02 tháng; rút06→01 tháng và12→03 tháng ở các mốc thông báo. Dẫn điểm a→b và rút tên Điều3."),
11: (True, ["MODIFIED", "CROSS_REF_CHANGE"], "Đổi vị trí trạm biến áp thành điểm giao nhận điện, Phụ lụcA→C; cập nhật phạm vi quy định vận hành hệ thống điện quốc gia và tiêu chuẩn kỹ thuật."),
12: (True, ["MODIFIED", "ADDED", "MOVED", "CROSS_REF_CHANGE"], "Mở rộng hệ thống đo đếm: đầu tư/vận hành/kiểm định, quyền yêu cầu kiểm tra và xử lý sai số, hỏng hóc, truy thu/hoàn trả. Một phần kiểm định chuyển từ khoản cũ sau đó; không coi toàn bộ là nội dung mới."),
13: (True, ["MODIFIED", "MOVED", "DATE_DURATION_CHANGE"], "Chốt công tơ vào24h ngày cuối tháng, sửa cách lấy/xác nhận chỉ số; phần kiểm định và vận hành được sắp lại sang nội dung trước đó. Vùng liên quan N03-C012, không phải xóa toàn bộ kiểm định."),
14: (True, ["MODIFIED", "ADDED", "DATE_DURATION_CHANGE"], "Thêm quy trình gửi hồ sơ trước mùng5, kiểm tra05 ngày, phát hành hóa đơn03 ngày, thanh toán25 ngày làm việc; sửa công thức tiền chậm trả và bỏ câu giá phân phối điện ở đoạn này."),
15: (True, ["MODIFIED", "CROSS_REF_CHANGE"], "Dẫn khoản8→5, đo đếm tại điểm giao nhận thay nhà máy; tham số ước tính từ sinh khối sang cường độ bức xạ và điều chỉnh phạm vi số liệu khi vận hành chưa đủ sáu kỳ."),
16: (True, ["MODIFIED", "CROSS_REF_CHANGE"], "Bỏ dẫn khoản1,2 và làm rõ tính lãi cho khoản chưa thanh toán/đã thanh toán, đổi lãi ghép thành lãi cộng theo từng kỳ. Có sửa cách tính theo chữ."),
17: (True, ["MODIFIED", "MOVED"], "Định nghĩa bất khả kháng được chuyển lên Điều1; câu danh sách sự kiện đổi thành gồm nhưng không giới hạn và thêm cơ quan/tổ chức công bố. Không phải chỉ di chuyển."),
18: (True, ["DELETED", "RENUMBERED"], "Điểm c thành b và bỏ điều kiện cho dù chiến tranh có được tuyên bố hay không."),
19: (False, ["FORMAT_ONLY"], "Chỉ đổi hoa/thường; không đổi nội dung trách nhiệm bất khả kháng."),
20: (False, ["FORMAT_ONLY"], "Chỉ đổi hoa/thường; từ và số giữ nguyên."),
21: (True, ["MODIFIED", "ADDED", "MODALITY_SIGNAL_CHANGE"], "Bổ sung ngoại lệ: bất khả kháng không miễn trách nhiệm thanh toán các khoản đã đến hạn trước thời điểm sự kiện."),
22: (True, ["MODIFIED", "ADDED"], "Thêm yêu cầu các bên họp, tìm giải pháp và thương lượng thiện chí khi có bất khả kháng."),
23: (True, ["MODIFIED", "ADDED", "CROSS_REF_CHANGE"], "Thêm khả năng gia hạn/ký hợp đồng mới; tên và nội dung đổi đình chỉ sang chấm dứt, dẫn điểm a→b."),
24: (True, ["MODIFIED", "ADDED"], "Thêm ngoại lệ được cơ quan có thẩm quyền cho phép giãn tiến độ đầu tư vào hành vi vi phạm của bên bán."),
25: (False, ["MODIFIED"], "Tiêu đề Đối với Bên mua điện được viết rõ thành Hành vi vi phạm hợp đồng của Bên mua điện; chỉ làm rõ chức năng tiêu đề."),
26: (True, ["CROSS_REF_CHANGE", "MODIFIED"], "Đổi dẫn chiếu Điều10 thành Điều11; ngắt dòng và dấu kết câu là phần phụ."),
27: (False, ["FORMAT_ONLY"], "Chỉ đổi hoa/thường; câu và điều kiện giữ nguyên."),
28: (True, ["MODIFIED", "CROSS_REF_CHANGE"], "Đổi đình chỉ sang chấm dứt/hết hiệu lực; điều kiện bồi thường từ sản lượng năm trước thành dẫn khoản4; sửa dẫn khoản5 về bất khả kháng."),
29: (True, ["DELETED"], "Bỏ cơ chế đề nghị Cục Điện lực và Năng lượng tái tạo hỗ trợ giải quyết vướng mắc khi thương lượng chưa thống nhất."),
30: (False, ["FORMAT_ONLY"], "Chỉ đổi hoa/thường; điều kiện và thủ tục giữ nguyên."),
31: (True, ["MODIFIED", "DELETED"], "Bỏ các điều kiện ủy thác/chuyển nhượng chi tiết và thay bằng dẫn pháp luật hiện hành, nêu rõ bên đã ký hợp đồng mua bán điện."),
32: (True, ["DELETED", "DATE_DURATION_CHANGE", "MODALITY_SIGNAL_CHANGE"], "Bỏ cả khoản lựa chọn tham gia thị trường điện, quyền chấm dứt và nghĩa vụ báo trước120 ngày tại vị trí này."),
33: (True, ["MODIFIED", "CROSS_REF_CHANGE", "MODALITY_SIGNAL_CHANGE"], "Sửa cơ chế thay đổi/bổ sung thành các bên không tự ý thay đổi, trừ khoản3 Điều6; bỏ dẫn Thông tư.../2017 và cách diễn đạt thỏa thuận bằng văn bản cũ."),
34: (False, ["FORMAT_ONLY"], "Đổi độ dài gạch trống, vị trí xuống dòng, hoa/thường và dấu câu trong địa chỉ/thông báo; không có địa chỉ hay đối tượng nhận mới."),
35: (True, ["MODIFIED"], "Đối tượng ngoại lệ bảo mật từ Cục Điện lực và Năng lượng tái tạo thành cơ quan nhà nước có thẩm quyền; thay phạm vi chủ thể theo chữ."),
36: (False, ["FORMAT_ONLY"], "Chỉ đổi hoa/thường; nội dung hợp đồng hoàn chỉnh giữ nguyên."),
37: (True, ["MODIFIED", "ADDED"], "Mở rộng thu gom/xử lý vật tư, thiết bị, chất thải trong xây dựng/vận hành/kết thúc dự án; số phụ lục4→6 và chủ thể gửi bản hợp đồng từ Bên bán thành các Bên. Tổng10 bản và04 bản mỗi bên giữ nguyên."),
}


def build():
    data, digest = load_verified(ROOT)
    records = {}
    timestamp = datetime.now(timezone.utc).isoformat()
    for pair in data["pairs"]:
        for change in pair["changes"]:
            cid = change["change_id"]
            n = int(cid.rsplit("C", 1)[1])
            event = dict(change["proposal"])
            if pair["pair_id"] == "N01":
                if n in N01:
                    meaning, labels, description = N01[n]
                elif n in REWORD_N01:
                    meaning, labels, description = False, ["MODIFIED"], REWORD_N01[n]
                else:
                    assert re.sub(r"\s+", "", change["old_text"]).casefold() == re.sub(r"\s+", "", change["new_text"]).casefold(), cid
                    meaning, labels, description = False, ["FORMAT_ONLY"], "Chỉ khác viết hoa/khoảng trắng/ngắt dòng; không thay từ, số hoặc điều kiện."
            elif pair["pair_id"] == "N02":
                meaning, labels, description = N02[n]
            elif pair["pair_id"] == "N03":
                meaning, labels, description = N03[n]
            else:
                meaning, labels, description = event["meaning_changed"], event["labels"], event["description"]
            event.update(meaning_changed=meaning, labels=labels, description=description)
            event = normalize_text_event(event)
            event["semantic_review"]["origin"] = "ai"
            event["description"] = description.split(";", 1)[0].strip().rstrip(".") + "."
            if pair["pair_id"] == "T02":
                event["description"] = "Đổi biểu diễn bảng từ TSV sang Markdown; có khác biệt văn bản, dữ liệu ô giữ nguyên."
            elif pair["pair_id"] == "T03":
                event["description"] = "Hai bản văn bản giống hệt; không có thay đổi."
            elif cid == "N01-C019":
                event["description"] = "Đổi Nhà thầu/Chủ đầu tư thành Bên nhận thầu/Bên giao thầu trong các câu về tiến độ, thông báo và gia hạn."
            compound = cid in ("N02-C014", "N02-C018")
            records[cid] = {"decision": "fix", "events": [event], "note": "Rà soát theo tiêu chí có thay đổi văn bản. " + event["description"],
                            "reviewed_at": timestamp, "review_origin": "ai", "reviewed_by": "Codex",
                            "review_scope": "compound_region" if compound else "textual_region",
                            "confidence": "medium" if compound else "high",
                            "needs_atomic_decomposition": compound,
                            "source_pages": {"old": change["old_pages"], "new": change["new_pages"]}}
    review = {"dataset_id": data["dataset_id"], "dataset_sha256": digest, "reviewer": "Codex (AI)",
              "annotation_schema": TEXT_SCHEMA, "scoring_target": "text_change", "semantic_fields_scored": False,
              "text_review_revision": TEXT_SCHEMA,
              "exported_at": timestamp, "label_status": "AI_REVIEWED_DELEGATED_BY_AUTHOR",
              "review_origin": "ai", "independent_annotation": False, "scientific_eligible": False,
              "contractdiff_executed": False, "decisions": records,
              "limitations": ["N02-C014 và N02-C018 là vùng ghép lớn; nhãn tổng hợp chưa thay thế gold sự kiện nguyên tử.",
              "Không xác nhận hiệu lực pháp luật hoặc ý định của người soạn; chỉ rà soát khác biệt chữ và nội dung thể hiện.",
              "Không ghi đè nhãn hoặc bản nháp người dùng. Chưa chạy ContractDiff hoặc đánh giá."]}
    review, annotation = apply_decomposition(review, data)
    validate_review(data, digest, review)
    write_json(ROOT / "ai-review.json", review)
    write_json(ROOT / "ai-review-summary.json", review_summary(review, digest))
    write_json(ROOT / "n02-decomposition.json", {"dataset_id": data["dataset_id"], "dataset_sha256": digest,
               "review_origin": "ai", "semantic_fields_scored": False, "contractdiff_executed": False, **annotation})
    print(f"AI reviewed {len(records)} regions; dataset unchanged: {digest}")


if __name__ == "__main__":
    build()
