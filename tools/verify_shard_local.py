#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""界面验证：拦截 CDN 分片请求，用本地分片回放，验证懒加载、筛选、搜索与依据弹层。"""
import asyncio, json, os, subprocess, sys, time
from playwright.async_api import async_playwright

WWW = "/home/user/Doubao/chats/38459202879031810/stockdb/android/app/src/main/assets/www"
CORE = "/home/user/Doubao/chats/38459202879031810/stockdb/sync/mobile/core.json"
SHARDS = "/home/user/Doubao/chats/38459202879031810/stockdb/sync/mobile/shards"
OUT = "/tmp/shots_local"; os.makedirs(OUT, exist_ok=True)

async def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", "8797", "--directory", WWW],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    core = json.load(open(CORE, encoding="utf-8"))
    url2sid = {m["url"]: sid for sid, m in core["shards"].items() if m.get("url")}
    errors, hits = [], []
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/local/bin/chromium", args=["--no-sandbox", "--disable-gpu"])
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        pg = await ctx.new_page()
        pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))

        async def route(r):
            sid = url2sid.get(r.request.url.split("?")[0])
            if not sid:
                await r.continue_(); return
            hits.append(sid)
            body = open(f"{SHARDS}/{sid}.json", encoding="utf-8").read()
            await r.fulfill(status=200, content_type="application/json", body=body)
        await ctx.route("https://aka.doubaocdn.com/**", route)

        await pg.goto("http://127.0.0.1:8797/index.html")
        await pg.wait_for_function("window.__ready === true")
        await pg.evaluate("async (s) => { await applySnapshot(s); render(); }", core)
        await pg.wait_for_timeout(250)

        cid = await pg.evaluate("() => [...DB.concepts.values()].find(c=>c.name==='国企改革').id")
        await pg.evaluate("(id) => push({type:'concept', id})", cid)
        await pg.wait_for_timeout(1100)
        info = {"links": await pg.evaluate("() => DB.links.length"),
                "loaded": await pg.evaluate("() => [...Shards.loaded]")}
        # 点“龙头股”
        await pg.get_by_text("龙头股", exact=True).click()
        await pg.wait_for_timeout(400)
        info["core_count_text"] = await pg.evaluate("() => [...document.querySelectorAll('.group, .group-title, h3')].map(e=>e.textContent.trim()).filter(t=>t.includes('相关股票'))[0] || ''")
        await pg.screenshot(path=f"{OUT}/01_core_only.png")

        # 依据弹层
        await pg.evaluate("() => document.querySelector('.iconbtn').click()")
        await pg.wait_for_timeout(500)
        await pg.screenshot(path=f"{OUT}/02_basis.png")
        await pg.evaluate("() => document.querySelector('.sheet-nav button').click()")
        await pg.wait_for_timeout(300)

        # 搜索
        await pg.evaluate("() => { pop(); go('search'); }")
        await pg.wait_for_timeout(300)
        await pg.fill("input[type=search], input", "机器人")
        await pg.wait_for_timeout(600)
        await pg.screenshot(path=f"{OUT}/03_search_all.png")
        await pg.locator(".segbar button", has_text="股票").first.click()
        await pg.wait_for_timeout(500)
        await pg.screenshot(path=f"{OUT}/04_search_stock.png")
        info["search_hits"] = await pg.evaluate("() => document.querySelectorAll('.row').length")

        # 股票关系页
        await pg.evaluate("() => { go('concepts'); push({type:'stock', code:'300750.SZ'}); }")
        await pg.wait_for_timeout(1500)
        await pg.evaluate("() => { const v=State.stack[State.stack.length-1]; v.seg='relations'; render(); }")
        await pg.wait_for_timeout(600)
        await pg.screenshot(path=f"{OUT}/05_stock_rel.png")
        await pg.evaluate("() => { pop(); go('stocks'); }")
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/07_stock_list.png")

        # 深色
        pg3 = await (await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                         color_scheme="dark")).new_page()
        await pg3.route("https://aka.doubaocdn.com/**", route)
        await pg3.goto("http://127.0.0.1:8797/index.html")
        await pg3.wait_for_function("window.__ready === true")
        await pg3.evaluate("async (s) => { await applySnapshot(s); render(); }", core)
        await pg3.evaluate("(id) => push({type:'concept', id})", cid)
        await pg3.wait_for_timeout(1100)
        await pg3.screenshot(path=f"{OUT}/06_dark.png")
        await b.close()
    srv.terminate()
    print(json.dumps({"errors": errors[:6], "info": info, "hit": sorted(set(hits))}, ensure_ascii=False, indent=2))

asyncio.run(main())
