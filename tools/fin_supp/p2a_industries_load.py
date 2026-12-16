#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
P2a 行业分类与映射 loader（幂等，可重复执行）。

职责（仅写 industries / stock_industries 两张表）：
  1) 从东财 datacenter 拉取 A 股所属行业板块，落原始缓存到 ingest/fin_supp/p2a/；
  2) 构建 industries 行业节点，写入 stock_industries 映射。

数据源（均为东财 datacenter-web 公开接口，2026-12-12 复验 HTTP 200）：
  - RPT_LICO_FN_CPD：业绩报表，含 BOARD_CODE(BKxxxx)/BOARD_NAME/PUBLISHNAME/SECURITY_CODE/SECUCODE，
    ISNEW=1 表示该公司最新报告期行；A 股过滤 TRADE_MARKET_CODE in (001,002,003,006)。
  - RPT_DMSK_FN_BALANCE：资产负债表，含 INDUSTRY_CODE(数字)/INDUSTRY_NAME/SECURITY_CODE，
    仅用于 CPD 缺失个股的按代码兜底查询（取最新 REPORT_DATE）。

用法：
  # 先抓取并落缓存（串行、退避重试），并写入目标库
  python3 tools/fin_supp/p2a_industries_load.py --fetch --db audit_rec/scratch_p2a/stock.db
  # 仅用已有缓存写库（不联网）
  python3 tools/fin_supp/p2a_industries_load.py --db audit_rec/scratch_p2a/stock.db
  # 干跑：只统计不落库
  python3 tools/fin_supp/p2a_industries_load.py --db <db> --dry-run

