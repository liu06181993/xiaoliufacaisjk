#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证离线全量包导入：核心包 + 47 个分片全部就绪，概念理由离线可读。"""
import asyncio, json, os, subprocess, sys, time
from playwright.async_api import async_playwright

WWW = "/home/user/Doubao/chats/38459202879031810/stockdb/android/app/src/main/assets/www"
PACK = "/home/user/Doubao/chats/38459202879031810/stockdb/sync/mobile/offline/full.ndjson.gz"
OUT = "/tmp/shots_offline"; os.makedirs(OUT, exist_ok=True)

async def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", "8802", "--directory", WWW],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    errors, info = [], {}
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/local/bin/chromium", args=["--no-sandbox"])
        pg = await (await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)).new_page()
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        await pg.goto("http://127.0.0.1:8802/index.html")
        await pg.wait_for_function("window.__ready === true")
        # 拦截网络：证明导入后不联网也能看理由
        await pg.route("https://aka.doubaocdn.com/**", lambda r: r.abort())

        t0 = time.time()
        info["import"] = await pg.evaluate("""async () => {
          try {
            const resp = await fetch('/__pack');
            const file = new File([await resp.arrayBuffer()], 'full.ndjson.gz');
            const r = await importOfflinePack(file);
            render();
            return { ok: true, ...r, links: DB.links.length, shardsLoaded: Shards.loaded.size };
          } catch (e) { return { ok: false, err: String(e && e.message || e) }; }
        }""")
        info["ms"] = int((time.time() - t0) * 1000)

        # 断网状态下打开「国企改革」，应直接显示理由
        cid = await pg.evaluate("() => [...DB.concepts.values()].find(c=>c.name==='国企改革')?.id")
        await pg.evaluate("(id) => push({type:'concept', id})", cid)
        await pg.wait_for_timeout(700)
        info["basis_shown"] = await pg.evaluate("() => document.querySelectorAll('.basis').length")
        info["row_count"] = await pg.evaluate("() => document.querySelectorAll('.row').length")
        await pg.screenshot(path=f"{OUT}/01_offline_concept.png")

        # 股票关系页
        await pg.evaluate("() => { pop(); push({type:'stock', code:'300750.SZ'}); }")
        await pg.wait_for_timeout(500)
        await pg.evaluate("() => { const v=State.stack[State.stack.length-1]; v.seg='relations'; render(); }")
        await pg.wait_for_timeout(400)
        info["stock_concepts"] = await pg.evaluate("() => conceptCountOfCode('300750.SZ')")
        await pg.screenshot(path=f"{OUT}/02_offline_stock.png")
        await b.close()
    srv.terminate()
    print(json.dumps({"errors": errors[:6], "info": info}, ensure_ascii=False, indent=2))

asyncio.run(main())
