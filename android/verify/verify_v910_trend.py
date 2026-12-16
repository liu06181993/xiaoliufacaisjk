#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.10 回归：机会页「今日重点产业趋势」可点开，并能下钻到关联概念。

用 fixtures_rec 的小夹具（60 KB）注入 docs，不下载全量包，几十秒跑完。

跑法：cd stockdb/android/verify && PW_PORT=8751 python3 verify_v910_trend.py
"""
import json
import os
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
FIX = ROOT / 'fixtures_rec'
OUT = ROOT / 'shots_v910'
PORT = int(os.environ.get('PW_PORT', '8751'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
VERSION = '9.14.261215'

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


INJECT_CLEAR = """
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

CLICK_TREND = """
() => {
  go('rec');
  const groups = [...document.querySelectorAll('.group')].filter((g) =>
    ((g.querySelector('.group-head') || {}).innerText || '').includes('今日重点产业趋势'));
  const g = groups[0];
  if (!g) return { found: false };
  const rows = [...g.querySelectorAll('.row')];
  if (!rows.length) return { found: true, rows: 0 };
  rows[0].click();
  return { found: true, rows: rows.length, cls: rows[0].className,
           text: (rows[0].innerText || '').slice(0, 40) };
}
"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    src = (WWW / 'app.js').read_text('utf-8')
    ok('版本号 = %s' % VERSION, "APP_VERSION = '%s'" % VERSION in src, '')
    ok('趋势行已挂 onClick', "push({ type: 'recTrend'" in src, '')

    docs = json.loads((FIX / 'docs.json').read_text('utf-8'))
    trends = (docs.get('rec') or {}).get('trends') or []
    ok('夹具含 1 条趋势', len(trends) == 1, trends[0] if trends else '')
    # 给夹具趋势补一个 cid，并同步塞入 DB.concepts，验证「下钻概念」这条路
    docs['rec']['trends'][0]['cid'] = 61
    docs['rec']['trends'][0]['hits'] = 63
    docs['rec']['trends'][0]['span_days'] = 17
    docs['rec']['trends'][0]['kinds'] = ['reports', 'news', 'events']

    httpd = serve()
    from playwright.sync_api import sync_playwright
    errs = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True,
                                  has_touch=True, device_scale_factor=2)
        page = ctx.new_page()
        page.set_default_timeout(60000)
        page.on('pageerror', lambda e: errs.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.evaluate(INJECT_CLEAR)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)

        page.evaluate("""(docs) => {
          State.filters.rec = { runId: null };
          DB.concepts.set(61, { id: 61, name: '具身智能', level: 1 });
          mergeDocs(docs); render();
        }""", docs)
        page.wait_for_timeout(700)

        clicked = page.evaluate(CLICK_TREND)
        ok('趋势卡片有可点行', clicked.get('found') and clicked.get('rows', 0) > 0, clicked)
        page.wait_for_timeout(700)

        pain = page.evaluate("() => (document.querySelector('#detailPane') || document.body).innerText")
        top = page.evaluate("() => (State.stack.slice(-1)[0] || {}).type")
        ok('点开后进入趋势详情', top == 'recTrend', top)
        ok('详情含趋势概况', '趋势概况' in pain, pain[:100].replace('\n', ' | '))
        ok('详情含来源构成/影响路径/持续性', all(k in pain for k in ('来源构成', '影响路径', '持续性判断')), '')
        ok('详情含证据条数与统计窗口', ('63 条' in pain) and ('近 17 天' in pain), '')
        ok('详情含关联概念', '具身智能' in pain and '概念编号 61' in pain, '')
        ok('详情写明口径（不是上涨概率）', '不是上涨概率' in pain, '')

        page.evaluate("""() => {
          const r = [...document.querySelectorAll('#detailPane .row')]
            .find((x) => /概念编号/.test(x.innerText || ''));
          if (r) r.click();
        }""")
        page.wait_for_timeout(900)
        nav = page.evaluate("() => ({ top: (State.stack.slice(-1)[0] || {}).type })")
        ok('关联概念可继续下钻', nav.get('top') == 'concept', nav)

        # 返回后仍能再次点开（栈与渲染无残留）
        page.evaluate("() => { State.stack = []; go('rec'); }")
        page.wait_for_timeout(600)
        again = page.evaluate(CLICK_TREND)
        ok('返回后可再次点开', again.get('rows', 0) > 0, again)

        ok('无 pageerror', not errs, errs[:2])
        page.screenshot(path=str(OUT / 'trend_detail.png'))
        browser.close()
    httpd.shutdown()

    passed = sum(1 for r in results if r['ok'])
    print('\n%d/%d 通过' % (passed, len(results)))
    (ROOT / 'report_v910_trend.json').write_text(
        json.dumps({'passed': passed, 'total': len(results), 'items': results}, ensure_ascii=False, indent=1), 'utf-8')
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())