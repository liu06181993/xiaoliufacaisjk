#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
「资料原文摘录」端到端验证脚本（Playwright / Python 3.12 / playwright 1.64.1）。

两种模式：
  - 默认（合成夹具）：读 ``fixture.json``（由 ``make_fixture.py`` 生成）写入 IndexedDB 后 reload 断言。
  - ``--real``：下载真实核心包（gzip，按文件头 1f 8b 解压）作为快照跑一遍，
    重点验证摘录最多的资料默认 20 条限量、展开后全部渲染，并记录渲染耗时（毫秒）。

流程：
  1. 起本地 http 服务，静态托管 ``android/app/src/main/assets/www``；
  2. 先加载页面让 ``boot()`` 建好 IndexedDB（库名 stockdb / objectStore kv / key snapshot）；
  3. 把快照写入 IDB 后 reload；
  4. 按契约 §4.1 的 data 属性 + 可见文案（「资料原文摘录」「资料提及」）断言；
  5. 截图落 ``shots/``，结果写 ``report.json``，stdout 打印摘要。

容错设计（契约 §5）：
  - 模块尚未接入时，页面必须正常加载、无 console error / pageerror；
    摘录类断言失败属于「功能未接入」，与「harness 故障」在报告里区分开。
  - harness 类断言（页面可达、IDB 可写、快照载入）失败 = harness 故障；
    其余在页面健康前提下失败 = 功能断言失败（未接入 / 实现不符）。

限量口径（展示层约定）：默认渲染前 20 条；超出时出现 ``data-exc="expand"`` 展开全部按钮。
断言：先数可见 excerpt-row == min(期望, 20)；有 expand 则点击后条数 == 期望。

跑法：
    python3 verify_excerpts.py            # 合成夹具
    python3 verify_excerpts.py --real     # 真实核心包
可选环境变量：
    PW_EXECUTABLE  浏览器可执行文件路径（缺省时自动探测 chromium / chrome）
    PW_PORT        本地 http 服务端口（缺省 0 = 自动分配）
