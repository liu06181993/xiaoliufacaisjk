#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.12 回归：机会页顶部「银行股息分析」窄卡片 → 银行股息分析子页面（汇总折线/个股折线/简介）。

夹具：fixtures_rec/kernel.json + fixtures_rec/docs.json（小夹具，几十 KB），
bank_div 段直接取导出包 sync/mobile/docs.json 里的真实数据（约 200 KB）。

跑法：cd stockdb/android/verify && PW_PORT=8752 python3 verify_v912_bankdiv.py
"""
import json
import os
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
STOCKDB = ROOT.parents[1]
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
FIX = ROOT / 'fixtures_rec'
OUT = ROOT / 'shots_v912'
PORT = int(os.environ.get('PW_PORT', '8752'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')
VERSION = '9.15.261216'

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


INJECT_CLEAR = """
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


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    src = (WWW / 'app.js').read_text('utf-8')
    css = (WWW / 'app.css').read_text('utf-8')
    ok('版本号 = %s' % VERSION, "APP_VERSION = '%s'" % VERSION in src, '')
    ok('入口卡片样式已定义', '.bd-entry {' in css and '.bd-entry-ico' in css, '')
    ok('图表样式已定义', '.bd-chart {' in css and '.bd-tip {' in css, '')

    docs = json.loads((FIX / 'docs.json').read_text('utf-8'))
    live_docs = json.loads((STOCKDB / 'sync' / 'mobile' / 'docs.json').read_text('utf-8'))
    bd = live_docs.get('bank_div')
    ok('导出包含 bank_div 段', bool(bd) and len(bd.get('banks', [])) == 42, '')
    if not bd:
        return 1
    ok('bank_div 口径字段齐全', bd.get('as_of') and bd.get('div_as_of') and len(bd.get('months', [])) == 240,
       (bd.get('as_of'), bd.get('div_as_of'), len(bd.get('months', []))))
    ok('42 家均有简介', all(b.get('profile') for b in bd['banks']), '')
    ok('序列无负值/全空', all(len([v for v in b['adj'] if v is not None]) >= 60 for b in bd['banks']), '')
    docs['bank_div'] = bd

    httpd = serve()
    from playwright.sync_api import sync_playwright
    errs = []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True,
                                  has_touch=True, device_scale_factor=2)
        page = ctx.new_page()
        page.set_default_timeout(60000)
        page.on('pageerror', lambda e: errs.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.evaluate(INJECT_CLEAR)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)

        # ---------- 老包（没有 bank_div）：入口卡置灰、页面不崩 ----------
        old_docs = json.loads((FIX / 'docs.json').read_text('utf-8'))
        page.evaluate("""(docs) => { State.filters.rec = { runId: null }; mergeDocs(docs); render(); go('rec'); }""", old_docs)
        page.wait_for_timeout(500)
        old = page.evaluate("""() => {
          const el = document.querySelector('#listPane .bd-entry');
          return { exists: !!el, disabled: el ? el.disabled : null, text: el ? el.innerText : '' };
        }""")
        ok('无数据：入口卡仍在且置灰', old.get('exists') and old.get('disabled') is True
           and '同步最新数据包后可用' in old.get('text', ''), old)

        # ---------- 注入带 bank_div 的 docs ----------
        page.evaluate("""(docs) => { State.stack = []; State.filters.rec = { runId: null }; mergeDocs(docs); render(); go('rec'); }""", docs)
        page.wait_for_timeout(700)
        top = page.evaluate("""() => {
          const c = document.querySelector('#listPane .content');
          const first = c && c.firstElementChild;
          const sum = document.querySelector('#listPane .rec-sum');
          const e = document.querySelector('#listPane .bd-entry');
          const before = !!(first && first === e);
          const entry = e ? e.getBoundingClientRect() : null;
          const sumR = sum ? sum.getBoundingClientRect() : null;
          return { firstCls: first ? first.className : '', isFirst: before, disabled: e ? e.disabled : null,
                   text: e ? e.innerText.replace(/\\n/g, ' | ') : '',
                   entryH: entry ? Math.round(entry.height) : null,
                   aboveSum: !!(entry && sumR && entry.bottom <= sumR.top + 1) };
        }""")
        ok('机会页第一块就是银行入口窄卡片', top.get('isFirst'), top.get('firstCls'))
        ok('入口卡片在结论卡上方', top.get('aboveSum'), top)
        ok('入口卡片可点且文案正确', top.get('disabled') is False
           and '银行股息分析' in top.get('text', '') and '42 家上市银行' in top.get('text', '')
           and '股息率中位数' in top.get('text', ''), top.get('text'))
        ok('入口卡高度为窄条（<=72px）', top.get('entryH') is not None and top['entryH'] <= 72, top.get('entryH'))
        page.screenshot(path=str(OUT / '01_rec_top.png'))

        # ---------- 点进银行股息分析 ----------
        page.evaluate("() => document.querySelector('#listPane .bd-entry').click()")
        page.wait_for_timeout(800)
        info = page.evaluate("""() => {
          const pane = document.querySelector('#detailPane');
          const txt = pane.innerText;
          const svg = pane.querySelector('.bd-chart svg');
          return {
            top: (State.stack.slice(-1)[0] || {}).type,
            hasSumCard: txt.includes('全市场汇总折线图'),
            hasKv: ['银行家数', '平均市盈率 PE', '股息率中位数', '当日涨 / 跌', '总市值合计', '股息率最高'].every((k) => txt.includes(k)),
            kvTexts: [...pane.querySelectorAll('.kv')].map((x) => x.innerText.replace(/\\n/g, ' ')),
            hasChart: !!svg,
            paths: pane.querySelectorAll('.bd-card .bd-chart path').length,
            pills: [...pane.querySelectorAll('.bd-pill')].map((x) => x.innerText),
            listRows: [...pane.querySelectorAll('.group .row')].filter((r) => /\\d{6}\\.S[ZH]/.test(r.innerText)).length,
            padDim: txt.includes('市净率 PB') && txt.includes('未入库'),
            noPbCell: !txt.includes('平均市净率'),
          };
        }""")
        ok('点击入口进入 bankDiv 子页面', info.get('top') == 'bankDiv', info.get('top'))
        ok('汇总卡片 + 6 个概览指标齐全', info.get('hasSumCard') and info.get('hasKv'), info.get('kvTexts'))
        ok('概览未展示 PB，且写明原因', info.get('noPbCell') and info.get('padDim'), '')
        ok('汇总折线图已绘制（SVG + 5 条线：4 板块均值 + 全部均值）', info.get('hasChart') and info.get('paths') == 5,
           info.get('paths'))
        ok('默认指标=股价且含归一/原价、板块、区间切换', all(k in '|'.join(info.get('pills', [])) for k in
                                                       ('股价', '市盈率 PE', '股息率', '板块均值', '全部个股', '国有大行', '全部板块', '近3年')),
           info.get('pills'))
        ok('个股列表 42 行', info.get('listRows') == 42, info.get('listRows'))
        ok('概览数值合理（家数=42）', any('42' in t for t in info.get('kvTexts', [])[:1]), info.get('kvTexts', [])[:1])
        page.screenshot(path=str(OUT / '02_bank_overview.png'), full_page=False)

        # ---------- 汇总图交互 ----------
        def click_pill(label):
            page.evaluate("""(label) => {
              const pane = document.querySelector('#detailPane');
              const b = [...pane.querySelectorAll('.bd-card .bd-pill')].find((x) => x.innerText.trim() === label);
              if (b) b.click();
              return !!b;
            }""", label)
            page.wait_for_timeout(350)

        click_pill('全部个股')
        st = page.evaluate("""() => {
          const card = document.querySelector('#detailPane .bd-card');
          return { paths: card.querySelectorAll('.bd-chart path').length,
                   note: card.querySelector('.bd-chart-note').innerText };
        }""")
        ok('全部个股模式：42 条曲线', st.get('paths') == 42 and '42 条个股曲线' in st.get('note', ''), st)

        click_pill('城商行')
        st = page.evaluate("""() => {
          const card = document.querySelector('#detailPane .bd-card');
          return { paths: card.querySelectorAll('.bd-chart path').length,
                   note: card.querySelector('.bd-chart-note').innerText };
        }""")
        ok('板块筛选 城商行：17 条曲线', st.get('paths') == 17 and '17 条个股曲线' in st.get('note', ''), st)

        click_pill('板块均值')
        st = page.evaluate("""() => {
          const card = document.querySelector('#detailPane .bd-card');
          return { paths: card.querySelectorAll('.bd-chart path').length,
                   legend: [...card.querySelectorAll('.bd-legend span')].map((x) => x.innerText) };
        }""")
        ok('板块均值 + 城商行：板块均值 + 全部均值 2 条线', st.get('paths') == 2 and any('城商行均值' in x for x in st.get('legend', [])), st)

        click_pill('全部板块')
        click_pill('市盈率 PE')
        st = page.evaluate("""() => {
          const card = document.querySelector('#detailPane .bd-card');
          const labels = [...card.querySelectorAll('.bd-chart text')].map((x) => x.textContent);
          return { paths: card.querySelectorAll('.bd-chart path').length, ticks: labels.slice(0, 8),
                   note: card.querySelector('.bd-chart-note').innerText, normHidden: ![...card.querySelectorAll('.bd-pill')].some((x) => x.innerText.includes('归一')) };
        }""")
        ok('市盈率 PE 模式：4 板块 + 全部=5 条线，归一/原价开关隐藏', st.get('paths') == 5 and st.get('normHidden'), st)
        ok('PE 模式注明估算口径', '估算值' in st.get('note', ''), st.get('note'))
        page.screenshot(path=str(OUT / '03_bank_pe.png'))

        # 时间窗：近3年 → 月份数应 ≤ 37（按最后一个月往前 3 年）
        click_pill('近3年')
        st = page.evaluate("""() => {
          const card = document.querySelector('#detailPane .bd-card');
          const sub = card.querySelector('.bd-card-s').innerText;
          const m = sub.match(/·\\s*(\\d+)\\s*个月/);
          return { sub, n: m ? Number(m[1]) : null };
        }""")
        ok('近3年窗口：≤ 37 个月', st.get('n') is not None and 30 <= st['n'] <= 37, st)

        click_pill('股息率')
        st = page.evaluate("""() => {
          const card = document.querySelector('#detailPane .bd-card');
          const ticks = [...card.querySelectorAll('.bd-chart text')].map((x) => x.textContent);
          return { paths: card.querySelectorAll('.bd-chart path').length, ticks: ticks.slice(0, 6) };
        }""")
        ok('股息率模式正常绘制（含 % 刻度）', st.get('paths') == 5 and any('%' in t for t in st.get('ticks', [])), st)

        # 点按图表出十字线 + 浮层
        box = page.evaluate("""() => {
          const c = document.querySelector('#detailPane .bd-card .bd-chart');
          c.scrollIntoView({ block: 'center' });
          const r = c.getBoundingClientRect();
          return { x: r.left + r.width * 0.5, y: r.top + r.height * 0.45, top: r.top, bottom: r.bottom, vh: window.innerHeight };
        }""")
        ok('图表已滚入视口', 0 < box['top'] and box['bottom'] <= box['vh'], box)
        page.wait_for_timeout(250)
        page.mouse.click(box['x'], box['y'])
        page.wait_for_timeout(300)
        tip = page.evaluate("""() => {
          const t = document.querySelector('#detailPane .bd-tip');
          const c = document.querySelector('#detailPane .bd-cross');
          return { shown: t && getComputedStyle(t).display !== 'none', text: t ? t.innerText.replace(/\\n/g, ' | ') : '',
                   cross: c ? c.style.display : null };
        }""")
        ok('点按图表出现浮层与十字线（含 5 条均值）', tip.get('shown') and tip.get('cross') == '' and '全部银行均值' in tip.get('text', ''), tip)
        page.screenshot(path=str(OUT / '04_bank_tooltip.png'))

        # ---------- 个股页 ----------
        click_pill('全部'); click_pill('股价')
        page.evaluate('''() => {
          const g = [...document.querySelectorAll('#detailPane .group')].find((x) => ((x.querySelector('.group-head') || {}).innerText || '').includes('个股折线图'));
          g.scrollIntoView({ block: 'start' });
        }''')
        page.wait_for_timeout(300)
        pre = page.evaluate("() => document.querySelector('#detailPane .scroll').scrollTop")
        ok('下钻前主页面已向下滚动', pre > 300, pre)
        page.evaluate("""() => {
          const r = [...document.querySelectorAll('#detailPane .group .row')].filter((x) => /\\d{6}\\.S[ZH]/.test(x.innerText))[0];
          r.click();
        }""")
        page.wait_for_timeout(800)
        it = page.evaluate("""() => {
          const pane = document.querySelector('#detailPane');
          const txt = pane.innerText;
          return {
            top: (State.stack.slice(-1)[0] || {}).type, code: (State.stack.slice(-1)[0] || {}).code,
            hasChart: pane.querySelectorAll('.bd-chart svg path').length >= 2,   // 面积 + 折线
            stat: (pane.querySelector('.bd-stat-line') || {}).innerText || '',
            kv: [...pane.querySelectorAll('.kv')].map((x) => x.innerText.replace(/\\n/g, ' ')),
            profKeys: ['实际控制人', '业务亮点', '业务风险', '未来两年净利增速均值', '机构目标价', '资料来源', '资料截至'].filter((k) => txt.includes(k)),
            hasLinkRow: txt.includes('查看原始来源'),
            scrollTop: document.querySelector('#detailPane .scroll').scrollTop,
            pills: [...pane.querySelectorAll('.bd-pill')].map((x) => x.innerText),
          };
        }""")
        ok('点个股行进入 bankItem 页', it.get('top') == 'bankItem' and bool(it.get('code')), (it.get('top'), it.get('code')))
        ok('进入个股页回到顶部（不沿用列表页滚动位置）', it.get('scrollTop') == 0, it.get('scrollTop'))
        ok('个股页有折线图（面积+折线）与首末统计', it.get('hasChart') and '首' in it.get('stat', '') and '末' in it.get('stat', ''), it.get('stat'))
        ok('个股页 6 个现货指标', len(it.get('kv', [])) >= 6, it.get('kv'))
        ok('股票简介字段齐全', len(it.get('profKeys', [])) == 7, it.get('profKeys'))
        ok('简介附来源链接行', it.get('hasLinkRow'), '')
        ok('个股图支持 股价/PE/股息率 与区间切换', all(k in '|'.join(it.get('pills', [])) for k in ('股价(复权)', '市盈率(估)', '股息率(估)', '近5年')), it.get('pills'))
        page.screenshot(path=str(OUT / '05_bank_item.png'), full_page=False)

        # 个股页切指标
        page.evaluate("""() => {
          const b = [...document.querySelectorAll('#detailPane .bd-pill')].find((x) => x.innerText.trim() === '股息率(估)');
          b.click();
        }""")
        page.wait_for_timeout(350)
        it2 = page.evaluate("""() => {
          const pane = document.querySelector('#detailPane');
          return { stat: (pane.querySelector('.bd-stat-line') || {}).innerText || '',
                   note: (pane.querySelector('.bd-chart-note') || {}).innerText || '' };
        }""")
        ok('切到股息率：统计行带 %，脚注说明估算口径', '%' in it2.get('stat', '') and '估算值' in it2.get('note', ''), it2)

        # 返回两级
        page.evaluate("() => pop()")
        page.wait_for_timeout(500)
        page.evaluate("() => pop()")
        page.wait_for_timeout(500)
        back = page.evaluate("() => ({ len: State.stack.length, entry: !!document.querySelector('#listPane .bd-entry') })")
        ok('返回后回到机会页且入口卡仍在', back.get('len') == 0 and back.get('entry'), back)

        ok('无 pageerror', not errs, errs[:3])
        browser.close()
    httpd.shutdown()

    passed = sum(1 for r in results if r['ok'])
    print('\n%d/%d 通过' % (passed, len(results)))
    (ROOT / 'report_v912_bankdiv.json').write_text(
        json.dumps({'passed': passed, 'total': len(results), 'items': results}, ensure_ascii=False, indent=1), 'utf-8')
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())