#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取同花顺概念板块全表（39 页 × 10 个），拿到权威板块代码与名称。

输出：ingest/ths/boards_full.json  [{board_code,name}]
"""
import json
import pathlib
import re
import time

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "ingest" / "ths" / "boards_full.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")


def get_content(pg, tries=8):
    for i in range(tries):
        try:
            return pg.content()
        except Exception:
            time.sleep(1.0 + i * 0.5)
    raise RuntimeError("无法读取页面内容")


def main():
    seen, page_no = {}, 1
    with sync_playwright() as p:
        b = p.chromium.launch(executable_path="/usr/local/bin/chromium", headless=True,
                              args=["--no-sandbox", "--disable-blink-features=AutomationControlled"])
        ctx = b.new_context(user_agent=UA, locale="zh-CN")
        pg = ctx.new_page()
        pg.route("**/*", lambda r: r.abort()
                 if r.request.resource_type in {"image", "media", "font", "stylesheet"} else r.continue_())
        pg.goto("https://q.10jqka.com.cn/gn/", timeout=60000, wait_until="domcontentloaded")
        total_pages = 1
        m = re.search(r'class="page_info">(\d+)/(\d+)', get_content(pg))
        if m:
            total_pages = int(m.group(2))
        print("共 %d 页" % total_pages, flush=True)

        while page_no <= total_pages:
            body = get_content(pg)
            rows = re.findall(r'<a[^>]+href="https?://q\.10jqka\.com\.cn/gn/detail/code/(\d+)/"[^>]*>([^<]+)</a>', body)
            for code, name in rows:
                seen[code] = name.strip()
            print("第 %d/%d 页，累计 %d 个板块" % (page_no, total_pages, len(seen)), flush=True)
            if page_no >= total_pages:
                break
            nxt = pg.query_selector(f'a.changePage[page="{page_no + 1}"]')
            if not nxt:
                print("找不到下一页按钮，停止")
                break
            try:
                with pg.expect_navigation(timeout=20000):
                    nxt.click()
            except Exception:
                nxt.click()
                time.sleep(2.0)
            time.sleep(1.2)
            page_no += 1
        b.close()

    data = [{"board_code": k, "name": v} for k, v in sorted(seen.items(), key=lambda x: x[1])]
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    print("写出 %d 个板块 -> %s" % (len(data), OUT))


if __name__ == "__main__":
    main()
