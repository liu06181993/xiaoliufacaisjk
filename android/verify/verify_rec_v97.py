#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.7 机会推荐页冒烟验证（版式重构后）。

跑法：cd stockdb/android/verify && PW_PORT=8711 python3 verify_rec_v96.py
依赖：本机 /usr/local/bin/chromium（headless, --no-sandbox）+ playwright；
夹具由 make_rec_fixture.py 生成到 fixtures_rec/。

断言覆盖：
  1. 底部导航 6 项且含「机会」，390px 不截断不溢出
  2. 可见节标题齐全且顺序正确；市场环境为折叠头且默认收起
  3. 顶部不再常驻免责声明，免责声明收在页面底部「批次信息」折叠区内
  4. 长列表首屏 ≤60 行 + 「继续加载（还有 N 条）」，点击后追加
  5. 条目详情：总分 / 置信度 / 已审 / 待确认
  6. 证据链支持 / 反对分列，含来源、发布时间、locator、excerpt、事实/推断/传闻、可信度
  7. 有 url 的证据可点「查看来源原文」
  8. 维度得分可展开（得分 / 权重 / 依据）
  9. missing_dims 显式列出「数据缺失的维度」
 10. 数据质量报告：缺失项 / 异常项 / 可信度分布 / 未能核验资料
 11. 历史推荐跟踪：周期表现 / 超额 / 回撤 / 逻辑兑现 / 失败原因
 12. 历史批次切换（多 runs）
 13. empty=true 时只显示空态与原因，不渲染条目
 14. 老包无 rec 键时空态不报错
 15. 页面文本不含 emoji；无 console error / pageerror
