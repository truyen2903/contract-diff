import sys
sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/wtP2')
from app.core.jobs import compare_structured_texts
D="Mỗi bên cam kết thực hiện đúng và đầy đủ các nghĩa vụ của mình theo hợp đồng này."
def doc(arts):
    return "\n".join(arts)
def art(n,title,clauses): return f"Điều {n}. {title}\n"+"\n".join(f"{i+1}. {c}" for i,c in enumerate(clauses))
old=doc([art(1,"Giao hàng",[D,"Bên A giao hàng trong 10 ngày.","Bên A đóng gói hàng hóa."]),
         art(2,"Thanh toán",[D,"Bên B thanh toán trong 30 ngày.","Bên B chịu phí chuyển khoản."]),
         art(3,"Bảo hành",[D,"Bảo hành 12 tháng.","Bên A chịu chi phí bảo hành."])])
def art_of(nodes,n):
    return nodes[n["parent_id"]]["number_label"] if n and n.get("parent_id") else None
def show(label,new):
    r=compare_structured_texts(old,new); on={n["node_id"]:n for n in r["old_document"]["nodes"]}; nn={n["node_id"]:n for n in r["new_document"]["nodes"]}
    print(label)
    for a in r["alignments"]:
        if a["category"]=="UNCHANGED" and a["review_priority"]=="LOW": continue
        o=on.get(a["old_node_id"]); n=nn.get(a["new_node_id"])
        print("  ",a["category"],a["review_priority"],"old:",art_of(on,o),(o or {}).get("number_label"),"| new:",art_of(nn,n),(n or {}).get("number_label"), repr(((o or n) or {}).get("own_text","")[:40]))
# delete duplicate in article 3 (the third)
show("delete dup in Điều 3 (expect old Điều 3 clause 1 DELETED)", doc([art(1,"Giao hàng",[D,"Bên A giao hàng trong 10 ngày.","Bên A đóng gói hàng hóa."]),art(2,"Thanh toán",[D,"Bên B thanh toán trong 30 ngày.","Bên B chịu phí chuyển khoản."]),art(3,"Bảo hành",["Bảo hành 12 tháng.","Bên A chịu chi phí bảo hành."])]))
# delete dup in article 1
show("delete dup in Điều 1 (expect old Điều 1 clause 1 DELETED)", doc([art(1,"Giao hàng",["Bên A giao hàng trong 10 ngày.","Bên A đóng gói hàng hóa."]),art(2,"Thanh toán",[D,"Bên B thanh toán trong 30 ngày.","Bên B chịu phí chuyển khoản."]),art(3,"Bảo hành",[D,"Bảo hành 12 tháng.","Bên A chịu chi phí bảo hành."])]))
# edit the dup in article 2 only
show("edit dup in Điều 2 (expect only Điều 2 clause 1 MODIFIED)", doc([art(1,"Giao hàng",[D,"Bên A giao hàng trong 10 ngày.","Bên A đóng gói hàng hóa."]),art(2,"Thanh toán",[D.replace("Mỗi bên","Bên B"),"Bên B thanh toán trong 30 ngày.","Bên B chịu phí chuyển khoản."]),art(3,"Bảo hành",[D,"Bảo hành 12 tháng.","Bên A chịu chi phí bảo hành."])]))
