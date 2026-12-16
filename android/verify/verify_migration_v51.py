#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v5.1 迁移路径验证：v4.1 旧包（snapshot + shard:*）→ 弹一次说明 → 首次同步整包替换并清旧键。

跑法：cd android/verify && PW_PORT=8545 python3 verify_migration_v51.py
断言：
  M1 只有旧 snapshot 时，App 正常启动且数据可用（links_ths 读数来自 meta.counts）
  M2 首次启动弹「存储格式已升级」说明（不静默迁移）
  M3 说明只弹一次（v7Notice 记忆）
  M4 首次同步后：k7/d7 存在，snapshot 与 shard:* 全部消失
  M5 settings / recent / changes 未被清（用户数据不静默删除）
"""
import json
import os
import threading
import time
from pathlib import Path

import http.server
import socketserver

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
DATA = ROOT.parent.parent / 'sync' / 'mobile'
OLD = Path('/tmp/mobile_v41_backup')
PORT = int(os.environ.get('PW_PORT', '8545'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
SYNC_URL = 'https://aka.doubaocdn.com/s/qrnT9wEcpZ'
results = []


def ok(name, passed, detail=''):
    results.append({'name': name, 'ok': bool(passed), 'detail': str(detail)[:400]})
    print(('  PASS  ' if passed else '  FAIL  ') + name + (('  - ' + str(detail)[:240]) if detail else ''))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(WWW), **k)

    def log_message(self, *a):
        pass


socketserver.TCPServer.allow_reuse_address = True
httpd = socketserver.TCPServer(('127.0.0.1', PORT), Handler)
threading.Thread(target=httpd.serve_forever, daemon=True).start()

INJECT_OLD = """async (p)=>{const db=await new Promise((res,rej)=>{const r=indexedDB.open('stockdb',1);r.onupgradeneeded=()=>r.result.createObjectStore('kv');r.onsuccess=()=>res(r.result);r.onerror=()=>rej(r.error);});
const put=(k,v)=>new Promise(res=>{const t=db.transaction('kv','readwrite').objectStore('kv').put(v,k);t.onsuccess=()=>res(1);t.onerror=()=>res(0);});
await put('snapshot',p.core); await put('settings',p.settings); await put('recent',p.recent); await put('changes',p.changes);
let n=0; for(const [k,v] of Object.entries(p.shards)) n+=await put(k,v); return n;}"""

KEYS = """(async()=>{const db=await new Promise(r=>{const q=indexedDB.open('stockdb',1);q.onsuccess=()=>r(q.result);});
 return await new Promise(r=>{const t=db.transaction('kv','readonly').objectStore('kv').getAllKeys();t.onsuccess=()=>r(t.result.map(String));});})()"""


def main():
    if not (OLD / 'core.json').exists():
        print('缺少 v4.1 旧包备份，跳过迁移验证'); return 0
    core = json.loads((OLD / 'core.json').read_text('utf-8'))
    shards = {}
    for f in sorted((OLD / 'shards').glob('s*.json')):
        obj = json.loads(f.read_text('utf-8'))
        shards['shard:' + (obj.get('shard') or f.stem)] = obj
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = b.new_context(viewport={'width': 412, 'height': 915}, device_scale_factor=2,
                            is_mobile=True, has_touch=True)
        pg = ctx.new_page(); pg.set_default_timeout(30000)
        errs = []
        pg.on('pageerror', lambda e: errs.append(str(e)))
        pg.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        pg.wait_for_function('window.__ready === true', timeout=40000)
        pg.evaluate(INJECT_OLD, {'core': core, 'shards': shards,
                                 'settings': {'theme': 'auto', 'syncUrl': 'https://aka.doubaocdn.com/s/xrsVzD56PU'},
                                 'recent': ['平台经济'], 'changes': [{'op': 'test', 'table': 'notes', 'data': {}, 'ts': '2026-12-10T00:00:00Z'}]})
        pg.reload(wait_until='domcontentloaded')
        pg.wait_for_function('window.__ready === true', timeout=40000)
        pg.wait_for_timeout(900)
        st = pg.evaluate("({stocks: DB.stocks.size, links: DB.meta.counts && DB.meta.counts.links_ths, notes: DB.notes.size})")
        ok('M1 旧包能正常启动且数据可用', st['stocks'] > 5000 and st['links'] == 63352, st)
        sheet = pg.evaluate("(() => { const s = document.querySelector('#sheetHost .sheet'); return s ? s.textContent.replace(/\\s+/g,' ').slice(0,120) : ''; })()")
        ok('M2 首次启动弹出迁移说明', '存储格式已升级' in sheet, sheet)
        pg.reload(wait_until='domcontentloaded')
        pg.wait_for_function('window.__ready === true', timeout=40000)
        pg.wait_for_timeout(900)
        sheet2 = pg.evaluate("(() => { const s = document.querySelector('#sheetHost .sheet'); return s ? s.textContent.slice(0,60) : ''; })()")
        ok('M3 说明只弹一次', '存储格式已升级' not in sheet2, sheet2 or '(无弹层)')

        # 走真实同步完成迁移
        pg.evaluate("document.querySelectorAll('#sheetHost .sheet-mask').forEach(m => m.remove())")
        pg.evaluate("State.settings.syncUrl = %r" % SYNC_URL)
        pg.evaluate("startSync(%r)" % SYNC_URL)
        pg.wait_for_function('Sync.running === false', timeout=180000)
        pg.wait_for_timeout(1500)
        keys = pg.evaluate(KEYS)
        old = [k for k in keys if k == 'snapshot' or k.startswith('shard:')]
        ok('M4 同步后 k7/d7 存在且旧键全清',
           'k7' in keys and 'd7' in keys and not old, 'keys=%d 旧键=%s' % (len(keys), old))
        keep = pg.evaluate("Promise.all([Store.get('settings'), Store.get('recent'), Store.get('changes')])")
        ok('M5 settings/recent/changes 未被清',
           bool(keep[0]) and keep[1] == ['平台经济'] and len(keep[2] or []) >= 1,
           'settings=%s recent=%s changes=%s' % (bool(keep[0]), keep[1], len(keep[2] or [])))
        ok('无 JS 运行时错误', not errs, errs[:2])
        b.close()
    httpd.shutdown()
    bad = [r for r in results if not r['ok']]
    Path(ROOT / 'report_v51_migration.json').write_text(
        json.dumps({'results': results}, ensure_ascii=False, indent=1), 'utf-8')
    print('\n%d 项，失败 %d 项' % (len(results), len(bad)))
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
