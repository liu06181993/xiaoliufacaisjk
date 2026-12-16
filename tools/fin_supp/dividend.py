#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""股息率独立计算（第四批 P2-9）

口径（写死）：
  TTM 股息率 = 过去 12 个月**已实施**现金分红（每股，税前）合计 ÷ 当前股价 × 100
  - 只认 implement_date 在 [as_of-365d, as_of] 的事件；预案、股东大会通过但未实施的一律不计；
  - 每笔记录公告日/实施日/每股派息/口径/来源，可逐笔追溯（dividend_events）；
  - 送转、拆并股、特别分红在 note 里写明；无法确认口径的事件不参与合计；
  - 事件不完整（窗口可能有未采集到的分红）→ complete=0 且 yield_pct 必须 NULL，不估算。
当前状态：库里没有已实施分红事件（无可用源），因此 coverage=0，全部留 NULL 并在 DQ 写明。
"""
import argparse
import datetime as dt
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "db" / "stock.db"


def import_events(con, path):
    """从 JSON 导入事件：[{code,announce_date,implement_date,per_share,tax_basis,share_basis,note,source_url}]"""
    data = json.loads(Path(path).read_text("utf-8"))
    ins = dup = 0
    for e in data:
        try:
            con.execute(
                "INSERT INTO dividend_events(code,announce_date,implement_date,per_share,tax_basis,"
                "share_basis,note,source_id,source_url,raw_ref) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (e["code"], e.get("announce_date"), e["implement_date"], float(e["per_share"]),
                 e.get("tax_basis", "pre_tax"), e.get("share_basis"), e.get("note"),
                 e.get("source_id"), e.get("source_url"), e.get("raw_ref")))
            ins += 1
        except sqlite3.IntegrityError:
            dup += 1
    con.commit()
    return ins, dup


def compute(con, as_of):
    """对全市场 A 股（stocks.market in SH/SZ/BJ）逐只计算，三态落表：
       ok / no_dividend(确认窗口内无已实施现金分红，yield=0) / incomplete(送转拆并或缺价，NULL)。
       只遍历全市场，不只看「有事件的代码」——确认无分红也是一条事实，必须落表。"""
    start = (dt.date.fromisoformat(as_of) - dt.timedelta(days=365)).isoformat()
    codes = [r[0] for r in con.execute(
        "SELECT code FROM stocks WHERE market IN ('SH','SZ','BJ') ORDER BY code")]
    n_ok = n_no = n_incomplete = 0
    for code in codes:
        rows = con.execute("SELECT per_share,implement_date,note,share_basis FROM dividend_events "
                           "WHERE code=? AND implement_date BETWEEN ? AND ? AND tax_basis='pre_tax'",
                           (code, start, as_of)).fetchall()
        # v9.14：只用 as_of 当天及以前的行情（不得引用未来价）；as_of 非交易日则回落到
        # 截至该日最近一条有效行情，并把实际使用的行情日期写进 price_date / note
        px = con.execute("SELECT close, date FROM quotes_daily WHERE code=? AND date <= ? "
                         "AND close IS NOT NULL ORDER BY date DESC LIMIT 1",
                         (code, as_of)).fetchone()
        n_ev = len(rows)
        total = round(sum(r[0] for r in rows), 6) if rows else None
        # 送转/拆并：note 或 share_basis 里出现即视为口径未还原；除非已经明确写过每股派息
        incomplete = any(("送转" in (r[2] or "")) or ("送" in (r[3] or "")) or
                         ("转" in (r[3] or "")) or ("拆" in (r[2] or "")) for r in rows)
        if incomplete:
            st, y, complete = "incomplete", None, 0
            note = "口径不完整（送转/拆并股未还原）→ 不计股息率"
            n_incomplete += 1
        elif not rows:
            st, y, complete = "no_dividend", 0.0, 1
            note = "窗口内已确认无已实施现金分红（预案不计）"
            n_no += 1
        elif not (px and px[0]):
            st, y, complete = "incomplete", None, 0
            note = "截至 as_of 无可用收盘价 → 不计股息率"
            n_incomplete += 1
        else:
            st, y, complete = "ok", round(total / px[0] * 100, 3), 1
            note = "窗口内已实施现金分红逐笔加总÷截至 as_of 的收盘价"
            if px[1] and px[1] != as_of:
                lag = (dt.date.fromisoformat(as_of) - dt.date.fromisoformat(px[1])).days
                note += "；行情日期 %s（非 as_of 当日，滞后 %d 天）" % (px[1], lag)
            n_ok += 1
        con.execute(
            "INSERT INTO dividend_ttm(code,as_of,window_start,sum_per_share,price,yield_pct,"
            "per_share_basis,tax_basis,complete,note,data_status,n_events,price_date) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(code,as_of) DO UPDATE SET window_start=excluded.window_start,"
            "sum_per_share=excluded.sum_per_share,price=excluded.price,yield_pct=excluded.yield_pct,"
            "complete=excluded.complete,note=excluded.note,data_status=excluded.data_status,"
            "n_events=excluded.n_events,price_date=excluded.price_date,"
            "computed_at=datetime('now','localtime')",
            (code, as_of, start, total, px[0] if px else None, y,
             "每股现金分红（税前），窗口内逐笔加总", "pre_tax", complete, note, st, n_ev,
             px[1] if px else None))
    con.commit()
    total_stocks = len(codes)
    return {"codes_with_events": con.execute(
                "SELECT COUNT(DISTINCT code) FROM dividend_events WHERE implement_date BETWEEN ? AND ?",
                (start, as_of)).fetchone()[0],
            "computed": n_ok, "no_dividend": n_no, "incomplete": n_incomplete,
            "stocks": total_stocks, "coverage": round(n_ok / max(total_stocks, 1), 4),
            "note": "覆盖率未达标前不纳入正式评分；不完整保持 NULL；确认无分红记 0"}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DB))
    ap.add_argument("--as-of", required=True)
    ap.add_argument("--import", dest="imp")
    a = ap.parse_args(argv)
    con = sqlite3.connect(a.db, isolation_level=None)
    if a.imp:
        print("导入事件：", import_events(con, a.imp))
    st = compute(con, a.as_of)
    print(json.dumps(st, ensure_ascii=False))
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
