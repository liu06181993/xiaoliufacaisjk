#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""行情质量五态与独立性判定（schema 16）单测。

关键纪律必须由测试守住：
  1. 单源 → single_source，绝不 verified
  2. 同一 publisher / 镜像域名 → 仍算 single_source（同源镜像不算第二源）
  3. 独立双源、差异在容差内 → verified
  4. 独立双源、差异超容差 → conflict，且不取平均（value 仍是原值，second_value 单独留）
  5. volume=0 / 空字段 → missing；非最新交易日 → stale
"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import db_migrate  # noqa: E402
from ingest.market import quality as Q  # noqa: E402


def make_db():
    p = Path(tempfile.mkdtemp()) / "q.db"
    rc = db_migrate.main(["up", "--db", str(p), "--fresh"])
    assert rc == 0
    con = sqlite3.connect(str(p), isolation_level=None)
    con.row_factory = sqlite3.Row
    now = "2026-12-11 20:00:00"
    for sid, kind, pub, url in (
            (901, "行情", "东方财富", "https://push2.eastmoney.com/x"),
            (902, "行情", "东方财富", "https://quote.eastmoney.com.cn/y"),   # 同一家镜像
            (903, "行情", "同花顺", "https://d.10jqka.com.cn/z"),
            (904, "行情", "交易所", "https://www.sse.com.cn/w")):
        con.execute("INSERT INTO sources(id,kind,title,publisher,url,credibility,lang,fingerprint,created_at,updated_at)"
                    " VALUES(?,?,?,?,?,'A','zh',?,?,?)", (sid, kind, "行情源%s" % sid, pub, url, "fp%d" % sid, now, now))
    con.execute("INSERT OR IGNORE INTO stocks(code,name,market,updated_at) "
                "VALUES('600000.SH','测试股','SH',?)", (now,))
    # quotes_daily 主键是 (date,code)，一张表只放主来源；第二来源通过 assess(second=...) 传入
    con.execute("INSERT INTO quotes_daily(date,code,open,high,low,close,volume,amount,source_id,fetched_at,verified)"
                " VALUES('2026-12-11','600000.SH',9,9,9,9,100000.0,1000000.0,901,?,0)", (now,))
    return con


class QualityTest(unittest.TestCase):
    def setUp(self):
        self.con = make_db()

    def test_single_source_never_verified(self):
        st = Q.assess(self.con, "2026-12-11")
        self.assertEqual(st["verified"], 0)
        self.assertGreater(st["single"], 0)
        got = {r["code"]: r["status"] for r in self.con.execute(
            "SELECT code,status FROM quote_quality WHERE field='close'")}
        self.assertEqual(got["600000.SH"], "single_source")

    def test_mirror_is_not_second_source(self):
        ok, why = Q.independent(self.con, 901, 902)
        self.assertFalse(ok)
        self.assertTrue("镜像" in why or "同一 publisher" in why, why)
        st = Q.assess(self.con, "2026-12-11",
                      second={"600000.SH": {"close": (10.001, 902, "东方财富镜像")}})
        row = self.con.execute("SELECT status,note FROM quote_quality WHERE code='600000.SH' "
                               "AND field='close'").fetchone()
        self.assertEqual(row["status"], "single_source", "同源镜像必须仍是单源")
        self.assertIn("不独立", row["note"])

    def test_independent_close_verified(self):
        Q.assess(self.con, "2026-12-11",
                 second={"600000.SH": {"close": (9.0005, 904, "交易所"), "volume": (100300.0, 904, "交易所")}})
        rows = {r["field"]: r for r in self.con.execute(
            "SELECT field,status,second_value FROM quote_quality WHERE code='600000.SH'")}
        self.assertEqual(rows["close"]["status"], "verified")
        self.assertEqual(rows["volume"]["status"], "verified")
        self.assertIsNotNone(rows["close"]["second_value"])

    def test_conflict_keeps_both_values(self):
        Q.assess(self.con, "2026-12-11", second={"600000.SH": {"close": (9.5, 904, "交易所")}})
        row = self.con.execute("SELECT status,value,second_value,note FROM quote_quality "
                               "WHERE code='600000.SH' AND field='close'").fetchone()
        self.assertEqual(row["status"], "conflict")
        self.assertAlmostEqual(row["value"], 9.0)          # 原值保留，不取平均
        self.assertAlmostEqual(row["second_value"], 9.5)
        self.assertIn("不取平均", row["note"])

    def test_missing_and_stale(self):
        self.con.execute("UPDATE quotes_daily SET close=NULL, volume=0 WHERE code='600000.SH'")
        Q.assess(self.con, "2026-12-11")
        row = self.con.execute("SELECT status FROM quote_quality WHERE code='600000.SH' AND field='volume' "
                               "AND date='2026-12-11'").fetchone()
        self.assertEqual(row["status"], "missing")
        # 造一个更早日期 → 相对最新交易日应为 stale
        self.con.execute("INSERT INTO quotes_daily(date,code,open,high,low,close,volume,amount,source_id,fetched_at)"
                         " VALUES('2026-12-10','600000.SH',9,9,9,9,1000,10000,904,'2026-12-10 20:00:00')")
        Q.assess(self.con, "2026-12-10")
        row = self.con.execute("SELECT status FROM quote_quality WHERE code='600000.SH' AND field='close' "
                               "AND date='2026-12-10'").fetchone()
        self.assertEqual(row["status"], "stale")

    def test_watch_row_written(self):
        Q.assess(self.con, "2026-12-11")
        r = self.con.execute("SELECT * FROM quote_quality_watch WHERE run_date='2026-12-11'").fetchone()
        self.assertEqual(r["codes"], 1)
        self.assertEqual(r["days_observed"], 1)
        self.assertIn("1/5", r["note"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
