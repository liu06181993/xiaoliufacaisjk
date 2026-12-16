#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12/11 三份资料入库（盘前热点 / 光电芯片调研 / NAND存储调研）。

口径沿用 ingest/build_2026-12-10_panqian.py：
  * notes.date=2026-12-11，evidence_level=rumor，confidence=0.5，review_status=pending
  * sources.kind=用户上传、publisher=未标注、credibility=C、url 留空、locator=文件名
  * 判重：notes.fingerprint = sha256(content)[:20]，已存在则跳过（幂等）
  * 摘录：复用 tools/extract_excerpts.py 的 build_dicts/compile_patterns/detect/MIN_LEN/SKIP_PAT
  * 实体：只用库内股票名 + 概念名精确匹配，另加少量「代码反查确认」别名
  * 摘录偏移逐段自校验 content[start:end] == text，不通过直接 assert

用法：
  python3 ingest/build_2026-12-11_three.py --dry-run
  python3 ingest/build_2026-12-11_three.py
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
DB_PATH = os.path.join(ROOT, "db", "stock.db")

import extract_excerpts as X   # noqa: E402

DATE = "2026-12-11"

DOCS = [
    {
        "raw": "ingest/raw/2026-12-11_盘前热点事件.md",
        "title": "2026/12/11 (早) 盘前热点事件与概念股梳理",
        "type": "盘前纪要",
        "importance": 4,
        "alias": {},
        "summary": (
            "【AI 摘要·未核验】12 月 11 日盘前：①昨日热点（西安饮食／峨眉山A／舍得酒业／银宝山新／东信和平／"
            "华东重机／华新精科）；②中央经济工作会议 12/9-10 召开，提更加积极财政政策、适度宽松货币政策，"
            "扩内需与就业优先摆突出位置，点名银发经济、体验消费、文旅康养、家政服务，提城市更新、稳住楼市、"
            "完善资本市场稳市机制、AI 治理与网络数据安全；③传 DeepSeek 拟以约 2500 亿美元估值赴沪 IPO、明年 2 月初"
            "前提交文件；④行业要闻：行云科技携华为昇腾与火山引擎、宁德时代钠电储能系统批量下线、中国船企订单排到 2030 年、"
            "Power Integrations/Semtech/Altera 新一轮涨价函、北京增设脑机接口职称评审、Meta 脑感知解码器、"
            "80 余家企业承诺抗量子路线图、美众院通过禁止中国汽车进口法案；⑤概念股梳理：经济工作会议（内需消费/六张网/"
            "科技创新/统一大市场/网络安全/就业）、DeepSeek、固态锂电池国标启动会、稀土永磁反制、芯片元器件涨价、"
            "机器人、智驾收费；⑥美股三大指数跌约 3%，存储股重挫（闪迪 -8%、海力士/希捷 -6%），金银大跌。"
        ),
    },
    {
        "raw": "ingest/raw/2026-12-11_光电芯片调研.md",
        "title": "光电芯片调研：200G PD供需与1.6T电芯片放量",
        "type": "调研",
        "importance": 4,
        "alias": {},
        "summary": (
            "【AI 摘要·未核验】光电芯片调研纪要：2027 年 200G PD 交付能力较 2026 年产能提升约两倍；"
            "覆盖锗硅 PD 导入节奏与性能边界、磷化铟衬底与产能约束、1.6T TIA/Driver 竞争格局、3.2T NPO 电芯片价值量；"
            "受访厂与 Marvell、博通、Semtech、希烽光电、环宇、GCS 的份额与验证进度。"
        ),
    },
    {
        "raw": "ingest/raw/2026-12-11_探测器产业链梳理.md",
        "title": "探测器产业链个股梳理（红外/PD/CIS/X射线）",
        "type": "观点",
        "importance": 3,
        "alias": {"奕瑞电子": "688301.SH"},
        "summary": (
            "【AI 摘要·未核验】探测器产业链四类梳理：①红外探测器——睿创微纳（688002）非制冷红外芯片龙头、"
            "技术打破海外垄断，高德红外（002414）覆盖探测器芯片到完整武器系统、军用领先；②光通信探测器芯片——"
            "三安光电（600703）可提供 PD 等探测器芯片、400G/800G 已批量出货、1.6T 送样验证，光迅科技（002281）"
            "具星载光收发模块与 APD 探测器供货能力；③CMOS 图像传感器——豪威集团（603501）全球第三大、车载 CIS 第一"
            "（市占 32.9%），格科微（688728）在低端 CIS 有较强竞争力；④X 射线/辐射探测器——奕瑞电子（688301）"
            "数字化 X 线探测器龙头。注：用户原文写「奕瑞电子」，库内证券简称为「奕瑞科技」，按 688301 反查确认同一家公司。"
        ),
    },
    {
        "raw": "ingest/raw/2026-12-11_NAND存储调研.md",
        "title": "NAND存储调研：eSSD涨价、产能倾斜与2027-28下行风险",
        "type": "调研",
        "importance": 4,
        "alias": {},
        "summary": (
            "【AI 摘要·未核验】NAND 调研纪要（Q&A 32 问）：①4Q26 整体价格环比 Q3 涨 20%-30%，消费级 eMMC 官方价持平"
            "（64GB 约 23 美元、YMTC 同规格 19 美元、市场成交 10-10.5 美元），手机 UFS 0.27-0.29 美元/GB，"
            "企业级颗粒约 0.55 美元/GB（PCIe4.0/5.0），SATA 8TB 成品 4000-4300 美元，客户价格天花板约 0.7 美元/GB；"
            "②2027 年 55%-60% 产能给 eSSD，中国区产能减少近一半，但整体 Bit Growth 仍增 20% 以上（北美 eSSD 弥补）；"
            "③定价以锁量不锁价为主，A 客户 UFS 部分锁价，64GB 以下 eMMC 已停产、EOL 客户按 4Q26 价格保供约两年；"
            "④供需偏紧至少延续至 2028 年，核心变量是 YMTC 扩产，YMTC 计划 2027Q2 下调 64GB 消费颗粒价格；"
            "⑤2026Q1 overbooking 源于大客户月需求 500K 报 1KK，Q3 起价格回落，二手料价格仅为新料约四成、B 规料低 4-5 美元；"
            "⑥2027 年 eSSD 约 50% 量已锁定但价格按季协商，中国云厂商字节需求最坚挺、阿里已下调；⑦闪迪 4Q26 涨价由 15%-20% "
            "下修至 10%-13%，是唯一仍供 64G 以下容量的原厂，2027Q1 小幅下跌、Q2 起或因 YMTC 进入下行周期。"
        ),
    },
]

