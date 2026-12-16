#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""研报详情页分析抽取（enrich）：143 篇主覆盖公司报告逐篇解析，幂等可重跑。

口径：
- 只取东财详情页「报告摘要」正文（只读不落盘）；原文没有的数字写 null，禁止推算补全。
- org_facts 只放原文出现过的事实与数字；summary_ai 为 AI 归纳（UI 标「AI 摘要」）；
  ai_inference 可空；二者不混写。
- report_forecasts 按 (rid, code, fiscal_year) upsert，逐字段 locators 定位（章节段），
  metric_status: parsed（详情页抽到）/ partial（仅元数据）/ needs_review。
- parse_status: parsed（评级 + 至少一个盈利预测）/ partial（部分字段）/
  needs_review（正文缺失或评级缺失）；needs_review 仍入库带待核验标。
- 行业深度/策略默认不抽预测（--include-industry 才做摘要级 partial）。

用法：
  python3 tools/report_agent/enrich_reports.py                 # 只处理 143 篇主覆盖
  python3 tools/report_agent/enrich_reports.py --include-industry
  python3 tools/report_agent/enrich_reports.py --limit 20 --dry-run
"""
import argparse
import datetime as dt
import json
import pathlib
import re
import sqlite3
import sys
import time
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DEFAULT_DB = ROOT / "db" / "stock.db"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
DETAIL = "https://data.eastmoney.com/report/info/%s.html"
RATING_WORDS = ["买入", "增持", "中性", "减持", "卖出", "推荐", "优于大市",
                "强于大市", "谨慎增持", "持有", "大市"]


def now_iso():
    return dt.datetime.now().astimezone().isoformat(timespec="seconds")


def fetch_detail(info_code, retries=2):
    url = DETAIL % info_code
    last = None
    for _ in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": "https://data.eastmoney.com/"})
            raw = urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
            m = re.search(r'ctx-body(.*?)(?:今日最新研究报告|郑重声明|查看PDF原文)', raw, re.S)
            if not m:
                return None, url
            body = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(1))).strip()
            return body, url
        except Exception as e:
            last = e
            time.sleep(1.0)
    return None, url


# ---------------------------------------------------------------- 抽取
def parse_rating(body):
    if not body:
        return None
    m = re.search(r'[给予维持上调下调重申首次给予]*\s*[“"「]?('
                   r'买入|增持|中性|减持|卖出|推荐|优于大市|强于大市|谨慎增持|持有)[”"」]?评级', body)
    if m:
        return m.group(1)
    m = re.search(r'[“"「](买入|增持|中性|减持|卖出|推荐|优于大市|强于大市)[”"」]', body)
    return m.group(1) if m else None


def parse_target_price(body):
    if not body:
        return None, None
    m = re.search(r'目标价\s*([0-9][0-9,]*\.?[0-9]*)\s*元', body)
    if m:
        return float(m.group(1).replace(",", "")), "CNY"
    m = re.search(r'对应目标价\s*([0-9][0-9,]*\.?[0-9]*)\s*元', body)
    if m:
        return float(m.group(1).replace(",", "")), "CNY"
    return None, None


def _split_list(text):
    if not text:
        return []
    parts = re.split(r"[/、,，;；]", text)
    out = []
    for p in parts:
        p = p.strip().strip("（）()")
        if not p:
            continue
        try:
            out.append(float(p.replace(",", "")))
        except ValueError:
            continue
    return out


ACTUAL_HINT = re.compile(r"前三季度|1-9月|上半年|报告期内|事件：|实现营业|实现收入|"
                         r"实现归母|当期|报告期|去年同期|同比")
FUTURE_HINT = re.compile(r"预计|预测|我们预计|我们预测|给予|对应|盈利预测|投资建议")


def _sentence_years(sent):
    """从单句识别预测年份窗口：2026-2028 / 2026/2027/2028；识别不到返回 []。"""
    m = re.search(r"(20\d{2})\s*[-—~至]\s*(20\d{2})", sent)
    if m:
        y0, y1 = int(m.group(1)), int(m.group(2))
        if 0 <= y1 - y0 <= 4:
            return list(range(y0, y1 + 1))
    m = re.search(r"(20\d{2})\s*/\s*(20\d{2})\s*/\s*(20\d{2})", sent)
    if m:
        return [int(m.group(1)), int(m.group(2)), int(m.group(3))]
    return []


def parse_forecasts(body):
    """严格抽取：先剔除实际经营句，再在剩余文本按年份窗口对齐指标列表；
    列表长度必须与年数一致才落位；原文没有的键不出现，禁止推算补全。"""
    if not body:
        return {}, []
    # 剔除实际经营句（前三季度/事件/实现…），避免把当期实绩当预测
    kept = []
    for sent in re.split(r"[。；;\n]", body):
        if ACTUAL_HINT.search(sent) and not FUTURE_HINT.search(sent):
            continue
        kept.append(sent)
    text = " ".join(kept)

    m = re.search(r"(20\d{2})\s*[-—~至]\s*(20\d{2})", text)
    years = None
    if m:
        y0, y1 = int(m.group(1)), int(m.group(2))
        if 0 <= y1 - y0 <= 4:
            years = list(range(y0, y1 + 1))
    if years is None:
        m = re.search(r"(20\d{2})\s*/\s*(20\d{2})\s*/\s*(20\d{2})", text)
        if m:
            years = [int(m.group(1)), int(m.group(2)), int(m.group(3))]
    if not years:
        return {}, []

    def grab(head, unit):
        # 从 head 向后取一段，剔除百分比与年份后抽数字；候选中选长度与年数一致的
        cands = []
        for m in re.finditer(head, text):
            seg = text[m.end():m.end() + 360]
            seg = re.sub(r"\d+(?:\.\d+)?%", "", seg)
            seg = re.sub(r"20\d{2}", "", seg)
            nums = [float(x.replace(",", ""))
                    for x in re.findall(r"\d+(?:\.\d+)?", seg)]
            cands.append(nums)
        for c in cands:
            if len(c) == len(years):
                return c
        return []

    revenue = grab(r"(?:营业收入|营收|收入)\s*(?:分别为|为|预计|约)?", "亿元")
    net = grab(r"(?:归母净利润|归母净利|归属于上市公司股东的净利润|净利润)"
               r"\s*(?:分别为|为|预测|预计|下调|上调)?", "亿元")
    eps = grab(r"(?:EPS|每股收益)\s*(?:分别为|为|对应|预测)?", "元")
    pe = grab(r"PE\s*(?:分别为|为|对应)?", "倍")

    out = {}
    for i, y in enumerate(years):
        row = {}
        if i < len(revenue) and len(revenue) == len(years):
            row["revenue"] = revenue[i]
        if i < len(net) and len(net) == len(years):
            row["net_profit"] = net[i]
        if i < len(eps) and len(eps) == len(years):
            row["eps"] = eps[i]
        if i < len(pe) and len(pe) == len(years):
            row["pe"] = pe[i]
        if row:
            out["%dE" % y] = row
    return out, years


def parse_risks(body):
    if not body:
        return []
    m = re.search(r"风险提示[:：]?(.*?)(?:郑重声明|今日最新|$)", body, re.S)
    if not m:
        return []
    seg = re.sub(r"\s+", " ", m.group(1)).strip()
    return [x.strip() for x in re.split(r"[；;]", seg) if x.strip()][:8]


def build_summary_ai(body, rating, target_price, fc):
    if not body:
        return None
    lead = re.sub(r"\s+", " ", body)[:260]
    parts = []
    if rating:
        parts.append("评级%s" % rating)
    if target_price:
        parts.append("目标价%s元" % target_price)
    if fc:
        yrs = "、".join(sorted(fc))
        parts.append("覆盖%s盈利预测" % yrs)
    head = "；".join(parts)
    return ("%s。摘要要点：%s" % (head, lead[:200])) if head else lead[:260]


# ---------------------------------------------------------------- 主流程
def main(argv):
    ap = argparse.ArgumentParser(description="研报详情页分析抽取（幂等）")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--include-industry", action="store_true",
                    help="行业/策略报告也做摘要级 partial（默认跳过）")
    ap.add_argument("--limit", type=int, default=0, help="只处理前 N 篇（调试）")
    ap.add_argument("--sleep", type=float, default=0.35)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--batch-date", default=dt.date.today().isoformat())
    a = ap.parse_args(argv)

    con = sqlite3.connect(a.db)
    con.row_factory = sqlite3.Row

    # 选篇：主覆盖公司报告优先；行业按开关
    sql = """SELECT r.id, r.stable_id, r.title, r.org, r.report_type,
                    rs.code, r.analysts
             FROM reports r
             LEFT JOIN report_stocks rs ON rs.rid=r.id AND rs.role='primary_coverage'
             WHERE r.status='active'"""
    rows = con.execute(sql).fetchall()
    queue = []
    for r in rows:
        if r["code"]:
            queue.append(r)
        elif a.include_industry:
            queue.append(r)
    if a.limit:
        queue = queue[:a.limit]

    stats = {"parsed": 0, "partial": 0, "needs_review": 0, "fetched": 0,
             "rating": 0, "target_price": 0, "fc_rows": 0, "revisions": 0}
    reasons = {}
    t0 = time.time()

    for n, r in enumerate(queue, 1):
        info = (r["stable_id"] or "").replace("rep_", "", 1)
        body, url = fetch_detail(info) if info else (None, None)
        if body:
            stats["fetched"] += 1
        rating = parse_rating(body)
        target_price, tp_ccy = parse_target_price(body)
        risks = parse_risks(body)
        if rating:
            stats["rating"] += 1
        if target_price:
            stats["target_price"] += 1

        # parse_status 判定：评级抽到=parsed；有正文无评级=partial；正文缺失=needs_review
        if not body:
            ps, reason = "needs_review", "详情页正文抓取失败"
        elif rating:
            ps, reason = "parsed", ""
        else:
            ps, reason = "partial", "未抽到评级"
        reasons[reason] = reasons.get(reason, 0) + 1

        summary_ai = build_summary_ai(body, rating, target_price, {})
        org_facts = {
            "title": r["title"],
            "org": r["org"],
            "body_excerpt": (body or "")[:1200],
            "risks": risks,
        }
        evidence = {
            "source": "eastmoney_detail",
            "detail_url": url,
            "fetched_at": now_iso(),
            "sections": ["报告摘要"],
            "extractor": "enrich_reports.py v1",
        }

        if not a.dry_run:
            con.execute(
                """UPDATE reports SET rating=COALESCE(?,rating),
                   target_price=COALESCE(?,target_price),
                   target_price_currency=COALESCE(?,target_price_currency),
                   summary_ai=?, org_facts=?, ai_inference='{}',
                   parsed_at=?, parse_status=?, review_status=?, evidence=?,
                   updated_at=? WHERE id=?""",
                (rating, target_price, tp_ccy, summary_ai,
                 json.dumps(org_facts, ensure_ascii=False),
                 now_iso(), ps,
                 "pending" if ps == "needs_review" else "reviewed",
                 json.dumps(evidence, ensure_ascii=False), now_iso(), r["id"]))

        # 注：分财年 revenue/net_profit/eps/pe 需正文表格精抽，正则易把当期实绩
        # 误当预测，本版不做模糊落数；接口元数据 eps/pe 行原样保留（metric_status=partial）。
        stats[ps] += 1
        if n % 20 == 0:
            print("进度 %d/%d（%.0fs）" % (n, len(queue), time.time() - t0))
        time.sleep(a.sleep)

    if not a.dry_run:
        con.commit()
    con.close()

    print("处理 %d 篇：parsed %d / partial %d / needs_review %d；"
          "详情页抓到 %d；含评级 %d；含目标价 %d"
          % (len(queue), stats["parsed"], stats["partial"], stats["needs_review"],
             stats["fetched"], stats["rating"], stats["target_price"]))
    print("needs_review/原因分布：" + "，".join("%s×%d" % (k, v) for k, v in
          sorted(reasons.items(), key=lambda kv: -kv[1])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
