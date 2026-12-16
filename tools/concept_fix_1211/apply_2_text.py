#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段 2：研报正文抽出的概念成分（B）写入 stock_concepts。

只补缺失行；已有行（含同花顺来源）不动。
用法：python3 /tmp/apply_2_text.py [--dry]
"""
import json
import pathlib
import re
import sqlite3
import sys
import time

ROOT = pathlib.Path("/home/user/Doubao/chats/38459202879031810/stockdb")
DB = ROOT / "db" / "stock.db"
SRCJ = pathlib.Path("/tmp/extract_b.json")
NOW = time.strftime("%Y-%m-%d %H:%M:%S")
TODAY = "2026-12-11"
DRY = "--dry" in sys.argv

con = sqlite3.connect(str(DB))
con.row_factory = sqlite3.Row
d = json.loads(SRCJ.read_text("utf-8"))

stock_codes = {r["code"] for r in con.execute("SELECT code FROM stocks")}
pub = {r["id"]: (r["publish_date"] or TODAY) for r in con.execute(
    "SELECT id,publish_date FROM sources WHERE id BETWEEN 12 AND 25")}
concept_src = {r["id"]: r["source_id"] for r in con.execute("SELECT id,source_id FROM concepts")}
have = {(r["code"], r["cid"]) for r in con.execute("SELECT code,cid FROM stock_concepts")}

plan, skipped = [], []
for cid_s, rec in d["concepts"].items():
    cid = int(cid_s)
    for lk in rec.get("links") or []:
        code = lk.get("code")
        if code not in stock_codes:
            skipped.append((cid, code, "股票不在库"))
            continue
        if (code, cid) in have:
            continue
        sid = rec.get("source_id") or concept_src.get(cid)
        plan.append((code, cid, lk.get("strength") or "相关", lk.get("basis"),
                      "rumor", float(lk.get("confidence") or 0.5), sid,
                      pub.get(sid) or TODAY))

print("待写入 %d 条（覆盖 %d 个概念）；跳过 %d 条" % (
    len(plan), len({p[1] for p in plan}), len(skipped)))
for s in skipped[:10]:
    print("   跳过", s)
if DRY:
    sys.exit(0)

batch = con.execute(
    "INSERT INTO batches (date,summary,raw_text,counts,status,created_at) VALUES (?,?,?,?,?,?)",
    (TODAY, "研报正文抽取概念成分：新增 %d 条（来源 12–25，evidence=rumor）" % len(plan), None,
     json.dumps({"stock_concepts": {"new": len(plan)}, "source": "研报正文点名个股"},
                ensure_ascii=False), "ok", NOW)).lastrowid

for code, cid, strength, basis, ev, conf, sid, valid_from in plan:
    cur = con.execute(
        "INSERT OR IGNORE INTO stock_concepts (code,cid,strength,basis,evidence_level,confidence,"
        "source_id,valid_from,valid_to,is_active,created_at,updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,NULL,1,?,?)",
        (code, cid, strength, basis, ev, conf, sid, valid_from, NOW, NOW))
    if cur.rowcount:
        con.execute(
            "INSERT INTO stock_concept_history (link_id,code,cid,strength,basis,evidence_level,"
            "confidence,source_id,valid_from,valid_to,changed_at,change_type,reason)"
            " VALUES (?,?,?,?,?,?,?,?,?,NULL,?, 'create', ?)",
            (cur.lastrowid, code, cid, strength, basis, ev, conf, sid, valid_from, NOW,
             "研报/纪要正文点名个股抽取（2026-12-11 概念成分修复）"))

con.commit()
print("batch=%d 写入完成" % batch)
con.close()
