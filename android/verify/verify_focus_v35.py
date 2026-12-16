#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3.5 名称归一化聚焦验证（Playwright + 真实核心包）

问题：数据里股票名带排版空格 / 全角字母（`万  科Ａ`、`深 赛 格`、`中国AI 50`），
      正文写的是 `万科A`，字面匹配落空 → 摘录列出来了却没有高亮、不聚焦。

断言：
  A 000002.SZ（名 `万  科Ａ`）摘录页 4 行，每行 ≥1 个 mark.exc-hl
  B 000062.SZ（名 `深圳华强`）摘录页 11 行，共 11 个 mark，未被归一化改动拖坏
  C 带空格的既有概念（`6D Torus`）摘录页有高亮
  D 合成：`中国AI 50`（cid 413，真实核心包无摘录关联）用「中国AI50」写法 → 高亮 + 弹层提示写命中写法
  E 000002.SZ 点行开弹层：弹层内高亮 + 提示文案用「万科A」而不是「万  科Ａ」
  F 长文本 + 变体命中：包 `…` 截窗（cutHead）
  G 全程无 pageerror

跑法：cd stockdb/android/verify && python3 verify_focus_v35.py
"""
import copy
import http.server
import json
import os
import socketserver
import threading
from pathlib import Path

from inject_v7 import load_pkg, INJECT_JS

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
SHOTS = ROOT / 'shots' / 'v35'
REPORT = ROOT / 'report_v35_focus.json'
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
PORT = int(os.environ.get('PW_PORT', '8781'))

results = []


def ok(name, passed, detail=''):
    results.append({'name': name, 'ok': bool(passed), 'detail': str(detail)[:600]})
    print(('  PASS  ' if passed else '  FAIL  ') + name + (('  — ' + str(detail)[:280]) if detail else ''))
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


ROWS = '[data-exc="excerpt-row"]'


def rows_marks(page):
    """返回 [{'marks': n, 'text': 可见文本, 'hl': [高亮文本...], 'cut': 是否带 … 截断}]"""
    return page.evaluate("""() => [...document.querySelectorAll('[data-exc="excerpt-row"]')].map(r => ({
        marks: r.querySelectorAll('mark.exc-hl').length,
        hl: [...r.querySelectorAll('mark.exc-hl')].map(m => m.textContent),
        text: r.querySelector('.exc-text') ? r.querySelector('.exc-text').innerText : '',
        cut: !!r.querySelector('.exc-cut'),
        cutHead: (r.querySelector('.exc-text') || {}).firstChild ? (r.querySelector('.exc-text').firstChild.textContent || '').trim().startsWith('…') : false,
    }))""")


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    pkg = load_pkg()
    httpd = serve()

    from playwright.sync_api import sync_playwright

    page_errors = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 412, 'height': 915}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        page = ctx.new_page()
        page.set_default_timeout(25000)
        page.on('pageerror', lambda e: page_errors.append(str(e)))

        url = 'http://127.0.0.1:%d/index.html' % PORT
        page.goto(url, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=30000)
        page.evaluate(INJECT_JS, pkg)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_timeout(400)

        nm = page.evaluate("stockName('000002.SZ')")
        ok('数据里名字确实是带空格+全角', nm == '万  科Ａ', repr(nm))

        # ---------- A / B：两票对照 ----------
        page.evaluate("push({type:'stock', code:'000002.SZ', seg:'excerpts'})")
        page.wait_for_timeout(500)
        a = rows_marks(page)
        ok('A 万科A 摘录页 4 行', len(a) == 4, len(a))
        ok('A 每行都有 highlight', len(a) == 4 and all(r['marks'] >= 1 for r in a),
           [(r['marks'], r['hl']) for r in a])
        ok('A 高亮文本是「万科A」而不是带空格原名', len(a) == 4 and all('万科A' in r['hl'] for r in a),
           [r['hl'] for r in a])
        page.screenshot(path=str(SHOTS / '01_vanke_highlight.png'))

        page.evaluate("push({type:'stock', code:'000062.SZ', seg:'excerpts'})")
        page.wait_for_timeout(500)
        b = rows_marks(page)
        total_b = sum(r['marks'] for r in b)
        ok('B 深圳华强 摘录 11 行', len(b) == 11, len(b))
        ok('B 高亮总数 11（未回退）', total_b == 11, total_b)

        # ---------- E：弹层 ----------
        page.evaluate("push({type:'stock', code:'000002.SZ', seg:'excerpts'})")
        page.wait_for_timeout(500)
        page.locator(ROWS).first.click()
        page.wait_for_timeout(400)
        sheet = page.locator('[data-exc="excerpt-sheet"]')
        ok('E 弹层打开', sheet.count() > 0 and sheet.first.is_visible())
        smarks = page.evaluate("document.querySelectorAll('[data-exc=\"excerpt-sheet\"] mark.exc-hl').length")
        ok('E 弹层内也有高亮', smarks >= 1, smarks)
        hint = page.evaluate("(document.querySelector('.exc-sheet-hint')||{}).innerText || ''")
        ok('E 弹层提示用命中写法「万科A」', '万科A' in hint and '万  科Ａ' not in hint, hint)
        page.screenshot(path=str(SHOTS / '02_sheet_hint.png'))
        page.keyboard.press('Escape')
        page.wait_for_timeout(300)

        # ---------- C：带空格的既有概念 ----------
        cids = page.evaluate("""() => ['6D Torus','Rubin Ultra','中国AI 50'].map(n => {
            const c = DB.concepts.size ? [...DB.concepts.values()].find(x => x.name === n) : null;
            return c ? {cid: c.id, name: c.name} : null;
        })""")
        c6 = next((x for x in cids if x and x['name'] == '6D Torus'), None)
        if c6:
            page.evaluate("push({type:'concept', id: %d, seg:'excerpts'})" % c6['cid'])
            page.wait_for_timeout(500)
            c_rows = rows_marks(page)
            ok('C 概念「6D Torus」摘录有高亮', len(c_rows) > 0 and any(r['marks'] >= 1 for r in c_rows),
               [(r['marks'], r['hl'][:2]) for r in c_rows])
            page.screenshot(path=str(SHOTS / '03_concept_space_name.png'))
        else:
            ok('C 概念「6D Torus」存在', False, cids)

        # ---------- D / F：合成夹具（真实 docs 无 中国AI 50 摘录、也无长文本） ----------
        synth = copy.deepcopy(pkg['docs'])
        nid = (synth['notes'][0]['id'] if synth.get('notes') else 1)
        long_text = ('行业整体景气度回升，资金面持续宽松，机构调研密集。' * 10) + '万科A' + ('后市仍需观察成交量变化。' * 6)
        synth['excerpts'] = synth['excerpts'] + [
            {'id': 990001, 'nid': nid, 'seq': 901, 'kind': '资料摘录',
             'text': '中国AI50 指数今日发布，覆盖 50 只个股，权重向算力与光模块倾斜。',
             'char_start': 0, 'char_end': 40, 'created_at': '2026-12-09 10:00:13', 'updated_at': '2026-12-09 10:00:13'},
            {'id': 990002, 'nid': nid, 'seq': 902, 'kind': '资料摘录',
             'text': long_text, 'char_start': 0, 'char_end': len(long_text),
             'created_at': '2026-12-09 10:00:13', 'updated_at': '2026-12-09 10:00:13'},
        ]
        synth['excerpt_concepts'] = synth['excerpt_concepts'] + [{'xid': 990001, 'cid': 413}]
        synth['excerpt_stocks'] = synth['excerpt_stocks'] + [{'xid': 990002, 'code': '000002.SZ'}]

        page.evaluate(INJECT_JS, {'kernel': pkg['kernel'], 'docs': synth, 'shards': pkg['shards']})
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_timeout(400)

        page.evaluate("push({type:'concept', id: 413, seg:'excerpts'})")
        page.wait_for_timeout(500)
        d = rows_marks(page)
        ok('D 概念「中国AI 50」合成摘录有高亮', len(d) >= 1 and all(r['marks'] >= 1 for r in d),
           [(r['marks'], r['hl']) for r in d])
        ok('D 高亮词是「中国AI50」（去空白变体命中）', any('中国AI50' in r['hl'] for r in d),
           [r['hl'] for r in d])
        page.locator(ROWS).first.click()
        page.wait_for_timeout(350)
        dhint = page.evaluate("(document.querySelector('.exc-sheet-hint')||{}).innerText || ''")
        ok('D 弹层提示写命中写法', '中国AI50' in dhint, dhint)
        page.keyboard.press('Escape')
        page.wait_for_timeout(250)

        page.evaluate("push({type:'stock', code:'000002.SZ', seg:'excerpts'})")
        page.wait_for_timeout(500)
        f = rows_marks(page)
        long_row = [r for r in f if r['cut']]
        ok('F 长文本行做了截窗', len(long_row) >= 1, [(r['marks'], len(r['text']), r['cutHead']) for r in f])
        ok('F 截窗以「…」开头（命中词在 70 字之后）',
           len(long_row) >= 1 and long_row[0]['cutHead'] and long_row[0]['text'].strip().startswith('…'),
           long_row[0]['text'][:40] if long_row else '')
        ok('F 截窗内仍有高亮', len(long_row) >= 1 and long_row[0]['marks'] >= 1,
           long_row[0]['marks'] if long_row else None)
        page.screenshot(path=str(SHOTS / '04_long_window.png'))

        ok('G 全程无未捕获异常', not page_errors, page_errors[:3])
        browser.close()

    httpd.shutdown()
    passed = sum(1 for r in results if r['ok'])
    print('%d/%d 通过；报告 %s' % (passed, len(results), REPORT))
    REPORT.write_text(json.dumps({'passed': passed, 'total': len(results), 'results': results},
                                 ensure_ascii=False, indent=1), 'utf-8')
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
