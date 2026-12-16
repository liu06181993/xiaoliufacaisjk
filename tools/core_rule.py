#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""核心标记规则 trend_top v2（用户 2026-12-11 第二次定稿：允许回溯历史区间）。

规则（照用户原文写死）：
  1. 「一次上涨区间」= 从一个 close >= MA20 的起点（前一日 close < MA20）开始，到下一个
     close < MA20 的前一日结束的一段 maximal run；run 内收盘天然从未跌破 MA20。
  2. 区间涨幅 = close_end / close_start - 1，> 20% 为合格。
  3. 优先取「仍在进行中且合格」的区间（end == 最新交易日）；若当前区间不合格或当前处于跌破
     状态，则向前回溯，取最近一个合格区间（end 为其历史结束日）。
  4. 回溯深度：全部可得日线，上限 3 年；3 年内找不到合格区间记 none_no_rally_3y，不无限翻。
  5. 排名窗口 = 该区间的 start~end（不是 start~今天），个股区间涨幅同口径。
  6. 档位（成分股数用库内 stock_concepts 该 cid 的 is_active=1 有效关联数）：
     > 100 → 前 10；50 < n ≤ 100 → 前 5；n ≤ 50 → 前 3。
  7. 复权：优先前复权（d.10jqka /01/）；拿不到前复权用不复权（/00/）+ 东财分红送转判定，
     区间内除权除息则标 adj_needed 并剔除。剔除：终点缺 close_end（停牌）、覆盖 < 80%、
     OHLC 脏数据或单日 |涨跌| > 50%。ST 不剔除。

落库（--dry 时全部跳过）：
  concepts.core_rule / rally_start / rally_end / rally_gain / rally_days / rally_active /
  rally_ended_days_ago / rally_ma20_ok / core_computed_at
  stock_concepts.core_rank / core_rule / rally_gain / rally_start / rally_end / adj_needed
  core_runs(run_date, concepts_total, rally_concepts, core_total, excluded_adj, excluded_short, errors)
  ★ 不覆盖 stock_concepts.strength（旧「同花顺龙头」保留为次标签 ths_leader）。

用法：
  python3 tools/core_rule.py --dry --limit 20
  python3 tools/core_rule.py --dry --concept 液冷 --concept 白酒概念
  python3 tools/core_rule.py --workers 10            # 全量重算并写库
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import json
import os
import pathlib
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "db" / "stock.db"
RAW_ROOT = ROOT / "ingest" / "raw" / "core"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
REFERER = "https://d.10jqka.com.cn/"
THS = "https://d.10jqka.com.cn/v6/line/{kind}_{code}/{period}/{page}.js"
EM_BONUS = ("https://datacenter-web.eastmoney.com/api/data/v1/get?"
            "reportName=RPT_SHAREBONUS_DET&columns=SECURITY_CODE,EX_DIVIDEND_DATE,IMPL_PLAN_PROFILE"
            "&pageSize=50&filter=(SECURITY_CODE%3D%22{code}%22)")
SINA_KLINE = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
              "CN_MarketData.getKLineData?symbol={sym}&scale=240&datalen={n}")

MA_WIN = 20
MIN_GAIN = 0.20
COVER_MIN = 0.80
DIRTY_JUMP = 0.50
LOOKBACK_YEARS = 3

_lock = threading.Lock()
_cache = {}
REQ = [0, 0.0]          # 请求计数 / 累计耗时，用于逐个概念打点


# ---------------------------------------------------------------- 日线缓存（v9.2）
# 全市场日线由 tools/bars_cache.py 预抓进 db/stock.db 的 bar_cache；重算只读本地，
# CORE_CACHE_ONLY=1 时完全不联网（保证同输入同输出、跑两次结果一致）。
CACHE_ONLY = os.environ.get("CORE_CACHE_ONLY") == "1"
_tls = threading.local()
_bar_memo = {}
SRC_OF = {}          # 缓存里该股是不是不复权（raw）
GAPS = []


