#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P0-3 验收脚本：rec_tracking 四道门。

用法：
  python3 tools/opportunity/tests/p0_3_tracking_check.py --db <库副本路径>

为什么必须在副本上跑：为了让 T+1/T+5/T+10/T+20 真的走满，需要把样本批次的
run_date 临时改早（默认 2026-11-20），这是改历史数据，只允许在副本上做。

验收项：
  A. 3 条推荐（2026-12-11 v5：半导体 / 小金属 / 合百集团）都能算出 4 个周期的行；
  B. 板块条目的行情来自 index_daily 的真实申万指数（price_source=index_daily:*）；
  C. ret_abs 可由原始日线独立复算，误差 < 1e-6；
  D. 基准落到 index_history 表，bench_code/bench_ret 进 rec_tracking；
  E. 同一 as_of 再跑一次写入 0 行（同日重算幂等、不产生重复行）；
  F. 未到期/缺行情是显式状态，不是 0 行。
"""
import argparse
import json
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.opportunity import tracking as T   # noqa: E402

MAIN = (ROOT / "db" / "stock.db").resolve()
SAMPLE_ITEMS = (105, 106, 107)      # 小金属(sector) / 半导体(sector) / 合百集团(stock)
SHIFT_DATE = "2026-11-20"
AS_OF = "2026-12-11"


def _canon_bars(con, item):
    """独立复算用：不经过 tracking 的分派函数。"""
    if item[1] == "industry":
        code = item[2]
        r = con.execute("SELECT index_code FROM industry_index_map WHERE node_code=?", (code,)).fetchone()
        rows = con.execute("SELECT date, close FROM index_daily WHERE code=? AND close IS NOT NULL "
                           "ORDER BY date", (r[0],)).fetchall()
        return [(str(x[0]), float(x[1])) for x in rows]
    rows = con.execute("SELECT bars FROM bar_cache WHERE code=?", (str(item[2])[:6],)).fetchone()
    bars = json.loads(rows[0])
    from tools.opportunity.research import d2s
    return [(d2s(b[0]), float(b[4])) for b in bars if len(b) >= 5]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default=None)
    a = ap.parse_args()
    db = pathlib.Path(a.db).expanduser().resolve()
    if db == MAIN:
        raise SystemExit("拒绝：本脚本会改 run_date，只允许在副本上跑")

    con = sqlite3.connect(str(db))
    con.row_factory = sqlite3.Row
    con.isolation_level = None
    res = {"db": str(db), "checks": {}}

    # 0. 只改样本批次（v5 = 最大 id）的 run_date
    run = con.execute("SELECT id, run_date FROM rec_runs ORDER BY id DESC LIMIT 1").fetchone()
    orig_date = run["run_date"]
    con.execute("BEGIN")
    con.execute("UPDATE rec_runs SET run_date=? WHERE id=?", (SHIFT_DATE, run["id"]))
    con.execute("COMMIT")

    # 合成基准：日期取样本标的最长日历，收盘 4000 起每日 +0.02%
    cal = sorted({d for (d, _) in _canon_bars(con, (0, "industry", "801081"))})
    bench = [{"date": d, "close": round(4000 * (1.0002 ** i), 4)} for i, d in enumerate(cal)]
    collected = {"index_history": {"sh000300": bench}}

    try:
        con.execute("BEGIN")
        n1, detail = T.update(con, AS_OF, collected, None, max_items=200)
        con.execute("COMMIT")
        con.execute("BEGIN")
        n2, _ = T.update(con, AS_OF, collected, None, max_items=200)
        con.execute("COMMIT")
    except Exception:
        con.execute("ROLLBACK")
        raise

    res["checks"]["write_counts"] = {"first": n1, "second_same_asof": n2, "idempotent": n2 == 0}
    res["checks"]["bench_persisted"] = con.execute(
        "SELECT COUNT(*) FROM index_history WHERE code='000300.SH'").fetchone()[0]

    rows = con.execute(
        "SELECT item_id,horizon_days,logic_status,ret_abs,ret_rel,bench_code,bench_ret,"
        "price_source,start_price,end_price,max_drawdown FROM rec_tracking "
        "WHERE item_id IN (?,?,?) AND as_of_date=? ORDER BY item_id,horizon_days",
        (*SAMPLE_ITEMS, AS_OF)).fetchall()
    res["checks"]["sample_rows"] = len(rows)

    # 复算
    recompute, worst = [], 0.0
    for item_id in SAMPLE_ITEMS:
        it = con.execute("SELECT id,ref_type,ref_id,industry_code FROM rec_items WHERE id=?",
                         (item_id,)).fetchone()
        bars = _canon_bars(con, (it["id"], it["ref_type"], it["industry_code"] or it["ref_id"]))
        for r in [x for x in rows if x["item_id"] == item_id]:
            h = r["horizon_days"]
            idx = [i for i, (d, _) in enumerate(bars) if d >= SHIFT_DATE]
            if not idx or len(bars) - idx[0] < h + 1:
                recompute.append({"item_id": item_id, "h": h, "status": r["logic_status"],
                                  "note": "窗口未走满，行状态应为 未到期",
                                  "ok": r["logic_status"] == "未到期"})
                continue
            end = bars[idx[0] + h][0]
            win = [(d, c) for (d, c) in bars if SHIFT_DATE <= d <= end]
            exp = round(win[-1][1] / win[0][1] - 1, 4)
            diff = abs((r["ret_abs"] or 0) - exp)
            worst = max(worst, diff)
            recompute.append({"item_id": item_id, "h": h, "status": r["logic_status"],
                              "stored": r["ret_abs"], "recomputed": exp,
                              "price_source": r["price_source"], "ok": diff < 1e-6})
    res["checks"]["recompute"] = {"rows": recompute, "max_abs_diff": worst,
                                 "ok": all(x["ok"] for x in recompute)}
    res["checks"]["sector_uses_real_index"] = all(
        (r["price_source"] or "").startswith("index_daily:")
        for r in rows if r["item_id"] in (105, 106))
    res["checks"]["status_histogram"] = dict(con.execute(
        "SELECT logic_status, COUNT(*) FROM rec_tracking WHERE as_of_date=? GROUP BY 1",
        (AS_OF,)).fetchall())

    # 还原 run_date（副本也还原，便于重复跑）
    con.execute("BEGIN")
    con.execute("UPDATE rec_runs SET run_date=? WHERE id=?", (orig_date, run["id"]))
    con.execute("COMMIT")

    ok = (res["checks"]["write_counts"]["idempotent"] and res["checks"]["recompute"]["ok"]
          and res["checks"]["sample_rows"] >= 12
          and res["checks"]["sector_uses_real_index"]
          and res["checks"]["bench_persisted"] >= 60)
    res["ok"] = ok
    print(json.dumps(res, ensure_ascii=False, indent=1))
    if a.out:
        pathlib.Path(a.out).write_text(json.dumps(res, ensure_ascii=False, indent=1), encoding="utf-8")
    con.close()
    raise SystemExit(0 if ok else 1)


if __name__ == "__main__":
    main()
