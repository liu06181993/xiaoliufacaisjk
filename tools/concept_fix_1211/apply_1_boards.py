#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段 1：板块成分补齐（同花顺板页整板 + 同花顺 F10 全量重抓 + 东财沪深港通/两融标的）。

幂等：一律 INSERT OR IGNORE，已有关联不动。
用法：python3 /tmp/apply_1_boards.py [--dry]
"""
import collections
import json
import pathlib
import re
import sqlite3
import sys
import time

ROOT = pathlib.Path("/home/user/Doubao/chats/38459202879031810/stockdb")
DB = ROOT / "db" / "stock.db"
F10 = ROOT / "ingest" / "ths" / "concepts_full.jsonl"
BF = pathlib.Path("/tmp/boards_fix.json")
EMB = pathlib.Path("/tmp/em_boards.json")
NOW = time.strftime("%Y-%m-%d %H:%M:%S")
TODAY = "2026-12-11"
DRY = "--dry" in sys.argv
REASON = "成分缺失修复：同花顺板块页 / F10 概念题材页整板重抓补漏（2026-12-11）"

con = sqlite3.connect(str(DB))
con.row_factory = sqlite3.Row
con.execute("PRAGMA foreign_keys=ON")

by_bc, by_clid, by_name = {}, {}, collections.defaultdict(list)
for r in con.execute("SELECT id,name,ext FROM concepts"):
    try:
        e = json.loads(r["ext"] or "{}")
    except Exception:
        e = {}
    if e.get("board_code"):
        by_bc[str(e["board_code"])] = r["id"]
    if e.get("clid"):
        by_clid[str(e["clid"])] = r["id"]
    by_name[r["name"].strip()].append(r["id"])

stocks = {r["code"].split(".")[0]: r["code"] for r in con.execute("SELECT code FROM stocks")}
have = collections.defaultdict(set)
for r in con.execute("SELECT code,cid FROM stock_concepts"):
    have[r["cid"]].add(r["code"].split(".")[0])
src_by_code = {}
for r in con.execute("SELECT id,url FROM sources WHERE url LIKE 'http://basic.10jqka.com.cn/%'"):
    m = re.match(r"http://basic\.10jqka\.com\.cn/(\d{6})/concept\.html", r["url"] or "")
    if m:
        src_by_code[m.group(1)] = r["id"]

plan = []          # (code6, cid, strength, basis, source_id, note)


def add(code6, cid, strength, basis, sid, note):
    if code6 not in stocks:
        return False
    if code6 in have[cid]:
        return False
    plan.append((stocks[code6], cid, strength, basis, sid, note))
    have[cid].add(code6)
    return True


# ---------- 1) 同花顺板块页：页数 ≤5 的整板（≤50 只，抓取即完整）----------
bf = json.loads(BF.read_text("utf-8")) if BF.exists() else {}
n_board, boards_used = 0, []
for k, v in bf.items():
    cid = int(k)
    pages = v.get("pages") or 99
    st = v.get("status")
    if st not in ("rebuilt", "partial") or pages > 5:
        continue
    if not v.get("stocks"):
        continue
    basis = "同花顺概念板块成分股（board_code=%s，2026-12-11 整板抓取，第1–%d页）" % (
        v.get("board_code"), pages)
    got = 0
    for code6, nm in v["stocks"]:
        if add(code6, cid, "相关", basis, None, "board"):
            got += 1
    n_board += got
    boards_used.append((cid, v["name"], len(v["stocks"]), got))
print("1) 板块页整板：%d 个板块，补 %d 条" % (len(boards_used), n_board))

# ---------- 2) F10 全量重抓 ----------
n_f10, f10_concepts = 0, collections.Counter()
if F10.exists():
    for line in F10.read_text("utf-8").splitlines():
        if not line.strip():
            continue
        rec = json.loads(line)
        c6 = rec["code"]
        if c6 not in stocks:
            continue
        for it in rec["concepts"]:
            cid = None
            if it.get("board_code") and str(it["board_code"]) in by_bc:
                cid = by_bc[str(it["board_code"])]
            elif it.get("clid") and str(it["clid"]) in by_clid:
                cid = by_clid[str(it["clid"])]
            elif (it.get("concept") or "").strip() in by_name:
                cid = by_name[it["concept"].strip()][0]
            if cid is None:
                continue
            leaders = {l["code"] for l in it.get("leaders") or []}
            strength = "核心" if c6 in leaders else "相关"
            if add(c6, cid, strength, (it.get("reason") or "").strip() or None,
                   src_by_code.get(c6), "f10"):
                n_f10 += 1
                f10_concepts[cid] += 1
print("2) F10 全量重抓：补 %d 条，覆盖 %d 个概念" % (n_f10, len(f10_concepts)))

# ---------- 3) 东财整板标的（沪股通 / 深股通 / 融资融券）----------
n_em = 0
if EMB.exists():
    em = json.loads(EMB.read_text("utf-8"))
    for nm, cid in (("沪股通", 183), ("深股通", 269), ("融资融券", 261)):
        d = em.get(nm)
        if not d:
            continue
        basis = "东方财富 %s 标的名单（%s，BOARD_NAME=%s）" % (nm, d.get("date", "")[:10], nm)
        got = 0
        for row in d["rows"]:
            c6 = (row.get("secucode") or "")[:6]
            if add(c6, cid, "相关", basis, None, "em"):
                got += 1
        n_em += got
        print("   东财 %s：库内 %d，名单 %d，补 %d" % (nm, len(have[cid]) - got, d["count"], got))

print("合计待写入 %d 条" % len(plan))
if DRY:
    print("（dry-run）")
    sys.exit(0)

if not plan:
    sys.exit(0)

batch = con.execute(
    "INSERT INTO batches (date,summary,raw_text,counts,status,created_at) VALUES (?,?,?,?,?,?)",
    (TODAY, "概念成分修复（板块页整板 + F10 全量重抓 + 东财沪深港通/两融标的）：新增 %d 条" % len(plan),
     None, json.dumps({"stock_concepts": {"new": len(plan),
                                          "by_board_page": n_board,
                                          "by_f10": n_f10, "by_eastmoney": n_em}},
                      ensure_ascii=False), "ok", NOW)).lastrowid

for code, cid, strength, basis, sid, note in plan:
    cur = con.execute(
        "INSERT OR IGNORE INTO stock_concepts (code,cid,strength,basis,evidence_level,confidence,"
        "source_id,valid_from,valid_to,is_active,created_at,updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,NULL,1,?,?)",
        (code, cid, strength, basis, "fact", 0.8, sid, TODAY, NOW, NOW))
    if cur.rowcount:
        con.execute(
            "INSERT INTO stock_concept_history (link_id,code,cid,strength,basis,evidence_level,"
            "confidence,source_id,valid_from,valid_to,changed_at,change_type,reason)"
            " VALUES (?,?,?,?,?,?,?,?,?,NULL,?, 'create', ?)",
            (cur.lastrowid, code, cid, strength, basis, "fact", 0.8, sid, TODAY, NOW, REASON))

con.commit()
print("已写入 batch=%d，新增 %d 条" % (batch, len(plan)))
con.close()
