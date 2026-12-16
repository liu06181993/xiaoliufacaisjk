#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""第二独立源（新浪 hq.sinajs.cn）适配器与核验纪律单测。

四类必覆盖：
  1. 单位换算：新浪 volume 股 → 库内手（÷100），amount 元不变；
  2. 日期不符拒收：批次响应日期 != 目标交易日 → 整批丢弃，不硬塞；
  3. 容差边界：差异 == 容差 → verified，超过 → conflict（不取平均）；
  4. 同 publisher / 镜像域名不算独立 → 仍判 single_source，绝不 verified。
"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from ingest.market import quality as Q  # noqa: E402
from ingest.market.adapters import sina_snapshot as S  # noqa: E402

DDL = """
CREATE TABLE sources(id INTEGER PRIMARY KEY, kind TEXT, title TEXT, publisher TEXT, url TEXT);
CREATE TABLE stocks(code TEXT PRIMARY KEY, name TEXT, market TEXT);
CREATE TABLE quotes_daily(date TEXT, code TEXT, open REAL, high REAL, low REAL, close REAL,
  volume REAL, amount REAL, source_id INTEGER, fetched_at TEXT, verified INTEGER DEFAULT 0,
  quality_status TEXT, quality_fields_json TEXT, quality_note TEXT, PRIMARY KEY(date, code));
CREATE TABLE quote_quality(date TEXT, code TEXT, field TEXT, status TEXT, source_id INTEGER,
  source_name TEXT, second_source_id INTEGER, second_source_name TEXT, value REAL,
  second_value REAL, delta REAL, tol REAL, collected_at TEXT, note TEXT, updated_at TEXT,
  PRIMARY KEY(date, code, field));
CREATE TABLE quote_quality_watch(run_date TEXT PRIMARY KEY, codes INTEGER, fields INTEGER,
  n_single INTEGER, n_verified INTEGER, n_conflict INTEGER, n_missing INTEGER, n_stale INTEGER,
  days_observed INTEGER, note TEXT);
"""

NOW = "2026-12-11 20:00:00"


def make_con():
    """最小内存库：901 主源（腾讯）、905 独立新浪、906 同 publisher 镜像。"""
    con = sqlite3.connect(":memory:", isolation_level=None)
    con.row_factory = sqlite3.Row
    con.executescript(DDL)
    for sid, kind, pub, url in (
        (901, "行情源", "腾讯财经", "https://qt.gtimg.cn/"),
        (905, "行情源", "新浪财经", "https://hq.sinajs.cn/"),
        (906, "行情源", "腾讯财经", "https://qq.com.cn/"),   # 与 901 同 publisher（腾讯家族镜像）
        (907, "行情源", "聚合资讯站", "https://finance.sina.com.cn/"),  # 异 publisher，含 sina base
        (908, "行情源", "搬运号", "https://sinajs.cn/"),               # 裸镜像域名 sinajs.cn
    ):
        con.execute("INSERT INTO sources(id,kind,title,publisher,url) VALUES(?,?,?,?,?)",
                    (sid, kind, "源%d" % sid, pub, url))
    con.execute("INSERT OR IGNORE INTO stocks(code,name,market) VALUES('600000.SH','测试股','SH')")
    con.execute(
        "INSERT INTO quotes_daily(date,code,open,high,low,close,volume,amount,source_id,fetched_at) "
        "VALUES('2026-12-11','600000.SH',10.0,10.2,9.8,10.0,1000000.0,5000000.0,901,?)",
        (NOW,))
    return con


SAMPLE_LINE = (
    'var hq_str_sh600000="测试股,10.000,9.900,10.100,10.200,9.800,'
    '10.100,10.100,4968462,5000000.000,1,10.1,1,10.1,1,10.1,1,10.1,1,10.1,'
    '1,10.1,1,10.1,1,10.1,1,10.1,1,10.1,2026-12-11,15:34:59,00,x";')