def _db():
    con = getattr(_tls, "con", None)
    if con is None:
        con = sqlite3.connect(str(DB), timeout=60)
        _tls.con = con
    return con


def cache_bars(key):
    """key：'600030'（个股）或 '#886033'（板块）。返回 [{date,open,high,low,close}]，升序。"""
    mk = ("b", key)
    with _lock:
        if mk in _bar_memo:
            return _bar_memo[mk]
    row = _db().execute("select bars, src from bar_cache where code=?", (key,)).fetchone()
    if row and row[1]:
        SRC_OF[key] = row[1]
    out = []
    if row and row[0]:
        try:
            out = [{"date": b[0], "open": float(b[1]), "high": float(b[2]),
                    "low": float(b[3]), "close": float(b[4])} for b in json.loads(row[0])]
        except (json.JSONDecodeError, ValueError, IndexError):
            out = []
    elif CACHE_ONLY:
        GAPS.append(key)
    with _lock:
        if len(_bar_memo) > 700:
            _bar_memo.clear()
        _bar_memo[mk] = out
    return out


# ---------------------------------------------------------------- 网络
def http_get(url, tries=3, timeout=25):
    REQ[0] += 1
    last = None
    for i in range(1, tries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": REFERER})
            _t0 = time.time()
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read().decode("utf-8", errors="replace")
                REQ[1] += time.time() - _t0
                return body
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, OSError) as e:
            last = e
            time.sleep(0.5 * i)
    return f"__ERR__{type(last).__name__}: {last}"


def parse_jsonp(text):
    if not text or text.startswith("__ERR__"):
        return None
    m = re.search(r"\((\{.*\})\)\s*;?\s*$", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(1))
    except json.JSONDecodeError:
        return None


def bars_from_payload(d):
    out = []
    for seg in (d.get("data") or "").split(";"):
        seg = seg.strip()
        if not seg:
            continue
        p = seg.split(",")
        if len(p) < 5:
            continue
        try:
            out.append({"date": p[0], "open": float(p[1]), "high": float(p[2]),
                        "low": float(p[3]), "close": float(p[4])})
        except ValueError:
            continue
    return out


def load_bars(kind, code, period="01", need_from=None, years_back=0):
    """日线（升序）。last.js 给最近 140 根；按 last.js 里的 year 计数补齐任何未覆盖的年份文件。

    注意：last.js 只给 140 根，可能从年中开始（如 20260520），若只往前翻年份会留下
    「当年 1 月—140 根起点」的空洞，导致区间内 close 序列跳变被误判成脏数据。
    """
    key = ("bars", kind, code, period, need_from, years_back)
    with _lock:
        if key in _cache:
            return _cache[key]
    if kind == "48":
        cb = cache_bars("#" + str(code))
        if cb:
            with _lock:
                _cache[key] = cb
            return cb
        if CACHE_ONLY:
            with _lock:
                _cache[key] = []
            return []
    bars = {}
    d = parse_jsonp(http_get(THS.format(kind=kind, code=code, period=period, page="last")))
    if not d:
        with _lock:
            _cache[key] = []
        return []
    for b in bars_from_payload(d):
        bars[b["date"]] = b
    latest = max(bars)
    target = None
    if years_back:
        y, m, dd = int(latest[:4]), int(latest[4:6]), int(latest[6:8])
        target = (dt.date(y, m, dd) - dt.timedelta(days=365 * years_back + 40)).strftime("%Y%m%d")
    if need_from and (target is None or need_from < target):
        target = need_from
    yearmap = {int(k): v for k, v in (d.get("year") or {}).items()}
    if target:
        for y in range(int(latest[:4]), int(target[:4]) - 1, -1):
            exp = yearmap.get(y)
            got = sum(1 for k in bars if k[:4] == str(y))
            if exp and got >= exp:
                continue
            dy = parse_jsonp(http_get(THS.format(kind=kind, code=code, period=period, page=str(y))))
            if dy:
                for b in bars_from_payload(dy):
                    bars[b["date"]] = b
    out = [bars[k] for k in sorted(bars)]
    with _lock:
        _cache[key] = out
    return out


