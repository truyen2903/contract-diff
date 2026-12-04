import sys
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.core.jobs import compare_structured_texts
def run(o, n, pre="Điều 1. Chung\n1. Các bên thống nhất như sau.\n2. ", post="\n3. Hợp đồng có hiệu lực từ ngày ký.\nĐiều 2. Khác\n1. Nội dung khác của hợp đồng."):
    r = compare_structured_texts(pre + o + post, pre + n + post)
    return [a for a in r["alignments"] if a["category"] != "UNCHANGED" or a["review_priority"]!="LOW" or a["warnings"]]
CASES = [
 ("usd_prefix","Phí là USD 5,000 mỗi năm.","Phí là USD 50,000 mỗi năm."),
 ("dollar","Phí là $5,000 mỗi năm.","Phí là $50,000 mỗi năm."),
 ("vnd_suffix_d","Phí là 5.000.000đ mỗi tháng.","Phí là 50.000.000đ mỗi tháng."),
 ("vnd_suffix_vnd","Phí là 5.000.000 VNĐ mỗi tháng.","Phí là 50.000.000 VNĐ mỗi tháng."),
 ("vnd_suffix_vnd2","Phí là 5.000.000 VND mỗi tháng.","Phí là 50.000.000 VND mỗi tháng."),
 ("money_trieu_only","Phí là 5 triệu mỗi tháng.","Phí là 50 triệu mỗi tháng."),
 ("money_words","Phí là năm triệu đồng mỗi tháng.","Phí là năm mươi triệu đồng mỗi tháng."),
 ("money_nghin","Phí là 500 nghìn đồng mỗi lần.","Phí là 5.000 nghìn đồng mỗi lần."),
 ("money_noccy","Giá trị hợp đồng là 5.000.000.000.","Giá trị hợp đồng là 50.000.000.000."),
 ("money_dong_prefix","Phí là đồng 5.000.000 mỗi tháng.","Phí là đồng 50.000.000 mỗi tháng."),
 ("money_ccy_after_nl","Giá trị hợp đồng là 5.000.000\nđồng.","Giá trị hợp đồng là 50.000.000\nđồng."),
 ("money_range","Phạt từ 5.000.000 đồng đến 10.000.000 đồng.","Phạt từ 5.000.000 đồng đến 100.000.000 đồng."),
 ("money_two","Phạt 5.000.000 đồng, tối đa 10.000.000 đồng.","Phạt 10.000.000 đồng, tối đa 5.000.000 đồng."),
 ("money_vat","Giá 100.000.000 đồng chưa gồm VAT 10%.","Giá 100.000.000 đồng đã gồm VAT 10%."),
 ("money_swap_values","Bên A trả 100.000.000 đồng, Bên B trả 50.000.000 đồng.","Bên A trả 50.000.000 đồng, Bên B trả 100.000.000 đồng."),
 ("pct_a_b","Bên A hưởng 60%, Bên B hưởng 40%.","Bên A hưởng 40%, Bên B hưởng 60%."),
 ("pct_moved_sentence","Tỷ lệ tạm ứng là 30%. Tỷ lệ giữ lại là 5%.","Tỷ lệ giữ lại là 5%. Tỷ lệ tạm ứng là 30%."),
 ("dur_unit_months_years","Bảo hành 24 tháng.","Bảo hành 24 năm."),
 ("dur_ambiguous_swap","Giao hàng trong 15 ngày, thanh toán trong 30 ngày.","Giao hàng trong 30 ngày, thanh toán trong 15 ngày."),
 ("date_only_year_wrapped","Hợp đồng có hiệu lực từ ngày 01/01/2026\nđến ngày 31/12/2026.","Hợp đồng có hiệu lực từ ngày 01/01/2026\nđến ngày 31/12/2027."),
 ("dieu_wrap_start","Thực hiện theo quy định tại\nĐiều 7. Bên B phải tuân thủ.","Thực hiện theo quy định tại\nĐiều 7. Bên B không phải tuân thủ."),
 ("chuong_wrap_start","Thực hiện theo quy định tại\nChương 2. Bên B phải tuân thủ.","Thực hiện theo quy định tại\nChương 2. Bên B không phải tuân thủ."),
 ("khoan_wrap_start","Thực hiện theo quy định của\nKhoản 2 Điều 7. Bên B phải tuân thủ 30% .","Thực hiện theo quy định của\nKhoản 2 Điều 7. Bên B phải tuân thủ 40% ."),
 ("num_wrap_clause","Phạt chậm tiến độ tối đa\n8. Mỗi ngày chậm bị phạt 0,1%.","Phạt chậm tiến độ tối đa\n18. Mỗi ngày chậm bị phạt 0,1%."),
 ("lowercase_clause_start","Bên A thanh toán đúng hạn.\n2. các bên thống nhất mức phạt 5%.","Bên A thanh toán đúng hạn.\n2. các bên thống nhất mức phạt 15%."),
]
only=sys.argv[1:]
for name,o,n in CASES:
    if only and name not in only: continue
    rows=run(o,n)
    if not rows: print(f"{name:24s} -> NO CHANGE REPORTED"); continue
    for a in rows:
        sig=[(d['signal_type'][:8],d['is_value_changed']) for d in a['entity_deltas']]
        print(f"{name:24s} -> {a['category']:9s} {a['review_priority']:8s} {a['change_types']} {a['review_reasons']} {sig}")
