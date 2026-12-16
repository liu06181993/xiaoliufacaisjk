#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v6.1「时效资料」端到端验证（Playwright + 真实 v7 包 + 真 IDB）

跑法：
    cd stockdb/android/verify
    PW_PORT=8571 python3 verify_ttl.py

被测行为（全部在真浏览器里跑，不看单测）：
  T1 TTL 常量：kernel.meta.ttl_days=7、docs.meta.ttl_days=7、页面 ttlDays()===7
  T2 未过期可见：带 expire_at 的 note 在内存 / 时间线 / 详情 / 搜索索引里都能拿到
  T3 解禁排序：event_date 12/10 在 12/14 之前；标题旁有「还剩 N 天 / 今日解禁 / 已解禁」
  T4 过期不可见：expire_at 改到过去后重启，note 与 19 条 alerts 全部取不到
  T5 过期被删：内存里剔除（不是隐藏），d7 重写后 IDB 里也没有
  T6 toast 一次：启动只弹一次「N 项时效资料已到期，已移除」
  T7 同步不复活：过期包再灌一次 IDB 重启仍然不可见；直接 mergeDocs 过期条目也被拦
  T8 迁移安全：老包无 expire_at（永久资料）不误删、不提示
  T9 恢复可见：expire_at 改回 2026-12-17 后重启，note 与 alerts 全部回来
