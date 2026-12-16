#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""端到端验证：真实核心包 + 远端 CDN 分片懒加载（概念详情 / 股票关联 / 搜索）。"""
import asyncio, json, os, subprocess, sys, time
from playwright.async_api import async_playwright

WWW = "/home/user/Doubao/chats/38459202879031810/stockdb/android/app/src/main/assets/www"
CORE = "/home/user/Doubao/chats/38459202879031810/stockdb/sync/mobile/core.json"
OUT = "/tmp/shots_live"; os.makedirs(OUT, exist_ok=True)

async def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", "8795", "--directory", WWW],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    core = json.load(open(CORE, encoding="utf-8"))
    errors, nets = [], []
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/local/bin/chromium", args=["--no-sandbox", "--disable-gpu"])
        pg = await (await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)).new_page()
        pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
        pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
        pg.on("response", lambda r: nets.append((r.status, r.url[:80])) if "doubaocdn" in r.url else None)
        await pg.goto("http://127.0.0.1:8795/index.html")
        await pg.wait_for_function("window.__ready === true", timeout=20000)
        await pg.evaluate("async (s) => { await applySnapshot(s); render(); }", core)
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/01_home.png")

        info = {}
        # 最大的概念：国企改革（1471 只）
        cid = await pg.evaluate("() => [...DB.concepts.values()].find(c=>c.name==='国企改革').id")
        await pg.evaluate("(id) => push({type:'concept', id})", cid)
        await pg.wait_for_timeout(1200)
        info["concept_rows"] = await pg.evaluate("() => document.querySelectorAll('#view .row').length")
        info["shard_loaded"] = await pg.evaluate("() => Shards.loaded.size")
        info["links_now"] = await pg.evaluate("() => DB.links.length")
        await pg.screenshot(path=f"{OUT}/02_concept_guoqi.png")

        # 龙头股筛选
        await pg.evaluate("() => { const v=State.stack[State.stack.length-1]; v.onlyCore=true; render(); }")
        await pg.wait_for_timeout(400)
        info["concept_core_rows"] = await pg.evaluate("() => document.querySelectorAll('#view .row').length")
        await pg.screenshot(path=f"{OUT}/03_concept_core.png")

        # 股票：宁德时代 关系页
        await pg.evaluate("() => { pop(); push({type:'stock', code:'300750.SZ'}); }")
        await pg.wait_for_timeout(1500)
        info["stock_concepts"] = await pg.evaluate("() => (IX.thsByCode.get('300750.SZ')||[]).length")
        info["shards_after_stock"] = await pg.evaluate("() => Shards.loaded.size")
        await pg.screenshot(path=f"{OUT}/04_stock_relations.png")
        await pg.evaluate("() => { const v=State.stack[State.stack.length-1]; v.seg='overview'; render(); }")
        await pg.wait_for_timeout(300)
        await pg.screenshot(path=f"{OUT}/05_stock_overview.png")

        # 搜索
        await pg.evaluate("() => { pop(); State.query='机器人'; go('search'); }")
        await pg.wait_for_timeout(600)
        info["search_rows"] = await pg.evaluate("() => document.querySelectorAll('#view .row').length")
        await pg.screenshot(path=f"{OUT}/06_search.png")

        # 依据弹层
        await pg.evaluate("() => { State.query=''; pop(); push({type:'concept', id: 1}); }")
        await pg.wait_for_timeout(1200)
        await pg.evaluate("() => { const b=[...document.querySelectorAll('.iconbtn')][0]; if(b) b.click(); }")
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/07_basis.png")
        await pg.evaluate("() => { const s=document.querySelector('.sheet'); if(s) s.remove(); }")

        # 深色 + 概念
        pg2 = await (await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2, color_scheme="dark")).new_page()
        await pg2.goto("http://127.0.0.1:8795/index.html")
        await pg2.wait_for_function("window.__ready === true")
        await pg2.evaluate("async (s) => { await applySnapshot(s); render(); }", core)
        await pg2.evaluate("(id) => push({type:'concept', id})", cid)
        await pg2.wait_for_timeout(1200)
        await pg2.screenshot(path=f"{OUT}/08_dark_concept.png")

        await b.close()
    srv.terminate()
    print(json.dumps({"errors": errors[:8], "info": info,
                      "cdn": sorted(set(nets))[:6], "cdn_count": len(nets)}, ensure_ascii=False, indent=2))

asyncio.run(main())
