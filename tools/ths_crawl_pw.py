#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用真实 Chromium（Playwright）抓取同花顺 F10 概念题材页，绕过 curl 的指纹限流。

页面：http://basic.10jqka.com.cn/{code}/concept.html
输出：ingest/ths/concepts.jsonl（追加，支持断点续抓）
用法：python3 tools/ths_crawl_pw.py [数量]
"""
import asyncio
import json
import pathlib
import sys
import time

from playwright.async_api import async_playwright

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from ths_crawl import parse, load_done  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "ingest" / "ths"
JSONL = OUT / "concepts.jsonl"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")
BLOCK = {"image", "media", "font", "stylesheet"}
import os
CONC = int(os.environ.get("PW_CONC", "4"))
DELAY = float(os.environ.get("PW_DELAY", "0.3"))


async def main():
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else 10 ** 9
    uni = json.loads((OUT / "universe.json").read_text("utf-8"))
    done = load_done()
    todo = [u for u in uni if u["code"] not in done][:limit]
    print("股票池 %d，已完成 %d，待抓 %d" % (len(uni), len(done), len(todo)), flush=True)
    if not todo:
        return 0

    fh = open(JSONL, "a", encoding="utf-8")
    t0, n, failed, blocked = time.time(), 0, [], 0
    queue = asyncio.Queue()
    for u in todo:
        queue.put_nowait(u)

    async with async_playwright() as p:
        browser = await p.chromium.launch(
            executable_path="/usr/local/bin/chromium", headless=True,
            args=["--disable-blink-features=AutomationControlled", "--no-sandbox"])
        ctx = await browser.new_context(user_agent=UA, locale="zh-CN")

        async def worker():
            nonlocal n, blocked
            page = await ctx.new_page()
            await page.route("**/*", lambda r: r.abort()
                             if r.request.resource_type in BLOCK else r.continue_())
            count = 0
            while True:
                try:
                    u = queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                url = "http://basic.10jqka.com.cn/%s/concept.html" % u["code"]
                ok = False
                for attempt in range(3):
                    try:
                        resp = await page.goto(url, timeout=40000,
                                               wait_until="domcontentloaded")
                        body = await page.content()
                        if resp and resp.status == 200 and "gnContent" in body:
                            ok = True
                            break
                        if resp and resp.status == 403:
                            blocked += 1
                            await asyncio.sleep(20 * (attempt + 1))
                            continue
                    except Exception:
                        await asyncio.sleep(4 * (attempt + 1))
                if ok:
                    items = parse(body)
                    rec = {"code": u["code"], "name": u["name"], "market": u["market"],
                           "url": url, "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                           "concepts": items}
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    fh.flush()
                    n += 1
                    count += 1
                    if count % 120 == 0:
                        # 定期重建页面，避免长时间运行后内存膨胀
                        try:
                            await page.close()
                        except Exception:
                            pass
                        page = await ctx.new_page()
                        await page.route("**/*", lambda r: r.abort()
                                         if r.request.resource_type in BLOCK else r.continue_())
                    if n % 50 == 0:
                        el = time.time() - t0
                        print("进度 %d/%d  用时 %.0fs  速率 %.2f 只/s  失败 %d  403 %d"
                              % (n, len(todo), el, n / el, len(failed), blocked), flush=True)
                else:
                    failed.append({"code": u["code"], "name": u["name"], "url": url})
                await asyncio.sleep(DELAY)
            await page.close()

        await asyncio.gather(*[worker() for _ in range(CONC)])
        await browser.close()

    fh.close()
    if failed:
        fp = OUT / "failed_pw.json"
        old = json.loads(fp.read_text("utf-8")) if fp.exists() else []
        fp.write_text(json.dumps(old + failed, ensure_ascii=False, indent=1), "utf-8")
    print("完成 %d 只，失败 %d 只，403 计数 %d，用时 %.0fs" % (n, len(failed), blocked, time.time() - t0), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
