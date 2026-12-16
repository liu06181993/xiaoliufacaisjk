#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""验证导入修复：文件改名后仍能正确识别、导入不卡顿、重启后理由仍在。

覆盖三件事：
  1) 把离线全量包复制成「无 ndjson 字样」的文件名，模拟手机下载后被改名；
  2) 导入耗时、导入后分片是否全部在内存、是否写入本地缓存；
  3) 刷新页面（等价于重启 App）后，断网状态下概念理由是否仍能显示。
"""
import asyncio
import json
import os
import shutil
import subprocess
import sys
import time

from playwright.async_api import async_playwright

ROOT = "/home/user/Doubao/chats/38459202879031810/stockdb"
WWW = os.path.join(ROOT, "android/app/src/main/assets/www")
PACK = os.path.join(ROOT, "sync/mobile/offline/full.ndjson.gz")
TMP_PACK = "/tmp/下载_数据包.gz"          # 故意不含 ndjson
OUT = "/tmp/shots_import"
os.makedirs(OUT, exist_ok=True)


async def main():
    shutil.copyfile(PACK, TMP_PACK)
    srv = subprocess.Popen([sys.executable, "-m", "http.server", "8803", "--directory", WWW],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1.2)
    errors, info = [], {}
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/local/bin/chromium", args=["--no-sandbox"])
        ctx = await b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
        pg = await ctx.new_page()
        pg.on("pageerror", lambda e: errors.append("pageerror: " + str(e)))
        pg.on("console", lambda m: errors.append("console: " + m.text) if m.type == "error" else None)
        await pg.goto("http://127.0.0.1:8803/index.html")
        await pg.wait_for_function("window.__ready === true")
        # 全程断网，证明导入与读取都不依赖网络
        await pg.route("https://aka.doubaocdn.com/**", lambda r: r.abort())

        t0 = time.time()
        await pg.set_input_files("#fileInput", TMP_PACK)
        # 等进度条消失（导入结束）
        try:
            await pg.wait_for_function(
                "() => !document.querySelector('#syncbar') && !document.querySelector('.toast, .toast-msg')",
                timeout=180000)
        except Exception:
            pass
        await pg.wait_for_timeout(600)
        info["import_ms"] = int((time.time() - t0) * 1000)
        info["after_import"] = await pg.evaluate("""() => ({
            stocks: DB.stocks.size, concepts: DB.concepts.size, links: DB.links.length,
            shardsLoaded: Shards.loaded.size, cached: Shards.cached,
            excerpts: (DB.excerpts || []).length,
            toast: (document.querySelector('.toast, .toast-msg') || {}).textContent || ''
        })""")
        await pg.screenshot(path=f"{OUT}/01_after_import.png")

        # 打开一个概念，看理由是否显示
        cid = await pg.evaluate("() => [...DB.concepts.values()].find(c => c.name === '国企改革')?.id")
        await pg.evaluate("(id) => push({type:'concept', id})", cid)
        await pg.wait_for_timeout(700)
        info["concept_basis_rows"] = await pg.evaluate("() => document.querySelectorAll('.basis').length")
        await pg.screenshot(path=f"{OUT}/02_concept.png")

        # 重启：刷新页面
        tb = time.time()
        await pg.goto("http://127.0.0.1:8803/index.html")
        await pg.wait_for_function("window.__ready === true")
        info["boot_ms"] = int((time.time() - tb) * 1000)
        info["first_paint_shards"] = await pg.evaluate("() => Shards.loaded.size")

        # 等后台渐进载入完成
        for _ in range(120):
            n = await pg.evaluate("() => Shards.loaded.size")
            if n >= 47:
                break
            await pg.wait_for_timeout(250)
        info["warm_shards"] = await pg.evaluate("() => Shards.loaded.size")
        info["warm_links"] = await pg.evaluate("() => DB.links.length")

        await pg.evaluate("(id) => push({type:'concept', id})", cid)
        await pg.wait_for_timeout(700)
        info["concept_basis_after_restart"] = await pg.evaluate("() => document.querySelectorAll('.basis').length")
        await pg.screenshot(path=f"{OUT}/03_after_restart.png")

        # 股票页：点概念看入选理由
        await pg.evaluate("() => { pop(); push({type:'stock', code:'300308.SZ'}); }")
        await pg.wait_for_timeout(800)
        info["stock_page"] = await pg.evaluate("""() => ({
            hasNull: /\\bnull\\b|\\bundefined\\b|NaN/.test(document.querySelector('.content')?.innerText || ''),
            rows: document.querySelectorAll('.row').length
        })""")
        await pg.screenshot(path=f"{OUT}/04_stock.png")
        await b.close()
    srv.terminate()
    print(json.dumps({"errors": errors[:8], "info": info}, ensure_ascii=False, indent=2))


asyncio.run(main())
