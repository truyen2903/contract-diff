import sys
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.core.jobs import compare_structured_texts
CASES = [
 ("neg_plain_verb", "Bên B chịu mọi chi phí bảo hành.", "Bên B không chịu mọi chi phí bảo hành."),
 ("neg_bao_gom", "Giá hợp đồng đã bao gồm thuế giá trị gia tăng.", "Giá hợp đồng chưa bao gồm thuế giá trị gia tăng."),
 ("neg_bao_gom2", "Giá hợp đồng bao gồm chi phí vận chuyển.", "Giá hợp đồng không bao gồm chi phí vận chuyển."),
 ("neg_duoc_phep", "Bên B được phép giao hàng từng phần.", "Bên B không được phép giao hàng từng phần."),
 ("phai_to_khong", "Bên A phải thanh toán phần còn lại cho Bên B.", "Bên A không thanh toán phần còn lại cho Bên B."),
 ("party_swap", "Bên A phải thanh toán tiền phạt cho Bên B.", "Bên B phải thanh toán tiền phạt cho Bên A."),
 ("quyen_nghia_vu", "Bên A có quyền kiểm tra hàng hóa trước khi nhận.", "Bên A có nghĩa vụ kiểm tra hàng hóa trước khi nhận."),
 ("co_the_khong_the", "Bên B có thể gia hạn thời gian giao hàng.", "Bên B không thể gia hạn thời gian giao hàng."),
 ("bat_buoc", "Việc mua bảo hiểm là bắt buộc đối với Bên B.", "Việc mua bảo hiểm là tùy chọn đối với Bên B."),
 ("toi_thieu_toi_da", "Mức bồi thường tối thiểu là 100.000.000 đồng.", "Mức bồi thường tối đa là 100.000.000 đồng."),
 ("khong_qua_khong_duoi", "Tổng mức phạt không quá 8% giá hợp đồng.", "Tổng mức phạt không dưới 8% giá hợp đồng."),
 ("truoc_sau", "Bên A thanh toán trước khi Bên B giao hàng.", "Bên A thanh toán sau khi Bên B giao hàng."),
 ("tru_truong_hop", "Hợp đồng không được chuyển nhượng.", "Hợp đồng không được chuyển nhượng trừ trường hợp có sự đồng ý của Bên A."),
 ("ban_chung_thay", "Hai bên giải quyết tranh chấp bằng trọng tài.", "Hai bên giải quyết tranh chấp bằng tòa án."),
 ("money_currency", "Giá trị hợp đồng là 1.000.000 đồng.", "Giá trị hợp đồng là 1.000.000 USD."),
 ("money_trieu", "Bên B nộp bảo lãnh trị giá 100 triệu đồng.", "Bên B nộp bảo lãnh trị giá 1.000 triệu đồng."),
 ("money_ty", "Giá hợp đồng là 1,5 tỷ đồng.", "Giá hợp đồng là 15 tỷ đồng."),
 ("money_words_only", "Giá hợp đồng là 500.000.000 đồng (năm trăm triệu đồng).", "Giá hợp đồng là 500.000.000 đồng (năm tỷ đồng)."),
 ("money_sep_swap", "Giá hợp đồng là 5.000.000 đồng.", "Giá hợp đồng là 5,000,000 đồng."),
 ("money_sep_swap2", "Giá hợp đồng là 5.000.000 đồng.", "Giá hợp đồng là 5.000 đồng."),
 ("money_noentity_sign", "Khoản chiết khấu là 2.000.000 đồng.", "Khoản chiết khấu là -2.000.000 đồng."),
 ("money_vnd_pre", "Phí dịch vụ là VND 50.000.000.", "Phí dịch vụ là VND 5.000.000."),
 ("pct_words", "Thuế suất là 10%.", "Thuế suất là mười phần trăm."),
 ("pct_digit_swap", "Tỷ lệ tạm ứng là 30%.", "Tỷ lệ tạm ứng là 3%."),
 ("pct_5_50", "Tỷ lệ giữ lại là 5%.", "Tỷ lệ giữ lại là 50%."),
 ("pct_remove_pct", "Tỷ lệ giữ lại là 5% giá trị hợp đồng.", "Tỷ lệ giữ lại là 5 giá trị hợp đồng."),
 ("pct_permille", "Lãi chậm trả là 0,05% mỗi ngày.", "Lãi chậm trả là 0,05‰ mỗi ngày."),
 ("pct_per_day_to_month", "Lãi chậm trả là 0,05% mỗi ngày.", "Lãi chậm trả là 0,05% mỗi tháng."),
 ("date_year", "Hoàn thành trước ngày 30/09/2026.", "Hoàn thành trước ngày 30/09/2025."),
 ("date_ddmm_swap", "Hoàn thành trước ngày 03/04/2026.", "Hoàn thành trước ngày 04/03/2026."),
 ("date_format", "Hoàn thành trước ngày 30/09/2026.", "Hoàn thành trước ngày 30 tháng 09 năm 2026."),
 ("dur_working", "Thanh toán trong vòng 30 ngày.", "Thanh toán trong vòng 30 ngày làm việc."),
 ("dur_unit", "Thanh toán trong vòng 30 ngày.", "Thanh toán trong vòng 30 tháng."),
 ("dur_words", "Bảo hành trong thời hạn hai mươi bốn tháng.", "Bảo hành trong thời hạn mười hai tháng."),
 ("dur_hours", "Khắc phục sự cố trong 24 giờ.", "Khắc phục sự cố trong 24 ngày."),
 ("count_bans", "Hợp đồng được lập thành 02 bản.", "Hợp đồng được lập thành 20 bản."),
 ("ref_khoan", "Thực hiện theo khoản 3 Điều 7 của hợp đồng.", "Thực hiện theo khoản 4 Điều 7 của hợp đồng."),
 ("ref_dieu", "Thực hiện theo Điều 7 của hợp đồng.", "Thực hiện theo Điều 8 của hợp đồng."),
 ("ref_phuluc", "Thực hiện theo Phụ lục 1 của hợp đồng.", "Thực hiện theo Phụ lục 2 của hợp đồng."),
 ("ref_diem", "Thực hiện theo điểm a khoản 2 Điều 7.", "Thực hiện theo điểm b khoản 2 Điều 7."),
 ("ref_muc", "Thực hiện theo Mục 4.2 của quy chế.", "Thực hiện theo Mục 4.3 của quy chế."),
 ("ref_bang", "Giá được xác định theo Bảng 1.", "Giá được xác định theo Bảng 2."),
 ("ref_chuong", "Thực hiện theo quy định tại Chương II.", "Thực hiện theo quy định tại Chương III."),
 ("ref_dieu_wrapped", "Thực hiện theo quy định tại Điều 7 của hợp đồng.", "Thực hiện theo quy định tại Điều 17 của hợp đồng."),
 ("noop_whitespace", "Bên A thanh toán   cho Bên B.", "Bên A thanh toán cho Bên B."),
 ("noop_case", "Bên A thanh toán cho Bên B.", "bên a thanh toán cho bên b."),
 ("tone_marks", "Bên A thanh toán cho Bên B.", "Bên A thanh toan cho Bên B."),
]
def run(old_body, new_body):
    pre = "Điều 1. Chung\n1. Các bên thống nhất như sau.\n2. "
    post = "\n3. Hợp đồng có hiệu lực từ ngày ký.\nĐiều 2. Khác\n1. Nội dung khác của hợp đồng."
    r = compare_structured_texts(pre + old_body + post, pre + new_body + post)
    rows = [a for a in r["alignments"] if a["category"] != "UNCHANGED" or a["review_priority"]!="LOW" or a["warnings"]]
    return rows
only = sys.argv[1:]
for name, o, n in CASES:
    if only and name not in only: continue
    rows = run(o, n)
    if not rows: print(f"{name:22s} -> NO CHANGE REPORTED"); continue
    for a in rows:
        sig = [(d['signal_type'][:8], d['is_value_changed']) for d in a['entity_deltas']]
        print(f"{name:22s} -> {a['category']:9s} {a['review_priority']:8s} {a['change_types']} {a['review_reasons']} {sig}")
