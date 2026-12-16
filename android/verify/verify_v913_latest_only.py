#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.13 回归：机会页去掉「2026-12-15 v1 / 12-14 v1 / 12-11 v8」批次切换卡片，只显示最新批次。

场景：
  1) 源码：VIEWS.rec 里不再有批次切换 chips，也不再有「该批次明细未随本次同步下发」空态；
     APP_VERSION = 9.14.261215，build.gradle versionCode 51 / versionName 9.14.261215；
  2) 夹具含 2 个批次（id 12 最新、11 历史）时，机会页不出现任何 .chips，文本里没有历史批次标签；
  3) 即使 State.filters.rec 残留了历史批次 id（旧状态），页面仍只显示最新批次，不出现「明细未下发」；
  4) 银行股息入口卡仍是第一块；结论卡、副标题、底部批次信息折叠块都还在；
  5) 无 pageerror。

夹具：fixtures_rec/kernel.json + fixtures_rec/docs.json；bank_div 段取导出包 sync/mobile/docs.json 的真实数据。

跑法：cd stockdb/android/verify && PW_PORT=8758 python3 verify_v913_latest_only.py
"""
import json
import os
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STOCKDB = ROOT.parents[1]
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
FIX = ROOT / 'fixtures_rec'
OUT = ROOT / 'shots_v913'
PORT = int(os.environ.get('PW_PORT', '8758'))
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


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    src = (WWW / 'app.js').read_text('utf-8')
    gradle = (ROOT.parent / 'app' / 'build.gradle').read_text('utf-8')
    ok('版本号 = %s' % VERSION, "APP_VERSION = '%s'" % VERSION in src, '')
    ok('build.gradle versionCode 51 / versionName 9.14.261215',
       'versionCode 51' in gradle and 'versionName "9.14.261215"' in gradle, '')

    # 机会页渲染函数体（VIEWS.rec = () => { ... } 到函数结束「return wrap;\n};」）
    i = src.index('VIEWS.rec = () => {')
    j = src.index('return wrap;\n};', i)
    body = src[i:j]
    ok('VIEWS.rec 已无批次切换 chips', 'runs.map' not in body and "class: 'chips'" not in body,
       body.count('chips'))
    ok('VIEWS.rec 已无「明细未随同步下发」空态', '该批次明细未随本次同步下发' not in body, '')
    ok('VIEWS.rec 不再读 State.filters.rec', 'filters.rec' not in body, '')

    docs = json.loads((FIX / 'docs.json').read_text('utf-8'))
    live_docs = json.loads((STOCKDB / 'sync' / 'mobile' / 'docs.json').read_text('utf-8'))
    bd = live_docs.get('bank_div')
    ok('导出包含 bank_div 段', bool(bd) and len(bd.get('banks', [])) == 42, '')
    if bd:
        docs['bank_div'] = bd
    meta = (docs.get('rec') or {}).get('meta') or {}
    runs = meta.get('runs') or []
    latest_id = meta.get('latest_run_id')
    ok('夹具含多个批次（可验证切换卡片确实该消失）', len(runs) >= 2 and latest_id is not None, len(runs))
    old_runs = [r for r in runs if str(r.get('id')) != str(latest_id)]
    old_labels = ['%s v%s' % (r.get('run_date'), r.get('version')) for r in old_runs]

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

        def probe():
            return page.evaluate("""() => {
              const pane = document.querySelector('#listPane');
              const c = pane && pane.querySelector('.content');
              const first = c && c.firstElementChild;
              const txt = pane ? pane.innerText : '';
              const sub = (document.querySelector('#listPane .large-title p') || {}).innerText || '';
              return {
                chips: pane ? pane.querySelectorAll('.chips').length : -1,
                chipTexts: pane ? [...pane.querySelectorAll('.chip')].map((x) => x.innerText) : [],
                firstCls: first ? first.className : '',
                entry: !!pane.querySelector('.bd-entry'),
                sum: !!pane.querySelector('.rec-sum'),
                txt: txt,
                sub: sub,
                notSent: txt.includes('该批次明细未随本次同步下发'),
                batchFold: txt.includes('批次信息与免责声明'),
              };
            }""")

        page.evaluate("""(docs) => { State.stack = []; mergeDocs(docs); render(); go('rec'); }""", docs)
        page.wait_for_timeout(700)
        p1 = probe()
        ok('机会页无批次切换卡片', p1['chips'] == 0 and not p1['chipTexts'], {'chips': p1['chips'], 'chipTexts': p1['chipTexts']})
        ok('页面文本不含历史批次标签', all(lb not in p1['txt'] for lb in old_labels), old_labels)
        ok('银行入口卡仍是第一块', p1['entry'] and 'bd-entry' in p1['firstCls'], p1['firstCls'])
        ok('结论卡仍在', p1['sum'], '')
        ok('底部批次信息折叠块仍在', p1['batchFold'], '')
        ok('副标题为最新批次日期', meta.get('run_date', '') in p1['sub'], p1['sub'])
        page.screenshot(path=str(OUT / '01_rec_no_chips.png'), full_page=False)

        # 旧状态残留：filters.rec 里记着历史批次 id（v9.13 已不再读它）
        if old_runs:
            page.evaluate("""(rid) => { State.filters.rec = { runId: rid }; render(); go('rec'); }""", old_runs[0].get('id'))
            page.wait_for_timeout(600)
            p2 = probe()
            ok('残留旧批次 id 也只显示最新批次', p2['chips'] == 0 and not p2['notSent'] and p2['sum'],
               {'chips': p2['chips'], 'notSent': p2['notSent'], 'sub': p2['sub']})
            page.evaluate("() => { State.filters.rec = { runId: null }; }")

        # 银行入口仍可进
        page.evaluate("() => document.querySelector('#listPane .bd-entry').click()")
        page.wait_for_timeout(800)
        top = page.evaluate("() => (State.stack.slice(-1)[0] || {}).type")
        ok('银行入口卡仍可进入子页面', top == 'bankDiv', top)
        page.evaluate("() => go('rec')")
        page.wait_for_timeout(500)

        ok('无 pageerror', not errs, errs[:2])
        browser.close()
    httpd.shutdown()

    passed = sum(1 for x in results if x['ok'])
    print('\n%d/%d 通过' % (passed, len(results)))
    (ROOT / 'report_v913_latest_only.json').write_text(
        json.dumps({'passed': passed, 'total': len(results), 'items': results}, ensure_ascii=False, indent=1), 'utf-8')
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
