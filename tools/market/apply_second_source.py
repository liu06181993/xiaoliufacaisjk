#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把新浪第二源快照应用到主库并跑字段级质量核验（幂等、单事务）。

由调度方在主库执行；本脚本**不抓取**，只读 phase3b/second_source/sina_<date>.json。

行为：
  1. 注册/复用新浪 source（publisher=新浪财经，host=hq.sinajs.cn，与腾讯独立；
     绝不复用主源 source_id=5619）；
  2. 读 sina_<date>.json 构造 second 字典，调 quality.assess（ON CONFLICT 幂等，
     assess 自身 BEGIN/COMMIT 单事务）；
  3. 打印 verified / single / conflict / missing / stale 统计。

纪律（写死）：
  - 单源或同源回退绝不标 verified；
  - 新浪快照为空/大面积缺失时直接报错退出，不伪造、不硬塞；
  - 本脚本不写 quotes_daily 行情值，只经 assess 写 quote_quality 与
    quotes_daily.quality_* 留痕。

用法：
  python3 tools/market/apply_second_source.py --date 2026-12-11
  python3 tools/market/apply_second_source.py --date 2026-12-11 --db db/stock.db
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from ingest.market import quality as Q  # noqa: E402
from ingest.market.adapters import sina_snapshot  # noqa: E402
from ingest.market.common import ensure_source  # noqa: E402

DEFAULT_DB = ROOT / "db" / "stock.db"
DEFAULT_OUT = ROOT / "phase3b" / "second_source"

SINA_META = {
    "kind": "行情源",
    "title": "新浪行情·个股快照(hq.sinajs.cn)",
    "publisher": "新浪财经",
    "url": "https://hq.sinajs.cn/",
    "credibility": "B",
    "fingerprint": "market:sina_snapshot:phase3b",
}


def ensure_sina_source(con):
    """注册或复用新浪 source，返回 source_id（不复用腾讯 5619）。"""
    return ensure_source(
        con, SINA_META["kind"], SINA_META["title"], SINA_META["publisher"],
        url=SINA_META["url"], credibility=SINA_META["credibility"],
        fingerprint=SINA_META["fingerprint"])


def load_sina_rows(json_path):
    payload = json.loads(Path(json_path).read_text(encoding="utf-8"))
    rows = []
    for code, r in payload["rows"].items():
        rows.append({
            "code": code, "open": r.get("open"), "high": r.get("high"),
            "low": r.get("low"), "close": r.get("close"),
            "volume": r.get("volume"), "amount": r.get("amount"),
        })
    return payload.get("date"), rows


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="目标交易日 YYYY-MM-DD")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--json", default=None,
                    help="新浪快照 JSON 路径，默认 phase3b/second_source/sina_<date>.json")
    a = ap.parse_args(argv)

    json_path = Path(a.json) if a.json else DEFAULT_OUT / f"sina_{a.date}.json"
    if not json_path.exists():
        print(f"[apply_second_source] 找不到快照 {json_path}，退出（不伪造数据）",
              file=sys.stderr)
        return 2

    snap_date, rows = load_sina_rows(json_path)
    if not rows:
        print(f"[apply_second_source] 快照 {json_path} 为空，退出（单源不标 verified）",
              file=sys.stderr)
        return 2
    if snap_date and snap_date != a.date:
        print(f"[apply_second_source] 快照日期 {snap_date} != 目标 {a.date}，退出",
              file=sys.stderr)
        return 2

    # assess 需要 autocommit 连接（其自身 BEGIN/COMMIT）
    con = sqlite3.connect(a.db, isolation_level=None, timeout=30)
    con.row_factory = sqlite3.Row
    try:
        sina_id = ensure_sina_source(con)
        second = sina_snapshot.build_second(rows, sina_id, SINA_META["title"])
        stat = Q.assess(con, a.date, second=second)
    finally:
        con.close()

    print("[apply_second_source] 完成：")
    print(json.dumps({
        "date": a.date,
        "sina_source_id": sina_id,
        "codes": stat["codes"],
        "fields": stat["fields"],
        "verified": stat["verified"],
        "single": stat["single"],
        "conflict": stat["conflict"],
        "missing": stat["missing"],
        "stale": stat["stale"],
    }, ensure_ascii=False, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
