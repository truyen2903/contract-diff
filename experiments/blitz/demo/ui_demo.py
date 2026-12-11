import sys, json, time, re, os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from playwright.sync_api import sync_playwright
import metrics
SYS = {"cand": 5273, "base": 5373}
H = os.path.dirname(os.path.abspath(__file__)); SS = H + "/screenshots/"; RP = H + "/reports/"
PR = metrics.PR
def run(system, pair, timeout=300):
    port = SYS[system]; D = f"{H}/pairs/{pair}"; pre = f"{pair}_{system}"
    out = {"pair": pair, "system": system}
    with sync_playwright() as p:
        b = p.chromium.launch(args=["--no-sandbox"])
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        pg = ctx.new_page(); errs = []; reqfail = []; payload = {}
        pg.on("console", lambda m: errs.append(m.type + ": " + m.text[:200]) if m.type in ("error", "warning") else None)
        pg.on("pageerror", lambda e: errs.append("pageerror: " + str(e)[:200]))
        pg.on("requestfailed", lambda r: reqfail.append(r.url))
        def onresp(r):
            if "/api/v1/comparisons" in r.url:
                out.setdefault("api", []).append({"url": r.url.split("/api")[1], "status": r.status})
                if r.status == 200:
                    try: payload["j"] = r.json()
                    except Exception: pass
                else:
                    try: out["api_error_body"] = r.text()[:400]
                    except Exception: pass
        pg.on("response", onresp)
        pg.on("dialog", lambda d: (out.setdefault("dialogs", []).append(d.message[:200]), d.accept()))
        pg.goto(f"http://127.0.0.1:{port}/"); pg.wait_for_timeout(1200)
        pg.get_by_role("button", name="So sánh mới").first.click(); pg.wait_for_timeout(400)
        pg.locator("button:has-text(\"PDF kỹ thuật số\")").first.click(); pg.wait_for_timeout(300)
        ins = pg.query_selector_all("input[type=file]")
        ins[0].set_input_files(D + "/old.pdf"); ins[1].set_input_files(D + "/new.pdf"); pg.wait_for_timeout(300)
        pg.screenshot(path=SS + pre + "_d0_form.png")
        t0 = time.time(); pg.get_by_role("button", name="Phân tích phiên bản").click()
        ok = False
        while time.time() - t0 < timeout:
            if pg.get_by_role("button", name="Xuất báo cáo").count() > 0: ok = True; break
            if pg.locator("[role=alert]").count() > 0 and pg.get_by_role("button", name="Phân tích phiên bản").is_enabled(): break
            pg.wait_for_timeout(500)
        out["analysis_seconds"] = round(time.time() - t0, 1); out["ui_result_shown"] = ok
        pg.wait_for_timeout(800)
        if not ok:
            out["ui_error_text"] = " | ".join(x.inner_text()[:300] for x in pg.query_selector_all("[role=alert]"))
            pg.screenshot(path=SS + pre + "_d1_error.png"); out["console"] = errs[:10]; b.close(); return out
        j = payload.get("j"); al = j["alignments"] if j else []
        if j:
            json.dump(j, open(f"/tmp/claude-1000/s/042016737737/scratchpad/res_{pre}.json", "w"))
            out["metrics"] = metrics.summarize(j, pair)
        def ovf(): return pg.evaluate("document.documentElement.scrollWidth>document.documentElement.clientWidth+1")
        def tree(): return pg.locator(".tree-content")
        changed = [i for i, a in enumerate(al) if a["category"] != "UNCHANGED"]
        changed_sorted = sorted(changed, key=lambda i: -PR.get(al[i]["review_priority"], 0))
        tabi = [i for i, a in enumerate(al) if a.get("table_diffs")]
        out["ui_tree_rows"] = tree().count(); out["ui_summary"] = pg.locator(".summary-stats").inner_text().replace("\n", " ") if pg.locator(".summary-stats").count() else None
        out["ui_table_views_default"] = pg.locator(".table-diff-card").count()
        def shot(name, W):
            pg.wait_for_timeout(350); pg.screenshot(path=f"{SS}{pre}_{name}.png"); out.setdefault("overflow_x", {})[f"{name}"] = ovf()
        def click_idx(i):
            n = tree().count()
            loc = tree().nth(i if n == len(al) else min(i, n - 1)); loc.scroll_into_view_if_needed(); loc.click(); pg.wait_for_timeout(500)
        def phase(W, tag):
            pg.set_viewport_size({"width": W, "height": 900 if W > 500 else 844}); pg.wait_for_timeout(600)
            pg.evaluate("window.scrollTo(0,0)"); shot(f"{tag}1_overview", W)
            pg.screenshot(path=f"{SS}{pre}_{tag}1b_overview_full.png", full_page=True)
            if changed_sorted:
                click_idx(changed_sorted[0]); pg.locator(".review-grid").scroll_into_view_if_needed() if pg.locator(".review-grid").count() else None
                pg.evaluate("window.scrollTo(0,0)")
                sel = pg.locator(".tree-row.selected")
                shot(f"{tag}2_evidence", W)
                if pg.locator(".comparison-panes").count(): pg.locator(".comparison-panes").first.scroll_into_view_if_needed(); shot(f"{tag}2b_evidence_panes", W)
            if tabi:
                click_idx(tabi[0]); pg.wait_for_timeout(500)
                if pg.locator(".table-diff-view").count():
                    pg.locator(".table-diff-view").first.scroll_into_view_if_needed(); shot(f"{tag}3_table_grid", W)
                    out.setdefault("ui_table_cards_after_click", pg.locator(".table-diff-card").count())
                else:
                    pg.screenshot(path=f"{SS}{pre}_{tag}3_table_nogrid.png"); out["table_node_clicked_but_no_grid_view"] = True
            if len(changed) > 2:
                click_idx(changed[1]); click_idx(changed[2]); pg.evaluate("window.scrollTo(0,0)"); shot(f"{tag}4_navigation", W)
        phase(1440, "d")
        # keyboard test
        kb = {}
        try:
            pg.set_viewport_size({"width": 1440, "height": 900}); pg.evaluate("window.scrollTo(0,0)")
            tree().first.focus(); a0 = pg.evaluate("document.activeElement.className")
            pg.keyboard.press("ArrowDown"); a1 = pg.evaluate("document.activeElement.outerHTML.slice(0,60)")
            pg.keyboard.press("Tab"); a2 = pg.evaluate("document.activeElement.className")
            pg.keyboard.press("Tab"); a3 = pg.evaluate("document.activeElement.className")
            pg.keyboard.press("Enter"); pg.wait_for_timeout(300)
            kb = {"first_focus": a0, "after_ArrowDown": a1, "tab1": a2, "tab2": a3, "selected_after_enter": pg.locator(".tree-row.selected").count()}
            for k in ("j", "n", "ArrowDown"):
                before = pg.evaluate("[...document.querySelectorAll('.tree-row')].findIndex(e=>e.classList.contains('selected'))"); pg.keyboard.press(k)
                after = pg.evaluate("[...document.querySelectorAll('.tree-row')].findIndex(e=>e.classList.contains('selected'))"); kb[f"key_{k}_changes_selection"] = before != after
        except Exception as e: kb["error"] = str(e)[:150]
        out["keyboard"] = kb
        # export
        rep = None
        try:
            with pg.expect_download(timeout=30000) as dl: pg.get_by_role("button", name="Xuất báo cáo").click()
            d = dl.value; rep = RP + pre + ".html"; d.save_as(rep); out["export_file"] = d.suggested_filename; out["export_bytes"] = os.path.getsize(rep)
        except Exception as e: out["export_error"] = str(e)[:200]
        phase(390, "m")
        if rep:
            rp = ctx.new_page(); rerr = []
            rp.on("console", lambda m: rerr.append(m.text[:150]) if m.type == "error" else None)
            rp.on("pageerror", lambda e: rerr.append(str(e)[:150]))
            for W, t in ((1440, "d"), (390, "m")):
                rp.set_viewport_size({"width": W, "height": 900}); rp.goto("file://" + rep); rp.wait_for_timeout(800)
                rp.screenshot(path=f"{SS}{pre}_{t}5_export.png"); rp.screenshot(path=f"{SS}{pre}_{t}5b_export_full.png", full_page=True)
                out.setdefault("export_overflow_x", {})[t] = rp.evaluate("document.documentElement.scrollWidth>document.documentElement.clientWidth+1")
            info = rp.evaluate("""()=>{const ids=new Set([...document.querySelectorAll('[id]')].map(e=>e.id));const a=[...document.querySelectorAll('a[href^="#"]')];
              return {tables:document.querySelectorAll('table').length, links:a.length, broken:a.filter(x=>!ids.has(decodeURIComponent(x.getAttribute('href').slice(1)))).map(x=>x.getAttribute('href')).slice(0,10), text_len:document.body.innerText.length, title:document.title}}""")
            out["export_info"] = info; out["export_errors"] = rerr[:5]
        out["console"] = errs[:10]; out["request_failed"] = reqfail[:5]
        b.close()
    return out
if __name__ == "__main__":
    pair = sys.argv[1]; systems = sys.argv[2:] or ["cand", "base"]
    res = {}
    for s in systems:
        try: res[s] = run(s, pair)
        except Exception as e: res[s] = {"pair": pair, "system": s, "driver_error": repr(e)[:400]}
        json.dump(res[s], open(f"{H}/results_{pair}_{s}.json", "w"), ensure_ascii=False, indent=1)
        print(s, json.dumps({k: v for k, v in res[s].items() if k in ("analysis_seconds", "ui_result_shown", "ui_summary", "driver_error", "ui_error_text")}, ensure_ascii=False), flush=True)
