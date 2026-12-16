#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合并 4 个分片的逐概念结果（items_part*.jsonl 优先，_of*.json 兜底）→ 写库。

用法：python3 tools/merge_core_shards.py [date]
落库：concepts.rally_* / stock_concepts.core_rank|core_rule|rally_p0|rally_p1 / core_runs
"""
import glob
import importlib.util
import json
import pathlib
import sqlite3
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "db" / "stock.db"
DATE = sys.argv[1] if len(sys.argv) > 1 else time.strftime("%Y-%m-%d")
D = ROOT / "ingest" / "raw" / "core" / DATE

spec = importlib.util.spec_from_file_location("cr", str(ROOT / "tools" / "core_rule.py"))
cr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cr)


def load_items():
    items = {}
    files = sorted(glob.glob(str(D / "items_part*.jsonl"))) + sorted(glob.glob(str(D / "items_all.jsonl")))
    for f in files:
        for ln in open(f, encoding="utf-8"):
            ln = ln.strip()
            if not ln:
                continue
            try:
                it = json.loads(ln)
            except json.JSONDecodeError:
                continue
            items[it["id"]] = it
    full = D / "core_rule_write.json"          # 单进程全量跑出来的完整报告（509 条）
    if full.exists():
        for it in json.loads(full.read_text("utf-8"))["items"]:
            items.setdefault(it["id"], it)
    if not items:
        for f in sorted(glob.glob(str(D / "core_rule_write_*of*.json"))):
            for it in json.loads(pathlib.Path(f).read_text("utf-8"))["items"]:
                items[it["id"]] = it
    return [items[k] for k in sorted(items)]


def main():
    items = load_items()
    assert items, "没有可合并的概念结果"

    stats = {"rally_active": 0, "rally_hist": 0, "none": 0, "core_total": 0, "excluded_adj": 0,
             "excluded_short": 0, "excluded_dirty": 0, "errors": 0, "tiers": {}, "depth": {},
             "reasons": {}, "overlap": 0, "old_total": 0}
    for it in items:
        if it.get("core_rule") != "trend_top":
            stats["none"] += 1
            stats["reasons"][it.get("reason")] = stats["reasons"].get(it.get("reason"), 0) + 1
            continue
        if it.get("rally_active") == 1:
            stats["rally_active"] += 1
        else:
            stats["rally_hist"] += 1
            y = (it.get("rally") or {}).get("start") or ""
            stats["depth"][y[:4]] = stats["depth"].get(y[:4], 0) + 1
        stats["tiers"][str(it.get("tier_n"))] = stats["tiers"].get(str(it.get("tier_n")), 0) + 1
        stats["core_total"] += len(it.get("core") or [])
        stats["overlap"] += len(it.get("overlap") or [])
        stats["old_total"] += len(it.get("old_core") or [])
        ex = it.get("excluded") or {}
        stats["excluded_adj"] += ex.get("adj_needed", 0)
        stats["excluded_short"] += ex.get("short", 0)
        stats["excluded_dirty"] += ex.get("dirty", 0)
        stats["errors"] += ex.get("other", 0)

    report = {"run_date": DATE, "rule": "trend_top", "mode": "write",
              "concepts_total": len(items), "items": items, "stats": stats}
    out = D / "core_rule_write.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")

    con = sqlite3.connect(str(DB), timeout=180)
    con.row_factory = sqlite3.Row
    cr.ensure_schema(con)
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    cur = con.cursor()
    cur.execute("begin")
    cur.execute("""update concepts set core_rule='none', rally_start=NULL, rally_end=NULL,
                   rally_gain=NULL, rally_days=NULL, rally_active=NULL,
                   rally_ended_days_ago=NULL, rally_ma20_ok=NULL, core_computed_at=?""", (now,))
    cur.execute("""update stock_concepts set core_rank=NULL, core_rule=NULL, rally_gain=NULL,
                   rally_start=NULL, rally_end=NULL, adj_needed=NULL, rally_p0=NULL, rally_p1=NULL
                   where core_rule='trend_top' or core_rank is not null""")
    ncore = 0
    for it in items:
        j = it.get("rally") or {}
        cur.execute("""update concepts set core_rule=?, rally_start=?, rally_end=?, rally_gain=?,
                       rally_days=?, rally_active=?, rally_ended_days_ago=?, rally_ma20_ok=?
                       where id=?""",
                    (it["core_rule"], j.get("start"), j.get("end"), j.get("gain"),
                     j.get("days"), it.get("rally_active"), it.get("rally_ended_days_ago"),
                     1 if it["core_rule"] == "trend_top" else None, it["id"]))
        for x in it.get("core") or []:
            cur.execute("""update stock_concepts set core_rank=?, core_rule='trend_top',
                           rally_gain=?, rally_start=?, rally_end=?, adj_needed=0,
                           rally_p0=?, rally_p1=?
                           where cid=? and code=? and is_active=1""",
                        (x["rank"], x["gain"], j.get("start"), j.get("end"),
                         x.get("p0"), x.get("p1"), it["id"], x["code"]))
            ncore += 1
        for x in it.get("excluded_adj_list") or []:
            cur.execute("""update stock_concepts set adj_needed=1, rally_start=?, rally_end=?
                           where cid=? and code=? and is_active=1""",
                        (j.get("start"), j.get("end"), it["id"], x["code"]))
    cur.execute("""insert into core_runs(run_date, rule, concepts_total, rally_active,
                   rally_historical, rally_none, core_total, overlap_old, old_total,
                   excluded_adj, excluded_short, excluded_dirty, errors, elapsed_sec, report_path)
                   values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (DATE, "trend_top", len(items), stats["rally_active"], stats["rally_hist"],
                 stats["none"], ncore, stats["overlap"], stats["old_total"],
                 stats["excluded_adj"], stats["excluded_short"], stats["excluded_dirty"],
                 stats["errors"], None, str(out)))
    con.commit()

    chk = con.execute("""select count(*) from stock_concepts
                         where core_rule='trend_top' and core_rank is not null and is_active=1""").fetchone()[0]
    ntrend = con.execute("select count(*) from concepts where core_rule='trend_top'").fetchone()[0]
    print(f"合并 {len(items)} 个概念 → trend_top {ntrend} 个；核心 {ncore} 条（库内核对 {chk} 条）")
    print(f"进行中 {stats['rally_active']} / 历史 {stats['rally_hist']} / 无 {stats['none']}")
    print(f"档位 {stats['tiers']}；回溯年份 {stats['depth']}")
    print(f"与旧龙头重合 {stats['overlap']}/{stats['old_total']}；剔除 复权{stats['excluded_adj']} "
          f"停牌覆盖{stats['excluded_short']} 脏数据{stats['excluded_dirty']}")
    print(f"报告 {out}")
    con.close()


if __name__ == "__main__":
    main()
