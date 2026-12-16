#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.2 回归：删离线缓存开关 + 数据单一入口 + 趋势核心展示 + 指数区下移 + tab 吸顶。

跑法：
    cd stockdb/android/verify
    PW_PORT=8662 python3 verify_v92.py

被测行为（真 Chromium + 真 IndexedDB + 真全量包）：
  W0  版本 9.2.261211；代码无 offlineAll / LRU_MAX 残留
  W1  设置页只保留 深色模式 / 数据同步 / 时效提醒 / 库内概览，库内概览默认折叠
  W2  展开库内概览 → 计数网格 + 数据库占用（主库/分片/其他，MB 两位）
  W3  同步弹层只有一个主入口 + 唯一次要动作（本地文件导入），无并列路径
  W4  全量包导入后 47 片全部落盘；断网打开 3 个从未打开的概念，入选理由仍可见
  W5  同 hash 二次导入零写入（不 setData、不重写分片）
  W6  概念详情显示区间（进行中/历史已结束 N 个交易日）+ 趋势核心按名次 + 行情可核弹层含起止价
  W7  股票页：搜索框在指数区上方；默认 2 格；展开全部 → 全量；折叠态回 2 格并落盘
  W8  个股详情 tab 吸顶：滚动到底仍可见；6 个 tab 可切换（3 张截图）
  W9  深色模式下吸顶条有背景与分隔线
