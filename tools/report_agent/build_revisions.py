#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同机构前后报告比对生成 revisions（rating / target_price），旧值不动只追加。

口径：按 (org, code) 分组，按 published_at 升序逐对比较；评级或目标价发生变化才追加，
与已有行不重复（同 org+code+metric+old+new 视为已存在）。
不做 revenue/net_profit/eps 比对（正文预测表未可靠抽取，禁止推算）。
"""
import argparse, datetime as dt, json, pathlib, sqlite3

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "db/stock.db"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    con = sqlite3.connect(a.db); con.row_factory = sqlite3.Row
    rows = con.execute(
        """SELECT r.id, r.org, rs.code, r.published_at, r.rating, r.target_price,
                  r.analysts
           FROM reports r
           JOIN report_stocks rs ON rs.rid=r.id AND rs.role='primary_coverage'
           WHERE r.status='active'
           ORDER BY r.org, rs.code, r.published_at""").fetchall()

    groups = {}
    for r in rows:
        groups.setdefault((r["org"], r["code"]), []).append(r)

    existing = set()
    for r in con.execute(
            "SELECT org,code,metric,old_value,new_value FROM report_revisions"):
        existing.add((r["org"], r["code"], r["metric"],
                     r["old_value"], r["new_value"]))

    added = {"rating": 0, "target_price": 0}
    now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
    for (org, code), seq in groups.items():
        for prev, cur in zip(seq, seq[1:]):
            # 评级变化
            if (prev["rating"] and cur["rating"]
                    and prev["rating"] != cur["rating"]):
                key = (org, code, "rating", prev["rating"], cur["rating"])
                if key not in existing:
                    if not a.dry_run:
                        con.execute(
                            """INSERT INTO report_revisions
                               (rid,code,org,analyst,fiscal_year,metric,
                                old_value,new_value,changed_at,source_report_id,
                                note,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (cur["id"], code, org,
                             (json.loads(cur["analysts"] or "[]") or [None])[0],
                             None, "rating", prev["rating"], cur["rating"],
                             cur["published_at"], cur["id"],
                             "同机构前后评级比对", now))
                        existing.add(key)
                    added["rating"] += 1
            # 目标价变化
            if (prev["target_price"] and cur["target_price"]
                    and abs(prev["target_price"] - cur["target_price"]) > 0.01):
                key = (org, code, "target_price",
                       str(prev["target_price"]), str(cur["target_price"]))
                if key not in existing:
                    if not a.dry_run:
                        con.execute(
                            """INSERT INTO report_revisions
                               (rid,code,org,analyst,fiscal_year,metric,
                                old_value,new_value,changed_at,source_report_id,
                                note,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                            (cur["id"], code, org,
                             (json.loads(cur["analysts"] or "[]") or [None])[0],
                             None, "target_price",
                             str(prev["target_price"]), str(cur["target_price"]),
                             cur["published_at"], cur["id"],
                             "同机构前后目标价比对", now))
                        existing.add(key)
                    added["target_price"] += 1

    if not a.dry_run:
        con.commit()
    con.close()
    print("追加 rating %d 条，target_price %d 条" % (added["rating"], added["target_price"]))
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
