"""Write the local report from captured results; no predictor is rerun."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RUN=ROOT/'evaluation/run-20261130-02'


def write_report():
    read=lambda name:json.loads((RUN/name).read_text(encoding='utf-8'))
    summary=read('evaluation-summary.json')
    execution=read('execution-results.json')
    jobs={(x['mode'],x['pair_id']):x for x in execution}
    pairs=['N01','N02','N03','T01','T02','T03']
    table=['| Cặp | Structured text | Giây | Flat text | Giây |','|---|---|---:|---|---:|']
    for pid in pairs:
        a,b=jobs['structured_text',pid],jobs['flat_text',pid]
        name=lambda job:'Có kết quả' if job['status']=='SUCCESS' else 'Từ chối: vượt ngân sách'
        table.append(f"| {pid} | {name(a)} | {a['elapsed_seconds']:.3f} | {name(b)} | {b['elapsed_seconds']:.3f} |")
    struct=summary['modes']['structured_text']['region_diagnostic']
    flat=summary['modes']['flat_text']['region_diagnostic']
    report=f'''# Đánh giá hệ thống hiện tại trên ContractDiff pilot

Đã chốt bản nhãn tác giả gửi và chạy hệ thống với nguyên cấu hình hiện tại.
Structured text trả kết quả **4/6 cặp**; N01 và N02 bị từ chối do ngân sách.
Flat text trả kết quả **6/6 cặp**. Ba thử nghiệm PDF nguồn đầy đủ đều bị từ chối.
Đây là kết quả pilot phát hiện văn bản; chưa thể dùng làm F1 cây/cạnh hoặc
F1 sự kiện nguyên tử của hệ thống.

## Bản nhãn đã chốt

- 6 cặp, 127 vùng: 17 vùng người duyệt xác nhận, 110 vùng mang nguồn AI.
- JSON tác giả: SHA-256 `{summary['decisions_sha256']}`.
- Dataset giữ nguyên: `{summary['dataset_sha256']}`.
- C014 có 28 sự kiện, C018 có 143 sự kiện. Tổng bản tác giả gửi có 297 bản ghi
  sự kiện, tương ứng 296 nhóm trích dẫn cũ–mới phân biệt.
- N03-C001 có hai sự kiện dùng đúng cùng trích dẫn, một MODIFIED và một FORMAT_ONLY.
  Bản chốt được giữ nguyên; đây là điểm chất lượng nhãn cần sửa ở phiên bản sau.
  Không coi hai bản ghi này là hai thay đổi độc lập trong diễn giải kết quả.
- Mọi cờ/nghiên cứu về đổi nghĩa đều nằm riêng, không dùng để chấm lần chạy này.

[Nhãn chốt](../../reviewed/reviewed_labels.json),
[JSON nguyên bản tác giả](../../reviewed/author-submission.json),
[khóa nhãn](../../reviewed/labels-lock.json),
[kiểm tra chất lượng nhãn](label-quality-audit.json).

## Chạy như thế nào

Đưa **toàn bộ văn bản canonical của mỗi cặp** vào các dịch vụ hiện tại:
`compare_structured_text` và `compare_text`. Không cắt từng vùng nhãn để chạy,
không cấp căn chỉnh chuẩn hoặc nhãn cho predictor. Mỗi cuộc gọi structured dùng
worker và bước kiểm tra schema của ứng dụng, timeout 30 giây, ngân sách mặc định.
Không sửa engine, không tăng giới hạn, không thêm LLM.
Gọi trực tiếp lớp service; không đo giao diện hoặc lớp truyền tải HTTP.

Ba cặp PDF đầy đủ đi qua `compare_structured_document`. PDF chứa thêm các phần
ngoài phạm vi canonical đã gán nhãn, nên thử nghiệm này chỉ đo khả năng xử lý,
không tính độ đúng so với nhãn thân hợp đồng.

Thời gian dưới đây là một lượt gọi, gồm khởi động worker và xử lý; không phải
median/p95 hoặc benchmark hiệu năng có nhiều lần lặp.

## Kết quả chạy văn bản

{chr(10).join(table)}

Lỗi thực tế:

- **N01:** HTTP 422, `ALIGNMENT_BUDGET_EXCEEDED` tại STAGE2_ORPHAN_CLAUSE,
  `score_work 5000042 > 5000000`.
- **N02:** HTTP 422, `ALIGNMENT_BUDGET_EXCEEDED` tại B3 tokenization,
  `b3_token_ops 20112 > 20000`.
- Đây là các đầu vào bị từ chối bởi giới hạn hiện tại; không gán cho chúng kết
  luận Không thay đổi và không bỏ khỏi thống kê khả năng cung cấp kết quả.

## Phát hiện vị trí thay đổi

Phép đo này chỉ hỏi một vùng nhãn có giao với ít nhất một ký tự không trắng
được hệ thống đánh dấu hay không. Dấu word-diff được chiếu về đúng nguồn;
MOVED/RENUMBERED có thể dùng vị trí node. Một khối tô rất rộng cũng có thể
chạm nhiều vùng, nên **đây không phải độ chính xác hoặc F1**.

| Chỉ số chẩn đoán | Structured text | Flat text |
|---|---:|---:|
| Vùng Có thay đổi trong toàn pilot | 126 | 126 |
| Vùng Có thay đổi thuộc cặp trả được kết quả | {struct['positive_items_with_successful_output']} | {flat['positive_items_with_successful_output']} |
| Vùng Có thay đổi được dấu nguồn chạm tới | {struct['positive_items_touched']} | {flat['positive_items_touched']} |
| Vùng không có đầu ra vì cặp bị từ chối | {struct['unserved_positive_items']} | {flat['unserved_positive_items']} |
| Ca giữ nguyên T03 bị đánh dấu thay đổi | {struct['negative_items_touched']}/1 | {flat['negative_items_touched']}/1 |

Structured có dấu thay đổi ở 37 vùng N03, 10 vùng T01 và 1 vùng T02. Hai cặp
N01/N02 có tổng 78 vùng dương nhưng không có đầu ra. Flat text chạm đủ 126 vùng
dương, song điều đó **không chứng minh ghép đúng từng thay đổi hoặc ít báo dư**.
Chỉ có một ca âm T03, không đủ ước lượng tỷ lệ báo sai tổng quát.

Nguồn nhãn được tách: structured có đầu ra cho 3/16 vùng dương do người xác nhận
và 45/110 vùng dương AI; 13 vùng dương người xác nhận nằm ở N01 bị từ chối.
Ca âm T03 do người xác nhận được giữ nguyên đúng.

## Định vị hai đầu và các vùng lớn

Kiểm tra phụ: cùng một bản ghi dự đoán có dấu nguồn giao cả đoạn cũ và đoạn mới
hay không. Đây chỉ là bằng chứng hai đầu, không chứng nhận quan hệ căn chỉnh,
độ bao phủ toàn câu hoặc loại sửa đổi đúng. Không so sánh tỷ lệ tổng giữa hai
chế độ khi structured không xử lý được N01/N02.

- N03 structured: 32/36 vùng có hai phía cùng chạm một bản ghi dự đoán.
  Các vùng chưa có bằng chứng này: C003, C005, C012, C022. C002 chỉ có một phía
  nên không thuộc mẫu số hai phía. Cần rà đầu ra ở các vùng này trước khi kết
  luận đã ghép đúng; chỉ số không tự phân biệt lỗi engine với độ rộng vùng nhãn.
- C014 flat text: 7/19 sự kiện có hai phía cùng chạm một khối diff; các sự kiện
  một phía không đưa vào mẫu số này. Structured không có đầu ra cho N02.
- C018 flat text: 13/136 sự kiện có hai phía cùng chạm một khối diff. Nhiều nội
  dung chuyển vị trí được biểu diễn bằng các khối xóa/thêm riêng, nên phát hiện
  được chữ khác vẫn chưa tạo ra quan hệ nguồn–đích như bộ nhãn.

[Chi tiết từng sự kiện](event-diagnostics.json),
[chi tiết từng vùng](region-diagnostics.json).

## Bảng T01–T03

- T01 structured trả **một PARAGRAPH MODIFIED**, không có node TABLE hay
  quan hệ ô/hàng riêng. Nó tạo 4 khối word-diff.
- Hai phía của cả **7 ô thay đổi** đều nằm trong vùng được tô. Tuy nhiên chỉ
  2/7 cặp giá trị nằm cùng một khối diff (tỷ lệ và ngày); năm ô còn lại bị trải
  sang các khối khác do việc sắp lại hàng. Ngay cả cùng khối cũng chưa chứng
  minh ghép đúng ô vì khối có thể chứa nhiều giá trị.
- Chưa có đầu ra riêng cho TABLE_CELL, TABLE_ROW_ADDED/DELETED/MOVED. Không
  diễn giải việc tô chữ trong bảng thành nhận diện đúng các phép sửa bảng.
- B3 trả tín hiệu DATE_DURATION_CHANGE và PERCENTAGE_CHANGE trên T01, không
  trả MONEY_CHANGE. Đây là quan sát đầu ra, chưa phải phép chấm ngữ nghĩa.
- T02 TSV → Markdown: cả hai chế độ đều báo có thay đổi văn bản; structured
  trả TEXT_EDIT. Không chấm ngữ nghĩa hoặc khả năng giữ nguyên dữ liệu ô.
- T03: cả hai chế độ đều không báo thay đổi, đúng ca đối chứng này.

[Chi tiết bảng](table-diagnostics.json).

## PDF nguồn đầy đủ

| Cặp | Kết quả | Giây | Điểm dừng |
|---|---|---:|---|
'''
    for item in summary['pdf_smoke']:
        report+=f"| {item['pair_id']} | HTTP {item['status_code']} | {item['elapsed_seconds']:.3f} | {item['detail']['detail']} |\n"
    report+='''
Ba ca đều dừng vì `score_work`, không phải đạt chất lượng bằng 0; hệ thống
chưa cung cấp được đầu ra để chấm trên các PDF này với cấu hình mặc định.

## Hướng xử lý sau lượt baseline

1. Ưu tiên khả năng xử lý hợp đồng dài: giảm số ứng viên/công việc đối sánh,
   kiểm tra phạm vi token hóa B3 và thiết kế ngân sách theo kích thước đầu vào.
   Đo trên tập phát triển riêng; không tối ưu riêng N01 hoặc N02 rồi gọi lại
   chính bộ test này là đánh giá độc lập.
2. Bổ sung biểu diễn ô/hàng và căn chỉnh hàng trước khi chấm sửa bảng.
3. Chuẩn hóa độ chi tiết sự kiện, xử lý hai trích dẫn trùng N03-C001 trong bản
   nhãn mới; bổ sung nhiều ca không đổi, nhiễu định dạng và thay đổi nhỏ.
4. Chỉ tính F1 cây/cạnh khi đã có gold tương ứng. Các kết quả trên không suy
   rộng thành hiệu quả pháp lý hoặc độ đúng ngữ nghĩa hợp đồng.

## Kiểm tra và tái lập

- 42 kiểm thử hiện có của structured service, aligner và text diff: đạt.
- 6 kiểm thử adapter/chấm chẩn đoán: đạt. Kiểm tra vị trí không trắng,
  ánh xạ không liên tục, trích dẫn mơ hồ, tọa độ bảng và tránh ghép hai dự đoán
  khác nhau thành một bằng chứng hai đầu.
- Nhãn và source code được khóa bằng SHA-256. Snapshot `app/` đúng bản hiện tại,
  kể cả thay đổi chưa commit; repo không được reset hoặc sửa engine.
- Không chạy kiểm thử giao diện trong lượt đánh giá này.

Từ thư mục repository:

```powershell
.venv/Scripts/python.exe -X utf8 output/contractdiff-pilot-v1/tools/run_current_system.py --output output/contractdiff-pilot-v1/evaluation/new-run
.venv/Scripts/python.exe -X utf8 output/contractdiff-pilot-v1/tools/score_pilot_run.py --run output/contractdiff-pilot-v1/evaluation/new-run
```

Lệnh chấm mặc định đọc run-20261130-02 nếu không truyền `--run`.
Runner không ghi đè thư mục kết quả đã có. Run-01 là lần dừng ở
bước kiểm tra newline tuần tự hóa, trước khi gọi engine; chỉ run-02 được báo ở đây.

[Manifest cấu hình và phiên bản](run-manifest.json),
[quy ước đánh giá đã ghi trước khi chạy](evaluation-policy.json),
[toàn bộ trạng thái thực thi](execution-results.json),
[tóm tắt máy đọc](evaluation-summary.json),
[mã nguồn hệ thống tại lúc chạy](source_snapshot/).
'''
    (RUN/'report.md').write_text(report,encoding='utf-8',newline='\n')
    return RUN/'report.md'


if __name__=='__main__':
    print(write_report())
