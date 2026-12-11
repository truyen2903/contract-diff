#!/usr/bin/python3
# Repro R3 generator (run with /usr/bin/python3): clause numbered right after an in-clause table is swallowed into the previous clause.
import sys; sys.path.insert(0,'/tmp/claude-1000/s/042016737737/scratchpad/p2')
import gen
def blocks(tab, pct):
    B=[("dieu","a","Thanh toán","a"),("kh","Bên A thanh toán theo bảng sau đây.","k1")]
    if tab: B.append(("table","Bảng 1. Đợt thanh toán",[["Đợt","Tỷ lệ","Hạn"],["1","30%","15 ngày"],["2","70%","30 ngày"]],"t"))
    B+= [("kh",f"Bên B nộp bảo lãnh trị giá {pct} giá hợp đồng.","k2"),("kh","Bên A có quyền kiểm tra chất lượng.","k3"),("dieu","b","Bảo hành","b"),("kh","Bảo hành 24 tháng.","k4")]
    return B
import os
os.makedirs(gen.OUT/"r3",exist_ok=True)
for variant,(told,tnew,pold,pnew) in {"r3a-pct-edit-after-table":(True,True,"5%","50%"),"r3b-table-deleted":(True,False,"5%","5%")}.items():
    gen.write_pair(variant, blocks(told,pold), blocks(tnew,pnew), {"edits":[]})
