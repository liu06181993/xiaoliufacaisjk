#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 akshare 拉取权威基础数据：
  1. 同花顺概念板块全表（375 个，含板块代码）
  2. 上交所 / 深交所 / 北交所官方 A 股列表（代码、简称、上市日期、深市行业门类）

输出：ingest/ths/boards_ak.json、ingest/ths/stocks_ak.json
"""
import json
import pathlib
import time

import akshare as ak

OUT = pathlib.Path(__file__).resolve().parent.parent / "ingest" / "ths"
OUT.mkdir(parents=True, exist_ok=True)


def to_records(df):
    recs = []
    for row in df.to_dict("records"):
        recs.append({k: (v.isoformat() if hasattr(v, "isoformat") else v) for k, v in row.items()})
    return recs


def main():
    boards = to_records(ak.stock_board_concept_name_ths())
    (OUT / "boards_ak.json").write_text(
        json.dumps([{"board_code": str(b["code"]), "name": b["name"]} for b in boards],
                   ensure_ascii=False, indent=1), "utf-8")
    print("概念板块 %d 个" % len(boards), flush=True)
    time.sleep(1)

    stocks = []
    for symbol in ("主板A股", "科创板"):
        df = ak.stock_info_sh_name_code(symbol=symbol)
        for r in to_records(df):
            stocks.append({"code": str(r["证券代码"]), "name": r["证券简称"],
                           "market": "SH", "listing_date": str(r.get("上市日期") or ""),
                           "board": symbol, "industry": ""})
        print("上交所 %s %d 只" % (symbol, len(df)), flush=True)
        time.sleep(1)

    df = ak.stock_info_sz_name_code(symbol="A股列表")
    sz = to_records(df)
    for r in sz:
        stocks.append({"code": str(r["A股代码"]), "name": r["A股简称"],
                       "market": "SZ", "listing_date": str(r.get("A股上市日期") or ""),
                       "board": r.get("板块") or "", "industry": r.get("所属行业") or ""})
    print("深交所 %d 只" % len(sz), flush=True)
    time.sleep(1)

    try:
        df = ak.stock_info_bj_name_code()
        bj = to_records(df)
        cols = df.columns.tolist()
        for r in bj:
            code = str(r.get("证券代码") or "").strip()
            name = str(r.get("证券简称") or "").strip()
            date = str(r.get("上市日期") or "")
            stocks.append({"code": code, "name": name, "market": "BJ",
                           "listing_date": date, "board": "北交所", "industry": ""})
        print("北交所 %d 只（字段 %s）" % (len(bj), cols), flush=True)
    except Exception as e:
        print("北交所失败：", str(e)[:160])

    seen, uniq = set(), []
    for s in stocks:
        if len(s["code"]) == 6 and s["code"] not in seen:
            seen.add(s["code"])
            uniq.append(s)
    (OUT / "stocks_ak.json").write_text(json.dumps(uniq, ensure_ascii=False, indent=1), "utf-8")
    by = {}
    for s in uniq:
        by[s["market"]] = by.get(s["market"], 0) + 1
    print("A 股合计 %d 只 %s" % (len(uniq), by))


if __name__ == "__main__":
    main()
