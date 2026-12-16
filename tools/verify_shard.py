#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用合成数据验证 App 的概念分片懒加载（不需要真实同花顺数据）。"""
import json
import subprocess
import sys
import time

from playwright.sync_api import sync_playwright

WWW = "/home/user/Doubao/chats/38459202879031810/stockdb/android/app/src/main/assets/www"


def fake():
    stocks = [{"code": "6001%02d.SH" % i, "name": "测试股%02d" % i, "market": "SH",
               "industry": "半导体", "status": "watch"} for i in range(20)]
    concepts = [{"id": 101 + i, "name": "测试概念%d" % i, "category": "概念",
                 "keywords": "测试", "ext": {"board_code": "3090%02d" % i,
                                             "leaders": {"600100.SH": "测试股00"},
                                             "stock_count": 12}} for i in range(4)]
    index, links = [], []
    for i, c in enumerate(concepts):
        codes = [s["code"] for s in stocks[i:i + 12]]
        index.append({"cid": c["id"], "n": len(codes), "shard": "s01",
                      "codes": codes, "core": codes[:1]})
        for j, code in enumerate(codes):
            links.append({"id": 9000 + i * 100 + j, "code": code, "cid": c["id"],
                          "strength": "核心" if j == 0 else "相关",
                          "basis": "该公司%s业务收入占比提升，属于测试概念%d的核心环节，这段文字用来验证长文本在列表里是否被正确截断与展开。" % ("主营", i),
                          "evidence_level": "fact", "confidence": 0.8,
                          "source_id": 77, "valid_from": "2026-12-08",
                          "valid_to": None, "is_active": 1})
    shard = {"shard": "s01", "generated_at": "2026-12-08 22:00:00",
             "cids": [c["id"] for c in concepts], "names": [c["name"] for c in concepts],
             "links": links,
             "sources": [{"id": 77, "kind": "数据库", "title": "同花顺 F10 概念题材 · 测试股00(600100)",
                          "publisher": "同花顺", "url": "http://basic.10jqka.com.cn/600100/concept.html",
                          "publish_date": "2026-12-08", "credibility": "B",
                          "locator": "F10 概念解析列"}]}
    core = {
        "meta": {"schema": 5, "mobile": 1, "generated_at": "2026-12-08 22:00:00",
                 "hash": "fake0001", "counts": {"stocks": len(stocks), "concepts": len(concepts),
                                                "links_own": 0, "links_ths": len(links), "shards": 1}},
        "stocks": stocks, "concepts": concepts, "links": [],
        "ths_index": index, "shards": {"s01": {"cids": [c["id"] for c in concepts],
                                               "bytes": len(json.dumps(shard)), "links": len(links),
                                               "url": "s01.json"}},
        "link_history": [], "concept_relations": [], "industries": [], "stock_industries": [],
        "chain": [], "business": [], "financials": [], "metrics": [],
        "notes": [], "note_stocks": [], "note_concepts": [], "events": [], "event_stocks": [],
        "event_concepts": [], "reports": [], "report_stocks": [], "report_concepts": [],
        "views": [], "stock_relations": [], "sources": [], "tags": [], "entity_tags": [],
        "ai_analyses": [], "batches": [], "changelog": [], "conflicts": [],
    }
    return core, shard


def main():
    core, shard = fake()
    open("/tmp/fake_core.json", "w", encoding="utf-8").write(json.dumps(core, ensure_ascii=False))
    open("/tmp/fake_shard.json", "w", encoding="utf-8").write(json.dumps(shard, ensure_ascii=False))
    open(WWW + "/s01.json", "w", encoding="utf-8").write(json.dumps(shard, ensure_ascii=False))

    srv = subprocess.Popen([sys.executable, "-m", "http.server", "8793", "--directory", "/tmp"],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    srv2 = subprocess.Popen([sys.executable, "-m", "http.server", "8792", "--directory", WWW],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(1)
    errors, log = [], []
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path="/usr/local/bin/chromium",
                                  args=["--no-sandbox", "--disable-gpu"])
            ctx = b.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2)
            pg = ctx.new_page()
            pg.on("console", lambda m: errors.append(f"{m.type}: {m.text}") if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(f"pageerror: {e}"))
            pg.goto("http://127.0.0.1:8792/index.html")
            pg.wait_for_function("window.__ready === true", timeout=20000)
            pg.evaluate("async (s) => { await applySnapshot(s); render(); }", core)
            pg.wait_for_timeout(400)
            pg.screenshot(path="/tmp/shots_shard/01_concepts.png")

            # 先看股票详情：此时分片未加载，应能列出同花顺板块
            pg.evaluate("go('stocks')")
            pg.wait_for_timeout(400)
            pg.click("text=测试股01")
            pg.wait_for_timeout(600)
            pg.screenshot(path="/tmp/shots_shard/04_stock_unloaded.png")
            log.append("股票概览核心概念：%d" % pg.locator("text=同花顺板块").count())
            pg.click("#detailPane .segbar >> text=关联")
            pg.wait_for_timeout(500)
            pg.screenshot(path="/tmp/shots_shard/04b_stock_relations.png")
            log.append("股票「关联」页概念行：%d（含同花顺 %d 行）"
                       % (pg.locator("#detailPane .row").count(), pg.locator("text=同花顺板块").count()))

            # 打开概念，触发分片下载
            pg.evaluate("go('concepts')")
            pg.wait_for_timeout(400)
            pg.click("text=测试概念0")
            pg.wait_for_timeout(2500)
            pg.screenshot(path="/tmp/shots_shard/02_concept_loaded.png")
            log.append("概念页成分股行：%d" % pg.locator("#detailPane .row").count())
            log.append("分片已加载：%s" % pg.evaluate("Shards.loaded.size"))
            log.append("内存关联数：%s" % pg.evaluate("DB.links.length"))

            # 打开「查看依据」弹层
            pg.click(".iconbtn")
            pg.wait_for_timeout(600)
            pg.screenshot(path="/tmp/shots_shard/03_basis_sheet.png")
            log.append("依据弹层：%s" % pg.locator("text=入选理由（原文）").count())
            pg.evaluate("window.__back()")
            pg.wait_for_timeout(300)

            # 设置页缓存显示
            pg.evaluate("go('settings')")
            pg.wait_for_timeout(500)
            pg.screenshot(path="/tmp/shots_shard/05_settings.png")
            log.append("缓存行：%s" % pg.locator("text=概念分片缓存").count())

            # 深色模式
            ctx2 = await_dark(b, core)
            log.append("深色模式渲染：%s" % ctx2)
            b.close()
    finally:
        srv.terminate()
        srv2.terminate()
        try:
            import os
            os.remove(WWW + "/s01.json")
        except OSError:
            pass
    print("\n".join(log))
    print("控制台错误 %d：" % len(errors), errors[:5])


def await_dark(b, core):
    ctx = b.new_context(viewport={"width": 390, "height": 844}, color_scheme="dark", device_scale_factor=2)
    pg = ctx.new_page()
    pg.goto("http://127.0.0.1:8792/index.html")
    pg.wait_for_function("window.__ready === true", timeout=20000)
    pg.evaluate("async (s) => { await applySnapshot(s); render(); }", core)
    pg.wait_for_timeout(500)
    pg.screenshot(path="/tmp/shots_shard/06_dark.png")
    return "ok"


if __name__ == "__main__":
    import os
    os.makedirs("/tmp/shots_shard", exist_ok=True)
    main()