class SecondSourceTest(unittest.TestCase):
    # 1. 单位换算：股 → 手
    def test_unit_shares_to_lots(self):
        payload = {"batches": [("batch_001", SAMPLE_LINE)], "universe": []}
        rows, rej = S.parse(payload, "2026-12-11")
        self.assertEqual(len(rows), 1)
        row = rows[0]
        # 4,968,462 股 ÷100 = 49,684.62 手
        self.assertAlmostEqual(row["volume"], 49684.62, places=2)
        # amount 已是元，原样保留
        self.assertAlmostEqual(row["amount"], 5000000.0)
        # pct_chg 4 位小数
        self.assertAlmostEqual(row["pct_chg"], round((10.1 / 9.9 - 1) * 100, 4), places=4)

    # 2. 日期不符拒收
    def test_wrong_date_batch_rejected(self):
        wrong = ('var hq_str_sh600000="测试股,10.0,9.9,10.1,10.2,9.8,10.1,10.1,'
                 '1000,5000,1,10.1,1,10.1,1,10.1,1,10.1,1,10.1,1,10.1,1,10.1,'
                 '1,10.1,1,10.1,1,10.1,2026-12-10,15:00:00,00,x";')
        ok, seen, n_lines, n_empty, reason = S.batch_dates(wrong, "2026-12-11")
        self.assertFalse(ok)
        self.assertIn("日期不符", reason)
        # parse 兜底：错误日行不进 rows
        payload = {"batches": [("batch_001", wrong)], "universe": []}
        rows, _ = S.parse(payload, "2026-12-11")
        self.assertEqual(rows, [])
        # 正确批次放行
        ok2, *_ = S.batch_dates(SAMPLE_LINE, "2026-12-11")
        self.assertTrue(ok2)

    # 3. 容差边界：等于容差 verified，超过 conflict
    def test_tolerance_boundary(self):
        con = make_con()
        # 价格恰好 0.1%：10.0 → 10.01（d=0.001 == tol 0.001）→ verified
        # 价格超过 0.1%：10.0 → 10.0101 → conflict
        # 量恰好 0.5%：1,000,000 → 1,005,000（d=0.005 == tol 0.005）→ verified
        # 量超过 0.5%：1,000,000 → 1,005,001 → conflict
        second = {
            "600000.SH": {
                "close": (10.01, 905, "新浪财经"),          # == 0.1% → verified
                "volume": (1005000.0, 905, "新浪财经"),      # == 0.5% → verified
            },
            "600001.SH": {
                "close": (10.0101, 905, "新浪财经"),         # > 0.1% → conflict
                "volume": (1005001.0, 905, "新浪财经"),      # > 0.5% → conflict
            },
        }
        con.execute(
            "INSERT INTO quotes_daily(date,code,open,high,low,close,volume,amount,"
            "source_id,fetched_at) VALUES('2026-12-11','600001.SH',10,10.2,9.8,10.0,"
            "1000000.0,5000000.0,901,?)", (NOW,))
        Q.assess(con, "2026-12-11", second=second)
        rows = {r["code"] + ":" + r["field"]: r["status"] for r in con.execute(
            "SELECT code,field,status FROM quote_quality WHERE date='2026-12-11'")}
        self.assertEqual(rows["600000.SH:close"], "verified")
        self.assertEqual(rows["600000.SH:volume"], "verified")
        self.assertEqual(rows["600001.SH:close"], "conflict")
        self.assertEqual(rows["600001.SH:volume"], "conflict")
        # conflict 不取平均：原值、第二值分别留存
        r = con.execute("SELECT value,second_value FROM quote_quality "
                        "WHERE code='600001.SH' AND field='close'").fetchone()
        self.assertAlmostEqual(r["value"], 10.0)
        self.assertAlmostEqual(r["second_value"], 10.0101)

    # 4. 同 publisher / 镜像不算独立 → single_source，绝不 verified
    def test_same_publisher_mirror_not_independent(self):
        con = make_con()
        # 同 publisher（腾讯财经）→ 不独立
        ok, why = Q.independent(con, 901, 906)
        self.assertFalse(ok)
        self.assertIn("publisher", why)
        # sina 镜像族（finance.sina.com.cn vs 裸域 sinajs.cn）→ 不独立
        # 镜像判定：首参 host 含 sina.com.cn base，次参 host 命中镜像集合
        ok2, why2 = Q.independent(con, 907, 908)
        self.assertFalse(ok2)
        self.assertIn("镜像", why2)
        # 用同 publisher 的 906 当第二源：assess 仍判 single_source
        Q.assess(con, "2026-12-11",
                 second={"600000.SH": {"close": (10.001, 906, "腾讯镜像")}})
        row = con.execute("SELECT status,note FROM quote_quality "
                          "WHERE code='600000.SH' AND field='close'").fetchone()
        self.assertEqual(row["status"], "single_source")
        self.assertIn("不独立", row["note"])
        # 独立源 905 才可以 verified
        Q.assess(con, "2026-12-11",
                 second={"600000.SH": {"close": (10.001, 905, "新浪财经")}})
        row = con.execute("SELECT status FROM quote_quality "
                          "WHERE code='600000.SH' AND field='close'").fetchone()
        self.assertEqual(row["status"], "verified")


if __name__ == "__main__":
    unittest.main(verbosity=2)
