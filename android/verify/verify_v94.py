#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.4 冒烟回归：概念成分修复（真 Chromium + 真 IndexedDB + 真全量包）。

跑法：cd stockdb/android/verify && PW_PORT=8694 python3 verify_v94.py
"""
import json
import os
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
DATA = ROOT.parent.parent / 'sync' / 'mobile'
PKG = DATA / 'offline' / 'full.ndjson.gz'
OUT = ROOT / 'shots_v94'
REPORT = ROOT / 'report_v94.json'
PORT = int(os.environ.get('PW_PORT', '8694'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
VERSION = '9.4.261211'

results = []


def ok(name, passed, detail=''):
    results.append({'name': name, 'ok': bool(passed), 'detail': str(detail)[:400]})
    print(('  PASS  ' if passed else '  FAIL  ') + name + (('  - ' + str(detail)[:260]) if detail else ''))
    return passed


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(WWW), **k)

    def log_message(self, *a):
        pass


def serve():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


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


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if not PKG.exists():
        raise SystemExit('缺少全量包：%s' % PKG)
    kernel = json.loads((DATA / 'kernel.json').read_text('utf-8'))
    counts = kernel['meta']['counts']
    cname = {c['id']: c['name'] for c in kernel['concepts']}

    src = (WWW / 'app.js').read_text('utf-8')
    ok('版本号 = %s' % VERSION, "APP_VERSION = '%s'" % VERSION in src, '')
    ok('DEFAULT_SYNC 指向本版 kernel', 'yPTeDvZG5S' in src, '')
    ok('列表零成分概念文案 = 关联不足', '关联不足' in src, '')

    httpd = serve()
    from playwright.sync_api import sync_playwright
    console_errors, page_errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True,
                                  has_touch=True, device_scale_factor=2)
        page = ctx.new_page()
        page.set_default_timeout(30000)
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: page_errors.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.evaluate(INJECT)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_timeout(400)

        page.set_input_files('#fileInput', str(PKG))
        page.wait_for_timeout(1500)
        for _ in range(80):
            u = page.evaluate("""async () => {
              const cached = await countShardCache();
              return { hash: DB.meta && DB.meta.hash, cached, concepts: DB.concepts.size,
                       links: DB.links.length };
            }""")
            if u['cached'] >= 47:
                break
            page.wait_for_timeout(500)
        page.wait_for_timeout(2500)

        ok('导入后 hash 与导出一致', u['hash'] == kernel['meta']['hash'], u)
        ok('47 片全部落盘', u['cached'] >= 47, u)
        ok('概念数 = 505', u['concepts'] == counts['concepts'], u)

        # 概念列表：电子布 / MLCC概念 / 东南亚数据中心
        page.evaluate("() => go('concepts')")
        page.wait_for_timeout(800)
        for cname_, expect in (('电子布', '只'), ('MLCC概念', '只'), ('东南亚数据中心', '关联不足')):
            page.fill('#conceptsInput', cname_)
            page.wait_for_timeout(400)
            r = page.evaluate("""() => {
              const rows = [...document.querySelectorAll('#listPane .content .row')];
              return rows.length ? rows[0].innerText.replace(/\\n/g, ' | ') : null;
            }""")
            ok('概念列表「%s」显示 %s' % (cname_, expect), bool(r) and expect in r, r)
        page.fill('#conceptsInput', '')
        page.wait_for_timeout(300)

        # 打开 MLCC概念 详情：成分股数 = 40
        page.evaluate("""() => { const c = DB.concepts.get(408); push({type:'concept', id: 408}); }""")
        page.wait_for_timeout(1500)
        txt = page.evaluate("() => document.querySelector('#detailPane') ? document.querySelector('#detailPane').innerText : document.body.innerText")
        ok('MLCC概念 详情页有股票行', 'MLCC' in txt and ('只' in txt), txt[:160])
        page.screenshot(path=str(OUT / 'concept_mlcc.png'), full_page=False)

        # 元器件 详情（原 2 只 → 40 只）
        page.evaluate("() => { push({type:'concept', id: 446}); }")
        page.wait_for_timeout(1500)
        n446 = page.evaluate("() => (DB.links || []).filter(l => l.cid === 446).length")
        ok('元器件 成分股 > 20 只', n446 > 20, n446)
        page.screenshot(path=str(OUT / 'concept_yuanqijian.png'))

        ok('无 console error', not console_errors, console_errors[:3])
        ok('无 pageerror', not page_errors, page_errors[:3])
        browser.close()
    httpd.shutdown()
    REPORT.write_text(json.dumps({'version': VERSION, 'hash': kernel['meta']['hash'],
                                  'counts': counts, 'results': results},
                                 ensure_ascii=False, indent=1), 'utf-8')
    bad = [r for r in results if not r['ok']]
    print('\n%d/%d 通过' % (len(results) - len(bad), len(results)))
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
