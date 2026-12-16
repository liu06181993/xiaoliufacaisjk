#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布闸门：用真 Chromium 对**线上** kernel 跑一次真实同步（不是导入本地文件）。

为什么需要它：URL 层面 200 不等于 App 能落地——docs 长度、分片结构、hash/计数
一致性任何一处不对，用户点同步就会得到 docsOk=false / 47 片全失败 / 研报全失效
（v9.6 事故）。本脚本在 VM 里空 IndexedDB 起动 App，真下载 kernel + docs + 47 片，
断言同步结果与概念正文是否真的落地。通过后才允许把 kernel 地址写进 DEFAULT_SYNC。

跑法：
    cd stockdb/android/verify
    KERNEL=https://aka.doubaocdn.com/s/xxxx PW_PORT=8731 python3 verify_publish_v96.py
    # 或 python3 verify_publish_v96.py https://aka.doubaocdn.com/s/xxxx
退出码 0 全通过 / 1 有断言失败。
"""
import json
import os
import re
import sys
import threading
import http.server
import socketserver
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
STOCKDB = ROOT.parent.parent
OUT = ROOT / 'shots_publish'
REPORT = ROOT / 'report_publish.json'
PORT = int(os.environ.get('PW_PORT', '8731'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
TIMEOUT = int(os.environ.get('SYNC_TIMEOUT', '240'))

URL = (sys.argv[1] if len(sys.argv) > 1 else os.environ.get('KERNEL', '')).strip()
if not URL:
    print('用法：python3 verify_publish_v96.py <kernel-url>  或 KERNEL=<url> 环境变量')
    raise SystemExit(2)

# 期望值来自本地导出（finalize 后），线上必须一致
local_k = json.loads((STOCKDB / 'sync' / 'mobile' / 'kernel.json').read_text('utf-8'))
LC = local_k['meta']['counts']
WANT = {
    'hash': local_k['meta']['hash'],
    'concepts': LC.get('concepts'),
    'stocks': LC.get('stocks'),
    'reportsActive': LC.get('reports_active'),
    'docsSize': local_k['meta'].get('docs_size'),
}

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


def main():
    OUT.mkdir(exist_ok=True)
    serve()
    print('线上 kernel：%s' % URL)
    print('本地期望：hash=%s concepts=%s stocks=%s reports_active=%s docs_size=%s'
          % (WANT['hash'], WANT['concepts'], WANT['stocks'], WANT['reportsActive'],
             WANT['docsSize']))

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=CHROME,
                                    args=['--no-sandbox', '--disable-dev-shm-usage'])
        ctx = browser.new_context(viewport={'width': 390, 'height': 844},
                                  device_scale_factor=2)
        page = ctx.new_page()
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='load')
        page.wait_for_selector('#tabbar button', timeout=10000)
        ok('harness：页面可加载（空 IndexedDB 起动）', True, URL)

        page.evaluate("(u) => startSync(u)", URL)
        t0 = time.time()
        state = None
        while time.time() - t0 < TIMEOUT:
            state = page.evaluate(
                "() => ({running: Sync.running, phase: Sync.phase, err: Sync.error,"
                " kernelOk: Sync.kernelOk, docsOk: Sync.docsOk,"
                " result: Sync.result ? JSON.parse(JSON.stringify(Sync.result)) : null})")
            if not state['running']:
                break
            time.sleep(1.0)
        ok('同步在 %ds 内结束（未超时）' % TIMEOUT, not state or not state['running'],
           (state or {}).get('phase'))

        r = (state or {}).get('result') or {}
        ok('Sync.error 为空', not (state or {}).get('err'), (state or {}).get('err'))
        ok('kernel 校验通过', bool((state or {}).get('kernelOk')), '')
        ok('docsOk=true（资料正文包已落地）', bool((state or {}).get('docsOk')),
           'docsOk=%s' % (state or {}).get('docsOk'))
        ok('hash = %s' % WANT['hash'], r.get('hash') == WANT['hash'], r.get('hash'))
        ok('47 片全部下载成功', r.get('shardsFailed') == 0 and r.get('shardsOk') == 47,
           'ok=%s failed=%s total=%s' % (r.get('shardsOk'), r.get('shardsFailed'),
                                         r.get('shardsTotal')))
        ok('reportsActive=%s（>0 且与包内一致）' % WANT['reportsActive'],
           r.get('reportsActive') == WANT['reportsActive'],
           'reports=%s active=%s' % (r.get('reports'), r.get('reportsActive')))
        ok('概念数 = %s' % WANT['concepts'], r.get('concepts') == WANT['concepts'],
           r.get('concepts'))
        ok('股票数 = %s' % WANT['stocks'], r.get('stocks') == WANT['stocks'], r.get('stocks'))

        # 新入库资料是否真的进了 App（notes 26 / 摘录 2970 / 最新 3 篇标题可见）
        ok('笔记数 = %s' % LC.get('notes'), page.evaluate("() => DB.notes.size") == LC.get('notes'),
           '实际 %s' % page.evaluate("() => DB.notes.size"))
        ok('摘录数 = %s' % LC.get('excerpts'),
           page.evaluate("() => excCount()") == LC.get('excerpts'),
           '实际 %s' % page.evaluate("() => excCount()"))
        newest = page.evaluate("() => [...DB.notes.keys()].sort((a,b)=>b-a).slice(0,4)")
        ok('最新四篇资料已在库（id 31/30/29/28）', newest[:4] == [31, 30, 29, 28], str(newest[:4]))
        # 不只看计数：资料页必须真的取到最新那篇（标题级）
        page.evaluate("() => { go('timeline'); }")
        page.wait_for_timeout(1200)
        tl = page.evaluate("() => document.querySelector('#listPane').innerText")
        latest_nid = page.evaluate("() => [...DB.notes.keys()].sort((a,b)=>b-a)[0]")
        latest_title = page.evaluate("(id) => (DB.notes.get(id) || {}).title || ''", latest_nid)
        ok('资料页标题含「盘前热点事件」（nid=%s）' % latest_nid,
           '盘前热点事件' in tl and '盘前热点事件' in latest_title,
           '标题=%s' % latest_title)
        page.screenshot(path=str(OUT / 'publish_timeline.png'))

        # 分片缓存真的落在本机（47 键）
        n = page.evaluate("() => countShardCache().then(n => n)")
        ok('IndexedDB 分片缓存 47 条', n == 47, '实际 %s' % n)

        # 研报页有内容（docs 落地的最直接用户可见证据）
        page.evaluate("() => { go('timeline'); }")
        page.wait_for_timeout(800)
        nrep = page.evaluate("() => [...document.querySelectorAll('#listPane .row, #listPane .item')].filter(e=>e.offsetParent).length")
        ok('资料页研报列表有行（>0）', nrep and nrep > 0, '首屏 %s 行' % nrep)
        page.screenshot(path=str(OUT / 'publish_reports.png'))

        # 概念详情：入选理由来自分片，不能再出现「内容未随同步落地」
        page.evaluate("() => { go('concepts'); }")
        page.wait_for_timeout(600)
        page.evaluate("() => { const b = document.querySelector('#view .row'); if (b) b.click(); }")
        page.wait_for_timeout(1500)
        txt = page.evaluate("() => { const d=document.querySelector('#detailPane'); const l=document.querySelector('#listPane'); return (d && !d.hidden ? d.innerText : (l ? l.innerText : '')); }")
        bad = '未随同步' in txt or '内容未下载' in txt or '内容待下载' in txt
        ok('概念详情正文已落地（无「未随同步」提示）', not bad,
           ('命中：未随同步' if bad else '%d 字' % len(txt)))
        page.screenshot(path=str(OUT / 'publish_concept.png'))

        # 机会推荐页：若本次包带 rec，则八节与当批条数必须真的渲染出来
        rec = None
        try:
            rec = page.evaluate("() => (DB.rec && DB.rec.meta) ? DB.rec.meta : null")
        except Exception:                          # noqa: BLE001
            rec = None
        if rec:
            page.evaluate("() => { go('rec'); }")
            page.wait_for_timeout(1200)
            rtxt = page.evaluate("() => document.querySelector('#listPane').innerText")
            # v9.7：空的推荐节不再渲染（结论卡已说明），因此只在当批确有该节条目时要求出现
            _cnt = rec.get('counts') or {}
            for h, need in (('市场环境', True), ('今日重点产业趋势', True),
                            ('推荐概念', (_cnt.get('concept') or 0) > 0),
                            ('推荐行业板块', (_cnt.get('sector') or 0) > 0),
                            ('推荐股票', (_cnt.get('stock') or 0) > 0),
                            ('观察名单', True), ('风险名单', True), ('数据质量报告', True)):
                if need:
                    ok('机会页八节：%s' % h, h in rtxt, '')
            cnt = rec.get('counts') or {}
            ok('机会页带出当批数据（run_date=%s）' % rec.get('run_date'),
               rec.get('run_date') == local_k['meta']['counts'].get('rec_run_date'),
               'run_date=%s' % rec.get('run_date'))
            _sg = rec.get('sector_gate') or {}
            if _sg and not (_sg.get('recommended') or 0):
                ok('板块推荐位为空的原因写在页面上（缺行业级直接证据 / 政策命中 0 条）',
                   ('板块推荐位 0 条' in rtxt) and ('行业级直接证据' in rtxt),
                   'sector_gate=%s' % json.dumps(_sg, ensure_ascii=False)[:120])
                ok('页面写明不凑数（不用成分股证据 / 合成指数）',
                   ('成分股' in rtxt) or ('合成指数' in rtxt), '')
            elif _sg:
                ok('板块推荐位 %s 条（推荐位非空）' % _sg.get('recommended'), True, '')
            _sw = rec.get('sector_watch') or {}
            if _sw.get('items'):
                ok('板块趋势观察区存在且标明「观察项，不构成正式推荐」',
                   ('板块趋势观察' in rtxt) and ('观察项，不构成正式推荐' in rtxt), '')
                ok('观察区标题写法正确（「板块趋势观察（观察项，不构成正式推荐）」，不冒充正式推荐）',
                   '板块趋势观察（观察项，不构成正式推荐）' in rtxt, '')
            if rec.get('empty') is True:
                ok('0 条推荐时明确说明（不静默）', '0 条通过推荐门槛' in rtxt, rtxt[:120])
            secs = page.evaluate("""() => {
              const out = {};
              document.querySelectorAll('#listPane .group').forEach((g) => {
                const hd = g.querySelector('.group-head span');
                const t = hd ? hd.textContent.trim() : '(无标题)';
                const em = g.querySelector('.card .empty h3');
                out[t] = { rows: g.querySelectorAll('.card .row').length,
                           empty: em ? em.textContent.trim() : null };
              });
              return out;
            }""")
            # 分组节（.group）：趋势 / 各推荐节 / 观察 / 风险 / 历史跟踪；市场环境与 DQ 是折叠块不算 group
            _want = 4 + sum(1 for k in ('concept', 'sector', 'stock') if (_cnt.get(k) or 0) > 0)
            ok('分节标题齐全', len(secs) >= _want, '分节 %d 个（应有 ≥%d）' % (len(secs), _want))
            for t, k in (('推荐概念', 'concept'), ('推荐行业板块', 'sector'), ('推荐股票', 'stock')):
                sec = secs.get(t) or {}
                exp = _cnt.get(k) or 0
                ok('%s 行数 = %s（只放 recommended）' % (t, exp),
                   sec.get('rows', 0) == exp, 'rows=%s 期望=%s' % (sec.get('rows'), exp))
            exp_w, exp_r = cnt.get('watch'), cnt.get('risk')
            got_w = (secs.get('观察名单') or {}).get('rows')
            got_r = (secs.get('风险名单') or {}).get('rows')
            ok('观察名单行数 = %s' % exp_w, got_w == exp_w, '实际 %s' % got_w)
            ok('风险名单行数 = %s' % exp_r, got_r == exp_r, '实际 %s' % got_r)
            got_rec = sum((secs.get(t) or {}).get('rows', 0)
                          for t in ('推荐概念', '推荐行业板块', '推荐股票'))
            ok('全量条目数对得上（推荐+观察+风险 = 包内最新批次条目）',
               (got_rec or 0) + (got_w or 0) + (got_r or 0) == len(page.evaluate(
                   "() => (DB.rec.items || []).filter(x => x.run_id == null || String(x.run_id) === "
                   "String(DB.rec.meta.latest_run_id)).map(x => x.id)")),
               'rec=%s watch=%s risk=%s' % (got_rec, got_w, got_r))
            # 断言只针对「独立的一个 0」，'20 条证据'/'10 条证据' 不应被误判
            _zero = re.compile(r'(?<!\d)0\s*条证据')
            ok('趋势行不再显示「0 条证据」', not _zero.search(rtxt), '')
            nz = page.evaluate("""() => {
              const g = [...document.querySelectorAll('#listPane .group')]
                .find(x => (x.querySelector('.group-head span') || {}).textContent
                  && x.querySelector('.group-head span').textContent.trim() === '今日重点产业趋势');
              return g ? [...g.querySelectorAll('.card .row .t3')].map(e => e.textContent.trim()) : [];
            }""")
            ok('趋势证据数为真实命中数', bool(nz) and not any(_zero.search(x) for x in nz), ','.join(nz[:4]))
            texts = page.evaluate("() => document.body.innerText")
            emo = re.findall(r'[\U0001F300-\U0001FAFF\u2600-\u27BF]', texts)
            ok('机会页无 emoji', not emo, ''.join(emo[:5]))
            page.screenshot(path=str(OUT / 'publish_rec.png'), full_page=True)
            dump = ['# 机会推荐页 DOM 文本（hash %s，%s）' % (rec.get('run_hash') or '', rec.get('run_date')),
                    '', '## 分节行数', '']
            for t, v in secs.items():
                dump.append('- %s：%s 行%s' % (t, v.get('rows'), ('（空态：%s）' % v['empty']) if v.get('empty') else ''))
            dump += ['', '## 页面文本', '', rtxt]
            (OUT / ('rec_dom_%s.txt' % (local_k['meta']['hash']))).write_text('\n'.join(dump), 'utf-8')
            first = page.evaluate(
                "() => { const it = (DB.rec.items || [])[0] || {}; return { id: it.id, name: it.name || '' }; }")
            page.evaluate("(id) => { push({ type: 'recItem', id: id }); }", first['id'])
            page.wait_for_timeout(900)
            dtxt = page.evaluate(
                "() => { const d=document.querySelector('#detailPane'); return d && !d.hidden ? d.innerText : ''; }")
            ok('详情页打开（stack=1）', page.evaluate("() => State.stack.length") == 1, dtxt[:40])
            ok('点开条目能看到证据链', ('证据' in dtxt) and (first.get('name') or '') in dtxt,
               '%d 字' % len(dtxt))
            # 观察/风险条目的详情徽标与专有字段：不能再出现「推荐股票」或漏掉等待条件/风险原因
            for st, label, field in (('watch', '观察名单', '等待条件'), ('risk', '风险名单', '风险原因')):
                tid = page.evaluate("""(st) => {
                  const it = (DB.rec.items || []).find(x => x.status === st);
                  return it ? it.id : null;
                }""", st)
                if tid is None:
                    ok('详情：无 %s 条目可验' % st, True, '')
                    continue
                page.evaluate("() => { pop && State.stack.length && pop(); }")
                page.evaluate("(id) => { push({ type: 'recItem', id: id }); }", tid)
                page.wait_for_timeout(700)
                t2 = page.evaluate(
                    "() => { const d=document.querySelector('#detailPane'); return d && !d.hidden ? d.innerText : ''; }")
                ok('详情：%s 条目徽标为「%s」' % (st, label),
                   label in t2 and '推荐股票' not in t2.split('\n')[3:6].__str__(), t2[:60])
                ok('详情：%s 条目含「%s」' % (st, field), field in t2, '')
                page.evaluate("() => { State.stack.length && pop(); }")
            page.screenshot(path=str(OUT / 'publish_rec_detail.png'))
        else:
            ok('机会页：本次包不带 rec（空态）', True, 'DB.rec 为空')

        ok('无 pageerror', not errors, '; '.join(errors[:3]))
        browser.close()

    passed = sum(1 for x in results if x['ok'])
    REPORT.write_text(json.dumps({'url': URL, 'want': WANT, 'results': results},
                                 ensure_ascii=False, indent=1), 'utf-8')
    print('\n%d/%d 通过' % (passed, len(results)))
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
