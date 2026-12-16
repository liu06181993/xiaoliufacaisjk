#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12/14 复盘 + 12/15 盘前热点 两篇入库（同一批，逐篇独立 notes 行）。

口径沿用 ingest/build_2026-12-14_panqian.py：
  * 原文照录，指纹 sha256(content)[:20] 判重；每篇可有自己的 date；
  * evidence_level=rumor / confidence=0.5 / review_status=pending；sources 为「用户上传·未标注·C」；
  * 摘录复用 tools/extract_excerpts.py，逐段自校验 content[start:end] == text；
  * 实体只做库内字典字面匹配，库内没有的证券如实未命中；不写 stock_concepts、不碰 rec_*。

用法：
  python3 ingest/build_2026-12-14_15_two.py --dry-run
  python3 ingest/build_2026-12-14_15_two.py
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

DATE = "2026-12-14"

DOCS = [
    {
        "raw": "ingest/raw/2026-12-14_复盘.md",
        "date": "2026-12-14",
        "title": "2026-12-14 复盘（缩量 1.5 万亿/机器人·电力·IDC电源·华为链）",
        "type": "复盘",
        "importance": 4,
        "alias": {},
        "summary": (
            "【AI 摘要·未核验】12/14 收盘复盘：①市场——沪深京成交额不足 1.5 万亿、较上一交易日缩量逾 2000 亿，"
            "千元股时隔 12 个交易日只剩贵州茅台；②强势板块与涨停梯队——机器人概念（华新精科 4 板）、电力、DeepSeek 概念、"
            "IDC 电源（望变电气 3 板）、汽车（长城汽车、海马汽车）、旅游酒店（西安饮食 6 板）、食品饮料（一鸣食品 3 板）、核电、"
            "工业母机、华为产业链（浙大网新 3 板、云鼎科技 2 板）、游戏；③卖方观点——华为 800VDC 推进与 AIDC 电源高切低、"
            "可孚医疗、新势力底部修复、27 年红利低估值与“六张网”、良信股份、菱电电控、物理 AI、中集车辆、家联科技、中国交建、"
            "福达股份、核聚变 BEST 总装、热泵、威高血净、北部湾港、水羊股份、奥链标的、消费三条主线、制冷剂提价、芒果超媒、"
            "AI 安全与商用密码、算电协同、慧翰股份、帝奥微、英科再生。注：观点归原作者，传闻与推断不作推荐依据。"
        ),
    },
    {
        "raw": "ingest/raw/2026-12-15_盘前热点事件.md",
        "date": "2026-12-15",
        "title": "2026-12-15 盘前热点事件与概念股梳理（消费税/火山引擎/机器人/自主可控）",
        "type": "盘前纪要",
        "importance": 4,
        "alias": {},
        "summary": (
            "【AI 摘要·未核验】12/15 盘前：①昨日热点——DeepSeek（浙大网新、九安医疗）、机器人（华新精科、劲旅环境）、供热、"
            "消费（西安饮食）、800V（中恒电气）；②我国调整部分消费税政策——实木复合地板、木制一次性筷子等品类受影响；"
            "③火山 force 大会——Seedance 合作方（风语筑、上海电影、掌阅科技、引力传媒、万兴科技）；④金融信息汇总——"
            "银之杰、赢时胜、汇金科技等；⑤行业要闻——《新时代全民国防教育大纲》发布、Meta 与微软云服务大面积宕机、"
            "苹果拟 2027 年推出最大规模新品潮、特朗普称 13 日与普京通话并愿见俄乌永久停火；⑥概念股梳理——消费税、"
            "人形机器人、自主可控、电网设备等，并含个股新增概念（AI 视频、数据中心等）。注：内容为第三方整理，未逐条核实。"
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

    total = {"notes": 0, "excerpts": 0}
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
        names = {code_to_name.get(c, c) for c in hit_s}
        print("    股票样本：%s" % "、".join(sorted(names)[:20]))
        if args.dry_run:
            continue

        ts = now()
        src_fp = sha("src|" + content)[:20]
        cur.execute(
            "INSERT INTO sources(kind,title,publisher,author,url,publish_date,raw_excerpt,locator,"
            "credibility,lang,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
            ("用户上传", doc["title"], "未标注", None, None, doc["date"], content[:400], loc,
             "C", "zh", src_fp, ts, ts))
        sid = cur.lastrowid
        cur.execute(
            "INSERT INTO notes(date,type,title,content,summary,source_id,source_name,url,importance,"
            "fingerprint,evidence_level,confidence,review_status,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (doc["date"], doc["type"], doc["title"], content, doc["summary"], sid,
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
                    (doc["date"], "12/14-15 资料入库：%s（%d 段摘录、股票 %d 只、概念 %d 个）"
                     % (doc["title"], len(rows), len(hit_s), len(hit_c)),
                     json.dumps(counts, ensure_ascii=False), "ok", ts))
        bid = cur.lastrowid
        cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                    "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (ts, "note", str(nid), "create", None, "", doc["title"],
                     "用户上传 12/14 盘前热点汇总入库（纯文本，无 URL，摘录 %d 段）" % len(rows), "ai", bid))
        total["notes"] += 1
        total["excerpts"] += len(rows)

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
