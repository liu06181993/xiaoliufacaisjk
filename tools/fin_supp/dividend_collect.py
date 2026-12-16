#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发财数据助手 · TTM 已实施现金分红事件采集（第四批 P2-9 配套，展示用，不进评分）。

数据源：东方财富 datacenter 分红送配报表 RPT_SHAREBONUS_DET
  GET https://datacenter-web.eastmoney.com/api/data/v1/get
      reportName=RPT_SHAREBONUS_DET&columns=ALL&pageSize=500&pageNumber=N
      sortColumns=EX_DIVIDEND_DATE&sortTypes=-1
      filter=(EX_DIVIDEND_DATE>='YYYY-MM-DD')(EX_DIVIDEND_DATE<='YYYY-MM-DD')

口径（与 tools/fin_supp/dividend.py 计算口径一致，本脚本只负责取事件）：
  - 只取 ASSIGN_PROGRESS='实施分配' 且 EX_DIVIDEND_DATE（除权除息日）落在
    [as_of-365d, as_of] 的记录；预案、股东大会通过未实施一律不取；
  - PRETAX_BONUS_RMB 为「每 10 股税前派息（元）」，每股 = ÷10；
  - 纯送转（无现金，PRETAX_BONUS_RMB 为空/0）不进事件表（per_share 不可为空），
    仅在 meta 里计数说明；
  - 现金 + 送/转 组合：现金照常记录，note 带「送转」标记，交由 dividend.py
    按既有口径判 incomplete（不做股本还原，yield 保持 NULL）；
  - 同一除权日多次分红（年报+季报同除权日）不合并为一行，逐笔保留，由计算侧加总；
    去重键 = code + implement_date + per_share（与 dividend_events 唯一约束对齐）。

硬约束：
  - 不写主库 db/stock.db（本脚本不连库）；不改 android/ 与 app.js；
  - 接口失败重试 3 次退避；分页必须翻完并核对 count(=total)；
  - 不估算、不填充。

输出（默认 ROOT/phase3b/dividend/）：
  - dividend_events.json   事件数组（供 dividend.py --import 导入，纯 list）
  - dividend_events_meta.json  去重键说明、条数统计、字段映射、抓取与重试台账
  - raw/  原始分页 JSON 存档（审计追溯）
