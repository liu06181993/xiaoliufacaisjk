#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v6.2 回归：同步事务 / 研报链路 / 本地编辑可靠性 / 展示口径。

跑法：
    cd stockdb/android/verify
    PW_PORT=8573 python3 verify_v62.py

被测行为（全部在真 Chromium + 真 IndexedDB 里跑）：
  T1  时间口径：UTC 存储（带 Z）+ 北京时间展示，老格式（无 Z）按 UTC 解释不偏移
  T2  启动回放：changes 队列里的报告在 kernel/docs 合并之后仍然生效（不被整体替换冲掉）
  T3  op 分派：delete 清关联、verify 改 review_status、未知 op/table 明确失败
  T4  op_id 幂等：同一条操作入队两次只有一条
  T5  同 hash 判据：docs 缺失/版本不符时不算「已是最新」，不再误报完整
  T6  事务：validateKernel / validateDocs 拦坏包；commitStaged 失败不动已生效数据
  T7  研报合并：篇数 / 撤回语义 / 主覆盖与相关提及分组 / 预测与评级变化 / 分析师可搜
  T8  ops 包校验：非法代码、javascript 链接、未知表 → 整套拒绝，一条都不写
  T9  XSS：行内 html 被消毒，<img onerror> 进不了 DOM
  T10 gzip 字节回退：localStorage 通道下 Uint8Array 走 base64 包装，能原样读回
  T11 外链白名单：javascript: / intent: 不调原生 openUrl
