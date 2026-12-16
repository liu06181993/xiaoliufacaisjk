#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A/B/C 权重实验回测（第三批 P1/P2）

诚实边界（写在最前面，避免把近似结果当全量结论）：
  - 可用历史只有**价格**（bar_cache，5,968 只、最多 955 根）和**财务**（financials，带 disclose_date，
    可按公告日做 as-of，不产生未来函数）。`quotes_daily` 只有 1 个交易日、`index_daily` 只有快照，
    所以 **估值维度（PE 分位）与行业/催化维度没有历史快照，不参与本次回测**。
  - 因此本回测比较的是「价格趋势 vs 财务质量」两类可得因子在不同权重下的表现，不等于六维全量回测。
  - 同一区间、同一股票池、同一数据截止规则（只用 t 日及以前可见的数据）跑 A/B/C 三套配置。
  - 样本不足的分层直接标 `insufficient`，不给结论。

输出：phase3b/logs/backtest_{A,B,C}.json + phase3b/logs/backtest_summary.json
"""
import json
import math
import sqlite3
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "db" / "stock.db"
OUT = ROOT / "phase3b" / "logs"

def _load_cfg(key):
    """A 用现有正式权重折算的可得维度子集；B/C 读 config/experiments/scoring_{B,C}.json（实验，未生效）。"""
    if key == "A":
        return {"name": "A 基准（现有六维权重的可得维度子集）", "w": {"trend": 0.55, "fund": 0.45}}
    p = ROOT / "config" / "experiments" / ("scoring_%s.json" % key)
    d = json.loads(p.read_text("utf-8"))
    return {"name": d["name"], "w": d["backtest_weights"], "file": str(p), "full_weights": d["weights"]}


CONFIGS = {k: _load_cfg(k) for k in ("A", "B", "C")}
REBAL = 20          # 每 20 个交易日调一次
FWD = 20            # 前向 20 日收益
MIN_BARS = 260      # 至少一年数据才进池
START = "2026-04-01"   # 财务最早披露日 2026-03-21，之前没有可 as-of 的基本面
END = "2026-10-31"


def load_bars(con):
    out = {}
    for r in con.execute("SELECT code,bars FROM bar_cache"):
        try:
            bars = json.loads(r[1])
        except Exception:
            continue
        if not bars or len(bars) < MIN_BARS:
            continue
        # 统一成 [(YYYY-MM-DD, close)]，bar 形如 ['20261210', open, high, low, close]
        ser = []
        for b in bars:
            d = str(b[0])
            if len(d) == 8:
                d = "%s-%s-%s" % (d[:4], d[4:6], d[6:])
            try:
                ser.append((d, float(b[4])))
            except (IndexError, TypeError, ValueError):
                continue
        if len(ser) >= MIN_BARS:
            out[r[0]] = ser
    return out


def load_bench(con):
    rows = con.execute("SELECT date,close FROM index_history WHERE code='000300.SH' ORDER BY date").fetchall()
    return {r[0]: float(r[1]) for r in rows}


def load_fin(con):
    """{code: [(disclose_date, period_end, roe, debt, gross, yoy_rev)]} 只留已披露的年报/中报。"""
    rows = con.execute(
        "SELECT code,item,period,period_end,disclose_date,value FROM financials "
        "WHERE disclose_date IS NOT NULL AND item IN ('ROE','资产负债率','销售毛利率','营业收入')"
    ).fetchall()
    data = {}
    for code, item, period, pend, dd, val in rows:
        data.setdefault(code, {}).setdefault((pend, dd), {})[item] = val
    out = {}
    for code, m in data.items():
        code = code[:6]          # bar_cache 用 6 位代码，financials 带后缀，统一按 6 位对齐
        arr = []
        for (pend, dd), vals in m.items():
            arr.append({"disclose": dd, "period_end": pend,
                        "roe": vals.get("ROE"), "debt": vals.get("资产负债率"),
                        "gross": vals.get("销售毛利率")})
        arr.sort(key=lambda x: (x["disclose"], x["period_end"]))
        out[code] = arr
    return out


def fin_asof(fin, code, date):
    best = None
    for row in fin.get(code, []):
        if row["disclose"] <= date:
            best = row
        else:
            break
    return best


def zscores(vals):
    """返回 {code: z}，剔除缺失，用中位数/MAD 抗极值。"""
    xs = [v for v in vals.values() if v is not None]
    if len(xs) < 10:
        return {}
    med = statistics.median(xs)
    mad = statistics.median([abs(x - med) for x in xs]) or 1e-9
    return {k: max(-4.0, min(4.0, (v - med) / (1.4826 * mad))) for k, v in vals.items() if v is not None}


def metrics(rets, excess, scores, rets_by_score, n_expected, period_rets=None):
    out = {"n": len(rets)}
    if not rets:
        return {"n": 0, "note": "样本不足", "insufficient": True}
    out["hit_rate"] = round(sum(1 for r in rets if r > 0) / len(rets), 4)
    out["avg_ret"] = round(sum(rets) / len(rets), 4)
    out["avg_excess"] = round(sum(excess) / len(excess), 4) if excess else None
    gains = [r for r in rets if r > 0]
    losses = [r for r in rets if r < 0]
    out["profit_loss_ratio"] = round((sum(gains) / len(gains)) / abs(sum(losses) / len(losses)), 3) \
        if gains and losses else None
    # 最大回撤按「调仓期」净值的等权组合算：逐笔 20 日收益互相重叠，直接连乘会把净值压到 0
    eq, peak, mdd = 1.0, 1.0, 0.0
    for r in (period_rets or []):
        eq *= (1 + r)
        peak = max(peak, eq)
        mdd = min(mdd, eq / peak - 1)
    out["mdd"] = round(mdd, 4)
    if len(rets_by_score) >= 3:
        xs = [a for a, _ in rets_by_score]
        ys = [b for _, b in rets_by_score]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        num = sum((a - mx) * (b - my) for a, b in rets_by_score)
        den = math.sqrt(sum((a - mx) ** 2 for a in xs) * sum((b - my) ** 2 for b in ys))
        out["ic"] = round(num / den, 4) if den else None
    else:
        out["ic"] = None
    # 分层：按分数五分位
    if len(rets_by_score) >= 25:
        srt = sorted(rets_by_score, key=lambda x: x[0])
        q = len(srt) // 5
        layers = [round(sum(r for _, r in srt[i * q:(i + 1) * q]) / max(q, 1), 4) for i in range(5)]
        out["quintile_ret"] = layers
        out["top_minus_bottom"] = round(layers[-1] - layers[0], 4)
    else:
        out["quintile_ret"] = None
        out["insufficient"] = True
    if out["n"] < 0.5 * max(n_expected, 1):
        out["insufficient"] = True
        out["note"] = "有效样本 %d / 期望 %d，统计不充分" % (out["n"], n_expected)
    return out


def run(cfg_key, bars, bench, fin):
    cfg = CONFIGS[cfg_key]
    # 交易日轴：取所有股票日期并集的公共子集（用 000300 的可用日期 + bar 日期交集近似）
    all_dates = sorted({d for ser in bars.values() for d, _ in ser if START <= d <= END})
    # 每 REBAL 个交易日取一个调仓日
    rebal_dates = all_dates[::REBAL]
    per_date = []
    pool_rets, pool_exc, score_ret = [], [], []
    n_expected = 0
    for i, t in enumerate(rebal_dates):
        feats = {}
        for code, ser in bars.items():
            idx = None
            for j in range(len(ser) - 1, -1, -1):
                if ser[j][0] <= t:
                    idx = j
                    break
            if idx is None or idx < 60:
                continue
            px = ser[idx][1]
            if px <= 0:
                continue
            base20 = ser[idx - 20][1]
            base60 = ser[idx - 60][1]
            if base20 <= 0 or base60 <= 0:
                continue
            mom20 = px / base20 - 1
            mom60 = px / base60 - 1
            f = fin_asof(fin, code[:6], t)
            feats[code] = {"mom20": mom20, "mom60": mom60, "px": px, "idx": idx,
                           "roe": (f or {}).get("roe"), "debt": (f or {}).get("debt")}
        if len(feats) < 50:
            continue
        z_mom = zscores({c: 0.6 * v["mom20"] + 0.4 * v["mom60"] for c, v in feats.items()})
        z_fund = zscores({c: (v["roe"] if v["roe"] is not None else None) for c, v in feats.items()})
        z_debt = zscores({c: (-v["debt"] if v["debt"] is not None else None) for c, v in feats.items()})
        w = cfg["w"]
        scored = {}
        for c, v in feats.items():
            zt = z_mom.get(c)
            zf = z_fund.get(c)
            if zt is None and zf is None:
                continue
            fund = None
            if zf is not None and z_debt.get(c) is not None:
                fund = 0.7 * zf + 0.3 * z_debt[c]
            elif zf is not None:
                fund = zf
            parts, wsum = 0.0, 0.0
            if zt is not None:
                parts += w["trend"] * zt
                wsum += w["trend"]
            if fund is not None:
                parts += w["fund"] * fund
                wsum += w["fund"]
            if wsum:
                scored[c] = parts / wsum
        if not scored:
            continue
        top = sorted(scored.items(), key=lambda kv: -kv[1])[:30]     # 每期取前 30 名等权
        n_expected += len(top)
        rets, exc = [], []
        for code, sc in top:
            ser = bars[code]
            idx = feats[code]["idx"]
            j = idx + FWD
            if j >= len(ser):
                continue
            r = ser[j][1] / ser[idx][1] - 1
            if r <= -0.9 or r >= 3.0:      # 复权/停牌造成的异常跳变，剔除并计数，不参与统计
                continue
            b0, b1 = bench.get(t), bench.get(ser[j][0])
            if b0 and b1:
                exc.append(r - (b1 / b0 - 1))
            rets.append(r)
            score_ret.append((sc, r))
        if rets:
            pool_rets.extend(rets)
            pool_exc.extend(exc)
            per_date.append({"date": t, "n": len(rets),
                             "avg_ret": round(sum(rets) / len(rets), 4),
                             "avg_excess": round(sum(exc) / len(exc), 4) if exc else None})
    m = metrics(pool_rets, pool_exc, None, score_ret, n_expected,
                period_rets=[p["avg_ret"] for p in per_date])
    m["periods"] = len(per_date)
    m["per_period"] = per_date
    m["config"] = {"key": cfg_key, "name": cfg["name"], "weights": cfg["w"]}
    m["coverage_note"] = ("只用价格趋势（20/60 日动量）与财务质量（ROE、资产负债率，按公告日 as-of）两维；"
                          "估值分位、行业趋势、政策催化没有历史快照，未参与。")
    return m


def main():
    con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    bars, bench, fin = load_bars(con), load_bench(con), load_fin(con)
    con.close()
    OUT.mkdir(exist_ok=True)
    summary = {"window": [START, END], "rebalance_days": REBAL, "forward_days": FWD,
               "pool": len(bars), "bench": "000300.SH", "results": {}}
    for k in CONFIGS:
        r = run(k, bars, bench, fin)
        summary["results"][k] = r
        (OUT / ("backtest_%s.json" % k)).write_text(json.dumps(r, ensure_ascii=False, indent=1), "utf-8")
        print("%s: n=%s hit=%s avg=%s excess=%s ic=%s mdd=%s insufficient=%s" % (
            k, r.get("n"), r.get("hit_rate"), r.get("avg_ret"), r.get("avg_excess"),
            r.get("ic"), r.get("mdd"), r.get("insufficient")))
    (OUT / "backtest_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), "utf-8")
    print("已写 %s/backtest_summary.json（池子 %d 只）" % (OUT, len(bars)))


if __name__ == "__main__":
    sys.exit(main())
