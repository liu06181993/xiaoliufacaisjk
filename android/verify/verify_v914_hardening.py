#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.14 加固回归（对应源码复核报告 14 项的前端核心 7 项）：

  1) 版本/工程：APP_VERSION=9.15.261216、versionCode 52、index.html 视口不再禁止缩放；
  2) 版本化存储：同步成功后数据落在 bundle:<rid>:kernel / docs、指针 bundle:active，
     分片落在 shard8:<rid>:<sid>，不再写 k7/d7，active 指针与版本号一致；
  3) 资料正文包 sha256 不符 → 同步失败、active 指针与本地数据保持旧版（复核第 2 项）；
  4) 版本清单 kernel_sha256 不符 → 同步失败、不覆盖 active（复核第 2 项）；
  5) 分片 sha256 不符 → 该片不落盘、计入 shardsFailed，不污染 shard8:<rid>:*（复核第 2、10、11 项）；
  6) active 版本 kernel 丢失 → 重启自动回退 bundle:previous 并把指针切回（复核第 1 项）；
  7) 旧版 k7/d7 → 首次启动自动迁移进 bundle:<hash>:*（复核第 1 项）。

跑法：cd stockdb/android/verify && PW_PORT=8764 python3 verify_v914_hardening.py
"""
import hashlib
import json
import os
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
OUT = ROOT / 'shots_v914'
PORT = int(os.environ.get('PW_PORT', '8764'))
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


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))


def make_pkg(rid, docs_sha_override=None, shard_body_override=None):
    docs_text = dumps({
        'format': 'v7', 'kind': 'docs', 'notes': [], 'reports': [], 'excerpts': [],
        'meta': {'notes': 0, 'excerpts': 0, 'reports': 0, 'ttl_days': 7},
    })
    docs_sha = hashlib.sha256(docs_text.encode('utf-8')).hexdigest()
    shard_text = dumps({
        'v': 3, 'kind': 'shard', 'shard': 's01', 'gen': '2026-12-15',
        'cids': [], 'names': [], 'counts': [], 'dates': [], 'texts': [], 'confs': [], 'rows': [],
        'src': {'id': 'S:s01', 'name': 'test'},
    })
    shard_sha = hashlib.sha256(shard_text.encode('utf-8')).hexdigest()
    base = 'https://example.test/%s' % rid
    kernel = {
        'format': 'v7', 'kind': 'kernel',
        'meta': {
            'schema': 7, 'mobile': 1, 'format': 'v7', 'generated_at': '2026-12-15 12:00:00',
            'date': '2026-12-15', 'source': 'stockdb', 'hash': rid,
            'hashes': 'sha256', 'docs_sha256': docs_sha_override if docs_sha_override is not None else docs_sha,
            'docs_url': base + '/docs.json',
            'docs_size': len(docs_text.encode('utf-16-le')) // 2,
            'counts': {'stocks': 0, 'concepts': 0, 'links': 0, 'links_own': 0, 'links_ths': 0,
                       'shards': 1, 'sources': 0, 'notes': 0, 'excerpts': 0, 'reports': 0},
        },
        'stocks': [], 'concepts': [], 'links': [], 'ths_index': [],
        'shards': {'s01': {'cids': [], 'links': 0, 'url': base + '/shards/s01.json', 'sha256': shard_sha}},
    }
    kernel_text = dumps(kernel)
    return {
        'rid': rid,
        'kernel_text': kernel_text,
        'kernel_sha': hashlib.sha256(kernel_text.encode('utf-8')).hexdigest(),
        'docs_text': docs_text,
        'shard_text': shard_body_override if shard_body_override is not None else shard_text,
        'base': base,
    }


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

WAIT_SYNC = """
async () => {
  for (let i = 0; i < 240; i++) {
    if (!Sync.running && (Sync.result || Sync.error)) break;
    await new Promise((r) => setTimeout(r, 250));
  }
  await new Promise((r) => setTimeout(r, 600));
  const r = Sync.result || {};
  const keys = await Store.keys('');
  return { err: Sync.error, phase: Sync.phase, hash: (DB.meta && DB.meta.hash) || '',
           resHash: r.hash || '', shardsFailed: r.shardsFailed, shardsOk: r.shardsOk,
           skipped: !!r.skipped, keys: keys };
}
"""

STATE = """
async () => {
  const active = await Store.get('bundle:active');
  const prev = await Store.get('bundle:previous');
  const keys = await Store.keys('');
  return { active: active || null, prev: prev || null, keys: keys,
           hash: (DB.meta && DB.meta.hash) || '' };
}
"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    src = (WWW / 'app.js').read_text('utf-8')
    gradle = (ROOT.parent / 'app' / 'build.gradle').read_text('utf-8')
    html = (WWW / 'index.html').read_text('utf-8')
    ok('APP_VERSION = %s' % VERSION, "APP_VERSION = '%s'" % VERSION in src, '')
    ok('build.gradle versionCode 52 / versionName 9.15.261216',
       'versionCode 52' in gradle and 'versionName "9.15.261216"' in gradle, '')
    ok('index.html 视口去掉 maximum-scale / user-scalable',
       'maximum-scale' not in html and 'user-scalable' not in html and 'viewport-fit=cover' in html, '')
    ok('Store 写入等事务提交 + setMany 同事务写多键',
       'tx.oncomplete' in src and 'async setMany(pairs)' in src, '')
    ok('版本化键与前缀就位', 'bundle:active' in src and 'bundle:previous' in src and "'shard8:'" in src, '')
    ok('sha256 校验与纯 JS 兜底就位', 'verifySha256' in src and 'sha256BytesSync' in src, '')

    pkA = make_pkg('aaaaaaaaaaaa')
    pkB = make_pkg('bbbbbbbbbbbb', docs_sha_override='0' * 64)
    pkC = make_pkg('cccccccccccc')
    pkD = make_pkg('dddddddddddd', shard_body_override='{"v":3,"kind":"shard","shard":"s01","tampered":true}')
    pkD_shard_text = pkD['shard_text']
    for pk in (pkA, pkB, pkC, pkD):
        pk['docs_sha_actual'] = hashlib.sha256(pk['docs_text'].encode('utf-8')).hexdigest()

    httpd = serve()
    from playwright.sync_api import sync_playwright
    errs = []
    page_errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True,
                                  has_touch=True, device_scale_factor=2)

        def route_handler(route):
            url = route.request.url
            cors = {'Access-Control-Allow-Origin': '*', 'Content-Type': 'application/json'}
            for pk in (pkA, pkB, pkC, pkD):
                b = pk['base']
                if url == b + '/docs.json':
                    return route.fulfill(status=200, headers=cors, body=pk['docs_text'])
                if url == b + '/shards/s01.json':
                    return route.fulfill(status=200, headers=cors, body=pk['shard_text'])
                if url == b + '/kernel.json':
                    return route.fulfill(status=200, headers=cors, body=pk['kernel_text'])
            if url == 'https://example.test/manifest_tampered.json':
                body = dumps({'schema': 1, 'hash': pkC['rid'], 'kernel_url': pkC['base'] + '/kernel.json',
                              'kernel_sha256': 'f' * 64, 'docs_sha256': pkC['docs_sha_actual']})
                return route.fulfill(status=200, headers=cors, body=body)
            return route.abort()

        ctx.route('https://example.test/**', route_handler)
        page = ctx.new_page()
        page.set_default_timeout(60000)
        page.on('pageerror', lambda e: errs.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.evaluate(CLEAR)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.evaluate("() => { State.settings.syncUrlCustom = true; }")

        # 1) 正常同步 pkA：版本化键落盘
        page.evaluate("(u) => { Sync.result = null; Sync.error = ''; startSync(u); }", pkA['base'] + '/kernel.json')
        r = page.evaluate(WAIT_SYNC)
        st = page.evaluate(STATE)
        ok('pkA 同步成功', not r['err'] and r['hash'] == pkA['rid'] and r['resHash'] == pkA['rid'], r)
        ok('active 指针指向 pkA', (st['active'] or {}).get('rid') == pkA['rid'], st['active'])
        ok('写入 bundle:<rid>:kernel 与 docs',
           ('bundle:%s:kernel' % pkA['rid']) in st['keys'] and ('bundle:%s:docs' % pkA['rid']) in st['keys'], st['keys'])
        ok('分片写入 shard8:<rid>:s01', ('shard8:%s:s01' % pkA['rid']) in st['keys'], st['keys'])
        ok('不再写入旧键 k7 / d7 / shard7:*',
           'k7' not in st['keys'] and 'd7' not in st['keys'] and not any(k.startswith('shard7:') for k in st['keys']),
           st['keys'])

        # 2) docs sha256 不符：拒绝写入，active 仍是 pkA
        page.evaluate("(u) => { Sync.result = null; Sync.error = ''; startSync(u); }", pkB['base'] + '/kernel.json')
        r = page.evaluate(WAIT_SYNC)
        st = page.evaluate(STATE)
        ok('docs sha256 不符时报错并说明原因', bool(r['err']) and ('sha256' in r['err'] or '校验' in r['err']), r['err'])
        ok('docs 校验失败后 active 仍为 pkA', (st['active'] or {}).get('rid') == pkA['rid'] and st['hash'] == pkA['rid'], st['active'])
        ok('失败版本 pkB 的键未被写入', ('bundle:%s:kernel' % pkB['rid']) not in st['keys']
           and not any(k.startswith('shard8:%s:' % pkB['rid']) for k in st['keys']), '')

        # 3) 清单 kernel_sha256 不符：拒绝写入，active 仍是 pkA
        page.evaluate("() => { Sync.result = null; Sync.error = ''; startSync('https://example.test/manifest_tampered.json'); }")
        r = page.evaluate(WAIT_SYNC)
        st = page.evaluate(STATE)
        ok('清单 kernel_sha256 不符时报错', bool(r['err']) and ('主数据包' in r['err'] and ('sha256' in r['err'] or '校验' in r['err'])), r['err'])
        ok('kernel 校验失败后 active 仍为 pkA', (st['active'] or {}).get('rid') == pkA['rid'] and st['hash'] == pkA['rid'], st['active'])

        # 4) 分片 sha256 不符：不落盘、计入失败，但 kernel/docs 已提交为 pkD
        page.evaluate("(u) => { Sync.result = null; Sync.error = ''; startSync(u); }", pkD['base'] + '/kernel.json')
        r = page.evaluate(WAIT_SYNC)
        st = page.evaluate(STATE)
        ok('pkD 主包与正文包同步成功', not r['err'] and r['hash'] == pkD['rid'], r)
        ok('分片校验失败计入 shardsFailed=1 且 ok=0', r.get('shardsFailed') == 1 and r.get('shardsOk') == 0, r)
        ok('被篡改分片未落盘', ('shard8:%s:s01' % pkD['rid']) not in st['keys'], st['keys'])
        ok('pkD 生效且 previous 记为 pkA',
           (st['active'] or {}).get('rid') == pkD['rid'] and (st['prev'] or {}).get('rid') == pkA['rid'], st)

        # 5) active 的 kernel 丢失 → 重启回退 previous（pkA）并把指针切回
        page.evaluate("async (rid) => { await Store.del('bundle:' + rid + ':kernel'); }", pkD['rid'])
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.wait_for_timeout(400)
        st = page.evaluate(STATE)
        ok('重启检测到 active 损坏并回退到上一版 pkA',
           st['hash'] == pkA['rid'] and (st['active'] or {}).get('rid') == pkA['rid'], st['active'])
        ok('回退后页面无报错', not errs, errs[:2])

        # 6) 旧版 k7/d7 → 首次启动自动迁移进 bundle:<hash>:*
        page.evaluate(CLEAR)
        legacy_k = {'format': 'v7', 'kind': 'kernel', 'meta': {'schema': 7, 'hash': 'legacy123456', 'counts': {}},
                    'stocks': [], 'concepts': [], 'links': [], 'ths_index': [], 'shards': {}}
        legacy_d = {'format': 'v7', 'kind': 'docs', 'notes': [], 'reports': [], 'excerpts': [],
                    'meta': {'notes': 0, 'excerpts': 0, 'reports': 0}}
        page.evaluate("""async ([k, d]) => {
          await Store.set('k7', k); await Store.set('d7', d);
        }""", [legacy_k, legacy_d])
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.wait_for_timeout(400)
        st = page.evaluate(STATE)
        ok('旧 k7 自动迁移为 bundle:legacy123456:kernel',
           st['hash'] == 'legacy123456' and 'bundle:legacy123456:kernel' in st['keys']
           and (st['active'] or {}).get('rid') == 'legacy123456', st['active'])
        ok('旧 d7 自动迁移为 bundle:legacy123456:docs', 'bundle:legacy123456:docs' in st['keys'], st['keys'])

        ok('全程无 pageerror', not errs, errs[:2])
        browser.close()
    httpd.shutdown()

    passed = sum(1 for x in results if x['ok'])
    print('\n%d/%d 通过' % (passed, len(results)))
    (ROOT / 'report_v914_hardening.json').write_text(
        json.dumps({'passed': passed, 'total': len(results), 'items': results}, ensure_ascii=False, indent=1), 'utf-8')
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())