"""
import json
import os
import threading
import http.server
import socketserver
from pathlib import Path

ROOT = Path(__file__).resolve().parent
V62 = ROOT / 'v62'
WWW = ROOT.parent / 'app' / 'src' / 'main' / 'assets' / 'www'
DATA = ROOT.parent.parent / 'sync' / 'mobile'
REPORT = ROOT / 'report_v62.json'
PORT = int(os.environ.get('PW_PORT', '8573'))
CHROME = os.environ.get('PW_EXECUTABLE', '/usr/local/bin/chromium')

results = []


def ok(name, passed, detail=''):
    results.append({'name': name, 'ok': bool(passed), 'detail': str(detail)[:400]})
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


INJECT_JS = """
async (payload) => {
  const db = await new Promise((res, rej) => {
    const r = indexedDB.open('stockdb', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('kv');
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
  const put = (k, v) => new Promise((res) => {
    const t = db.transaction('kv', 'readwrite').objectStore('kv').put(v, k);
    t.onsuccess = () => res(true);
    t.onerror = () => res(false);
  });
  if (payload.kernel) await put('k7', payload.kernel);
  if (payload.docs) await put('d7', payload.docs);
  if (payload.changes) await put('changes', payload.changes);
  if (payload.settings) await put('settings', payload.settings);
  return true;
}
"""


def load_plain():
    kernel = json.loads((DATA / 'kernel.json').read_text('utf-8'))
    docs = json.loads((DATA / 'docs.json').read_text('utf-8'))
    return kernel, docs


def load_reports():
    kernel = json.loads((V62 / 'kernel_reports.json').read_text('utf-8'))
    docs = json.loads((V62 / 'docs_reports.json').read_text('utf-8'))
    return kernel, docs


def boot(page, payload, label, need_notes=True):
    page.evaluate(INJECT_JS, payload)
    page.reload(wait_until='domcontentloaded')
    page.wait_for_function('window.__ready === true', timeout=60000)
    if need_notes:
        page.wait_for_function('DB && DB.notes && DB.notes.size > 0', timeout=60000)
    page.wait_for_timeout(900)      # 让 idle 里的 loadDocs / purgeStale 走完
    print('  [%s] notes=%s reports=%s hash=%s' % (
        label, page.evaluate('DB.notes.size'), page.evaluate('DB.reports.size'),
        page.evaluate('DB.meta.hash')))


def main():
    kernel, docs = load_plain()
    kr, dr = load_reports()
    print('普通包 hash=%s；研报包 hash=%s（研报 %d 篇）'
          % (kernel['meta']['hash'], kr['meta']['hash'], (dr.get('meta') or {}).get('reports', 0)))

    httpd = serve()
    from playwright.sync_api import sync_playwright

    console_errors, page_errors = [], []
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=CHROME, headless=True, args=['--no-sandbox'])
        ctx = browser.new_context(viewport={'width': 412, 'height': 915}, is_mobile=True, has_touch=True)
        page = ctx.new_page()
        page.set_default_timeout(30000)
        page.on('console', lambda m: console_errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: page_errors.append(str(e)))

        page.goto('http://127.0.0.1:%d/index.html' % PORT, wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        boot(page, {'kernel': kernel, 'docs': docs, 'settings': {}}, '基础包')

        # ---------------- T1 时间口径 ----------------
        t1 = page.evaluate("""() => {
          const a = dateTime('2026-12-10T13:30:00Z');       // UTC → 北京 21:30
          const b = dateTime('2026-12-10 13:30:00');        // v6.1 老格式（无时区 = UTC）
          const c = dateTime('2026-12-10');                 // 纯日期
          const d = nowStr();
          const e = todayStr();
          return { a, b, c, d, e, hasZ: /Z$/.test(d), off: parseInt(String(new Date().getTimezoneOffset ? 0 : 0)) };
        }""")
        ok('T1 时间展示统一按北京时间（UTC 存储，含老记录）',
           t1['a'] == '2026-12-10 21:30' and t1['b'] == '2026-12-10 21:30'
           and t1['c'] == '2026-12-10' and t1['hasZ'] and len(t1['e']) == 10, t1)

        # ---------------- T2 启动回放 ----------------
        report_op = {
            'op': 'upsert', 'table': 'reports',
            'op_id': 'op_test_replay_1', 'created_at': '2026-12-10T12:00:00.000Z',
            'data': {
                'id': 'rep_local_1', 'title': '本地补录：某公司订单落地', 'org': '自记',
                'date': '2026-12-10', 'summary': '本地补录的研报，重启后必须还在',
                'coverage': [{'code': '000001.SZ', 'role': 'primary', 'evidence': '公告'}],
                'key_points': ['订单落地'], 'status': 'active',
            },
        }
        boot(page, {'kernel': kernel, 'docs': docs, 'changes': [report_op],
                    'settings': {'lastMasterSyncAt': '2026-12-10T12:00:00Z'}}, '带本地研报')
        t2 = page.evaluate("""() => {
          const r = DB.reports.get('rep_local_1');
          const rel = DB.report_stocks.filter(x => String(x.rid) === 'rep_local_1');
          const promoted = !!getReport('rep_local_1');
          return { found: !!r, title: r && r.title, rel: rel.length, role: rel[0] && rel[0].role,
                   promoted, inQueue: Changes.ops.length };
        }""")
        ok('T2 启动回放本地研报（docs 合并后仍然生效）',
           t2['found'] and t2['rel'] == 1 and t2['role'] == 'primary' and t2['promoted'], t2)

        # ---------------- T3 op 分派 ----------------
        t3 = page.evaluate("""() => {
          const out = {};
          const res = applyOp({ op: 'verify', table: 'reports', data: { id: 'rep_local_1', verified: true } });
          out.verify = res;
          out.review = (getReport('rep_local_1') || {}).review_status;
          out.del = applyOp({ op: 'delete', table: 'reports', data: { id: 'rep_local_1' } });
          out.afterDel = !!getReport('rep_local_1');
          out.relAfterDel = DB.report_stocks.filter(x => String(x.rid) === 'rep_local_1').length;
          out.badOp = applyOp({ op: 'merge', table: 'reports', data: {} });
          out.badTable = applyOp({ op: 'upsert', table: 'secrets', data: { id: 1 } });
          out.verifyMissing = applyOp({ op: 'verify', table: 'reports', data: { id: '不存在的' } });
          return out;
        }""")
        ok('T3 op 分派：verify/delete 生效且清关联，未知 op / 表 / 缺记录明确失败',
           t3['verify']['ok'] and t3['review'] == 'approved' and t3['del']['ok']
           and not t3['afterDel'] and t3['relAfterDel'] == 0
           and not t3['badOp']['ok'] and not t3['badTable']['ok'] and not t3['verifyMissing']['ok'], t3)

        # ---------------- T4 op_id 幂等 ----------------
        t4 = page.evaluate("""(async () => {
          const before = Changes.ops.length;
          const op = { op: 'upsert', table: 'reports', op_id: 'op_dup_1',
                       data: { id: 'rep_dup_1', title: '重复导入测试', date: '2026-12-10' } };
          const r1 = await pushOp({ ...op });
          const r2 = await pushOp({ ...op });
          const n = Changes.ops.filter(o => o.op_id === 'op_dup_1').length;
          const persisted = (await Store.get('changes') || []).filter(o => o.op_id === 'op_dup_1').length;
          await recordDelete('reports', { id: 'rep_dup_1' });
          return { before, r1: r1.ok, r2dup: !!r2.dup, n, persisted, after: Changes.ops.length };
        })()""")
        ok('T4 同 op_id 只入队一次（内存与磁盘一致）',
           t4['r1'] and t4['r2dup'] and t4['n'] == 1 and t4['persisted'] == 1, t4)

        # ---------------- T5 同 hash 判据 ----------------
        t5 = page.evaluate("""(async () => {
          const st1 = await shouldSkipSameHash(DB.meta.hash, DB.meta.shards || {});
          await Store.del('d7');
          const st2 = await shouldSkipSameHash(DB.meta.hash, DB.meta.shards || {});
          await Store.set('d7', DB.docs ? DB.docs : null);
          return { same: st1.st.same, skip1: st1.skip, docsReady1: st1.st.docsReady,
                   skip2: st2.skip, why2: st2.why, docsReady2: st2.st.docsReady };
        })()""")
        ok('T5 同 hash 但正文包缺失 → 不再判「已是最新」',
           t5['same'] and t5['skip1'] and t5['docsReady1']
           and (not t5['skip2']) and t5['why2'] == 'docs' and not t5['docsReady2'], t5)
        page.evaluate(INJECT_JS, {'kernel': kernel, 'docs': docs, 'changes': []})
        page.reload(wait_until='domcontentloaded')
        page.wait_for_function('window.__ready === true', timeout=60000)
        page.wait_for_timeout(700)

        # ---------------- T6 事务校验与失败回滚 ----------------
        t6 = page.evaluate("""(async () => {
          const out = {};
          const bad = [];
          const tryV = (fn, tag) => { try { fn(); bad.push(tag + ':没报错'); } catch (e) { /* 预期抛错 */ } };
          tryV(() => validateKernel({ stocks: [] }), '无hash');
          tryV(() => validateKernel({ meta: { hash: 'x', schema: 10 }, stocks: { rows: [] } }), 'schema高');
          tryV(() => validateKernel({ meta: { hash: 'x', counts: { stocks: 3 } }, stocks: { rows: [[1]] } }), 'counts不符');
          tryV(() => validateDocs({ kind: 'docs', notes: [] }, { meta: { docs_size: 999 } }, '{"kind":"docs"}'), '正文包长度');
          out.badGuards = bad;
          const good = validateKernel(JSON.parse(JSON.stringify(DB.meta ? { meta: DB.meta, stocks: {} } : {})));
          out.goodOk = !!good;
          /* 提交失败（模拟写盘失败）：已生效数据必须不变 */
          const prevHash = DB.meta.hash;
          const prevK = await Store.get('k7');
          const realSave = window.saveJsonGz;
          window.saveJsonGz = async () => false;
          let threw = false;
          try { await commitStaged({ meta: { hash: 'deadbeef0000' }, stocks: [] }, null); } catch (e) { threw = true; }
          window.saveJsonGz = realSave;
          const kAfter = await Store.get('k7');
          out.commitThrew = threw;
          out.kernelUntouched = JSON.stringify(kAfter) === JSON.stringify(prevK);
          out.prevHash = prevHash;
          out.active = await Store.get('active');
          return out;
        })()""")
        ok('T6 坏包被拦（hash/schema/计数/正文包长度），写盘失败不改动已生效数据',
           t6['badGuards'] == [] and t6['commitThrew'] and t6['kernelUntouched'], t6)

        # ---------------- T7 研报合并 ----------------
        boot(page, {'kernel': kr, 'docs': dr, 'changes': []}, '研报包')
        t7 = page.evaluate("""(async () => {
          const out = {};
          out.count = DB.reports.size;
          out.active = [...DB.reports.values()].filter(liveReport).length;
          out.timeline = timelineOf({ kinds: ['report'] }).length;
          const withdrawn = [...DB.reports.values()].find(r => (r.status || 'active') === 'withdrawn');
          out.withdrawnHidden = withdrawn ? !timelineOf({ kinds: ['report'] }).some(x => x.id === withdrawn.id) : null;
          out.primary = reportsOfCodeByRole('000001.SZ').primary.length;
          out.material = reportsOfCodeByRole('000002.SZ').material.length;
          out.incidental = reportsOfCodeByRole('000006.SZ').incidental.length;
          const withFc = DB.reportForecasts.length ? String(DB.reportForecasts[0].rid) : '';
          out.forecasts = forecastsOfReport(withFc).length;
          out.revisions = revisionsOfReport(withFc).length;
          /* 详情页渲染（真 DOM）：挑有预测的那篇 */
          const fcRid = DB.reportForecasts.length ? String(DB.reportForecasts[0].rid) : '';
          push({ type: 'report', id: fcRid });
          await new Promise(r => setTimeout(r, 300));
          const txt = document.body.innerText;
          out.detailHasType = /业绩点评|公司深度|行业深度|首次覆盖/.test(txt);
          out.detailHasAnalyst = /分析师/.test(txt);
          out.detailHasForecast = /财年/.test(txt);
          out.detailHasRisk = /核心逻辑|风险/.test(txt);
          out.detailHasChange = /评级 \/ 预测变化|目标价/.test(txt);
          out.detailHasCoverage = /主覆盖股票/.test(txt);
          /* 撤回的那篇：详情必须明确标「已撤回」 */
          const wd = [...DB.reports.values()].find(r => (r.status || 'active') === 'withdrawn');
          State.stack.length = 0;
          document.querySelectorAll('#sheetHost .sheet-mask').forEach(m => m.remove());
          render();
          if (wd) { push({ type: 'report', id: wd.id }); }
          await new Promise(r => setTimeout(r, 250));
          out.withdrawnNotice = wd ? document.body.innerText.includes('已撤回') : null;
          State.stack.length = 0; document.querySelectorAll('#sheetHost .sheet-mask').forEach(m => m.remove()); render();
          /* 搜索命中分析师 / 核心逻辑 */
          const hits = timelineOf({ kinds: ['report'] }).filter(x => searchText(x.title, x.org,
            Array.isArray(x.analysts) ? x.analysts.join(' ') : '', Array.isArray(x.key_points) ? x.key_points.join(' ') : '').includes('张三')).length;
          out.searchByAnalyst = hits;
          return out;
        })()""")
        ok('T7 研报入包 + 撤回过滤 + 角色分组 + 预测/变化 + 分析师可搜',
           t7['count'] == 3 and t7['active'] == 2 and t7['timeline'] == 2 and t7['withdrawnHidden']
           and t7['primary'] >= 1 and t7['material'] >= 1 and t7['incidental'] >= 1
           and t7['forecasts'] == 2 and t7['revisions'] == 1
           and t7['detailHasType'] and t7['detailHasAnalyst'] and t7['detailHasForecast']
           and t7['detailHasRisk'] and t7['detailHasChange'] and t7['detailHasCoverage']
           and t7['withdrawnNotice'] and t7['searchByAnalyst'] >= 1, t7)

        # ---------------- T7b 数据侧新角色 primary_coverage + 列表主覆盖 ----------------
        t7b = page.evaluate("""(async () => {
          const rid = [...DB.reports.values()].find((r) => liveReport(r)).id;
          const code = '600000.SH';
          DB.report_stocks.push({ rid: String(rid), code, role: 'primary_coverage', evidence: null });
          buildIndexes();                    /* 真实链路里 mergeDocs 会重建索引，这里手动重建 */
          const byRole = reportsOfCodeByRole(code);
          const cov = primaryNamesOfReport(rid);
          /* 资料页「研报」分段渲染里应出现「主覆盖 <名称>」 */
          State.filters.timeline.kind = 'report';
          State.tab = 'timeline';
          render();
          await new Promise((r) => setTimeout(r, 400));
          const t = (document.querySelector('#listPane') || {}).innerText || '';
          return {
            roleNormalized: normRole('primary_coverage') === 'primary',
            inPrimary: byRole.primary.some((r) => String(r.id) === String(rid)),
            notMaterial: byRole.material.every((r) => String(r.id) !== String(rid)),
            covText: cov.text,
            listHasCoverage: /主覆盖/.test(t),
          };
        })()""")
        ok('T7b 新角色 primary_coverage 归入主覆盖，列表显示「主覆盖 标的」',
           t7b['roleNormalized'] and t7b['inPrimary'] and t7b['notMaterial']
           and bool(t7b['covText']) and t7b['listHasCoverage'], t7b)

        # ---------------- T7c 研报重点数据：卡片 chips / 详情顺序 / 筛选 ----------------
        t7c = page.evaluate("""(async () => {
          const rid = 1;
          const k = reportKeyFacts(getReport(rid));
          State.filters.timeline.kind = 'report';
          State.filters.timeline.type = 'all';
          State.filters.timeline.rating = 'all';
          State.tab = 'timeline';
          render();
          await new Promise((r) => setTimeout(r, 400));
          const listTxt = (document.querySelector('#listPane') || {}).innerText || '';
          push({ type: 'report', id: rid });
          await new Promise((r) => setTimeout(r, 400));
          const t = (document.querySelector('#detailPane') || {}).innerText || '';
          const iKey = t.indexOf('重点数据');
          const iPoint = t.indexOf('核心观点');
          const iRisk = t.indexOf('风险');
          const iAi = t.indexOf('AI 摘要');
          const iSrc = t.indexOf('原文与证据');
          const out = {
            rating: k.rating, tp: k.tp, tpPrev: k.tpPrev, tpChg: k.tpChg,
            eps: k.eps, fy: k.fy,
            chipRating: /买入（前次 增持）/.test(listTxt),
            chipTp: /目标价 1,900\.00 元（前次 1,750\.00，\+8\.6%）/.test(listTxt),
            chipEps: /2026E EPS 78\.00/.test(listTxt),
            order: iKey >= 0 && iPoint > iKey && iRisk > iPoint && iAi > iRisk && iSrc > iAi,
            aiLabeled: /AI 摘要/.test(t),
            hasPeCol: /PE/.test(t) && /营收（亿元）/.test(t),
            hasEvidence: /p3 表2/.test(t),
            tpChangeText: /目标价[\s\S]{0,4}1,900\.00 元（前次 1,750\.00，\+8\.6%）/.test(t),
          };
          State.stack.length = 0;
          document.querySelectorAll('#sheetHost .sheet-mask').forEach((m) => m.remove());
          /* 筛选：只看「行业深度」应把公司报告筛掉 */
          State.filters.timeline.type = 'industry_deep';
          State.filters.timeline.kind = 'report';
          render();
          await new Promise((r) => setTimeout(r, 300));
          const onlyInd = (document.querySelector('#listPane') || {}).innerText || '';
          out.filterWorks = /半导体设备行业深度/.test(onlyInd) && !/贵州茅台/.test(onlyInd);
          State.filters.timeline.type = 'all';
          render();
          return out;
        })()""")
        ok('T7c 研报重点数据：卡片 chips（评级/目标价/预测）、详情排序、筛选生效',
           t7c['rating'] == '买入' and t7c['tp'] == 1900 and t7c['tpPrev'] == 1750
           and abs((t7c['tpChg'] or 0) - 8.6) < 0.1 and t7c['eps'] == 78 and t7c['fy'] == '2026E'
           and t7c['chipRating'] and t7c['chipTp'] and t7c['chipEps']
           and t7c['order'] and t7c['aiLabeled'] and t7c['hasPeCol'] and t7c['hasEvidence']
           and t7c['tpChangeText'] and t7c['filterWorks'], t7c)

        # ---------------- T8 ops 包校验 ----------------
        t8 = page.evaluate("""() => {
          const bad1 = validateOpsPack([{ op: 'upsert', table: 'reports', data: { title: 'x', date: '2026-12-10', stocks: ['600000'] } }]);
          const bad2 = validateOpsPack([{ op: 'upsert', table: 'reports', data: { title: 'x', date: '2026-12-10', url: 'javascript:alert(1)' } }]);
          const bad3 = validateOpsPack([{ op: 'upsert', table: 'nope', data: {} }]);
          const bad4 = validateOpsPack([{ op: 'upsert', table: 'reports', data: { title: 'x', date: '2026-12-10', stocks: ['999999.SZ'] } }]);
          const good = validateOpsPack([{ op: 'upsert', table: 'reports', op_id: 'g1',
            data: { title: 'ok', date: '2026-12-10', coverage: [{ code: '000001.SZ', role: 'primary' }] } }]);
          return { b1: bad1.bad.length, b2: bad2.bad.length, b3: bad3.bad.length, b4: bad4.bad.length,
                   good: good.bad.length, goodOps: good.ops.length, msg2: (bad2.bad[0] || '') };
        }""")
        ok('T8 ops 包整套校验：代码格式 / 链接协议 / 表名 / 库内股票 / 重复 id',
           t8['b1'] and t8['b2'] and t8['b3'] and t8['b4'] and t8['good'] == 0 and t8['goodOps'] == 1, t8)

        # ---------------- T9 XSS 消毒 ----------------
        t9 = page.evaluate("""(async () => {
          const evil = '<img src=x onerror="window.__pwn=1">正常标题';
          const el = row({ title: evil, sub: '<script>window.__pwn2=1<\\/script>副标题' });
          document.body.append(el);
          await new Promise(r => setTimeout(r, 80));
          const out = { img: el.querySelectorAll('img').length, script: el.querySelectorAll('script').length,
                        text: el.innerText, pwn: !!window.__pwn, pwn2: !!window.__pwn2 };
          el.remove();
          return out;
        })()""")
        ok('T9 行内 HTML 消毒：<img onerror> / <script> 被降级为文本',
           t9['img'] == 0 and t9['script'] == 0 and not t9['pwn'] and not t9['pwn2']
           and '正常标题' in t9['text'], t9)

        # ---------------- T10 gzip 字节回退 ----------------
        t10 = page.evaluate("""(async () => {
          const realDb = Store.db;
          Store.db = null;                                  /* 强制走 localStorage 通道 */
          const bytes = await gzipBytes(JSON.stringify({ hello: '研报', n: 42 }));
          const okSet = await Store.set('t10_probe', bytes);
          const raw = localStorage.getItem('sdb_t10_probe') || '';
          const back = await Store.get('t10_probe');
          const isBytes = back instanceof Uint8Array;
          const text = isBytes ? await new Response(
            new Blob([back]).stream().pipeThrough(new DecompressionStream('gzip'))).text() : '';
          const obj = text ? JSON.parse(text) : null;
          /* 大包不往 5MB 通道里塞：明确失败而不是假装成功 */
          const tooBig = await saveJsonGz('t10_big', { pad: 'x'.repeat(1600000) });
          localStorage.removeItem('sdb_t10_probe');
          localStorage.removeItem('sdb_t10_big');
          Store.db = realDb;
          return { okSet, wrapped: raw.indexOf('__sdb_bytes__') >= 0, isBytes, obj, tooBig };
        })()""")
        ok('T10 localStorage 回退通道：字节走 base64 包装可还原，超大包明确失败',
           t10['okSet'] and t10['wrapped'] and t10['isBytes']
           and t10['obj'] and t10['obj']['hello'] == '研报' and t10['tooBig'] is False, t10)

        # ---------------- T11 外链白名单 ----------------
        t11 = page.evaluate("""() => {
          const calls = [];
          window.Native = Object.assign({}, window.Native, { openUrl: (u) => calls.push(u) });
          openUrl('javascript:alert(1)');
          openUrl('intent://x#Intent;scheme=http;end');
          openUrl('https://example.com/a');
          return { calls };
        }""")
        ok('T11 外链只放行 http/https',
           len(t11['calls']) == 1 and t11['calls'][0].startswith('https://'), t11)

        # ---------------- T12 行情快照与龙虎榜渲染 ----------------
        t12 = page.evaluate("""(async () => {
          mergeMarket({
            quote_dates: ['2026-12-10'],
            quote: { codes: ['000001.SZ', '000002.SZ'], rows: [
              [0, 0, 10.6, 10.8, 10.2, 10.2, 2000, 210000000, 2.4, -2.86, 6.8, null, 198000000000, 197000000000],
              [0, 1, null, null, null, null, null, null, null, null, null, null, null, null]] },
            index_dates: ['2026-12-10'],
            index: { codes: ['000001.SH'], names: ['上证指数'],
                     rows: [[0, 0, 3400, 3450, 3390, 3440, 100000000, 400000000000, 1.2]] },
            lhb: [{ date: '2026-12-10', code: '000001.SZ', name: '平安银行', reason: '日涨幅偏离值达7%',
                    buy: 120000000, sell: 70000000, net: 50000000, pct: 9.9, turnover: 3.1,
                    buy_seats: [{ name: '某营业部', amt: 12000000 }], sell_seats: [] }],
            meta: { quote_date: '2026-12-10', snapshot: true, quotes: 2, quote_dates: 1, lhb: 1 },
          });
          const q = marketQuote('000001.SZ');
          const missing = marketQuote('000002.SZ');
          const out = {
            close: q && q.close, pct: q && q.pct,
            missingAllNull: missing && missing.close === null && missing.pct === null,
            pctNull: pctText(null), pctZero: pctText(0), money: moneyText(400000000000),
            idxCount: DB.market.indexList.length, lhb: lhbOfCode('000001.SZ').length,
            tmvYi: yiText(q && q.tmv), fmvYi: yiText(q && q.fmv), mvNull: yiText(null),
          };
          /* v8.1：独立行情页已删，指数概览并入股票页顶部（第一组），点开走弹层 */
          go('stocks');
          await new Promise(r => setTimeout(r, 260));
          const t = document.body.innerText;
          out.idxOnStocks = /指数 · 2026-12-10/.test(t) && /上证指数/.test(t);
          out.idxCells = document.querySelectorAll('#listPane .idx-cell').length;
          out.idxFirst = (() => { const g = document.querySelector('#listPane .idx-group'); return !!g && g === document.querySelector('#listPane .content').firstElementChild; })();
          out.tabs = [...document.querySelectorAll('#tabbar .tab-item')].map(b => b.textContent.trim());
          push({ type: 'stock', code: '000001.SZ' });
          await new Promise(r => setTimeout(r, 260));
          const t2 = (document.querySelector('#detailPane') || {}).innerText || '';
          out.hasClose = /收盘/.test(t2);
          out.hasTurn = /换手率/.test(t2);
          out.hasPrice = /10\.2/.test(t2) && /-2\.86%/.test(t2);
          out.hasMv = /总市值 \/ 流通市值/.test(t2) && /1980\.00 亿/.test(t2);
          out.hasDyPe = /股息率 \/ PB/.test(t2);

          out.stockQuote = out.hasClose && out.hasTurn && out.hasPrice;
          out.stockLhb = /龙虎榜/.test(t2);
          out.dashForNull = t2.includes('—') || t2.includes('未获取');
          State.stack.length = 0;
          document.querySelectorAll('#sheetHost .sheet-mask').forEach(m => m.remove());
          go('stocks');
          return out;
        })()""")
        ok('T13 市值字段：总市值/流通市值按亿显示、缺失显示「—」',
           t12['hasMv'] and t12['hasDyPe'] and t12['tmvYi'] == '1980.00 亿'
           and t12['fmvYi'] == '1970.00 亿' and t12['mvNull'] == '—', t12)
        ok('T12 行情块 / 指数（股票页顶部）/ 龙虎榜渲染，缺值显示「—」不显示 0',
           t12['close'] == 10.2 and abs(t12['pct'] + 2.86) < 1e-9 and t12['missingAllNull']
           and t12['pctNull'] == '—' and t12['pctZero'] == '0.00%' and '亿' in t12['money']
           and t12['idxCount'] == 1 and t12['lhb'] == 1
           and t12['idxOnStocks'] and t12['idxCells'] == 1 and t12['idxFirst']
           and '行情' not in t12['tabs']
           and t12['stockQuote'] and t12['stockLhb'] and t12['dashForNull'], t12)

        ok('无页面脚本错误', not page_errors, page_errors[:3])
        crit = [e for e in console_errors if 'Failed to load resource' not in e]
        ok('无控制台错误（忽略资源缺失）', not crit, crit[:3])

        browser.close()

    httpd.shutdown()
    passed = sum(1 for r in results if r['ok'])
    REPORT.write_text(json.dumps({'ok': passed == len(results), 'passed': passed,
                                  'total': len(results), 'items': results},
                                 ensure_ascii=False, indent=2), 'utf-8')
    print('\n%d / %d 通过；报告 %s' % (passed, len(results), REPORT))
    return 0 if passed == len(results) else 1


if __name__ == '__main__':
    raise SystemExit(main())
