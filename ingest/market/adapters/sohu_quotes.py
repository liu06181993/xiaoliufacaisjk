#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第二源：搜狐行情 q.stock.sohu.com/hisHq —— 个股快照（仅 SH/SZ，无 BJ）。

接口实测（2026-12-10 夜）：
  GET https://q.stock.sohu.com/hisHq?code=cn_600000,cn_000001&start=20261210&end=20261210
  返回 JSON 数组，每组：{status, hq:[[日期,开盘,收盘,涨跌额,涨跌幅%,最低,最高,
    成交量(手),成交额(万元),换手率%,市盈率]], code}
  注意顺序：最低(第6)在最高(第7)之前，与腾讯相反；成交额万元 → 元 ×10000。
批量 100 只/请求。作为交叉校验第二源，单源覆盖行 verified=0。
"""
import json
import time
import urllib.request
import urllib.error
import urllib.parse

from ..common import fnum, save_raw

ADAPTER = "sohu_quotes"
TARGET = "quotes_daily"
BATCH = 100
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def fetch(trade_date, universe=None):
    """universe: [(code, name, market), ...]（SH/SZ）。返回 {'batches':[(page,json_str)],'universe'}。"""
    assert universe, "sohu_quotes.fetch 需要注入股票池 universe"
    ymd = trade_date.replace("-", "")
    groups = [universe[i:i + BATCH] for i in range(0, len(universe), BATCH)]
    batches = []
    failed_batches = []
    for idx, grp in enumerate(groups, 1):
        codes = ",".join("cn_" + c.split(".")[0] for c, _n, _m in grp)
        url = ("https://q.stock.sohu.com/hisHq?code=" + codes +
               f"&start={ymd}&end={ymd}")
        raw_json = None
        ok = False
        for attempt in (1, 2, 3, 4):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    raw_json = resp.read().decode("utf-8", errors="replace")
                ok = True
                break
            except (urllib.error.URLError, urllib.error.HTTPError,
                    TimeoutError, OSError) as e:
                if attempt == 4:
                    failed_batches.append(f"batch_{idx:03d}: {e}")
                    break
                time.sleep(2.0 * attempt)
        if ok:
            page = f"batch_{idx:03d}"
            save_raw(ADAPTER, trade_date, page, raw_json, ext="json")
            batches.append((page, raw_json))
        time.sleep(0.15)
    return {"batches": batches, "universe": universe, "failed_batches": failed_batches}


def parse(payload, trade_date):
    num2code = {c.split(".")[0]: c for c, _n, _m in payload["universe"]}
    rows = []
    for _page, raw_json in payload["batches"]:
        try:
            data = json.loads(raw_json)
        except json.JSONDecodeError:
            continue
        for group in data:
            if group.get("status") != 0 or not group.get("hq"):
                continue
            hq = group["hq"][0]
            # [日期,开盘,收盘,涨跌额,涨跌幅%,最低,最高,量(手),额(万元),换手%,PE]
            close = fnum(hq[2])
            if close is None:
                continue
            num = group["code"].replace("cn_", "")
            code = num2code.get(num)
            if code is None:
                continue
            change = fnum(hq[3])
            prev_close = None
            if change is not None:
                prev_close = round(close - change, 4)
            pct_raw = hq[4]
            if isinstance(pct_raw, str) and pct_raw.endswith("%"):
                pct_raw = pct_raw[:-1]
            rows.append({
                "date": trade_date,
                "code": code,
                "name": None,
                "open": fnum(hq[1]),
                "high": fnum(hq[6]),
                "low": fnum(hq[5]),
                "close": close,
                "prev_close": prev_close,
                "volume": fnum(hq[7]),
                "amount": (fnum(hq[8]) or 0.0) * 10000.0,   # 万元 → 元
                "turnover": fnum(hq[9]),
                "pct_chg": fnum(pct_raw),
                "pe_ttm": fnum(hq[10]) if len(hq) > 10 else None,
                "dividend_yield": None,
                "ts": None,
            })
    return rows


def save(rows, con, source_id):
    inserted = 0
    failed = 0
    for r in rows:
        try:
            con.execute(
                "INSERT INTO quotes_daily(date,code,open,high,low,close,volume,amount,"
                "turnover,pct_chg,pe_ttm,dividend_yield,total_mv,float_mv,mv_source,"
                "source_id,fetched_at,verified) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(date,code) DO UPDATE SET open=excluded.open,high=excluded.high,"
                "low=excluded.low,close=excluded.close,volume=excluded.volume,amount=excluded.amount,"
                "turnover=excluded.turnover,pct_chg=excluded.pct_chg,pe_ttm=excluded.pe_ttm,"
                "dividend_yield=excluded.dividend_yield,total_mv=excluded.total_mv,"
                "float_mv=excluded.float_mv,mv_source=excluded.mv_source,"
                "source_id=excluded.source_id,"
                "fetched_at=excluded.fetched_at,verified=excluded.verified",
                (r["date"], r["code"], r["open"], r["high"], r["low"], r["close"],
                 r["volume"], r["amount"], r["turnover"], r["pct_chg"], r["pe_ttm"],
                 r["dividend_yield"], r.get("total_mv"), r.get("float_mv"),
                 r.get("mv_source"), source_id, r["fetched_at"], r["verified"]),
            )
            inserted += 1
        except Exception:
            failed += 1
    con.commit()
    return inserted, failed
