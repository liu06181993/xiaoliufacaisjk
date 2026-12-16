#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v8.1 回归：取消独立行情页、指数并入股票页。

跑法：
    cd stockdb/android/verify
    PW_PORT=8641 python3 verify_v81.py

被测行为（真 Chromium + 真 IndexedDB + 真包）：
  V1  导航无「行情」Tab，5 个 Tab 可切换且各页渲染正常
  V2  股票页第一个分组是「指数 · 2026-12-10」，按实际条数渲染（不补空格）
  V3  指数区高度 ≤ 首屏三分之一，搜索框在指数区下方（首屏不被挤掉）
  V4  指数明细走弹层（开高低收 / 成交量 / 成交额），不新开页面
  V5  指数区可折叠，折叠状态落盘并在重载后保持
  V6  股票页搜索 / 市场筛选 / 排序仍生效
  V7  个股详情行情块不受影响（收盘/涨跌幅/换手/PE + 开高低/量额/市值/股息）
  V8  深色模式下指数区与弹层可读
  V9  无行情数据时股票页不留空档（指数区整块不出现）
  V10 代码层面无残留：app.js 里没有 VIEWS.market / 行情 tab / market 图标
截图：shots_v81/{stocks_expanded,stocks_collapsed,index_sheet,stock_detail,tabbar,dark}.png
"""
import json
import os
import re
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
DATA = ROOT.parent.parent / 'sync' / 'mobile'
OUT = ROOT / 'shots_v81'
REPORT = ROOT / 'report_v81.json'
PORT = int(os.environ.get('PW_PORT', '8641'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')

results = []


def ok(name, passed, detail=''):
    results.append({'name': name, 'ok': bool(passed), 'detail': str(detail)[:400]})
    print(('  PASS  ' if passed else '  FAIL  ') + name + (('  - ' + str(detail)[:300]) if detail else ''))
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
  if (pl.k) await put('k7', pl.k);
  if (pl.d) await put('d7', pl.d);
  if (pl.settings) await put('settings', pl.settings);
  return 1;
}
"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    kernel = json.loads((DATA / 'kernel.json').read_text('utf-8'))
    docs = json.loads((DATA / 'docs.json').read_text('utf-8'))
    ik = len(((docs.get('market') or {}).get('index') or {}).get('codes') or [])

    # V10 静态检查：代码里不能留行情页残骸
    src = (WWW / 'app.js').read_text('utf-8')
    css = (WWW / 'app.css').read_text('utf-8')
    leftovers = [k for k in ('VIEWS.market', "id: 'market'", "label: '行情'", "market: '<svg")
                 if k in src]
    ok('V10 代码无行情页残留（视图 / tab / 图标 / 死代码）',
       not leftovers and 'display:none' not in src.split('VIEWS.stocks')[0][-400:],
       {'leftovers': leftovers})

    httpd = serve()
    from playwright.sync_api import sync_playwright
    console_errors, page_errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 412, 'height': 915}, is_mobile=True,
                                  has_touch=True, device_scale_factor=2)
        page = ctx.new_page()
        page.set_default_timeout(30000)
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: page_errors.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.evaluate(INJECT, {'k': kernel, 'd': docs, 'settings': {'theme': 'light'}})
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_function('DB && DB.stocks && DB.stocks.size > 5000', timeout=60000)
        page.wait_for_timeout(1500)

        # V1 导航
        v1 = page.evaluate("""() => {
          const tabs = [...document.querySelectorAll('#tabbar .tab-item')].map(b => b.textContent.trim());
          const seq = [];
          for (const id of ['concepts','stocks','timeline','search','settings']) {
            go(id);
            seq.push({ id, ok: !!document.querySelector('#listPane .pane-inner'), tab: State.tab });
          }
          return { tabs, seq };
        }""")
        ok('V1 导航无「行情」Tab，5 个 Tab 均可切换并渲染',
           v1['tabs'] == ['概念', '股票', '资料', '搜索', '设置']
           and all(x['ok'] and x['tab'] == x['id'] for x in v1['seq']), v1)
        page.evaluate("() => go('concepts')")
        page.wait_for_timeout(600)
        page.screenshot(path=str(OUT / 'tabbar.png'))
        page.evaluate("() => go('stocks')")
        page.wait_for_timeout(600)

        # V2 / V3 指数区
        v2 = page.evaluate("""() => {
          const lp = document.querySelector('#listPane');
          const content = lp.querySelector('.content');
          const g = lp.querySelector('.idx-group');
          const cells = [...lp.querySelectorAll('.idx-cell')];
          const r = g ? g.getBoundingClientRect() : null;
          const sb = lp.querySelector('.searchbar');
          return {
            has: !!g, isFirst: !!g && g === content.firstElementChild,
            head: g ? g.querySelector('.group-head span').textContent : '',
            n: cells.length, names: cells.map(c => c.querySelector('.idx-name').textContent),
            h: r ? Math.round(r.height) : 0, vh: window.innerHeight,
            searchBelow: !!g && !!sb && g.compareDocumentPosition(sb) & Node.DOCUMENT_POSITION_FOLLOWING,
            rows: document.querySelectorAll('#listPane .card .row').length,
          };
        }""")
        ok('V2 指数区是股票页第一个分组，按实际条数渲染（不补空格）',
           v2['has'] and v2['isFirst'] and v2['n'] == ik
           and v2['head'] == '指数 · 2026-12-10' and v2['rows'] > 0, v2)
        ok('V3 指数区高度 ≤ 首屏三分之一，搜索框在指数区下方',
           v2['h'] > 0 and v2['h'] <= v2['vh'] / 3 and v2['searchBelow'],
           {'h': v2['h'], 'vh': v2['vh'], 'limit': round(v2['vh'] / 3)})
        page.screenshot(path=str(OUT / 'stocks_expanded.png'))

        # V4 弹层
        page.evaluate("() => document.querySelector('#listPane .idx-cell').click()")
        page.wait_for_timeout(600)
        v4 = page.evaluate("""() => {
          const s = document.querySelector('#sheetHost .sheet');
          return { has: !!s, title: s ? (s.querySelector('.title') || {}).textContent : '',
                   text: s ? s.innerText : '', stack: State.stack.length };
        }""")
        ok('V4 指数明细走弹层（开高低收/成交量/成交额），不新开页面',
           v4['has'] and '开 / 高 / 低' in v4['text'] and '成交量' in v4['text']
           and '成交额' in v4['text'] and '收盘' in v4['text'] and v4['stack'] == 0, v4)
        page.screenshot(path=str(OUT / 'index_sheet.png'))
        page.evaluate("() => document.querySelectorAll('#sheetHost .sheet-mask').forEach(m => m.remove())")
        page.wait_for_timeout(250)

        # V5 折叠 + 落盘 + 重载保持
        v5 = page.evaluate("""async () => {
          const btn = document.querySelector('#listPane .idx-group .more');
          const before = document.querySelectorAll('#listPane .idx-cell').length;
          btn.click();
          await new Promise(r => setTimeout(r, 300));
          const after = document.querySelectorAll('#listPane .idx-cell').length;
          const label = document.querySelector('#listPane .idx-group .more').textContent;
          const st = await Store.get('settings');
          const h = Math.round(document.querySelector('#listPane .idx-group').getBoundingClientRect().height);
          return { before, after, label, collapsed: st && st.idxCollapsed, h };
        }""")
        page.screenshot(path=str(OUT / 'stocks_collapsed.png'))
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_function('DB && DB.stocks && DB.stocks.size > 5000', timeout=60000)
        page.wait_for_timeout(1200)
        v5b = page.evaluate("""() => { go('stocks'); return {
          cells: document.querySelectorAll('#listPane .idx-cell').length,
          label: (document.querySelector('#listPane .idx-group .more') || {}).textContent }; }""")
        ok('V5 指数区可折叠，折叠状态落盘且重载后保持',
           v5['before'] == ik and v5['after'] == 0 and v5['collapsed'] is True
           and v5['label'] == '展开' and v5b['cells'] == 0 and v5b['label'] == '展开',
           {'fold': v5, 'afterReload': v5b})
        # 展开回来
        page.evaluate("() => document.querySelector('#listPane .idx-group .more').click()")
        page.wait_for_timeout(400)

        # V6 搜索 / 筛选 / 排序
        v6 = page.evaluate("""async () => {
          const wait = (ms) => new Promise(r => setTimeout(r, ms));
          const rows = () => [...document.querySelectorAll('#listPane .card .row')];
          const names = () => rows().map(r => (r.querySelector('.t1') || {}).textContent || '');
          const codes = () => rows().map(r => ((r.querySelector('.code') || {}).textContent || ''));
          const inp = document.querySelector('#stocksInput');
          const set = (v) => { inp.value = v; inp.dispatchEvent(new Event('input', { bubbles: true })); };
          set('浦发'); await wait(400);                 /* 搜索框有 110ms 防抖 */
          const hit = names().slice(0, 5);
          const hitCodes = codes().slice(0, 5);
          set(''); await wait(400);
          const all = rows().length;
          const allFirstCode = codes()[0];
          State.filters.stocks.mkt = 'SH'; render(); await wait(120);
          const shCodes = codes();
          const shAll = shCodes.length > 0 && shCodes.every(c => c.endsWith('.SH'));
          State.filters.stocks.mkt = 'all';
          State.filters.stocks.sort = 'name'; render(); await wait(120);
          const firstByName = names()[0];
          State.filters.stocks.sort = 'code'; render(); await wait(120);
          return { hit, hitCodes, all, allFirstCode, shN: shCodes.length, shAll,
                   firstByName, idxStill: document.querySelectorAll('#listPane .idx-cell').length };
        }""")
        ok('V6 股票页搜索 / 市场筛选 / 排序仍生效，指数区不受影响',
           any('浦发' in x for x in v6['hit']) and '600000.SH' in v6['hitCodes']
           and v6['all'] > 100 and v6['shN'] > 0 and v6['shAll']
           and v6['idxStill'] == ik, v6)

        # V7 个股详情行情块
        page.evaluate("() => push({ type: 'stock', code: '600000.SH' })")
        page.wait_for_timeout(700)
        v7 = page.evaluate("() => (document.querySelector('#detailPane') || {}).innerText || ''")
        ok('V7 个股详情行情块不变（收盘/涨跌幅/换手/PE + 开高低/量额/市值/股息）',
           all(k in v7 for k in ('收盘', '涨跌幅', '换手率', 'PE(TTM)', '开 / 高 / 低',
                                 '成交量 / 成交额', '总市值 / 流通市值', '股息率 / PB', '10.27')),
           v7[:260].replace('\n', ' | '))
        page.screenshot(path=str(OUT / 'stock_detail.png'))
        page.evaluate("() => { State.stack.length = 0; render(); }")

        # V8 深色模式
        page.evaluate("() => { State.settings.theme = 'dark'; applyTheme(); render(); }")
        page.wait_for_timeout(600)
        v8 = page.evaluate("""() => {
          const c = document.querySelector('#listPane .idx-cell');
          const cs = c ? getComputedStyle(c) : null;
          const body = getComputedStyle(document.body);
          return { theme: document.documentElement.getAttribute('data-theme'),
                   cellBg: cs ? cs.backgroundColor : '', bodyBg: body.backgroundColor,
                   cells: document.querySelectorAll('#listPane .idx-cell').length };
        }""")
        page.screenshot(path=str(OUT / 'dark.png'))
        ok('V8 深色模式下指数卡片有独立底色（不透明、可读）',
           v8['theme'] == 'dark' and v8['cells'] == ik
           and v8['cellBg'] not in ('', 'rgba(0, 0, 0, 0)', 'transparent'), v8)
        page.evaluate("() => { State.settings.theme = 'light'; applyTheme(); render(); }")

        # V9 无行情数据
        v9 = page.evaluate("""() => {
          const keep = DB.market;
          DB.market = null;
          go('stocks');
          const cells = document.querySelectorAll('#listPane .idx-cell').length;
          const groups = document.querySelectorAll('#listPane .idx-group').length;
          const first = (document.querySelector('#listPane .content').firstElementChild || {}).className || '';
          DB.market = keep;
          render();
          return { cells, groups, first };
        }""")
        ok('V9 无行情数据时指数区整块不出现，股票页不留空档',
           v9['cells'] == 0 and v9['groups'] == 0 and 'searchbar' in v9['first'], v9)

        ok('无页面脚本错误', not page_errors, page_errors[:3])
        crit = [e for e in console_errors if 'Failed to load resource' not in e]
        ok('无控制台错误（忽略资源缺失）', not crit, crit[:3])
        browser.close()
    httpd.shutdown()
    passed = sum(1 for r in results if r['ok'])
    REPORT.write_text(json.dumps({'ok': passed == len(results), 'passed': passed,
                                  'total': len(results), 'items': results},
                                 ensure_ascii=False, indent=2), 'utf-8')
    print('\n%d / %d 通过；报告 %s' % (passed, len(results), REPORT))


if __name__ == '__main__':
    main()
