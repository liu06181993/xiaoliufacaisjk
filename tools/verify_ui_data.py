#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用真实入库数据验证 App 界面（概念/股票/资料/事件/搜索/设置/深色/宽屏）。"""
import asyncio
import json
import os
import subprocess
import sys
import time

from playwright.async_api import async_playwright

WWW = "/home/user/Doubao/chats/38459202879031810/stockdb/android/app/src/main/assets/www"
SNAP = os.environ.get("SNAP", "/home/user/Doubao/chats/38459202879031810/stockdb/sync/snapshot.json")
OUT = "/tmp/shots_data"
os.makedirs(OUT, exist_ok=True)


async def main():
    srv = subprocess.Popen([sys.executable, "-m", "http.server", "8792", "--directory", WWW],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    snap = json.load(open(SNAP, encoding="utf-8"))
    errors, perf = [], {}
    async with async_playwright() as p:
        b = await p.chromium.launch(executable_path="/usr/local/bin/chromium",
                                    args=["--no-sandbox", "--disable-gpu"])

        async def shot(w=390, h=844, dark=False):
            ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=2,
                                      color_scheme="dark" if dark else "light")
            pg = await ctx.new_page()
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            await pg.goto("http://127.0.0.1:8792/index.html")
            await pg.wait_for_function("window.__ready === true", timeout=20000)
            t0 = time.time()
            await pg.evaluate("async (s) => { await applySnapshot(s); render(); }", snap)
            perf["applySnapshot_ms"] = int((time.time() - t0) * 1000)
            await pg.wait_for_timeout(300)
            return ctx, pg

        ctx, pg = await shot()
        await pg.screenshot(path=f"{OUT}/01_concepts.png")

        # 概念详情：OCS
        await pg.evaluate("push({type:'concept', id: [...DB.concepts.values()].find(c=>c.name.startsWith('OCS')).id})")
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/02_concept_ocs.png")

        # 股票列表 + 详情
        await pg.evaluate("pop(); go('stocks')")
        await pg.wait_for_timeout(350)
        await pg.screenshot(path=f"{OUT}/03_stocks.png")
        await pg.evaluate("push({type:'stock', code:'300394.SZ'})")
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/04_stock_overview.png")
        for seg, name in [("relations", "05_stock_relations"), ("data", "06_stock_data"),
                          ("timeline", "07_stock_timeline"), ("views", "08_stock_views")]:
            await pg.evaluate(f"(()=>{{const v=State.stack[State.stack.length-1]; v.seg='{seg}'; render();}})()")
            await pg.wait_for_timeout(300)
            await pg.screenshot(path=f"{OUT}/{name}.png")

        # 资料列表
        await pg.evaluate("pop(); go('timeline')")
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/09_notes.png")

        # 最长的一篇资料详情（渲染性能）
        longest = max(snap["notes"], key=lambda n: len(n.get("content") or ""))
        t0 = time.time()
        await pg.evaluate("id => push({type:'note', id})", longest["id"])
        await pg.wait_for_timeout(600)
        perf["long_note_render_ms"] = int((time.time() - t0) * 1000)
        perf["long_note_chars"] = len(longest.get("content") or "")
        await pg.screenshot(path=f"{OUT}/10_note_long.png")

        # 事件详情
        await pg.evaluate("pop()")
        ev = snap["events"][0]
        await pg.evaluate("id => push({type:'event', id})", ev["id"])
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/11_event.png")

        # 搜索：硅光
        await pg.evaluate("pop(); go('search'); State.filters.search.kw='硅光'; render()")
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/12_search.png")

        # 设置
        await pg.evaluate("go('settings')")
        await pg.wait_for_timeout(350)
        await pg.screenshot(path=f"{OUT}/13_settings.png")
        await ctx.close()

        # 深色
        ctx, pg = await shot(dark=True)
        await pg.screenshot(path=f"{OUT}/20_dark_concepts.png")
        await pg.evaluate("push({type:'stock', code:'300308.SZ'})")
        await pg.wait_for_timeout(400)
        await pg.screenshot(path=f"{OUT}/21_dark_stock.png")
        await ctx.close()

        # 宽屏
        ctx, pg = await shot(w=900, h=600)
        await pg.evaluate("push({type:'concept', id: [...DB.concepts.values()].find(c=>c.name.startsWith('NPO')).id})")
        await pg.wait_for_timeout(450)
        await pg.screenshot(path=f"{OUT}/30_wide.png")
        await ctx.close()
        await b.close()
    srv.terminate()
    print(json.dumps({"errors": errors, "perf": perf, "shots": OUT}, ensure_ascii=False, indent=2))
    return 1 if errors else 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