_ycache = {}          # (code, 年, 复权) → 该年日线；同一只股票在不同概念里只取一次


def _year_bars(code6, y, period):
    key = ("y", code6, str(y), period)
    with _lock:
        if key in _ycache:
            return _ycache[key]
    d = parse_jsonp(http_get(THS.format(kind="hs", code=code6, period=period, page=str(y))))
    bars = bars_from_payload(d) if d else []
    with _lock:
        if len(_ycache) > 20000:
            for k in list(_ycache)[:8000]:
                _ycache.pop(k, None)
        _ycache[key] = bars
    return bars


def _last_bars(code6, period):
    key = ("last", code6, period)
    with _lock:
        if key in _ycache:
            return _ycache[key]
    d = parse_jsonp(http_get(THS.format(kind="hs", code=code6, period=period, page="last")))
    bars = bars_from_payload(d) if d else []
    with _lock:
        _ycache[key] = bars
    return bars


def load_stock_bars(code6, start, end, period="01"):
    """个股区间日线：按年取一次并按年缓存（同一只股票跨概念复用），
    区间终点没被年份文件覆盖时再补一次 last.js（同样缓存）。"""
    key = ("sb", code6, start, end, period)
    with _lock:
        if key in _cache:
            return _cache[key]
    cb = cache_bars(code6)
    if cb:
        out = [b for b in cb if start <= b["date"] <= end]
        if out:
            with _lock:
                _cache[key] = out
            return out
    if CACHE_ONLY:
        with _lock:
            _cache[key] = []
        return []
    bars = {}
    for y in range(int(start[:4]), int(end[:4]) + 1):
        for b in _year_bars(code6, y, period):
            bars[b["date"]] = b
    if end not in bars:
        for b in _last_bars(code6, period):
            bars[b["date"]] = b
    out = [bars[k] for k in sorted(bars)]
    with _lock:
        _cache[key] = out
        if len(_cache) > 8000:       # 防止长跑吃内存（4GB 容器会被 OOM 杀）
            for k in list(_cache)[:3000]:
                _cache.pop(k, None)
    return out


def sina_bars(code6, n=200):
    sym = ("sh" if code6.startswith(("6", "9")) else "sz") + code6
    t = http_get(SINA_KLINE.format(sym=sym, n=n))
    if not t or t.startswith("__ERR__"):
        return []
    try:
        rows = json.loads(t)
    except json.JSONDecodeError:
        return []
    if not isinstance(rows, list):   # 新浪无此数据时返回 null
        return []
    out = []
    for r in rows:
        try:
            out.append({"date": r["day"].replace("-", ""), "open": float(r["open"]),
                        "high": float(r["high"]), "low": float(r["low"]),
                        "close": float(r["close"])})
        except (KeyError, ValueError):
            continue
    return out


def em_exdiv_in_window(code6, start, end):
    t = http_get(EM_BONUS.format(code=code6))
    d = parse_jsonp(t) if t else None
    if not d:
        return None
    for r in ((d.get("result") or {}).get("data")) or []:
        ex = (r.get("EX_DIVIDEND_DATE") or "")[:10].replace("-", "")
        if ex and start <= ex <= end:
            return True
    return False


# ---------------------------------------------------------------- 判定
def ma20_series(bars):
    out, s = [], 0.0
    for i, b in enumerate(bars):
        s += b["close"]
        if i >= MA_WIN:
            s -= bars[i - MA_WIN]["close"]
        out.append(s / MA_WIN if i >= MA_WIN - 1 else None)
    return out


def find_runs(bars):
    """maximal run：连续满足 close >= MA20（且 MA20 可得）的交易日段。返回 [(a,b)] 索引。"""
    ma = ma20_series(bars)
    runs, a = [], None
    for i in range(len(bars)):
        ok = ma[i] is not None and bars[i]["close"] >= ma[i]
        if ok and a is None:
            a = i
        elif not ok and a is not None:
            runs.append((a, i - 1))
            a = None
    if a is not None:
        runs.append((a, len(bars) - 1))
    return runs, ma


