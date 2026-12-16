#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""真实行业指数日线采集与入库（口径 2）。

背景：用户否决「成分股等权合成指数」。行业板块必须用权威发布的真实行业指数行情。
本脚本按 audit_rec/R2_行业指数映射表.csv（东财行业名 → 申万二级码 / 同花顺板块码），
优先取申万宏源研究官方日线，申万没有的用同花顺补，两源都没有的行业留空。

落地：
  - index_daily        真实指数日线，code 形如 801081.SI / 881155.THS
  - industry_index_map 东财行业名 → 指数代码 / 指数名 / 来源

只写这两张表，不动 industries / stock_industries / quotes_daily。
幂等：按 (date, code) 唯一，重复执行不新增。
"""
import argparse
import csv
import datetime as dt
import json
import pathlib
import sqlite3
import time

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
MAP_CSV = ROOT / "audit_rec" / "R2_行业指数映射表.csv"
CACHE = ROOT / "ingest" / "fin_supp" / "p2c_index"
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
KEEP_BARS = 130          # 够算 20 日涨幅 / 60 日回撤 / 20 日波动率
SW_URL = ("https://www.swsresearch.com/institute-sw/api/index_publish/trend/"
          "?swindexcode={code}&period=DAY")
THS_URL = "https://d.10jqka.com.cn/v4/line/bk_{code}/01/{year}.js"


def fetch_sw(code):
    """申万官方日线。返回 [{date, open, high, low, close, pct_chg}]，失败返回 None。"""
    try:
        r = requests.get(SW_URL.format(code=code), headers=UA, verify=False, timeout=90)
        if r.status_code != 200:
            return None, "HTTP %s" % r.status_code
        data = r.json().get("data")
        if not isinstance(data, list) or not data:
            return None, "data 为空"
        out = []
        for x in data:
            d = str(x.get("bargaindate") or "")[:10]
            c = x.get("closeindex")
            if not d or c is None:
                continue
            out.append({"date": d, "open": x.get("openindex"), "high": x.get("maxindex"),
                        "low": x.get("minindex"), "close": c,
                        "pct_chg": x.get("markup"), "volume": None, "amount": None})
        out.sort(key=lambda z: z["date"])
        return out, None
    except Exception as e:
        return None, "%s: %s" % (type(e).__name__, e)


def fetch_ths(code, years):
    """同花顺板块日线（按年取）。返回同构 list，失败返回 None。"""
    out, err = [], None
    for y in years:
        try:
            r = requests.get(THS_URL.format(code=code, year=y), headers=UA, timeout=60)
            if r.status_code != 200:
                err = "HTTP %s" % r.status_code
                continue
            txt = r.text
            lb = txt.find("(")
            rb = txt.rfind(")")
            if lb < 0 or rb <= lb:
                err = "响应非 JSONP"
                continue
            js = json.loads(txt[lb + 1:rb])
            rows = js.get("data") or ""
            if not rows:
                err = "data 为空"
                continue
            for line in str(rows).split(";"):
                p = line.split(",")
                if len(p) < 5:
                    continue
                d = p[0]
                if len(d) == 8:
                    d = "%s-%s-%s" % (d[:4], d[4:6], d[6:])
                try:
                    out.append({"date": d, "open": float(p[1]), "high": float(p[2]),
                                "low": float(p[3]), "close": float(p[4]),
                                "pct_chg": None, "volume": None, "amount": None})
                except ValueError:
                    continue
        except Exception as e:
            err = "%s: %s" % (type(e).__name__, e)
        time.sleep(0.3)
    if not out:
        return None, err or "无数据"
    out.sort(key=lambda z: z["date"])
    # pct_chg 官方未给，按收盘自算（仅用于展示，不参与打分）
    for i in range(1, len(out)):
        if out[i - 1]["close"]:
            out[i]["pct_chg"] = round(
                (out[i]["close"] / out[i - 1]["close"] - 1) * 100, 4)
    return out, None


def ensure_tables(con):
    con.execute("""CREATE TABLE IF NOT EXISTS industry_index_map(
        em_name   TEXT PRIMARY KEY,
        index_code TEXT,
        index_name TEXT,
        source     TEXT,
        updated_at TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS index_daily(
        date TEXT, code TEXT, name TEXT, open REAL, high REAL, low REAL, close REAL,
        volume REAL, amount REAL, pct_chg REAL, source_id INTEGER,
        fetched_at TEXT, verified INTEGER, PRIMARY KEY(date, code))""")
    con.commit()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--cutoff", default="2026-12-11")
    ap.add_argument("--sleep", type=float, default=0.4)
    a = ap.parse_args()

    rows = list(csv.DictReader(MAP_CSV.open(encoding="utf-8-sig")))
    CACHE.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(a.db, timeout=120)
    con.execute("PRAGMA busy_timeout=120000")
    ensure_tables(con)
    now = dt.datetime.now().isoformat(timespec="seconds")
    years = sorted({str(y) for y in range(int(a.cutoff[:4]) - 1, int(a.cutoff[:4]) + 1)})

    stat = {"sw": 0, "ths": 0, "gap": 0, "fail": 0}
    fails, inserted = [], 0
    for r in rows:
        em = (r.get("em") or "").strip()
        if not em:
            continue
        sw, ths = (r.get("sw_code") or "").strip(), (r.get("ths_code") or "").strip()
        if not sw and not ths:
            stat["gap"] += 1
            con.execute("INSERT OR REPLACE INTO industry_index_map"
                        "(em_name,index_code,index_name,source,updated_at) VALUES(?,?,?,?,?)",
                        (em, None, None, "GAP", now))
            continue
        bars, src, code, name = None, None, None, None
        if sw:
            bars, err = fetch_sw(sw)
            if bars:
                src, code, name = "SW", "%s.SI" % sw, (r.get("sw_name") or em).strip()
            else:
                fails.append((em, "SW %s" % sw, err))
        if not bars and ths:
            bars, err = fetch_ths(ths, years)
            if bars:
                src, code, name = "THS", "%s.THS" % ths, (r.get("ths_name") or em).strip()
            else:
                fails.append((em, "THS %s" % ths, err))
        if not bars:
            stat["fail"] += 1
            con.execute("INSERT OR REPLACE INTO industry_index_map"
                        "(em_name,index_code,index_name,source,updated_at) VALUES(?,?,?,?,?)",
                        (em, None, None, "FAIL", now))
            continue
        bars = [b for b in bars if b["date"] <= a.cutoff][-KEEP_BARS:]
        if len(bars) < 21:
            stat["fail"] += 1
            fails.append((em, code, "窗口不足 21 根（%d）" % len(bars)))
            con.execute("INSERT OR REPLACE INTO industry_index_map"
                        "(em_name,index_code,index_name,source,updated_at) VALUES(?,?,?,?,?)",
                        (em, None, None, "FAIL", now))
            continue
        stat[src.lower()] += 1
        con.execute("INSERT OR REPLACE INTO industry_index_map"
                    "(em_name,index_code,index_name,source,updated_at) VALUES(?,?,?,?,?)",
                    (em, code, name, src, now))
        (CACHE / ("%s.json" % code)).write_text(
            json.dumps({"em": em, "code": code, "name": name, "source": src, "bars": bars},
                       ensure_ascii=False), "utf-8")
        for b in bars:
            cur = con.execute("SELECT 1 FROM index_daily WHERE date=? AND code=?",
                              (b["date"], code)).fetchone()
            if cur:
                continue
            inserted += 1
            if a.dry_run:
                continue
            con.execute("INSERT INTO index_daily(date,code,name,open,high,low,close,"
                        "volume,amount,pct_chg,source_id,fetched_at,verified) "
                        "VALUES(?,?,?,?,?,?,?,?,?,?,NULL,?,1)",
                        (b["date"], code, name, b["open"], b["high"], b["low"], b["close"],
                         b["volume"], b["amount"], b["pct_chg"], now))
        if not a.dry_run:
            con.commit()
        time.sleep(a.sleep)

    if not a.dry_run:
        con.commit()
    (ROOT / "audit_rec" / "scratch_indindex").mkdir(parents=True, exist_ok=True)
    (ROOT / "audit_rec" / "scratch_indindex" / "p2c_load_fails.json").write_text(
        json.dumps(fails, ensure_ascii=False, indent=1), "utf-8")
    print("%s申万 %d / 同花顺 %d / 两源皆无 %d / 取数失败 %d；新增日线 %d 行；失败明细 %d 条"
          % ("[DRY-RUN] " if a.dry_run else "", stat["sw"], stat["ths"], stat["gap"],
             stat["fail"], inserted, len(fails)))
    con.close()


if __name__ == "__main__":
    main()
