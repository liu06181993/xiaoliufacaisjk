import asyncio, json, os, subprocess, sys, time
from playwright.async_api import async_playwright

WWW = "/home/user/Doubao/chats/38459202879031810/stockdb/android/app/src/main/assets/www"
SNAP = "/home/user/Doubao/chats/38459202879031810/stockdb/sync/snapshot.json"
OUT = "/tmp/shots"
os.makedirs(OUT, exist_ok=True)

async def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", "8791", "--directory", WWW],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    snap = json.load(open(SNAP, encoding="utf-8"))
    errors = []
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/local/bin/chromium", args=["--no-sandbox","--disable-gpu"])
        async def shot(name, w=390, h=844, dark=False):
            ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2,
                                      color_scheme="dark" if dark else "light")
            pg = await ctx.new_page()
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type in ("error",) else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            await pg.goto("http://127.0.0.1:8791/index.html")
            await pg.wait_for_function("window.__ready === true", timeout=15000)
            await pg.evaluate("async (s) => { await applySnapshot(s); render(); }", snap)
            await pg.wait_for_timeout(250)
            return ctx, pg
        # 1 概念列表
        ctx, pg = await shot("concepts")
        await pg.screenshot(path=f"{OUT}/01_concepts.png")
        # 概念详情
        await pg.evaluate("push({type:'concept', id: [...DB.concepts.values()].find(c=>c.name==='固态电池').id})")
        await pg.wait_for_timeout(350)
        await pg.screenshot(path=f"{OUT}/02_concept_detail.png")
        await pg.evaluate("pop(); go('stocks')")
        await pg.wait_for_timeout(300)
        await pg.screenshot(path=f"{OUT}/03_stocks.png")
        await pg.evaluate("push({type:'stock', code:'300750.SZ'})")
        await pg.wait_for_timeout(350)
        await pg.screenshot(path=f"{OUT}/04_stock_overview.png")
        for seg, name in [("relations", "05_stock_relations"), ("data", "06_stock_data"), ("timeline", "07_stock_timeline"), ("views", "08_stock_views")]:
            await pg.evaluate(f"(()=>{{const v=State.stack[State.stack.length-1]; v.seg='{seg}'; render();}})()")
            await pg.wait_for_timeout(250)
            await pg.screenshot(path=f"{OUT}/{name}.png")
        await pg.evaluate("pop(); go('timeline')")
        await pg.wait_for_timeout(250)
        await pg.screenshot(path=f"{OUT}/09_timeline.png")
        await pg.evaluate("go('search'); State.filters.search.kw='电池'; render()")
        await pg.wait_for_timeout(250)
        await pg.screenshot(path=f"{OUT}/10_search.png")
        await pg.evaluate("go('settings')")
        await pg.wait_for_timeout(250)
        await pg.screenshot(path=f"{OUT}/11_settings.png")
        await pg.evaluate("editStock({code:'300750.SZ', name:'宁德时代'})")
        await pg.wait_for_timeout(450)
        await pg.screenshot(path=f"{OUT}/12_sheet.png")
        await ctx.close()
        # 深色
        ctx, pg = await shot("dark", dark=True)
        await pg.screenshot(path=f"{OUT}/20_dark_concepts.png")
        await pg.evaluate("push({type:'stock', code:'600519.SH'})")
        await pg.wait_for_timeout(350)
        await pg.screenshot(path=f"{OUT}/21_dark_stock.png")
        await ctx.close()
        # 平板宽屏
        ctx, pg = await shot("tablet", w=1100, h=820)
        await pg.evaluate("push({type:'stock', code:'300750.SZ'})")
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/30_tablet.png")
        await ctx.close()
        await b.close()
    srv.terminate()
    print("errors:", json.dumps(errors[:20], ensure_ascii=False))
    print("shots:", sorted(os.listdir(OUT)))

asyncio.run(main())
