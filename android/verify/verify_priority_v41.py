#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v4.1「新资料优先」端到端验证（Playwright + 真实核心包 + 47 个分片）

跑法：
    cd stockdb/android/verify
    PW_PORT=8521 python3 verify_priority_v41.py

断言覆盖：
  P1  App 摘录总数与核心包一致（2785）
  P2  资料时间线首条是 12/10（note 23 研选研报；同日后入库 id 更大）
  P3  同一天内按资料 id 倒序（12/10 三条 23→22→21，其后 12/9 四条 20→19→18→17）
  P4  时间线整体按日期倒序（不出现「旧资料排在前面」）
  P5  实体页摘录按所属资料日期倒序（最新资料那几条排最前）
  P6  实体页摘录首条标注的是 12/9 的资料
  P7  只有被新资料覆盖过的那段摘录才有标记（12/7 早 1 条、12/8 晚 1 条）
  P8  标记文案中性、含新资料日期、不含 emoji
  P9  点标记跳到覆盖它的新资料（7331 / note 18）
  P10 新资料自己的页面没有任何标记
  P11 全库标记数 = 核心包 excerpt_covers 数（2 段），没有多打
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

import http.server
import socketserver

from inject_v7 import load_pkg, INJECT_JS

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
SHOTS = ROOT / 'shots' / 'v41'
REPORT = ROOT / 'report_v41_priority.json'
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
PORT = int(os.environ.get('PW_PORT', '8521'))

results = []


def ok(name, passed, detail=''):
    results.append({'name': name, 'ok': bool(passed), 'detail': str(detail)[:600]})
    print(('  PASS  ' if passed else '  FAIL  ') + name + (('  - ' + str(detail)[:300]) if detail else ''))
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


EMOJI = '[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F]'


