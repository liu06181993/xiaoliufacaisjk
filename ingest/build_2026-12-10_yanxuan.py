#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12/10 两张图入库 + 时效模型（v6.1）。

图一 12/10 A股避雷针（1173×1055）→ notes id=22，type=避雷针，expire_at=发布+7 天，19 条 alerts
图二 研选·研报数据（917×2234）→ notes id=23，type=研报，永久资料

口径：
  * 原文来自图片，正文按「一条内容 = 一段」重建（表格两列用「：」连接，文字与数字未改）
  * 图二的两处「一手拼课QQ群 1019669897」广告水印与「一手更新Q群：」字样按用户要求剔除，正文不留
  * 摘录：避雷针每条 1 段（含全部数字），研报按段落；页眉/标题行不成摘录
  * 实体：库内现名精确匹配 + 两条代码反查别名（万达电影→儒意电影、信安世纪→ST信安）
  * 时效：ALERT_TTL_DAYS = 7；expire_at 与 event_date 是两个字段，不混用

用法：
  python3 ingest/build_2026-12-10_yanxuan.py --dry-run
  python3 ingest/build_2026-12-10_yanxuan.py
"""
import argparse
import hashlib
import json
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
DB_PATH = os.path.join(ROOT, "db", "stock.db")

import extract_excerpts as X   # noqa: E402

ALERT_TTL_DAYS = 7
DATE = "2026-12-10"
EXPIRE_AT = "2026-12-17T00:00:00+08:00"      # 发布日 2026-12-10 + 7 天

ALIAS = {"万达电影": "002739.SZ", "信安世纪": "688201.SH"}

T1 = "2026/12/10 A股避雷针（解禁/风险监控/严重异动）"
T2 = "2026/12/10 研选·研报数据（昇腾950DT落地/A股中国铀业）"

# ---------------------------------------------------------------- 图一
# (block_text, kind|'', code, name, level, label)
B1_HEAD = "12月10日A股避雷针"

B1_JIEJIN = [
    ("百奥赛图：12月10日解禁，解禁规模占公司总股本45.28%，预估金额145.7亿元",
     "688796.SH", "百奥赛图", "45.28% / 145.7亿"),
    ("沈阳机床：12月10日解禁，解禁规模占公司总股本14.37%，预估金额21.8亿元",
     "000410.SZ", "沈阳机床", "14.37% / 21.8亿"),
    ("丰茂股份：12月14日解禁，解禁规模占公司总股本65.55%，预估金额20.9亿元",
     "301459.SZ", "丰茂股份", "65.55% / 20.9亿"),
    ("永达股份：12月14日解禁，解禁规模占公司总股本52.50%，预估金额14.0亿元",
     "001239.SZ", "永达股份", "52.50% / 14.0亿"),
    ("宁科生物：12月14日解禁，解禁规模占公司总股本32.54%，预估金额13.5亿元",
     "600165.SH", "宁科生物", "32.54% / 13.5亿"),
]
B1_EVENT_DATE = {"688796.SH": "2026-12-10", "000410.SZ": "2026-12-10",
                 "301459.SZ": "2026-12-14", "001239.SZ": "2026-12-14",
                 "600165.SH": "2026-12-14"}
B1_JIEJIN_LEVEL = {"688796.SH": "中", "000410.SZ": "低", "301459.SZ": "高",
                   "001239.SZ": "高", "600165.SH": "中"}

B1_RISK = [
    (None, "量子科技", "中",
     "谷歌的一篇论文指出，若要在约21秒内破解比特币密钥，需要13台相互连接的量子计算机，而目前这类计算机尚不存在。"
     "谷歌量子人工智能（Google QuantumAI）团队的一篇理论论文估算，通过量子网络连接13台容错量子计算机，"
     "可以在约21秒内还原出secp256k1私钥，从而将拦截待确认交易的成功率从61%提升至96%。"
     "然而，目前并不存在这样的设备；专家预计此类技术最早也要到2030年之后才可能实现，且量子网络技术本身也尚未解决。"
     "因此，比特币目前并不面临迫在眉睫的风险。"),
    (None, "AI基建", "中",
     "据报道，美国共和党参议员乔什·霍利拟提出一项法案，要求在全美范围内暂停AI数据中心建设一年。"
     "根据该法案，新建或升级现有AI数据中心必须满足五项条件：承担公用事业成本、向土地所有者提供补偿、"
     "举行公开论坛听取当地社区意见、公开披露所有财政激励措施，以及禁止签署保密协议。"),
    ("600537.SH", "*ST亿晶", "高", "股票收盘价首次低于1元，面临终止上市风险"),
    ("600180.SH", "*ST瑞茂", "高", "公司存在多笔债务逾期及诉讼"),
    ("002268.SZ", "电科网安", "中",
     "抗量子密码相关技术投入、业务市场拓展进度、后续订单规模及盈利贡献均存在不确定性"),
    ("000555.SZ", "神州信息", "中",
     "没有\"抗量子密码\"\"后量子密码（PQC）\"等领域的在手订单、技术储备、人才储备、战略合作或技术研发"),
    ("301252.SZ", "同星科技", "低", "数据中心液冷、机器人相关业务尚处于初期阶段，前三季度营收占比为2.14%"),
    ("300695.SZ", "兆丰股份", "低", "股票交易异常波动，机器人业务营收占比不足1%"),
]

B1_MOVE = [
    ("002268.SZ", "电科网安", "93.35%", "3.33%"),
    ("603232.SH", "格尔软件", "89.89%", "5.24%"),
    ("300984.SZ", "金沃股份", "83.54%", "8.60%"),
    ("301316.SZ", "慧博云通", "74.87%", "13.75%"),
    ("688262.SH", "国芯科技", "70.71%", "15.54%"),
    ("920092.BJ", "汉鑫科技", "103.84%", "21.76%"),
]

# ---------------------------------------------------------------- 图二
B2 = [
    ("【研选·研报数据】全国首批昇腾950DT落地大湾区，国产高端算力商业化进程加速；"
     "国内天然铀行业龙头，公司关联交易额度大幅提升，收入可见度与业绩弹性有望同步提升", False),
    ("【研选·大事——读懂大市】", False),
    ("1、外交部：坚决反对美国国会借《国防授权法案》夹带涉华消极内容。", True),
    ("2、国家统计局：11月份居民消费价格同比上涨0.6%；11月份工业生产者出厂价格同比上涨5.3%，环比下降0.3%。", True),
    ("3、中证500ETF嘉实（159922）成交额环比上一日增近20倍，创历史天量。", True),
    ("4、美联储宣布将联邦基金利率目标区间上调25个基点至4.00%-4.25%。", True),
    ("5、美联储预测中值显示，2027年将加息50个基点。", True),
    ("【研选·行业】", False),
    ("AI｜全国首批昇腾950DT落地大湾区，国产高端算力商业化进程加速", False),
    ("昇腾950DT实现首批交付，国产高端算力进入实际部署阶段。日前，五联智算中心完成华为昇腾Ascend Atlas 650E双机版服务器上架并成功通电运行，"
     "成为全国首批完成昇腾950DT交付与上线的智算中心之一。", True),
    ("Atlas 650E双机版通过高速UB互联提升多卡协同能力，有望进一步改善国产算力在大模型训练及推理场景中的使用体验，降低客户采用国产算力的适配门槛。", True),
    ("东北计算机团队认为，此次昇腾950DT在大湾区智算中心完成实际部署，意味着国产高端AI芯片正在从产品研发、生态适配逐步迈向真实机房环境下的规模化应用。", True),
    ("智算中心将昇腾算力纳入既有昇腾算力体系，为金融、政务、互联网等行业客户提供更多自主可控的算力选择，有望推动国产算力采购及基础设施建设持续推进。"
     "随着昇腾生态逐步完善，国产AI芯片、服务器整机、高速互联、光模块、PCB及配套基础设施等环节有望持续受益，"
     "具备华为产业链配套能力及技术迭代优势的供应商值得关注，如华丰科技、意华股份、航天电器等。", True),
    ("风险提示：昇腾950DT规模化交付不及预期；国产算力生态适配进展不及预期；下游AI算力需求不及预期。", True),
    ("【研选·公司】", False),
    ("中国铀业｜国内天然铀行业龙头，公司关联交易额度大幅提升，收入可见度与业绩弹性有望同步提升", False),
    ("③公司概况：中国铀业是国内天然铀行业龙头和少数具有天然铀专营资质的企业之一，"
     "为中核集团和华能集团核电天然铀产品独家供应商，承担国家天然铀供应保障使命；", True),
    ("②看好理由：国泰海通证券李鹏飞认为，公司2027年关联交易销售上限大幅提升，"
     "天然铀需求台阶式增长与长协价格上行强化量价齐升逻辑，收入可见度与业绩弹性有望同步提升；", True),
    ("关联交易销售上限大幅提升，2027年收入可见度增强：公司及下属子公司2027年度与实际控制人中核集团及其控股子公司发生的销售商品、"
     "提供劳务关联交易预计不超过321.34亿元，较2026年的195.24亿元增长64.6%，"
     "截至2026年10月实际实现关联交易销售172.11亿元，占2026年全年预计的88.2%，为2027年收入延续高增提供支撑；", True),
    ("截至2025年底中国在运核电机组59台、装机容量6248万千瓦，核准在建53台、装机超过6293万千瓦，随着核电并网，"
     "天然铀需求有望逐年增加，2024年、2025年和2026年1至10月中国天然铀及化合物进口量分别为1.78万吨、2.62万吨和1.87万吨，"
     "进口连续高位运行，需求台阶式增长为公司销量增长提供支撑；", True),
    ("天然铀长协价格续创新高，长协重定价有望释放业绩弹性：据Cameco，2026年11月天然铀长协价格为98.50美元/磅，"
     "较2025年末的86.50美元/磅上涨13.9%，市场对远期供需缺口的定价持续强化；", True),
    ("公司2026年上半年自产铀毛利率约38%，历史长协价格偏低，随着未来销售均价向长协价靠拢，量价齐升有望陆续体现，"
     "公司资源与专营资质稀缺。截至2025年末拥有境内探矿权6宗、采矿权19宗，并为中核集团和华能集团核电天然铀产品独家供应商，"
     "有望充分受益于行业景气上行；", True),
    ("③投资建议：李鹏飞预计公司2026-28年归母净利润分别为23.01/33.20/48.74亿元，同比分别增长39.9%/44.3%/46.8%；", True),
    ("④风险提示：铀价大幅波动风险；长协价格传导不及预期；核电项目核准及建设进度低于预期；资源与生产安全风险。", True),
    ("相关公司：章平股份 -1.54%、华丰科技 -3.03%、航天电器 -3.08%、中国铀业 0.00%", False),
]

SUMMARY1 = (
    "【AI 摘要·未核验】12 月 10 日 A 股避雷针（用户上传图片，按条目入库，发布 7 天后自动移除）："
    "①大比例解禁 5 家——百奥赛图(688796) 12/10 解禁 45.28%、145.7 亿；沈阳机床(000410) 12/10 14.37%、21.8 亿；"
    "丰茂股份(301459) 12/14 65.55%、20.9 亿；永达股份(001239) 12/14 52.50%、14.0 亿；宁科生物(600165) 12/14 32.54%、13.5 亿；"
    "②风险监控 8 条——量子科技（谷歌论文：13 台容错量子机联网约 21 秒还原 secp256k1 私钥、拦截成功率 61%→96%，"
    "但设备不存在、专家判断 2030 年后才可能，比特币暂无迫在眉睫风险）；AI 基建（霍利拟提案暂停全美 AI 数据中心建设一年，"
    "新建/升级须满足五项条件）；*ST亿晶(600537) 收盘价首破 1 元面临面值退市；*ST瑞茂(600180) 多笔债务逾期及诉讼；"
    "电科网安(002268) 抗量子投入/订单/盈利贡献不确定；神州信息(000555) 无抗量子、PQC 在手订单/技术/人才/合作；"
    "同星科技(301252) 液冷+机器人初期、前三季营收占比 2.14%；兆丰股份(300695) 异动、机器人营收占比不足 1%；"
    "③严重异动 6 只（10 日偏离值/今日触发值）——汉鑫科技(920092) 103.84%/21.76%、电科网安 93.35%/3.33%、"
    "格尔软件(603232) 89.89%/5.24%、金沃股份(300984) 83.54%/8.60%、慧博云通(301316) 74.87%/13.75%、国芯科技(688262) 70.71%/15.54%。"
)

SUMMARY2 = (
    "【AI 摘要·未核验】12 月 10 日 07:53 研选·研报数据（用户上传图片，广告水印已剔除）："
    "①大事 5 条——外交部反对美国国会借 NDAA 夹带涉华消极内容；11 月 CPI 同比 +0.6%、PPI 同比 +5.3%（环比 -0.3%）；"
    "中证500ETF嘉实(159922) 成交额环比增近 20 倍创历史天量；美联储上调 25bp 至 4.00%-4.25%，预测中值显示 2027 年加息 50bp；"
    "②行业——全国首批昇腾 950DT 落地大湾区（五联智算中心 Atlas 650E 双机版上架通电），受益方向点名华丰科技(688629)、"
    "意华股份(002897)、航天电器(002025)；③公司——中国铀业(001280)：2027 年与中核集团及控股子公司关联交易上限 321.34 亿元"
    "（2026 年 195.24 亿元，+64.6%），截至 2026 年 10 月实际 172.11 亿元、占全年预计 88.2%；2025 年底在运核电 59 台/6248 万千瓦、"
    "核准在建 53 台/6293 万千瓦；天然铀及化合物进口 2024/2025/2026年1-10月 1.78/2.62/1.87 万吨；Cameco 2026 年 11 月长协 98.50 美元/磅"
    "（2025 年末 86.50，+13.9%）；2026H1 自产铀毛利率约 38%；国泰海通李鹏飞预计 2026-28 归母净利 23.01/33.20/48.74 亿元，"
    "同比 +39.9%/+44.3%/+46.8%。"
)


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def build_content1():
    parts = [B1_HEAD, "一、大比例解禁"]
    parts += [t for t, *_ in B1_JIEJIN]
    parts += ["二、风险监控"]
    parts += ["%s：%s" % (n, d) for _c, n, _l, d in B1_RISK]
    parts += ["三、严重异动提醒"]
    parts += ["%s：当前10日涨幅偏离值为%s，今日涨幅偏离值达到%s可能触发严重异动" % (n, a, b)
              for _c, n, a, b in B1_MOVE]
    return "\n\n".join(parts)


def build_content2():
    return "\n\n".join(t for t, _x in B2)


def ensure_schema(cur):
    cols = [r[1] for r in cur.execute("PRAGMA table_info(notes)").fetchall()]
    if "expire_at" not in cols:
        cur.execute("ALTER TABLE notes ADD COLUMN expire_at TEXT")
        print("已给 notes 增列 expire_at")
    cur.execute("""CREATE TABLE IF NOT EXISTS alerts (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
      kind TEXT NOT NULL, level TEXT NOT NULL DEFAULT '中',
      code TEXT, name TEXT NOT NULL, label TEXT, detail TEXT,
      event_date TEXT, expire_at TEXT, source_id INTEGER,
      fingerprint TEXT UNIQUE, created_at TEXT NOT NULL)""")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_alerts_note ON alerts(note_id)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_alerts_event ON alerts(event_date)")
    cur.execute("CREATE INDEX IF NOT EXISTS idx_alerts_expire ON alerts(expire_at)")


def insert_note(cur, ts, title, ntype, content, summary, conf, expire_at, locator):
    fp = sha(content)[:20]
    dup = cur.execute("SELECT id FROM notes WHERE fingerprint=?", (fp,)).fetchone()
    if dup:
        print("已存在同指纹资料 nid=%s（%s），跳过" % (dup[0], title))
        return None, None, fp
    src_fp = sha("src|" + content)[:20]
    cur.execute(
        "INSERT INTO sources(kind,title,publisher,author,url,publish_date,raw_excerpt,locator,"
        "credibility,lang,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("用户上传", title, "未标注", None, None, DATE, content[:400], locator, "C", "zh", src_fp, ts, ts))
    sid = cur.lastrowid
    cur.execute(
        "INSERT INTO notes(date,type,title,content,summary,source_id,source_name,url,importance,"
        "fingerprint,evidence_level,confidence,review_status,created_at,updated_at,expire_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (DATE, ntype, title, content, summary, sid, "用户上传（未标注）", None, 4,
         fp, "rumor", conf, "pending", ts, ts, expire_at))
    return cur.lastrowid, sid, fp


def add_excerpts(cur, ts, nid, content, blocks):
    """blocks: [(text, is_excerpt)]，按出现顺序在 content 里定位并写摘录（逐字，偏移严格对齐）。"""
    stocks, us, concepts = X.build_dicts(cur.connection)
    pats = X.compile_patterns(stocks, us, concepts)
    code_to_name = {}
    for n, cs in stocks.items():
        for c in cs:
            code_to_name.setdefault(c, n)
    for a, c in ALIAS.items():
        pats.append((a, "stock", [c]))

    pos, seq, n_out = 0, 0, 0
    hit_s, hit_c = set(), set()
    for text, keep in blocks:
        st = content.find(text, pos)
        assert st >= 0, "正文里找不到这一段：%r" % text[:40]
        en = st + len(text)
        pos = en
        if not keep:
            continue
        assert content[st:en] == text
        codes, cids = X.detect(text, pats, stocks, code_to_name)
        seq += 1
        n_out += 1
        xfp = hashlib.sha1(("%s|%s" % (nid, text)).encode("utf-8")).hexdigest()
        cur.execute("INSERT OR IGNORE INTO excerpts(nid,seq,text,char_start,char_end,kind,fingerprint,"
                    "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                    (nid, seq, text, st, en, "资料摘录", xfp, ts, ts))
        xid = cur.lastrowid or cur.execute("SELECT id FROM excerpts WHERE fingerprint=?", (xfp,)).fetchone()[0]
        for c in codes:
            cur.execute("INSERT OR IGNORE INTO excerpt_stocks(xid,code) VALUES(?,?)", (xid, c))
            hit_s.add(c)
        for c in cids:
            cur.execute("INSERT OR IGNORE INTO excerpt_concepts(xid,cid) VALUES(?,?)", (xid, c))
            hit_c.add(c)
    cur.execute("INSERT OR IGNORE INTO note_stocks(nid,code) "
                "SELECT DISTINCT e.nid, xs.code FROM excerpts e JOIN excerpt_stocks xs ON xs.xid=e.id WHERE e.nid=?",
                (nid,))
    cur.execute("INSERT OR IGNORE INTO note_concepts(nid,cid) "
                "SELECT DISTINCT e.nid, xc.cid FROM excerpts e JOIN excerpt_concepts xc ON xc.xid=e.id WHERE e.nid=?",
                (nid,))
    return n_out, hit_s, hit_c


def add_alerts(cur, ts, nid, sid):
    rows = []
    for text, code, name, label in B1_JIEJIN:
        rows.append(("解禁", B1_JIEJIN_LEVEL[code], code, name, label, text,
                     B1_EVENT_DATE[code]))
    for code, name, level, detail in B1_RISK:
        rows.append(("风险监控", level, code, name, "", "%s：%s" % (name, detail), DATE))
    for code, name, a, b in B1_MOVE:
        rows.append(("严重异动", "高" if float(a[:-1]) >= 90 else "中", code, name,
                     "10日 %s / 今日 %s" % (a, b),
                     "%s：当前10日涨幅偏离值为%s，今日涨幅偏离值达到%s可能触发严重异动" % (name, a, b), DATE))
    n = 0
    for kind, level, code, name, label, detail, ed in rows:
        fp = hashlib.sha1(("%s|%s|%s|%s" % (nid, kind, code or name, ed)).encode("utf-8")).hexdigest()
        cur.execute("INSERT OR IGNORE INTO alerts(note_id,kind,level,code,name,label,detail,event_date,"
                    "expire_at,source_id,fingerprint,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (nid, kind, level, code, name, label or "", detail, ed, EXPIRE_AT, sid, fp, ts))
        n += 1
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    c1, c2 = build_content1(), build_content2()
    print("图一正文 %d 字 / 图二正文 %d 字" % (len(c1), len(c2)))

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    if args.dry_run:
        ensure_schema(cur) if False else None
        print("（dry-run 不写库）避雷针预计 19 条 alerts：解禁 %d / 风险 %d / 异动 %d"
              % (len(B1_JIEJIN), len(B1_RISK), len(B1_MOVE)))
        return 0

    ts = now()
    ensure_schema(cur)

    blocks1 = [(B1_HEAD, False), ("一、大比例解禁", False)]
    blocks1 += [(t, True) for t, *_ in B1_JIEJIN]
    blocks1 += [("二、风险监控", False)]
    blocks1 += [("%s：%s" % (n, d), True) for _c, n, _l, d in B1_RISK]
    blocks1 += [("三、严重异动提醒", False)]
    blocks1 += [("%s：当前10日涨幅偏离值为%s，今日涨幅偏离值达到%s可能触发严重异动" % (n, a, b), True)
                for _c, n, a, b in B1_MOVE]

    nid1, sid1, fp1 = insert_note(cur, ts, T1, "避雷针", c1, SUMMARY1, 0.4, EXPIRE_AT,
                                  "attachment_1796908535_0（1173×1055 图片）")
    if nid1:
        n_ex, hs, hc = add_excerpts(cur, ts, nid1, c1, blocks1)
        n_al = add_alerts(cur, ts, nid1, sid1)
        print("图一：notes=%s，摘录 %d 段，alerts %d 条，股票 %d 只，概念 %d 个"
              % (nid1, n_ex, n_al, len(hs), len(hc)))

    blocks2 = [(t, keep) for t, keep in B2]
    nid2, sid2, fp2 = insert_note(cur, ts, T2, "研报", c2, SUMMARY2, 0.5, None,
                                  "attachment_1796908535_1（917×2234 图片）")
    if nid2:
        n_ex2, hs2, hc2 = add_excerpts(cur, ts, nid2, c2, blocks2)
        print("图二：notes=%s，摘录 %d 段，股票 %d 只，概念 %d 个"
              % (nid2, n_ex2, len(hs2), len(hc2)))

    counts = {"notes": int(bool(nid1)) + int(bool(nid2)), "alerts": 19,
              "alerts_jiejin": len(B1_JIEJIN), "alerts_risk": len(B1_RISK), "alerts_move": len(B1_MOVE),
              "ttl_days": ALERT_TTL_DAYS, "expire_at": EXPIRE_AT}
    cur.execute("INSERT INTO batches(date,summary,counts,status,created_at) VALUES(?,?,?,?,?)",
                (DATE, "12/10 两图入库（避雷针 19 条 alerts + 研选研报）",
                 json.dumps(counts, ensure_ascii=False), "ok", ts))
    bid = cur.lastrowid

    if nid1:
        cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                    "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (ts, "note", str(nid1), "create", None, "", T1,
                     "用户上传 12/10 避雷针图片入库：19 条 alerts，时效 7 天（expire_at=%s）" % EXPIRE_AT, "ai", bid))
    if nid2:
        cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                    "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (ts, "note", str(nid2), "create", None, "", T2,
                     "用户上传 12/10 研选研报图片入库（广告水印已剔除）", "ai", bid))
    # 与旧资料的关系：美联储口径细化，不算冲突
    cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ts, "note", "19", "update", "fomc_detail",
                 "加息 25bp 落地，2027 点阵图中位数加息 2 次",
                 "研选研报补：目标区间 4.00%-4.25%，预测中值 2027 年加息 50bp",
                 "同向细化，非互斥，不建 conflicts", "ai", bid))
    con.commit()
    print("alerts 合计 %d 条；notes %d 篇；excerpts %d 段"
          % (cur.execute("SELECT COUNT(*) FROM alerts").fetchone()[0],
             cur.execute("SELECT COUNT(*) FROM notes").fetchone()[0],
             cur.execute("SELECT COUNT(*) FROM excerpts").fetchone()[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
