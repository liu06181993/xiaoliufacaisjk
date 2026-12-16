#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多阶段、多调仓期回测 v2（2024-01 ~ 2026-12，价格量能子策略）。

口径与诚实边界：
  - 只使用价格 / 成交可得的可回放因子（20/60 日动量、250 日高点距离、20 日波动率负向、
    60 日均线乖离、20 日成交额变化）；财务、估值、政策、行业维度无历史快照，**不参与**，
    本回测只验证「价格量能子策略」，不代表正式六维评分，不得据此改正式权重。
  - 不使用未来数据：调仓日 t 只用 t 当日及以前的 bar；前向收益在 t 之后观测。
  - 调仓：每月最后一个交易日；等权持有前 30 名；前向 20 个交易日，不足则按实际天数
    截断并标注，不静默丢弃。
  - 停牌（t 日无 bar）该期不入选并计数；退市/序列提前结束按实际可得天数截断并标注。
  - 结果如实输出，不调参凑数；不使用 2026 年之后的信息回填。

阶段（任务给定，按 000300.SH 行情划分）：
  S1 2024-01 ~ 2024-09（下跌）
  S2 2024-10 ~ 2025-06（反弹/震荡）
  S3 2025-07 ~ 2026-12（当前）
  另给全区间汇总（FULL）。