def pick_rally(bars):
    """按用户规则选区间：优先进行中且合格；否则回溯最近一个合格（3 年内）。"""
    if len(bars) < MA_WIN + 1:
        return {"ok": False, "reason": "ma20_insufficient", "bars": len(bars)}
    runs, ma = find_runs(bars)
    if not runs:
        return {"ok": False, "reason": "never_above_ma20", "bars": len(bars)}
    last_i = len(bars) - 1
    y, m, dd = int(bars[last_i]["date"][:4]), int(bars[last_i]["date"][4:6]), int(bars[last_i]["date"][6:8])
    boundary = (dt.date(y, m, dd) - dt.timedelta(days=365 * LOOKBACK_YEARS)).strftime("%Y%m%d")
    cand = []
    for a, b in runs:
        cand.append({"a": a, "b": b, "gain": bars[b]["close"] / bars[a]["close"] - 1,
                     "start": bars[a]["date"], "end": bars[b]["date"], "days": b - a + 1})
    qualified = [c for c in cand if c["gain"] > MIN_GAIN and c["end"] >= boundary]
    best_recent = max(cand, key=lambda c: c["gain"])
    if not qualified:
        return {"ok": False, "reason": "none_no_rally_3y", "boundary": boundary,
                "last_run_gain": cand[-1]["gain"], "best_gain": best_recent["gain"],
                "best": {"start": best_recent["start"], "end": best_recent["end"]},
                "last_close": bars[last_i]["close"], "last_ma20": ma[last_i],
                "runs_total": len(cand)}
    active = [c for c in qualified if c["b"] == last_i]
    pick = active[0] if active else max(qualified, key=lambda c: c["b"])
    return {
        "ok": True, "start": pick["start"], "end": pick["end"],
        "start_close": bars[pick["a"]]["close"], "end_close": bars[pick["b"]]["close"],
        "gain": pick["gain"], "days": pick["days"], "ma20_ok": True,
        "active": 1 if pick["b"] == last_i else 0,
        "ended_days_ago": last_i - pick["b"],
        "last_close": bars[last_i]["close"], "last_ma20": ma[last_i],
        "runs_total": len(cand), "qualified_total": len(qualified),
    }


def tier_n(n):
    if n > 100:
        return 10
    if n > 50:
        return 5
    return 3


def stock_rally(code, window, start, end):
    """个股区间涨幅。code 为库内代码（600519.SH），window = 区间内交易日（升序）。"""
    key = ("stk", code, start, end)
    with _lock:
        if key in _cache:
            return dict(_cache[key])
    res = {"code": code, "gain": None, "cover": None, "adj": "qfq", "p0": None, "p1": None,
           "adj_needed": False, "dirty": False, "reason": None}
    code6 = code.split(".")[0]
    bars = load_stock_bars(code6, start, end, "01")
    if not bars and not CACHE_ONLY:
        bars = load_stock_bars(code6, start, end, "00")
        res["adj"] = "raw"
    if not bars and not CACHE_ONLY:
        bars = sina_bars(code6, n=max(200, len(window) + 40))
        res["adj"] = "raw_sina"
    if not bars:
        res["reason"] = "no_bars"
        with _lock:
            _cache[key] = dict(res)
        return res
    idx = {b["date"]: b for b in bars}
    if res["adj"] == "qfq" and SRC_OF.get(code6) == "raw":
        res["adj"] = "raw"          # 缓存里这只拿的是不复权，需判除权
    if res["adj"] != "qfq":
        hit = True if CACHE_ONLY else em_exdiv_in_window(code6, start, end)
        if hit:
            res["adj_needed"] = True
            res["reason"] = "adj_needed"
            with _lock:
                _cache[key] = dict(res)
            return res
    present = [d for d in window if d in idx]
    res["cover"] = len(present) / len(window) if window else 0.0
    b0, b1 = idx.get(start), idx.get(end)
    if not b0 or not b1:
        res["reason"] = "no_start_bar" if not b0 else "no_end_bar"
        with _lock:
            _cache[key] = dict(res)
        return res
    res["gain"] = b1["close"] / b0["close"] - 1
    res["p0"], res["p1"] = b0["close"], b1["close"]
    prev = None
    for d in present:
        b = idx[d]
        if b["high"] < b["low"] or b["high"] < max(b["open"], b["close"]) or \
           b["low"] > min(b["open"], b["close"]) or b["close"] <= 0:
            res["dirty"], res["reason"] = True, "dirty_ohlc"
            with _lock:
                _cache[key] = dict(res)
            return res
        if prev and abs(b["close"] / prev - 1) > DIRTY_JUMP:
            res["dirty"], res["reason"] = True, "dirty_jump"
            with _lock:
                _cache[key] = dict(res)
            return res
        prev = b["close"]
    if res["cover"] < COVER_MIN:
        res["reason"] = "short_coverage"
    with _lock:
        _cache[key] = dict(res)
    return res