"""

import argparse
import gzip
import json
import os
import shutil
import sys
import threading
import time
import urllib.request
from http.server import HTTPServer, SimpleHTTPRequestHandler

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.abspath(os.path.join(HERE, "..", ".."))
WWW = os.path.join(PROJ, "android", "app", "src", "main", "assets", "www")
FIX = os.path.join(HERE, "fixture.json")
EXP = os.path.join(HERE, "expected.json")
SHOTS = os.path.join(HERE, "shots")
REPORT_LATEST = os.path.join(HERE, "report.json")
REAL_CACHE = os.path.join(HERE, "real_core.json")
REAL_URL = "https://aka.doubaocdn.com/s/O9X449bV3M"

DEFAULT_LIMIT = 20
os.makedirs(SHOTS, exist_ok=True)

# ---------------------------------------------------------------------------
# 浏览器探测
# ---------------------------------------------------------------------------

CANDIDATE_EXECUTABLES = [
    os.environ.get("PW_EXECUTABLE", ""),
    "/usr/local/bin/chromium",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/usr/bin/google-chrome",
    shutil.which("chromium") or "",
    shutil.which("google-chrome") or "",
]


def probe_browser(p):
    """依次尝试 channel=chrome / 本机 chromium，返回 (browser, launch_info, probe_log)。"""
    probe_log = []
    executable = next((x for x in CANDIDATE_EXECUTABLES if x and os.path.exists(x)), None)

    attempts = []
    if os.environ.get("PW_EXECUTABLE") or executable:
        attempts.append(("executable_path", {"executable_path": executable}))
    attempts.append(("channel=chrome", {"channel": "chrome"}))

    last_err = None
    for mode, kw in attempts:
        try:
            browser = p.chromium.launch(
                headless=True,
                args=["--no-sandbox", "--disable-dev-shm-usage", "--disable-gpu"],
                **kw,
            )
            probe_log.append(f"{mode}: ok")
            return browser, {"mode": mode, **kw}, probe_log
        except Exception as e:  # noqa: BLE001
            last_err = e
            probe_log.append(f"{mode}: {type(e).__name__} {str(e)[:160]}")
    raise RuntimeError(f"无法启动浏览器: {last_err}")


# ---------------------------------------------------------------------------
# 快照规范化（Python 侧按契约 §3 推算期望计数，用于 --real 模式）
# ---------------------------------------------------------------------------

def normalize_snapshot(snap):
    """返回 (note_counts, stock_mentions, concept_mentions)，键为 str。"""
    notes = {n["id"] for n in snap.get("notes", [])}
    kept = {}
    note_counts = {}
    for e in snap.get("excerpts", []) or []:
        nid = e.get("nid")
        if nid is None or nid == "":
            continue
        try:
            nid_num = int(nid)
        except (TypeError, ValueError):
            continue
        if nid_num not in notes:
            continue
        xid = e.get("id")
        if xid is None:
            xid = f"x_{nid_num}_{e.get('seq')}"
        kept[str(xid)] = e
        note_counts[str(nid_num)] = note_counts.get(str(nid_num), 0) + 1

    stock_mentions, seen_s = {}, set()
    for m in snap.get("excerpt_stocks", []) or []:
        xid, code = str(m.get("xid")), m.get("code")
        if xid not in kept or not code:
            continue
        pair = (xid, code)
        if pair in seen_s:
            continue
        seen_s.add(pair)
        stock_mentions[code] = stock_mentions.get(code, 0) + 1

    concept_mentions, seen_c = {}, set()
    for m in snap.get("excerpt_concepts", []) or []:
        xid, cid = str(m.get("xid")), m.get("cid")
        if xid not in kept or cid is None or cid == "":
            continue
        pair = (xid, str(cid))
        if pair in seen_c:
            continue
        seen_c.add(pair)
        concept_mentions[str(cid)] = concept_mentions.get(str(cid), 0) + 1

    return note_counts, stock_mentions, concept_mentions


def load_real_snapshot():
    if os.path.exists(REAL_CACHE):
        with open(REAL_CACHE, encoding="utf-8") as f:
            return json.load(f), "cache"
    req = urllib.request.Request(REAL_URL, headers={"User-Agent": "verify-excerpts/1.0"})
    raw = urllib.request.urlopen(req, timeout=30).read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    snap = json.loads(raw.decode("utf-8"))
    with open(REAL_CACHE, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False)
    return snap, "download"


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--real", action="store_true", help="使用真实核心包作为快照")
    args = ap.parse_args()

    mode = "real" if args.real else "synthetic"
    REPORT = os.path.join(HERE, f"report_{mode}.json")

    if mode == "synthetic":
        with open(FIX, encoding="utf-8") as f:
            fixture = json.load(f)
        with open(EXP, encoding="utf-8") as f:
            expected = json.load(f)
        real_meta = None
    else:
        fixture, src_origin = load_real_snapshot()
        note_counts, stock_mentions, concept_mentions = normalize_snapshot(fixture)
        expected = {"notes": {}, "stocks": {}, "concepts": {}}
        for n in fixture.get("notes", []):
            expected["notes"][str(n["id"])] = {"excerpts": note_counts.get(str(n["id"]), 0), "title": n.get("title", "")}
        for code, cnt in stock_mentions.items():
            expected["stocks"][code] = {"mentions": cnt, "name": code}
        for cid, cnt in concept_mentions.items():
            expected["concepts"][cid] = {"mentions": cnt, "name": cid}
        real_meta = {"source": REAL_URL, "origin": src_origin,
                     "hash": (fixture.get("meta") or {}).get("hash", ""),
                     "counts": {"excerpts": len(fixture.get("excerpts", [])),
                                "excerpt_stocks": len(fixture.get("excerpt_stocks", [])),
                                "excerpt_concepts": len(fixture.get("excerpt_concepts", []))}}

    started_at = time.strftime("%Y-%m-%dT%H:%M:%S")
    records = []
    console_errors, page_errors = [], []

    def add(name, ok, detail, category="feature"):
        records.append({"name": name, "category": category, "ok": bool(ok), "detail": str(detail)})

    # 本地静态服务
    class Handler(SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=WWW, **k)

        def log_message(self, *a):
            pass

    port = int(os.environ.get("PW_PORT", "0"))
    httpd = HTTPServer(("127.0.0.1", port), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    report = {
        "mode": mode,
        "started_at": started_at,
        "finished_at": None,
        "server": {"url": base, "www_dir": WWW},
        "fixture": {
            "file": FIX if mode == "synthetic" else REAL_CACHE,
            "excerpts": len(fixture.get("excerpts", [])),
            "excerpt_stocks": len(fixture.get("excerpt_stocks", [])),
            "excerpt_concepts": len(fixture.get("excerpt_concepts", [])),
        },
        "browser": {},
        "console": {"errors": console_errors, "pageerrors": page_errors},
        "assertions": records,
        "summary": {},
        "shots": [],
    }
    if real_meta:
        report["real"] = real_meta

    browser = None
    try:
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            browser, launch_info, probe_log = probe_browser(p)
            report["browser"] = {"probe": probe_log, "launch": launch_info}

            context = browser.new_context(viewport={"width": 1280, "height": 900})
            page = context.new_page()
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            # 1. 首次加载：让 boot() 建库
            page.goto(base + "/index.html", wait_until="domcontentloaded")
            try:
                page.wait_for_selector("#tabbar button", timeout=5000)
                add("harness: 页面可加载、tabbar 已渲染", True, f"base={base}", "harness")
            except Exception as e:  # noqa: BLE001
                add("harness: 页面可加载、tabbar 已渲染", False, f"{type(e).__name__}: {e}", "harness")
                raise

            # 2. 快照写入 IndexedDB
            write_js = """
                async (snap) => {
                  return await new Promise((resolve) => {
                    let req;
                    try { req = indexedDB.open('stockdb', 1); }
                    catch (e) { resolve({ok:false, err:String(e)}); return; }
                    req.onerror = () => resolve({ok:false, err:'open error'});
                    req.onsuccess = () => {
                      const db = req.result;
                      const tx = db.transaction('kv', 'readwrite');
                      tx.objectStore('kv').put(snap, 'snapshot');
                      tx.oncomplete = () => resolve({ok:true});
                      tx.onerror = () => resolve({ok:false, err:'tx error'});
                    };
                  });
                }
            """
            write_res = page.evaluate(write_js, fixture)
            add("harness: 快照写入 IndexedDB(kv/snapshot)", write_res.get("ok"),
                json.dumps(write_res, ensure_ascii=False), "harness")

            # 3. reload，应用以快照启动
            page.reload(wait_until="domcontentloaded")
            page.wait_for_selector("#tabbar button", timeout=5000)
            notes_loaded = page.evaluate("DB && DB.notes ? DB.notes.size : -1")
            add("harness: 快照已载入（DB.notes 数量 > 0）", notes_loaded > 0,
                f"DB.notes.size = {notes_loaded}", "harness")
            page.screenshot(path=os.path.join(SHOTS, "01_boot.png"), full_page=False)
            report["shots"].append("shots/01_boot.png")

            # ---- 导航辅助 ----
            def open_note(nid):
                title = expected["notes"][str(nid)]["title"]
                page.locator('#tabbar button:has(span:has-text("资料"))').first.click()
                page.wait_for_timeout(150)
                row = page.locator(f'button.row:has(span.t1:has-text("{title}"))').first
                row.wait_for(timeout=5000)
                t0 = time.perf_counter()
                row.click()
                page.wait_for_timeout(200)
                return round((time.perf_counter() - t0) * 1000, 1)

            def check_limit(scope, expected_count, label):
                """限量断言：默认 min(期望,20)；超 20 时点 expand 后条数=期望。返回展开耗时 ms。"""
                rows = scope.locator('[data-exc="excerpt-row"]').count()
                add(f"{label} 默认渲染 min(期望,20)",
                    rows == min(expected_count, DEFAULT_LIMIT),
                    f"实际 {rows} / 期望 {min(expected_count, DEFAULT_LIMIT)}")
                expand = scope.locator('[data-exc="expand"]')
                if expected_count > DEFAULT_LIMIT:
                    add(f"{label} 存在展开全部按钮", expand.count() > 0,
                        f"data-exc=expand 数量={expand.count()}")
                    if expand.count():
                        t0 = time.perf_counter()
                        expand.first.click()
                        page.wait_for_timeout(200)
                        rows2 = scope.locator('[data-exc="excerpt-row"]').count()
                        ms = round((time.perf_counter() - t0) * 1000, 1)
                        add(f"{label} 展开后条数=期望", rows2 == expected_count,
                            f"实际 {rows2} / 期望 {expected_count}")
                        return ms
                else:
                    add(f"{label} 无超额展开按钮", expand.count() == 0,
                        f"data-exc=expand 数量={expand.count()}")
                return 0.0

            def text_leak():
                text = page.inner_text("body")
                leaks = []
                for tok in ("null", "undefined", "NaN"):
                    idx = text.find(tok)
                    if idx >= 0:
                        leaks.append({"token": tok,
                                      "context": text[max(0, idx - 30):idx + 30].replace("\n", " ")})
                return leaks

            if mode == "synthetic":
                # ---- 资料 16：note-section / 文案 / 限量 ----------------------
                nid16 = 16
                open_note(nid16)
                sec16 = page.locator(f'[data-exc="note-section"][data-nid="{nid16}"]')
                sec16_present = sec16.count() > 0
                add("资料详情出现 note-section", sec16_present, f"nid={nid16}")
                if sec16_present:
                    check_limit(sec16, expected["notes"][str(nid16)]["excerpts"], "资料 16")
                    sec_text = sec16.inner_text()
                    add("区块文案含「资料原文摘录」", "资料原文摘录" in sec_text,
                        "片段: " + sec_text[:120].replace("\n", " / "))
                    add("区块文案含「资料提及」", "资料提及" in sec_text,
                        "片段: " + sec_text[:120].replace("\n", " / "))
                page.screenshot(path=os.path.join(SHOTS, "02_note16.png"), full_page=False)
                report["shots"].append("shots/02_note16.png")

                # ---- 股票 chip → 股票详情 entity-section（A，28 次，展开路径） ----
                stock_expected = expected["stocks"]
                stock_chip, stock_code = None, None
                for i in range(page.locator('[data-exc="mention-chip"][data-kind="stock"]').count()):
                    chip = page.locator('[data-exc="mention-chip"][data-kind="stock"]').nth(i)
                    code = chip.get_attribute("data-code")
                    if code in stock_expected:
                        stock_chip, stock_code = chip, code
                        break
                if stock_chip is None:
                    add("资料详情存在可点击的股票 mention-chip", False, "未找到属于夹具的股票 chip")
                    add("股票详情 entity-section 限量渲染正确", False, "前置 chip 缺失")
                else:
                    add("资料详情存在可点击的股票 mention-chip", True,
                        f"code={stock_code} name={stock_expected[stock_code]['name']}")
                    stock_chip.click()
                    page.wait_for_timeout(250)
                    sec_stock = page.locator(f'[data-exc="entity-section"][data-code="{stock_code}"]')
                    stock_sec_present = sec_stock.count() > 0
                    head = page.locator("#detailPane h2").first.inner_text() if page.locator("#detailPane h2").count() else ""
                    add("点击股票 chip 进入对应股票详情",
                        stock_sec_present or head == stock_expected[stock_code]["name"],
                        f"详情头部={head!r} code={stock_code}")
                    if stock_sec_present:
                        check_limit(sec_stock, stock_expected[stock_code]["mentions"], f"股票 {stock_code}")
                    page.screenshot(path=os.path.join(SHOTS, "03_stock_detail.png"), full_page=False)
                    report["shots"].append("shots/03_stock_detail.png")
                    page.evaluate("pop()")
                    page.wait_for_timeout(150)

                # ---- 概念 chip → 概念详情 entity-section（K22，28 次，展开路径） --
                concept_expected = expected["concepts"]
                concept_chip, concept_cid = None, None
                for i in range(page.locator('[data-exc="mention-chip"][data-kind="concept"]').count()):
                    chip = page.locator('[data-exc="mention-chip"][data-kind="concept"]').nth(i)
                    cid = chip.get_attribute("data-cid")
                    if cid in concept_expected:
                        concept_chip, concept_cid = chip, cid
                        break
                if concept_chip is None:
                    add("资料详情存在可点击的概念 mention-chip", False, "未找到属于夹具的概念 chip")
                    add("概念详情 entity-section 限量渲染正确", False, "前置 chip 缺失")
                else:
                    add("资料详情存在可点击的概念 mention-chip", True,
                        f"cid={concept_cid} name={concept_expected[concept_cid]['name']}")
                    concept_chip.click()
                    page.wait_for_timeout(250)
                    sec_concept = page.locator(f'[data-exc="entity-section"][data-cid="{concept_cid}"]')
                    concept_sec_present = sec_concept.count() > 0
                    head = page.locator("#detailPane h2").first.inner_text() if page.locator("#detailPane h2").count() else ""
                    add("点击概念 chip 进入对应概念详情",
                        concept_sec_present or head == concept_expected[concept_cid]["name"],
                        f"详情头部={head!r} cid={concept_cid}")
                    if concept_sec_present:
                        check_limit(sec_concept, concept_expected[concept_cid]["mentions"], f"概念 {concept_cid}")
                    page.screenshot(path=os.path.join(SHOTS, "04_concept_detail.png"), full_page=False)
                    report["shots"].append("shots/04_concept_detail.png")
                    page.evaluate("pop()")
                    page.wait_for_timeout(150)

                # ---- 资料 12：25 条摘录（展开路径） --------------------------
                nid12 = 12
                open_note(nid12)
                sec12 = page.locator(f'[data-exc="note-section"][data-nid="{nid12}"]')
                if sec12.count() > 0:
                    check_limit(sec12, expected["notes"][str(nid12)]["excerpts"], "资料 12")
                else:
                    add("资料 12 出现 note-section", False, "note-section 缺失")
                page.screenshot(path=os.path.join(SHOTS, "05_note12.png"), full_page=False)
                report["shots"].append("shots/05_note12.png")

                # ---- 点击 excerpt-row：进入资料详情或打开摘录弹层 -------------
                row1 = page.locator('[data-exc="note-section"] [data-exc="excerpt-row"]').first
                if row1.count() == 0:
                    add("点击 excerpt-row 可打开摘录弹层或进入资料详情", False, "note-section 内没有 excerpt-row")
                else:
                    row1.click()
                    page.wait_for_timeout(250)
                    sheet = page.locator('[data-exc="excerpt-sheet"]')
                    in_sheet = page.locator("#sheetHost [data-exc='excerpt-sheet']").count() > 0
                    add("点击 excerpt-row 可打开摘录弹层或进入资料详情",
                        sheet.count() > 0 or in_sheet,
                        f"excerpt-sheet 出现={sheet.count() > 0 or in_sheet}")
                    if sheet.count() > 0 or in_sheet:
                        page.screenshot(path=os.path.join(SHOTS, "06_sheet.png"), full_page=False)
                        report["shots"].append("shots/06_sheet.png")
                        page.evaluate("window.__back && window.__back()")
                        page.wait_for_timeout(150)

                # ---- 对照：无摘录的资料不渲染 note-section -------------------
                open_note(13)
                sec13 = page.locator('[data-exc="note-section"][data-nid="13"]')
                add("无摘录的资料不渲染 note-section", sec13.count() == 0,
                    f"note-section 数量={sec13.count()}")

            else:
                # ---- --real：摘录最多的资料限量 + 展开 + 耗时 ----------------
                note_counts, _, _ = normalize_snapshot(fixture)
                top_nid = max(note_counts, key=lambda k: note_counts[k])
                top_total = note_counts[top_nid]
                note_title = expected["notes"][top_nid]["title"]
                add("真实数据存在摘录最多的资料", top_total > DEFAULT_LIMIT,
                    f"nid={top_nid} 摘录={top_total} title={note_title[:30]}")

                open_ms = open_note(top_nid)
                sec_top = page.locator(f'[data-exc="note-section"][data-nid="{top_nid}"]')
                sec_present = sec_top.count() > 0
                add("真实资料出现 note-section", sec_present, f"nid={top_nid}")
                default_rows = sec_top.locator('[data-exc="excerpt-row"]').count() if sec_present else 0
                add("真实资料默认只渲染 20 条",
                    sec_present and default_rows == DEFAULT_LIMIT,
                    f"实际 {default_rows} / 期望 {DEFAULT_LIMIT}（资料 {top_nid} 共 {top_total} 条）")

                expand_ms = 0.0
                if sec_present:
                    expand = sec_top.locator('[data-exc="expand"]')
                    add("真实资料存在展开全部按钮", expand.count() > 0,
                        f"expand 数量={expand.count()}")
                    if expand.count():
                        t0 = time.perf_counter()
                        expand.first.click()
                        page.wait_for_timeout(300)
                        after_rows = sec_top.locator('[data-exc="excerpt-row"]').count()
                        expand_ms = round((time.perf_counter() - t0) * 1000, 1)
                        add("真实资料展开后渲染全部摘录", after_rows == top_total,
                            f"实际 {after_rows} / 期望 {top_total}")
                page.screenshot(path=os.path.join(SHOTS, "real_note_top.png"), full_page=False)
                report["shots"].append("shots/real_note_top.png")
                report["real"]["timings_ms"] = {"note_open": open_ms, "expand": expand_ms}
                report["real"]["top_note"] = {"nid": int(top_nid), "title": note_title,
                                              "excerpts": top_total}

            # ---- 通用：全页文本无 null/undefined/NaN；无 console 错误 --------
            leaks = text_leak()
            add("全页可见文本无 null / undefined / NaN", len(leaks) == 0,
                json.dumps(leaks, ensure_ascii=False) if leaks else "未发现字面量泄漏")
            add("页面无 console error", len(console_errors) == 0,
                json.dumps(console_errors, ensure_ascii=False) if console_errors else "无")
            add("页面无 pageerror", len(page_errors) == 0,
                json.dumps(page_errors, ensure_ascii=False) if page_errors else "无")

    except Exception as e:  # noqa: BLE001
        add("harness: 脚本执行未中断", False, f"{type(e).__name__}: {e}", "harness")
        raise
    finally:
        if browser:
            try:
                browser.close()
            except Exception:  # noqa: BLE001
                pass
        httpd.shutdown()

    harness_rec = [r for r in records if r["category"] == "harness"]
    feature_rec = [r for r in records if r["category"] == "feature"]
    report["summary"] = {
        "harness_ok": all(r["ok"] for r in harness_rec),
        "feature_pass": sum(1 for r in feature_rec if r["ok"]),
        "feature_fail": sum(1 for r in feature_rec if not r["ok"]),
        "total": len(records),
    }
    report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")

    with open(REPORT, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    with open(REPORT_LATEST, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)

    print("=" * 64)
    print(f"模式: {mode}")
    print(f"服务: {report['server']['url']}  浏览器: {report['browser'].get('launch')}")
    print(f"harness 正常: {report['summary']['harness_ok']}")
    print(f"功能断言 通过 {report['summary']['feature_pass']} / 失败 {report['summary']['feature_fail']}")
    for r in records:
        mark = "PASS" if r["ok"] else "FAIL"
        print(f"  [{mark}] ({r['category']}) {r['name']} — {r['detail'][:100]}")
    if console_errors:
        print("console errors:", console_errors)
    if page_errors:
        print("pageerrors:", page_errors)
    if report.get("real"):
        print("real:", json.dumps(report["real"], ensure_ascii=False))
    print(f"报告: {REPORT}（最新一次同时写入 {REPORT_LATEST}）")
    print(f"截图: {SHOTS}")

    sys.exit(0 if report["summary"]["harness_ok"] else 2)


if __name__ == "__main__":
    main()
