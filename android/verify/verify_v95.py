#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.5 冒烟回归：研报↔概念证据化关联 + 资料页分块 + 导入护栏 + 预测口径标注。

跑法：cd stockdb/android/verify && PW_PORT=8699 python3 verify_v95.py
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
OUT = ROOT / 'shots_v95'
REPORT = ROOT / 'report_v95.json'
PORT = int(os.environ.get('PW_PORT', '8699'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
VERSION = '9.15.261216'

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

    src = (WWW / 'app.js').read_text('utf-8')
    ok('版本号 = %s' % VERSION, "APP_VERSION = '%s'" % VERSION in src, '')
    ok('内置兜底 kernel 指向本轮已校验地址', 'gDUPe23cRL' in src, '')
    ok('导入护栏常量存在', 'MAX_IMPORT_BYTES' in src and 'MAX_IMPORT_LINES' in src, '')
    ok('资料页分块（继续加载）', '继续加载（还有' in src, '')

    httpd = serve()
    from playwright.sync_api import sync_playwright
    console_errors, page_errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True,
                                  has_touch=True, device_scale_factor=2)
        page = ctx.new_page()
        page.set_default_timeout(60000)
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: page_errors.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.evaluate(INJECT)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.wait_for_timeout(400)

        page.set_input_files('#fileInput', str(PKG))
        page.wait_for_timeout(1500)
        u = {}
        for _ in range(120):
            u = page.evaluate("""async () => {
              const cached = await countShardCache();
              return { hash: DB.meta && DB.meta.hash, cached, concepts: DB.concepts.size,
                       links: DB.links.length, reports: DB.reports.size,
                       rc: (DB.report_concepts || []).length };
            }""")
            if u.get('cached', 0) >= 47:
                break
            page.wait_for_timeout(500)
        page.wait_for_timeout(2500)

        ok('导入后 hash 与导出一致', u.get('hash') == kernel['meta']['hash'], u.get('hash'))
        ok('47 片全部落盘', u.get('cached', 0) >= 47, u.get('cached'))
        ok('概念数 = %s' % counts['concepts'], u.get('concepts') == counts['concepts'], u.get('concepts'))
        ok('研报数 = %s' % counts['reports'], u.get('reports') == counts['reports'], u.get('reports'))
        ok('研报↔概念关联 = %s' % counts['report_concepts'],
           u.get('rc') == counts['report_concepts'], u.get('rc'))

        # 1) 关联带证据：取一条 rid=4 的概念行
        ev = page.evaluate("""() => (DB.report_concepts || []).filter((r) => String(r.rid) === '4')
            .map((r) => ({ cid: r.cid, ev: r.evidence, loc: r.locator, term: r.matched_term,
                           conf: r.confidence, st: r.review_status }))""")
        ok('关联行带证据/位置/置信度', bool(ev) and all(x['ev'] and x['loc'] for x in ev), ev[:2])
        ok('关联位置形如 title[a:b]', bool(ev) and all(str(x['loc']).startswith('title[') for x in ev), ev[:1])

        # 2) 概念页 → 研报（cid=61 有 54 篇）
        page.evaluate("() => { State.stack = []; push({ type: 'concept', id: 61 }); }")
        page.wait_for_timeout(1200)
        tabs = page.evaluate("""() => [...document.querySelectorAll('#detailPane .segbar button')].map((b) => b.innerText)""")
        ok('概念详情有「研报/时间线」入口', any('研报' in t or '时间线' in t for t in tabs), tabs)
        page.evaluate("""() => {
          const b = [...document.querySelectorAll('#detailPane .segbar button')].find((x) => x.innerText.includes('时间线'));
          if (b) b.click();
        }""")
        page.wait_for_timeout(1000)
        nrep = page.evaluate("() => (DB.report_concepts || []).filter((r) => Number(r.cid) === 61).length")
        txt = page.evaluate("() => document.querySelector('#detailPane').innerText")
        ok('概念页能看到研报条目', nrep > 0 and ('研报' in txt), {'links': nrep})
        page.screenshot(path=str(OUT / 'concept_reports.png'))

        # 3) 研报详情：相关概念带命中依据与审核状态
        page.evaluate("() => { State.stack = []; push({ type: 'report', id: '4' }); }")
        page.wait_for_timeout(1200)
        txt = page.evaluate("() => document.querySelector('#detailPane').innerText")
        ok('研报详情显示相关概念', '相关概念' in txt, txt[:120])
        ok('研报详情显示命中依据/位置', ('title[' in txt) or ('置信' in txt), txt[:200])
        page.screenshot(path=str(OUT / 'report_detail.png'))

        # 4) 资料页「研报」：首屏分块 + 券商/时间筛选
        page.evaluate("() => { State.stack = []; State.filters.timeline.kind = 'report'; go('timeline'); }")
        page.wait_for_timeout(1200)
        rows = page.evaluate("() => document.querySelectorAll('#timelineInput') ? document.querySelectorAll('.content .row').length : 0")
        more = page.evaluate("() => [...document.querySelectorAll('button')].some((b) => b.innerText.includes('继续加载'))")
        chipsTxt = page.evaluate("() => [...document.querySelectorAll('.chip')].map((c) => c.innerText).join('|')")
        ok('研报列表首屏 ≤ 60 行', rows > 0 and rows <= 60, rows)
        ok('研报列表有「继续加载」', more, more)
        ok('研报筛选有券商/时间', ('全部券商' in chipsTxt) and ('近 7 天' in chipsTxt), chipsTxt[:120])
        page.screenshot(path=str(OUT / 'reports_list.png'))

        # 5) 搜索：研报可被搜到
        page.evaluate("""() => { State.filters.search.kw = '算力'; State.filters.search.scope = 'material'; go('search'); }""")
        page.wait_for_timeout(900)
        st = page.evaluate("""() => ({ txt: document.body.innerText.slice(0, 400),
            hits: timelineOf().filter((x) => searchText(x.title, x.org).toLowerCase().includes('算力')).length })""")
        ok('搜索「算力」能命中研报/资料', st['hits'] > 0, st['hits'])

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
