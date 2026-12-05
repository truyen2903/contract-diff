"""Real-browser end-to-end check of the additive API features against a running candidate (frontend URL argument)."""
import asyncio, json, sys, shutil, pathlib, urllib.request
from playwright.async_api import async_playwright
BASE = sys.argv[1]; OUT = pathlib.Path(sys.argv[2]); OUT.mkdir(parents=True, exist_ok=True)
PAIRS = pathlib.Path("/home/truien/contract-diff-api/experiments/blitz/pairs")
OLDTXT = "Điều 1. Phạm vi\n1.1. Bên A cung cấp dịch vụ bảo trì hệ thống điện cho toàn bộ nhà xưởng.\n1.2. Bên B chịu trách nhiệm bố trí mặt bằng, nguồn điện tạm và người giám sát trong suốt thời gian thi công.\nĐiều 2. Thanh toán\n2.1. Giá trị hợp đồng là 18.500.000 VNĐ.\n2.2. Thanh toán trong 10 ngày kể từ ngày nghiệm thu.\n"
NEWTXT = "Điều 1. Phạm vi\n1.1. Bên A cung cấp dịch vụ bảo trì hệ thống điện cho toàn bộ nhà xưởng.\nĐiều 2. Thanh toán\n2.1. Giá trị hợp đồng là 19.500.000 VNĐ.\n2.2. Thanh toán trong 10 ngày kể từ ngày nghiệm thu. Bên B chịu trách nhiệm bố trí mặt bằng, nguồn điện tạm và người giám sát trong suốt thời gian thi công.\n"
results = {}
async def start(page, mode):
    await page.goto(BASE); await page.wait_for_load_state("networkidle")
    b = page.get_by_role("button", name="Tạo lần so sánh mới")
    if await b.count(): await b.first.click()
    await page.get_by_role("tab", name=mode).click()
async def pdf(page, old, new):
    await start(page, "PDF kỹ thuật số")
    ins = page.locator("input[type=file]"); await ins.nth(0).set_input_files(old); await ins.nth(1).set_input_files(new)
    await page.get_by_role("button", name="Phân tích phiên bản").click(); await page.wait_for_timeout(2500)
async def body(page): return await page.locator("body").inner_text()
async def export(page, name):
    async with page.expect_download() as d:
        await page.get_by_role("button", name="Xuất báo cáo").click()
    p = OUT / f"{name}.html"; await (await d.value).save_as(p); return p.read_text()
async def overflow(page): return await page.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
async def click_all_rows(page, needle):
    # visible (innerText) check: first the default selection, then every clause row; on narrow screens open the collapsed list first
    if needle in await body(page): return True
    rows = page.locator("[data-new-node-id], [data-old-node-id]")
    for i in range(min(await rows.count(), 40)):
        toggle = page.locator(".mobile-tree-toggle")
        if await toggle.count() and await toggle.first.is_visible() and await toggle.first.get_attribute("aria-expanded") == "false":
            await toggle.first.click(); await page.wait_for_timeout(100)
        try: await rows.nth(i).click(timeout=1500)
        except Exception: continue
        await page.wait_for_timeout(120)
        if needle in await body(page): return True
    return False
async def main():
    async with async_playwright() as p:
        b = await p.chromium.launch(args=["--no-sandbox"])
        for w in (390, 1440):
            ctx = await b.new_context(viewport={"width": w, "height": 900}, accept_downloads=True, locale="vi-VN")
            page = await ctx.new_page(); errs = []
            page.on("pageerror", lambda e: errs.append(str(e)[:160])); page.on("dialog", lambda d: asyncio.ensure_future(d.accept()))
            r = {}
            # cross-article table
            d = PAIRS / "53-chuyen-dieu-hai-bang-gan-giong"; await pdf(page, str(d/"old.pdf"), str(d/"new.pdf"))
            r["moved_table_note"] = await click_all_rows(page, "Bảng đã chuyển sang")
            r["overflow_53"] = await overflow(page); await page.screenshot(path=str(OUT/f"{w}_53.png"), full_page=True)
            h = await export(page, f"{w}_53"); r["export_moved_table"] = "Bảng đã chuyển sang" in h
            # ambiguity
            d = PAIRS / "57-xoa-cot-them-cot-cung-tieu-de"; await pdf(page, str(d/"old.pdf"), str(d/"new.pdf"))
            r["ambiguity_note"] = await click_all_rows(page, "Ghép cột chỉ dựa vào tiêu đề")
            r["export_ambiguity"] = "Ghép cột chỉ dựa vào tiêu đề" in await export(page, f"{w}_57")
            await page.screenshot(path=str(OUT/f"{w}_57.png"), full_page=True)
            # moved text
            await start(page, "Văn bản"); ta = page.locator("textarea"); await ta.nth(0).fill(OLDTXT); await ta.nth(1).fill(NEWTXT)
            await page.get_by_role("button", name="Phân tích phiên bản").click(); await page.wait_for_timeout(2000)
            r["moved_text_link"] = await click_all_rows(page, "huyển")
            r["export_moved_text"] = ("Đã chuyển sang" in (hh := await export(page, f"{w}_moved"))) or ("Chuyển đến từ" in hh)
            r["overflow_moved"] = await overflow(page); await page.screenshot(path=str(OUT/f"{w}_moved.png"), full_page=True)
            # error side with identical filenames
            good = OUT/"a"; bad = OUT/"b"; good.mkdir(exist_ok=True); bad.mkdir(exist_ok=True)
            shutil.copy(PAIRS/"57-xoa-cot-them-cot-cung-tieu-de/old.pdf", good/"hop-dong.pdf"); (bad/"hop-dong.pdf").write_bytes(b"not a pdf")
            await pdf(page, str(good/"hop-dong.pdf"), str(bad/"hop-dong.pdf"))
            t = await body(page); r["error_names_new"] = "Phiên bản mới" in t and "hop-dong.pdf" in t
            alert = await page.get_by_role("alert").all_inner_texts(); r["alert"] = alert[:2]
            await page.screenshot(path=str(OUT/f"{w}_error_side.png"), full_page=True)
            r["page_errors"] = errs
            results[w] = r; await ctx.close()
        await b.close()
    print(json.dumps(results, ensure_ascii=False, indent=1))
asyncio.run(main())
