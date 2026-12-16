#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主源：腾讯行情 qt.gtimg.cn —— 主要宽基指数快照。

字段位与个股同源（~ 分割）：
  3=收盘 4=昨收 5=今开 6=成交量(手) 32=涨跌幅% 33=最高 34=最低 37=成交额(万元→元)
"""
import time
import urllib.request
import urllib.error

from ..common import fnum, save_raw

ADAPTER = "tencent_index"
TARGET = "index_daily"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def _amount_yuan(f):
    if len(f) > 35:
        parts = f[35].split("/")
        if len(parts) >= 3:
            v = fnum(parts[2])
            if v is not None:
                return v
    return (fnum(f[37]) or 0.0) * 10000.0

# DB代码 -> 腾讯前缀代码
INDEX_CODES = [
    ("000001.SH", "sh000001", "上证指数"),
    ("399001.SZ", "sz399001", "深证成指"),
    ("399006.SZ", "sz399006", "创业板指"),
    ("000688.SH", "sh000688", "科创50"),
    ("000300.SH", "sh000300", "沪深300"),
    ("000905.SH", "sh000905", "中证500"),
    ("000852.SH", "sh000852", "中证1000"),
    ("899050.BJ", "bj899050", "北证50"),
]


def fetch(trade_date, universe=None):
    url = "https://qt.gtimg.cn/q=" + ",".join(t for _db, t, _n in INDEX_CODES)
    raw_text = None
    for attempt in (1, 2, 3):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA})
            with urllib.request.urlopen(req, timeout=20) as resp:
                raw_text = resp.read().decode("gbk", errors="replace")
            break
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            if attempt == 3:
                raise RuntimeError(f"tencent_index 拉取失败: {e}")
            time.sleep(1.5 * attempt)
    save_raw(ADAPTER, trade_date, "index_snapshot", raw_text, ext="txt")
    return {"raw": raw_text}


def parse(payload, trade_date):
    rows = []
    text = payload["raw"]
    name_by_prefix = {t: n for _db, t, n in INDEX_CODES}
    db_by_prefix = {t: db for db, t, _n in INDEX_CODES}
    for line in text.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        body = line.split("=", 1)[1].strip().strip(";").strip('"')
        f = body.split("~")
        if len(f) < 38:
            continue
        prefix = line.split("=", 1)[0].strip().replace("v_", "")
        close = fnum(f[3])
        if close is None:
            continue
        rows.append({
            "date": trade_date,
            "code": db_by_prefix.get(prefix, prefix),
            "name": name_by_prefix.get(prefix),
            "open": fnum(f[5]),
            "high": fnum(f[33]),
            "low": fnum(f[34]),
            "close": close,
            "prev_close": fnum(f[4]),
            "volume": fnum(f[6]),
            "amount": _amount_yuan(f),
            "pct_chg": fnum(f[32]),
            "ts": f[30],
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
