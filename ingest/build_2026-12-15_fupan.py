#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12/15 复盘入库（单篇）。

口径沿用 ingest/build_2026-12-14_15_two.py：
  * 原文照录，指纹 sha256(content)[:20] 判重；
  * evidence_level=rumor / confidence=0.5 / review_status=pending；sources 为「用户上传·未标注·C」；
  * 摘录复用 tools/extract_excerpts.py，逐段自校验 content[start:end] == text；
  * 实体只做库内字典字面匹配，库内没有的证券如实未命中；不写 stock_concepts、不碰 rec_*。

用法：
  python3 ingest/build_2026-12-15_fupan.py --dry-run
  python3 ingest/build_2026-12-15_fupan.py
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

DOC = {
    "raw": "ingest/raw/2026-12-15_复盘.md",
    "date": "2026-12-15",
    "title": "2026-12-15 复盘（缩量 1.35 万亿/人形机器人·半导体·固态电池·JEPA·SpaceX）",
    "type": "复盘",
    "importance": 4,
    "alias": {},
    "summary": (
        "【AI 摘要·未核验】12/15 收盘复盘：①宏观——11 月规上工业增加值同比 +4.6%，1—11 月社零同比 +1.0%、"
        "房地产开发投资同比 -22.1%，11 月一线新房环比转为上涨 0.1%、二手房环比转跌 0.2%；②大盘——沪指 -0.14%、"
        "深成指 +0.21%、创业板指 +0.28%、科创50 +0.80%，两市成交 1.35 万亿元、缩量 1380 亿元；③强势板块与涨停梯队——"
        "人形机器人（华新精科 5 板）、芯片/半导体、固态电池、汽车整车、燃气、电力（大连热电 3 板）、煤炭、零售；"
        "④卖方与产业观点——JEPA、SpaceX 星舰与算力星座、悍高集团、OpenAI 具身智能与广告概念、长盈精密、江苏北人、"
        "人形机器人板块跟踪、温等静压/固态电池设备、检测服务、海光信息深算四号、锋龙股份、德昌股份、川投能源、新疆火炬、"
        "裕同科技、铁流股份、田中精机、山东路桥、宁波东力、模塑科技、天创股份、五洲新春、拓普集团、震裕科技、沪光股份、"
        "春风动力、物理 AI、中药、爱柯迪、高测股份、诺斯贝尔、金帝股份、兆丰股份、恒帅股份、长盈通、荣旗科技、振华重工、"
        "风电、量子科技、海运费与炼厂盈利等。注：观点归原作者，传闻与推断不作推荐依据。"
    ),
}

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

    raw = os.path.join(ROOT, DOC["raw"])
    content = open(raw, encoding="utf-8").read()
    fp = sha(content)[:20]
    loc = os.path.basename(raw)
    print("原文 %d 字符，fingerprint=%s" % (len(content), fp))
    dup = cur.execute("SELECT id FROM notes WHERE fingerprint=?", (fp,)).fetchone()
    if dup:
        print("已存在同指纹资料 nid=%s，跳过（幂等）" % dup[0])
        return

    rows, heads, shorts = build_rows(content, stocks, pats, code_to_name, DOC["alias"])
    bad = [r for r in rows if content[r[2]:r[3]] != r[1]]
    assert not bad, "偏移不一致 %d 段：%r" % (len(bad), bad[0][1][:60])
    hit_s = {c for r in rows for c in r[4]}
    hit_c = {c for r in rows for c in r[5]}
    print("摘录 %d 段；股票 %d 只、概念 %d 个；标题行 %d、短枚举行 %d；切片自校验通过"
          % (len(rows), len(hit_s), len(hit_c), len(heads), len(shorts)))
    names = {code_to_name.get(c, c) for c in hit_s}
    print("股票样本：%s" % "、".join(sorted(names)[:30]))
    if args.dry_run:
        return

    ts = now()
    src_fp = sha("src|" + content)[:20]
    cur.execute(
        "INSERT INTO sources(kind,title,publisher,author,url,publish_date,raw_excerpt,locator,"
        "credibility,lang,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("用户上传", DOC["title"], "未标注", None, None, DOC["date"], content[:400], loc,
         "C", "zh", src_fp, ts, ts))
    sid = cur.lastrowid
    cur.execute(
        "INSERT INTO notes(date,type,title,content,summary,source_id,source_name,url,importance,"
        "fingerprint,evidence_level,confidence,review_status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (DOC["date"], DOC["type"], DOC["title"], content, DOC["summary"], sid,
         "用户上传（未标注）", None, DOC["importance"], fp, "rumor", 0.5, "pending", ts, ts))
    nid = cur.lastrowid
    print("写入 notes nid=%s / sources sid=%s" % (nid, sid))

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
                (DOC["date"], "12/15 资料入库：%s（%d 段摘录、股票 %d 只、概念 %d 个）"
                 % (DOC["title"], len(rows), len(hit_s), len(hit_c)),
                 json.dumps(counts, ensure_ascii=False), "ok", ts))
    bid = cur.lastrowid
    cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ts, "note", str(nid), "create", None, "", DOC["title"],
                 "用户上传 12/15 复盘入库（纯文本，无 URL，摘录 %d 段）" % len(rows), "ai", bid))
    con.commit()
    print("合计：notes +1，excerpts +%d" % len(rows))
    print("库内：notes=%d excerpts=%d note_stocks=%d note_concepts=%d" % (
        cur.execute("SELECT COUNT(*) FROM notes").fetchone()[0],
        cur.execute("SELECT COUNT(*) FROM excerpts").fetchone()[0],
        cur.execute("SELECT COUNT(*) FROM note_stocks").fetchone()[0],
        cur.execute("SELECT COUNT(*) FROM note_concepts").fetchone()[0]))


if __name__ == "__main__":
    main()