# ---------------------------------------------------------------- 落库
CONCEPT_COLS = {
    "core_rule": "TEXT", "rally_start": "TEXT", "rally_end": "TEXT", "rally_gain": "REAL",
    "rally_days": "INTEGER", "rally_active": "INTEGER", "rally_ended_days_ago": "INTEGER",
    "rally_ma20_ok": "INTEGER", "core_computed_at": "TEXT",
}
SC_COLS = {
    "core_rank": "INTEGER", "core_rule": "TEXT", "rally_gain": "REAL",
    "rally_start": "TEXT", "rally_end": "TEXT", "adj_needed": "INTEGER",
    "rally_p0": "REAL", "rally_p1": "REAL",
}


def ensure_schema(con):
    have = {r[1] for r in con.execute("pragma table_info(concepts)")}
    for k, t in CONCEPT_COLS.items():
        if k not in have:
            con.execute(f"alter table concepts add column {k} {t}")
    have = {r[1] for r in con.execute("pragma table_info(stock_concepts)")}
    for k, t in SC_COLS.items():
        if k not in have:
            con.execute(f"alter table stock_concepts add column {k} {t}")
    con.execute("""create table if not exists core_runs(
        id integer primary key autoincrement, run_date text not null, rule text not null,
        concepts_total integer, rally_active integer, rally_historical integer, rally_none integer,
        core_total integer, overlap_old integer, old_total integer,
        excluded_adj integer, excluded_short integer, excluded_dirty integer, errors integer,
        elapsed_sec real, report_path text, created_at text default current_timestamp)""")
    con.commit()


