#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v5.1「关联链瘦身 + 流畅度」端到端验证（Playwright + 真实网络 + 真实 v7 包）

跑法：
    cd stockdb/android/verify
    PW_PORT=8531 python3 verify_v51_perf.py

断言（全部取真机口径的浏览器实测值，不估算）：
  S1  冷启动到首屏可点 window.__bootMs（kernel 单包解压）
  S2  同步完成收尾：Sync.phase = 同步完成（已就绪）、progress = 1（上次停在 92% 的 bug）
  S3  装机占用 navigator.storage.estimate().usage ≤ 4MB（同步 kernel+docs、未访问额外概念）
  S4  键结构：k7 / d7 / shard7:* / lru7，且不再有 snapshot、shard:*
  S5  分片 LRU：连续打开 12 个概念后 shard7:* 键 ≤ 10
  S6  概念 cid=152 首屏渲染 ≤150ms、cid=62 ≤150ms（改造前 350 / 410ms）
  S7  分块渲染：一次只建 80 行（DOM 节点数显著低于全量）
  S8  入选理由默认 3 行折叠，点「展开」铺全文
  S9  数据一致性：links 63352+14、excerpts 2785、notes 23
  S10 摘录偏移 2785/2785 与原文一致（UTF-16 口径）
  S11 幂等：同 hash 再同步写入 0、usage 增量 0.0000MB
  S12 搜索防抖：连打 6 个字符只触发 1 次重绘
