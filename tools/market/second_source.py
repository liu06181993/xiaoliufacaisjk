#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第二独立源（新浪 hq.sinajs.cn）全量快照抓取与落盘。

职责（只读主库，不写 quotes_daily / quote_quality）：
  1. 读 db/stock.db 的 stocks（market IN SH/SZ/BJ）作为股票池；
  2. 调 ingest.market.adapters.sina_snapshot 抓全量快照（≤500/批，批间 0.3s，
     3 次重试退避，Referer + GBK）；原始响应落 phase3b/second_source/raw/；
  3. 批次日期校验：响应日期 != 目标交易日 → 整批丢弃并记录，不许硬塞；
  4. 去重后输出 phase3b/second_source/sina_<date>.json：
     {"date", "source": "sina_hq",
      "rows": {code: {open, high, low, close, volume, amount,
                      prev_close, pct_chg, time}}}；
  5. 新浪大面积 403/空 → 如实标 degraded 并给出 gtimg 同源回退方案
     （回退只标 single_source，绝不标 verified），不伪造数据。

用法：
  python3 tools/market/second_source.py --date 2026-12-11
  python3 tools/market/second_source.py                 # 默认取主库最新交易日
  python3 tools/market/second_source.py --db db/stock.db --out phase3b/second_source
"""
import argparse
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ingest.market.adapters import sina_snapshot  # noqa: E402

DEFAULT_DB = ROOT / "db" / "stock.db"
DEFAULT_OUT = ROOT / "phase3b" / "second_source"
# 覆盖率低于该比例判定新浪退化（大面积 403/空），走如实报告 + 回退方案
DEGRADED_RATIO = 0.5


def latest_trade_date(db_path):
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    row = con.execute("SELECT MAX(date) FROM quotes_daily").fetchone()
    con.close()
    return row[0]


def load_universe(db_path):
    """股票池：stocks.market IN (SH,SZ,BJ)；只读。返回 [(code, name, market), ...]。"""
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    rows = con.execute(
        "SELECT code, name, market FROM stocks "
        "WHERE market IN ('SH','SZ','BJ') ORDER BY market, code").fetchall()
    con.close()
    return [(r[0], r[1], r[2]) for r in rows]


def fetch_sina(trade_date, universe, raw_dir):
    """调适配器抓取；返回 (rows, meta)。meta 含 failed/rejected 批次与覆盖计数。"""
    payload = sina_snapshot.fetch(trade_date, universe, raw_dir=raw_dir)
    rows, line_rejected = sina_snapshot.parse(payload, trade_date)
    # 去重：同码后写覆盖先写（快照批内不会重复，保险起见）
    dedup = {}
    for r in rows:
        dedup[r["code"]] = r
    meta = {
        "batches_ok": payload["n_ok"],
        "failed_batches": payload["failed_batches"],
        "rejected_batches": payload["rejected_batches"],
        "line_rejected": line_rejected,
        "raw_dir": str(raw_dir.relative_to(ROOT)),
    }
    return dedup, meta


def build_output(trade_date, rows):
    out_rows = {}
    for code, r in rows.items():
        out_rows[code] = {
            "open": r["open"],
            "high": r["high"],
            "low": r["low"],
            "close": r["close"],
            "volume": r["volume"],          # 手（股/100）
            "amount": r["amount"],          # 元
            "prev_close": r["prev_close"],
            "pct_chg": r["pct_chg"],        # 4 位小数
            "time": r["time"],
        }
    return {"date": trade_date, "source": "sina_hq", "rows": out_rows}


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--date", default=None, help="目标交易日 YYYY-MM-DD，默认主库最新日")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--min-coverage", type=float, default=DEGRADED_RATIO)
    a = ap.parse_args(argv)

    trade_date = a.date or latest_trade_date(a.db)
    out_dir = Path(a.out)
    raw_dir = out_dir / "raw"
    out_dir.mkdir(parents=True, exist_ok=True)

    universe = load_universe(a.db)
    print(f"[second_source] 股票池 {len(universe)} 只，目标交易日 {trade_date}")

    rows, meta = fetch_sina(trade_date, universe, raw_dir)
    coverage = len(rows) / len(universe) if universe else 0.0
    status = "ok" if coverage >= a.min_coverage else "degraded"

    manifest = {
        "date": trade_date,
        "source": "sina_hq",
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime()),
        "universe": len(universe),
        "covered": len(rows),
        "coverage_ratio": round(coverage, 4),
        "status": status,
        **meta,
    }

    if status == "degraded":
        # 不伪造：如实记录，并给出 gtimg 同源回退方案（回退后 assess 仍判 single_source）
        manifest["degraded_note"] = (
            "新浪 hq.sinajs.cn 覆盖率 %.2f%%（<%.0f%%），疑似大面积 403/空或被限流。"
            "禁止把空快照标 verified；可改用 qt.gtimg.cn（gtimg，与主源同属腾讯家族，"
            "publisher/host 同源）回退取数，但 assess 会因同源判为 single_source，"
            "不得标 verified。" % (coverage * 100, a.min_coverage * 100))
        print("[second_source] 警告：%s" % manifest["degraded_note"])

    payload = build_output(trade_date, rows)
    out_path = out_dir / f"sina_{trade_date}.json"
    out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    mani_path = out_dir / f"sina_{trade_date}_manifest.json"
    mani_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"[second_source] 落盘 {out_path.relative_to(ROOT)}：覆盖 {len(rows)}/"
          f"{len(universe)}（{coverage * 100:.2f}%%），状态 {status}")
    if meta["failed_batches"]:
        print(f"[second_source] 网络失败批次 {len(meta['failed_batches'])} 个："
              f"{meta['failed_batches'][:3]}")
    if meta["rejected_batches"]:
        print(f"[second_source] 日期不符整批丢弃 {len(meta['rejected_batches'])} 个："
              f"{meta['rejected_batches'][:3]}")
    return 0 if status == "ok" else 2


if __name__ == "__main__":
    sys.exit(main())
