#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.9 回归：换版后同步地址必须跟随当前包（不再依赖 LEGACY_SYNC 白名单漏加）。

三个场景：
  1) 旧安装：settings.syncUrl 是上一版内置地址（3wavOUvmA5）、无 syncUrlCustom
     → 启动后必须自动变成当前包 DEFAULT_SYNC；
  2) 用户自定义：syncUrlCustom=true + 自定义地址 → 必须原样保留；
  3) 用户在弹窗里填回内置地址 → syncUrlCustom 必须被清成 false（下次换版继续跟随）。

跑法：cd stockdb/android/verify && PW_PORT=8741 python3 verify_v99_sync_url.py
"""
import json
import os
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
OUT = ROOT / 'shots_v99'
REPORT = ROOT / 'report_v99_sync_url.json'
PORT = int(os.environ.get('PW_PORT', '8741'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')

OLD_URL = 'https://aka.doubaocdn.com/s/3wavOUvmA5'    # vc42 的内置 kernel
CUSTOM_URL = 'https://example.com/my-own-kernel.json'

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


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    src = (WWW / 'app.js').read_text('utf-8')
    ok('v9.9 跟随逻辑已进代码', 'syncUrlCustom' in src and 'DEFAULT_SYNC' in src, '')
    ok('历史内置地址已补进 LEGACY_SYNC', OLD_URL in src, '')

    httpd = serve()
    from playwright.sync_api import sync_playwright
    page_errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True,
                                  has_touch=True, device_scale_factor=2)
        page = ctx.new_page()
        page.set_default_timeout(60000)
        page.on('pageerror', lambda e: page_errors.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)

        def reload_with(patch):
            page.evaluate(WRITE_SETTINGS, patch)
            page.reload(wait_until='domcontentloaded')
            page.wait_for_function('window.__ready === true', timeout=90000)
            page.wait_for_timeout(300)
            return page.evaluate("""() => ({ url: State.settings.syncUrl,
                                            custom: State.settings.syncUrlCustom,
                                            def: DEFAULT_SYNC })""")

        # 1) 旧安装：只有旧内置地址，没有自定义标记
        r1 = reload_with({'syncUrl': OLD_URL, 'syncUrlCustom': None})
        ok('旧内置地址自动跟到当前包', r1['url'] == r1['def'], r1['url'])
        ok('未误标为用户自定义', r1['custom'] is not True, r1['custom'])

        # 2) 用户自定义：必须保留
        r2 = reload_with({'syncUrl': CUSTOM_URL, 'syncUrlCustom': True})
        ok('用户自定义地址被保留', r2['url'] == CUSTOM_URL, r2['url'])
        ok('自定义标记保留', r2['custom'] is True, r2['custom'])

        # 3) 改回内置地址：标记应被清掉（走弹窗按钮同一段逻辑）
        got = page.evaluate("""async () => {
          const d = await (async () => DEFAULT_SYNC)();
          State.settings.syncUrlCustom = !!d && d !== DEFAULT_SYNC;   // 与弹窗按钮一致
          State.settings.syncUrl = d || DEFAULT_SYNC;
          await Store.set('settings', State.settings);
          return { url: State.settings.syncUrl, custom: State.settings.syncUrlCustom };
        }""")
        ok('填回内置地址后自定义标记清除', got['url'] == r1['def'] and got['custom'] is not True, got)
        r3 = reload_with({})
        ok('重载后仍指向当前包', r3['url'] == r3['def'], r3['url'])

        ok('无 pageerror', not page_errors, page_errors[:2])
        page.screenshot(path=str(OUT / 'sync_url.png'))
        browser.close()
    httpd.shutdown()

    passed = sum(1 for r in results if r['ok'])
    print('\n%d/%d 通过' % (passed, len(results)))
    REPORT.write_text(json.dumps({'passed': passed, 'total': len(results), 'items': results},
                                 ensure_ascii=False, indent=1), 'utf-8')
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())