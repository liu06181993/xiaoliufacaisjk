#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3.3 两条 UX 的端到端验证（Playwright + 真实核心包 + 47 个分片）

跑法：
    cd stockdb/android/verify
    python3 verify_ux_v33.py                 # 真实数据（默认）
    python3 verify_ux_v33.py --shots-only    # 只截图，不跑分片注入（快）

断言覆盖：
  UX1 股票详情「概览」与「关联」里的概念行 → 点「理由」就地展开（不跳转），再点收起
  UX1 概念行本身点击仍然进入概念详情（行内按钮不冒泡）
  UX2 实体页「摘录」每条直接显示关于该实体的那一段（聚焦窗口 + 高亮 + 截断提示）
  UX3 实体页 chip 收敛：当前实体第一且描边，其余收进「另提及 N 只」
  UX4 弹层「本段出处」跳资料 → 自动滚到那一段并高亮
  性能兜底：>300 行的概念明细走分段渲染（.paged-more）
"""
import http.server
import json
import os
import socketserver
import sys
import threading
import time
from pathlib import Path

from inject_v7 import load_pkg, INJECT_JS

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
SHOTS = ROOT / 'shots' / 'v33'
REPORT = ROOT / 'report_v33.json'
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
PORT = int(os.environ.get('PW_PORT', '8497'))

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


def serve():
    socketserver.TCPServer.allow_reuse_address = True
    httpd = socketserver.TCPServer(('127.0.0.1', PORT), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd





def main():
    shots_only = '--shots-only' in sys.argv
    SHOTS.mkdir(parents=True, exist_ok=True)
    pkg = load_pkg()
    if shots_only:
        pkg['shards'] = {}
    kernel, docs = pkg['kernel'], pkg['docs']
    print('v7 包：excerpts=%d 提及=%d/%d；分片=%d'
          % (len(docs.get('excerpts') or []), len(docs.get('excerpt_stocks') or []),
             len(docs.get('excerpt_concepts') or []), len(pkg['shards'])))
    httpd = serve()

    from playwright.sync_api import sync_playwright

    errors, page_errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 412, 'height': 915}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        page = ctx.new_page()
        page.set_default_timeout(20000)
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: page_errors.append(str(e)))

        url = 'http://127.0.0.1:%d/index.html' % PORT
        page.goto(url, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=30000)
        page.evaluate(INJECT_JS, pkg)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_timeout(600)
        ok('启动无 console error', not errors, errors[:3])
        ok('启动无未捕获异常', not page_errors, page_errors[:3])
        exc_n = page.evaluate("typeof EXC !== 'undefined' ? EXC.size() : -1")
        ok('v7 包摘录已载入', exc_n == len(docs.get('excerpts') or []),
           'EXC.size()=%s 期望 %d' % (exc_n, len(docs.get('excerpts') or [])))

        # ---------- UX1：概览页核心概念就地展开 ----------
        page.evaluate("push({type:'stock', code:'000002.SZ'})")
        page.wait_for_timeout(400)
        blocks = page.locator('[data-basis-row]')
        ok('概览页有概念行', blocks.count() > 0, blocks.count())
        page.screenshot(path=str(SHOTS / '01_overview_before.png'))
        if blocks.count():
            first = blocks.first
            first.locator('[data-basis-toggle]').click()
            page.wait_for_timeout(250)
            panel = page.locator('[data-basis-panel]').first
            visible = panel.is_visible()
            text = panel.inner_text() if visible else ''
            ok('点「理由」就地展开面板', visible, text[:80])
            ok('展开面板含入选理由全文', len(text) > 20, 'len=%d %r' % (len(text), text[:120]))
            ok('展开面板含来源/强度等要素', ('来源' in text) or ('核心' in text) or ('相关' in text), text[:120])
            ok('展开不跳转（仍在股票详情）', page.evaluate("State.stack[State.stack.length-1].type") == 'stock',
               page.evaluate("State.stack[State.stack.length-1].type"))
            page.screenshot(path=str(SHOTS / '02_overview_expanded.png'))
            # 再点收起
            first.locator('[data-basis-toggle]').click()
            page.wait_for_timeout(200)
            ok('再点收起面板', not page.locator('[data-basis-panel]').first.is_visible())
            # 点行体验证仍能进概念详情
            first.locator('.grow').click()
            page.wait_for_timeout(300)
            ok('点概念行进入概念详情', page.evaluate("State.stack[State.stack.length-1].type") == 'concept',
               page.evaluate("State.stack[State.stack.length-1].type"))
            page.evaluate('pop()')
            page.wait_for_timeout(200)

        # ---------- UX1：关联页 ----------
        page.evaluate("push({type:'stock', code:'000002.SZ', seg:'relations'})")
        page.wait_for_timeout(400)
        rows = page.locator('[data-basis-row]')
        ok('关联页有概念行', rows.count() > 0, rows.count())
        if rows.count():
            rows.first.locator('[data-basis-toggle]').click()
            page.wait_for_timeout(250)
            ok('关联页就地展开成功', page.locator('[data-basis-panel]').first.is_visible())
            ok('关联页展开不跳转', page.evaluate("State.stack[State.stack.length-1].type") == 'stock')
            page.screenshot(path=str(SHOTS / '03_relations_expanded.png'), full_page=False)

        # ---------- UX2：实体页摘录显示那一段 ----------
        page.evaluate("push({type:'stock', code:'000062.SZ', seg:'excerpts'})")
        page.wait_for_timeout(500)
        exrows = page.locator('[data-exc="excerpt-row"]')
        n_ex = exrows.count()
        ok('实体页摘录有内容', n_ex > 0, n_ex)
        if n_ex:
            first = exrows.first
            rowtext = first.inner_text()
            ok('摘录行含命中高亮', first.locator('mark.exc-hl').count() > 0)
            ok('摘录行长度受控（≤220 字）', len(rowtext) <= 220, len(rowtext))
            page.screenshot(path=str(SHOTS / '04_entity_excerpts.png'))
            # 看整段 → 弹层
            full_btn = first.locator('[data-exc="open-full"]')
            if full_btn.count():
                full_btn.first.click()
            else:
                first.click()
            page.wait_for_timeout(400)
            sheet = page.locator('[data-exc="excerpt-sheet"]')
            ok('「看整段」打开整段弹层', sheet.count() > 0)
            if sheet.count():
                stext = sheet.first.inner_text()
                ok('弹层含原文全段', len(stext) > len(rowtext))
                ok('弹层含高亮', sheet.first.locator('mark.exc-hl').count() > 0)
                ok('弹层给出原文精确位置', sheet.first.locator('[data-exc="pos-exact"]').count() > 0,
                   stext[:120])
                page.screenshot(path=str(SHOTS / '05_sheet_full.png'))
                # ---------- UX4：跳资料并定位 ----------
                if sheet.first.locator('[data-exc="goto-note"]').count():
                    sheet.first.locator('[data-exc="goto-note"]').click()
                    page.wait_for_timeout(700)
                    ok('弹层可跳资料详情', page.evaluate("State.stack[State.stack.length-1].type") == 'note')
                    ok('资料详情定位到该段并高亮', page.locator('mark.note-hl').count() > 0)
                    page.screenshot(path=str(SHOTS / '06_note_focus.png'))
                    page.evaluate('pop()')
                    page.wait_for_timeout(200)

        page.evaluate("(window.closeAllSheets||function(){})()")
        page.wait_for_timeout(250)

        # ---------- UX3：chip 收敛 ----------
        page.evaluate("push({type:'stock', code:'000062.SZ', seg:'excerpts'})")
        page.wait_for_timeout(500)
        chips = page.locator('[data-exc="mention-chip"]')
        more = page.locator('[data-exc="chips-more"]')
        n_chip = chips.count()
        ok('实体页 chip 已收敛（首屏 ≤ 3 个/行）', n_chip <= 3 * max(1, page.locator('[data-exc="excerpt-row"]').count()),
           '可见 chip=%d' % n_chip)
        ok('存在「另提及 N 只」入口', more.count() > 0, more.count())
        if chips.count():
            ok('当前实体 chip 排第一且描边', chips.first.get_attribute('data-current') == '1',
               chips.first.inner_text())
        if more.count():
            before = chips.count()
            more.first.click()
            page.wait_for_timeout(250)
            after = page.locator('[data-exc="mention-chip"]').count()
            ok('展开后显示其余提及', after > before, '%d → %d' % (before, after))
            page.screenshot(path=str(SHOTS / '07_chips_expanded.png'))

        # ---------- 长列表分段渲染 ----------
        ths = kernel.get('ths_index') or []
        if ths:
            target = max(ths, key=lambda e: int(e.get('n') or 0))
            page.evaluate("push({type:'concept', id: %d})" % int(target.get('cid') or target.get('id')))
            page.wait_for_timeout(500)
            rows0 = page.locator('#detailPane .card .row').count()
            # v5.1 分块渲染优先用 IntersectionObserver 哨兵（.chunk-sentinel）；
            # 「继续加载」按钮（.paged-more）仅在无 IO 的老内核下回退出现。
            sentinel = page.locator('.chunk-sentinel')
            more_btn = page.locator('.paged-more')
            ok('概念明细 >300 行走分段渲染', rows0 <= 210, '首屏行数=%d' % rows0)
            ok('分段渲染有「继续加载」', sentinel.count() > 0 or more_btn.count() > 0,
               'sentinel=%d button=%d' % (sentinel.count(), more_btn.count()))
            page.screenshot(path=str(SHOTS / '08_concept_paged.png'))

        # ---------- 股票列表分批渲染 ----------
        page.evaluate("go('stocks')")
        page.wait_for_timeout(600)
        n_stock_rows = page.locator('#listPane .card .row').count()
        ok('股票列表首屏分批（<1200 行）', 0 < n_stock_rows < 1200, '首屏行数=%d' % n_stock_rows)
        page.evaluate("var z=document.querySelector('#listPane .scroll'); if(z) z.scrollTop=z.scrollHeight")
        page.wait_for_timeout(800)
        n_after = page.locator('#listPane .card .row').count()
        ok('滚到底自动追加下一批', n_after > n_stock_rows, '%d -> %d' % (n_stock_rows, n_after))
        page.screenshot(path=str(SHOTS / '10_stocks_paged.png'))

        # ---------- 设置页库内概览 ----------
        page.evaluate("go('settings')")
        page.wait_for_timeout(400)
        kvmap = page.evaluate("""() => {
          const out = {};
          document.querySelectorAll('.kv').forEach((el) => {
            const k = el.querySelector('.k'); const v = el.querySelector('.v');
            if (k && v) out[k.innerText.trim()] = v.innerText.trim();
          });
          return out;
        }""")
        ok('设置页关联数不是「—」', str(kvmap.get('关联', '—')) not in ('—', ''), kvmap.get('关联'))
        ok('设置页资料数不是 0', str(kvmap.get('资料', '0')) not in ('0', '—'), kvmap.get('资料'))
        try:
            src_n = int(str(kvmap.get('来源', '0')))
        except Exception:
            src_n = 0
        # 新包 meta.counts.sources=29（旧夹具 >50 的阈值随旧包废止）；≥29 即来源库已整包载入
        ok('设置页来源数 ≥29', src_n >= 29, kvmap.get('来源'))
        ok('设置页摘录数与 EXC 一致',
           str(kvmap.get('资料原文摘录')) == str(page.evaluate("typeof EXC !== 'undefined' ? EXC.size() : -1")),
           kvmap.get('资料原文摘录'))

        # ---------- Bug1 回归：时间线全部行都能打开 ----------
        page.evaluate("go('timeline')")
        page.wait_for_timeout(500)
        n_tl = page.locator('.content .card .row').count()
        # v4.1 起资料时间线默认只看资料（事件/研报切 chip），行数 = 资料篇数
        ok('时间线有列表行', n_tl >= 20, n_tl)
        bad_rows = []
        for i in range(n_tl):
            rows_now = page.locator('.content .card .row')
            if i >= rows_now.count():
                break
            rows_now.nth(i).scroll_into_view_if_needed()
            rows_now.nth(i).click()
            page.wait_for_timeout(120)
            t = page.evaluate("State.stack.length ? State.stack[State.stack.length-1].type : null")
            dtext = page.evaluate("(document.querySelector('#detailPane')||{innerText:''}).innerText.trim().slice(0,60)")
            if t not in ('note', 'event', 'report') or not dtext:
                bad_rows.append({'i': i, 'type': t, 'detail': dtext})
            page.evaluate('pop()')
            page.wait_for_timeout(80)
        ok('时间线 %d 行全部可打开（type 落在 note|event|report）' % n_tl, not bad_rows, bad_rows[:5])

        # ---------- 设置页可点行 ----------
        page.evaluate("go('settings')")
        page.wait_for_timeout(400)
        settings_ok = []
        for title in ('更新记录', '待核实与冲突', '入库批次'):
            target = page.locator('.content .row', has_text=title).first
            if not target.count():
                settings_ok.append((title, 'row-missing'))
                continue
            target.click()
            page.wait_for_timeout(200)
            t = page.evaluate("State.stack.length ? State.stack[State.stack.length-1].type : null")
            dtext = page.evaluate("(document.querySelector('#detailPane')||{innerText:''}).innerText.trim().length")
            settings_ok.append((title, t, dtext))
            page.evaluate('pop()')
            page.wait_for_timeout(120)
        ok('设置页三条可点行都能打开面板',
           all(x[1] in ('changes', 'review', 'batches') and x[2] > 0 for x in settings_ok), settings_ok)
        page.screenshot(path=str(SHOTS / '09_settings.png'))

        # ---------- 文本泄漏 ----------
        body_text = page.evaluate("document.body.innerText")
        leak = [w for w in ('null', 'undefined', 'NaN') if w in body_text]
        ok('页面无 null/undefined/NaN 泄漏', not leak, leak)
        ok('全程无 console error', not errors, errors[:5])
        ok('全程无未捕获异常', not page_errors, page_errors[:5])

        browser.close()
    httpd.shutdown()

    passed = sum(1 for r in results if r['ok'])
    total = len(results)
    REPORT.write_text(json.dumps({'passed': passed, 'total': total, 'results': results,
                                  'console_errors': errors, 'page_errors': page_errors},
                                 ensure_ascii=False, indent=1), 'utf-8')
    print('\n%d/%d 通过，报告：%s，截图：%s' % (passed, total, REPORT, SHOTS))
    return 0 if passed == total else 1


if __name__ == '__main__':
    sys.exit(main())
