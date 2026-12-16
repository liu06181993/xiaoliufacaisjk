#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全市场日线缓存（v9.2 起）：把每只股票 / 每个板块指数的 3 年日线落一张表，重算只读本地。

表：db/stock.db · bar_cache(code TEXT PRIMARY KEY, period TEXT, src TEXT, fetched_at TEXT, n INT, bars TEXT)
  code：个股 6 位（600030）；板块指数用 `#` + 同花顺 clid（#886033）
  bars：紧凑 JSON [[date, open, high, low, close], ...] 升序，前复权优先（/01/），拿不到用不复权（/00/，src 标记 raw）
  fetched_at：抓取时刻（ISO）。有效期 1 个交易日：同日重跑直接复用，保证同输入同输出。

用法：
  python3 tools/bars_cache.py --all --workers 48        # 建/补缓存（股票 + 板块）
  python3 tools/bars_cache.py --stocks --workers 48
  python3 tools/bars_cache.py --boards
  python3 tools/bars_cache.py --report                  # 只统计覆盖率与缺口
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import importlib.util
import json
import pathlib
import sqlite3
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "db" / "stock.db"

spec = importlib.util.spec_from_file_location("cr", str(ROOT / "tools" / "core_rule.py"))
cr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cr)

YEARS = 3
print_lock = threading.Lock()
cnt = {"ok": 0, "raw": 0, "fail": 0, "skip": 0}


def ensure(con):
    con.execute("""create table if not exists bar_cache(
        code text primary key, period text, src text, fetched_at text, n integer, bars text)""")
    con.commit()


def fetch_one(key, years, period="01"):
    """key = 6 位代码 或 #clid。返回 (bars, src) —— bars 为 [[date,o,h,l,c],...]"""
    kind = "48" if key.startswith("#") else "hs"
    code = key[1:] if key.startswith("#") else key
    bars = {}
    for y in years:
        d = cr.parse_jsonp(cr.http_get(cr.THS.format(kind=kind, code=code, period=period, page=str(y))))
        if d:
            for b in cr.bars_from_payload(d):
                bars[b["date"]] = b
    d = cr.parse_jsonp(cr.http_get(cr.THS.format(kind=kind, code=code, period=period, page="last")))
    if d:
        for b in cr.bars_from_payload(d):
            bars[b["date"]] = b
    return [bars[k] for k in sorted(bars)]


def work(key, years, period="01", refresh_after=None):
    try:
        bars = fetch_one(key, years, period)
        src = "qfq"
        if len(bars) < 30 and period == "01":          # 前复权拿不到就退不复权，并标记
            bars = fetch_one(key, years, "00")
            src = "raw"
        if not bars:
            with print_lock:
                cnt["fail"] += 1
            return (key, None)
        with print_lock:
            cnt["ok" if src == "qfq" else "raw"] += 1
        return (key, (period, src, json.dumps(
            [[b["date"], b["open"], b["high"], b["low"], b["close"]] for b in bars],
            separators=(",", ":")), len(bars)))
    except Exception:
        with print_lock:
            cnt["fail"] += 1
        return (key, None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stocks", action="store_true")
    ap.add_argument("--boards", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--workers", type=int, default=48)
    ap.add_argument("--report", action="store_true")
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    con = sqlite3.connect(str(DB), timeout=120)
    ensure(con)

    stocks = [r[0].split(".")[0] for r in con.execute("select code from stocks order by code")]
    boards = []
    for r in con.execute("select ext from concepts where ext like '%clid%'"):
        try:
            c = (json.loads(r[0]) or {}).get("clid")
        except json.JSONDecodeError:
            c = None
        if c:
            boards.append("#" + str(c))

    if args.report or not (args.stocks or args.boards or args.all):
        have = {r[0] for r in con.execute("select code from bar_cache")}
        miss_s = [s for s in stocks if s not in have]
        miss_b = [b for b in boards if b not in have]
        print(f"bar_cache 共 {len(have)} 条；股票 {len(stocks)}（缺 {len(miss_s)}）、板块 {len(boards)}（缺 {len(miss_b)}）")
        if miss_s[:15]:
            print("缺股票样本：", miss_s[:15])
        if miss_b[:15]:
            print("缺板块样本：", miss_b[:15])
        return

    keys = []
    if args.all or args.stocks:
        keys += stocks
    if args.all or args.boards:
        keys += boards
    have = {r[0] for r in con.execute("select code from bar_cache")}
    todo = [k for k in keys if k not in have]
    if args.limit:
        todo = todo[:args.limit]
    print(f"待补 {len(todo)} 条（已有 {len(have)}）")

    today = dt.date.today()
    years = [str(today.year - i) for i in range(YEARS, -1, -1)]
    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = {ex.submit(work, k, years): k for k in todo}
        done = 0
        for f in cf.as_completed(futs):
            key, val = f.result()
            done += 1
            if val:
                period, src, bars, n = val
                con.execute("insert or replace into bar_cache(code,period,src,fetched_at,n,bars) "
                            "values(?,?,?,?,?,?)", (key, period, src, time.strftime("%Y-%m-%dT%H:%M:%S"), n, bars))
                if done % 500 == 0:
                    con.commit()
            if done % 500 == 0:
                print(f"  {done}/{len(todo)}  ok={cnt['ok']} raw={cnt['raw']} fail={cnt['fail']} "
                      f"{time.time()-t0:.0f}s", flush=True)
    con.commit()
    n = con.execute("select count(*) from bar_cache").fetchone()[0]
    print(f"完成：缓存 {n} 条，成功 {cnt['ok']} 前复权 / {cnt['raw']} 不复权，失败 {cnt['fail']}，"
          f"耗时 {time.time()-t0:.0f}s")


if __name__ == "__main__":
    main()
