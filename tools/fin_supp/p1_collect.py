#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P1 财务数据原始采集器（东方财富 datacenter-web）。

只负责把三个报表的原始 JSON 分页落盘到 ingest/fin_supp/p1/，不做任何清洗/估算。
- RPT_LICO_FN_CPD        业绩报表（营收/归母净利/加权ROE/销售毛利率/同比）
- RPT_DMSK_FN_CASHFLOW   现金流量概览（NETCASH_OPERATE 经营活动现金流净额）
- RPT_DMSK_FN_BALANCE    资产负债概览（DEBT_ASSET_RATIO 资产负债率）

纪律：
- 串行（同 host 不并发），429/5xx/超时指数退避重试；失败页如实记录进 manifest，不造数。
- 幂等：已存在且非空的页面文件默认跳过；--force 强制重拉。
- 本脚本不过滤未来函数、不 intersect stocks，过滤交给 loader。
"""
import argparse
import json
import pathlib
import time
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
CACHE = ROOT / "ingest" / "fin_supp" / "p1"

API = "https://datacenter-web.eastmoney.com/api/data/v1/get"
HEADERS = {
    "Referer": "https://data.eastmoney.com/",
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"),
    "Accept": "application/json, text/plain, */*",
}

# 目标报告期末（只做这 4 期）
PERIODS = ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]

# A 股板块代码（剔除新三板 069001004001、老三板 069001004002）
A_MKT = [
    "069001001001",  # 上交所主板
    "069001002001",  # 深交所主板
    "069001002002",  # 深交所创业板
    "069001001006",  # 上交所科创板
    "069001017",     # 北京证券交易所
    "069001001003",  # 上交所风险警示板
    "069001002005",  # 深交所风险警示板
]

# reportName -> 期末字段名；market_filter 是否带板块过滤
ENDPOINTS = {
    "RPT_LICO_FN_CPD": {"date_field": "REPORTDATE", "market_filter": True},
    "RPT_DMSK_FN_CASHFLOW": {"date_field": "REPORT_DATE", "market_filter": False},
    "RPT_DMSK_FN_BALANCE": {"date_field": "REPORT_DATE", "market_filter": False},
}

PAGE_SIZE = 500
MAX_RETRY = 5


def build_filter(report, period):
    cfg = ENDPOINTS[report]
    df = cfg["date_field"]
    parts = [f"({df}='{period}')"]
    if cfg["market_filter"]:
        codes = '","'.join(A_MKT)
        parts.append(f'(TRADE_MARKET_CODE in ("{codes}"))')
    return "".join(parts)


def fetch_page(report, filt, page):
    qs = urllib.parse.urlencode({
        "reportName": report,
        "columns": "ALL",
        "pageNumber": page,
        "pageSize": PAGE_SIZE,
        "filter": filt,
    })
    url = API + "?" + qs
    last_err = None
    for attempt in range(1, MAX_RETRY + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=25) as resp:
                raw = resp.read()
            data = json.loads(raw.decode("utf-8"))
            if not data.get("success"):
                raise RuntimeError(f"api success=false: {data.get('message')}")
            return data
        except Exception as e:  # noqa: BLE001
            last_err = repr(e)
            if attempt < MAX_RETRY:
                time.sleep(min(2 ** attempt, 30))
    raise RuntimeError(f"fetch failed after {MAX_RETRY}: {last_err}")


def collect(report, period, force=False):
    outdir = CACHE / report / period
    outdir.mkdir(parents=True, exist_ok=True)
    filt = build_filter(report, period)
    manifest_path = outdir / "manifest.json"
    manifest = {"report": report, "period": period, "filter": filt,
                "pages": [], "errors": [], "total": None}

    first = fetch_page(report, filt, 1)
    total = (first.get("result") or {}).get("count")
    manifest["total"] = total
    n_pages = max(1, -(-int(total or 0) // PAGE_SIZE))

    def save(page_no, data):
        fp = outdir / f"page_{page_no:03d}.json"
        if fp.exists() and not force:
            return False
        fp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return True

    save(1, first)
    manifest["pages"].append(1)

    for page in range(2, n_pages + 1):
        fp = outdir / f"page_{page:03d}.json"
        if fp.exists() and not force:
            manifest["pages"].append(page)
            continue
        try:
            data = fetch_page(report, filt, page)
            save(page, data)
            manifest["pages"].append(page)
            time.sleep(0.25)
        except Exception as e:  # noqa: BLE001
            manifest["errors"].append({"page": page, "error": repr(e)})
            print(f"  !! {report} {period} page {page} FAILED: {e}")

    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2),
                             encoding="utf-8")
    ok = len(manifest["pages"])
    print(f"{report} {period}: total={total} pages_ok={ok}/{n_pages} "
          f"errors={len(manifest['errors'])}")
    return manifest


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="强制重拉已缓存页面")
    ap.add_argument("--report", help="只采集指定 reportName")
    args = ap.parse_args()

    reports = [args.report] if args.report else list(ENDPOINTS)
    for report in reports:
        for period in PERIODS:
            collect(report, period, force=args.force)


if __name__ == "__main__":
    main()
