#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.11 回归：同步入口改为固定「版本清单」，纯数据日更不再依赖 APK 里的 kernel 短链。

场景：
  1) 常量：DEFAULT_SYNC == SYNC_MANIFEST_URL（jsDelivr 固定地址），vc47 的 kernel 短链进 LEGACY_SYNC；
  2) 干净安装：默认 syncUrl 即清单入口；
  3) 旧安装（vc47 存的是 gDUPe23cRL、无自定义标记）→ 启动后自动变成清单入口；
  4) 真实走清单同步：Sync.result.viaManifest=true、hash cd6eb859f8fb、lastKernelUrl 记下清单里的 kernel、
     settings.syncUrl 仍是清单地址（不会被写回 kernel 直链）；
  5) 清单全部不可达（拦截 4 个镜像）且本机无 lastKernelUrl → 兜底 FALLBACK_KERNEL_URL 仍能完成；
  6) 用户自定义地址失败 → 直接报错，不悄悄兜底换地址。

跑法：cd stockdb/android/verify && PW_PORT=8793 python3 verify_v911_manifest.py
"""
import json
import os
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
PORT = int(os.environ.get('PW_PORT', '8793'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
OUT = ROOT / 'shots_v911'
results = []

OLD_KERNEL = 'https://aka.doubaocdn.com/s/gDUPe23cRL'
NEW_KERNEL = 'https://aka.doubaocdn.com/s/cU5IrVa54q'
EXPECT_HASH = 'cd6eb859f8fb'
MANIFEST_URL = 'https://cdn.jsdelivr.net/gh/liu06181993/stockdb-manifest@main/manifest.json'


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

WRITE_SETTINGS = """
async (patch) => {
  const db = await new Promise((res) => {
    const q = indexedDB.open('stockdb', 1);
    q.onupgradeneeded = () => q.result.createObjectStore('kv');
    q.onsuccess = () => res(q.result);
  });
  const cur = await new Promise((res) => {
    const t = db.transaction('kv', 'readonly').objectStore('kv').get('settings');
    t.onsuccess = () => res(t.result || null); t.onerror = () => res(null);
  });
  const next = Object.assign({}, cur || {}, patch);
  for (const k of Object.keys(patch)) if (patch[k] === null) delete next[k];
  await new Promise((r) => {
    const t = db.transaction('kv', 'readwrite').objectStore('kv').put(next, 'settings');
    t.onsuccess = () => r(1); t.onerror = () => r(0);
  });
  return next;
}
"""

WAIT_SYNC = """
async () => {
  for (let i = 0; i < 240; i++) {
    if (!Sync.running && (Sync.result || Sync.error)) break;
    await new Promise((r) => setTimeout(r, 500));
  }
  await new Promise((r) => setTimeout(r, 800));
  const s = State.settings;
  const r = Sync.result || {};
  return { err: Sync.error, phase: Sync.phase, via: !!r.viaManifest, fb: !!r.fallback,
           hash: r.hash || '', skipped: !!r.skipped, kurl: s.lastKernelUrl || '',
           syncUrl: s.syncUrl, custom: s.syncUrlCustom, off: s.lastOfflineUrl || '',
           date: s.lastDataDate || '', dbHash: (DB.meta && DB.meta.hash) || '' };
}
"""


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    src = (WWW / 'app.js').read_text('utf-8')
    ok('源码含固定清单地址', 'SYNC_MANIFEST_URL' in src and 'stockdb-manifest' in src, '')
    ok('源码含兜底 kernel', OLD_KERNEL in src and 'FALLBACK_KERNEL_URL' in src, '')
    ok('vc47 的 kernel 短链已并入 LEGACY_SYNC 迁移', ("'%s'," % OLD_KERNEL) in src.split('const LEGACY_SYNC')[1][:400], '')
    ok('versionCode 52 / versionName 9.15.261216',
       'versionCode 52' in (ROOT.parent / 'app' / 'build.gradle').read_text('utf-8') and
       "versionName \"9.15.261216\"" in (ROOT.parent / 'app' / 'build.gradle').read_text('utf-8'), '')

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

        consts = page.evaluate("""() => ({ def: DEFAULT_SYNC, m: SYNC_MANIFEST_URL, fb: FALLBACK_KERNEL_URL,
            mirrors: SYNC_MANIFEST_MIRRORS.slice(), url: State.settings.syncUrl, ver: APP_VERSION })""")
        ok('DEFAULT_SYNC 即固定清单地址', consts['def'] == consts['m'] == MANIFEST_URL, consts['def'])
        ok('清单有 6 个镜像（含 2 个国内可达代理）', len(consts['mirrors']) == 6, len(consts['mirrors']))
        ok('干净安装默认同步地址＝清单', consts['url'] == MANIFEST_URL, consts['url'])
        ok('APP_VERSION = 9.15.261216', consts['ver'] == '9.15.261216', consts['ver'])

        # 3) vc47 旧安装迁移
        page.evaluate(WRITE_SETTINGS, {'syncUrl': OLD_KERNEL, 'syncUrlCustom': None})
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.wait_for_timeout(300)
        mig = page.evaluate("() => ({ url: State.settings.syncUrl, custom: State.settings.syncUrlCustom })")
        ok('vc47 旧地址自动升级为清单入口', mig['url'] == MANIFEST_URL and mig['custom'] is not True, mig)

        # 4) 真实走清单同步
        page.evaluate("() => startSync(State.settings.syncUrl)")
        r = page.evaluate(WAIT_SYNC)
        ok('清单同步成功', not r['err'] and r['dbHash'] == EXPECT_HASH, r)
        ok('标记为经清单同步（viaManifest）', r['via'] is True, r)
        ok('lastKernelUrl 记下清单里的 kernel', r['kurl'] == NEW_KERNEL, r['kurl'])
        ok('syncUrl 保持清单地址不回写 kernel', r['syncUrl'] == MANIFEST_URL, r['syncUrl'])
        ok('记下清单里的离线包与数据日', r['off'] == 'https://aka.doubaocdn.com/s/cJTLxKRluL' and r['date'] == '2026-12-15', r)
        rec = page.evaluate("() => ({ run: ((DB.rec || {}).meta || {}).run_date, items: ((DB.rec || {}).items || []).length })")
        ok('机会页数据为 2026-12-15', rec['run'] == '2026-12-15' and rec['items'] > 0, rec)

        # 5) 清单全部不可达 → 兜底（本机也无 lastKernelUrl）
        page.evaluate("() => { State.settings.lastKernelUrl = ''; }")
        ctx.route('**/manifest.json*', lambda route: route.abort())
        page.evaluate("() => startSync(State.settings.syncUrl)")
        r2 = page.evaluate(WAIT_SYNC)
        ok('清单不可达时兜底内置 kernel 完成', not r2['err'] and r2['fb'] is True and r2['hash'] == EXPECT_HASH
           and r2['kurl'] == consts['fb'], r2)
        ctx.unroute('**/manifest.json*')

        # 6) 自定义地址失败不兜底
        page.evaluate(WRITE_SETTINGS, {'syncUrl': 'https://aka.doubaocdn.com/s/thislinkdoesnotexist', 'syncUrlCustom': True})
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.evaluate("() => startSync(State.settings.syncUrl)")
        r3 = page.evaluate(WAIT_SYNC)
        ok('自定义地址失败直接报错、不回落兜底', bool(r3['err']) and r3['fb'] is not True, r3['err'])
        ok('自定义地址保留未被改写', r3['syncUrl'] == 'https://aka.doubaocdn.com/s/thislinkdoesnotexist', r3['syncUrl'])

        ok('无 pageerror', not errs, errs[:2])
        browser.close()
    httpd.shutdown()

    passed = sum(1 for x in results if x['ok'])
    print('\n%d/%d 通过' % (passed, len(results)))
    (ROOT / 'report_v911_manifest.json').write_text(
        json.dumps({'passed': passed, 'total': len(results), 'items': results}, ensure_ascii=False, indent=1), 'utf-8')
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())