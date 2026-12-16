#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""线上真实同步 + 机会页当日数据核验（无手机时替代真机的那一跳）。

跑法：cd stockdb/android/verify && PW_PORT=8791 python3 verify_live_rec.py
"""
import json
import os
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
PORT = int(os.environ.get('PW_PORT', '8791'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
OUT = ROOT / 'shots_live'

results = []


def ok(name, passed, detail=''):
    results.append({'name': name, 'ok': bool(passed), 'detail': str(detail)[:400]})
    print(('  PASS  ' if passed else '  FAIL  ') + name + (('  - ' + str(detail)[:300]) if detail else ''))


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


CLEAR = """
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
    httpd = serve()
    from playwright.sync_api import sync_playwright
    errs = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True,
                                  has_touch=True, device_scale_factor=2)
        page = ctx.new_page()
        page.set_default_timeout(180000)
        page.on('pageerror', lambda e: errs.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.evaluate(CLEAR)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)

        page.evaluate("() => startSync(State.settings.syncUrl)")
        for _ in range(200):
            st = page.evaluate("""() => ({ running: Sync.running, hash: DB.meta && DB.meta.hash,
                err: Sync.error, notes: DB.notes.size, cached: (Sync.result || {}).cached })""")
            if not st['running'] and (st['hash'] or st['err']):
                break
            page.wait_for_timeout(1000)
        page.wait_for_timeout(1500)
        st = page.evaluate("""() => ({ running: Sync.running, hash: DB.meta && DB.meta.hash, err: Sync.error,
            notes: DB.notes.size, reports: DB.reports.size, recRun: ((DB.rec || {}).meta || {}).run_date,
            recItems: ((DB.rec || {}).items || []).length, trends: ((DB.rec || {}).trends || []).length })""")
        ok('线上同步成功', not st['err'] and bool(st['hash']), st)
        ok('数据版本为 2026-12-15 批次', st['hash'] == 'cd6eb859f8fb', st['hash'])
        ok('研报数 >= 1000', (st['reports'] or 0) >= 1000, st['reports'])
        ok('推荐批次日期 = 2026-12-15', st['recRun'] == '2026-12-15', st['recRun'])
        ok('推荐条目与趋势已下发', st['recItems'] > 0 and st['trends'] > 0,
           {'items': st['recItems'], 'trends': st['trends']})

        page.evaluate("() => go('rec')")
        page.wait_for_timeout(1500)
        txt = page.evaluate("() => document.querySelector('#listPane').innerText")
        ok('机会页显示 2026-12-15', '2026-12-15' in txt, txt[:80].replace('\n', ' | '))
        ok('机会页含八节标题', all(k in txt for k in ('市场环境', '今日重点产业趋势', '推荐股票', '观察名单', '风险名单')),
           '')
        # 点开第一条推荐股票
        opened = page.evaluate("""() => {
          const rows = [...document.querySelectorAll('#listPane .row.tap')];
          const hit = rows.find((r) => /合百集团|学大教育/.test(r.innerText || ''));
          if (hit) { hit.click(); return (hit.innerText || '').slice(0, 30); }
          return '';
        }""")
        page.wait_for_timeout(1200)
        det = page.evaluate("() => (document.querySelector('#detailPane') || document.body).innerText")
        ok('可点开推荐股票详情', bool(opened) and '评分明细' in det and ('支持证据' in det or '反对证据' in det), det[:200].replace('\n',' | '))

        # 机会页最上方：银行股息分析入口卡
        page.evaluate("() => go('rec')")
        page.wait_for_timeout(800)
        ent = page.evaluate("""() => {
          const pane = document.querySelector('#listPane');
          const first = pane && pane.querySelector('.bd-entry');
          const firstCard = pane && pane.firstElementChild && pane.firstElementChild.contains ? pane.firstElementChild.contains(first) : false;
          return { has: !!first, text: first ? first.innerText.split(String.fromCharCode(10)).join(' | ') : '', first: firstCard };
        }""")
        ok('机会页顶部有银行股息分析入口卡', ent['has'] and '银行股息分析' in ent['text'] and '42 家' in ent['text'], ent)
        nch = page.evaluate("""() => {
          const pane = document.querySelector('#listPane');
          const txt = pane ? pane.innerText : '';
          return { chips: pane ? pane.querySelectorAll('.chips').length : -1,
                   chipTexts: pane ? [...pane.querySelectorAll('.chip')].map((x) => x.innerText) : [],
                   old: /2026-12-1[1-4] v\\d/.test(txt) };
        }""")
        ok('机会页已无批次切换卡片（只显示最新批次）', nch['chips'] == 0 and not nch['chipTexts'] and not nch['old'], nch)
        if ent['has']:
            page.evaluate("() => document.querySelector('#listPane .bd-entry').click()")
            page.wait_for_timeout(1200)
            bd = page.evaluate("""() => {
              const p = document.querySelector('#detailPane');
              const txt = p ? p.innerText : '';
              const rows = [...(p ? p.querySelectorAll('.group .row') : [])].filter((r) => /\\d{6}\\.S[ZH]/.test(r.innerText)).length;
              return { top: (State.stack.slice(-1)[0] || {}).type, txt: txt.slice(0, 300), rows,
                       svgs: p ? p.querySelectorAll('.bd-chart svg').length : 0,
                       sumCard: txt.includes('全市场汇总折线图') };
            }""")
            ok('入口卡可进入银行股息分析页', bd['top'] == 'bankDiv' and bd['sumCard'] and bd['rows'] == 42 and bd['svgs'] >= 1,
               {'top': bd['top'], 'rows': bd['rows'], 'svgs': bd['svgs'], 'sumCard': bd['sumCard'], 'txt': bd['txt'][:100]})
            page.evaluate("() => go('rec')")
            page.wait_for_timeout(600)

        ok('无 pageerror', not errs, errs[:2])
        page.evaluate("() => go('rec')")
        page.wait_for_timeout(800)
        page.screenshot(path=str(OUT / 'rec_20261215.png'), full_page=False)
        browser.close()
    httpd.shutdown()

    passed = sum(1 for r in results if r['ok'])
    print('\n%d/%d 通过' % (passed, len(results)))
    (ROOT / 'report_live_rec.json').write_text(
        json.dumps({'passed': passed, 'total': len(results), 'items': results}, ensure_ascii=False, indent=1), 'utf-8')
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())