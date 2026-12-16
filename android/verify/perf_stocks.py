#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v8.1 股票页首屏耗时对比：v7.1 基线 app.js vs 当前 app.js。

跑法：python3 perf_stocks.py
做法：把 www 整目录复制两份，一份换回 v7.1 基线 app.js，各自起静态服务，
在同一 Chromium、同一真包（kernel+docs）、同一视口下反复切到「股票」页，
取 window.__perf.lastRenderMs（render() 自身耗时）与首屏节点数做对比。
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
BASELINE = Path(os.environ.get('BASELINE_APPJS', '/tmp/app.js.v71.baseline'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
ROUNDS = int(os.environ.get('ROUNDS', '12'))


def make_root(tag, appjs):
    dst = Path('/tmp/perf_www_%s' % tag)
    if dst.exists():
        shutil.rmtree(dst)
    shutil.copytree(WWW, dst)
    shutil.copyfile(appjs, dst / 'app.js')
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


INJECT = """
async (pl) => {
  const db = await new Promise((res) => {
    const q = indexedDB.open('stockdb', 1);
    q.onupgradeneeded = () => q.result.createObjectStore('kv');
    q.onsuccess = () => res(q.result);
  });
  const put = (k, v) => new Promise((r) => {
    const t = db.transaction('kv', 'readwrite').objectStore('kv').put(v, k);
    t.onsuccess = () => r(1); t.onerror = () => r(0);
  });
  await put('k7', pl.k); await put('d7', pl.d);
  return 1;
}
"""


def measure(pw, port, kernel, docs):
    browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
    ctx = browser.new_context(viewport={'width': 412, 'height': 915}, is_mobile=True, has_touch=True)
    page = ctx.new_page()
    page.set_default_timeout(60000)
    page.goto('http://127.0.0.1:%d/index.html' % port, wait_until='domcontentloaded')
    page.wait_for_function('window.__ready === true', timeout=60000)
    page.evaluate(INJECT, {'k': kernel, 'd': docs})
    page.reload(wait_until='domcontentloaded')
    page.wait_for_function('window.__ready === true', timeout=60000)
    page.wait_for_function('DB && DB.stocks && DB.stocks.size > 5000', timeout=60000)
    page.wait_for_timeout(1500)
    samples, nodes = [], None
    for _ in range(ROUNDS):
        ms = page.evaluate("""() => {
          go('concepts');
          const t0 = performance.now();
          go('stocks');
          return performance.now() - t0;
        }""")
        page.wait_for_timeout(180)
        samples.append(ms)
        nodes = page.evaluate('window.__perf.nodes')
    browser.close()
    return {'median_ms': round(statistics.median(samples), 1),
            'p90_ms': round(sorted(samples)[int(len(samples) * 0.9) - 1], 1),
            'min_ms': round(min(samples), 1), 'nodes': nodes, 'n': len(samples)}


def main():
    kernel = json.loads((DATA / 'kernel.json').read_text('utf-8'))
    docs = json.loads((DATA / 'docs.json').read_text('utf-8'))
    roots = {'v71': make_root('v71', BASELINE), 'v81': make_root('v81', WWW / 'app.js')}
    servers = {'v71': serve(roots['v71'], 8631), 'v81': serve(roots['v81'], 8632)}
    from playwright.sync_api import sync_playwright
    out = {}
    with sync_playwright() as pw:
        for tag, port in (('v71', 8631), ('v81', 8632)):
            out[tag] = measure(pw, port, kernel, docs)
            print('  %s  %s' % (tag, out[tag]))
    for s in servers.values():
        s.shutdown()
    out['delta_median_ms'] = round(out['v81']['median_ms'] - out['v71']['median_ms'], 1)
    out['delta_nodes'] = out['v81']['nodes'] - out['v71']['nodes']
    (ROOT / 'report_perf_v81.json').write_text(json.dumps(out, ensure_ascii=False, indent=2), 'utf-8')
    print('  差值：median %+.1f ms，节点 %+d' % (out['delta_median_ms'], out['delta_nodes']))
    print('  结论：%s' % ('未劣化' if out['delta_median_ms'] <= max(5.0, out['v71']['median_ms'] * 0.15) else '劣化，需处理'))


if __name__ == '__main__':
    main()
