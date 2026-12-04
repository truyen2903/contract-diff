import sys, json, os
from playwright.sync_api import sync_playwright
H = os.path.dirname(os.path.abspath(__file__)); SS = H + "/screenshots/"; B = "/tmp/claude-1000/s/042016737737/scratchpad/bad/"
GOOD = H + "/pairs/01-text-semantic/old.pdf"
CASES = [("corrupt", B+"corrupt.pdf", GOOD), ("empty0byte", B+"empty.pdf", GOOD), ("wrongmime_txt", B+"note.txt", GOOD), ("truncated", B+"trunc.pdf", B+"trunc.pdf"), ("toobig16MB", B+"big.pdf", GOOD), ("only_old", GOOD, None), ("none", None, None), ("same_file", GOOD, GOOD)]
res = {}
with sync_playwright() as p:
    b = p.chromium.launch(args=["--no-sandbox"])
    for sysn, port in (("cand", 5273), ("base", 5373)):
        for W in (1440, 390):
            for name, o, n in CASES:
                if W == 390 and name not in ("corrupt", "only_old", "none"): continue
                ctx = b.new_context(viewport={"width": W, "height": 844}); pg = ctx.new_page(); errs = []; api = []
                pg.on("console", lambda m: errs.append(m.text[:150]) if m.type == "error" else None)
                pg.on("pageerror", lambda e: errs.append("pageerror " + str(e)[:150]))
                pg.on("response", lambda r: api.append(r.status) if "/api/" in r.url else None)
                pg.on("dialog", lambda d: d.accept())
                pg.goto(f"http://127.0.0.1:{port}/"); pg.wait_for_timeout(800)
                pg.get_by_role("button", name="So sánh mới").first.click(); pg.wait_for_timeout(300)
                pg.locator("button:has-text(\"PDF kỹ thuật số\")").first.click(); pg.wait_for_timeout(300)
                ins = pg.query_selector_all("input[type=file]")
                if o: ins[0].set_input_files(o)
                if n: ins[1].set_input_files(n)
                pg.get_by_role("button", name="Phân tích phiên bản").click(); pg.wait_for_timeout(4000 if name != "toobig16MB" else 8000)
                alerts = [x.inner_text()[:300] for x in pg.query_selector_all("[role=alert], .alert, .error, .form-error")]
                r = {"alerts": alerts, "api_status": api, "result_page": pg.get_by_role("button", name="Xuất báo cáo").count() > 0,
                     "overflow_x": pg.evaluate("document.documentElement.scrollWidth>document.documentElement.clientWidth+1"), "console": errs[:3]}
                t = "d" if W == 1440 else "m"
                pg.screenshot(path=f"{SS}err_{name}_{sysn}_{t}.png"); res[f"{sysn}/{W}/{name}"] = r
                ctx.close()
        # text mode empty + valid
        ctx = b.new_context(viewport={"width": 1440, "height": 844}); pg = ctx.new_page(); pg.goto(f"http://127.0.0.1:{port}/"); pg.wait_for_timeout(800)
        pg.get_by_role("button", name="So sánh mới").first.click(); pg.wait_for_timeout(300)
        pg.get_by_role("button", name="Phân tích phiên bản").click(); pg.wait_for_timeout(1500)
        res[f"{sysn}/1440/text_empty"] = {"alerts": [x.inner_text()[:300] for x in pg.query_selector_all("[role=alert], .alert, .error, .form-error")]}
        pg.screenshot(path=f"{SS}err_text_empty_{sysn}_d.png")
        t1 = "Điều 1. Giá hợp đồng là 100.000.000 đồng. Bên A phải thanh toán trong 30 ngày.\nĐiều 2. Bên B không được chuyển nhượng hợp đồng."
        t2 = "Điều 1. Giá hợp đồng là 120.000.000 đồng. Bên A phải thanh toán trong 45 ngày.\nĐiều 2. Bên B được chuyển nhượng hợp đồng."
        ta = pg.locator("textarea"); ta.nth(0).fill(t1); ta.nth(1).fill(t2)
        pg.get_by_role("button", name="Phân tích phiên bản").click(); pg.wait_for_timeout(3000)
        res[f"{sysn}/1440/text_mode_ok"] = {"result_page": pg.get_by_role("button", name="Xuất báo cáo").count() > 0, "summary": pg.locator(".summary-stats").inner_text().replace("\n", " ") if pg.locator(".summary-stats").count() else None}
        pg.screenshot(path=f"{SS}err_text_mode_{sysn}_d.png"); ctx.close()
    b.close()
json.dump(res, open(H + "/results_errors.json", "w"), ensure_ascii=False, indent=1)
for k, v in res.items(): print(k, json.dumps(v, ensure_ascii=False)[:260])