"""
import argparse
import datetime as dt
import json
import pathlib
import time
import urllib.parse

import requests
import urllib3

urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

ROOT = pathlib.Path(__file__).resolve().parents[2]
OUTDIR = ROOT / "phase3b" / "dividend"
RAW = OUTDIR / "raw"

API = "https://datacenter-web.eastmoney.com/api/data/v1/get"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
    "Referer": "https://data.eastmoney.com/",
}
PAGE_SIZE = 500
MAX_TRIES = 3
BACKOFF = (1.5, 3.0, 6.0)  # 秒，逐次退避


# ---------------------------------------------------------------------------
# 字段映射（已用原始 JSON 多页逐条核对后固定，见 dividend_report.md 附录）
#   SECURITY_CODE       6 位代码
#   SECUCODE            带后缀代码（600519.SH / 000001.SZ / 920xxx.BJ），直接采用
#   SECURITY_NAME_ABBR  证券简称
#   PRETAX_BONUS_RMB    每 10 股税前派息（元）→ 每股 ÷10
#   EX_DIVIDEND_DATE    除权除息日（=实施日 implement_date）
#   EQUITY_RECORD_DATE  股权登记日（仅追溯，不入事件表）
#   PLAN_NOTICE_DATE    分配预案/方案公告日（追溯）
#   NOTICE_DATE         实施公告日（= announce_date，预案公告日 PLAN_NOTICE_DATE 为兜底）
#   IMPL_PLAN_PROFILE   完整方案说明（如 10派0.80元(含税,扣税后0.72元)）
#   BONUS_RATIO         送股比例（每 10 股送，未分配利润转增）
#   IT_RATIO            转增比例（每 10 股转，资本公积）
#   BONUS_IT_RATIO      送+转合计（BONUS_RATIO / IT_RATIO 单独出现时的同值）
#   ASSIGN_PROGRESS     分配进度，仅取「实施分配」
# ---------------------------------------------------------------------------

def api_get_page(page, fil, tries=MAX_TRIES):
    """拉单页，重试 3 次指数退避；成功返回 result dict，失败抛 RuntimeError。"""
    params = {
        "reportName": "RPT_SHAREBONUS_DET",
        "columns": "ALL",
        "pageNumber": page,
        "pageSize": PAGE_SIZE,
        "sortColumns": "EX_DIVIDEND_DATE",
        "sortTypes": "-1",
        "filter": fil,
    }
    last = None
    for k in range(tries):
        try:
            r = requests.get(API, params=params, headers=HEADERS, verify=False, timeout=60)
            if r.status_code == 200:
                j = r.json()
                if j.get("success") and j.get("result"):
                    return j["result"]
                last = "success=%s message=%s" % (j.get("success"), j.get("message"))
            else:
                last = "HTTP %s" % r.status_code
        except Exception as e:  # noqa: BLE001
            last = "%s: %s" % (type(e).__name__, e)
        if k < tries - 1:
            time.sleep(BACKOFF[k])
    raise RuntimeError("page %s 抓取失败（重试%d次）: %s" % (page, tries, last))


def fetch_window(label, start, end, raw_dir, ledger):
    """翻完全部分页，核对 count(=total)。返回 (rows, meta)。"""
    fil = "(EX_DIVIDEND_DATE>='%s')(EX_DIVIDEND_DATE<='%s')" % (start, end)
    rows = []
    page = 1
    total_count = None
    pages = None
    raw_dir.mkdir(parents=True, exist_ok=True)
    while True:
        res = api_get_page(page, fil)
        data = res.get("data") or []
        (raw_dir / ("%s_p%03d.json" % (label, page))).write_text(
            json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
        rows.extend(data)
        if total_count is None:
            total_count = res.get("count")
            pages = res.get("pages")
        ledger.append({"window": label, "page": page, "rows": len(data),
                       "count": total_count, "pages": pages})
        if page >= pages:
            break
        page += 1
        time.sleep(0.4)
    # 核对：收集条数 == count
    ok = len(rows) == total_count
    return rows, {"window": label, "start": start, "end": end,
                  "total_count": total_count, "pages": pages,
                  "collected": len(rows), "total_match": ok}


def norm_date(v):
    return (str(v)[:10]) if v else None


def build_event(r):
    """单行 → 事件 dict；纯送转无现金返回 None。"""
    code = r.get("SECUCODE")
    pretax10 = r.get("PRETAX_BONUS_RMB")
    # 纯送转（无现金）：不进事件表
    if pretax10 is None or pretax10 <= 0:
        return None, "pure_transfer"

    per_share = round(pretax10 / 10.0, 6)
    plan = r.get("IMPL_PLAN_PROFILE") or ""
    bonus = r.get("BONUS_RATIO")      # 送
    transfer = r.get("IT_RATIO")       # 转
    has_bonus = bonus not in (None, 0)
    has_transfer = transfer not in (None, 0)

    # share_basis：现金口径说明
    share_basis = "每10股派%.4g元(税前)→%.6f元/股" % (pretax10, per_share)
    extra = []
    if has_bonus:
        extra.append("另10送%s股(送股未还原)" % bonus)
    if has_transfer:
        extra.append("另10转%s股(转增未还原)" % transfer)
    if extra:
        share_basis += "；" + "；".join(extra)

    # note：现金+送/转 组合必须含「送转」字面，供 dividend.py 既有口径判 incomplete
    note = None
    if has_bonus or has_transfer:
        note = ("送转：%s；现金派息随附送/转股，未做股本还原，按既有口径不计收益率"
                "（yield 保持 NULL）" % plan)

    # 可追溯 API URL（按本行长参数重建）
    q = urllib.parse.urlencode({
        "reportName": "RPT_SHAREBONUS_DET", "columns": "ALL",
        "SECURITY_CODE": r.get("SECURITY_CODE"),
        "EX_DIVIDEND_DATE": norm_date(r.get("EX_DIVIDEND_DATE")),
    })
    source_url = API + "?" + q

    return {
        "code": code,
        "announce_date": norm_date(r.get("NOTICE_DATE")) or norm_date(r.get("PLAN_NOTICE_DATE")),
        "implement_date": norm_date(r.get("EX_DIVIDEND_DATE")),
        "per_share": per_share,
        "tax_basis": "pre_tax",
        "share_basis": share_basis,
        "note": note,
        "source_url": source_url,
    }, "cash"


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default="2026-12-11")
    ap.add_argument("--outdir", default=str(OUTDIR))
    ap.add_argument("--no-prev", action="store_true",
                    help="不抓上一交叉核对段（2024-12-12~2025-12-11）")
    a = ap.parse_args(argv)

    outdir = pathlib.Path(a.outdir)
    outdir.mkdir(parents=True, exist_ok=True)
    raw = outdir / "raw"
    ledger = []

    as_of = dt.date.fromisoformat(a.as_of)
    win_start = (as_of - dt.timedelta(days=365)).isoformat()

    # 1) TTM 窗口
    ttm_rows, ttm_meta = fetch_window("ttm", win_start, a.as_of, raw / "ttm", ledger)
    print("[TTM] %s~%s total=%s collected=%s match=%s" % (
        win_start, a.as_of, ttm_meta["total_count"], ttm_meta["collected"],
        ttm_meta["total_match"]))

    # 2) 上一交叉核对段（仅计数，不导入、不进 events.json）
    prev_meta = None
    if not a.no_prev:
        p_end = (as_of - dt.timedelta(days=365)).isoformat()
        p_start = (dt.date.fromisoformat(p_end) - dt.timedelta(days=365)).isoformat()
        prev_rows, prev_meta = fetch_window("prev", p_start, p_end, raw / "prev", ledger)
        prev_meta["note"] = "交叉核对段，仅计数，不导入 dividend_events"
        print("[PREV] %s~%s total=%s collected=%s match=%s" % (
            p_start, p_end, prev_meta["total_count"], prev_meta["collected"],
            prev_meta["total_match"]))

    # 3) 逐行映射
    events = []
    skipped = {"pure_transfer": 0, "not_implemented": 0, "bad_code": 0}
    status_count = {"cash": 0, "pure_transfer": 0}
    seen = {}
    dup = 0
    for r in ttm_rows:
        # 只认已实施
        if r.get("ASSIGN_PROGRESS") != "实施分配":
            skipped["not_implemented"] += 1
            continue
        code = r.get("SECUCODE") or ""
        if not code or not code.endswith((".SH", ".SZ", ".BJ")):
            skipped["bad_code"] += 1
            continue
        ev, kind = build_event(r)
        status_count[kind] = status_count.get(kind, 0) + 1
        if ev is None:
            skipped["pure_transfer"] += 1
            continue
        # 去重键 code+implement_date+per_share
        dk = "%s|%s|%s" % (ev["code"], ev["implement_date"], ev["per_share"])
        if dk in seen:
            dup += 1
            continue
        seen[dk] = True
        events.append(ev)

    events.sort(key=lambda e: (e["code"], e["implement_date"]))

    # 4) 落盘：events 纯 list（供 dividend.py --import），meta 单独文件
    (outdir / "dividend_events.json").write_text(
        json.dumps(events, ensure_ascii=False, indent=1), "utf-8")

    distinct_codes = sorted({e["code"] for e in events})
    meta = {
        "as_of": a.as_of,
        "window_start": win_start,
        "window_end": a.as_of,
        "source": "东方财富 datacenter RPT_SHAREBONUS_DET",
        "api": API,
        "dedup_key": "code + implement_date + per_share（与 dividend_events UNIQUE(code,implement_date,per_share,tax_basis) 对齐）",
        "field_mapping": {
            "code": "SECUCODE（带 .SH/.SZ/.BJ 后缀）",
            "announce_date": "NOTICE_DATE 实施公告日（兜底 PLAN_NOTICE_DATE）",
            "implement_date": "EX_DIVIDEND_DATE 除权除息日",
            "per_share": "PRETAX_BONUS_RMB（每10股税前派息元）÷10",
            "tax_basis": "pre_tax（税前）",
            "share_basis": "每10股派X元(税前)→每股；附记送/转比例",
            "note": "现金+送/转组合带「送转」标记；纯现金无 note",
            "source_url": "datacenter API（含 SECURITY_CODE 与 EX_DIVIDEND_DATE 可复现）",
        },
        "rows_ttm_raw": ttm_meta,
        "rows_prev_crosscheck": prev_meta,
        "stats": {
            "ttm_raw_rows": ttm_meta["collected"],
            "events_exported": len(events),
            "distinct_codes_with_cash": len(distinct_codes),
            "skipped_pure_transfer_no_cash": skipped["pure_transfer"],
            "skipped_not_implemented": skipped["not_implemented"],
            "skipped_bad_code": skipped["bad_code"],
            "exact_duplicate_on_dedup_key": dup,
        },
        "fetch_ledger": ledger,
        "note": ("只计已实施现金分红，预案不计；纯送转无现金不进事件表；"
                 "本数据只做展示，不进入 valuation_risk 与正式评分。"),
    }
    (outdir / "dividend_events_meta.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=1), "utf-8")

    print("[OUT] events=%d codes=%d skipped_pure_transfer=%d dup=%d" % (
        len(events), len(distinct_codes), skipped["pure_transfer"], dup))
    print("[OUT] %s" % outdir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
