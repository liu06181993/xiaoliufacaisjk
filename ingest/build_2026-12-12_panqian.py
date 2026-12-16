#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12/12 盘前研报汇总入库（昇腾/量子/机器人/化工/消费等主题）。

口径完全沿用 ingest/build_2026-12-11_three.py：
  * 原文照录，notes.content 与源文件逐字一致；指纹 sha256(content)[:20] 判重；
  * type=盘前纪要，evidence_level=rumor，confidence=0.5，review_status=pending；
  * sources.kind=用户上传、publisher=未标注、credibility=C、locator=文件名；
  * 摘录复用 tools/extract_excerpts.py 的 build_dicts/compile_patterns/detect/MIN_LEN/SKIP_PAT，
    每段 char_start/char_end 自校验 content[start:end] == text；
  * 实体只做库内字典字面匹配，不扩同义词、不做语义推断；库内没有的证券如实未命中。
  * 不参与评分，不写入 rec_* / stock_concepts。

用法：
  python3 ingest/build_2026-12-12_panqian.py --dry-run
  python3 ingest/build_2026-12-12_panqian.py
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

DATE = "2026-12-12"

DOCS = [
    {
        "raw": "ingest/raw/2026-12-12_盘前研报汇总.md",
        "title": "2026-12-12 盘前热点与研报观点汇总（昇腾/量子/机器人/化工/消费）",
        "type": "盘前纪要",
        "importance": 4,
        "alias": {},
        "summary": (
            "【AI 摘要·未核验】12/12 盘前研报与观点汇总：①昇腾——徐直军称 2026 年发货破百万、未来 5 年有望 10 倍，"
            "瓶颈在供应，受益链条含整机/封装/代工/超节点互联；②量子——美国 BIS 对氦制冷、低温 ECAD、超稳定谐振腔、"
            "BSPD 软硬件实施全球许可管控，国产替代迫切性提升；③消费——登康口腔（十五五收入利润双翻倍、27Q1 开门红）、"
            "共创草坪（油价回落修复 27Q1 盈利、接单 +20%）、白酒（政治局会议扩内需、龙头中期分红）、乳品（五部门提质升级意见、"
            "生鲜乳 3.14 元/公斤同比 +4%）；④机器人/物理 AI——GPT-6.3 Astra 在 AA-Robotics 得分 96、OpenAI 在沪设全资供应链"
            "子公司「奥链」、Optimus 2027Q4 规模化量产，T 链/O 链核心标的梳理；⑤化工——萤石持平、三代制冷剂普涨（R32 6.45-6.6 万/吨）、"
            "反内卷+双碳看好长景气；⑥个股——方大特钢首次覆盖（目标价 4.60 元）、恒力石化（底部利润 15xPE、分红逻辑）、"
            "恒勃股份（实控人锁半年、改性 PEEK 一体化）、康弘药业（双毒素 ADC KH815 数据）、霍莱沃（卫星测试）、"
            "朗信电气（Optimus 散热风扇）；⑦主题——水价与六张网、AI 版信创、2027 建筑策略（央国企重估、国际工程、西藏矿产）。"
            "注：本文为资料入库，观点归原作者，传闻与推断不作推荐依据。"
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
                    (DATE, "12/12 资料入库：%s（%d 段摘录、股票 %d 只、概念 %d 个）"
                     % (doc["title"], len(rows), len(hit_s), len(hit_c)),
                     json.dumps(counts, ensure_ascii=False), "ok", ts))
        bid = cur.lastrowid
        cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                    "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    (ts, "note", str(nid), "create", None, "", doc["title"],
                     "用户上传 12/12 盘前研报汇总入库（纯文本，无 URL，摘录 %d 段）" % len(rows), "ai", bid))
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
