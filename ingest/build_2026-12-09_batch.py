#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 2026-12-09 hi189 四篇新资料的入库批次 JSON（只生成文件，不写库）。

用法：
    python3 ingest/build_2026-12-09_batch.py
    python3 tools/stockdb.py ingest ingest/2026-12-09_hi189四篇资料.json
"""
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / 'ingest' / 'raw'
OUT = ROOT / 'ingest' / '2026-12-09_hi189四篇资料.json'

REL = re.compile(r'^\d+\s*(秒|分钟|分|小时|天|周|个月)前$')

# 四篇的元信息（date/type/title 来自页面 JSON-LD 与 h1，url 不带 ?amp=1）
DOCS = [
    dict(f='hi7329', date='2026-12-09', type='调研', kind='调研', importance=4,
         summary='【AI 摘要·未核验】12 月 9 日南亚 CCL 调研纪要：950 系列国产 CCL 供应商由两家扩为三家（华正新材 M7 在打样窗口期入库），'
                 '910 系列国产份额公司 40%–45%、生益 30%–35%，台光与松下各留约 10%；M10 材料已过英伟达项目测试，'
                 'Q 布供给瓶颈推动 Rubin 导入 PTFE 混压，原材料涨价推动 CCL 转向月度议价。'),
    dict(f='hi7331', date='2026-12-09', type='研报', kind='研报', importance=4,
         summary='【AI 摘要·未核验】12 月 9 日英伟达监管与美对华芯片管制进展：ChipSecurity（强制定位模块）、AI Overwatch（对华 AI 芯片审批权收归国会）、'
                 'MATCH（限制荷兰 DUV 出口、维修条款由全面禁止降级为许可审批）三项法案纳入 2026 NDAA，预计 12 月 15–18 日投票；'
                 '黄仁勋听证证词为前两项提供立法依据，司法部长称截至目前无英伟达犯罪证据。'),
    dict(f='hi7333', date='2026-12-09', type='研报', kind='研报', importance=3,
         summary='【AI 摘要·未核验】12 月 9 日早间机构研究汇总：盘前热点（量子、消费、铟、脑机接口、电子烟）、工信部新一代通信网建设推进会、'
                 '12 月 9 日概念股梳理（通信网建设、变压器出口、机器人、自主可控、减肥药）、军工/乳业/端侧 AI/可控核聚变/人形机器人/华为链/先进封装，'
                 '以及诚迈科技、三祥新材、卓胜微、杰瑞股份、绿通科技、紫金龙净、慧博云通等个股点评。'),
    dict(f='hi7335', date='2026-12-09', type='研报', kind='研报', importance=3,
         summary='【AI 摘要·未核验】12 月 9 日晚间复盘：11 月 CPI 同比 +0.6%、PPI 同比 +5.3%（环比 -0.3%）、大盘表现与强势板块个股，'
                 '个股拆解（领益智造、泛亚微透）、Anthropic 机器人布局、GEN1.6 预训练效率、李飞飞 Atlas 世界模型拟开源、'
                 '真空工件台与真空电机国产替代、MATCH 法案封锁设备及零部件。'),
]


def clean_body(txt_path, title):
    raw = txt_path.read_text('utf-8')
    body = raw.split('=' * 60, 1)[1] if '=' * 60 in raw else raw
    lines = body.split('\n')
    # 去掉正文开头的相对时间 / 重复标题（最多 3 行）
    i, dropped = 0, 0
    while i < len(lines) and dropped < 3:
        s = lines[i].strip()
        if not s:
            i += 1
            continue
        if s == title or REL.match(s) or s == 'hi189':
            i += 1
            dropped += 1
            continue
        break
    lines = lines[i:]
    # 去掉页面尾部的分类标签
    while lines and (not lines[-1].strip() or re.match(r'^类别[:：]', lines[-1].strip())):
        lines.pop()
    text = '\n'.join(lines)
    text = re.sub(r'\n{3,}', '\n\n', text).strip()
    return text


def main():
    notes = []
    for d in DOCS:
        txt = RAW / (d['f'] + '.txt')
        meta = json.loads((RAW / (d['f'] + '.meta.json')).read_text('utf-8'))
        title = meta['title']
        content = clean_body(txt, title)
        url = 'https://hi189.com/%s.html' % d['f'][2:]
        assert meta['url'] == url, (meta['url'], url)
        assert d['date'] in meta['datePublished'], (d['date'], meta['datePublished'])
        sources = 'Hi189（调研）' if d['type'] == '调研' else 'Hi189（研报）'
        notes.append({
            'date': d['date'],
            'type': d['type'],
            'title': title,
            'content': content,
            'summary': d['summary'],
            'source_name': sources,
            'url': url,
            'importance': d['importance'],
            'evidence_level': 'rumor',
            'confidence': 0.5,
            'source': {
                'kind': d['kind'],
                'title': title,
                'publisher': 'Hi189',
                'author': meta.get('author') or 'hi189',
                'url': url,
                'publish_date': d['date'],
                'credibility': 'C',
                'lang': 'zh',
            },
        })
        print('%s  %s  %s  %d 字' % (url, d['date'], title, len(content)))

    data = {
        'batch': {
            'date': '2026-12-09',
            'summary': 'hi189 2026-12-09 四篇新资料：南亚CCL调研、英伟达监管与对华芯片管制、12/9 早间与晚间机构汇总',
        },
        'notes': notes,
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=1), 'utf-8')
    print('写入 %s（%d 篇）' % (OUT, len(notes)))


if __name__ == '__main__':
    main()
