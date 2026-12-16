#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""复盘汇总（B3）：把 rec_tracking 的逐条结果按「周期 × 品种」聚成 rec_review 一行。

纪律：
  - 只聚合已走满的周期；「未到期 / 缺行情」不计入胜率与均值，但在 conclusion 里如实写明条数。
  - 不做事后诸葛亮：只用 as_of_date 及之前的数据（跟踪行本身就是这么算的）。
  - 幂等：UNIQUE(run_id, horizon_days)，重复运行只更新不新增。
"""
import json
import statistics

WIN_STATUS = ("兑现", "未兑现", "失效")     # 走满且有结论


def _stats(vals):
    vals = [v for v in vals if v is not None]
    if not vals:
        return None
    return round(sum(vals) / len(vals), 4)


def build_review(con, run_id, horizons=(1, 5, 10, 20, 60)):
    """给一个批次生成/更新 rec_review。返回写入行数。"""
    run = con.execute("SELECT id, run_date FROM rec_runs WHERE id=?", (run_id,)).fetchone()
    if not run:
        return 0
    rows = con.execute(
        "SELECT t.item_id, t.horizon_days, t.logic_status, t.ret_abs, t.ret_rel, t.max_drawdown,"
        "       t.score_reasonable, i.kind, i.score_total"
        "  FROM rec_tracking t JOIN rec_items i ON i.id = t.item_id"
        " WHERE i.run_id = ?", (run_id,)).fetchall()
    written = 0
    for h in horizons:
        hs = [r for r in rows if r["horizon_days"] == h]
        done = [r for r in hs if r["logic_status"] in WIN_STATUS]
        pending = [r for r in hs if r["logic_status"] not in WIN_STATUS]
        by_kind, for_ic = {}, []
        for r in done:
            k = r["kind"] or "?"
            n = by_kind.setdefault(k, {"n": 0, "win": 0, "ret": []})
            n["n"] += 1
            if (r["ret_rel"] or 0) > 0:
                n["win"] += 1
            if r["ret_abs"] is not None:
                n["ret"].append(r["ret_abs"])
            if r["score_total"] is not None and r["ret_abs"] is not None:
                for_ic.append((float(r["score_total"]), float(r["ret_abs"])))
        by_kind_json = {k: {"n": v["n"], "win_rate": round(v["win"] / v["n"], 3) if v["n"] else None,
                            "avg_ret": _stats(v["ret"])} for k, v in by_kind.items()}
        logic_hits = len([r for r in done if r["logic_status"] == "兑现"])
        ic = None
        if len(for_ic) >= 3:
            xs = [x for x, _ in for_ic]
            ys = [y for _, y in for_ic]
            try:
                mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
                num = sum((x - mx) * (y - my) for x, y in for_ic)
                den = (sum((x - mx) ** 2 for x in xs) * sum((y - my) ** 2 for y in ys)) ** 0.5
                ic = round(num / den, 3) if den else None
            except Exception:
                ic = None
        conclusion = ("周期 T+%d：走满 %d 条（兑现 %d / 未兑现 %d / 失效 %d），未到期或缺行情 %d 条；"
                      % (h, len(done), logic_hits,
                         len([r for r in done if r["logic_status"] == "未兑现"]),
                         len([r for r in done if r["logic_status"] == "失效"]), len(pending)))
        if not done:
            conclusion += "本批次该周期全部未走满，胜率/超额为空，不做任何推断。"
        elif ic is not None:
            conclusion += "评分与 T+%d 绝对收益相关系数 %.3f。" % (h, ic)
        con.execute(
            "INSERT INTO rec_review(run_id,horizon_days,n_items,win_rate,avg_ret,avg_excess,"
            "avg_mdd,logic_hit_rate,score_ic,by_kind_json,by_market_json,conclusion,created_at) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,NULL,?,datetime('now','localtime')) "
            "ON CONFLICT(run_id,horizon_days) DO UPDATE SET n_items=excluded.n_items,"
            "win_rate=excluded.win_rate,avg_ret=excluded.avg_ret,avg_excess=excluded.avg_excess,"
            "avg_mdd=excluded.avg_mdd,logic_hit_rate=excluded.logic_hit_rate,"
            "score_ic=excluded.score_ic,by_kind_json=excluded.by_kind_json,"
            "conclusion=excluded.conclusion",
            (run_id, h, len(done),
             round(len([r for r in done if (r["ret_rel"] or 0) > 0]) / len(done), 3) if done else None,
             _stats([r["ret_abs"] for r in done]), _stats([r["ret_rel"] for r in done]),
             _stats([r["max_drawdown"] for r in done]),
             round(logic_hits / len(done), 3) if done else None, ic,
             json.dumps(by_kind_json, ensure_ascii=False), conclusion))
        written += 1
    con.commit()
    return written


def build_all(con, limit_runs=10):
    total = 0
    for r in con.execute("SELECT id FROM rec_runs ORDER BY id DESC LIMIT ?", (limit_runs,)):
        total += build_review(con, r["id"] if hasattr(r, "keys") else r[0])
    return total