截图：shots_v92/{settings,about_expanded,sync_sheet,concept_core,audit_sheet,stocks_two,
                stocks_all,stock_tab_top,stock_tab_mid,stock_tab_bottom,stock_tab_dark}.png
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
PKG = DATA / 'offline' / 'full.ndjson.gz'
OUT = ROOT / 'shots_v92'
REPORT = ROOT / 'report_v92.json'
PORT = int(os.environ.get('PW_PORT', '8662'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
VERSION = '9.2.261211'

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
  const keys = await new Promise((res) => {
    const t = db.transaction('kv', 'readonly').objectStore('kv').getAllKeys();
    t.onsuccess = () => res(t.result || []); t.onerror = () => res([]);
  });
  for (const k of keys) await new Promise((r) => {
    const t = db.transaction('kv', 'readwrite').objectStore('kv').delete(k);
    t.onsuccess = () => r(1); t.onerror = () => r(0);
  });
  if (pl.settings) await put('settings', pl.settings);
  return keys.length;
}
"""

USAGE = """async () => {
  const keys = await Store.keys('');
  const cached = await countShardCache();
  return { hash: DB.meta && DB.meta.hash, cached, keys: keys.length,
           usage: (await navigator.storage.estimate()).usage,
           concepts: DB.concepts.size, links: DB.links.length };
}"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    if not PKG.exists():
        raise SystemExit('缺少全量包：%s（先跑 tools/export_offline_pack.py）' % PKG)
    kernel = json.loads((DATA / 'kernel.json').read_text('utf-8'))

    # 选一个「有趋势核心 + 区间已结束」的概念、一个进行中的（若有）
    trend_cids, active_cids = [], []
    for e in (kernel.get('ths_index') or kernel.get('thsIndex') or []):
        if not e.get('trend'):
            continue
        trend_cids.append(e['cid'])
        if e.get('active') == 1:
            active_cids.append(e['cid'])
    # 哪些概念的分片里真有入选理由（basis 文本），离线开这几个才验得准
    with_basis = []
    for f in sorted((DATA / 'shards').glob('s*.json')):
        try:
            sh = json.loads(f.read_text('utf-8'))
        except (json.JSONDecodeError, OSError):
            continue
        for row in sh.get('links') or []:
            if len(row) > 3 and str(row[3] or '').strip():
                with_basis.append(row[1])
    with_basis = sorted(set(with_basis))
    cname = {c['id']: c['name'] for c in kernel['concepts']}
    cores = {c['id']: c for c in kernel['concepts']}
    pick_cid = None
    for cid in trend_cids:
        c = cores.get(cid) or {}
        if c.get('core_rule') == 'trend_top' and c.get('rally_active') == 0 and len(cores[cid].get('name') or '') > 1:
            pick_cid = cid
            break
    pick_cid = pick_cid or (trend_cids[0] if trend_cids else None)
    print('趋势核心概念数 %d，进行中 %d，样本 cid=%s (%s)'
          % (len(trend_cids), len(active_cids), pick_cid, cname.get(pick_cid)))

    src = (WWW / 'app.js').read_text('utf-8')
    ok('W0 版本号 = %s' % VERSION, "APP_VERSION = '%s'" % VERSION in src, '')
    ok('W0 代码无 offlineAll / LRU_MAX / enforceLru 残留',
       src.count('offlineAll') <= 3 and 'LRU_MAX' not in src and 'enforceLru' not in src,
       # ≤3：仅剩 boot 迁移里「旧字段抹掉」那一处（注释 1 + 判断 1 + delete 1）
       {'offlineAll': src.count('offlineAll'), 'LRU_MAX': src.count('LRU_MAX')})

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
        page.evaluate(INJECT, {'settings': {'theme': 'light'}})
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_timeout(400)

        # ---- W3 同步弹层结构
        page.evaluate("() => go('settings')")
        page.wait_for_timeout(500)
        s1 = page.evaluate("""() => {
          const rows = [...document.querySelectorAll('#listPane .content .row')].map(r => r.innerText.replace(/\\n/g, ' | '));
          const groups = [...document.querySelectorAll('#listPane .content .group-head span')].map(x => x.textContent.trim());
          return { rows, groups, txt: document.querySelector('#listPane .content').innerText };
        }""")
        need = ['深色模式', '数据同步', '时效提醒', '库内概览']
        gone = ['离线缓存全部概念', '概念分片缓存', '导入数据文件', '离线全量包']
        ok('W1 设置页四行入口齐备、旧入口已删除',
           all(any(n in r for r in s1['rows']) for n in need)
           and all(g not in s1['txt'] for g in gone), s1['rows'])
        ok('W1 库内概览默认折叠（无计数网格）',
           '数据库占用' not in s1['txt'] and '点击展开' in s1['txt'], s1['txt'][:120])
        page.screenshot(path=str(OUT / 'settings.png'))

        page.evaluate("() => openSync()")
        page.wait_for_timeout(500)
        s3 = page.evaluate("""() => {
          const el = document.querySelector('#sheetHost .sheet');
          return { txt: el ? el.innerText : '', btns: el ? [...el.querySelectorAll('button')].map(b => b.innerText.trim()) : [] };
        }""")
        ok('W3 同步弹层：一个主入口 + 唯一次要动作（本地文件导入）',
           s3 and '后台同步' in s3['btns'] and '改用本地文件导入' in s3['btns']
           and sum(1 for b in s3['btns'] if '导入' in b) == 1, s3['btns'])
        page.screenshot(path=str(OUT / 'sync_sheet.png'))
        page.evaluate("() => closeAllSheets()")
        page.wait_for_timeout(250)

        # ---- W4 全量包导入（唯一入口的次要动作）→ 47 片全落盘
        page.set_input_files('#fileInput', str(PKG))
        page.wait_for_timeout(2000)
        for _ in range(60):
            u = page.evaluate(USAGE)
            if u['cached'] >= 47 or u['hash']:
                break
            page.wait_for_timeout(500)
        page.wait_for_timeout(4000)
        u1 = page.evaluate(USAGE)
        ok('W4 导入后 47 片全部落盘', u1['cached'] >= 47, u1)

        # ---- W2 展开库内概览（导入之后，计数与占用才有数据）
        page.evaluate("() => go('settings')")
        page.wait_for_timeout(400)
        page.evaluate("() => { State.settings.aboutCollapsed = false; render(); }")
        page.evaluate("""() => { const b=[...document.querySelectorAll('#listPane .btn')].find(x=>/统计|重新计算/.test(x.textContent)); if(b) b.click(); }""")
        def storage_mb():
            txt = page.evaluate("() => document.querySelector('#listPane').innerText")
            m = re.search(r'([\d.]+)\s*MB', txt)
            return float(m.group(1)) if m else None
        for _ in range(20):                      # 等占用算出来（最多 10s，必须 > 1MB）
            v = storage_mb()
            if v is not None and v > 1.0:
                break
            page.evaluate("""() => { const b=[...document.querySelectorAll('#listPane .btn')].find(x=>/统计|重新计算/.test(x.textContent)); if(b) b.click(); }""")
            page.wait_for_timeout(500)
        s2 = page.evaluate("""() => {
          const el = document.querySelector('#listPane .content');
          const kv = [...el.querySelectorAll('.kv')].map(x => x.innerText.replace(/\\n/g, '='));
          const row = [...el.querySelectorAll('.row')].find(x => x.innerText.indexOf('数据库占用') >= 0);
          return { kv, storage: row ? row.innerText.replace(/\\n/g, ' ') : '', txt: el.innerText };
        }""")
        kv_ok = sum(1 for x in s2['kv'] if re.search(r'\d', x))
        ok('W2 展开后计数网格有真数字', kv_ok >= 8, s2['kv'][:10])
        ok('W2 数据库占用拆成 主库/分片/其他 = 合计（MB 两位）',
           re.search(r'\d+\.\d{2}\s*MB', s2['storage']) is not None
           and '主库' in s2['storage'] and '分片' in s2['storage'] and '其他' in s2['storage']
           and ('重新计算' in s2['storage'] or '统计' in s2['storage']), s2['storage'])
        ok('W2 数据库占用是真数字（合计 > 1MB，不是 0.00）',
           float(re.search(r'(\d+\.\d{2})\s*MB', s2['storage']).group(1)) > 1.0, s2['storage'])
        page.evaluate("""() => { const r=[...document.querySelectorAll('#listPane .row')].find(x=>x.innerText.indexOf('库内概览')>=0); if(r) r.scrollIntoView({block:'start'}); }""")
        page.wait_for_timeout(300)
        page.screenshot(path=str(OUT / 'about_expanded.png'))

        # 断网后打开 3 个从未打开过的概念，入选理由必须可见
        page.evaluate("""(cids) => { State.recentCids = []; Store.set('recentCids', []); }""", trend_cids)
        ctx.set_offline(True)
        off_res = []
        off_cids = page.evaluate("""() => {
          const seen = new Map();
          for (const l of DB.links) {
            if (!l.basis || !String(l.basis).trim()) continue;
            seen.set(l.cid, (seen.get(l.cid) || 0) + 1);
          }
          return [...seen.keys()].slice(0, 3);
        }""")
        for cid in off_cids:
            page.evaluate("(cid) => { State.stack = []; push({ type: 'concept', id: cid }); }", cid)
            page.wait_for_timeout(1600)
            r = page.evaluate("""() => {
              const el = document.querySelector('#detailPane');
              const txt = el ? el.innerText : '';
              return { basis: document.querySelectorAll('#detailPane .row.basis, #detailPane .basis').length,
                       txt: txt.slice(0, 120) };
            }""")
            off_res.append({'cid': cid, 'basis': r['basis']})
        ok('W4 断网打开 3 个从未打开的概念，入选理由仍显示',
           all(x['basis'] > 0 for x in off_res), off_res)
        page.evaluate("() => { State.stack = []; render(); }")
        ctx.set_offline(False)
        page.wait_for_timeout(400)

        # ---- W5 同 hash 二次导入零写入
        page.evaluate("""() => { window.__spy = { setData: 0, persist: 0, apply: 0 }; 
          const o = { setData, applySnapshot }; 
          window.setData = function (x) { window.__spy.setData += 1; return o.setData(x); };
          const op = persistShardCache;
          window.persistShardCache = async function (a, b) { window.__spy.persist += 1; return op(a, b); }; }""")
        ua = page.evaluate(USAGE)
        page.set_input_files('#fileInput', str(PKG))
        page.wait_for_timeout(3000)
        ub = page.evaluate(USAGE)
        spy = page.evaluate('() => window.__spy')
        ok('W5 同 hash 二次导入不写库（不 setData / 不重写分片）',
           spy['setData'] == 0 and spy['persist'] == 0 and ub['hash'] == ua['hash'],
           {'spy': spy, 'hash': ub['hash']})
        ok('W5 同 hash 二次导入不增占用（≤0.05MB）',
           (ub['usage'] - ua['usage']) / 1048576 <= 0.05,
           'Δ %+.3f MB' % ((ub['usage'] - ua['usage']) / 1048576))

        # ---- W6 概念详情：区间 + 趋势核心 + 行情可核
        page.evaluate("(cid) => { State.stack = []; push({ type: 'concept', id: cid }); }", pick_cid)
        page.wait_for_timeout(1200)
        c1 = page.evaluate("""() => {
          const el = document.querySelector('#detailPane');
          const t = el.innerText;
          const rows = [...el.querySelectorAll('.card .row')].map(r => r.innerText.replace(/\\n/g, ' | ')).slice(0, 4);
          return { t, rows, rally: (el.querySelector('.rally-line') || {}).innerText || '',
                   trend: (el.innerText.match(/趋势核心 · (\\d+)/) || [])[1] || '0' };
        }""")
        ok('W6 概念详情有区间行（含「已结束 N 个交易日」或「上涨区间 +x%」）',
           ('已结束' in c1['rally'] and '个交易日' in c1['rally']) or '上涨区间 +' in c1['rally'], c1['rally'])
        ok('W6 趋势核心分组存在且按名次排序',
           int(c1['trend']) > 0 and '趋势核心' in c1['t']
           and any(x.lstrip().startswith('#1') for x in c1['rows'][:4])
           and '区间涨幅' in c1['t'], {'n': c1['trend'], 'rows': c1['rows'][:2]})
        page.screenshot(path=str(OUT / 'concept_core.png'))
        page.evaluate("() => { const b=[...document.querySelectorAll('#detailPane .iconbtn')].find(x=>x.dataset.act==='audit'); if(b) b.click(); }")
        page.wait_for_timeout(600)
        c2 = page.evaluate("""() => { const s=document.querySelector('#sheetHost .sheet'); return s ? s.innerText : ''; }""")
        ok('W6 行情可核弹层给区间起止价',
           '收盘' in c2 and '个股区间涨幅' in c2 and '核心 #' in c2, c2[:160])
        page.screenshot(path=str(OUT / 'audit_sheet.png'))
        page.evaluate("() => closeAllSheets()")
        page.evaluate("() => { State.stack = []; render(); }")
        page.wait_for_timeout(400)

        # ---- W7 股票页指数区
        page.evaluate("() => go('stocks')")
        page.wait_for_timeout(500)
        page.evaluate("""() => { const sc=document.querySelector('#listPane .scroll'); if (sc) sc.scrollTop = 0; }""")
        page.wait_for_timeout(400)
        s7 = page.evaluate("""() => {
          const lp = document.querySelector('#listPane');
          const content = lp.querySelector('.content');
          const sb = lp.querySelector('.searchbar');
          const g = lp.querySelector('.idx-group');
          const cells = [...lp.querySelectorAll('.idx-cell')];
          const r = g ? g.getBoundingClientRect() : null;
          return { cells: cells.length, names: cells.map(c => c.querySelector('.idx-name').textContent),
                   h: r ? Math.round(r.height) : 0,
                   searchFirst: !!sb && !!content && content.firstElementChild === sb,
                   idxAfterSearch: !!g && !!sb && (sb.compareDocumentPosition(g) & Node.DOCUMENT_POSITION_FOLLOWING) > 0,
                   more: (g && g.querySelector('.more') || {}).textContent || '' };
        }""")
        ok('W7 搜索框在指数区上方', s7['searchFirst'] and s7['idxAfterSearch'], s7)
        ok('W7 默认只显示 2 格（上证指数 + 深证成指），高度 ≤100px',
           s7['cells'] == 2 and '上证指数' in (s7['names'][0] + s7['names'][1])
           and '深证成指' in (s7['names'][0] + s7['names'][1]) and s7['h'] <= 100,
           {'cells': s7['cells'], 'names': s7['names'], 'h': s7['h']})
        ok('W7 折叠行有「展开全部 N 个」', '展开全部' in s7['more'], s7['more'])
        page.screenshot(path=str(OUT / 'stocks_two.png'))
        page.evaluate("() => document.querySelector('#listPane .idx-group .more').click()")
        page.wait_for_timeout(600)
        s8 = page.evaluate("""() => ({ cells: document.querySelectorAll('#listPane .idx-cell').length,
                                       more: document.querySelector('#listPane .idx-group .more').textContent })""")
        total_idx = page.evaluate("() => (DB.market && DB.market.indexList ? DB.market.indexList.length : 0)")
        ok('W7 展开后铺满全部指数（2 列网格）', total_idx > 2 and s8['cells'] == total_idx,
           {'cells': s8['cells'], 'total': total_idx})
        page.screenshot(path=str(OUT / 'stocks_all.png'))
        page.evaluate("() => document.querySelector('#listPane .idx-group .more').click()")
        page.wait_for_timeout(500)
        s9 = page.evaluate("() => ({ cells: document.querySelectorAll('#listPane .idx-cell').length, saved: State.settings.idxExpanded })")
        ok('W7 收起回 2 格且状态落盘', s9['cells'] == 2 and s9['saved'] is False, s9)

        # ---- W8 个股详情 tab 吸顶
        code = page.evaluate("() => [...DB.stocks.keys()].find((k) => k.indexOf('600') === 0) || '000001.SZ'")
        page.evaluate("(code) => { State.stack = []; push({ type: 'stock', code }); }", code)
        page.wait_for_timeout(1000)
        top = page.evaluate("""() => {
          const seg = document.querySelector('#detailPane .seg-pin');
          const sc = document.querySelector('#detailPane .scroll');
          const r = seg.getBoundingClientRect();
          return { pos: getComputedStyle(seg).position, top: Math.round(r.top),
                   scrollTop: Math.round(sc.getBoundingClientRect().top),
                   tabs: [...seg.querySelectorAll('button')].map(b => b.textContent.trim()) };
        }""")
        page.screenshot(path=str(OUT / 'stock_tab_top.png'))
        page.evaluate("""() => { const sc = document.querySelector('#detailPane .scroll'); sc.scrollTop = sc.scrollHeight / 2; }""")
        page.wait_for_timeout(600)
        mid = page.evaluate("""() => {
          const seg = document.querySelector('#detailPane .seg-pin');
          const sc = document.querySelector('#detailPane .scroll');
          const r = seg.getBoundingClientRect(), sr = sc.getBoundingClientRect();
          return { pos: getComputedStyle(seg).position, top: Math.round(r.top), bottom: Math.round(r.bottom),
                   scTop: Math.round(sr.top), vh: window.innerHeight, st: Math.round(sc.scrollTop) };
        }""")
        page.screenshot(path=str(OUT / 'stock_tab_mid.png'))
        page.evaluate("""() => { const sc = document.querySelector('#detailPane .scroll'); sc.scrollTop = sc.scrollHeight; }""")
        page.wait_for_timeout(600)
        bot = page.evaluate("""() => {
          const seg = document.querySelector('#detailPane .seg-pin');
          const sc = document.querySelector('#detailPane .scroll');
          const r = seg.getBoundingClientRect(), sr = sc.getBoundingClientRect();
          return { visible: r.top >= 0 && r.bottom <= window.innerHeight, top: Math.round(r.top),
                   scTop: Math.round(sr.top), st: Math.round(sc.scrollTop),
                   bg: getComputedStyle(seg).backgroundColor };
        }""")
        page.screenshot(path=str(OUT / 'stock_tab_bottom.png'))
        ok('W8 tab 条 sticky 贴在滚动祖先上（不是 fixed、不跟错层）',
           top['pos'] == 'sticky' and mid['pos'] == 'sticky', {'top': top['pos'], 'mid': mid['pos']})
        ok('W8 滚动中部/底部 tab 条仍贴在滚动区顶部可见',
           abs(mid['top'] - mid['scTop']) <= 2 and abs(bot['top'] - bot['scTop']) <= 2 and bot['visible'],
           {'mid': mid, 'bottom': bot})
        ok('W8 首屏 tab 条在自然位置（未被导航栏遮挡）',
           top['top'] >= top['scrollTop'], top)
        segs = page.evaluate("""() => {
          const out = [];
          const n = document.querySelectorAll('#detailPane .seg-pin button').length;
          for (let i = 0; i < n; i++) {
            const b = document.querySelectorAll('#detailPane .seg-pin button')[i];
            b.click();
            out.push({ i, txt: b.textContent.trim(),
                       body: document.querySelector('#detailPane .content').innerText.length });
          }
          return out;
        }""")
        ok('W8 六个 tab 都能切换且都有内容',
           len(segs) == 6 and all(x['body'] > 20 for x in segs), segs)

        # ---- W9 深色
        page.evaluate("() => { State.settings.theme = 'dark'; applyTheme(); render(); }")
        page.wait_for_timeout(700)
        page.evaluate("""() => { const sc = document.querySelector('#detailPane .scroll'); if (sc) sc.scrollTop = 600; }""")
        page.wait_for_timeout(400)
        dark = page.evaluate("""() => {
          const seg = document.querySelector('#detailPane .seg-pin');
          const cs = seg ? getComputedStyle(seg) : null;
          return { bg: cs ? cs.backgroundColor : '', border: cs ? cs.borderBottomColor : '',
                   pos: cs ? cs.position : '' };
        }""")
        page.screenshot(path=str(OUT / 'stock_tab_dark.png'))
        ok('W9 深色模式吸顶条有背景（非透明）与分隔线',
           dark['bg'] and 'rgba(0, 0, 0, 0)' not in dark['bg'] and dark['border'], dark)

        ok('W10 无未捕获异常', not page_errors and not [e for e in console_errors if 'favicon' not in e],
           {'page': page_errors[:3], 'console': console_errors[:3]})
        browser.close()

    httpd.shutdown()
    passed = sum(1 for r in results if r['ok'])
    REPORT.write_text(json.dumps({'passed': passed, 'total': len(results), 'results': results},
                                 ensure_ascii=False, indent=1), 'utf-8')
    print('\n%d/%d 通过；报告 %s' % (passed, len(results), REPORT))
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