注意：本脚本不写 sources / quotes_daily / financials / company_business；source_id 留 NULL，
来源口径记录在 industries.definition 与 stock_industries.note。
"""
import argparse
import json
import os
import sys
import time
import sqlite3
from datetime import datetime, timezone, timedelta

import requests

# ---------------------------------------------------------------------------- 路径
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
CACHE_DIR = os.path.join(ROOT, "ingest", "fin_supp", "p2a")

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")
HEADERS = {"Referer": "https://data.eastmoney.com/", "User-Agent": UA}
API = "https://datacenter-web.eastmoney.com/api/data/v1/get"

# A 股市场代码（2026-12-12 实测枚举；原 hint 中 002/006 取值已失效）：
#   069001001001 上交所主板 / 069001001003 上交所风险警示板 / 069001001006 上交所科创板
#   069001002001 深交所主板 / 069001002002 深交所创业板 / 069001002005 深交所风险警示板
# 排除：069001004001 新三板 / 069001004002 老三板；北交所(920/8xx)本接口无数据。
A_MARKET_FILTER = ('(TRADE_MARKET_CODE in '
                   '("069001001001","069001001003","069001001006",'
                   '"069001002001","069001002002","069001002005"))')

CACHE_CPD = os.path.join(CACHE_DIR, "cpd_all.jsonl")
CACHE_BAL = os.path.join(CACHE_DIR, "balance_backfill.jsonl")
CACHE_META = os.path.join(CACHE_DIR, "fetch_meta.json")


# ---------------------------------------------------------------------------- 抓取
def _get(report, filterq="", page=1, size=500, retries=4):
    params = {"reportName": report, "columns": "ALL",
              "pageNumber": page, "pageSize": size}
    if filterq:
        params["filter"] = filterq
    for attempt in range(1, retries + 1):
        try:
            r = requests.get(API, params=params, headers=HEADERS, timeout=25)
            if r.status_code == 200:
                j = r.json()
                if j.get("success"):
                    return j.get("result") or {}
            else:
                print("  [warn] %s page=%d http=%s (attempt %d)" % (report, page, r.status_code, attempt))
        except Exception as e:  # noqa: BLE001
            print("  [warn] %s page=%d %r (attempt %d)" % (report, page, e, attempt))
        time.sleep(min(2.0 * attempt, 8.0))
    return None


def fetch_cpd():
    """分页抓取 RPT_LICO_FN_CPD 全部 A 股报告期行（不按 ISNEW 过滤），写 JSONL。

    为何保留全量：ISNEW=1 在本接口中并非"每股最新行"的稳定标记（抽样密度约 1%），
    故落全量后由 loader 按 SECURITY_CODE 取最新 REPORTDATE 行。返回缓存行数。
    """
    os.makedirs(CACHE_DIR, exist_ok=True)
    out = []
    page = 1
    total = None
    while True:
        res = _get("RPT_LICO_FN_CPD", A_MARKET_FILTER, page=page, size=500)
        if res is None:
            print("[error] CPD 第 %d 页多次失败，中止抓取" % page)
            break
        if total is None:
            total = res.get("count")
            print("[fetch] CPD 总数 %s，开始分页（全量落盘）" % total)
        data = res.get("data") or []
        if not data:
            break
        for row in data:
            out.append({
                "SECURITY_CODE": row.get("SECURITY_CODE"),
                "SECUCODE": row.get("SECUCODE"),
                "SECURITY_NAME_ABBR": row.get("SECURITY_NAME_ABBR"),
                "TRADE_MARKET_CODE": row.get("TRADE_MARKET_CODE"),
                "TRADE_MARKET": row.get("TRADE_MARKET"),
                "BOARD_CODE": row.get("BOARD_CODE"),
                "BOARD_NAME": row.get("BOARD_NAME"),
                "PUBLISHNAME": row.get("PUBLISHNAME"),
                "QDATE": row.get("QDATE"),
                "REPORTDATE": row.get("REPORTDATE"),
                "UPDATE_DATE": row.get("UPDATE_DATE"),
                "ISNEW": row.get("ISNEW"),
            })
        if page % 20 == 0 or len(data) < 500:
            print("  [fetch] CPD page=%d 累计行=%d" % (page, len(out)))
        if len(data) < 500:
            break
        page += 1
        time.sleep(0.35)  # 同 host 串行
    with open(CACHE_CPD, "w", encoding="utf-8") as f:
        for rec in out:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("[fetch] CPD 全量落盘 %s 行 -> %s" % (len(out), CACHE_CPD))
    return len(out)


def fetch_balance_backfill(missing_codes):
    """对 CPD 缺失的 6 位代码逐个查 RPT_DMSK_FN_BALANCE，取最新 REPORT_DATE 行。"""
    os.makedirs(CACHE_DIR, exist_ok=True)
    out = []
    for i, code in enumerate(missing_codes):
        res = _get("RPT_DMSK_FN_BALANCE", '(SECURITY_CODE="%s")' % code, page=1, size=20)
        rows = (res or {}).get("data") or []
        rows = [r for r in rows if r.get("INDUSTRY_CODE")]
        if rows:
            rows.sort(key=lambda r: r.get("REPORT_DATE") or "")
            latest = rows[-1]
            out.append({
                "SECURITY_CODE": latest.get("SECURITY_CODE"),
                "SECUCODE": latest.get("SECUCODE"),
                "SECURITY_NAME_ABBR": latest.get("SECURITY_NAME_ABBR"),
                "INDUSTRY_CODE": latest.get("INDUSTRY_CODE"),
                "INDUSTRY_NAME": latest.get("INDUSTRY_NAME"),
                "REPORT_DATE": latest.get("REPORT_DATE"),
            })
        if (i + 1) % 50 == 0:
            print("  [fetch] balance backfill %d/%d 命中 %d" % (i + 1, len(missing_codes), len(out)))
        time.sleep(0.35)
    with open(CACHE_BAL, "w", encoding="utf-8") as f:
        for rec in out:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
    print("[fetch] balance 兜底落盘 %s 行 -> %s" % (len(out), CACHE_BAL))
    return len(out)


# ---------------------------------------------------------------------------- 缓存读取
def _read_jsonl(path):
    rows = []
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    return rows


# ---------------------------------------------------------------------------- 写库
def load(db_path, fetch=False, dry_run=False):
    con = sqlite3.connect(db_path)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    # 库内 A 股 universe（排除 US 等非 A 股）
    universe = {}
    for r in cur.execute("SELECT code,name,market,industry FROM stocks WHERE market IN ('SH','SZ','BJ')"):
        universe[r["code"]] = dict(r)
    print("[universe] A 股（SH/SZ/BJ）%d 只；库内 stocks 总数 %d" % (
        len(universe), cur.execute("SELECT COUNT(*) FROM stocks").fetchone()[0]))

    cpd = _read_jsonl(CACHE_CPD)
    if fetch:
        fetch_cpd()
        cpd = _read_jsonl(CACHE_CPD)
    print("[cache] CPD 全量记录 %d 行" % len(cpd))

    # --- 建立 SECUCODE / 6 位代码 -> stocks.code 索引 ---
    code6_to_code = {}
    for code in universe:
        six = code.split(".")[0]
        code6_to_code.setdefault(six, code)

    # --- 按 SECURITY_CODE 取最新 REPORTDATE 行（同日期取 UPDATE_DATE 新者） ---
    latest = {}
    for rec in cpd:
        six = rec.get("SECURITY_CODE")
        if not six:
            continue
        key = (rec.get("REPORTDATE") or "", rec.get("UPDATE_DATE") or "")
        prev = latest.get(six)
        if prev is None or key > (prev.get("REPORTDATE") or "", prev.get("UPDATE_DATE") or ""):
            latest[six] = rec

    # --- CPD 匹配：优先 SECUCODE 精确，回退 6 位代码 ---
    matched = {}          # stocks.code -> board record
    for six, rec in latest.items():
        code = None
        sec = rec.get("SECUCODE")
        if sec and sec in universe:
            code = sec
        elif six in code6_to_code:
            code = code6_to_code[six]
        if code and code not in matched:
            matched[code] = rec

    # --- CPD 缺失个股走 balance 兜底 ---
    missing = [c.split(".")[0] for c in universe if c not in matched]
    print("[match] CPD 直接命中 %d；待 balance 兜底 %d" % (len(matched), len(missing)))
    bal = _read_jsonl(CACHE_BAL)
    if fetch and missing:
        bal_n = fetch_balance_backfill(missing)
        bal = _read_jsonl(CACHE_BAL)
    elif not bal and missing:
        print("[note] 无 balance 缓存且未指定 --fetch，缺失个股不臆造归类")

    for rec in bal:
        six = rec.get("SECURITY_CODE")
        code = code6_to_code.get(six)
        if code and code not in matched:
            matched[code] = {"source": "balance", **rec}

    # --- 汇总行业节点（按归一化名称合并：CPD 的 BK 代码与 balance 的数字代码指向同一行业时去重） ---
    # boards: norm_name -> {name, board_codes:set, sources:set}
    boards = {}
    name_of_code = {}
    for code, rec in matched.items():
        if rec.get("source") == "balance":
            bname = rec.get("INDUSTRY_NAME")
            bcode = rec.get("INDUSTRY_CODE")
            src = "RPT_DMSK_FN_BALANCE"
        else:
            bname = rec.get("BOARD_NAME") or rec.get("PUBLISHNAME")
            bcode = rec.get("BOARD_CODE")
            src = "RPT_LICO_FN_CPD"
        if not bname:
            continue
        norm = bname.strip()
        node = boards.setdefault(norm, {"name": norm, "board_codes": set(), "sources": set()})
        if bcode:
            node["board_codes"].add(str(bcode))
        node["sources"].add(src)
        name_of_code[code] = norm

    print("[build] 命中个股 %d， distinct 行业节点 %d" % (len(matched), len(boards)))

    if dry_run:
        cov = len(matched)
        print("[dry-run] 覆盖率 %d / %d (%.2f%%)" % (cov, len(universe), 100 * cov / max(1, len(universe))))
        con.close()
        return {"matched": cov, "universe": len(universe), "boards": len(boards)}

    now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")

    # --- 写 industries（幂等：按 name UPSERT；parent 暂不臆造） ---
    existing = {r["name"]: r["id"] for r in cur.execute("SELECT id,name FROM industries")}
    iid_by_name = {}
    for norm, node in boards.items():
        if norm in existing:
            iid_by_name[norm] = existing[norm]
            continue
        codes = "/".join(sorted(node["board_codes"]))
        srcs = "/".join(sorted(node["sources"]))
        cur.execute(
            "INSERT INTO industries(name,parent_id,level,definition,source_id,created_at,updated_at) "
            "VALUES(?,?,?,?,?,?,?)",
            (norm, None, 1,
             "东财行业板块；板块代码=%s；口径来源=%s（datacenter-web，2026-12-12 采集）。"
             "注：所取接口未提供父级行业字段，未臆造上级归属，故本节点为根节点。" % (codes, srcs),
             None, now, now))
        iid_by_name[norm] = cur.lastrowid
        existing[norm] = cur.lastrowid

    # --- 写 stock_industries（幂等：PK(code,iid)） ---
    n_link = 0
    for code, norm in name_of_code.items():
        iid = iid_by_name[norm]
        rec = matched[code]
        src = "RPT_DMSK_FN_BALANCE" if rec.get("source") == "balance" else "RPT_LICO_FN_CPD"
        note = "所属板块=%s；来源=%s；报告期=%s" % (
            norm, src, rec.get("REPORTDATE") or rec.get("REPORT_DATE") or "")
        cur.execute(
            "INSERT OR IGNORE INTO stock_industries"
            "(code,iid,role,revenue_share,note,source_id,confidence,created_at) "
            "VALUES(?,?,?,?,?,?,?,?)",
            (code, iid, None, None, note, None, 0.8, now))
        n_link += cur.rowcount

    con.commit()
    print("[write] industries 现有 %d 行；stock_industries 新写/命中 %d 行" % (
        cur.execute("SELECT COUNT(*) FROM industries").fetchone()[0], n_link))
    con.close()
    return {"matched": len(matched), "universe": len(universe), "boards": len(boards), "links": n_link}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True, help="目标 sqlite 路径（务必用 scratch 副本）")
    ap.add_argument("--fetch", action="store_true", help="联网抓取并刷新缓存后写库")
    ap.add_argument("--dry-run", action="store_true", help="只统计不写库")
    args = ap.parse_args()
    if not os.path.exists(args.db):
        print("[error] db 不存在: %s" % args.db, file=sys.stderr)
        sys.exit(2)
    res = load(args.db, fetch=args.fetch, dry_run=args.dry_run)
    print("[done]", json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
