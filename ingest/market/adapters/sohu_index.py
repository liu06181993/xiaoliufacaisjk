#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第二源：搜狐行情 q.stock.sohu.com/hisHq —— 宽基指数快照（交叉校验用）。

字段顺序同个股：[日期,开盘,收盘,涨跌额,涨跌幅%,最低,最高,量,额(万元),'-']。
"""
import json
import time
import urllib.request
import urllib.error

from ..common import fnum, save_raw

ADAPTER = "sohu_index"
TARGET = "index_daily"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

# DB代码 -> 搜狐 zs_ 代码 -> 名称
INDEX_CODES = [
    ("000001.SH", "zs_000001", "上证指数"),
    ("399001.SZ", "zs_399001", "深证成指"),
    ("399006.SZ", "zs_399006", "创业板指"),
    ("000688.SH", "zs_000688", "科创50"),
    ("000300.SH", "zs_000300", "沪深300"),
    ("000905.SH", "zs_000905", "中证500"),
    ("000852.SH", "zs_000852", "中证1000"),
    ("899050.BJ", "zs_899050", "北证50"),
]


def fetch(trade_date, universe=None):
    ymd = trade_date.replace("-", "")
    codes = ",".join(s for _db, s, _n in INDEX_CODES)
    url = f"https://q.stock.sohu.com/hisHq?code={codes}&start={ymd}&end={ymd}"
    raw_json = None
    for attempt in (1, 2, 3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw_json = resp.read().decode("utf-8", errors="replace")
            break
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt == 3:
                raise RuntimeError(f"sohu_index 拉取失败: {e}")
            time.sleep(1.5 * attempt)
    save_raw(ADAPTER, trade_date, "index_snapshot", raw_json, ext="json")
    return {"raw": raw_json}


def parse(payload, trade_date):
    db_by_zs = {s: db for db, s, _n in INDEX_CODES}
    name_by_zs = {s: n for _db, s, n in INDEX_CODES}
    rows = []
    try:
        data = json.loads(payload["raw"])
    except json.JSONDecodeError:
        return rows
    for group in data:
        if group.get("status") != 0 or not group.get("hq"):
            continue
        hq = group["hq"][0]
        close = fnum(hq[2])
        if close is None:
            continue
        zs = group["code"]
        change = fnum(hq[3])
        prev_close = round(close - change, 4) if change is not None else None
        pct_raw = hq[4]
        if isinstance(pct_raw, str) and pct_raw.endswith("%"):
            pct_raw = pct_raw[:-1]
        rows.append({
            "date": trade_date,
            "code": db_by_zs.get(zs, zs),
            "name": name_by_zs.get(zs),
            "open": fnum(hq[1]),
            "high": fnum(hq[6]),
            "low": fnum(hq[5]),
            "close": close,
            "prev_close": prev_close,
            "volume": fnum(hq[7]),
            "amount": (fnum(hq[8]) or 0.0) * 10000.0,
            "pct_chg": fnum(pct_raw),
            "ts": None,
        })
    return rows


def save(rows, con, source_id):
    inserted = 0
    failed = 0
    for r in rows:
        try:
            con.execute(
                "INSERT INTO index_daily(date,code,name,open,high,low,close,volume,amount,"
                "pct_chg,source_id,fetched_at,verified) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(date,code) DO UPDATE SET name=excluded.name,open=excluded.open,"
                "high=excluded.high,low=excluded.low,close=excluded.close,volume=excluded.volume,"
                "amount=excluded.amount,pct_chg=excluded.pct_chg,source_id=excluded.source_id,"
                "fetched_at=excluded.fetched_at,verified=excluded.verified",
                (r["date"], r["code"], r["name"], r["open"], r["high"], r["low"],
                 r["close"], r["volume"], r["amount"], r["pct_chg"], source_id,
                 r["fetched_at"], r["verified"]),
            )
            inserted += 1
        except Exception:
            failed += 1
    con.commit()
    return inserted, failed
