#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""东方财富研报中心公开元数据采集 → 研报 JSON 包（供 ingest_reports.py 入库）。

只取公开元数据：标题 / 机构 / 分析师 / 发布日期 / 评级（含上次评级）/ 股票代码 /
行业 / 详情页 URL / 一致预期 EPS·PE；不下载、不存 PDF 正文。
access_level=public_metadata，parse_status=parsed（仅元数据层面）。

接口：
  https://reportapi.eastmoney.com/report/list?pageSize=100&pageNo=N&qType=0&beginTime=…&endTime=…
  qType=0 个股研报 / qType=1 行业研报；详情页 https://data.eastmoney.com/report/info/{infoCode}.html

用法：
  python3 tools/report_agent/collect_eastmoney.py --begin 2026-11-27 --end 2026-12-11
  python3 tools/report_agent/collect_eastmoney.py --days 15 --qtype 0,1 --out /tmp/pack.json
  python3 tools/report_agent/collect_eastmoney.py --begin 2026-11-27 --end 2026-12-11 --dry-run
"""
import argparse
import datetime as dt
import hashlib
import json
import pathlib
import re
import sqlite3
import sys
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DEFAULT_DB = ROOT / "db" / "stock.db"
API = "https://reportapi.eastmoney.com/report/list"
DETAIL = "https://data.eastmoney.com/report/info/%s.html"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def http_json(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": "https://data.eastmoney.com/"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read().decode("utf-8", "replace").strip()
    if not raw:
        return {"hits": 0, "data": []}
    return json.loads(raw)


def suffix(code6, market=""):
    """6 位代码 + market → 带后缀；北交所 4/8/9/92 开头。"""
    c = str(code6 or "").strip().zfill(6)
    if not c.isdigit():
        return None
    m = str(market or "").upper()
    if "BEIJING" in m or c[:2] in ("83", "87", "88", "92") or c[0] in ("4", "9"):
        return c + ".BJ"
    if "SHANGHAI" in m or c[0] == "6":
        return c + ".SH"
    return c + ".SZ"


def iso_cn(s):
    """'2026-12-10 00:00:00.000' → '2026-12-10T00:00:00+08:00'（接口时间为北京时间）。"""
    s = str(s or "").strip()
    if not s:
        return None
    m = re.match(r"(\d{4}-\d{2}-\d{2})(?:[ T](\d{2}:\d{2})(?::(\d{2}))?)?", s)
    if not m:
        return None
    date, hm, sec = m.group(1), m.group(2) or "00:00", m.group(3) or "00"
    return "%sT%s:%s+08:00" % (date, hm, sec)


def num(v):
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def fiscal_base_year(published_iso, report_day, window_end):
    """预测年份基准年：优先研报发布日期 → 报告日期 → 抓取窗口末日。

    返回 (year, basis)。basis ∈ publish_date / report_date / query_window_end。
    真实语义（是否为发布年）东财未文档化，调用方必须把 fiscal_year_status 标 pending。
    """
    for value, basis in ((published_iso, "publish_date"),
                         (report_day, "report_date"),
                         (window_end, "query_window_end")):
        s = str(value or "")[:4]
        if s.isdigit() and 1990 <= int(s) <= 2100:
            return int(s), basis
    return dt.date.today().year, "query_window_end"


def map_report_type(qtype, row, title):
    """接口信号 → 契约六类 + other；原始值进 raw_report_type。

    注意：indvIsNew 在本接口并非「首次覆盖」标识（普通跟踪报告也为 001），
    首次覆盖以标题语义词（首次覆盖/新股申购/新股覆盖）为准，不按 indvIsNew 推断。
    """
    t = title or ""
    if qtype == 0:
        if re.search(r"首次覆盖|首次评级|首次披露|新股覆盖|新股申购|新股研究|新股报告", t):
            return "first_coverage"
        if re.search(r"点评|快报|季报|年报|半年报|三季报|一季报|业绩|财报|Q[1-4]|3Q26", t):
            return "earnings_review"
        return "company_deep"
    # qType=1 行业研报
    if re.search(r"晨报|早报|晨会", t):
        return "morning_meeting"
    if re.search(r"策略|年度策略|投资策略|展望", t):
        return "strategy"
    return "industry_deep"


def raw_type(row, qtype):
    return "qType=%s;reportType=%s;indvIsNew=%s;column=%s" % (
        qtype, row.get("reportType"), row.get("indvIsNew"), row.get("column"))


def fetch_page(begin, end, qtype, page, size=100):
    q = urllib.parse.urlencode({
        "pageSize": size, "pageNo": page, "qType": qtype,
        "beginTime": begin, "endTime": end,
    })
    return http_json("%s?%s" % (API, q))


def collect(begin, end, qtypes, known_codes):
    items, missing_code, api_rows, pages = [], [], 0, 0
    seen = set()
    now_iso = dt.datetime.now().astimezone().isoformat(timespec="seconds")

    for qt in qtypes:
        page = 1
        while True:
            js = fetch_page(begin, end, qt, page)
            data = js.get("data") or []
            hits = int(js.get("hits") or 0)
            pages += 1
            if not data:
                break
            for r in data:
                api_rows += 1
                info = r.get("infoCode") or ""
                if info in seen:
                    continue
                seen.add(info)
                pub = iso_cn(r.get("publishDate"))
                day = (pub or "")[:10] or end
                # 服务端按 publishDate 过滤，客户端再兜一层窗口
                if day < begin or day > end:
                    continue

                title = (r.get("title") or "").strip()
                org = (r.get("orgSName") or r.get("orgName") or "").strip()
                rating = (r.get("emRatingName") or "").strip() or None
                rating_from = (r.get("lastEmRatingName") or "").strip() or None
                analysts = [x.strip() for x in re.split(r"[,，、/]", r.get("researcher") or "") if x.strip()]
                detail = DETAIL % info if info else None

                # 股票关联：仅接口给了明确 stockCode 且在库；不在库的记 missing_code，不硬配
                code = suffix(r.get("stockCode"), r.get("market"))
                stocks = []
                if code and r.get("stockCode"):
                    if code in known_codes:
                        stocks.append({"code": code, "role": "primary_coverage",
                                       "evidence": "接口 stockCode 为该报告主覆盖标的"})
                    else:
                        missing_code.append({"code": code, "name": r.get("stockName"),
                                             "title": title})

                # 一致预期 EPS / PE（revenue/net_profit 接口不提供，留 null）
                # 年份基准 = 研报发布日期年份（predictThisYear*/Next*/NextTwo* 是相对发布时点的口径），
                # 不再用「采集当天年份」：补录历史研报时整体会错位到当前年。
                # 东财未在接口文档中承诺该口径，故 basis 记明、status 一律 pending（待核验），
                # 由人工/后续财报比对升级为 verified，不静默写死年份。
                base_year, base_src = fiscal_base_year(pub, day, end)
                forecasts = []
                for i in range(3):
                    eps = num((r.get("predictThisYearEps"),
                              r.get("predictNextYearEps"),
                              r.get("predictNextTwoYearEps"))[i])
                    pe = num((r.get("predictThisYearPe"),
                             r.get("predictNextYearPe"),
                             r.get("predictNextTwoYearPe"))[i])
                    if eps is None and pe is None:
                        continue
                    forecasts.append({"code": code, "fiscal_year": "%dE" % (base_year + i),
                                      "fiscal_year_basis": "publish_date" if base_src == "publish_date" else base_src,
                                      "fiscal_year_status": "pending",
                                      "revenue": None, "net_profit": None,
                                      "eps": eps, "pe": pe,
                                      "currency": "CNY", "unit": "元",
                                      "source_locator": "接口一致预期字段（ThisYear+i）"})

                revisions = []
                if rating and rating_from and rating != rating_from:
                    revisions.append({"code": code, "metric": "rating",
                                      "old_value": rating_from, "new_value": rating,
                                      "fiscal_year": None, "changed_at": pub or day,
                                      "note": "接口 lastEmRatingName → emRatingName"})

                items.append({
                    "id": "rep_" + info if info else None,
                    "title": title,
                    "org": org,
                    "date": day,
                    "published_at": pub,
                    "collected_at": now_iso,
                    "report_type": map_report_type(qt, r, title),
                    "raw_report_type": raw_type(r, qt),
                    "analysts": analysts,
                    "rating": rating,
                    "rating_from": rating_from,
                    "target_price": num(r.get("indvAimPriceT")),
                    "target_price_from": None,
                    "summary": None,
                    "key_points": [],
                    "risks": [],
                    "currency": "CNY",
                    "access_level": "public_metadata",
                    "parse_status": "parsed",
                    "source_type": "aggregator",
                    "status": "active",
                    "canonical_url": detail,
                    "url": detail,
                    "source": {
                        "kind": "研报",
                        "title": title,
                        "publisher": org,
                        "url": detail,
                        "publish_date": day,
                        "locator": "东方财富研报中心详情页",
                    },
                    "stocks": stocks,
                    "concepts": [],
                    "forecasts": forecasts,
                    "revisions": revisions,
                    "industry": (r.get("industryName") or r.get("indvInduName") or "").strip() or None,
                })
            if page * 100 >= hits or page >= 50:
                break
            page += 1
    return items, missing_code, api_rows, pages


def main(argv):
    ap = argparse.ArgumentParser(description="东方财富研报元数据采集 → JSON 包")
    ap.add_argument("--begin", help="起始日期 YYYY-MM-DD")
    ap.add_argument("--end", help="结束日期 YYYY-MM-DD（默认今天）")
    ap.add_argument("--days", type=int, default=1, help="往前取几天（与 --begin 二选一）")
    ap.add_argument("--qtype", default="0,1", help="0 个股 / 1 行业，逗号分隔（默认 0,1）")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="校验股票代码用库")
    ap.add_argument("--out", help="输出文件（默认 tools/report_agent/out/reports_<end>.json）")
    ap.add_argument("--dry-run", action="store_true", help="只打印统计，不写文件")
    a = ap.parse_args(argv)

    end = a.end or dt.datetime.now().strftime("%Y-%m-%d")
    if a.begin:
        begin = a.begin
    else:
        d0 = dt.date.fromisoformat(end) - dt.timedelta(days=max(1, a.days) - 1)
        begin = d0.strftime("%Y-%m-%d")

    con = sqlite3.connect(a.db)
    known = {r[0] for r in con.execute("SELECT code FROM stocks")}
    con.close()

    qtypes = [int(x) for x in str(a.qtype).split(",") if x.strip() != ""]
    items, missing_code, api_rows, pages = collect(begin, end, qtypes, known)
    items.sort(key=lambda x: (x["date"], x["org"] or ""), reverse=True)

    by_org = {}
    by_type = {}
    for it in items:
        by_org[it["org"]] = by_org.get(it["org"], 0) + 1
        by_type[it["report_type"]] = by_type.get(it["report_type"], 0) + 1
    n_stock = sum(len(it["stocks"]) for it in items)
    n_fc = sum(len(it["forecasts"]) for it in items)
    n_rev = sum(len(it["revisions"]) for it in items)

    print("区间 %s ~ %s · 请求 %d 页 · 接口返回 %d 行 · 保留 %d 篇"
          % (begin, end, pages, api_rows, len(items)))
    print("带代码关联 %d 条 · 一致预期 %d 行 · 评级变化 %d 条 · 库外代码 %d 条"
          % (n_stock, n_fc, n_rev, len(missing_code)))
    print("报告类型分布：" + "，".join("%s=%d" % (k, v) for k, v in
          sorted(by_type.items(), key=lambda kv: -kv[1])))
    print("机构 Top5：" + "，".join("%s×%d" % (k, v) for k, v in
          sorted(by_org.items(), key=lambda kv: -kv[1])[:5]))
    if missing_code:
        print("库外代码（未关联）：")
        for m in missing_code[:5]:
            print("  - %s %s：%s" % (m["code"], m["name"], m["title"][:40]))

    if a.dry_run:
        return 0
    out = pathlib.Path(a.out) if a.out else \
        ROOT / "tools" / "report_agent" / "out" / ("reports_%s.json" % end)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(items, ensure_ascii=False, indent=1), "utf-8")
    print("已写出 %s（%.1f KB）" % (out, out.stat().st_size / 1024))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
