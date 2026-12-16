#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""银行股息分析 · 取数与入库（schema 22 起）。

数据来源与口径（不加工、不补空）：
  - 月度价格：腾讯财经月K（`web.ifzq.gtimg.cn/appstock/app/fqkline/get`），
    同时抓前复权（qfqmonth）与不复权（month），逐月落 `bank_monthly`。
  - 现货指标（PE-TTM / 股息率 / 市值 / 换手 / 涨跌）：一律取库内 `quotes_daily`
    与 `dividend_ttm`（自算 TTM 分红），**不在这里另抓一套行情**，避免同一指标双源打架。
  - 月度 PE / 股息率：库内没有历史 EPS 与历史分红，导出时按「当前 PE-TTM、当前 TTM 每股分红
    锚定」估算（PE_t = PE_now × raw_t / raw_now；yield_t = yield_now × raw_now / raw_t），
    导出包与页面都会标「估算」，且不参与任何评分。
  - 板块归属：取库内 `stock_industries` → `industries`（138 国有大型银行Ⅱ / 139 股份制银行Ⅱ /
    140 城商行Ⅱ / 141 农商行Ⅱ）；库里没有的再用简介里的 board 兜底。

用法（ROOT = stockdb）：
    python3 ingest/market/bank_div.py                     # 刷新 42 家银行月K
    python3 ingest/market/bank_div.py --profiles /tmp/bankdiv/bank-stock-dashboard --as-of 2026-09
    python3 ingest/market/bank_div.py --dry-run           # 只抓不写库
