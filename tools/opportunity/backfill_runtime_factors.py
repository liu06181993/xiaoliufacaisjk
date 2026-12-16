#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补齐「维度分行」：把 rec_items.score_json 的六维分数写进 rec_factors（sub IS NULL）。

用途：v7 批次首次跑时 write_items 还没写维度行（只有 counter_penalty），
导致 phase3b/verify 的 factors_recompute 认为条目缺维度分。这里只补缺，不覆盖已有行。
"""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def run(con, run_id=None):
    where, args = "", []
    if run_id:
        where, args = " WHERE i.run_id=?", [run_id]
    items = con.execute(
        "SELECT i.id, i.run_id, i.score_json, r.run_date, r.scoring_version "
        "FROM rec_items i JOIN rec_runs r ON r.id = i.run_id" + where, args).fetchall()
    ins = skip = 0
    for iid, rid, sj_raw, run_date, sv in items:
        try:
            sj = json.loads(sj_raw or "{}")
        except ValueError:
            continue
        for dim, node in sj.items():
            if not isinstance(node, dict) or node.get("weight") is None or node.get("score") is None:
                continue
            if con.execute("SELECT 1 FROM rec_factors WHERE item_id=? AND dim=? AND sub IS NULL",
                           (iid, dim)).fetchone():
                skip += 1
                continue
            con.execute(
                "INSERT INTO rec_factors(item_id,dim,sub,weight,raw_score,is_missing,basis,data_as_of,"
                "score_version,score_source) VALUES(?,?,NULL,?,?,0,?,?,?,'backfill')",
                (iid, dim, float(node["weight"]), float(node["score"]),
                 (node.get("basis") or "")[:900], run_date or "", sv or "unknown"))
            ins += 1
    con.commit()
    return ins, skip


if __name__ == "__main__":
    con = sqlite3.connect(str(ROOT / "db" / "stock.db"), isolation_level=None)
    rid = int(sys.argv[1]) if len(sys.argv) > 1 else None
    added, skipped = run(con, rid)
    print("补齐维度行：新增 {}、已存在跳过 {}".format(added, skipped))