# ---------------------------------------------------------------- 主流程
def _flush(item):
    try:
        with open(ITEMS_JSONL, "a", encoding="utf-8") as f:
            f.write(json.dumps(item, ensure_ascii=False) + "\n")
    except (OSError, NameError):
        pass


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="只算不写库")
    ap.add_argument("--limit", type=int, default=0, help="按 cid 升序只取前 N 个概念")
    ap.add_argument("--concept", action="append", default=[], help="概念名或 id，可重复")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--date", default=time.strftime("%Y-%m-%d"))
    ap.add_argument("--shard", default="", help="并行分片 i/n：只算第 i 份（从 0 计），报告名带后缀")
    ap.add_argument("--no-write", action="store_true", help="只出报告不写库（并行分片时用）")
    ap.add_argument("--resume", action="store_true", help="续跑：跳过 items_*.jsonl 里已完成的概念")
    args = ap.parse_args()

    con = sqlite3.connect(str(DB), timeout=60)
    con.row_factory = sqlite3.Row
    if not args.dry:
        ensure_schema(con)
    concepts = [dict(r) for r in con.execute("select id,name,source_id,ext from concepts order by id")]
    members = {}
    for r in con.execute("select cid,code from stock_concepts where is_active=1"):
        members.setdefault(r["cid"], []).append(r["code"])
    names = {r["code"]: r["name"] for r in con.execute("select code,name from stocks")}
    old_core = {}
    for r in con.execute("""select sc.cid, sc.code from stock_concepts sc
                            join sources s on s.id=sc.source_id
                            where sc.strength='核心' and sc.is_active=1
                              and s.title like '%同花顺 F10%'"""):
        old_core.setdefault(r["cid"], []).append(r["code"])

    sel = concepts
    if args.concept:
        want = set(args.concept)
        sel = [c for c in concepts if c["name"] in want or str(c["id"]) in want]
    elif args.limit:
        def eligible(c):
            e = json.loads(c["ext"]) if c["ext"] else {}
            return bool(e.get("clid")) and bool(members.get(c["id"]))
        pool = [c for c in concepts if eligible(c)]
        sel = pool[:args.limit]
        print(f"--limit {args.limit}：可判定概念池 {len(pool)} 个，按 cid 升序取前 {len(sel)} 个")
    if args.shard:
        i, n = [int(x) for x in args.shard.split("/")]
        pool = [c for c in concepts
                if (json.loads(c["ext"]) if c["ext"] else {}).get("clid") and members.get(c["id"])]
        pool += [c for c in concepts if c not in pool]
        sel = [c for k, c in enumerate(pool) if k % n == i]
        print(f"--shard {i}/{n}：{len(pool)} 个概念中取 {len(sel)} 个")

    OUTDIR = RAW_ROOT / args.date
    OUTDIR.mkdir(parents=True, exist_ok=True)
    global ITEMS_JSONL
    ITEMS_JSONL = str(OUTDIR / (f"items_part{args.shard.split('/')[0]}.jsonl"
                                if args.shard else "items_all.jsonl"))
    done_ids = set()
    if args.resume:
        try:
            for ln in open(ITEMS_JSONL, encoding="utf-8"):
                ln = ln.strip()
                if ln:
                    done_ids.add(json.loads(ln)["id"])
        except OSError:
            pass
        sel = [c for c in sel if c["id"] not in done_ids]
        print(f"--resume：已完成 {len(done_ids)} 个，本次剩 {len(sel)} 个")
    else:
        open(ITEMS_JSONL, "w").close()
    stats = {"rally_active": 0, "rally_hist": 0, "none": 0, "core_total": 0,
             "excluded_adj": 0, "excluded_short": 0, "excluded_dirty": 0, "errors": 0,
             "tiers": {}, "depth": {}, "reasons": {}, "overlap": 0, "old_total": 0}
    report = {"run_date": args.date, "rule": "trend_top", "mode": "dry" if args.dry else "write",
              "concepts_total": len(sel), "items": []}
    t0 = time.time()

    for c in sel:
        _t_concept, _r0 = time.time(), REQ[0]
        ext = json.loads(c["ext"]) if c["ext"] else {}
        clid = ext.get("clid")
        codes = sorted(set(members.get(c["id"], [])))
        n_mem = len(codes)
        item = {"id": c["id"], "name": c["name"], "clid": clid, "members": n_mem,
                "tier_n": tier_n(n_mem) if n_mem else 0, "core_rule": "none", "reason": None}
        if not clid:
            item["reason"] = "no_index"
            stats["none"] += 1
            stats["reasons"]["no_index"] = stats["reasons"].get("no_index", 0) + 1
            report["items"].append(item)
            _flush(item)
            continue
        if not n_mem:
            item["reason"] = "no_members"
            stats["none"] += 1
            stats["reasons"]["no_members"] = stats["reasons"].get("no_members", 0) + 1
            report["items"].append(item)
            _flush(item)
            continue
        bars = load_bars("48", clid, "01", years_back=LOOKBACK_YEARS)
        if not bars:
            item["reason"] = "no_index_data"
            stats["errors"] += 1
            stats["none"] += 1
            stats["reasons"]["no_index_data"] = stats["reasons"].get("no_index_data", 0) + 1
            report["items"].append(item)
            _flush(item)
            continue
        j = pick_rally(bars)
        item["rally"] = {k: j.get(k) for k in ("start", "end", "start_close", "end_close", "gain", "days",
                                              "ma20_ok", "active", "ended_days_ago",
                                              "last_close", "last_ma20", "runs_total", "qualified_total",
                                              "boundary", "best", "best_gain", "last_run_gain", "bars")}
        if not j.get("ok"):
            item["reason"] = j.get("reason")
            stats["none"] += 1
            stats["reasons"][j.get("reason")] = stats["reasons"].get(j.get("reason"), 0) + 1
            report["items"].append(item)
            _flush(item)
            continue

        start, end = j["start"], j["end"]
        window = [b["date"] for b in bars if start <= b["date"] <= end]
        item["core_rule"] = "trend_top"
        item["rally_active"] = j["active"]
        item["rally_ended_days_ago"] = j["ended_days_ago"]
        if j["active"]:
            stats["rally_active"] += 1
        else:
            stats["rally_hist"] += 1
            stats["depth"][start[:4]] = stats["depth"].get(start[:4], 0) + 1
        stats["tiers"][str(item["tier_n"])] = stats["tiers"].get(str(item["tier_n"]), 0) + 1

        def _safe(code, _w=window, _s=start, _e=end):
            try:
                return stock_rally(code, _w, _s, _e)
            except Exception as e:      # 单只股票异常不得拖垮整个分片
                return {"code": code, "gain": None, "cover": 0.0, "adj": None,
                        "adj_needed": False, "dirty": False,
                        "reason": "exc_" + type(e).__name__}
        with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
            results = list(ex.map(_safe, codes))
        ok, ex_adj, ex_short, ex_dirty, other = [], [], [], [], []
        for r in results:
            if r["adj_needed"]:
                ex_adj.append(r)
            elif r["dirty"]:
                ex_dirty.append(r)
            elif r["reason"] in ("short_coverage", "no_start_bar", "no_end_bar", "no_bars"):
                ex_short.append(r)
            elif r["reason"]:
                other.append(r)
            else:
                ok.append(r)
        ok.sort(key=lambda r: -r["gain"])
        core = ok[:item["tier_n"]]
        item["core"] = [{"rank": i + 1, "code": r["code"], "name": names.get(r["code"], ""),
                         "gain": r["gain"], "p0": r.get("p0"), "p1": r.get("p1"),
                         "cover": round(r["cover"], 4), "adj": r["adj"]}
                        for i, r in enumerate(core)]
        item["ranked_total"] = len(ok)
        item["excluded"] = {"adj_needed": len(ex_adj), "short": len(ex_short),
                            "dirty": len(ex_dirty), "other": len(other)}
        if ex_adj:
            item["excluded_adj_list"] = [{"code": r["code"], "name": names.get(r["code"], ""),
                                          "adj": r["adj"]} for r in ex_adj]
        old = old_core.get(c["id"], [])
        newc = [x["code"] for x in item["core"]]
        item["old_core"] = [{"code": cd, "name": names.get(cd, "")} for cd in old]
        item["overlap"] = sorted(set(old) & set(newc))
        item["new_only"] = [{"code": cd, "name": names.get(cd, ""),
                             "gain": next((x["gain"] for x in item["core"] if x["code"] == cd), None)}
                            for cd in newc if cd not in set(old)]
        item["old_only"] = [{"code": cd, "name": names.get(cd, "")} for cd in old if cd not in set(newc)]
        stats["core_total"] += len(core)
        stats["overlap"] += len(item["overlap"])
        stats["old_total"] += len(old)
        stats["excluded_adj"] += len(ex_adj)
        stats["excluded_short"] += len(ex_short)
        stats["excluded_dirty"] += len(ex_dirty)
        stats["errors"] += len(other)
        report["items"].append(item)
        _flush(item)
        flag = "进行中" if j["active"] else f"历史({j['ended_days_ago']}日前结束)"
        print(f"[{c['id']:>3}] {c['name']:<16} {start}~{end} {j['gain']*100:+.1f}% {j['days']:>3}日 "
              f"{flag} 成分{n_mem:>4} 前{item['tier_n']:>2} → 核心{len(core):>2}"
              f"（可排名{len(ok)} 剔{len(ex_adj)}/{len(ex_short)}/{len(ex_dirty)}）"
              f" {time.time()-_t_concept:.0f}s/{REQ[0]-_r0}req", flush=True)

    report["stats"] = stats
    report["elapsed_sec"] = round(time.time() - t0, 1)
    out_dir = RAW_ROOT / args.date
    out_dir.mkdir(parents=True, exist_ok=True)
    mode = "dry" if args.dry else "write"
    tag = ("_" + args.shard.replace("/", "of")) if args.shard else ""
    out = out_dir / f"core_rule_{mode}{tag}.json"
    out.write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")

    if not args.dry and not args.no_write:
        now = time.strftime("%Y-%m-%d %H:%M:%S")
        cur = con.cursor()
        cur.execute("begin")
        cur.execute("""update concepts set core_rule='none', rally_start=NULL, rally_end=NULL,
                       rally_gain=NULL, rally_days=NULL, rally_active=NULL,
                       rally_ended_days_ago=NULL, rally_ma20_ok=NULL, core_computed_at=?""", (now,))
        cur.execute("""update stock_concepts set core_rank=NULL, core_rule=NULL, rally_gain=NULL,
                       rally_start=NULL, rally_end=NULL, adj_needed=NULL, rally_p0=NULL, rally_p1=NULL
                       where core_rule='trend_top' or core_rank is not null""")
        for item in report["items"]:
            j = item.get("rally") or {}
            cur.execute("""update concepts set core_rule=?, rally_start=?, rally_end=?, rally_gain=?,
                           rally_days=?, rally_active=?, rally_ended_days_ago=?, rally_ma20_ok=?
                           where id=?""",
                        (item["core_rule"], j.get("start"), j.get("end"), j.get("gain"),
                         j.get("days"), item.get("rally_active"), item.get("rally_ended_days_ago"),
                         1 if item["core_rule"] == "trend_top" else None, item["id"]))
            for x in item.get("core", []):
                cur.execute("""update stock_concepts set core_rank=?, core_rule='trend_top',
                               rally_gain=?, rally_start=?, rally_end=?, adj_needed=0,
                               rally_p0=?, rally_p1=?
                               where cid=? and code=? and is_active=1""",
                            (x["rank"], x["gain"], j.get("start"), j.get("end"),
                             x.get("p0"), x.get("p1"), item["id"], x["code"]))
            for x in item.get("excluded_adj_list", []):
                cur.execute("""update stock_concepts set adj_needed=1, rally_start=?, rally_end=?
                               where cid=? and code=? and is_active=1""",
                            (j.get("start"), j.get("end"), item["id"], x["code"]))
        cur.execute("""insert into core_runs(run_date, rule, concepts_total, rally_active,
                       rally_historical, rally_none, core_total, overlap_old, old_total,
                       excluded_adj, excluded_short, excluded_dirty, errors, elapsed_sec, report_path)
                       values(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (args.date, "trend_top", len(sel), stats["rally_active"], stats["rally_hist"],
                     stats["none"], stats["core_total"], stats["overlap"], stats["old_total"],
                     stats["excluded_adj"], stats["excluded_short"], stats["excluded_dirty"],
                     stats["errors"], report["elapsed_sec"], str(out)))
        con.commit()
        print("已写库：concepts / stock_concepts / core_runs")
    con.close()

    print(f"\n概念 {len(sel)}：进行中 {stats['rally_active']} / 历史回溯 {stats['rally_hist']} / "
          f"无核心 {stats['none']}（原因 {stats['reasons']}）；档位 {stats['tiers']}；"
          f"核心 {stats['core_total']} 条；与旧龙头重合 {stats['overlap']}/{stats['old_total']}；"
          f"剔除 复权{stats['excluded_adj']} 停牌覆盖{stats['excluded_short']} 脏数据{stats['excluded_dirty']}；"
          f"错误 {stats['errors']}；耗时 {report['elapsed_sec']}s")
    print(f"报告：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