输出：audit_v97/backtest_v2.json
"""
import json
import math
import sqlite3
import statistics
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HIST_DB = ROOT / "db" / "history.db"
OUT_JSON = ROOT / "audit_v97" / "backtest_v2.json"

# 阶段定义（闭区间，按调仓日落入）
STAGES = {
    "S1": {"label": "S1 2024-01~2024-09 下跌", "start": "2024-01-01", "end": "2024-09-30"},
    "S2": {"label": "S2 2024-10~2025-06 反弹/震荡", "start": "2024-10-01", "end": "2025-06-30"},
    "S3": {"label": "S3 2025-07~2026-12 当前", "start": "2025-07-01", "end": "2026-12-31"},
}
BACKTEST_START = "2024-01-01"
BACKTEST_END = "2026-12-11"

TOP_N = 30
FWD = 20
MIN_LOOKBACK = 250          # 250 日高点距离所需回看
MIN_FACTORS = 4


# ------------------------------------------------------------------ 数据装载
def load_history(path=HIST_DB):
    """返回 {code: [(date, o, h, l, c, vol, amount, turnover)]}，仅 6 位数字代码，剔除 000300。"""
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    series = {}
    for code, date, o, h, l, c, vol, amt, _amp, _pct, _to in con.execute(
            "SELECT code,date,open,high,low,close,volume,amount,amplitude,pct_chg,turnover "
            "FROM bars ORDER BY code,date"):
        if not (len(code) == 6 and code.isdigit()):
            continue  # 过滤 #index 伪代码与一切非 6 位代码
        if code == "000300":
            continue
        series.setdefault(code, []).append((date, o, h, l, c, vol, amt, _to))
    con.close()
    return series


def load_index(path=HIST_DB, code="000300"):
    con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    rows = con.execute(
        "SELECT date,close FROM bars WHERE code=? ORDER BY date", (code,)).fetchall()
    con.close()
    return {d: float(c) for d, c in rows}


# ------------------------------------------------------------------ 因子
def factor_panel(ser, idx):
    """ser: 升序 [(date,o,h,l,c,vol,amt,to)]；idx 为 t 日下标。返回因子 dict 或 None。"""
    if idx < MIN_LOOKBACK - 1:
        return None
    closes = [r[4] for r in ser]
    highs = [r[2] for r in ser]
    amt = [r[6] if r[6] is not None else None for r in ser]
    c = closes[idx]
    if c <= 0:
        return None
    mom20 = c / closes[idx - 20] - 1
    mom60 = c / closes[idx - 60] - 1
    win_high = max(highs[idx - 249:idx + 1])
    high250_dist = c / win_high - 1
    rets = [closes[i] / closes[i - 1] - 1 for i in range(idx - 19, idx + 1)]
    vol20_neg = -statistics.pstdev(rets)
    ma60 = sum(closes[idx - 59:idx + 1]) / 60
    bias60 = c / ma60 - 1
    amt_ok = [a for a in amt[idx - 19:idx + 1] if a is not None and a > 0]
    amt_prev = [a for a in amt[idx - 39:idx - 19] if a is not None and a > 0]
    amt_chg20 = None
    if len(amt_ok) >= 10 and len(amt_prev) >= 10:
        amt_chg20 = (sum(amt_ok) / len(amt_ok)) / (sum(amt_prev) / len(amt_prev)) - 1
    return {
        "mom20": mom20, "mom60": mom60, "high250_dist": high250_dist,
        "vol20_neg": vol20_neg, "bias60": bias60, "amt_chg20": amt_chg20,
    }


FACTOR_NAMES = ("mom20", "mom60", "high250_dist", "vol20_neg", "bias60", "amt_chg20")


# ------------------------------------------------------------------ 稳健 z-score（中位/MAD，裁剪 ±4）
def zscores(values):
    xs = [v for v in values.values() if v is not None]
    if len(xs) < 10:
        return {}
    med = statistics.median(xs)
    mad = statistics.median([abs(x - med) for x in xs]) or 1e-9
    out = {}
    for k, v in values.items():
        if v is None:
            continue
        z = (v - med) / (1.4826 * mad)
        out[k] = max(-4.0, min(4.0, z))
    return out


# ------------------------------------------------------------------ Spearman IC
def _rank(xs):
    """平均秩（处理并列）。"""
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    ranks = [0.0] * len(xs)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        avg = (i + j) / 2.0 + 1
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    return ranks


def spearman(xs, ys):
    n = len(xs)
    if n < 5:
        return None
    rx, ry = _rank(xs), _rank(ys)
    mx, my = sum(rx) / n, sum(ry) / n
    num = sum((rx[i] - mx) * (ry[i] - my) for i in range(n))
    den = math.sqrt(sum((r - mx) ** 2 for r in rx) * sum((r - my) ** 2 for r in ry))
    return round(num / den, 4) if den else None


# ------------------------------------------------------------------ 日历与阶段
def month_end_dates(cal):
    """从交易日历取每月最后一个交易日（cal 升序）。"""
    out, last_month, prev = [], None, None
    for d in cal:
        if not d:
            continue
        ym = d[:7]
        if last_month is not None and ym != last_month:
            out.append(prev)
        prev = d
        last_month = ym
    if prev:
        out.append(prev)
    return out


def stage_of(date):
    for key, s in STAGES.items():
        if s["start"] <= date <= s["end"]:
            return key
    return None


# ------------------------------------------------------------------ 回测主体
def run():
    series = load_history()
    index = load_index()
    if not index:
        return {"config": {}, "coverage": {"rebalance_periods": 0},
                "periods": [], "summary": {}}
    cal = sorted(index.keys())
    idx_map = {code: {r[0]: i for i, r in enumerate(ser)}
               for code, ser in series.items()}

    mends = [d for d in month_end_dates(cal) if BACKTEST_START <= d <= BACKTEST_END]

    periods = []
    prev_top = set()
    turnover_list = []
    truncated = 0
    abnormal = 0
    total_universe = len(series)
    total_missing_t = 0   # 当期无 bar / 数据不足未入选的股票数（信息项）

    for t in mends:
        feats = {}
        missing_t = 0
        for code, ser in series.items():
            pos = idx_map[code].get(t)
            if pos is None:
                missing_t += 1
                continue  # 停牌 / 当日无 bar，该期不入选
            f = factor_panel(ser, pos)
            if f is None:
                missing_t += 1
                continue
            feats[code] = f
        total_missing_t += missing_t
        if len(feats) < 50:
            continue

        zs = {f: zscores({c: feats[c][f] for c in feats}) for f in FACTOR_NAMES}
        scored = {}
        for c in feats:
            parts, wsum = [], 0
            for f in FACTOR_NAMES:
                z = zs[f].get(c)
                if z is not None:
                    parts.append(z)
                    wsum += 1
            if wsum >= MIN_FACTORS:
                scored[c] = sum(parts) / wsum
        if not scored:
            continue

        top = sorted(scored.items(), key=lambda kv: -kv[1])[:TOP_N]

        rows = []
        rets, excs = [], []
        for code, sc in top:
            ser = series[code]
            pos = idx_map[code][t]
            end_pos = min(pos + FWD, len(ser) - 1)
            r = ser[end_pos][4] / ser[pos][4] - 1
            if r <= -0.9 or r >= 3.0:   # 复权错误/极端跳变：计数后剔除，不静默丢弃
                abnormal += 1
                continue
            n_actual = end_pos - pos
            if n_actual < FWD:
                truncated += 1
            b0, b1 = index.get(t), index.get(ser[end_pos][0])
            exc = None
            if b0 and b1:
                exc = r - (b1 / b0 - 1)
            rets.append(r)
            if exc is not None:
                excs.append(exc)
            rows.append({
                "code": code, "score": sc, "fwd": r, "excess": exc,
                "n_actual": n_actual, "factors": feats[code],
            })

        # 等权全市场基准（本期全部可打分股票的前向等权平均，异常跳变剔除）
        mkt_rets = []
        for code in feats:
            ser = series[code]
            pos = idx_map[code][t]
            end_pos = min(pos + FWD, len(ser) - 1)
            rr = ser[end_pos][4] / ser[pos][4] - 1
            if -0.9 < rr < 3.0:
                mkt_rets.append(rr)
        mkt_avg = sum(mkt_rets) / len(mkt_rets) if mkt_rets else None

        cur_top = {c for c, _ in top}
        if prev_top:
            turnover_list.append(1 - len(cur_top & prev_top) / len(cur_top))
        prev_top = cur_top

        periods.append({
            "date": t,
            "n": len(rets),
            "avg_ret": round(sum(rets) / len(rets), 4) if rets else None,
            "avg_excess": round(sum(excs) / len(excs), 4) if excs else None,
            "mkt_avg": round(mkt_avg, 4) if mkt_avg is not None else None,
            "rows": rows,
        })

    # ---- 汇总 ----
    def agg(period_subset):
        rets = [row["fwd"] for p in period_subset for row in p["rows"]]
        excs = [row["excess"] for p in period_subset for row in p["rows"]
                if row["excess"] is not None]
        out = {"n": len(rets), "periods": len(period_subset)}
        if not rets:
            out["note"] = "样本为空"
            return out
        out["hit_rate"] = round(sum(1 for r in rets if r > 0) / len(rets), 4)
        out["avg_ret"] = round(sum(rets) / len(rets), 4)
        out["avg_excess"] = round(sum(excs) / len(excs), 4) if excs else None
        # 相对等权全市场基准的平均超额（按期组合均收益 - 当期市场等权均收益）
        mkt_excs = [p["avg_ret"] - p["mkt_avg"] for p in period_subset
                    if p["avg_ret"] is not None and p["mkt_avg"] is not None]
        out["avg_excess_mkt"] = round(sum(mkt_excs) / len(mkt_excs), 4) if mkt_excs else None
        gains = [r for r in rets if r > 0]
        losses = [r for r in rets if r < 0]
        if gains and losses:
            out["profit_loss_ratio"] = round(
                (sum(gains) / len(gains)) / abs(sum(losses) / len(losses)), 3)
        else:
            out["profit_loss_ratio"] = None
        eq, peak, mdd = 1.0, 1.0, 0.0
        for p in period_subset:
            if p["avg_ret"] is None:
                continue
            eq *= 1 + p["avg_ret"]
            peak = max(peak, eq)
            mdd = min(mdd, eq / peak - 1)
        out["mdd"] = round(mdd, 4)
        # 合成 IC（Spearman）
        pairs = [(row["score"], row["fwd"]) for p in period_subset for row in p["rows"]]
        if len(pairs) >= 5:
            out["ic"] = spearman([a for a, _ in pairs], [b for _, b in pairs])
        else:
            out["ic"] = None
        # 单因子 IC + 五分层
        out["factor_ic"] = {}
        out["factor_quintile"] = {}
        for f in FACTOR_NAMES:
            fpairs = [(row["factors"][f], row["fwd"]) for p in period_subset
                      for row in p["rows"] if row["factors"].get(f) is not None]
            if len(fpairs) >= 5:
                out["factor_ic"][f] = spearman([a for a, _ in fpairs],
                                                [b for _, b in fpairs])
            else:
                out["factor_ic"][f] = None
            if len(fpairs) >= 25:
                srt = sorted(fpairs, key=lambda x: x[0])
                q = len(srt) // 5
                layers = []
                for i in range(5):
                    chunk = srt[i * q:(i + 1) * q]
                    layers.append(round(sum(r for _, r in chunk) / len(chunk), 4))
                out["factor_quintile"][f] = {
                    "Q1_low": layers[0], "Q2": layers[1], "Q3": layers[2],
                    "Q4": layers[3], "Q5_high": layers[4],
                    "Q5_minus_Q1": round(layers[-1] - layers[0], 4),
                }
            else:
                out["factor_quintile"][f] = None
        return out

    summary = {}
    for key in list(STAGES) + ["FULL"]:
        if key == "FULL":
            subset = periods
        else:
            subset = [p for p in periods if stage_of(p["date"]) == key]
        summary[key] = agg(subset)

    # 数据来源追溯（fetch_meta）
    prov = {}
    try:
        mc = sqlite3.connect("file:%s?mode=ro" % HIST_DB, uri=True)
        for src, n in mc.execute(
                "SELECT source, COUNT(*) FROM fetch_meta GROUP BY source"):
            prov[src] = n
        mc.close()
    except Exception:  # noqa: BLE001
        pass

    return {
        "data_provenance": {
            "note": "push2his 在本环境不可达，实际来源见 source 计数；个股 qfq / 指数新浪替代，"
                    "抽样同日收盘与主库 bar_cache、quotes_daily 0 偏差。",
            "sources": prov,
        },
        "config": {
            "top_n": TOP_N, "forward_days": FWD, "min_lookback": MIN_LOOKBACK,
            "min_factors": MIN_FACTORS, "rebalance": "每月最后一个交易日",
            "universe": "history.db 全部 6 位数字 A 股（已剔除 #index 伪代码与非6位代码）",
            "benchmarks": ["000300.SH", "等权全市场"],
            "factors": list(FACTOR_NAMES),
            "note": "仅价格量能子策略；财务/估值/政策/行业无历史快照，未参与，不代表六维评分。",
        },
        "coverage": {
            "codes_loaded": total_universe,
            "rebalance_periods": len(periods),
            "missing_or_insufficient_per_period_total": total_missing_t,
            "truncated_forward": truncated,
            "abnormal_jumps_excluded": abnormal,
            "avg_turnover_proxy": round(sum(turnover_list) / len(turnover_list), 4)
                                  if turnover_list else None,
        },
        "periods": periods,
        "summary": summary,
    }


def main():
    res = run()
    OUT_JSON.parent.mkdir(exist_ok=True)
    OUT_JSON.write_text(json.dumps(res, ensure_ascii=False, indent=1), "utf-8")
    for k, v in res["summary"].items():
        print("%s: n=%s periods=%s hit=%s avg=%s exc=%s ic=%s mdd=%s pl=%s" % (
            k, v.get("n"), v.get("periods"), v.get("hit_rate"), v.get("avg_ret"),
            v.get("avg_excess"), v.get("ic"), v.get("mdd"), v.get("profit_loss_ratio")))
    print("已写 %s" % OUT_JSON)


if __name__ == "__main__":
    main()
