#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段 3：重复/近义概念合并（C 的 merge 部分）。

做法：把 from 概念的全部引用迁到 to（note/event/excerpt/report/stock/relations），
from 名写入 to.alias，最后删除 from 概念行。每条操作写 changelog（action=delete，可回溯）。

用法：python3 /tmp/apply_3_merge.py [--dry]
"""
import json
import pathlib
import sqlite3
import sys
import time

ROOT = pathlib.Path("/home/user/Doubao/chats/38459202879031810/stockdb")
DB = ROOT / "db" / "stock.db"
MERGE = [   # (from_id, to_id)
    (34, 356),   # 液冷 → 液冷服务器
    (47, 408),   # MLCC → MLCC概念
    (53, 154),   # 固态锂电池 → 固态电池
    (51, 42),    # 后量子加密 → PQC（抗量子密码）
]
NOW = time.strftime("%Y-%m-%d %H:%M:%S")
TODAY = "2026-12-11"
DRY = "--dry" in sys.argv

con = sqlite3.connect(str(DB))
con.row_factory = sqlite3.Row
con.execute("PRAGMA foreign_keys=ON")
name = {r["id"]: r["name"] for r in con.execute("SELECT id,name FROM concepts")}

TABLES = [("note_concepts", "nid"), ("event_concepts", "eid"),
          ("excerpt_concepts", "xid"), ("report_concepts", "rid")]
report = []
for f, t in MERGE:
    row = {"from": f, "from_name": name.get(f), "to": t, "to_name": name.get(t),
           "refs": {}, "stock": 0}
    for tb, key in TABLES:
        n = con.execute("SELECT COUNT(*) FROM %s WHERE cid=?" % tb, (f,)).fetchone()[0]
        row["refs"][tb] = n
    row["stock"] = con.execute("SELECT COUNT(*) FROM stock_concepts WHERE cid=?", (f,)).fetchone()[0]
    row["rel"] = con.execute("SELECT COUNT(*) FROM concept_relations WHERE cid_a=? OR cid_b=?",
                             (f, f)).fetchone()[0]
    report.append(row)
    print("%-14s(%d) → %-14s(%d) 引用: %s 成分 %d 关系 %d" % (
        row["from_name"], f, row["to_name"], t, row["refs"], row["stock"], row["rel"]))

if DRY:
    sys.exit(0)

batch = con.execute(
    "INSERT INTO batches (date,summary,raw_text,counts,status,created_at) VALUES (?,?,?,?,?,?)",
    (TODAY, "重复概念合并：液冷→液冷服务器、MLCC→MLCC概念、固态锂电池→固态电池、后量子加密→PQC",
     None, json.dumps({"concepts_merged": len(MERGE)}, ensure_ascii=False), "ok", NOW)).lastrowid

for f, t in MERGE:
    for tb, key in TABLES:
        con.execute("INSERT OR IGNORE INTO %s (%s,cid) SELECT %s,? FROM %s WHERE cid=?" % (tb, key, key, tb),
                    (t, f))
        con.execute("DELETE FROM %s WHERE cid=?" % tb, (f,))
    # 成分（本次合并的 from 均为 0 条，仍写通用逻辑）
    for r in con.execute("SELECT * FROM stock_concepts WHERE cid=?", (f,)).fetchall():
        con.execute(
            "INSERT OR IGNORE INTO stock_concepts (code,cid,strength,basis,evidence_level,confidence,"
            "source_id,valid_from,valid_to,is_active,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (r["code"], t, r["strength"], r["basis"], r["evidence_level"], r["confidence"],
             r["source_id"], r["valid_from"], r["valid_to"], r["is_active"], r["created_at"], NOW))
    con.execute("DELETE FROM stock_concepts WHERE cid=?", (f,))
    # 关系
    for r in con.execute("SELECT * FROM concept_relations WHERE cid_a=? OR cid_b=?", (f, f)).fetchall():
        a = t if r["cid_a"] == f else r["cid_a"]
        b = t if r["cid_b"] == f else r["cid_b"]
        con.execute("DELETE FROM concept_relations WHERE id=?", (r["id"],))
        if a != b:
            con.execute(
                "INSERT OR IGNORE INTO concept_relations (cid_a,cid_b,relation,note,source_id,created_at)"
                " VALUES (?,?,?,?,?,?)",
                (a, b, r["relation"], r["note"], r["source_id"], r["created_at"]))
    # 别名 + 删除
    old_alias = con.execute("SELECT alias FROM concepts WHERE id=?", (t,)).fetchone()[0] or ""
    alias = old_alias
    if name[f] not in [x.strip() for x in alias.split(",") if x.strip()]:
        alias = (alias + "," + name[f]).strip(",")
    con.execute("UPDATE concepts SET alias=?, updated_at=? WHERE id=?", (alias, NOW, t))
    con.execute("DELETE FROM concepts WHERE id=?", (f,))
    con.execute(
        "INSERT INTO changelog (ts,entity_type,entity_id,action,field,old_value,new_value,reason,"
        "actor,batch_id,source_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (NOW, "concept", str(f), "delete", "merge", "%s(%d)" % (name[f], f),
         "并入 %s(%d)；别名已写入目标 alias" % (name[t], t), "重复概念合并（2026-12-11）", "ai",
         batch, None))

con.commit()
print("合并完成，batch=%d" % batch)
con.close()
