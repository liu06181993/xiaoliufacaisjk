#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v6.2 真包验收：用 sync/mobile 里的**真实** kernel.json + docs.json 起动 App，
核对行情快照 / 指数 / 龙虎榜 / 个股市值在真 Chromium + 真 IndexedDB 里的渲染结果。

跑法：
    cd stockdb/android/verify
    PW_PORT=8581 python3 verify_realpkg.py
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
REPORT = ROOT / 'report_realpkg.json'
PORT = int(os.environ.get('PW_PORT', '8581'))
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


INJECT_JS = """
async (payload) => {
  const db = await new Promise((res, rej) => {
    const r = indexedDB.open('stockdb', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('kv');
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
  const put = (k, v) => new Promise((res) => {
    const t = db.transaction('kv', 'readwrite').objectStore('kv').put(v, k);
    t.onsuccess = () => res(true);
    t.onerror = () => res(false);
  });
  for (const k of Object.keys(payload)) await put(k, payload[k]);
  return true;
}
"""


def main():
    kernel = json.loads((DATA / 'kernel.json').read_text('utf-8'))
    docs = json.loads((DATA / 'docs.json').read_text('utf-8'))
    m = docs.get('market') or {}
    meta = m.get('meta') or {}
    qn = len((m.get('quote') or {}).get('rows') or [])
    ik = len((m.get('index') or {}).get('codes') or [])
    ln = len(m.get('lhb') or [])
    print('真包 hash=%s  quote_date=%s  个股 %d / 指数 %d / 龙虎榜 %d'
          % (kernel['meta']['hash'], meta.get('quote_date'), qn, ik, ln))

    httpd = serve()
    from playwright.sync_api import sync_playwright

    console_errors, page_errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 412, 'height': 915}, is_mobile=True, has_touch=True)
        page = ctx.new_page()
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: page_errors.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.evaluate(INJECT_JS, {'k7': kernel, 'd7': docs})
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_timeout(1500)

        st = page.evaluate("""async () => {
          const M = DB.market;
          const q = M && M.quoteByCode.get('600000.SH');
          const last = q && q[q.length - 1];
          return {
            hasMarket: !!M,
            quotes: M ? M.quoteByCode.size : 0,
            dates: M ? M.quoteDates.length : 0,
            date: M && M.quoteDates[0],
            idx: M ? M.indexList.length : 0,
            lhb: M ? M.lhb.length : 0,
            metaQuoteDate: M && M.meta && M.meta.quote_date,
            pufa: last ? { close: last.close, pct: last.pct, pe: last.pe, tmv: last.tmv, fmv: last.fmv } : null,
            tmvYi: last ? yiText(last.tmv) : null,
            docsSizeOk: await docsReadyLocal(DB.meta),
            stocks: DB.stocks.size,
            reports: DB.reports.size,
          };
        }""")
        print('  载入后：', json.dumps(st, ensure_ascii=False))

        ok('真包启动：股票 5585 全在、行情快照载入',
           st['hasMarket'] and st['stocks'] == 5585 and st['quotes'] == qn, st)
        ok('行情只保留一个交易日，且 meta.quote_date 与包内一致',
           st['dates'] == 1 and st['date'] == meta.get('quote_date') and st['metaQuoteDate'] == meta.get('quote_date'), st)
        ok('本地正文包可用：能解压且计数与 kernel 一致（docs_size 校验通过）', bool(st['docsSizeOk']), st)
        ok('指数 8 条 / 龙虎榜 71 条与库内一致',
           st['idx'] == ik and st['lhb'] == ln and ik == 8 and ln == 71, st)
        pf = st['pufa'] or {}
        ok('个股行情取值正确：浦发银行 10.27 / PE 6.61 / 市值 3420.51 亿',
           abs((pf.get('close') or 0) - 10.27) < 1e-9
           and abs((pf.get('pe') or 0) - 6.61) < 1e-9
           and st['tmvYi'] == '3420.51 亿', st)

        # v8.1：独立行情页已删；指数概览在股票页顶部，点开走弹层
        page.evaluate("() => { go('stocks'); }")
        page.wait_for_timeout(500)
        ix = page.evaluate("""() => {
          const lp = document.querySelector('#listPane');
          const g = lp.querySelector('.idx-group');
          const cells = [...lp.querySelectorAll('.idx-cell')];
          const content = lp.querySelector('.content');
          const rect = g ? g.getBoundingClientRect() : null;
          return {
            tabs: [...document.querySelectorAll('#tabbar .tab-item')].map(b => b.textContent.trim()),
            hasGroup: !!g,
            isFirst: !!g && g === content.firstElementChild,
            head: g ? g.querySelector('.group-head span').textContent : '',
            n: cells.length,
            names: cells.map(c => c.querySelector('.idx-name').textContent),
            h: rect ? Math.round(rect.height) : 0,
            vh: window.innerHeight,
            searchBelow: !!g && !!g.nextElementSibling && g.nextElementSibling.classList.contains('searchbar'),
          };
        }""")
        ok('导航已无「行情」Tab（5 个 Tab：概念/股票/资料/搜索/设置）',
           ix['tabs'] == ['概念', '股票', '资料', '搜索', '设置'], ix['tabs'])
        ok('指数概览是股票页第一个分组，条数与包内一致（按实际条数渲染，不补空格）',
           ix['hasGroup'] and ix['isFirst'] and ix['n'] == ik and ix['searchBelow']
           and '指数 · 2026-12-10' == ix['head'], ix)
        ok('指数区高度不超过首屏三分之一',
           ix['h'] > 0 and ix['h'] <= ix['vh'] / 3, {'h': ix['h'], 'vh': ix['vh']})

        # 指数弹层
        page.evaluate("() => document.querySelector('#listPane .idx-cell').click()")
        page.wait_for_timeout(600)
        sh = page.evaluate("""() => {
          const s = document.querySelector('#sheetHost .sheet');
          return s ? { title: (s.querySelector('.title') || {}).textContent, text: s.innerText } : null;
        }""")
        ok('指数明细走弹层：开/高/低/收 + 成交量 + 成交额',
           bool(sh) and '开 / 高 / 低' in sh['text'] and '成交量' in sh['text']
           and '成交额' in sh['text'] and '收盘' in sh['text'], (sh or {}).get('text', '')[:260].replace('\n', ' | '))
        page.evaluate("() => document.querySelectorAll('#sheetHost .sheet-mask').forEach(m => m.remove())")
        page.wait_for_timeout(200)

        # 折叠 + 折叠状态落盘
        fold = page.evaluate("""async () => {
          const btn = [...document.querySelectorAll('#listPane .idx-group .more')][0];
          const before = document.querySelectorAll('#listPane .idx-cell').length;
          btn.click();
          await new Promise(r => setTimeout(r, 300));
          const after = document.querySelectorAll('#listPane .idx-cell').length;
          const stored = await Store.get('settings');
          const label = document.querySelector('#listPane .idx-group .more').textContent;
          return { before, after, collapsed: stored && stored.idxCollapsed, label };
        }""")
        ok('指数区可折叠，折叠状态写入设置',
           fold['before'] == ik and fold['after'] == 0 and fold['collapsed'] is True and fold['label'] == '展开', fold)

        # 个股页渲染
        page.evaluate("() => { push({ type: 'stock', code: '600000.SH' }); }")
        page.wait_for_timeout(600)
        d = page.evaluate("() => (document.querySelector('#detailPane') || {}).innerText || ''")
        ok('个股页行情块：收盘 10.27 / 总市值 3420.51 亿 / 股息率显示「—」',
           '10.27' in d and '3420.51 亿' in d and '总市值 / 流通市值' in d and '—' in d,
           d[:300].replace('\n', ' | '))
        ok('无页面脚本错误', not page_errors, page_errors[:2])
        ok('无控制台错误', not [e for e in console_errors if 'favicon' not in e and '404' not in e],
           console_errors[:2])
        browser.close()
    httpd.shutdown()

    passed = sum(1 for r in results if r['ok'])
    REPORT.write_text(json.dumps({'passed': passed, 'total': len(results), 'results': results},
                                 ensure_ascii=False, indent=1), 'utf-8')
    print('\n%d / %d 通过；报告 %s' % (passed, len(results), REPORT))
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
