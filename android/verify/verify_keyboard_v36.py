#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3.6 键盘/重绘 P0 的主控自测（我会自己跑这一份作为出包门禁）

断言：
  K1 点搜索框能聚焦
  K2 逐字符输入 5 个字不吞字
  K3 软键盘弹出（视口高度 915→457）不重绘、输入框是同一个 DOM 节点、焦点与 value 都在
  K4 键盘收起（457→915）同样不重绘、不丢焦点
  K5 宽度变化（412→900）必须重绘（横竖屏/分屏），且重绘次数 +1
  K6 重绘后焦点/取值/选区原样恢复（构造：输入中切换 seg 触发 render）
  K7 重绘期间被再次触发的 render 被丢弃（防重入），不产生嵌套重绘 / 死循环
  K8 全程无未捕获异常
"""
import http.server
import json
import os
import socketserver
import threading
from pathlib import Path

from inject_v7 import load_pkg, INJECT_JS

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
SHOTS = ROOT / 'shots' / 'v36'
REPORT = ROOT / 'report_v36_keyboard.json'
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
PORT = int(os.environ.get('PW_PORT', '8793'))

results = []


def ok(name, passed, detail=''):
    results.append({'name': name, 'ok': bool(passed), 'detail': str(detail)[:600]})
    print(('  PASS  ' if passed else '  FAIL  ') + name + (('  — ' + str(detail)[:300]) if detail else ''))
    return passed


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(WWW), **k)

    def log_message(self, *a):
        pass


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    pkg = load_pkg()
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()

    from playwright.sync_api import sync_playwright

    errs = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 412, 'height': 915}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        page = ctx.new_page()
        page.set_default_timeout(20000)
        page.on('pageerror', lambda e: errs.append(str(e)))

        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=30000)
        page.evaluate(INJECT_JS, pkg)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_timeout(300)

        # 给 render 计数（顶层 function 声明挂在 window 上，重新赋值即替换全局绑定）
        page.evaluate("""() => {
            const orig = window.render;
            window.__rc = 0;
            window.render = function () { window.__rc++; return orig.apply(this, arguments); };
        }""")

        page.evaluate("go('search')")
        page.wait_for_timeout(300)
        page.click('#searchInput')
        page.wait_for_timeout(200)
        ok('K1 点搜索框能聚焦', page.evaluate("document.activeElement && document.activeElement.id") == 'searchInput',
           page.evaluate("document.activeElement && document.activeElement.id"))

        page.evaluate("document.getElementById('searchInput').dataset.tok = 'node-A'")
        page.keyboard.type('万科A', delay=60)
        val = page.evaluate("document.getElementById('searchInput').value")
        ok('K2 连续输入 3 字不吞字', val == '万科A', repr(val))
        page.screenshot(path=str(SHOTS / '01_typing.png'))

        rc0 = page.evaluate('window.__rc')
        page.set_viewport_size({'width': 412, 'height': 457})   # 软键盘弹出（adjustResize）
        page.wait_for_timeout(400)
        st = page.evaluate("""() => ({
            rc: window.__rc,
            active: document.activeElement ? document.activeElement.id || document.activeElement.tagName : '',
            val: (document.getElementById('searchInput') || {}).value,
            tok: (document.getElementById('searchInput') || {dataset:{}}).dataset.tok || '',
            n: document.querySelectorAll('#searchInput').length,
            h: window.innerHeight,
        })""")
        ok('K3 键盘弹出不重绘', st['rc'] == rc0, 'render 调用 %s → %s' % (rc0, st['rc']))
        ok('K3 输入框仍是同一个 DOM 节点', st['tok'] == 'node-A' and st['n'] == 1, st)
        ok('K3 焦点仍在输入框', st['active'] == 'searchInput', st['active'])
        ok('K3 value 不丢', st['val'] == '万科A', repr(st['val']))
        page.screenshot(path=str(SHOTS / '02_keyboard_up.png'))

        page.set_viewport_size({'width': 412, 'height': 915})   # 键盘收起
        page.wait_for_timeout(400)
        st2 = page.evaluate("""() => ({
            rc: window.__rc,
            active: document.activeElement ? document.activeElement.id || document.activeElement.tagName : '',
            val: (document.getElementById('searchInput') || {}).value,
            tok: (document.getElementById('searchInput') || {dataset:{}}).dataset.tok || '',
        })""")
        ok('K4 键盘收起不重绘', st2['rc'] == rc0, 'render 调用 %s → %s' % (rc0, st2['rc']))
        ok('K4 焦点/value 仍在', st2['active'] == 'searchInput' and st2['val'] == '万科A', st2)

        # 宽度变化必须重绘（此时输入框已失焦：先点空白处）
        page.evaluate("document.activeElement && document.activeElement.blur()")
        page.wait_for_timeout(150)
        rc1 = page.evaluate('window.__rc')
        page.set_viewport_size({'width': 900, 'height': 915})
        page.wait_for_timeout(500)
        rc2 = page.evaluate('window.__rc')
        ok('K5 宽度变化触发重绘（横竖屏/分屏）', rc2 > rc1, 'render 调用 %s → %s' % (rc1, rc2))
        ok('K5 宽屏走双栏 detailPane', page.evaluate("!document.getElementById('detailPane').hidden"))
        page.screenshot(path=str(SHOTS / '03_wide.png'))
        page.set_viewport_size({'width': 412, 'height': 915})
        page.wait_for_timeout(400)

        # K6 重绘时焦点/取值/选区保全：在搜索框里设好选区，再用 seg 触发一次 render
        page.evaluate("go('search')")
        page.wait_for_timeout(300)
        page.click('#searchInput')
        page.keyboard.type('深圳华强', delay=40)
        page.wait_for_timeout(160)   # 等 110ms 防抖回调落进 State.filters.search.kw，再快照/重绘
        page.evaluate("""() => { const el = document.getElementById('searchInput'); el.setSelectionRange(2, 4); }""")
        before = page.evaluate("""() => { const el = document.getElementById('searchInput'); return {v: el.value, s: el.selectionStart, e: el.selectionEnd}; }""")
        page.evaluate("render()")     # 模拟「其它路径在编辑中重绘」
        page.wait_for_timeout(300)
        after = page.evaluate("""() => {
            const el = document.getElementById('searchInput');
            return {v: el ? el.value : null, s: el ? el.selectionStart : null, e: el ? el.selectionEnd : null,
                    active: document.activeElement ? (document.activeElement.id || document.activeElement.tagName) : ''};
        }""")
        ok('K6 重绘后 focus 回到输入框', after['active'] == 'searchInput', after)
        ok('K6 重绘后 value 保持', after['v'] == before['v'], (before['v'], after['v']))
        ok('K6 重绘后选区保持', after['s'] == before['s'] and after['e'] == before['e'], (before, after))
        page.screenshot(path=str(SHOTS / '04_focus_restore.png'))

        # K7 防重入：render 执行过程中再次调用 render() 应被 rendering 标记丢弃（否则会无限递归/多次重建）
        deep = page.evaluate("""() => {
            const origView = VIEWS.search;
            let viewCalls = 0;
            VIEWS.search = function () {
                viewCalls++;
                if (viewCalls === 1) { render(); }   /* 重入调用：应被丢弃 */
                return origView.apply(this, arguments);
            };
            const before = window.__rc;
            render();
            const after = window.__rc;
            VIEWS.search = origView;
            return { before, after, viewCalls };
        }""")
        ok('K7 重入 render 被丢弃（视图只构建一次、无递归）', deep['viewCalls'] == 1, deep)

        # K9 render() 本身照常能跑：程序化改 State 后 render() 必须真的刷新（不能因「编辑中」被整体跳过）
        page.evaluate("document.activeElement && document.activeElement.blur()")
        page.wait_for_timeout(150)
        prog = page.evaluate("""() => {
            State.filters.search.kw = 'zjxc';
            render();
            const t = document.querySelector('#listPane').innerText;
            return { has: t.includes('中际旭创'), text: t.slice(0, 120) };
        }""")
        ok('K9 程序化改 State + render() 仍会刷新（未被整体跳过）', prog['has'], prog['text'])

        # K10 编辑中程序化 render()：焦点保住，且结果按 State 走（不被旧输入值顶回去）
        page.evaluate("go('search')")
        page.wait_for_timeout(250)
        page.click('#searchInput')
        page.keyboard.type('万科', delay=40)
        page.evaluate("""() => { State.filters.search.kw = 'zjxc'; render(); }""")
        page.wait_for_timeout(250)
        editing = page.evaluate("""() => {
            const el = document.getElementById('searchInput');
            const t = document.querySelector('#listPane').innerText;
            return { active: document.activeElement ? (document.activeElement.id || document.activeElement.tagName) : '',
                     val: el ? el.value : null, hasZjxc: t.includes('中际旭创') };
        }""")
        ok('K10 编辑中 render() 保住焦点', editing['active'] == 'searchInput', editing)
        ok('K10 结果按 State 刷新（没有被旧输入值顶回去）', editing['hasZjxc'], editing)
        page.evaluate("""() => { State.filters.search.kw = ''; render(); }""")
        page.wait_for_timeout(150)

        ok('K8 全程无未捕获异常', not errs, errs[:3])
        browser.close()

    httpd.shutdown()
    passed = sum(1 for r in results if r['ok'])
    REPORT.write_text(json.dumps({'passed': passed, 'total': len(results), 'results': results},
                                 ensure_ascii=False, indent=1), 'utf-8')
    print('%d/%d 通过；报告 %s' % (passed, len(results), REPORT))
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
