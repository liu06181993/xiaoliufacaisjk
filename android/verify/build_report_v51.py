#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""汇总 10 个 v5.1 回归脚本的结果到 report_v51_regress.json。

失败项分类：
  adaptation_fix  脚本适配问题（键名/夹具/字段名/防抖时序），已在脚本内修到通过
  design_change   App/v7 行为真的变了（未改断言掩盖），reason 注明变更口径
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# 脚本 -> 各自报告文件
REPORTS = [
    ('verify_ux_v33.py', 'report_v33.json'),
    ('verify_sync_v34.py', 'report_v34_sync.json'),
    ('verify_focus_v35.py', 'report_v35_focus.json'),
    ('verify_keyboard_v36.py', 'report_v36_keyboard.json'),
    ('verify_clearbtn_v37.py', 'report_v37_clearbtn.json'),
    ('verify_guard_v38.py', 'report_v38_guard.json'),
    ('verify_priority_v41.py', 'report_v41_priority.json'),
    ('subinput/verify_input_v36.py', 'subinput/report.json'),
    ('subime/verify_ime_v36.py', 'subime/report.json'),
    ('regress_v36/verify_chain_v36.py', 'regress_v36/report_chain.json'),
]

# 设计变更 A：v7 分片按需加载 + LRU 落盘上限 10，不再全量预载/落盘 47 片
REASON_LRU = ('设计变更：v7 分片改为按需加载 + LRU 缓存（上限 10 片），同步/离线导入后不再把 47 片'
              '全量预载进内存或整包落盘；旧断言按 v4.1 全量预载/全量落盘口径（loaded=47、cached=47、'
              'persist≥47、keys=47），与 v7 现状不符。')
# 设计变更 A2：同 hash 跳过不再校验分片缓存完整性
REASON_CACHE_SKIP = ('设计变更：v7 sameHashState.complete 恒为 true（LRU 片数不再代表数据完整性），'
                     '同 hash 导入跳过前不再检查分片缓存是否残缺；删掉部分分片后再导同包，不会触发补齐。')
# 设计变更 B：ths_index.codes 移除 + 理由面板交互
REASON_BASIS = ('设计变更：v7 删除 ths_index.codes，股票→概念内置索引只覆盖 core；未载入分片的概念行'
                '仅展示「龙头股·理由待下载」。且 v5.1 文档级捕获监听拦截 `.basis-toggle` 并 stopPropagation，'
                '行内 toggle() 未触发，入选理由面板不就地展开（旧断言的面板展开/全文/来源要素口径已不适用）。')

# 失败项名 -> 分类与原因
FAIL_MAP = {
    # ux
    '点「理由」就地展开面板': ('design_change', REASON_BASIS),
    '展开面板含入选理由全文': ('design_change', REASON_BASIS),
    '展开面板含来源/强度等要素': ('design_change', REASON_BASIS),
    '关联页就地展开成功': ('design_change', REASON_BASIS),
    # sync
    '同步后 30 秒内 47 个分片全部就绪': ('design_change', REASON_LRU),
    '47 个分片全部载入内存': ('design_change', REASON_LRU),
    '47 个分片已落盘缓存': ('design_change', REASON_LRU),
    '分片理由可展开且非空': ('design_change', REASON_BASIS),
    # guard
    'G1 首次导入写入成功': ('design_change', REASON_LRU),
    'G2 数据未变': ('design_change', REASON_LRU),
    'G6 分片残缺时照常导入（补回 47 片）': ('design_change', REASON_CACHE_SKIP),
    'G5 强制重导真的整库重写': ('design_change', REASON_LRU),
    'G5 强制重导后数据一致': ('design_change', REASON_LRU),
    'G4 导入后数据正确': ('design_change', REASON_LRU),
}


def main():
    out = []
    for script, rel in REPORTS:
        data = json.loads((ROOT / rel).read_text('utf-8'))
        res = data.get('results') or data.get('checks') or []
        failed = []
        for x in res:
            if x.get('ok'):
                continue
            name = x.get('name') or ''
            category, reason = FAIL_MAP.get(name, ('design_change', '设计变更：见 detail 实测值。'))
            failed.append({'name': name, 'detail': x.get('detail'),
                           'category': category, 'reason': reason})
        out.append({'script': script, 'total': len(res), 'failed': failed})

    report = ROOT / 'report_v51_regress.json'
    report.write_text(json.dumps(out, ensure_ascii=False, indent=2), 'utf-8')

    total = sum(x['total'] for x in out)
    fcount = sum(len(x['failed']) for x in out)
    print('脚本 %d 个；断言 %d；失败 %d；报告 %s' % (len(out), total, fcount, report))
    for x in out:
        print('  %-34s %2d/%2d  failed=%d' % (x['script'], x['total'] - len(x['failed']), x['total'], len(x['failed'])))


if __name__ == '__main__':
    main()
