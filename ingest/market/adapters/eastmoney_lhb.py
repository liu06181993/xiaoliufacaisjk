#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主源：东方财富 datacenter-web —— 龙虎榜明细 + 买卖前五营业部。

明细：RPT_DAILYBILLBOARD_DETAILSNEW（按 TRADE_DATE 过滤，禁止全量拉）。
席位：RPT_BILLBOARD_DAILYDETAILSBUY / RPT_BILLBOARD_DAILYDETAILSSELL。
  （实测按 TRADE_ID / SECURITY_CODE / SECUCODE 单票过滤均返回 None，
   故整日拉取后按 (SECUCODE, EXPLANATION) 分组归并；75 条明细全部匹配。）

口径：金额「元」；席位不可用时 buy_seats_json/sell_seats_json 置 NULL（禁止 [] 冒充）。
"""
import json
import time
import urllib.request
import urllib.error
import urllib.parse

from ..common import fnum, save_raw

ADAPTER = "eastmoney_lhb"
TARGET = "lhb"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
REFERER = "https://data.eastmoney.com/"
BASE = "https://datacenter-web.eastmoney.com/api/data/v1/get"


def _get(report, trade_date, page_size=500):
    """按 TRADE_DATE 整日拉取某 reportName 的全部页，返回 (rows, raw_pages_text)。"""
    rows = []
    raw_pages = []
    page = 1
    while True:
        flt = f"(TRADE_DATE='{trade_date}')"
        url = (f"{BASE}?reportName={report}&columns=ALL&pageSize={page_size}"
               f"&pageNumber={page}&sortColumns=TRADE_DATE&sortTypes=-1&filter="
               + urllib.parse.quote(flt))
        raw = None
        for attempt in (1, 2, 3):
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": UA, "Referer": REFERER})
                with urllib.request.urlopen(req, timeout=25) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                break
            except (urllib.error.URLError, TimeoutError, OSError) as e:
                if attempt == 3:
                    raise RuntimeError(f"{report} 第{page}页拉取失败: {e}")
                time.sleep(1.5 * attempt)
        raw_pages.append(raw)
        try:
            d = json.loads(raw)
        except json.JSONDecodeError:
            raise RuntimeError(f"{report} 第{page}页 JSON 解析失败")
        res = d.get("result")
        if not res:
            break
        rows.extend(res["data"])
        if page >= res["pages"]:
            break
        page += 1
        time.sleep(0.2)
    return rows, raw_pages


def fetch(trade_date, universe=None):
    """拉取明细与买卖席位。universe 仅用于 parse 阶段过滤，此处不使用。"""
    details, detail_raw = _get("RPT_DAILYBILLBOARD_DETAILSNEW", trade_date)
    buys, buy_raw = _get("RPT_BILLBOARD_DAILYDETAILSBUY", trade_date)
    sells, sell_raw = _get("RPT_BILLBOARD_DAILYDETAILSSELL", trade_date)
    save_raw(ADAPTER, trade_date, "details",
             json.dumps(details, ensure_ascii=False), ext="json")
    save_raw(ADAPTER, trade_date, "buy_seats",
             json.dumps(buys, ensure_ascii=False), ext="json")
    save_raw(ADAPTER, trade_date, "sell_seats",
             json.dumps(sells, ensure_ascii=False), ext="json")
    return {"details": details, "buys": buys, "sells": sells}


def _seat_list(rows, amt_key):
    grouped = {}
    for x in rows:
        key = (x.get("SECUCODE"), x.get("EXPLANATION"))
        grouped.setdefault(key, []).append({
            "name": x.get("OPERATEDEPT_NAME"),
            "amt": fnum(x.get(amt_key)),
            "side": amt_key.lower(),
        })
    return grouped


def parse(payload, trade_date, universe=None):
    buy_g = _seat_list(payload["buys"], "BUY")
    sell_g = _seat_list(payload["sells"], "SELL")
    rows = []
    skipped_non_universe = 0
    uni = set(universe or [])
    for d in payload["details"]:
        code = d.get("SECUCODE")
        if uni and code not in uni:
            skipped_non_universe += 1
            continue
        reason = d.get("EXPLANATION") or ""
        key = (code, reason)
        buy_seats = buy_g.get(key)
        sell_seats = sell_g.get(key)
        # NULL=明细未获取（未知）；'[]'=源头确认为空；禁止用 [] 冒充未知
        if buy_seats is None:
            buy_seats_json = None
        elif buy_seats == []:
            buy_seats_json = "[]"
        else:
            buy_seats_json = json.dumps(buy_seats, ensure_ascii=False)
        if sell_seats is None:
            sell_seats_json = None
        elif sell_seats == []:
            sell_seats_json = "[]"
        else:
            sell_seats_json = json.dumps(sell_seats, ensure_ascii=False)
        rows.append({
            "date": trade_date,
            "code": code,
            "name": d.get("SECURITY_NAME_ABBR"),
            "reason": reason,
            "buy_amt": fnum(d.get("BILLBOARD_BUY_AMT")),
            "sell_amt": fnum(d.get("BILLBOARD_SELL_AMT")),
            "net_amt": fnum(d.get("BILLBOARD_NET_AMT")),
            "buy_seats_json": buy_seats_json,
            "sell_seats_json": sell_seats_json,
            "pct_chg": fnum(d.get("CHANGE_RATE")),
            "turnover": fnum(d.get("TURNOVERRATE")),
        })
    parse.skipped_non_universe = skipped_non_universe
    return rows


def save(rows, con, source_id):
    inserted = 0
    failed = 0
    for r in rows:
        try:
            con.execute(
                "INSERT INTO lhb(date,code,name,reason,buy_amt,sell_amt,net_amt,"
                "buy_seats_json,sell_seats_json,pct_chg,turnover,source_id,"
                "fetched_at,verified) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(date,code,reason) DO UPDATE SET name=excluded.name,"
                "buy_amt=excluded.buy_amt,sell_amt=excluded.sell_amt,"
                "net_amt=excluded.net_amt,buy_seats_json=excluded.buy_seats_json,"
                "sell_seats_json=excluded.sell_seats_json,pct_chg=excluded.pct_chg,"
                "turnover=excluded.turnover,source_id=excluded.source_id,"
                "fetched_at=excluded.fetched_at,verified=excluded.verified",
                (r["date"], r["code"], r["name"], r["reason"], r["buy_amt"],
                 r["sell_amt"], r["net_amt"], r["buy_seats_json"],
                 r["sell_seats_json"], r["pct_chg"], r["turnover"], source_id,
                 r["fetched_at"], r["verified"]),
            )
            inserted += 1
        except Exception:
            failed += 1
    con.commit()
    return inserted, failed