def main():
    SHOTS.mkdir(parents=True, exist_ok=True)
    pkg = load_pkg()
    kernel, docs = pkg['kernel'], pkg['docs']
    notes = {n['id']: n for n in docs['notes']}
    covers = docs.get('excerpt_covers') or []
    shards = pkg['shards']
    print('v7 包 hash=%s excerpts=%d notes=%d conflicts=%d covers=%d shards=%d'
          % (kernel['meta']['hash'], len(docs['excerpts']), len(notes),
             len(kernel.get('conflicts') or []), len(covers), len(shards)))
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

        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=30000)
        page.evaluate(INJECT_JS, pkg)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_timeout(600)

        # P1 摘录总数
        exc_n = page.evaluate("typeof EXC !== 'undefined' ? EXC.size() : -1")
        ok('P1 摘录总数与 v7 包一致', exc_n == len(docs['excerpts']),
           'EXC.size()=%s 期望 %d' % (exc_n, len(docs['excerpts'])))

        # P2/P3/P4 时间线
        page.evaluate("go('timeline')")
        page.wait_for_timeout(600)
        page.screenshot(path=str(SHOTS / '01_timeline_top.png'))
        first_head = page.evaluate("(document.querySelector('.group-head span') || {}).textContent || ''")
        first_title = page.evaluate("(document.querySelector('.group .card .row .t1') || {}).textContent || ''")
        first_id = page.evaluate("(() => { const t = timelineOf({kinds:['note']}); return t[0] && t[0].id; })()")
        ok('P2 时间线首条是 12/10（note 23 研选研报）',
           first_id == 23 and '12/10' in first_title and '研报' in first_title,
           'id=%s 标题=%s 分组=%s' % (first_id, first_title[:44], first_head))
        order = page.evaluate("timelineOf({kinds:['note']}).slice(0,5).map(x => x.id)")
        ok('P3 同日按资料倒序（12/10 三条 23→22→21，12/9 四条 20→19→18→17）',
           order == [23, 22, 21, 20, 19], order)
        dates = page.evaluate("timelineOf({kinds:['note']}).map(x => String(x.date || ''))")
        ok('P4 时间线整体日期倒序', all(dates[i] >= dates[i + 1] for i in range(len(dates) - 1)),
           '%s … %s' % (dates[0], dates[-1]))

        # P5/P6 实体页摘录排序（000668.SZ 荣丰控股：12/9 早 + 12/8 晚 都提到过）
        page.evaluate("push({type:'stock', code:'000668.SZ'})")
        page.wait_for_timeout(600)
        seg_exc = page.locator('.seg button', has_text='摘录')
        if seg_exc.count():
            seg_exc.first.click()
        page.wait_for_timeout(700)
        page.screenshot(path=str(SHOTS / '02_stock_excerpts.png'))
        rows_meta = page.evaluate("""(() => {
          const sec = document.querySelector('[data-exc="entity-section"]');
          if (!sec) return [];
          return [...sec.querySelectorAll('.exc-row')].slice(0, 6).map(r => {
            const n = r.querySelector('.exc-note');
            return n ? n.textContent : '';
          });
        })()""")
        ok('P5 实体页摘录按资料日期倒序', len(rows_meta) >= 2 and '12/9' in rows_meta[0],
           rows_meta[:4])
        ok('P6 实体页首条来自 12/9 资料', '12/9' in rows_meta[0] and '12/8' in (rows_meta[1] or ''),
           rows_meta[:2])

        # P7/P8 冲突标记：12/7 早（note 13）
        def open_note(nid):
            page.evaluate("(() => { State.stack.length = 0; push({type:'note', id:%d}); })()" % nid)
            page.wait_for_timeout(500)
            more = page.locator('.exc-more')
            if more.count():
                more.first.click()
                page.wait_for_timeout(300)

        open_note(13)
        marks = page.evaluate("""(() => {
          const el = document.querySelectorAll('[data-exc="cover"]');
          return [...el].map(b => b.textContent);
        })()""")
        ok('P7 被覆盖的旧摘录恰好 1 个标记', len(marks) == 1, marks)
        txt = marks[0] if marks else ''
        ok('P8 标记文案中性且含新资料日期',
           txt.startswith('已由 2026/12/9') and txt.endswith('更新') and not __import__('re').search(EMOJI, txt),
           txt)
        page.screenshot(path=str(SHOTS / '03_note13_cover.png'))

        # P9 点标记 → 跳到新资料 note 18
        page.locator('[data-exc="cover"]').first.click()
        page.wait_for_timeout(600)
        top = page.evaluate("JSON.stringify(State.stack[State.stack.length - 1])")
        ok('P9 点标记跳到覆盖它的新资料', '"id":18' in top.replace(' ', ''), top)
        page.screenshot(path=str(SHOTS / '04_jump_to_new.png'))

        # P10 新资料页面没有标记
        open_note(20)
        marks_new = page.evaluate("document.querySelectorAll('[data-exc=\"cover\"]').length")
        ok('P10 新资料自己的页面无标记', marks_new == 0, marks_new)

        # P11 12/8 晚也有 1 个标记，全库合计 = excerpt_covers
        open_note(16)
        marks16 = page.evaluate("document.querySelectorAll('[data-exc=\"cover\"]').length")
        ids = [x['id'] for x in docs['excerpts']]
        total = page.evaluate("(ids) => ids.filter((id) => !!conflictCover(null, id)).length", ids)
        ok('P11 12/8 晚 1 个标记、全库合计等于 covers 数',
           marks16 == 1 and total == len(covers),
           {'note16': marks16, 'total': total, 'covers': len(covers)})

        ok('全程无 console error', not errors, errors[:3])
        ok('全程无未捕获异常', not page_errors, page_errors[:3])
        browser.close()
    httpd.shutdown()

    passed = sum(1 for r in results if r['ok'])
    REPORT.write_text(json.dumps({'results': results, 'passed': passed, 'total': len(results)},
                                 ensure_ascii=False, indent=1), 'utf-8')
    print('%d/%d 通过；报告 %s' % (passed, len(results), REPORT))
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