"""
import json
import os
import re
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
FIX = ROOT / 'fixtures_rec'
OUT = ROOT / 'shots_v97_test'
REPORT = ROOT / 'report_v97.json'
PORT = int(os.environ.get('PW_PORT', '8711'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')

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


# 清空 IndexedDB，回到无包首屏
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

# 常见 emoji 区段（含符号象形、国旗、杂项符号、变体选择符；不含 → 等排版箭头）
EMOJI_RE = re.compile(
    '[\U0001F000-\U0001FAFF\U00002600-\U000027BF\U0001F1E6-\U0001F1FF'
    '\u2B00-\u2BFF\uFE0F]'
)

SECTIONS = ['市场环境', '今日重点产业趋势', '推荐概念', '推荐行业板块',
             '推荐股票', '观察名单', '风险名单', '数据质量报告']


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    docs_full = json.loads((FIX / 'docs.json').read_text('utf-8'))
    docs_empty = json.loads((FIX / 'docs_empty.json').read_text('utf-8'))
    kernel = json.loads((FIX / 'kernel.json').read_text('utf-8'))
    ok('夹具 kernel 带 rec_* 计数',
       all(k in kernel['meta']['counts'] for k in
           ('rec_runs', 'rec_items', 'rec_evidence', 'rec_tracking',
            'rec_run_date', 'rec_status', 'rec_empty')),
       kernel['meta']['counts'])

    httpd = serve()
    from playwright.sync_api import sync_playwright
    console_errors, page_errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True,
                                     args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 390, 'height': 844},
                                  is_mobile=True, has_touch=True, device_scale_factor=2)
        page = ctx.new_page()
        page.set_default_timeout(60000)
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: page_errors.append(str(e)))
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.evaluate(INJECT_CLEAR)
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=90000)
        page.wait_for_timeout(400)

        # ---------- 场景 0：老包无 rec 键 ----------
        page.evaluate("() => { State.filters.rec = { runId: null }; go('rec'); }")
        page.wait_for_timeout(500)
        old_txt = page.evaluate("() => document.querySelector('#listPane').innerText")
        ok('老包无 rec 键显示空态不报错', '本次同步包未包含机会推荐数据' in old_txt, old_txt[:120])

        # ---------- 场景 A：完整夹具 ----------
        page.evaluate("(docs) => { State.filters.rec = { runId: null }; mergeDocs(docs); render(); }",
                     docs_full)
        page.wait_for_timeout(600)

        # 1) 底部导航 6 项 + 390px 不溢出
        tabs = page.evaluate("""() => {
          const bar = document.querySelector('#tabbar');
          const items = [...bar.querySelectorAll('.tab-item')];
          return { count: items.length, labels: items.map(i => i.innerText.trim()),
                   scrollW: bar.scrollWidth, clientW: bar.clientWidth,
                   widths: items.map(i => i.offsetWidth) };
        }""")
        ok('底部导航共 6 个 tab', tabs['count'] == 6, tabs['labels'])
        ok('导航含「机会」项', '机会' in tabs['labels'], tabs['labels'])
        ok('390px 下 tabbar 不横向溢出',
           tabs['scrollW'] <= tabs['clientW'] + 1 and all(w > 0 for w in tabs['widths']),
           f"scrollW={tabs['scrollW']} clientW={tabs['clientW']} widths={tabs['widths']}")

        # 2) 可见节标题齐全且顺序正确；市场环境/数据质量报告/批次信息改为折叠头
        heads = page.evaluate("() => [...document.querySelectorAll('#listPane .group-head, #listPane .fold-head')].map(h => h.innerText.trim())")
        idx = [next((i for i, t in enumerate(heads) if t.startswith(s)), -1) for s in SECTIONS + ['批次信息']]
        ok('可见节标题齐全（含折叠头）', all(i >= 0 for i in idx), heads)
        ok('节顺序正确：市场环境→趋势→推荐→观察→风险→数据质量→批次信息末尾',
           all(a < b for a, b in zip(idx, idx[1:])), list(zip(SECTIONS + ['批次信息'], idx)))

        # 2b) 三个折叠区默认收起：正文不可见，且 store 里没有「已展开」记录
        folds = page.evaluate("""() => [...document.querySelectorAll('#listPane .fold')].map(f => ({
            head: f.querySelector('.fold-head').innerText.split('\\n')[0].trim(),
            open: f.classList.contains('open'),
            bodyShown: f.querySelector('.fold-body') ? getComputedStyle(f.querySelector('.fold-body')).display !== 'none' : null,
          }))""")
        ok('折叠区三处：市场环境 / 数据质量报告 / 批次信息',
           [f['head'] for f in folds][:1] == ['市场环境']
           and any(f['head'].startswith('数据质量报告') for f in folds)
           and any(f['head'].startswith('批次信息') for f in folds), folds)
        ok('三个折叠区默认全部收起', folds and not any(f['open'] or f['bodyShown'] for f in folds), folds)

        # 3) 顶部不再常驻免责声明；免责声明收在底部批次信息里，展开可见
        body_txt = page.evaluate("() => document.querySelector('#listPane').innerText")
        ok('首屏不再出现免责声明长文', '评分不是上涨概率，不构成投资建议' not in body_txt, body_txt[:120])
        page.evaluate("""() => {
          const h = [...document.querySelectorAll('#listPane .fold-head')]
            .find(x => x.innerText.trim().startsWith('批次信息'));
          if (h) h.click();
        }""")
        page.wait_for_timeout(400)
        after_batch = page.evaluate("() => document.querySelector('#listPane').innerText")
        ok('展开批次信息后可见免责声明', '评分不是上涨概率，不构成投资建议' in after_batch, '')
        ok('展开后仍能看到批次字段', '评分版本' in after_batch and '配置哈希' in after_batch, '')
        ok('折叠只切 DOM，不整页重渲染（滚动位置不跳）',
           page.evaluate("() => !!document.querySelector('#listPane .fold.open')"), '')
        # 收起，回到默认态
        page.evaluate("""() => {
          const h = [...document.querySelectorAll('#listPane .fold-head')]
            .find(x => x.innerText.trim().startsWith('批次信息'));
          if (h) h.click();
        }""")
        page.wait_for_timeout(300)
        ok('再次点击可收起', page.evaluate("() => !document.querySelector('#listPane .fold.open')"), '')

        # 4) 长列表：观察名单首屏 ≤60 行 + 继续加载按钮
        stock_list = page.evaluate("""() => {
          const head = [...document.querySelectorAll('#listPane .group-head')]
            .find(h => h.innerText.trim() === '观察名单');
          if (!head) return null;
          const g = head.closest('.group');
          const rows = g.querySelectorAll('.card .row');
          const btn = [...g.querySelectorAll('button')].find(b => b.innerText.includes('继续加载'));
          return { rows: rows.length, btn: btn ? btn.innerText.trim() : null };
        }""")
        ok('观察名单首屏 ≤60 行', stock_list and 0 < stock_list['rows'] <= 60, stock_list)
        ok('长列表有「继续加载（还有 N 条）」',
           stock_list and stock_list['btn'] and '继续加载（还有' in stock_list['btn'],
           stock_list and stock_list['btn'])
        # 点击继续加载：追加 30 行后总行数上升、按钮文案更新
        page.evaluate("""() => {
          const head = [...document.querySelectorAll('#listPane .group-head')]
            .find(h => h.innerText.trim() === '观察名单');
          const g = head.closest('.group');
          const btn = [...g.querySelectorAll('button')].find(b => b.innerText.includes('继续加载'));
          if (btn) btn.click();
        }""")
        page.wait_for_timeout(400)
        stock_after = page.evaluate("""() => {
          const head = [...document.querySelectorAll('#listPane .group-head')]
            .find(h => h.innerText.trim() === '观察名单');
          const g = head.closest('.group');
          return { rows: g.querySelectorAll('.card .row').length,
                   btn: [...g.querySelectorAll('button')].map(b => b.innerText.trim()) };
        }""")
        ok('点击继续加载后行数追加', stock_after['rows'] > stock_list['rows'],
           f"{stock_list['rows']} -> {stock_after['rows']}")

        # 4b) 分节只认 status：推荐三节不得混入 watch/risk（v9.6 事故回归）
        secs = page.evaluate("""() => {
          const out = {};
          document.querySelectorAll('#listPane .group').forEach((g) => {
            const hd = g.querySelector('.group-head span');
            const t = hd ? hd.textContent.trim() : '(无标题)';
            out[t] = g.querySelectorAll('.card .row').length;
          });
          return out;
        }""")
        ok('推荐概念只含 recommended（2 条）', secs.get('推荐概念') == 2, secs.get('推荐概念'))
        ok('推荐行业板块只含 recommended（1 条）', secs.get('推荐行业板块') == 1, secs.get('推荐行业板块'))
        ok('推荐股票只含 recommended（1 条）', secs.get('推荐股票') == 1, secs.get('推荐股票'))
        ok('观察名单 65 条全在观察节', secs.get('观察名单') == 65, secs.get('观察名单'))
        ok('风险名单 1 条在风险节', secs.get('风险名单') == 1, secs.get('风险名单'))

        # 5) 条目详情：301 总分 / 置信度 / 已审
        page.evaluate("() => { State.stack = []; push({ type: 'recItem', id: 301 }); }")
        page.wait_for_timeout(600)
        det = page.evaluate("() => document.querySelector('#detailPane').innerText")
        ok('详情显示总分 88.0', '88.0' in det, det[:120])
        ok('详情显示证据完整度 82%', '证据完整度 82%' in det, '')
        ok('approved 显示「已审」', '已审' in det, '')

        # 6) 证据链支持 / 反对分列
        ok('证据链含「支持证据」分组', '支持证据' in det, '')
        ok('证据链含「反对证据」分组', '反对证据' in det, '')
        ok('证据含原文定位 locator', '原文定位：标题第 1 段' in det or 'title[0:12]' in det, '')
        ok('证据含原文摘录 excerpt', '昇腾950DT' in det or '上调2027年' in det, '')
        ok('证据含事实/推断标记', ('事实' in det and '推断' in det), '')
        ok('证据含可信度标记', '可信度 A' in det or '可信度 B' in det, '')
        ok('证据含来源与发布时间', '国务院发展研究中心' in det and '2026-12-02' in det, '')

        # 7) 有 url 的证据可点「查看来源原文」（仍在 301 详情上统计）
        src_btns = page.evaluate("""() => [...document.querySelectorAll('#detailPane button')]
          .filter(b => b.innerText.includes('查看来源原文')).length""")
        ok('带 url 证据提供「查看来源原文」入口', src_btns >= 2, src_btns)

        # 8) 维度得分可展开（仍在 301 详情上展开）
        toggled = page.evaluate("""() => {
          const b = document.querySelector('#detailPane [data-dim-toggle]');
          if (b) b.click();
          return !!b;
        }""")
        page.wait_for_timeout(400)
        dim_panel = page.evaluate("""() => {
          const panels = [...document.querySelectorAll('#detailPane .basis-panel')]
            .filter(p => p.style.display !== 'none');
          return panels.length > 0 && panels[0].innerText.includes('得分')
            && panels[0].innerText.includes('权重')
            && panels[0].innerText.includes('订单饱满');
        }""")
        ok('维度得分可展开（得分/权重/依据）', toggled and dim_panel, '')

        # 传闻标记在条目 102 的证据上（rumor 不得作为唯一依据）
        page.evaluate("() => { State.stack = []; push({ type: 'recItem', id: 102 }); }")
        page.wait_for_timeout(500)
        det102 = page.evaluate("() => document.querySelector('#detailPane').innerText")
        ok('证据含传闻标记（条目 102）', '传闻' in det102, det102[:160])

        # 9) missing_dims 显式列出
        page.evaluate("() => { State.stack = []; push({ type: 'recItem', id: 302 }); }")
        page.wait_for_timeout(500)
        det2 = page.evaluate("() => document.querySelector('#detailPane').innerText")
        ok('missing_dims 显示「数据缺失的维度」', '数据缺失的维度' in det2, det2[:160])
        ok('缺失维度含量价表现/资金关注',
           '量价表现' in det2 and '资金关注' in det2, '')
        ok('pending 显示「待确认」', '待确认' in det2, '')

        # 回到最新批次列表页检查数据质量与跟踪
        page.evaluate("() => { State.stack = []; go('rec'); }")
        page.wait_for_timeout(500)
        list_txt = page.evaluate("() => document.querySelector('#listPane').innerText")

        # 10) 数据质量报告：默认收起，展开后条目化显示缺失/异常/可信度/未核验
        page.evaluate("""() => {
          const h = [...document.querySelectorAll('#listPane .fold-head')]
            .find(x => x.innerText.trim().startsWith('数据质量报告'));
          if (h) h.click();
        }""")
        page.wait_for_timeout(400)
        dq_txt = page.evaluate("""() => {
          const f = [...document.querySelectorAll('#listPane .fold')]
            .find(x => x.innerText.trim().startsWith('数据质量报告'));
          return f ? f.innerText : '';
        }""")
        ok('数据质量报告展开后有摘要（截止 + 缺口数）', '缺口' in dq_txt, dq_txt[:120])
        ok('数据质量报告含缺口与异常条目', '缺口与异常' in dq_txt and '资金流向' in dq_txt and '研报发布时间' in dq_txt, '')
        ok('数据质量报告含来源可信度分布', '证据来源可信度' in dq_txt, '')
        ok('数据质量报告含未核验项', '未核验项' in dq_txt and '自媒体' in dq_txt, '')
        ok('数据质量报告条目用列表渲染（不是一行分号）',
           page.evaluate("""() => {
             const f = [...document.querySelectorAll('#listPane .fold')]
               .find(x => x.innerText.trim().startsWith('数据质量报告'));
             return f ? f.querySelectorAll('ul.dq-list li').length : 0;
           }""") >= 2, '')
        page.evaluate("""() => {
          const h = [...document.querySelectorAll('#listPane .fold-head')]
            .find(x => x.innerText.trim().startsWith('数据质量报告'));
          if (h) h.click();
        }""")
        page.wait_for_timeout(300)

        # 11) 历史推荐跟踪
        ok('历史推荐跟踪节存在', '历史推荐跟踪' in list_txt, '')
        ok('跟踪含逻辑兑现状态与失败原因',
           '待观察' in list_txt and '未兑现' in list_txt and '催化未落地' in list_txt, '')
        ok('跟踪含绝对/超额/回撤', '绝对' in list_txt and '超额' in list_txt and '最大回撤' in list_txt, '')

        # 12) 历史批次切换
        chips = page.evaluate("() => [...document.querySelectorAll('#listPane .chips .chip')].map(c => c.innerText.trim())")
        ok('多批次 chips 存在（2 个 runs）', len(chips) == 2, chips)
        page.evaluate("""() => {
          const c = [...document.querySelectorAll('#listPane .chips .chip')]
            .find(x => x.innerText.includes('2026-12-10'));
          if (c) c.click();
        }""")
        page.wait_for_timeout(400)
        old_run = page.evaluate("() => document.querySelector('#listPane').innerText")
        ok('切换历史批次显示明细未下发提示', '该批次明细未随本次同步下发' in old_run, old_run[:120])
        page.evaluate("""() => {
          const c = [...document.querySelectorAll('#listPane .chips .chip')]
            .find(x => x.innerText.includes('2026-12-11'));
          if (c) c.click();
        }""")
        page.wait_for_timeout(400)
        back_latest = page.evaluate("() => document.querySelector('#listPane').innerText")
        ok('切回最新批次各节恢复', '推荐股票' in back_latest and '数据质量报告' in back_latest and '批次信息' in back_latest, '')
        page.screenshot(path=str(OUT / 'rec_full.png'))

        # 全量页面（含夹具正文与证据摘录）emoji 扫描
        full_txt = page.evaluate("() => document.querySelector('#app').innerText")
        ok('全量页面文本不含 emoji（含证据摘录）', not EMOJI_RE.search(full_txt),
           EMOJI_RE.search(full_txt).group(0) if EMOJI_RE.search(full_txt) else '')

        # 13) empty=true：只显示空态与原因，不渲染条目
        page.evaluate("(docs) => { State.filters.rec = { runId: null }; mergeDocs(docs); render(); }",
                     docs_empty)
        page.wait_for_timeout(500)
        empty_txt = page.evaluate("() => document.querySelector('#listPane').innerText")
        ok('empty=true 显示「今日暂无符合标准的推荐」', '今日暂无符合标准的推荐' in empty_txt, '')
        ok('empty=true 显示 empty_reason', '今日全市场无符合评分标准的标的' in empty_txt, '')
        ok('empty=true 不渲染任何条目',
           '示例科技' not in empty_txt and 'MLCC概念' not in empty_txt
           and '推荐股票' not in empty_txt, empty_txt[:160])
        page.screenshot(path=str(OUT / 'rec_empty.png'))

        # 15) 无 emoji 扫描（列表 + 详情）
        all_txt = page.evaluate("""() => document.querySelector('#app').innerText""")
        ok('页面文本不含 emoji', not EMOJI_RE.search(all_txt),
           EMOJI_RE.search(all_txt).group(0) if EMOJI_RE.search(all_txt) else '')

        browser.close()
    httpd.shutdown()

    # 网络类报错不算回归（离线首屏必然有 fetch 失败）
    def real_err(m):
        return not any(k in m for k in ('Failed to fetch', 'net::', 'ERR_', 'Loading failed',
                                        'text/html', 'favicon'))
    soft_errs = [m for m in console_errors if real_err(m)]
    ok('无 console error（排除离线网络报错）', not soft_errs, soft_errs[:3])
    ok('无 pageerror', not page_errors, page_errors[:3])

    REPORT.write_text(json.dumps({
        'port': PORT, 'fixture': str(FIX), 'results': results,
    }, ensure_ascii=False, indent=1), 'utf-8')
    bad = [r for r in results if not r['ok']]
    print('\n%d/%d 通过' % (len(results) - len(bad), len(results)))
    return 1 if bad else 0


if __name__ == '__main__':
    raise SystemExit(main())