"""
import copy
import json
import os
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
DATA = ROOT.parent.parent / 'sync' / 'mobile'
REPORT = ROOT / 'report_v61_ttl.json'
PORT = int(os.environ.get('PW_PORT', '8571'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')

PAST = '2026-12-09T00:00:00+08:00'
FUTURE = '2026-12-17T00:00:00+08:00'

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


TOAST_HOOK = """
() => {
  window.__toasts = [];
  const hook = () => {
    const obs = new MutationObserver((ms) => {
      for (const m of ms) for (const n of m.addedNodes) {
        if (n.nodeType === 1 && n.classList && n.classList.contains('toast')) {
          window.__toasts.push(n.textContent || '');
        }
      }
    });
    obs.observe(document.body, { childList: true, subtree: true });
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', hook);
  else hook();
}
"""

INJECT_JS = None   # 由 inject_v7.INJECT_JS 填


def boot(page, payload, label):
    """灌包 → 重启 → 等正文落地（不限时等 toast 也不等，交给调用方断言）。"""
    page.evaluate(INJECT_JS, payload)
    page.reload(wait_until='domcontentloaded')
    page.wait_for_function('window.__ready === true', timeout=60000)
    page.wait_for_function('DB && DB.notes && DB.notes.size > 0', timeout=60000)
    page.wait_for_timeout(700)          # 让 idle 里的 loadDocs → purgeStale 走完
    print('  [%s] notes=%s alerts=%s hash=%s' % (
        label, page.evaluate('DB.notes.size'),
        page.evaluate('(DB.alerts || []).length'), page.evaluate('DB.meta.hash')))


def main():
    global INJECT_JS
    import inject_v7 as IV
    INJECT_JS = IV.INJECT_JS
    kernel = json.loads((DATA / 'kernel.json').read_text('utf-8'))
    docs = json.loads((DATA / 'docs.json').read_text('utf-8'))
    ttl_note = next((n for n in docs['notes'] if n.get('expire_at')), None)
    nid = ttl_note['id']
    print('kernel hash=%s ttl_days=%s · note %s「%s」expire_at=%s · alerts=%d'
          % (kernel['meta']['hash'], kernel['meta'].get('ttl_days'), nid,
             ttl_note['title'][:24], ttl_note.get('expire_at'), len(docs.get('alerts') or [])))

    # 三种包：正常 / 过期 / 老包（无时效字段）
    pkg_ok = {'kernel': kernel, 'docs': docs, 'shards': {}}
    stale = copy.deepcopy(docs)
    for n in stale['notes']:
        if n.get('expire_at'):
            n['expire_at'] = PAST
    for a in stale.get('alerts') or []:
        a['expire_at'] = PAST
    pkg_stale = {'kernel': kernel, 'docs': stale, 'shards': {}}
    legacy = copy.deepcopy(docs)
    for n in legacy['notes']:
        n.pop('expire_at', None)
    legacy.pop('alerts', None)
    pkg_legacy = {'kernel': kernel, 'docs': legacy}

    httpd = serve()
    from playwright.sync_api import sync_playwright

    metrics = {}
    errors, page_errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 412, 'height': 915}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        ctx.add_init_script('(' + TOAST_HOOK + ')()')
        page = ctx.new_page()
        page.set_default_timeout(30000)
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: page_errors.append(str(e)))

        # ---------------- A. 正常包 ----------------
        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        boot(page, pkg_ok, '正常包')

        ttl_days_page = page.evaluate('ttlDays()')
        metrics['ttl_days'] = {'kernel': kernel['meta'].get('ttl_days'),
                               'docs_meta': (docs.get('meta') or {}).get('ttl_days'),
                               'page': ttl_days_page}
        ok('T1 TTL 常量 7 天（kernel / docs.meta / 页面）',
           kernel['meta'].get('ttl_days') == 7 and (docs.get('meta') or {}).get('ttl_days') == 7
           and ttl_days_page == 7, metrics['ttl_days'])

        vis = page.evaluate("""(async () => {
          const nid = %d;
          const n = getNote(nid);
          const tl = timelineOf({ kinds: ['note'] }).filter(x => x.id === nid).length;
          const idx = (IX.noteByCode.get('688796.SH') || []).includes(nid);
          push({ type: 'note', id: nid });
          await new Promise(r => setTimeout(r, 260));
          const txt = document.body.innerText;
          const hasTtl = txt.includes('7 天后自动移除');
          const hasAlertGroup = txt.includes('时效条目');
          const hasCountdown = /还剩 \\d+ 天|今日解禁|已解禁/.test(txt);
          const live = liveAlerts().length, all = (DB.alerts || []).length;
          State.stack.length = 0; $('#sheetHost').innerHTML = ''; render();
          return { nid, found: !!n, title: n && n.title, tl, idx, hasTtl, hasAlertGroup, hasCountdown, live, all };
        })()""" % nid)
        metrics['visible'] = vis
        ok('T2 未过期可见（内存 / 时间线 / 代码索引 / 详情 / 时效块）',
           vis['found'] and vis['tl'] == 1 and vis['idx'] and vis['hasTtl'] and vis['hasAlertGroup'],
           'tl=%s idx=%s ttl块=%s 条目块=%s 倒计时=%s live=%s/%s'
           % (vis['tl'], vis['idx'], vis['hasTtl'], vis['hasAlertGroup'], vis['hasCountdown'],
              vis['live'], vis['all']))
        ok('T2b 19 条 alerts 全部在有效期内', vis['live'] == 19 and vis['all'] == 19,
           'live=%s all=%s' % (vis['live'], vis['all']))

        ordv = page.evaluate("""(async () => {
          push({ type: 'alerts' });
          await new Promise(r => setTimeout(r, 260));
          const rows = [...document.querySelectorAll('.row')].map(r => r.innerText.replace(/\\n/g, ' '));
          const want = liveAlerts().filter(a => a.kind === '解禁')
            .sort((a, b) => String(a.event_date).localeCompare(String(b.event_date)))
            .map(a => a.name);
          const got = rows.filter(t => want.some(n => t.includes(n))).map(t => t.split(' ')[0]);
          const cd = rows.filter(t => /还剩 \\d+ 天|今日解禁|已解禁/.test(t)).length;
          State.stack.length = 0; $('#sheetHost').innerHTML = ''; render();
          return { want, got, cd };
        })()""")
        metrics['unlock_order'] = ordv
        ok('T3 解禁按 event_date 排序 12/10 在 12/14 前，且带倒计时',
           ordv['got'][:5] == ordv['want'][:5] and ordv['cd'] >= 5,
           'want=%s got=%s 倒计时行=%s' % (ordv['want'], ordv['got'], ordv['cd']))

        # ---------------- B. 过期包（expire_at 改到过去）----------------
        boot(page, pkg_stale, '过期包')
        st = page.evaluate("""(() => {
          const nid = %d;
          const tl = timelineOf({ kinds: ['note'] }).filter(x => x.id === nid).length;
          const byCode = (IX.noteByCode.get('688796') || []).filter(id => id === nid).length;
          const d7 = null;
          return { hasNote: DB.notes.has(nid), getNote: !!getNote(nid), memNotes: DB.notes.size,
                   alerts: (DB.alerts || []).length, live: liveAlerts().length, tl, byCode,
                   excerpts: DB.excerpts.filter(x => x.nid === nid).length };
        })()""" % nid)
        idle = page.evaluate("""(async () => {
          push({ type: 'alerts' });
          await new Promise(r => setTimeout(r, 240));
          const empty = document.body.innerText.includes('没有在有效期内的条目');
          State.stack.length = 0; $('#sheetHost').innerHTML = ''; render();
          return empty;
        })()""")
        metrics['stale_mem'] = st
        ok('T4 过期不可见（内存 / getNote / 时间线 / 代码索引 / 摘录 / 条目页）',
           (not st['hasNote']) and (not st['getNote']) and st['tl'] == 0 and st['byCode'] == 0
           and st['alerts'] == 0 and st['live'] == 0 and st['excerpts'] == 0 and idle,
           '内存notes=%s has=%s tl=%s byCode=%s alerts=%s 摘录=%s 条目页空态=%s'
           % (st['memNotes'], st['hasNote'], st['tl'], st['byCode'], st['alerts'], st['excerpts'], idle))

        d7chk = page.evaluate("""(async () => {
          const d = await loadJsonGz(V7.D);
          if (!d) return { ok: false, why: 'd7 读不出' };
          return { ok: true, notes: d.notes.length, alerts: (d.alerts || []).length,
                   excerpt_total: d.excerpts.length,
                   hasNote: d.notes.some(n => n.id === %d),
                   excerpts: d.excerpts.filter(x => x.nid === %d).length };
        })()""" % (nid, nid))
        metrics['stale_idb'] = d7chk
        ok('T5 过期被删（d7 已重写，IDB 里没有该 note / alerts / 摘录）',
           d7chk['ok'] and (not d7chk['hasNote']) and d7chk['alerts'] == 0 and d7chk['excerpts'] == 0
           and d7chk['notes'] == 22 and d7chk['excerpt_total'] < 2785,
           'd7 notes=%s alerts=%s hasNote=%s 该note摘录=%s 摘录总数=%s'
           % (d7chk.get('notes'), d7chk.get('alerts'), d7chk.get('hasNote'), d7chk.get('excerpts'), d7chk.get('excerpt_total')))

        toasts = page.evaluate('window.__toasts')
        hit = [t for t in toasts if '项时效资料已到期，已移除' in t]
        metrics['toasts'] = toasts
        ok('T6 toast 只弹一次且文案对', len(hit) == 1 and hit[0].strip().startswith('20 项'),
           'toasts=%s' % toasts)

        # ---------------- C. 同步 / 再导入不复活 ----------------
        boot(page, pkg_stale, '过期包再灌一次')
        again = page.evaluate("""(() => {
          const nid = %d;
          const before = DB.notes.size;
          mergeDocs({ notes: [{ id: 99999, date: '2026-12-10', type: '避雷针', title: '过期样本',
                                expire_at: '%s', summary: '', content: 'x' }],
                       alerts: [{ id: 99998, note_id: 99999, kind: '解禁', level: '高', code: '000000',
                                  name: '过期样本', label: '', detail: '', event_date: '2026-12-10',
                                  expire_at: '%s' }] });
          return { hasNote: DB.notes.has(nid), memNotes: before,
                   alerts: (DB.alerts || []).length, sample: DB.notes.has(99999) };
        })()""" % (nid, PAST, PAST))
        metrics['revive'] = again
        ok('T7 同步不复活（重现灌包 + mergeDocs 过期条目都被同一判据拦掉）',
           (not again['hasNote']) and again['memNotes'] == 22 and again['alerts'] == 0
           and (not again['sample']),
           'hasNote=%s 内存notes=%s alerts=%s 合成过期条目=%s'
           % (again['hasNote'], again['memNotes'], again['alerts'], again['sample']))

        # ---------------- D. 老包（无 expire_at / 无 alerts）----------------
        boot(page, pkg_legacy, '老包')
        lg = page.evaluate("""(() => ({ hasNote: DB.notes.has(%d), memNotes: DB.notes.size,
                                  alerts: (DB.alerts || []).length,
                                  toasts: (window.__toasts || []).length }))()""" % nid)
        metrics['legacy'] = lg
        ok('T8 老包按永久资料：不误删、不提示',
           lg['hasNote'] and lg['memNotes'] == 23 and lg['alerts'] == 0 and lg['toasts'] == 0,
           'hasNote=%s notes=%s alerts=%s toasts=%s'
           % (lg['hasNote'], lg['memNotes'], lg['alerts'], lg['toasts']))

        # ---------------- E. 恢复 2026-12-17 再验可见 ----------------
        boot(page, pkg_ok, '恢复原包')
        back = page.evaluate("""(() => ({ hasNote: DB.notes.has(%d), live: liveAlerts().length,
                                     all: (DB.alerts || []).length,
                                     toasts: (window.__toasts || []).length }))()""" % nid)
        metrics['restored'] = back
        ok('T9 恢复 expire_at=2026-12-17 后 note 与 19 条 alerts 全部可见',
           back['hasNote'] and back['live'] == 19 and back['all'] == 19 and back['toasts'] == 0,
           '%s' % back)

        # ---------------- F. 一致性 / 无报错 ----------------
        cons = page.evaluate("""(() => ({ links_own: DB.links.length,
                                     links_ths: DB.meta.counts.links_ths,
                                     excerpts: DB.excerpts.length, notes: DB.notes.size,
                                     alerts: (DB.alerts || []).length,
                                     hash: DB.meta.hash }))()""")
        metrics['consistency'] = cons
        ok('F1 数据一致性：notes 23 / excerpts 2785 / links 63352+14',
           cons['notes'] == 23 and cons['excerpts'] == 2785 and cons['alerts'] == 19
           and cons['links_ths'] == 63352 and cons['links_own'] == 14,
           '%s' % cons)
        ok('F2 全程无 console error / pageerror', not errors and not page_errors,
           'console=%s page=%s' % (errors[:2], page_errors[:2]))

        ctx.close()
        browser.close()

    passed = sum(1 for r in results if r['ok'])
    REPORT.write_text(json.dumps({'total': len(results), 'passed': passed, 'metrics': metrics,
                                  'results': results}, ensure_ascii=False, indent=1), 'utf-8')
    print('\n%d/%d 通过 → %s' % (passed, len(results), REPORT))
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