"""
import argparse
import concurrent.futures as cf
import datetime as dt
import json
import pathlib
import re
import sqlite3
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DB = ROOT / "db" / "stock.db"
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0 Safari/537.36"),
    "Referer": "https://gu.qq.com/",
}
URL_KLINE = ("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get"
             "?param={sym},month,,,500{flag}")
BOARD_BY_IID = {138: "国有大行", 139: "股份制银行", 140: "城商行", 141: "农商行"}
BANK_SQL = ("SELECT code, name FROM stocks "
            "WHERE (name LIKE '%银行%' OR name LIKE '%农商行%' OR name = '张家港行') "
            "AND COALESCE(delisted,0)=0 ORDER BY code")


def http_text(url, timeout=20):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", "replace")


def sym(code):
    raw = code.split(".")[0]
    return ("sh" if raw.startswith("6") else "sz") + raw


def fetch_month(code, qfq):
    """返回 {'YYYY-MM': close}；失败重试 3 次后返回空 dict（不编造）。"""
    url = URL_KLINE.format(sym=sym(code), flag=",qfq" if qfq else ",")
    key = "qfqmonth" if qfq else "month"
    for attempt in range(3):
        try:
            j = json.loads(http_text(url))
            arr = (j.get("data", {}).get(sym(code), {}) or {}).get(key) or []
            out = {}
            for row in arr:
                if len(row) < 3:
                    continue
                try:
                    out[str(row[0])[:7]] = float(row[2])
                except (TypeError, ValueError):
                    continue
            if out:
                return out
        except Exception:  # noqa: BLE001 网络问题按重试处理
            pass
        time.sleep(1.0 * (attempt + 1))
    return {}


def bank_rows(con):
    con.row_factory = sqlite3.Row
    boards = {}
    for r in con.execute("SELECT si.code, i.id, i.name FROM stock_industries si "
                         "JOIN industries i ON i.id = si.iid "
                         "WHERE i.id IN (138,139,140,141)"):
        boards.setdefault(r["code"], BOARD_BY_IID.get(r["id"], ""))
    prof = {}
    try:
        for r in con.execute("SELECT code, board FROM bank_profile"):
            prof[r["code"]] = r["board"]
    except sqlite3.OperationalError:
        pass
    out = []
    for code, name in con.execute(BANK_SQL):
        out.append({"code": code, "name": name,
                    "board": boards.get(code) or prof.get(code) or "其他银行"})
    return out


def import_profiles(con, folder, as_of):
    folder = pathlib.Path(folder)
    files = sorted(folder.glob("profiles_batch*.json"))
    if not files:
        print("[profile] 未找到 profiles_batch*.json：%s" % folder)
        return 0
    n = 0
    for f in files:
        for p in json.loads(f.read_text("utf-8")):
            code = p.get("code")
            if not code:
                continue
            code = code if "." in code else (code + (".SH" if code.startswith("6") else ".SZ"))
            con.execute(
                "INSERT INTO bank_profile(code, board, controller, highlights_json, risks_json,"
                " forecast_growth, target_price, source, source_url, as_of, is_active, created_at)"
                " VALUES(?,?,?,?,?,?,?,?,?,?,1,?)"
                " ON CONFLICT(code) DO UPDATE SET board=excluded.board,"
                " controller=excluded.controller, highlights_json=excluded.highlights_json,"
                " risks_json=excluded.risks_json, forecast_growth=excluded.forecast_growth,"
                " target_price=excluded.target_price, source=excluded.source,"
                " source_url=excluded.source_url, as_of=excluded.as_of",
                (code, p.get("board"), p.get("controller"),
                 json.dumps(p.get("highlights") or [], ensure_ascii=False),
                 json.dumps(p.get("risks") or [], ensure_ascii=False),
                 p.get("forecast_growth"), p.get("target_price"), p.get("source"),
                 p.get("source_url"), as_of, dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
            n += 1
    con.commit()
    print("[profile] 写入 %d 条（as_of=%s，来源：用户提供的 F10 整理）" % (n, as_of))
    return n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DB))
    ap.add_argument("--profiles", help="含 profiles_batch*.json 的目录（一次导入简介）")
    ap.add_argument("--as-of", default="2026-09", help="简介资料截至月份")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()

    con = sqlite3.connect(a.db)
    banks = bank_rows(con)
    print("银行 %d 家（板块分布 %s）" % (
        len(banks), {b: sum(1 for x in banks if x["board"] == b) for b in sorted({x['board'] for x in banks})}))

    src_id = None
    row = con.execute("SELECT id FROM sources WHERE publisher='腾讯财经' AND kind='行情' "
                      "ORDER BY id DESC LIMIT 1").fetchone()
    if row:
        src_id = row[0]
    elif not a.dry_run:
        cur = con.execute(
            "INSERT INTO sources(kind,title,publisher,url,publish_date,credibility,lang,created_at) "
            "VALUES('行情','腾讯财经月K（前复权+不复权）· 42 家上市银行','腾讯财经',"
            "'https://web.ifzq.gtimg.cn/appstock/app/fqkline/get',?, 'A','zh',?)",
            (dt.date.today().isoformat(), dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")))
        src_id = cur.lastrowid
        con.commit()

    fetched, failed = {}, []
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = {ex.submit(fetch_month, b["code"], True): (b["code"], "qfq") for b in banks}
        futs.update({ex.submit(fetch_month, b["code"], False): (b["code"], "raw") for b in banks})
        for f in cf.as_completed(futs):
            code, kind = futs[f]
            try:
                got = f.result()
            except Exception:  # noqa: BLE001
                got = {}
            fetched.setdefault(code, {})[kind] = got
            if not got:
                failed.append("%s/%s" % (code, kind))
    # 两个接口各自是否成功：某个源失败时绝不能把库里该列的历史有效值写成 NULL
    fetch_ok = {code: {"qfq": bool(d.get("qfq")), "raw": bool(d.get("raw"))}
                for code, d in fetched.items()}

    now = dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    total = 0
    months_all = 0
    short = []
    skipped_banks = []
    partial_src = []
    for b in banks:
        code = b["code"]
        d = fetched.get(code, {})
        ok = fetch_ok.get(code, {"qfq": False, "raw": False})
        qfq, raw = d.get("qfq") or {}, d.get("raw") or {}
        # 两个源都失败：本轮跳过这家银行，已有历史数据一个字段都不动
        if not qfq and not raw:
            skipped_banks.append("%s %s" % (code, b["name"]))
            continue
        if not (ok["qfq"] and ok["raw"]):
            partial_src.append("%s(%s)" % (code, "qfq 缺失，保留旧值" if not ok["qfq"] else "raw 缺失，保留旧值"))
        months = sorted(set(qfq) | set(raw))
        if len(months) < 12:
            short.append("%s %s(%d 个月)" % (code, b["name"], len(months)))
        months_all += len(months)
        if a.dry_run:
            continue
        for m in months:
            # v9.14：UPSERT 用 COALESCE —— 本轮该源没取到的月份保留库里旧值，不被 NULL 覆盖
            con.execute(
                "INSERT INTO bank_monthly(code, month, qfq_close, raw_close, source_id, fetched_at)"
                " VALUES(?,?,?,?,?,?) ON CONFLICT(code, month) DO UPDATE SET"
                " qfq_close=COALESCE(excluded.qfq_close, bank_monthly.qfq_close),"
                " raw_close=COALESCE(excluded.raw_close, bank_monthly.raw_close),"
                " source_id=CASE WHEN excluded.qfq_close IS NOT NULL OR excluded.raw_close IS NOT NULL"
                "                THEN excluded.source_id ELSE bank_monthly.source_id END,"
                " fetched_at=CASE WHEN excluded.qfq_close IS NOT NULL OR excluded.raw_close IS NOT NULL"
                "                THEN excluded.fetched_at ELSE bank_monthly.fetched_at END",
                (code, m, qfq.get(m), raw.get(m), src_id, now))
            total += 1
    if not a.dry_run:
        con.commit()
        print("[monthly] upsert %d 行，覆盖 %d 个月点位（%d 家，跳过 %d 家）"
              % (total, months_all, len(banks) - len(skipped_banks), len(skipped_banks)))
    else:
        print("[monthly] dry-run：%d 个月点位（%d 家），未写库" % (months_all, len(banks) - len(skipped_banks)))
    if failed:
        print("[warn] 抓取失败 %d 项：%s" % (len(failed), ", ".join(failed[:12])))
    if partial_src:
        print("[warn] 单源缺失、已保留库里旧值 %d 家：%s" % (len(partial_src), ", ".join(partial_src[:12])))
    if skipped_banks:
        print("[warn] 双源均失败、本轮整家跳过 %d 家：%s" % (len(skipped_banks), ", ".join(skipped_banks[:12])))
    if short:
        print("[warn] 月度点位不足一年的银行 %d 家：%s" % (len(short), "; ".join(short[:8])))

    if a.profiles and not a.dry_run:
        import_profiles(con, a.profiles, a.as_of)
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())