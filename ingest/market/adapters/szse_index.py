#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第三源：深交所行情 api/market/ssjjhq/getHistoryData —— 深市指数（399001/399006）。

实测（2026-12-11，VM 直连，需 Referer: https://www.szse.cn/）：
  GET https://www.szse.cn/api/market/ssjjhq/getHistoryData?marketId=1&code=399006&cycleType=32
  返回 JSON：data.picupdata = [[日期, 开, 收, 低, 高, 涨跌额, 涨跌幅%, 量, 额(元)], ...]
  （beginTime/endTime 参数被忽略，返回近一年日线，客户端按日期过滤）
仅覆盖深市指数；000300.SH / 899050.BJ 无数据。
"""
import json
import time
import urllib.request
import urllib.error

from ..common import fnum, save_raw

ADAPTER = "szse_index"
TARGET = "index_daily"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
REFERER = "https://www.szse.cn/"

# DB代码 -> 深交所 code
INDEX_CODES = [
    ("399001.SZ", "399001", "深证成指"),
    ("399006.SZ", "399006", "创业板指"),
]


def fetch(trade_date, universe=None):
    """逐代码拉取近一年日线，原始 JSON 落盘；返回 {'by_code':{code: raw_text}}。"""
    by_code = {}
    for _db, code, _n in INDEX_CODES:
        url = (f"https://www.szse.cn/api/market/ssjjhq/getHistoryData?"
               f"marketId=1&code={code}&cycleType=32")
        raw = None
        for attempt in (1, 2, 3):
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": UA, "Referer": REFERER})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                break
            except (urllib.error.URLError, urllib.error.HTTPError,
                    TimeoutError, OSError) as e:
                if attempt == 3:
                    raw = None
                    break
                time.sleep(1.5 * attempt)
        if raw is not None:
            save_raw(ADAPTER, trade_date, code, raw, ext="json")
            by_code[code] = raw
        time.sleep(0.2)
    return {"by_code": by_code}


def parse(payload, trade_date):
    rows = []
    db_by_code = {c: db for db, c, _n in INDEX_CODES}
    name_by_code = {c: n for _db, c, n in INDEX_CODES}
    for code, raw in payload["by_code"].items():
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        pic = (data.get("data") or {}).get("picupdata") or []
        for r in pic:
            if r[0] != trade_date:
                continue
            close = fnum(r[2])
            if close is None:
                continue
            change = fnum(r[5])
            prev_close = round(close - change, 4) if change is not None else None
            rows.append({
                "date": trade_date,
                "code": db_by_code.get(code, code),
                "name": name_by_code.get(code),
                "open": fnum(r[1]),
                "high": fnum(r[4]),
                "low": fnum(r[3]),
                "close": close,
                "prev_close": prev_close,
                "volume": fnum(r[7]),
                "amount": fnum(r[8]),          # 已是元
                "pct_chg": fnum(r[6]),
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
