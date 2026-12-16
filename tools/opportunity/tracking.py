#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 历史跟踪（v2 · 四道门全开）。

纪律：
  - 只读历史条目（rec_items / rec_evidence），绝不改写原始评分、原始证据、原始理由。
  - 不用推荐日之后的信息倒推当时的理由：跟踪只记录「结果」，不改「理由」。
  - 同一 (item_id, as_of_date, horizon_days) 只有一行；重复运行不翻倍。

v2 相对 v1 的四处改动（P0-3）：
  1. **同日可重算**：不再 `if run_date >= as_of: continue`。推荐当日也会落行，
     状态为「未到期」；当日重跑幂等——已有终态行（兑现/未兑现/失效）不再改写，
     只有「未到期 / 缺行情」行在拿到新数据后升级，且不新增行。
  2. **T+N 行情多源**：个股 bar_cache(qfq) → quotes_daily 多日序列；板块走
     index_daily 的真实行业指数（申万 801xxx.SI）。取不到就显式记「缺行情」。
  3. **行业分支**：ref_type='industry' 以前直接 return None 被静默丢弃，现按
     industry_code → industry_index_map → index_daily 取真实指数日线。
  4. **基准落库**：基准不再只活在 collected 内存里。`persist_index_history()`
     把采集到的宽基日线写进 index_history 表，`bench_code/bench_ret` 一并落
     rec_tracking；取不到基准时 ret_rel 为 NULL 而不是 0。
