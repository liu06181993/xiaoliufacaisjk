#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1 financials 六指标 × 四报告期 幂等入库 loader。

只写 financials 表；不碰 quotes_daily / company_business / stock_industries / industries。
数据源：ingest/fin_supp/p1/ 下由 p1_collect.py 落盘的东财原始分页 JSON。

口径与纪律：
- 合并报表口径（三个接口均为合并概览/业绩报表，证据见入库报告）。
- 金额单位「元」；比率 ROE/销售毛利率/资产负债率 unit='%'（不转小数）。
- 只入库 disclose_date ≤ --cutoff（默认 2026-12-11）；公告日缺失跳过并计数。
- 拿不到就留空：None 值不入库、不估算、不均值填充。
- fingerprint = fin:<code>:<item>:<period>，INSERT OR IGNORE 保证幂等。
- 本脚本不修改 DDL。

用法：
  python3 tools/fin_supp/p1_financials_load.py --db audit_rec/scratch_p1/stock.db
  python3 tools/fin_supp/p1_financials_load.py --db db/stock.db --dry-run
"""
import argparse
import json
import pathlib
import sqlite3
from collections import defaultdict
from datetime import datetime

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DEFAULT_CACHE = ROOT / "ingest" / "fin_supp" / "p1"

# 报告期末 -> (period 命名, statement 默认)
PERIOD_MAP = {
    "2025-12-31": "2025FY",
    "2026-03-31": "2026Q1",
    "2026-06-30": "2026H1",
    "2026-09-30": "2026Q3",
}

# 每个 reportName 提供哪些指标
# 字段: api_field, item 中文名, statement, unit, yoy_field
CPD_ITEMS = [
    ("TOTAL_OPERATE_INCOME", "营业收入", "利润表", "元", "YSTZ"),
    ("PARENT_NETPROFIT", "归母净利润", "利润表", "元", "SJLTZ"),
    ("WEIGHTAVG_ROE", "ROE", "主要指标", "%", None),
    ("XSMLL", "销售毛利率", "主要指标", "%", None),
]
CASH_ITEMS = [
    ("NETCASH_OPERATE", "经营活动现金流净额", "现金流量表", "元", None),
]
BAL_ITEMS = [
    ("DEBT_ASSET_RATIO", "资产负债率", "资产负债表", "%", None),
]

SOURCES = {
    "RPT_LICO_FN_CPD": {
        "kind": "数据库",
        "title": "东方财富 业绩报表 RPT_LICO_FN_CPD（合并口径主要财务指标：营收/归母净利/加权ROE/销售毛利率）",
        "publisher": "东方财富数据中心 datacenter-web",
        "url": "https://data.eastmoney.com/yjbb/",
        "credibility": "A",
        "fingerprint": "em:RPT_LICO_FN_CPD:v1",
    },
    "RPT_DMSK_FN_CASHFLOW": {
        "kind": "数据库",
        "title": "东方财富 现金流量概览 RPT_DMSK_FN_CASHFLOW（合并口径 NETCASH_OPERATE 经营活动现金流净额）",
        "publisher": "东方财富数据中心 datacenter-web",
        "url": "https://data.eastmoney.com/gb/xjllzb.html",
        "credibility": "A",
        "fingerprint": "em:RPT_DMSK_FN_CASHFLOW:v1",
    },
    "RPT_DMSK_FN_BALANCE": {
        "kind": "数据库",
        "title": "东方财富 资产负债概览 RPT_DMSK_FN_BALANCE（合并口径 DEBT_ASSET_RATIO 资产负债率）",
        "publisher": "东方财富数据中心 datacenter-web",
        "url": "https://data.eastmoney.com/gb/zcfzb.html",
        "credibility": "A",
        "fingerprint": "em:RPT_DMSK_FN_BALANCE:v1",
    },
}


def now_str():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def ensure_source(con, key):
    s = SOURCES[key]
    row = con.execute("SELECT id FROM sources WHERE fingerprint=?", (s["fingerprint"],)).fetchone()
    if row:
        return row[0]
    cur = con.execute(
        "INSERT INTO sources(kind,title,publisher,url,publish_date,raw_excerpt,locator,"
        "credibility,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (s["kind"], s["title"], s["publisher"], s["url"], None, None, None,
         s["credibility"], s["fingerprint"], now_str(), now_str()))
    return cur.lastrowid


def load_pages(cache, report, period):
    """读取某 report/period 下全部分页 JSON，返回 data 行列表。"""
    d = cache / report / period
    rows = []
    if not d.exists():
        return rows
    for fp in sorted(d.glob("page_*.json")):
        try:
            payload = json.loads(fp.read_text(encoding="utf-8"))
        except Exception as e:  # noqa: BLE001
            print(f"  warn: 跳过损坏页 {fp.name}: {e}")
            continue
        data = (payload.get("result") or {}).get("data") or []
        rows.extend(data)
    return rows


def pick_code(row, stock_codes, prefix_index):
    """把接口行对齐到 stocks.code。优先 SECUCODE，其次 6 位前缀。"""
    sec = row.get("SECUCODE")
    if sec and sec in stock_codes:
        return sec
    code6 = row.get("SECURITY_CODE")
    if code6:
        hit = prefix_index.get(code6)
        if hit:
            return hit
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, help="目标数据库路径（默认应指向 scratch 副本）")
    ap.add_argument("--cache", default=str(DEFAULT_CACHE), help="原始缓存根目录")
    ap.add_argument("--cutoff", default="2026-12-11", help="披露日上限 YYYY-MM-DD（含）")
    ap.add_argument("--dry-run", action="store_true", help="只统计不写入")
    args = ap.parse_args()

    cache = pathlib.Path(args.cache)
    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row

    # 库内 A 股 universe（US 两只非 A 股自然落不进来）
    stock_codes = set(r["code"] for r in con.execute("SELECT code FROM stocks"))
    prefix_index = {}
    for c in stock_codes:
        prefix_index[c.split(".")[0]] = c

    src_ids = {k: ensure_source(con, k) for k in SOURCES}

    stats = defaultdict(lambda: defaultdict(int))
    # stats[period][item] 计数；另记全局
    counters = defaultdict(int)
    inserted = 0
    skipped = []

    targets = [
        ("RPT_LICO_FN_CPD", "REPORTDATE", CPD_ITEMS),
        ("RPT_DMSK_FN_CASHFLOW", "REPORT_DATE", CASH_ITEMS),
        ("RPT_DMSK_FN_BALANCE", "REPORT_DATE", BAL_ITEMS),
    ]

    ts = now_str()
    for report, date_field, items in targets:
        src_id = src_ids[report]
        for period_end, period_name in PERIOD_MAP.items():
            rows = load_pages(cache, report, period_end)
            counters[f"{report}.{period_end}.scanned"] += len(rows)
            for row in rows:
                code = pick_code(row, stock_codes, prefix_index)
                if not code:
                    counters[f"{report}.{period_end}.unmatched"] += 1
                    continue
                counters[f"{report}.{period_end}.in_universe"] += 1

                notice = row.get("NOTICE_DATE")
                if not notice:
                    counters[f"{report}.{period_end}.missing_notice"] += 1
                    skipped.append((report, period_end, code, "missing_notice"))
                    continue
                disclose = str(notice)[:10]
                if disclose > args.cutoff:
                    counters[f"{report}.{period_end}.future"] += 1
                    skipped.append((report, period_end, code, "future:" + disclose))
                    continue

                raw_end = str(row.get(date_field) or "")[:10]
                for api_field, item, statement, unit, yoy_field in items:
                    value = row.get(api_field)
                    if value is None or value == "":
                        counters[f"{period_name}.{item}.no_value"] += 1
                        continue
                    try:
                        value = float(value)
                    except (TypeError, ValueError):
                        counters[f"{period_name}.{item}.bad_value"] += 1
                        continue

                    yoy = None
                    if yoy_field:
                        v = row.get(yoy_field)
                        if v is not None and v != "":
                            try:
                                yoy = float(v)
                            except (TypeError, ValueError):
                                yoy = None

                    fingerprint = f"fin:{code}:{item}:{period_name}"
                    cur = con.execute(
                        "INSERT OR IGNORE INTO financials"
                        "(code,statement,item,period,period_end,disclose_date,value,value_text,"
                        "unit,yoy,source_id,evidence_level,confidence,fingerprint,"
                        "created_at,updated_at) VALUES(?,?,?,?,?,?,?,NULL,?,?,?,?,?,?,?,?)",
                        (code, statement, item, period_name, period_end, disclose,
                         value, unit, yoy, src_id, "fact", 0.9, fingerprint, ts, ts))
                    if cur.rowcount == 1:
                        inserted += 1
                        counters[f"{period_name}.{item}.inserted"] += 1
                    else:
                        counters[f"{period_name}.{item}.already"] += 1

    if not args.dry_run:
        con.commit()

    # 汇总输出
    summary = {"db": args.db, "cutoff": args.cutoff, "dry_run": args.dry_run,
               "inserted": inserted, "counters": dict(counters),
               "skipped_samples": skipped[:20]}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    con.close()


if __name__ == "__main__":
    main()
