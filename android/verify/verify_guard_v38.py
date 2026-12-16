#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3.8 导入幂等守卫验收（Playwright + 真实离线包 + 本地 IndexedDB）

背景：数据层无重复，但每次导入都把 3MB 快照 + 47 条分片整体重写一遍，
IndexedDB（LevelDB）旧版本页不立刻回收 → 真机实测每导一次 +0.11MB。
v3.8 加「同 hash + 分片齐全 → 不写库」守卫。

断言：
  G1 首次全量导入：写入成功，links/excerpts/cacheKeys 正确
  G2 同 hash 再导一次：kind=skipped，用法增量 ≤ 0.02MB，且 setData/persistShardCache/applySnapshot 调用 0 次
  G3 同 hash 连续导 3 次：增量仍 ≤ 0.02MB/次（不累积）
  G4 异 hash（篡改 meta.hash）：正常全量导入并生效
  G5 强制重导（force=true）：覆盖成功，links/excerpts/cacheKeys 不变
  G6 分片残缺时（删 5 片缓存）同 hash 不再跳过（why=cache）
  G7 Sync.phase / toast 有明确文案，不静默
  G8 全程无未捕获异常
"""
import gzip
import http.server
import json
import os
import socketserver
import sys
import threading
from pathlib import Path

from inject_v7 import load_pkg

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
DATA = ROOT.parent.parent
OFFLINE = DATA / 'sync' / 'mobile' / 'offline' / 'full.ndjson.gz'
SHOTS = ROOT / 'shots' / 'v38'
REPORT = ROOT / 'report_v38_guard.json'
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
PORT = int(os.environ.get('PW_PORT', '8831'))

results = []


def ok(name, passed, detail=''):
    results.append({'name': name, 'ok': bool(passed), 'detail': str(detail)[:800]})
    print(('  PASS  ' if passed else '  FAIL  ') + name + (('  — ' + str(detail)[:320]) if detail else ''))
    return passed


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(WWW), **k)

    def log_message(self, *a):
        pass


def build_offline():
    """v7 离线全量包：第 1 行 kernel（kind=kernel），第 2 行 docs（kind=docs），其后 47 行分片。
    优先用已生成的 sync/mobile/offline/full.ndjson.gz；缺失时由 kernel/docs/shards 现场拼。"""
    if OFFLINE.exists() and OFFLINE.stat().st_size > 1_000_000:
        return OFFLINE, 'existing'
    pkg = load_pkg()
    lines = [json.dumps(pkg['kernel'], ensure_ascii=False),
             json.dumps(pkg['docs'], ensure_ascii=False)]
    n = 0
    for obj in pkg['shards'].values():
        lines.append(json.dumps(obj, ensure_ascii=False))
        n += 1
    OUT = ROOT / 'shots' / 'v38' / 'full_local.ndjson.gz'
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT, 'wt', encoding='utf-8') as fh:
        fh.write('\n'.join(lines) + '\n')
    return OUT, 'built(%d shards)' % n

# 统计写库调用次数：包一层 setData / persistShardCache / applySnapshot / Store.set
SPY = """
() => {
  window.__spy = { setData: 0, persist: 0, apply: 0, storeSet: 0, importStream: 0 };
  const w = (name, key) => {
    const orig = window[name];
    if (typeof orig !== 'function') return;
    window[name] = function () { window.__spy[key]++; return orig.apply(this, arguments); };
  };
  w('setData', 'setData');
  w('persistShardCache', 'persist');
  w('applySnapshot', 'apply');
  w('importStream', 'importStream');
  const origSet = Store.set.bind(Store);
  Store.set = function () { window.__spy.storeSet++; return origSet.apply(Store, arguments); };
}
"""

USAGE = """async () => {
  const e = await navigator.storage.estimate();
  const keys = (await Store.keys('shard7:')).length;
  return { usage: e.usage || 0, quota: e.quota || 0, keys, links: DB.links.length,
           excerpts: typeof EXC !== 'undefined' ? EXC.size() : -1,
           hash: DB.meta.hash || '', phase: Sync.phase || '', running: !!Sync.running,
           loaded: (typeof Shards !== 'undefined' ? Shards.loaded.size : -1),
           counts: DB.meta.counts || {} };
}"""


def run_import(page, path):
    """把离线包交给页面按地址导入（走 importFromUrl 的真实路径：fetch + 流式解压 + 逐行解析）"""
    return page.evaluate("""async (url) => {
        try { await importFromUrl(url); return { err: '' }; }
        catch (e) { return { err: String(e && e.message || e) }; }
    }""", path)


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    offline, how = build_offline()
    size_mb = offline.stat().st_size / 1024 / 1024
    print('离线包：%s（%s，%.2f MB）' % (offline, how, size_mb))

    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    # 离线包同源提供（放到 www 下临时目录），避免跨域
    stage = WWW / '__v38'
    stage.mkdir(exist_ok=True)
    local_pkg = stage / 'full.ndjson.gz'
    local_pkg.write_bytes(offline.read_bytes())
    url = 'http://127.0.0.1:%d/__v38/full.ndjson.gz' % PORT

    from playwright.sync_api import sync_playwright

    errs = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 412, 'height': 915}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        ctx.grant_permissions(['persistent-storage']) if False else None
        page = ctx.new_page()
        page.set_default_timeout(60000)
        page.on('pageerror', lambda e: errs.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.evaluate("""() => new Promise((res) => { const r = indexedDB.deleteDatabase('stockdb'); r.onsuccess = r.onerror = r.onblocked = () => res(1); })""")
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.evaluate(SPY)

        # ---- G1 首次导入 ----
        page.evaluate("() => { Sync.t0 = Date.now(); }")
        run_import(page, url)
        page.wait_for_timeout(1500)
        s1 = page.evaluate(USAGE)
        page.wait_for_timeout(3000)      # 等后台预载分片
        s1 = page.evaluate(USAGE)
        # v7：离线包 47 片全部进内存，但落盘按 LRU 上限（默认 10），不再整包写 47 个键
        ok('G1 首次导入写入成功（47 片在内存、落盘 ≤10）',
           s1['links'] >= 63366 and s1['excerpts'] == 2785 and s1['keys'] <= 10 and s1['loaded'] == 47,
           {'links': s1['links'], 'excerpts': s1['excerpts'], 'keys': s1['keys'],
            'loaded': s1['loaded'], 'hash': s1['hash']})
        baseline = s1['usage']
        print('  基线 usage = %.3f MB' % (baseline / 1048576))

        # ---- G2 同 hash 再导一次：必须跳过 ----
        page.evaluate("() => { window.__spy = { setData: 0, persist: 0, apply: 0, storeSet: 0, importStream: 0 }; }")
        u0 = page.evaluate(USAGE)
        run_import(page, url)
        page.wait_for_timeout(1200)
        sp = page.evaluate("() => window.__spy")
        u1 = page.evaluate(USAGE)
        delta = (u1['usage'] - u0['usage']) / 1048576
        ok('G2 同 hash 导入被跳过（不写库）',
           sp['setData'] == 0 and sp['persist'] == 0 and sp['apply'] == 0,
           {'spy': sp, 'phase': u1['phase'], 'keys': u1['keys']})
        ok('G2 用量增量 ≤ 0.02MB', delta <= 0.02, 'Δ = %+.4f MB（改前约 +0.11 MB/次）' % delta)
        ok('G2 数据未变', u1['links'] >= 63366 and u1['excerpts'] == 2785 and u1['keys'] == u0['keys'], u1)
        ok('G2 phase 写明未重复写入', '未重复写入' in (u1['phase'] or ''), u1['phase'])
        page.screenshot(path=str(SHOTS / '01_skip_toast.png'))

        # ---- G3 连导 3 次不累积 ----
        deltas = []
        for i in range(3):
            a = page.evaluate(USAGE)
            run_import(page, url)
            page.wait_for_timeout(900)
            b = page.evaluate(USAGE)
            deltas.append(round((b['usage'] - a['usage']) / 1048576, 4))
        ok('G3 连导 3 次均跳过、无累积增长', all(d <= 0.02 for d in deltas) and page.evaluate('() => window.__spy.setData') == 0,
           {'deltas_MB': deltas, 'spy': page.evaluate('() => window.__spy')})

        # ---- G6 分片残缺 → 不跳过 ----
        deleted = page.evaluate("""async () => {
            const ks = await Store.keys('shard7:');
            const del = ks.slice(0, 5);
            for (const k of del) await Store.del(k);
            return del.map(k => k.slice('shard7:'.length));
        }""")
        keys_after_del = page.evaluate("async () => (await Store.keys('shard7:')).length")
        page.evaluate("() => { window.__spy = { setData: 0, persist: 0, apply: 0, storeSet: 0, importStream: 0 }; }")
        run_import(page, url)
        page.wait_for_timeout(1500)
        page.wait_for_timeout(2500)
        sp6 = page.evaluate('() => window.__spy')
        u6 = page.evaluate(USAGE)
        # v7 契约变更：幂等只看 hash（分片是 LRU，片数不代表完整性），所以同 hash 仍然跳过；
        # 残缺的分片改由「点开该概念时按需下载」补回，下面这条断言验证的正是补回这条路。
        ok('G6 分片残缺时同 hash 仍跳过（v7 幂等只看 hash）',
           sp6['apply'] == 0 and u6['links'] >= 63366,
           {'keys_before': keys_after_del, 'apply': sp6['apply'], 'links': u6['links']})
        cid6 = page.evaluate("(() => { const sid = %s; const m = DB.shards[sid]; return m && m.cids && m.cids[0]; })()"
                             % json.dumps(deleted[0] if deleted else ''))
        if cid6 is not None:
            # 内存里 47 片都在，点开概念直接命中内存、不会重新落盘——这正是 v7 的预期。
            # 真正的「按需补齐」发生在冷启动后（内存为空、缓存缺片）：重载页面再点开该概念。
            page.reload(wait_until='domcontentloaded')
            page.wait_for_function('window.__ready === true', timeout=60000)
            page.evaluate(SPY)          # 重载后全局被清空，重新挂钩再继续后面的 G5/G4/G9
            loaded0 = page.evaluate('() => Shards.loaded.size')
            keys0 = page.evaluate("async () => (await Store.keys('shard7:')).length")
            page.evaluate("ensureShard(%d)" % cid6)
            page.wait_for_timeout(4000)
            st6 = page.evaluate("(sid) => Shards.status.get(sid)", deleted[0])
            back = page.evaluate("async (sid) => (await Store.keys('shard7:' + sid)).length", deleted[0])
            lk = page.evaluate("(cid) => DB.links.length", cid6)
            ok('G6 冷启动后按需补齐：点开概念即下载并落盘该分片',
               st6 == 'ok' and back == 1 and lk > 0,
               {'sid': deleted[0], 'cid': cid6, 'loaded_before': loaded0, 'keys_before': keys0,
                'status': st6, 'cache_back': back, 'links': lk})

        # ---- G5 强制重导 ----
        page.evaluate("() => { window.__spy = { setData: 0, persist: 0, apply: 0, storeSet: 0, importStream: 0 }; }")
        page.evaluate("""async (url) => { try { await importFromUrl(url, { force: true }); } catch (e) {} }""", url)
        page.wait_for_timeout(1500)
        page.wait_for_timeout(2500)
        sp5 = page.evaluate('() => window.__spy')
        u5 = page.evaluate(USAGE)
        ok('G5 强制重导真的整库重写', sp5['apply'] >= 1,
           {'apply': sp5['apply'], 'persist': sp5['persist']})
        ok('G5 强制重导后数据一致', u5['links'] >= 63366 and u5['excerpts'] == 2785 and u5['keys'] <= 10, u5)

        # ---- G4 异 hash 正常导入 ----
        page.evaluate("""async () => {
            /* 篡改本地 hash，模拟「另一份新包」。
               注意：导入后 k7 里是 gzip 字节，不能直接读出来改对象；
               幂等守卫比对的就是内存里的 DB.meta.hash，这里只改内存。 */
            DB.meta.hash = 'ffffffffffff';
            window.__spy = { setData: 0, persist: 0, apply: 0, storeSet: 0, importStream: 0 };
        }""")
        run_import(page, url)
        page.wait_for_timeout(1500)
        page.wait_for_timeout(2500)
        sp4 = page.evaluate('() => window.__spy')
        u4 = page.evaluate(USAGE)
        ok('G4 异 hash 正常全量导入', sp4['apply'] >= 1 and u4['hash'] and u4['hash'] != 'ffffffffffff',
           {'apply': sp4['apply'], 'hash': u4['hash']})
        ok('G4 导入后数据正确', u4['links'] >= 63366 and u4['excerpts'] == 2785 and u4['keys'] <= 10, u4)

        # ---- G9 文件导入这条路同样受守卫保护 + 二次确认弹层 ----
        page.evaluate("() => { window.__spy = { setData: 0, persist: 0, apply: 0, storeSet: 0, importStream: 0 }; }")
        u9a = page.evaluate(USAGE)
        page.set_input_files('#fileInput', str(local_pkg))
        page.wait_for_timeout(1800)
        sp9 = page.evaluate('() => window.__spy')
        u9b = page.evaluate(USAGE)
        ok('G9 文件导入同 hash 也跳过（不写库）',
           sp9['apply'] == 0 and sp9['setData'] == 0 and sp9['importStream'] == 1,
           {'spy': sp9, 'phase': u9b['phase']})
        ok('G9 文件导入跳过时用量不涨', (u9b['usage'] - u9a['usage']) / 1048576 <= 0.02,
           'Δ = %+.4f MB' % ((u9b['usage'] - u9a['usage']) / 1048576))
        # 第二次选同一个文件 → 弹「本地已是同一版本」确认层
        page.set_input_files('#fileInput', str(local_pkg))
        page.wait_for_timeout(1500)
        sheet_txt = page.evaluate("() => { const el = document.querySelector('#sheetHost .sheet'); return el ? el.innerText : ''; }")
        ok('G9 第二次选择弹「本地已是同一版本」确认层',
           '本地已是同一版本' in sheet_txt and '仍然导入' in sheet_txt, sheet_txt[:160])
        page.screenshot(path=str(SHOTS / '02_force_confirm.png'))
        page.evaluate("() => closeAllSheets()")
        page.wait_for_timeout(200)

        ok('G8 全程无未捕获异常', not errs, errs[:3])
        browser.close()

    httpd.shutdown()
    try:
        local_pkg.unlink()
        stage.rmdir()
    except Exception:
        pass
    passed = sum(1 for r in results if r['ok'])
    REPORT.write_text(json.dumps({'passed': passed, 'total': len(results), 'results': results},
                                 ensure_ascii=False, indent=1), 'utf-8')
    print('%d/%d 通过；报告 %s' % (passed, len(results), REPORT))
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
