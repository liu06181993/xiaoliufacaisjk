#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用线上真实 docs.json 渲染机会页，打印折叠区摘要与 DQ 各行，做人工核对（不写断言）。"""
import json, os, threading, http.server, socketserver
from pathlib import Path
ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
DOCS = ROOT.parent.parent / 'sync' / 'mobile' / 'docs.json'
OUT = ROOT / 'shots_v97'
PORT = int(os.environ.get('PW_PORT', '8795'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')

class H(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **k): super().__init__(*a, directory=str(WWW), **k)
    def log_message(self, *a): pass

def serve():
    socketserver.TCPServer.allow_reuse_address = True
    h = socketserver.TCPServer(('127.0.0.1', PORT), H)
    threading.Thread(target=h.serve_forever, daemon=True).start(); return h

CLEAR = open(ROOT / 'verify_rec_v97.py', encoding='utf-8').read().split('INJECT_CLEAR = """')[1].split('"""')[0]

def main():
    OUT.mkdir(exist_ok=True)
    docs = json.loads(DOCS.read_text('utf-8'))
    serve()
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        b = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        c = b.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True, device_scale_factor=2)
        p = c.new_page(); p.set_default_timeout(60000)
        p.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        p.wait_for_function('window.__ready === true', timeout=90000)
        p.evaluate(CLEAR); p.reload(wait_until='domcontentloaded')
        p.wait_for_function('window.__ready === true', timeout=90000); p.wait_for_timeout(300)
        p.evaluate("(d) => { State.filters.rec={runId:null}; State.settings.recFold={}; mergeDocs(d); render(); go('rec'); }", docs)
        p.wait_for_timeout(800)
        print('=== 折叠头摘要 ===')
        for t in p.eval_on_selector_all('.fold-head', 'els => els.map(e => e.innerText.replace(/\\n/g, " | "))'):
            print(' -', t)
        print('=== 结论卡 ===')
        for t in p.eval_on_selector_all('.rec-sum', 'els => els.map(e => e.innerText)'):
            print(' -', t.replace('\n', ' | '))
        print('=== 页面顺序（卡片标题）===')
        for t in p.eval_on_selector_all('.card > .card-h, .section-title, .fold-head.section-title', 'els => els.map(e => e.innerText.split("\\n")[0])'):
            print(' -', t)
        # 展开 DQ
        for k in ('dq', 'batch', 'market'):
            try:
                p.click('.fold-head[data-fold="%s"]' % k)
            except Exception:
                p.evaluate("(k) => { State.settings.recFold[k] = true; render(); }", k)
            p.wait_for_timeout(300)
        print('=== 数据质量报告 ===')
        print(p.eval_on_selector('#recDq, .dq-list', 'e => e.innerText') if p.query_selector('#recDq, .dq-list') else '未渲染')
        p.add_style_tag(content="html,body,#app,#main,#listPane,.pane-inner{height:auto;overflow:visible}.tabbar{display:none}")
        p.screenshot(path=str(OUT / 'real_v2_full.png'), full_page=True)
        print('截图：', OUT / 'real_v2_full.png')
        b.close()

main()
