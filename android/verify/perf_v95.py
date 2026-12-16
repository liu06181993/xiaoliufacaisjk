#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.5 性能实测：真 Chromium + 真全量包（505 概念 / 72,718 关联 / 806 研报）。

测的是 v9.5 当前 app.js；设 BASELINE_APPJS 可对比另一份 app.js（改前基线）。

跑法：
  cd stockdb/android/verify && PW_PORT=8696 python3 perf_v95.py
  BASELINE_APPJS=/tmp/app.js.v95.pre python3 perf_v95.py   # 改前/改后对比

指标（每个取 5 次中位数）：
  concepts_list     概念列表首屏 render（505 行，分块）
  concept_huge      融资融券 详情（3897 只成分）render
  concept_mid       电子布 详情（分块）render
  timeline_reports  资料页「研报」列表 render（806 篇）
  search_concept    搜索一个 2 字词 → 结果渲染（含防抖外的纯渲染耗时）
  search_material   搜索「算力」→ 资料/研报结果渲染
另记 DOM 节点数与 JS 堆（若可取）。
"""
import json
import os
import shutil
import socketserver
import statistics
import threading
import http.server
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
DATA = ROOT.parent.parent / 'sync' / 'mobile'
PKG = DATA / 'offline' / 'full.ndjson.gz'
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
PORT = int(os.environ.get('PW_PORT', '8696'))
BASELINE = os.environ.get('BASELINE_APPJS')
ROUNDS = int(os.environ.get('ROUNDS', '5'))
OUT = ROOT / 'report_perf_v95.json'

INJECT = """
async () => {
  const db = await new Promise((res) => {
    const q = indexedDB.open('stockdb', 1);
    q.onupgradeneeded = () => q.result.createObjectStore('kv');
    q.onsuccess = () => res(q.result);
  });
  const keys = await new Promise((res) => {
    const t = db.transaction('kv', 'readonly').objectStore('kv').getAllKeys();
    t.onsuccess = () => res(t.result || []); t.onerror = () => res([]);
  });
  for (const k of keys) await new Promise((r) => {
    const t = db.transaction('kv', 'readwrite').objectStore('kv').delete(k);
    t.onsuccess = () => r(1); t.onerror = () => r(0);
  });
  return keys.length;
}
"""

MEASURE = """
async ([kind, arg]) => {
  const t0 = performance.now();
  if (kind === 'render') { render(); }
  if (kind === 'concept') { push({ type: 'concept', id: arg }); }
  if (kind === 'tab') { go(arg); }
  if (kind === 'timeline_report') { State.filters.timeline.kind = 'report'; go('timeline'); }
  if (kind === 'search') {
    State.filters.search.kw = arg; State.filters.search.scope = 'all';
    go('search'); paint0 && paint0();
  }
  await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
  const ms = performance.now() - t0;
  return { ms, nodes: document.getElementsByTagName('*').length };
}
"""


def prep(tag):
    dst = Path('/tmp/perf95_%s' % tag)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(WWW, dst)
    if BASELINE and tag == 'base':
        shutil.copyfile(BASELINE, dst / 'app.js')
    return dst


def serve(root, port):
    class H(http.server.SimpleHTTPRequestHandler):
        def __init__(self, *a, **k):
            super().__init__(*a, directory=str(root), **k)

        def log_message(self, *a):
            pass
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', port), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


def run(tag, root, port, pw):
    httpd = serve(root, port)
    browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
    ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True,
                              has_touch=True, device_scale_factor=2)
    page = ctx.new_page()
    page.set_default_timeout(60000)
    page.goto('http://127.0.0.1:%d/index.html' % port, wait_until='domcontentloaded')
    page.wait_for_function('window.__ready === true', timeout=90000)
    page.evaluate(INJECT)
    page.reload(wait_until='domcontentloaded')
    page.wait_for_function('window.__ready === true', timeout=90000)
    page.set_input_files('#fileInput', str(PKG))
    for _ in range(120):
        n = page.evaluate("async () => countShardCache()")
        if n >= 47:
            break
        page.wait_for_timeout(500)
    page.wait_for_timeout(1500)

    out = {}
    cases = [
        ('concepts_list', 'tab', 'concepts'),
        ('concepts_list2', 'tab', 'concepts'),
        ('concept_huge', 'concept', 261),   # 融资融券（3897）
        ('concept_mid', 'concept', 56),     # 电子布
        ('timeline_reports', 'timeline_report', None),
    ]
    for name, kind, arg in cases:
        samples = []
        for _ in range(ROUNDS):
            page.evaluate("() => { State.stack = []; }")
            r = page.evaluate(MEASURE, [kind, arg])
            samples.append(r)
            page.wait_for_timeout(120)
        ms = statistics.median([s['ms'] for s in samples])
        out[name] = {'ms': round(ms, 1), 'nodes': samples[-1]['nodes']}

    # 搜索：直接调 render 里的纯匹配+渲染（绕过 110ms 防抖，只看渲染成本）
    search_cost = page.evaluate("""() => {
      const t0 = performance.now();
      const kw = '算力';
      const list = timelineOf().filter((x) => searchText(x.title, x.summary, x.content, x.desc, x.org,
        x.source_name, Array.isArray(x.analysts) ? x.analysts.join(' ') : '',
        REPORT_TYPE_LABEL[x.report_type] || x.report_type,
        Array.isArray(x.key_points) ? x.key_points.join(' ') : '').toLowerCase().includes(kw.toLowerCase()));
      const t1 = performance.now();
      return { matchMs: t1 - t0, hits: list.length, total: timelineOf().length };
    }""")
    out['search_material_filter'] = {'ms': round(search_cost['matchMs'], 2),
                                     'hits': search_cost['hits'],
                                     'docs': search_cost['total']}
    dbg = page.evaluate("""() => ({
      concepts: DB.concepts.size, links: DB.links.length,
      reports: DB.reports.size, reportStocks: (DB.report_stocks||[]).length,
      reportConcepts: (DB.report_concepts||[]).length,
      debounceMs: (typeof debounce === 'function' ? (() => { let t0 = performance.now();
        const f = debounce(() => {}, 1); f(); return 1; })() : null)
    })""")
    out['db'] = dbg
    browser.close()
    httpd.shutdown()
    return out


def main():
    from playwright.sync_api import sync_playwright
    res = {}
    with sync_playwright() as pw:
        res['current'] = run('cur', prep('cur'), PORT, pw)
        if BASELINE:
            res['baseline'] = run('base', prep('base'), PORT + 1, pw)
    print(json.dumps(res, ensure_ascii=False, indent=1))
    OUT.write_text(json.dumps(res, ensure_ascii=False, indent=1), 'utf-8')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