SEPS = re.compile(r"[：:、，,。;；（）()【】\[\]\s]")


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def paragraphs_all(content):
    out, pos = [], 0
    for raw in re.split(r"\n\s*\n", content):
        if not raw.strip():
            pos += len(raw) + 1
            continue
        body = raw.strip()
        st = content.find(body, pos)
        if st < 0:
            st = pos
        pos = st + len(body)
        out.append((body, st, st + len(body)))
    return out


def build_rows(content, stocks, pats, code_to_name, alias):
    pats = list(pats) + [(a, "stock", [c]) for a, c in alias.items()]
    rows, seq = [], 0
    head_codes, head_cids = set(), set()
    heads, shorts = [], []
    for text, start, end in paragraphs_all(content):
        codes, cids = X.detect(text, pats, stocks, code_to_name)
        if len(text) < X.MIN_LEN:
            if not codes and not cids:
                head_codes, head_cids = set(), set()
                continue
            rest = text
            for pat, kind, payload in pats:
                if pat in text:
                    rest = rest.replace(pat, "")
            if not SEPS.sub("", rest):
                head_codes |= set(codes)
                head_cids |= set(cids)
                heads.append(text)
                continue
            if len(text) >= 8 and re.search(r"[、，,：:（(]", text):
                codes, cids = set(codes), set(cids)
                if head_codes or head_cids:
                    codes |= head_codes
                    cids |= head_cids
                    head_codes, head_cids = set(), set()
                seq += 1
                rows.append((seq, text, start, end, sorted(codes), sorted(cids)))
                shorts.append(text)
                continue
            head_codes, head_cids = set(), set()
            continue
        if X.SKIP_PAT.match(text):
            continue
        codes, cids = set(codes), set(cids)
        if head_codes or head_cids:
            codes |= head_codes
            cids |= head_cids
            head_codes, head_cids = set(), set()
        if not codes and not cids:
            continue
        seq += 1
        rows.append((seq, text, start, end, sorted(codes), sorted(cids)))
    return rows, heads, shorts


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    cur = con.cursor()
    stocks, us, concepts = X.build_dicts(con)
    pats = X.compile_patterns(stocks, us, concepts)
    code_to_name = {}
    for n, cs in stocks.items():
        for c in cs:
            code_to_name.setdefault(c, n)

    total = {"notes": 0, "excerpts": 0, "stocks": 0, "concepts": 0}
    for doc in DOCS:
        raw = os.path.join(ROOT, doc["raw"])
        content = open(raw, encoding="utf-8").read()
        fp = sha(content)[:20]
        loc = os.path.basename(raw)
        print("\n=== %s\n    原文 %d 字符，fingerprint=%s" % (doc["title"], len(content), fp))
        dup = cur.execute("SELECT id FROM notes WHERE fingerprint=?", (fp,)).fetchone()
        if dup:
            print("    已存在同指纹资料 nid=%s，跳过（幂等）" % dup[0])
            continue

        rows, heads, shorts = build_rows(content, stocks, pats, code_to_name, doc["alias"])
        bad = [r for r in rows if content[r[2]:r[3]] != r[1]]
        assert not bad, "偏移不一致 %d 段：%r" % (len(bad), bad[0][1][:60])
        hit_s = {c for r in rows for c in r[4]}
        hit_c = {c for r in rows for c in r[5]}
        print("    摘录 %d 段；股票 %d 只、概念 %d 个；标题行 %d、短枚举行 %d；切片自校验通过"
              % (len(rows), len(hit_s), len(hit_c), len(heads), len(shorts)))
        if args.dry_run:
            continue

        ts = now()
        src_fp = sha("src|" + content)[:20]
        cur.execute(
            "INSERT INTO sources(kind,title,publisher,author,url,publish_date,raw_excerpt,locator,"
            "credibility,lang,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("用户上传", doc["title"], "未标注", None, None, DATE, content[:400], loc,
             "C", "zh", src_fp, ts, ts))
        sid = cur.lastrowid
        cur.execute(
            "INSERT INTO notes(date,type,title,content,summary,source_id,source_name,url,importance,"
            "fingerprint,evidence_level,confidence,review_status,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (DATE, doc["type"], doc["title"], content, doc["summary"], sid,
             "用户上传（未标注）", None, doc["importance"], fp, "rumor", 0.5, "pending", ts, ts))
        nid = cur.lastrowid
        print("    写入 notes nid=%s / sources sid=%s" % (nid, sid))

        for seq, text, start, end, codes, cids in rows:
            xfp = hashlib.sha1(("%s|%s" % (nid, text)).encode("utf-8")).hexdigest()
            cur.execute(
                "INSERT OR IGNORE INTO excerpts(nid,seq,text,char_start,char_end,kind,fingerprint,"
                "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                (nid, seq, text, start, end, "资料摘录", xfp, ts, ts))
            xid = cur.lastrowid
            if not xid:
                xid = cur.execute("SELECT id FROM excerpts WHERE fingerprint=?", (xfp,)).fetchone()[0]
            for c in codes:
                cur.execute("INSERT OR IGNORE INTO excerpt_stocks(xid,code) VALUES(?,?)", (xid, c))
            for c in cids:
                cur.execute("INSERT OR IGNORE INTO excerpt_concepts(xid,cid) VALUES(?,?)", (xid, c))

        cur.execute("INSERT OR IGNORE INTO note_stocks(nid,code) "
                    "SELECT DISTINCT e.nid, xs.code FROM excerpts e JOIN excerpt_stocks xs ON xs.xid=e.id "
                    "WHERE e.nid=?", (nid,))
        cur.execute("INSERT OR IGNORE INTO note_concepts(nid,cid) "
                    "SELECT DISTINCT e.nid, xc.cid FROM excerpts e JOIN excerpt_concepts xc ON xc.xid=e.id "
                    "WHERE e.nid=?", (nid,))

        counts = {"notes": 1, "sources": 1, "excerpts": len(rows),
                  "excerpt_stocks": sum(len(r[4]) for r in rows),
                  "excerpt_concepts": sum(len(r[5]) for r in rows),
                  "stocks": len(hit_s), "concepts": len(hit_c)}
        cur.execute("INSERT INTO batches(date,summary,counts,status,created_at) VALUES(?,?,?,?,?)",
                    (DATE, "12/11 资料入库：%s（%d 段摘录、股票 %d 只、概念 %d 个）"
                     % (doc["title"], len(rows), len(hit_s), len(hit_c)),
                     json.dumps(counts, ensure_ascii=False), "ok", ts))
        bid = cur.lastrowid
        cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                    "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (ts, "note", str(nid), "create", None, "", doc["title"],
                     "用户上传 12/11 资料入库（纯文本，无 URL，摘录 %d 段）" % len(rows), "ai", bid))
        total["notes"] += 1
        total["excerpts"] += len(rows)
        total["stocks"] = len(hit_s)
        total["concepts"] = len(hit_c)

    if not args.dry_run:
        con.commit()
        print("\n合计：notes +%d，excerpts +%d" % (total["notes"], total["excerpts"]))
        print("库内：notes=%d excerpts=%d note_stocks=%d note_concepts=%d" % (
            cur.execute("SELECT COUNT(*) FROM notes").fetchone()[0],
            cur.execute("SELECT COUNT(*) FROM excerpts").fetchone()[0],
            cur.execute("SELECT COUNT(*) FROM note_stocks").fetchone()[0],
            cur.execute("SELECT COUNT(*) FROM note_concepts").fetchone()[0]))
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
