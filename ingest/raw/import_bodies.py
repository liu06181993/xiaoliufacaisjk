#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 fetch_body.py 的 bodies.jsonl 导入主库（schema 21 · raw_item_bodies）。

纪律：
  - 正文只入 raw_item_bodies，不覆盖 raw_items 的原始字段（触发器也不允许）；
  - raw_items.parse_status 只做状态回写：ok→parsed、no_text_layer→no_text_layer、
    access_restricted→access_restricted、其余→失败状态；不改标题/链接/哈希；
  - 可重复执行：raw_id 主键 ON CONFLICT 覆盖正文与状态，不产生重复行；
  - 正文缺失（jsonl 无该 id）保持原 parse_status，不补空。

用法：
  python3 ingest/raw/import_bodies.py --jsonl phase3b/body_fetch/bodies.jsonl --db db/stock.db
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DB = ROOT / "db" / "stock.db"
DEFAULT_JSONL = ROOT / "phase3b" / "body_fetch" / "bodies.jsonl"

PARSE_STATUS = {
    "ok": "parsed",
    "empty": "empty",
    "no_text_layer": "no_text_layer",
    "access_restricted": "access_restricted",
    "http_error": "http_error",
    "blocked": "blocked",
    "failed": "failed",
}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--jsonl", default=str(DEFAULT_JSONL))
    ap.add_argument("--db", default=str(DEFAULT_DB))
    a = ap.parse_args(argv)
    rows = [json.loads(l) for l in Path(a.jsonl).read_text("utf-8").splitlines() if l.strip()]
    con = sqlite3.connect(a.db, isolation_level=None, timeout=60)
    ids = {r[0] for r in con.execute("SELECT id FROM raw_items")}
    ins = skipped = 0
    con.execute("BEGIN")
    for r in rows:
        rid = int(r["raw_id"])
        if rid not in ids:
            skipped += 1
            continue
        body = None
        tp = r.get("txt_path")
        if r.get("status") == "ok" and tp:
            p = Path(tp)
            if not p.is_absolute():
                p = ROOT / tp
            if p.exists():
                body = p.read_text("utf-8", errors="replace")
            else:
                # 声称 ok 但正文缺失 → 降级为 failed，不伪造
                r = dict(r, status="failed", error="txt 缺失：%s" % tp)
        con.execute(
            "INSERT INTO raw_item_bodies(raw_id,status,http_code,chars,sha256,body_text,raw_path,"
            "txt_path,truncated,error,fetched_at) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(raw_id) DO UPDATE SET status=excluded.status,http_code=excluded.http_code,"
            "chars=excluded.chars,sha256=excluded.sha256,body_text=excluded.body_text,"
            "raw_path=excluded.raw_path,txt_path=excluded.txt_path,truncated=excluded.truncated,"
            "error=excluded.error,fetched_at=excluded.fetched_at",
            (rid, r["status"], r.get("http_code"), r.get("chars"), r.get("sha256"), body,
             r.get("raw_path"), r.get("txt_path"), int(r.get("truncated") or 0),
             r.get("error"), r.get("fetched_at")))
        ps = PARSE_STATUS.get(r["status"], "failed")
        con.execute("UPDATE raw_items SET parse_status=? WHERE id=?", (ps, rid))
        ins += 1
    con.execute("COMMIT")
    print("导入正文 %d 条（跳过 %d 条：raw_items 无此 id）" % (ins, skipped))
    for r in con.execute("SELECT status,COUNT(*),SUM(COALESCE(chars,0)) FROM raw_item_bodies "
                         "GROUP BY 1 ORDER BY 2 DESC"):
        print("  %-18s %5d  %d 字符" % tuple(r))
    print("  raw_items.parse_status：",
          dict(con.execute("SELECT parse_status,COUNT(*) FROM raw_items GROUP BY 1")))
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
