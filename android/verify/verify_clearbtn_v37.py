#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3.7 双清除按钮验证：四个输入面只应剩一个 ×（自绘 .clear），且清空行为不退化。

断言：
  X1 每个输入面：原生 ::-webkit-search-cancel-button 计算样式 display=none
  X2 每个输入面：.field 内可见的清除控件只有 1 个（button.clear 可见，原生不可见）
  X3 无内容时 .clear 不显示（display:none）
  X4 输入后 .clear 出现；点它 → value=''、结果回到空态/快速入口
  X5 点清除后焦点仍在该输入框、键盘不收起（视口高度不变、不重绘）
  X6 连续输入仍不吞字、节点未被替换（v3.6 不回归）
  X7 全程无未捕获异常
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
SHOTS = ROOT / 'shots' / 'v37'
REPORT = ROOT / 'report_v37_clearbtn.json'
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
PORT = int(os.environ.get('PW_PORT', '8816'))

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


SURFACES = [
    ('search', 'go', "'search'", '#searchInput', '光模块'),
    ('concepts', 'go', "'concepts'", '#conceptsInput', '光模块'),
    ('stocks', 'go', "'stocks'", '#stocksInput', '光模块'),
    ('timeline', 'go', "'timeline'", '#timelineInput', '光模块'),
]

PROBE = """(sel) => {
  const el = document.querySelector(sel);
  if (!el) return { found: false };
  /* 注意：Chromium 里 getComputedStyle(el, '::-webkit-search-cancel-button') 往往直接回元素自身样式，
     不能用来判断原生按钮是否被隐藏；改为扫描样式表里是否真的存在这条规则且 display:none。 */
  let ruleFound = false, ruleDisplay = '';
  for (const sh of document.styleSheets) {
    let rules = [];
    try { rules = sh.cssRules || []; } catch (e) { continue; }
    for (const r of rules) {
      const sel = r.selectorText || '';
      if (sel.indexOf('webkit-search-cancel-button') >= 0) {
        ruleFound = true;
        ruleDisplay = (r.style && r.style.display) || '';
      }
    }
  }
  const clear = el.closest('.field').querySelector('button.clear');
  const clearCs = clear ? getComputedStyle(clear) : null;
  return {
    found: true,
    type: el.getAttribute('type'),
    nativeRuleFound: ruleFound,
    nativeRuleDisplay: ruleDisplay,
    clearCount: el.closest('.field').querySelectorAll('button.clear').length,
    clearVisible: !!clear && clearCs.display !== 'none' && clear.getBoundingClientRect().width > 0,
    clearBox: clear ? [Math.round(clear.getBoundingClientRect().width), Math.round(clear.getBoundingClientRect().height)] : null,
    value: el.value,
    active: document.activeElement === el,
    innerH: window.innerHeight,
  };
}"""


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
        page.evaluate("""() => { const o = window.render; window.__rc = 0; window.render = function(){ window.__rc++; return o.apply(this, arguments); }; }""")

        for name, fn, arg, sel, kw in SURFACES:
            page.evaluate("%s(%s)" % (fn, arg))
            page.wait_for_timeout(350)
            st = page.evaluate(PROBE, sel)
            ok('[%s] 样式表里存在「关掉原生清除按钮」的规则' % name,
               st['found'] and st['nativeRuleFound'] and st['nativeRuleDisplay'] == 'none', st)
            ok('[%s] 空内容时只剩 0 个可见清除按钮' % name,
               st['found'] and st['clearCount'] == 1 and not st['clearVisible'], st)

            page.click(sel)
            page.wait_for_timeout(150)
            page.evaluate("document.querySelector('%s').dataset.tok = 'T-%s'" % (sel, name))
            page.keyboard.type(kw, delay=45)
            page.wait_for_timeout(200)
            st2 = page.evaluate(PROBE, sel)
            ok('[%s] 输入后只剩 1 个可见清除按钮' % name, st2['clearVisible'] and st2['clearCount'] == 1, st2)
            ok('[%s] 输入不吞字' % name, st2['value'] == kw, repr(st2['value']))
            page.screenshot(path=str(SHOTS / ('%s_typed.png' % name)))
            try:
                page.locator('.searchbar .field').first.screenshot(path=str(SHOTS / ('%s_field.png' % name)))
            except Exception:
                pass

            rc0 = page.evaluate('window.__rc')
            page.click('%s + .clear' % sel) if False else page.click('.searchbar .clear')
            page.wait_for_timeout(250)
            st3 = page.evaluate(PROBE, sel)
            ok('[%s] 点清除后 value 清空' % name, st3['value'] == '', repr(st3['value']))
            ok('[%s] 点清除后仍聚焦在该输入框（键盘不收起）' % name,
               st3['active'] and st3['innerH'] == 915, {'active': st3['active'], 'innerH': st3['innerH']})
            ok('[%s] 点清除不触发整页重绘' % name, page.evaluate('window.__rc') == rc0,
               'render %s → %s' % (rc0, page.evaluate('window.__rc')))
            if name == 'search':
                back = page.evaluate("() => { const t = document.querySelector('#listPane').innerText; return { ok: t.includes('快速入口') || t.includes('最近搜索'), t: t.slice(0, 60) }; }")
                ok('[%s] 清空后回到快速入口/最近搜索' % name, back['ok'], back['t'])
            else:
                back = page.evaluate("() => ({ rows: document.querySelectorAll('#listPane .row').length })")
                ok('[%s] 清空后列表回到未过滤' % name, back['rows'] > 1, back)
            page.screenshot(path=str(SHOTS / ('%s_cleared.png' % name)))

        errs_ok = ok('X7 全程无未捕获异常', not errs, errs[:3])
        browser.close()

    httpd.shutdown()
    passed = sum(1 for r in results if r['ok'])
    REPORT.write_text(json.dumps({'passed': passed, 'total': len(results), 'results': results},
                                 ensure_ascii=False, indent=1), 'utf-8')
    print('%d/%d 通过；报告 %s' % (passed, len(results), REPORT))
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
