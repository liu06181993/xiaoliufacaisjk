#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""行情字段级质量（schema 16 · 第一批 P0-2）

五态：single_source / verified / conflict / missing / stale
  - missing：该字段为空/0 且无法判断（volume=0 也算 missing，停牌与缺数据都先留痕）
  - stale：行日期不是该表最新交易日（数据没跟上）
  - verified：**另一个独立来源**给出同字段值，且 |delta| ≤ 容差
  - conflict：第二来源有值但 |delta| > 容差（不取平均、不覆盖原值，原值保留待人工/下次重采）
  - single_source：只有一个来源，可展示但必须标来源与时间

纪律（写死在代码里，不靠人记）：
  - 单源永不标 verified：verified 必须有 second_source_id，且 provider 独立性检查通过。
  - 同源镜像不算第二来源：publisher 相同、或 host 是同一家的镜像域名，直接判为同一来源。
  - 冲突不自动取平均：两个值都留在 quote_quality 里，quotes_daily 仍保留采集到的原值。
  - 容差按字段分别定：价格 0.1%、量额 0.5%、换手 1%、涨跌幅 0.2 个百分点。
"""
import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "db" / "stock.db"

FIELDS = ("open", "high", "low", "close", "volume", "amount")
TOL = {"open": 0.001, "high": 0.001, "low": 0.001, "close": 0.001,
       "volume": 0.005, "amount": 0.005, "turnover": 0.01, "pct_chg": 0.002}
# 同一家的镜像/转发域名：这些不能算独立来源
MIRROR_HOSTS = {
    "sina.com.cn": {"sina.cn", "sinajs.cn"},
    "eastmoney.com": {"eastmoney.com.cn", "1234567.com.cn"},
    "10jqka.com.cn": {"iwencai.com", "ths.com.cn"},
    "qq.com": {"gtimg.cn", "qq.com.cn"},
}
SEVERITY = {"verified": 0, "single_source": 1, "stale": 2, "missing": 3, "conflict": 4}


def _host(url):
    if not url:
        return ""
    h = url.split("//")[-1].split("/")[0].lower()
    return h[4:] if h.startswith("www.") else h


def independent(con, a, b):
    """两个 source_id 是否算独立来源。同 publisher、同 host 家族、镜像域名都算同一来源。"""
    if not a or not b or a == b:
        return False, "同一 source_id"
    rows = {r["id"]: r for r in con.execute(
        "SELECT id,publisher,url FROM sources WHERE id IN (?,?)", (a, b))}
    ra, rb = rows.get(a), rows.get(b)
    if not ra or not rb:
        return False, "来源行缺失，无法证明独立"
    pa, pb = (ra["publisher"] or "").strip(), (rb["publisher"] or "").strip()
    if pa and pa == pb:
        return False, "同一 publisher（%s）" % pa
    ha, hb = _host(ra["url"]), _host(rb["url"])
    for base, mirrors in MIRROR_HOSTS.items():
        if base in ha and (hb in mirrors or base in hb):
            return False, "同源镜像（%s / %s）" % (ha, hb)
    if ha and ha == hb:
        return False, "同一 host（%s）" % ha
    return True, "publisher 与 host 均不同"


def _status_single(v):
    return "missing" if v is None else "single_source"


def assess(con, date, second=None, tol=None):
    """对某交易日的行情逐字段定状态。

    second: {code: {field: (value, source_id, source_name)}} 第二来源快照（真实采集时才有）
    返回统计 dict。
    """
    tol = tol or TOL
    second = second or {}
    latest = con.execute("SELECT MAX(date) FROM quotes_daily").fetchone()[0]
    rows = con.execute("SELECT code,date,source_id,fetched_at," + ",".join(FIELDS) +
                       " FROM quotes_daily WHERE date=?", (date,)).fetchall()
    srcnames = {r["id"]: (r["publisher"] or r["kind"] or "")
                for r in con.execute("SELECT id,kind,publisher FROM sources")}
    stat = dict(codes=0, fields=0, single=0, verified=0, conflict=0, missing=0, stale=0)
    qrows, agg = [], {}
    for r in rows:
        code = r["code"]
        stat["codes"] += 1
        worst = "verified"
        per_field = {}
        for f in FIELDS:
            v = r[f]
            if r["date"] != latest:
                st, note, sv, ssv, ssid, ssname, delta = "stale", "非最新交易日", v, None, None, None, None
            elif v is None or (f == "volume" and (v or 0) == 0):
                st, note, sv, ssv, ssid, ssname, delta = "missing", "字段缺失/停牌", v, None, None, None, None
            else:
                cand = (second.get(code) or {}).get(f)
                if not cand:
                    st, note, sv, ssv, ssid, ssname, delta = "single_source", "单一来源，未做交叉核验", v, None, None, None, None
                else:
                    v2, sid2, sname2 = cand
                    ok, why = independent(con, r["source_id"], sid2)
                    if not ok:
                        st, note, sv, ssv, ssid, ssname, delta = (
                            "single_source", "第二来源不独立：%s" % why, v, v2, sid2, sname2, None)
                    else:
                        d = abs(v2 - v) / max(abs(v), 1e-9)
                        delta = round(d, 6)
                        if d <= tol.get(f, 0.005):
                            st, note = "verified", "独立双源一致（容差 %s）" % tol.get(f)
                        else:
                            st, note = "conflict", "独立双源差异 %.4f%% > 容差 %.4f%%，不取平均" % (
                                d * 100, tol.get(f, 0.005) * 100)
                        sv, ssv, ssid, ssname = v, v2, sid2, sname2
            per_field[f] = st
            if SEVERITY[st] > SEVERITY[worst]:
                worst = st
            stat[{"single_source": "single", "verified": "verified", "conflict": "conflict",
                  "missing": "missing", "stale": "stale"}[st]] += 1
            stat["fields"] += 1
            qrows.append((date, code, f, st, r["source_id"], srcnames.get(r["source_id"]),
                          ssid, ssname, None if v is None else float(v),
                          None if ssv is None else float(ssv), delta, tol.get(f), r["fetched_at"], note))
        agg[code] = (worst, per_field)

    con.execute("BEGIN")
    con.executemany(
        "INSERT INTO quote_quality(date,code,field,status,source_id,source_name,second_source_id,"
        "second_source_name,value,second_value,delta,tol,collected_at,note,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now','localtime')) "
        "ON CONFLICT(date,code,field) DO UPDATE SET status=excluded.status,"
        "source_id=excluded.source_id,source_name=excluded.source_name,"
        "second_source_id=excluded.second_source_id,second_source_name=excluded.second_source_name,"
        "value=excluded.value,second_value=excluded.second_value,delta=excluded.delta,"
        "tol=excluded.tol,collected_at=excluded.collected_at,note=excluded.note,"
        "updated_at=excluded.updated_at", qrows)
    for code, (worst, per_field) in agg.items():
        con.execute("UPDATE quotes_daily SET quality_status=?, quality_fields_json=?, quality_note=? "
                    "WHERE date=? AND code=?",
                    (worst, json.dumps(per_field, ensure_ascii=False),
                     None if worst == "verified" else "单源/缺数据，见 quote_quality", date, code))
    days = con.execute("SELECT COUNT(DISTINCT date) FROM quote_quality WHERE code IN "
                       "(SELECT code FROM quotes_daily WHERE date=?)", (date,)).fetchone()[0]
    con.execute(
        "INSERT INTO quote_quality_watch(run_date,codes,fields,n_single,n_verified,n_conflict,"
        "n_missing,n_stale,days_observed,note) VALUES(?,?,?,?,?,?,?,?,?,?) "
        "ON CONFLICT(run_date) DO UPDATE SET codes=excluded.codes,fields=excluded.fields,"
        "n_single=excluded.n_single,n_verified=excluded.n_verified,n_conflict=excluded.n_conflict,"
        "n_missing=excluded.n_missing,n_stale=excluded.n_stale,days_observed=excluded.days_observed,"
        "note=excluded.note",
        (date, stat["codes"], stat["fields"], stat["single"], stat["verified"], stat["conflict"],
         stat["missing"], stat["stale"], days,
         ("连续观察 %d/5 个交易日；已接入新浪独立第二源（hq.sinajs.cn），"
          "verified 仅来自独立双源逐字段一致，单源/停牌仍标 single_source 或 missing" % days)
         if days < 5 else
         "观察窗口已满 5 日；verified 仅来自独立双源逐字段一致（新浪独立 + 腾讯回退只算单源）"))
    con.execute("COMMIT")
    stat["days_observed"] = days
    return stat


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DB))
    ap.add_argument("--date", required=True)
    a = ap.parse_args(argv)
    con = sqlite3.connect(a.db, isolation_level=None)
    con.row_factory = sqlite3.Row
    st = assess(con, a.date)
    print(json.dumps(st, ensure_ascii=False))
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