"""
import json

from . import db as D

HORIZONS = (1, 5, 10, 20, 60)   # v3：MA60 规则生效后必须同时看 T+60

ST_UNMATURED = "未到期"      # 周期没走满
ST_NO_DATA = "缺行情"        # 行情源里根本没有可用日线

# 基准优先级：沪深300 → 中证500 → 上证综指
BENCH_PRIORITY = ("000300.SH", "000905.SH", "000001.SH")

# 新浪代码 → 规范代码
_SINA2CANON = {
    "sh000001": "000001.SH", "sz399001": "399001.SZ", "sz399006": "399006.SZ",
    "sh000688": "000688.SH", "sh000300": "000300.SH", "sh000905": "000905.SH",
    "sh000852": "000852.SH", "bj899050": "899050.BJ",
}


# ---------------------------------------------------------------------------
# 基准：落库 + 读取
# ---------------------------------------------------------------------------
def to_canonical(sym):
    s = str(sym).strip()
    if s in _SINA2CANON:
        return _SINA2CANON[s]
    if "." in s:
        return s
    low = s.lower()
    if low.startswith(("sh", "sz", "bj")) and len(low) >= 8:
        return _SINA2CANON.get(low, s)
    return s


def _f(x):
    try:
        return None if x is None or x == "" else float(x)
    except Exception:
        return None


def persist_index_history(con, collected, run_date=None, batch_id=None):
    """把 collected['index_history'] 落进 index_history 表（幂等）。

    表是基准与大盘复盘的事实来源：App 端与跟踪器都从这里读，不再依赖内存对象。
    返回写入行数（新增或更新）。
    """
    hist = (collected or {}).get("index_history") or {}
    if not isinstance(hist, dict):
        return 0
    try:                              # 旧库（schema<15）没有该表：跳过，不阻断跟踪
        con.execute("SELECT 1 FROM index_history LIMIT 1")
    except Exception:
        return 0
    n = 0
    for sym, bars in hist.items():
        code = to_canonical(sym)
        if not code or not isinstance(bars, list):
            continue
        for b in bars:
            if not isinstance(b, dict):
                continue
            d = str(b.get("date") or "")[:10]
            close = _f(b.get("close"))
            if not d or close is None:
                continue
            cur = con.execute(
                "INSERT INTO index_history(code,date,open,high,low,close,volume,amount,adj,"
                "fetched_at,verified) VALUES(?,?,?,?,?,?,?,?,'none',"
                "datetime('now','localtime'),0) "
                "ON CONFLICT(code,date) DO UPDATE SET close=excluded.close, adj='none', "
                "fetched_at=excluded.fetched_at",
                (code, d, _f(b.get("open")), _f(b.get("high")), _f(b.get("low")), close,
                 _f(b.get("volume")), _f(b.get("amount"))))
            n += cur.rowcount or 0
    if n and batch_id is not None:
        D.log_change(con, "index_history", "batch", "upsert", "rows", None, n,
                     "基准/宽基日线落库（run_date=%s）" % (run_date or "?"), batch_id=batch_id)
    return n


def _bench(con, collected=None):
    """返回 (bench_code, bars)。先查库，再退内存（兼容旧调用与测试）。"""
    try:
        for code in BENCH_PRIORITY:
            rows = con.execute(
                "SELECT date, close FROM index_history WHERE code=? AND close IS NOT NULL "
                "ORDER BY date", (code,)).fetchall()
            if len(rows) >= 2:
                return code, [{"date": str(r[0]), "close": float(r[1])} for r in rows]
    except Exception:
        pass                          # 旧库无 index_history：退内存
    hist = (collected or {}).get("index_history") or {}
    for code in BENCH_PRIORITY:
        for sym, bars in hist.items():
            if to_canonical(sym) != code or not isinstance(bars, list):
                continue
            out = [{"date": str(b.get("date"))[:10], "close": float(b["close"])}
                   for b in bars if isinstance(b, dict) and b.get("close") is not None]
            if len(out) >= 2:
                return code, sorted(out, key=lambda x: x["date"])
    return None, None


# ---------------------------------------------------------------------------
# 行情：按 ref_type 分派（三类都覆盖）
# ---------------------------------------------------------------------------
def _stock_bars(con, code):
    """个股日线：bar_cache(qfq) 优先，其次 quotes_daily 多日序列。"""
    code6 = str(code)[:6]
    row = con.execute("SELECT bars, src FROM bar_cache WHERE code=?", (code6,)).fetchone()
    if row and row["bars"]:
        try:
            bars = json.loads(row["bars"])
        except Exception:
            bars = None
        if bars:
            from .research import d2s
            out = [{"date": d2s(x[0]), "close": x[4]}
                   for x in bars if len(x) >= 5 and x[4] is not None]
            if len(out) >= 2:
                return out, "bar_cache:%s" % (row["src"] or "?")
    rows = con.execute(
        "SELECT date, close FROM quotes_daily WHERE code=? AND close IS NOT NULL "
        "ORDER BY date", (code6,)).fetchall()
    if len(rows) >= 2:
        return ([{"date": str(r[0]), "close": float(r[1])} for r in rows], "quotes_daily")
    return None, None


def _sector_bars(con, industry_code=None, industry_id=None):
    """行业日线：industry_code → industry_index_map → index_daily 真实指数。"""
    idx_code = None
    if industry_code:
        r = con.execute("SELECT index_code FROM industry_index_map WHERE node_code=?",
                        (str(industry_code),)).fetchone()
        idx_code = r[0] if r else None
    if not idx_code and industry_id is not None:
        r = con.execute(
            "SELECT index_code FROM industry_index_map WHERE node_code="
            "(SELECT code FROM industries WHERE id=?)", (industry_id,)).fetchone()
        idx_code = r[0] if r else None
    if not idx_code:
        return None, None
    rows = con.execute(
        "SELECT date, close FROM index_daily WHERE code=? AND close IS NOT NULL ORDER BY date",
        (idx_code,)).fetchall()
    if len(rows) < 2:
        return None, None
    return ([{"date": str(r[0]), "close": float(r[1])} for r in rows],
            "index_daily:%s" % idx_code)


def _concept_bars(con, cid):
    row = con.execute("SELECT ext FROM concepts WHERE id=?", (cid,)).fetchone()
    if not row or not row["ext"]:
        return None, None
    try:
        clid = (json.loads(row["ext"]) or {}).get("clid")
    except Exception:
        clid = None
    if not clid:
        return None, None
    b = con.execute("SELECT bars, src FROM bar_cache WHERE code=?", ("#%s" % clid,)).fetchone()
    if not b or not b["bars"]:
        return None, None
    try:
        bars = json.loads(b["bars"])
    except Exception:
        return None, None
    from .research import d2s
    out = [{"date": d2s(x[0]), "close": x[4]} for x in bars if len(x) >= 5 and x[4] is not None]
    return (out, "bar_cache:#%s" % clid) if len(out) >= 2 else (None, None)


def _bars_for(con, item):
    """返回 (bars, price_source)。三类 ref_type 都是实分支，不再静默丢弃。"""
    rt = item.get("ref_type")
    if rt == "stock":
        return _stock_bars(con, item.get("ref_id"))
    if rt == "concept":
        try:
            return _concept_bars(con, int(item["ref_id"]))
        except Exception:
            return None, None
    if rt == "industry":
        return _sector_bars(con, item.get("industry_code"), item.get("industry_id"))
    return None, None


# ---------------------------------------------------------------------------
# 统计
# ---------------------------------------------------------------------------
def _slice(bars, start_date, end_date):
    return [b for b in bars if start_date <= b["date"] <= end_date]


def _ret(bars):
    if not bars or len(bars) < 2:
        return None
    try:
        return round(bars[-1]["close"] / bars[0]["close"] - 1, 4)
    except Exception:
        return None


def _mdd(bars):
    if not bars:
        return None
    peak = bars[0]["close"]
    worst = 0.0
    for b in bars:
        c = b["close"]
        if c > peak:
            peak = c
        if peak:
            dd = c / peak - 1
            if dd < worst:
                worst = dd
    return round(worst, 4)


def ma60_state(cfg, bars, end_date):
    """v3：跌破 MA60 只在两种情况下算「逻辑失效候选」。

    返回 dict(ma60, close, drop, consec, broken, note)。
      · broken＝(收盘 < MA60 且跌幅 > drop_below_ma60_pct) 或 (连续 N 日收于 MA60 下方)
      · 单日跌破或跌幅 ≤ 5% → broken=False，只给 risk note，收益照常评估
    """
    rule = (cfg or {}).get("logic_broken") or {}
    if not rule.get("enabled", True):
        return {"broken": False, "note": None}
    closes = [(b["date"], b["close"]) for b in bars if b["date"] <= end_date]
    if len(closes) < 60:
        return {"broken": False, "note": None}
    tail = [c for _, c in closes[-60:]]
    ma60 = sum(tail) / len(tail)
    close = closes[-1][1]
    drop = close / ma60 - 1 if ma60 else None
    # 连续收于 MA60 下方的天数（用滚动 60 日均值逐日判定，最后 N 日）
    consec = 0
    for i in range(len(closes) - 1, max(59, len(closes) - 10) - 1, -1):
        win = [c for _, c in closes[i - 59:i + 1]]
        if len(win) < 60:
            break
        if closes[i][1] < sum(win) / len(win):
            consec += 1
        else:
            break
    thr_drop = float(rule.get("drop_below_ma60_pct", 0.05))
    need_days = int(rule.get("consecutive_days", 3))
    by_drop = drop is not None and drop < -thr_drop
    by_days = consec >= need_days
    note = "MA60=%.2f，收盘=%.2f，幅度 %+.2f%%，连续低于 MA60 %d 日" % (
        ma60, close, (drop or 0) * 100, consec)
    return {"ma60": ma60, "close": close, "drop": drop, "consec": consec,
            "broken": bool(by_drop or by_days), "by_drop": by_drop, "by_days": by_days,
            "note": note}


def _trading_days_after(bars, start_date, n):
    idx = [i for i, b in enumerate(bars) if b["date"] >= start_date]
    if not idx or len(bars) - idx[0] < n + 1:
        return None
    return bars[idx[0] + n]["date"]


# ---------------------------------------------------------------------------
# 写行：同日重算幂等（终态行不改写，未到期/缺行情行可升级）
# ---------------------------------------------------------------------------
_TERMINAL = ("兑现", "未兑现", "失效")


def _upsert(con, item_id, as_of, horizon, payload):
    """返回 'insert' / 'upgrade' / None。"""
    old = con.execute(
        "SELECT id, logic_status, ret_abs, ret_rel, max_drawdown, price_source "
        "FROM rec_tracking WHERE item_id=? AND as_of_date=? AND horizon_days=?",
        (item_id, as_of, horizon)).fetchone()
    if old is None:
        con.execute(
            "INSERT INTO rec_tracking(item_id,as_of_date,horizon_days,ret_abs,ret_rel,"
            "max_drawdown,logic_status,fail_reason,data_quality,score_reasonable,source_id,"
            "created_at,start_price,end_price,bench_code,bench_ret,excess_ret,price_source,"
            "adj_flag,review_note) VALUES(?,?,?,?,?,?,?,?,?,?,NULL,?,?,?,?,?,?,?,?,?)",
            (item_id, as_of, horizon, payload["ret_abs"], payload["ret_rel"],
             payload["max_drawdown"], payload["logic_status"], payload["fail_reason"],
             payload["data_quality"], payload["score_reasonable"], D.now(),
             payload["start_price"], payload["end_price"], payload["bench_code"],
             payload["bench_ret"], payload["ret_rel"], payload["price_source"],
             payload["adj_flag"], payload.get("review_note")))
        return "insert"
    if old["logic_status"] in _TERMINAL:
        return None                       # 终态行：重算不改写
    same = (old["logic_status"] == payload["logic_status"]
            and old["ret_abs"] == payload["ret_abs"]
            and old["ret_rel"] == payload["ret_rel"]
            and old["price_source"] == payload["price_source"])
    if same:
        return None                       # 完全一致：幂等，不产生写
    con.execute(
        "UPDATE rec_tracking SET ret_abs=?, ret_rel=?, max_drawdown=?, logic_status=?, "
        "fail_reason=?, data_quality=?, score_reasonable=?, start_price=?, end_price=?, "
        "bench_code=?, bench_ret=?, excess_ret=?, price_source=?, review_note=? WHERE id=?",
        (payload["ret_abs"], payload["ret_rel"], payload["max_drawdown"],
         payload["logic_status"], payload["fail_reason"], payload["data_quality"],
         payload["score_reasonable"], payload["start_price"], payload["end_price"],
         payload["bench_code"], payload["bench_ret"], payload["ret_rel"],
         payload["price_source"], payload.get("review_note"), old["id"]))
    return "upgrade"


def _data_quality(con, item_id):
    ev = con.execute(
        "SELECT evidence_level, credibility, COUNT(*) n FROM rec_evidence "
        "WHERE item_id=? GROUP BY evidence_level, credibility", (item_id,)).fetchall()
    a = sum(r["n"] for r in ev if r["credibility"] == "A")
    b = sum(r["n"] for r in ev if r["credibility"] == "B")
    c = sum(r["n"] for r in ev if r["credibility"] == "C")
    return "A" if a >= max(1, b + c) else ("B" if b else "C")


def update(con, run_date, collected, batch_id=None, max_items=200, persist_bench=True, cfg=None):
    """给历史推荐写跟踪行。返回 (写入行数, 明细)。

    写入行数 = 新增 + 「未到期/缺行情」行升级；终态行不改写、不计数，
    因此同一 run_date 反复调用第二次起恒为 0（幂等）。
    """
    if cfg is None:
        try:
            from . import config as _C
            cfg = _C.load()
        except Exception:
            cfg = {}
    if persist_bench:
        persist_index_history(con, collected, run_date=run_date, batch_id=batch_id)
    bench_code, bench = _bench(con, collected)

    rows = con.execute(
        "SELECT i.id,i.kind,i.ref_type,i.ref_id,i.name,i.status,i.score_total,i.confidence,"
        "i.created_at,i.industry_code,i.industry_id,r.run_date FROM rec_items i "
        "JOIN rec_runs r ON r.id=i.run_id "
        "WHERE i.status IN ('recommended','watch','risk') ORDER BY i.id DESC LIMIT ?",
        (max_items,)).fetchall()

    written, detail = 0, []
    for it in rows:
        rec_date = str(it["run_date"])
        if rec_date > run_date:
            continue                     # 未来批次（理论上不会出现）
        bars, src = _bars_for(con, dict(it))
        dq = _data_quality(con, it["id"])
        for h in HORIZONS:
            payload = {"logic_status": ST_NO_DATA, "ret_abs": None, "ret_rel": None,
                       "max_drawdown": None,
                       "fail_reason": "行情源无可用日线（ref_type=%s）" % (it["ref_type"] or "?"),
                       "data_quality": dq, "score_reasonable": "待评估",
                       "start_price": None, "end_price": None,
                       "bench_code": bench_code, "bench_ret": None,
                       "price_source": src,
                       "adj_flag": ("qfq" if (src or "").startswith("bar_cache") else "none")}
            if not bars:
                k = _upsert(con, it["id"], run_date, h, payload)
                if k:
                    written += 1
                    detail.append({"item_id": it["id"], "kind": it["kind"], "horizon_days": h,
                                   "logic_status": ST_NO_DATA, "price_source": src,
                                   "action": k})
                continue

            end = _trading_days_after(bars, rec_date, h)
            if not end or end > run_date:
                payload.update({
                    "logic_status": ST_UNMATURED,
                    "fail_reason": "推荐日 %s 起第 %d 个交易日尚未走完（末根 %s）"
                                   % (rec_date, h, bars[-1]["date"])})
                k = _upsert(con, it["id"], run_date, h, payload)
                if k:
                    written += 1
                    detail.append({"item_id": it["id"], "kind": it["kind"], "horizon_days": h,
                                   "logic_status": ST_UNMATURED, "price_source": src,
                                   "action": k})
                continue

            win = _slice(bars, rec_date, end)
            ret_abs = _ret(win)
            bwin = _slice(bench, rec_date, end) if bench else []
            bench_ret = _ret(bwin) if bwin else None
            ret_rel = (round(ret_abs - bench_ret, 4)
                       if (ret_abs is not None and bench_ret is not None) else None)
            mdd = _mdd(win)
            last_close = (win[-1]["close"] if win else None)
            _ma = ma60_state(cfg, bars, end)
            broke = bool(_ma.get("broken"))
            if broke:
                logic = "失效"
                fail = "逻辑失效候选：%s（触发条件：%s）" % (
                    _ma["note"], "跌幅超阈值" if _ma.get("by_drop") else "连续低于 MA60")
            elif ret_rel is None:
                logic = "待观察"
                fail = "无基准区间收益（bench=%s），仅记绝对收益" % (bench_code or "缺")
            elif ret_rel > 0:
                logic, fail = "兑现", None
            else:
                logic = "未兑现"
                fail = "区间相对基准 %+.2f%%，未跑赢" % (ret_rel * 100)
            score_ok = {"待观察": "待评估", "兑现": "评分与结果一致"}.get(logic,
                                                                     "评分偏高（未兑现）")
            payload.update({"logic_status": logic, "ret_abs": ret_abs, "ret_rel": ret_rel,
                            "max_drawdown": mdd, "fail_reason": fail,
                            "review_note": (None if broke else
                                            ("MA60 风险提示（不改逻辑状态）：%s" % _ma["note"]
                                             if _ma.get("note") else None)),
                            "score_reasonable": score_ok,
                            "start_price": (win[0]["close"] if win else None),
                            "end_price": last_close, "bench_ret": bench_ret})
            k = _upsert(con, it["id"], run_date, h, payload)
            if k:
                written += 1
                D.log_change(con, "rec_tracking", "%s/%s/%s" % (it["id"], run_date, h),
                             "create" if k == "insert" else "update", "logic_status",
                             None, logic, "item=%s horizon=%s src=%s" % (it["id"], h, src),
                             batch_id=batch_id)
                detail.append({"item_id": it["id"], "as_of_date": run_date, "horizon_days": h,
                               "ret_abs": ret_abs, "ret_rel": ret_rel, "max_drawdown": mdd,
                               "logic_status": logic, "fail_reason": fail,
                               "data_quality": dq, "score_reasonable": score_ok,
                               "bench_code": bench_code, "bench_ret": bench_ret,
                               "price_source": src, "action": k})
    return written, detail
