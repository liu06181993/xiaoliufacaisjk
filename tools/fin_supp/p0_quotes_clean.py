#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
P0 估值字段清洗 loader（quotes_daily 专用，幂等）

职责边界（硬约束）：
  - 只写 quotes_daily 的 pe_ttm / pe_ttm_raw / pe_flag 三列；
  - 不碰 financials / company_business / stock_industries / industries 四张表；
  - 不改 tools/opportunity/*.py、config/scoring.json、android/；
  - 不在主库执行写操作，--db 指向谁就处理谁（主库请只做 --dry-run）。

清洗口径（用户已确认）：
  - 新增 pe_ttm_raw REAL：清洗前的 pe_ttm 原值快照，只回填一次，后续永不覆盖；
  - 新增 pe_flag TEXT：loss / outlier / ok；
  - pe_ttm_raw <= 0（亏损）  -> pe_ttm 置 NULL（不填 0），pe_flag='loss'（信号必须保留）；
  - pe_ttm_raw > 300（极端高 PE）-> pe_ttm 保留原值，pe_flag='outlier'（打分维度排除）；
  - 0 < pe_ttm_raw <= 300   -> pe_ttm 保留原值，pe_flag='ok'；
  - pe_ttm_raw IS NULL（从未有 PE）-> 原样不动，pe_flag 留 NULL。

幂等性：分类一律以 pe_ttm_raw 为准（不是被清洗过的 pe_ttm），重复执行结果一致。

用法：
  python3 tools/fin_supp/p0_quotes_clean.py --db audit_rec/scratch_p0/stock.db
  python3 tools/fin_supp/p0_quotes_clean.py --db db/stock.db --dry-run
  python3 tools/fin_supp/p0_quotes_clean.py --db <copy> --stats
"""

import argparse
import datetime
import hashlib
import json
import os
import sqlite3
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
DEFAULT_DB = os.path.join(REPO_ROOT, "db", "stock.db")
LOG_DIR = os.path.join(REPO_ROOT, "ingest", "fin_supp", "p0")

PE_OUTLIER = 300.0  # PE > 300 记 outlier，原值保留


def ensure_columns(con):
    """pe_ttm_raw / pe_flag 不存在则补列；已存在则跳过（幂等）。"""
    cur = con.cursor()
    cols = {r[1] for r in cur.execute("PRAGMA table_info(quotes_daily)")}
    added = []
    if "pe_ttm_raw" not in cols:
        cur.execute("ALTER TABLE quotes_daily ADD COLUMN pe_ttm_raw REAL")
        added.append("pe_ttm_raw")
    if "pe_flag" not in cols:
        cur.execute("ALTER TABLE quotes_daily ADD COLUMN pe_flag TEXT")
        added.append("pe_flag")
    return added


def backfill_raw(con):
    """pe_ttm_raw 为空而 pe_ttm 非空时，用原值回填；已回填过的不覆盖。返回回填行数。"""
    cur = con.cursor()
    cur.execute(
        "UPDATE quotes_daily SET pe_ttm_raw = pe_ttm "
        "WHERE pe_ttm_raw IS NULL AND pe_ttm IS NOT NULL"
    )
    return cur.rowcount


def classify(con, dry=False):
    """按 pe_ttm_raw 分类写回。返回各规则命中行数。"""
    cur = con.cursor()
    counts = {}
    if not dry:
        # 亏损：pe_ttm 置 NULL，pe_flag='loss'（loss 信号经 pe_flag 保留）
        cur.execute(
            "UPDATE quotes_daily SET pe_ttm = NULL, pe_flag = 'loss' "
            "WHERE pe_ttm_raw IS NOT NULL AND pe_ttm_raw <= 0"
        )
        counts["loss"] = cur.rowcount
        # 极端高 PE：原值保留，pe_flag='outlier'
        cur.execute(
            "UPDATE quotes_daily SET pe_ttm = pe_ttm_raw, pe_flag = 'outlier' "
            "WHERE pe_ttm_raw IS NOT NULL AND pe_ttm_raw > ?",
            (PE_OUTLIER,),
        )
        counts["outlier"] = cur.rowcount
        # 正常：原值保留，pe_flag='ok'
        cur.execute(
            "UPDATE quotes_daily SET pe_ttm = pe_ttm_raw, pe_flag = 'ok' "
            "WHERE pe_ttm_raw IS NOT NULL AND pe_ttm_raw > 0 AND pe_ttm_raw <= ?",
            (PE_OUTLIER,),
        )
        counts["ok"] = cur.rowcount
    else:
        # dry-run：库内可能还没有 pe_ttm_raw 列，直接按原 pe_ttm 预估命中数
        cols = {r[1] for r in cur.execute("PRAGMA table_info(quotes_daily)")}
        src = "pe_ttm_raw" if "pe_ttm_raw" in cols else "pe_ttm"
        checks = [
            ("loss", f"{src} IS NOT NULL AND {src} <= 0", ()),
            ("outlier", f"{src} IS NOT NULL AND {src} > ?", (PE_OUTLIER,)),
            ("ok", f"{src} IS NOT NULL AND {src} > 0 AND {src} <= ?", (PE_OUTLIER,)),
        ]
        for label, where, params in checks:
            cur.execute(f"SELECT COUNT(*) FROM quotes_daily WHERE {where}", params)
            counts[label] = cur.fetchone()[0]
    return counts


def distribution(con, label):
    """清洗前后分布快照，供报告核对。"""
    cur = con.cursor()
    snap = {"label": label}
    cols = {r[1] for r in cur.execute("PRAGMA table_info(quotes_daily)")}
    snap["rows_total"] = cur.execute("SELECT COUNT(*) FROM quotes_daily").fetchone()[0]
    snap["pe_ttm_notnull"] = cur.execute(
        "SELECT COUNT(*) FROM quotes_daily WHERE pe_ttm IS NOT NULL"
    ).fetchone()[0]
    snap["pe_ttm_null"] = snap["rows_total"] - snap["pe_ttm_notnull"]
    if "pe_ttm_raw" in cols:
        snap["pe_raw_notnull"] = cur.execute(
            "SELECT COUNT(*) FROM quotes_daily WHERE pe_ttm_raw IS NOT NULL"
        ).fetchone()[0]
    else:
        snap["pe_raw_notnull"] = None
    if "pe_flag" in cols:
        for flag in ("loss", "outlier", "ok"):
            snap[f"flag_{flag}"] = cur.execute(
                "SELECT COUNT(*) FROM quotes_daily WHERE pe_flag = ?", (flag,)
            ).fetchone()[0]
    else:
        for flag in ("loss", "outlier", "ok"):
            snap[f"flag_{flag}"] = None
    # 清洗后有效 PE（pe_ttm 非空）分位数
    rows = [r[0] for r in cur.execute(
        "SELECT pe_ttm FROM quotes_daily WHERE pe_ttm IS NOT NULL ORDER BY pe_ttm"
    )]
    if rows:
        snap["pe_valid_n"] = len(rows)
        snap["pe_valid_min"] = round(rows[0], 4)
        snap["pe_valid_max"] = round(rows[-1], 4)
        snap["pe_valid_median"] = round(rows[len(rows) // 2], 4)
        for q in (1, 5, 10, 25, 75, 90, 95, 99):
            idx = min(len(rows) - 1, int(len(rows) * q / 100))
            snap[f"pe_valid_P{q}"] = round(rows[idx], 4)
    return snap


def snapshot_hash(con):
    """(pe_ttm, pe_flag) 全表指纹，用于幂等校验；列缺失时按存在的列退化。"""
    cur = con.cursor()
    cols = {r[1] for r in cur.execute("PRAGMA table_info(quotes_daily)")}
    select_cols = [c for c in ("pe_ttm", "pe_flag") if c in cols]
    h = hashlib.sha256()
    if select_cols:
        sql = f"SELECT {', '.join(select_cols)} FROM quotes_daily ORDER BY date, code"
        for r in cur.execute(sql):
            h.update(repr(r).encode())
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description="P0 quotes_daily PE 清洗 loader（幂等）")
    ap.add_argument("--db", default=DEFAULT_DB, help="目标库路径（主库只允许 --dry-run）")
    ap.add_argument("--dry-run", action="store_true", help="只统计，不写库")
    ap.add_argument("--stats", action="store_true", help="打印分布快照后退出（配合 --db 任意库）")
    ap.add_argument("--allow-main-write", action="store_true",
                    help="【禁止使用】显式允许写主库；正常任务永不传入")
    args = ap.parse_args()

    db_real = os.path.realpath(args.db)
    main_real = os.path.realpath(DEFAULT_DB)
    if db_real == main_real and not args.dry_run and not args.allow_main_write:
        print("拒绝写主库：目标路径解析为主库 db/stock.db。写操作必须指向 scratch 副本。",
              file=sys.stderr)
        sys.exit(2)

    con = sqlite3.connect(args.db)
    con.row_factory = None

    if args.stats:
        print(json.dumps(distribution(con, "stats"), ensure_ascii=False, indent=2))
        con.close()
        return

    t0 = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    log = {"started_at": t0, "db": os.path.abspath(args.db), "dry_run": args.dry_run}

    pre = distribution(con, "before")
    log["before"] = pre

    if not args.dry_run:
        ensure_columns(con)
        log["backfilled_raw"] = backfill_raw(con)
    counts = classify(con, dry=args.dry_run)
    log["counts"] = counts
    if not args.dry_run:
        con.commit()

    log["after"] = distribution(con, "after")
    log["fingerprint_after"] = snapshot_hash(con)

    os.makedirs(LOG_DIR, exist_ok=True)
    with open(os.path.join(LOG_DIR, "clean_run.log"), "a", encoding="utf-8") as f:
        f.write(json.dumps(log, ensure_ascii=False) + "\n")

    print(json.dumps(log, ensure_ascii=False, indent=2))
    con.close()


if __name__ == "__main__":
    main()
