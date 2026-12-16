#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""阶段 4：给「关联不足」的概念挂相关概念（不编造成分），并把 ext.stock_count 与实际成分数对齐。"""
import json
import sqlite3
import time

DB = "/home/user/Doubao/chats/38459202879031810/stockdb/db/stock.db"
NOW = time.strftime("%Y-%m-%d %H:%M:%S")
TODAY = "2026-12-11"

REL = [  # (cid, 目标 cid, relation, note)
    (22, 15, "方案替代", "3.2T 可插拔光模块与 CPO 是速率升级下的两条封装路线"),
    (23, 340, "核心部件", "TPU 属于 AI 芯片，与芯片概念同源"),
    (24, 62, "需求驱动", "Rubin Ultra 平台拉动 AIDC 建设"),
    (25, 62, "需求驱动", "6D Torus 为机柜/集群互联拓扑，服务于 AIDC"),
    (28, 62, "需求驱动", "Scale-Up 网络属 AIDC 内部互联"),
    (29, 15, "方案替代", "MEMS 光交换是 CPO/光交换的另一条实现路线"),
    (30, 62, "应用场景", "800G 交换机用于数据中心组网"),
    (31, 62, "应用场景", "1.6T 交换机用于数据中心组网"),
    (32, 96, "配套", "CXL 用于内存扩展，与存储芯片配套"),
    (33, 96, "核心部件", "HBM 属存储芯片细分品类"),
    (35, 340, "核心部件", "ASIC 属芯片，AI 定制芯片同源"),
    (36, 340, "核心部件", "交换芯片属芯片细分"),
    (37, 62, "应用场景", "东南亚数据中心属 AIDC 的地域分支"),
    (38, 60, "政策影响", "出口管制直接影响算力租赁供给"),
    (39, 340, "核心部件", "国产算力卡即国产 AI 芯片"),
    (40, 62, "政策影响", "地理围栏约束算力/AIDC 的跨境部署"),
]

con = sqlite3.connect(DB)
con.row_factory = sqlite3.Row
con.execute("PRAGMA foreign_keys=ON")
name = {r["id"]: r["name"] for r in con.execute("SELECT id,name FROM concepts")}

n = 0
for cid, tid, rel, note in REL:
    if cid not in name or tid not in name:
        print("跳过", cid, tid)
        continue
    ex = con.execute("SELECT id FROM concept_relations WHERE (cid_a=? AND cid_b=?) OR (cid_a=? AND cid_b=?)",
                     (cid, tid, tid, cid)).fetchone()
    if ex:
        continue
    con.execute("INSERT INTO concept_relations (cid_a,cid_b,relation,note,source_id,created_at)"
                " VALUES (?,?,?,?,NULL,?)", (cid, tid, rel, note, NOW))
    n += 1
print("新增相关概念 %d 条" % n)

# ext.stock_count 对齐
fixed = 0
for r in con.execute("SELECT id,ext FROM concepts").fetchall():
    tot = con.execute("SELECT COUNT(*) FROM stock_concepts WHERE cid=?", (r["id"],)).fetchone()[0]
    try:
        e = json.loads(r["ext"] or "{}")
    except Exception:
        e = {}
    old = e.get("stock_count")
    if old != tot:
        e["stock_count"] = tot
        e["count_checked_at"] = TODAY
        con.execute("UPDATE concepts SET ext=? WHERE id=?", (json.dumps(e, ensure_ascii=False), r["id"]))
        fixed += 1
print("ext.stock_count 对齐 %d 个概念" % fixed)
con.commit()
con.close()