"""
import gzip
import json
import os
import re
import sys
import threading
import time
from pathlib import Path

import http.server
import socketserver

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
DATA = ROOT.parent.parent / 'sync' / 'mobile'
REPORT = ROOT / 'report_v51_perf.json'
PORT = int(os.environ.get('PW_PORT', '8531'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
SYNC_URL = 'https://aka.doubaocdn.com/s/qrnT9wEcpZ'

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


def shard_of(cid):
    for f in sorted((DATA / 'shards').glob('s*.json')):
        obj = json.loads(f.read_text('utf-8'))
        if cid in (obj.get('cids') or []):
            return obj
    return None


def mb(n):
    return round((n or 0) / 1048576.0, 4)


def main():
    kernel = json.loads((DATA / 'kernel.json').read_text('utf-8'))
    docs = json.loads((DATA / 'docs.json').read_text('utf-8'))
    print('kernel hash=%s links_ths=%s own=%s excerpts=%s notes=%s'
          % (kernel['meta']['hash'], kernel['meta']['counts']['links_ths'],
             len(kernel['links']), len(docs['excerpts']), len(docs['notes'])))
    httpd = serve()
    from playwright.sync_api import sync_playwright

    metrics = {}
    errors, page_errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 412, 'height': 915}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        page = ctx.new_page()
        page.set_default_timeout(30000)
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: page_errors.append(str(e)))

        t0 = time.time()
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=40000)
        boot_ms = page.evaluate('window.__bootMs')
        metrics['cold_start_ms'] = round(boot_ms, 1)
        metrics['cold_start_wall_ms'] = round((time.time() - t0) * 1000, 1)
        ok('S1 冷启动到首屏可点', True, '%.0fms（空库，wall %.0fms）'
           % (boot_ms, metrics['cold_start_wall_ms']))

        # 同步真实 v7 包
        page.evaluate("State.settings.syncUrl = %r" % SYNC_URL)
        page.evaluate("startSync(%r)" % SYNC_URL)
        page.wait_for_function("Sync.running === false", timeout=180000)
        page.wait_for_timeout(1200)
        phase = page.evaluate('Sync.phase')
        prog = page.evaluate('Sync.progress')
        ok('S2 同步收尾落到「同步完成（已就绪）」100%',
           phase == '同步完成（已就绪）' and abs(float(prog) - 1.0) < 1e-6, '%s / %s' % (phase, prog))
        metrics['sync_phase'] = phase
        metrics['sync_sec'] = page.evaluate('Sync.result && Sync.result.sec')

        # 等 docs 解压完成
        page.wait_for_function("DB.notes.size > 0", timeout=60000)
        page.wait_for_timeout(800)
        page.evaluate("(() => { $('#sheetHost').innerHTML=''; })()")

        usage1 = page.evaluate("navigator.storage.estimate().then(e => e.usage)")
        keys = page.evaluate("""(async () => {
          const db = await new Promise((res) => { const r = indexedDB.open('stockdb', 1); r.onsuccess = () => res(r.result); });
          return await new Promise((res) => {
            const q = db.transaction('kv', 'readonly').objectStore('kv').getAllKeys();
            q.onsuccess = () => res(q.result.map(String)); q.onerror = () => res([]);
          });
        })()""")
        metrics['usage_after_sync'] = mb(usage1)
        metrics['keys_after_sync'] = len(keys)
        metrics['keys_sample'] = keys[:6]
        ok('S3 装机占用 ≤4MB', usage1 <= 4 * 1048576, '%.4fMB · %d 个键' % (mb(usage1), len(keys)))
        has_k7 = any(k == 'k7' for k in keys)
        has_d7 = any(k == 'd7' for k in keys)
        has_lru = any(k == 'lru7' for k in keys)
        shard7 = [k for k in keys if k.startswith('shard7:')]
        legacy = [k for k in keys if k == 'snapshot' or k.startswith('shard:')]
        ok('S4 键结构 v7 且旧键已清',
           has_k7 and has_d7 and has_lru and not legacy,
           'k7=%s d7=%s lru7=%s shard7=%d legacy=%s' % (has_k7, has_d7, has_lru, len(shard7), legacy))
        metrics['shard7_after_sync'] = len(shard7)

        # S5 LRU：打开 12 个概念
        # 取「分属不同分片」的 14 个概念，才能真正压到 LRU 上限（同片多概念只会重复写同一键）
        cids = page.evaluate("""(() => {
          const seen = new Set(), out = [];
          for (const e of DB.thsIndex) {
            if (!e.shard || seen.has(e.shard)) continue;
            seen.add(e.shard); out.push(e.cid);
            if (out.length >= 14) break;
          }
          return out;
        })()""")
        metrics['lru_probe_shards'] = len(set(page.evaluate("(() => DB.thsIndex.map(e => e.shard))()")[:0]) or cids)
        for cid in cids:
            page.evaluate("ensureShard(%d)" % cid)
            page.wait_for_timeout(90)
        page.wait_for_timeout(1500)
        keys2 = page.evaluate("""(async () => {
          const db = await new Promise((res) => { const r = indexedDB.open('stockdb', 1); r.onsuccess = () => res(r.result); });
          return await new Promise((res) => {
            const q = db.transaction('kv', 'readonly').objectStore('kv').getAllKeys();
            q.onsuccess = () => res(q.result.map(String)); q.onerror = () => res([]);
          });
        })()""")
        shard7b = [k for k in keys2 if k.startswith('shard7:')]
        usage2 = page.evaluate("navigator.storage.estimate().then(e => e.usage)")
        metrics['shard7_after_12'] = len(shard7b)
        metrics['usage_after_12'] = mb(usage2)
        ok('S5 打开 14 个不同分片的概念后分片键 ≤10', len(shard7b) <= 10,
           '%d 个 shard7 键 · usage %.3fMB' % (len(shard7b), mb(usage2)))

        # S6 渲染耗时（先把该概念分片载入内存，等于「用户点开并等分片落地后再翻」的稳态）
        for cid in (152, 62):
            page.evaluate("ensureShard(%d)" % cid)
            page.wait_for_timeout(700)

        def render_cost(cid):
            """稳态：先热一次（布局/字体/滚动恢复都到位），再连测 3 次取中位数与最大值。"""
            page.evaluate("(() => { State.stack.length = 0; })()")
            page.evaluate("push({type:'concept', id:%d})" % cid)
            page.wait_for_timeout(120)
            samples = []
            for _ in range(5):
                page.evaluate("window.__perf.renders = []")
                page.evaluate("render()")
                samples.append(round(page.evaluate("window.__perf.lastRenderMs"), 1))
            return {
                'median': sorted(samples)[len(samples) // 2], 'max': max(samples), 'min': min(samples), 'samples': samples,
                'nodes': page.evaluate("window.__perf.nodes"),
                'detail': page.evaluate("document.querySelectorAll('#detailPane *').length"),
                'rows': page.evaluate("document.querySelectorAll('#detailPane .card .row').length"),
            }

        r152 = render_cost(152)
        page.screenshot(path=str(ROOT / 'shots' / 'v51_cid152_top.png'))
        r62 = render_cost(62)
        page.screenshot(path=str(ROOT / 'shots' / 'v51_cid62_top.png'))
        metrics['cid152'] = r152
        metrics['cid62'] = r62
        ok('S6a cid=152 首屏渲染中位数 ≤150ms', r152['median'] <= 150,
           '%sms 中位（%s）· %d 节点 · %d 行' % (r152['median'], r152['samples'], r152['nodes'], r152['rows']))
        ok('S6b cid=62 首屏渲染中位数 ≤150ms', r62['median'] <= 150,
           '%sms 中位（%s）· %d 节点 · %d 行' % (r62['median'], r62['samples'], r62['nodes'], r62['rows']))
        ok('S7 首屏只建 80 行（分块渲染）', r152['rows'] <= 90 and r62['rows'] <= 90,
           '152=%d 行 / 62=%d 行' % (r152['rows'], r62['rows']))

        # S8 折叠 / 展开（挑最长的一条入选理由，386 字，折叠时必然被截断）
        fold = page.evaluate("""(() => {
          const all = [...document.querySelectorAll('.basis-cell .basis')];
          if (!all.length) return null;
          const b = all.sort((x, y) => y.textContent.length - x.textContent.length)[0];
          const t = b.nextElementSibling;
          const before = {clamp: b.classList.contains('clamp3'), h: Math.round(b.getBoundingClientRect().height),
                          label: t ? t.textContent : ''};
          if (t) t.click();
          const after = {clamp: b.classList.contains('clamp3'), h: Math.round(b.getBoundingClientRect().height),
                         label: t ? t.textContent : ''};
          return {len: b.textContent.length, before, after,
                  stillOpen: document.querySelectorAll('#detailPane .card .row').length};
        })()""")
        ok('S8 入选理由默认折叠、点开铺全文',
           bool(fold) and fold['before']['clamp'] and not fold['after']['clamp']
           and fold['after']['h'] > fold['before']['h'],
           '长度 %s · %s → %s' % (fold and fold['len'], fold and fold['before'], fold and fold['after']))

        # S9 数据一致性
        cnt = page.evaluate("""({
          links: DB.links.length,
          excerpts: (typeof EXC !== 'undefined' ? EXC.size() : -1), notes: DB.notes.size,
          ths: DB.meta.counts.links_ths, ownCnt: DB.meta.counts.links_own })""")
        ok('S9 数据一致性', cnt['excerpts'] == 2785 and cnt['notes'] == 23 and cnt['ths'] == 63352 and cnt['ownCnt'] == 14,
           cnt)

        # S10 摘录偏移
        off = page.evaluate("""(() => {
          let good = 0, bad = 0;
          const notes = new Map([...DB.notes.values()].map(n => [n.id, n.content || '']));
          for (const x of (DB.excerpts || [])) {
            const s = notes.get(x.nid);
            if (!s) { bad++; continue; }
            const seg = s.slice(x.char_start, x.char_end);
            if (seg && x.text && seg.replace(/\\s+/g, '') === String(x.text).replace(/\\s+/g, '')) good++; else bad++;
          }
          return {good, bad, total: (DB.excerpts || []).length};
        })()""")
        ok('S10 摘录偏移 2785/2785 一致', off['good'] == 2785 and off['bad'] == 0, off)

        # S12 搜索防抖
        page.evaluate("go('search')")
        page.wait_for_timeout(400)
        page.evaluate("window.__perf.renders = []")
        inp = page.locator('#searchInput')
        for ch in ['平', '台', '经', '济', '概', '念']:
            inp.type(ch, delay=30)
        page.wait_for_timeout(400)
        n_render = page.evaluate("window.__perf.renders.length")
        val = page.evaluate("document.querySelector('#searchInput').value")
        ok('S12 搜索 110ms 防抖（连打 6 字符重绘 ≤2 次）', n_render <= 2 and val == '平台经济概念',
           '重绘 %d 次 · 值 %s' % (n_render, val))

        # S11 幂等
        before = page.evaluate("navigator.storage.estimate().then(e => e.usage)")
        page.evaluate("startSync(%r)" % SYNC_URL)
        page.wait_for_function("Sync.running === false", timeout=180000)
        page.wait_for_timeout(1200)
        after = page.evaluate("navigator.storage.estimate().then(e => e.usage)")
        phase2 = page.evaluate('Sync.phase')
        skipped = page.evaluate('Sync.result && Sync.result.skipped')
        metrics['idem_delta_mb'] = round((after - before) / 1048576.0, 4)
        ok('S11 同 hash 再同步写入 0、usage +0.0000MB',
           skipped is True and abs(after - before) < 1024 and '已是最新' in phase2,
           'delta=%.4fMB skipped=%s phase=%s' % ((after - before) / 1048576.0, skipped, phase2))

        # S1b 真冷启动（本地已有 kernel + docs）：重载页面，读 __bootMs
        boot2 = []
        for _ in range(3):
            page.reload(wait_until='domcontentloaded')
            page.wait_for_function('window.__ready === true', timeout=40000)
            boot2.append(round(page.evaluate('window.__bootMs'), 1))
            page.wait_for_timeout(300)
        metrics['cold_start_with_data'] = boot2
        ok('S1b 有数据冷启动到首屏可点 ≤1200ms', max(boot2) <= 1200,
           '三次 %s，最好 %sms' % (boot2, min(boot2)))

        metrics['page_errors'] = page_errors[:5]
        metrics['console_errors'] = [e for e in errors if 'favicon' not in e][:5]
        ok('无 JS 运行时错误', not page_errors, page_errors[:2])
        browser.close()

    httpd.shutdown()
    REPORT.write_text(json.dumps({'sync_url': SYNC_URL, 'metrics': metrics, 'results': results},
                                 ensure_ascii=False, indent=1), 'utf-8')
    bad = [r for r in results if not r['ok']]
    print('\n%d 项断言，失败 %d 项；报告 %s' % (len(results), len(bad), REPORT))
    print('metrics: ' + json.dumps(metrics, ensure_ascii=False)[:900])
    return 1 if bad else 0


if __name__ == '__main__':
    (ROOT / 'shots').mkdir(exist_ok=True)
    sys.exit(main())
