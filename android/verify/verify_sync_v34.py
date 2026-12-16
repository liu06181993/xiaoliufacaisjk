#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3.4 同步链路真机等价验证（Chromium 无网络限速，打真实 aka 短链）

覆盖 P0：
  1. 全新安装（空 IndexedDB）→ 点同步 → 必须拉到新包（hash b6f414ce5031 · 47 片 / 摘录 2785）
  2. 失败必须可见：错误地址 → Sync.phase 写明原因 + toast + 结果弹层，且 60s 内结束（不挂死）
  3. 离线全量包「直接下载并导入」：流式解析 → 47 个分片全部载入内存，落盘按 LRU 上限（默认 10 片）
  4. 分片下载（ensureShard）在新下载层上可用 → 概念行能展开出入选理由

跑法：cd stockdb/android/verify && python3 verify_sync_v34.py
"""
import http.server
import json
import os
import socketserver
import sys
import threading
import time
from pathlib import Path

from inject_v7 import SYNC_URL, OFFLINE_URL, WANT_HASH, WANT_EXCERPTS

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
SHOTS = ROOT / 'shots' / 'v34'
REPORT = ROOT / 'report_v34_sync.json'
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
PORT = int(os.environ.get('PW_PORT', '8731'))

results = []


def ok(name, passed, detail=''):
    results.append({'name': name, 'ok': bool(passed), 'detail': str(detail)[:400]})
    print(('  PASS  ' if passed else '  FAIL  ') + name + (('  — ' + str(detail)[:260]) if detail else ''))
    return passed


class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(WWW), **k)

    def log_message(self, *a):
        pass


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', PORT), H)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    from playwright.sync_api import sync_playwright

    errors, page_errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 412, 'height': 915}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        page = ctx.new_page()
        page.set_default_timeout(120000)
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: page_errors.append(str(e)))

        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        st = page.evaluate("({hash: DB.meta && DB.meta.hash, notes: DB.notes.size, exc: (typeof EXC!=='undefined'?EXC.size():-1)})")
        ok('全新安装是空库（同步前没有数据）', not st['hash'] and st['notes'] == 0, st)

        # ---------- 1. 同步 ----------
        t0 = time.time()
        page.evaluate("startSync(%s)" % json.dumps(SYNC_URL))
        page.wait_for_function('Sync.running === false', timeout=120000)
        secs = round(time.time() - t0, 1)
        st = page.evaluate("""({
          hash: DB.meta && DB.meta.hash, notes: DB.notes.size, events: DB.events.size,
          exc: (typeof EXC !== 'undefined' ? EXC.size() : -1),
          stocks: DB.stocks.size, concepts: DB.concepts.size, shards: Object.keys(DB.shards).length,
          phase: Sync.phase, err: Sync.error, res: Sync.result, running: Sync.running
        })""")
        ok('同步在 60 秒内结束（无挂死）', secs < 60, '%.1fs' % secs)
        ok('同步成功拿到新数据版本', st['hash'] == WANT_HASH, st['hash'])
        ok('摘录条数正确', st['exc'] == WANT_EXCERPTS, st['exc'])
        ok('股票/概念规模正确', st['stocks'] == 5585 and st['concepts'] == 432,
           '%s/%s' % (st['stocks'], st['concepts']))
        ok('分片元数据齐全（47）', st['shards'] == 47, st['shards'])
        ok('同步无残留错误', not st['err'], st['err'])
        page.screenshot(path=str(SHOTS / '01_sync_done.png'))

        # ---------- 1b. v7：同步只装 kernel，分片不预载（后台只预取最近 3 个）----------
        t_ready = False
        for _ in range(30):
            stl = page.evaluate("({kernel: !!DB.meta.hash, sources: DB.sources.size, ths: IX.thsByCid.size})")
            if stl['kernel'] and stl['sources'] > 0 and stl['ths'] >= 387:
                t_ready = True
                break
            page.wait_for_timeout(500)
        page.wait_for_timeout(1200)      # 给 600ms 后的 prefetchRecent(3) 留时间
        stl = page.evaluate("({links: DB.links.length, loaded: Shards.loaded.size, sources: DB.sources.size, ths: IX.thsByCid.size, linkTotal: (DB.meta.counts.links_ths||0)+(DB.meta.counts.links_own||0)})")
        ok('同步后 15 秒内 kernel 就绪（索引 387 题材可用）', bool(t_ready), stl)
        ok('同步后不预载 47 片（v7 按需，最多预取最近 3 片）', stl['loaded'] <= 3, stl['loaded'])
        # v7 内存链接数组只载已打开分片；全量关联总数取 meta.counts（设置页同口径）
        ok('关联条数到 63366', stl['linkTotal'] >= 63366, stl['linkTotal'])
        ok('387 个题材理由可用', stl['ths'] >= 387, stl['ths'])
        page.evaluate("go('settings')")
        page.wait_for_timeout(400)
        kv = page.evaluate("() => { const o = {}; document.querySelectorAll('.kv').forEach((el) => { const k = el.querySelector('.k'); const v = el.querySelector('.v'); if (k && v) o[k.innerText.trim()] = v.innerText.trim(); }); return o; }")
        ok('设置页关联=63366', str(kv.get('关联')) == '63366', kv.get('关联'))
        src_n = page.evaluate('DB.sources.size')
        ok('设置页来源数=库内数', str(kv.get('来源')) == str(src_n), '%s / %s' % (kv.get('来源'), src_n))

        # ---------- 2. 失败必须可见 ----------
        t0 = time.time()
        page.evaluate("startSync('https://aka.doubaocdn.com/s/thislinkdoesnotexist')")
        page.wait_for_function('Sync.running === false', timeout=120000)
        secs2 = round(time.time() - t0, 1)
        st2 = page.evaluate("({phase: Sync.phase, err: Sync.error, kind: Sync.kind, hash: DB.meta.hash})")
        ok('失败在 60 秒内结束（不挂死）', secs2 < 60, '%.1fs' % secs2)
        ok('失败时 phase 写明原因', str(st2['phase']).startswith('同步失败'), st2['phase'])
        ok('失败时保留原数据（没被清空）', st2['hash'] == WANT_HASH, st2['hash'])
        body = page.evaluate("document.body.innerText")
        ok('失败有可见提示（toast / 弹层）', ('同步失败' in body) or ('未完成' in body), body[:120])
        page.screenshot(path=str(SHOTS / '02_sync_fail.png'))
        page.evaluate("(window.closeAllSheets||function(){})()")

        # ---------- 2b. 断网：8 秒内必须给出明确失败提示 ----------
        page.evaluate("Object.defineProperty(navigator, 'onLine', { get: () => false, configurable: true })")
        t_off = time.time()
        page.evaluate("startSync(%s)" % json.dumps(SYNC_URL))
        off_ok = True
        try:
            page.wait_for_function('Sync.running === false', timeout=9000)
        except Exception:
            off_ok = False
        off_secs = round(time.time() - t_off, 1)
        st_off = page.evaluate("({phase: Sync.phase, err: Sync.error})")
        ok('断网点同步 8 秒内结束', off_ok and off_secs <= 8.5, '%ss' % off_secs)
        ok('断网提示写明网络不可达', ('网络' in str(st_off['phase'])) or ('离线' in str(st_off['phase'])), st_off['phase'])
        page.evaluate("Object.defineProperty(navigator, 'onLine', { get: () => true, configurable: true })")
        page.evaluate("(window.closeAllSheets||function(){})()")

        # ---------- 3a. 离线包同 hash：v7 幂等守卫直接跳过（一个字节都不写）----------
        u_before = page.evaluate("async () => (await navigator.storage.estimate()).usage || 0")
        page.evaluate("importFromUrl(%s)" % json.dumps(OFFLINE_URL))
        page.wait_for_function('Sync.running === false', timeout=180000)
        u_after = page.evaluate("async () => (await navigator.storage.estimate()).usage || 0")
        ok('离线包与在库同 hash 时整包跳过', abs(u_after - u_before) / 1048576 <= 0.02 and '未重复写入' in (page.evaluate('Sync.phase') or ''),
           'Δ = %+.4f MB / %s' % ((u_after - u_before) / 1048576, page.evaluate('Sync.phase')))

        # ---------- 3b. 离线包强制整包导入（真正跑流式解析）----------
        t0 = time.time()
        page.evaluate("importFromUrl(%s, { force: true })" % json.dumps(OFFLINE_URL))
        page.wait_for_function('Sync.running === false', timeout=180000)
        secs3 = round(time.time() - t0, 1)
        st3 = page.evaluate("""(async () => ({
          hash: DB.meta && DB.meta.hash, exc: (typeof EXC !== 'undefined' ? EXC.size() : -1),
          loaded: Shards.loaded.size, cached: await countShardCache(),
          phase: Sync.phase, err: Sync.error
        }))()""")
        ok('离线包导入在 120 秒内结束', secs3 < 120, '%.1fs' % secs3)
        ok('离线包导入成功', st3['hash'] == WANT_HASH and st3['exc'] == WANT_EXCERPTS, st3)
        ok('离线包导入后 47 片全部载入内存', st3['loaded'] == 47, st3['loaded'])
        # v7：落盘走 LRU，默认只留最近 10 片（其余按需下载/重载页面后按需下载）
        ok('分片落盘按 LRU 上限 10 片（v7）', 1 <= st3['cached'] <= 10, st3['cached'])

        # ---------- 4. 概念行能展开入选理由 ----------
        page.evaluate("go('concepts')")
        page.wait_for_timeout(400)
        page.evaluate("push({type:'concept', id: 152})")
        page.wait_for_timeout(600)
        # v7：点开概念才把该分片拉下来（内存 + 落盘一次完成）——这就是「分片就绪」的新路径
        sh_on_demand = page.evaluate("""(async () => {
          const sid = (IX.thsByCid.get(152) || {}).shard || '';
          return { sid, loaded: Shards.loaded.size, status: Shards.status.get(sid) || '',
                   cached: sid ? (await Store.keys('shard7:' + sid)).length : -1 };
        })()""")
        ok('点开概念即按需载入该分片', sh_on_demand['loaded'] >= 1 and sh_on_demand['status'] == 'ok', sh_on_demand)
        # v7 只保证「最近用过的 ≤10 片」在盘上，其它片命中内存即可秒开
        cache_n = page.evaluate("async () => await countShardCache()")
        ok('分片缓存数不超过 LRU 上限 10 片（v7）', 0 <= cache_n <= 10, cache_n)
        concept_rows = page.locator('#detailPane .card .row').count()
        ok('概念详情有成分股行', concept_rows > 0, concept_rows)
        code0 = page.evaluate("(function(){var e=IX.thsByCid.get(152);return (e&&e.core&&e.core[0])||null;})()")
        if code0:
            page.evaluate("push({type:'stock', code: %s, seg:'relations'})" % json.dumps(code0))
            page.wait_for_timeout(700)
        rows = page.locator('[data-basis-row]')
        ok('股票关联页有概念行（分片已就绪）', rows.count() > 0, rows.count())
        if rows.count():
            rows.first.locator('[data-basis-toggle]').click()
            page.wait_for_timeout(300)
            panel = page.locator('[data-basis-panel]').first
            txt = panel.inner_text() if panel.is_visible() else ''
            ok('分片理由可展开且非空', panel.is_visible() and len(txt) > 20, txt[:80])
            page.screenshot(path=str(SHOTS / '03_concept_basis.png'))

        app_errors = [e for e in errors if 'Failed to load resource' not in e and ' 404' not in e]
        ok('全程无应用层 console error（已排除故意触发的 404 资源日志）', not app_errors, app_errors[:3])
        ok('全程无未捕获异常', not page_errors, page_errors[:3])
        browser.close()
    httpd.shutdown()

    passed = sum(1 for r in results if r['ok'])
    total = len(results)
    REPORT.write_text(json.dumps({'passed': passed, 'total': total, 'results': results,
                                  'console_errors': errors, 'page_errors': page_errors},
                                 ensure_ascii=False, indent=1), 'utf-8')
    print('\n%d/%d 通过；报告 %s' % (passed, total, REPORT))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
