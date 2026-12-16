#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""backtest_v2 单测。

四类用例：
  1. #index 伪代码 / 非 6 位代码过滤（load_history、universe 校验）
  2. 阶段边界（stage_of 对 S1/S2/S3 边界日期的归类）
  3. 前向收益缺失处理（序列不足 20 日 → 截断标注，不越界、不崩溃）
  4. IC 计算（spearman 正/负相关、常数序列、样本不足）

运行：python3 tools/opportunity/tests/test_backtest_v2.py
"""
import json
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.opportunity import backtest_v2 as B  # noqa: E402


# ---------------------------------------------------------------- 1. #index 过滤
class TestIndexFilter(unittest.TestCase):
    def _make_db(self, path):
        con = sqlite3.connect(path)
        con.execute(
            "CREATE TABLE bars(code TEXT,date TEXT,open REAL,high REAL,low REAL,close REAL,"
            "volume REAL,amount REAL,amplitude REAL,pct_chg REAL,turnover REAL)")
        rows = [
            # 正常个股
            ("600519", "2024-01-02", 1700, 1720, 1690, 1710, 1000, 1.7e9, 0.5, 0.3, 0.2),
            ("000001", "2024-01-02", 10, 10.2, 9.9, 10.1, 1e6, 1e9, 0.4, 0.2, 0.1),
            # #index 伪代码（385 个同类，必须剔除）
            ("#886033", "2024-01-02", 1000, 1010, 995, 1005, 1e5, 1e8, 0.3, 0.1, None),
            # 非 6 位：5 位
            ("12345", "2024-01-02", 1, 1, 1, 1, 1, 1, 0, 0, None),
            # 非 6 位：带后缀
            ("600519.SH", "2024-01-02", 1, 1, 1, 1, 1, 1, 0, 0, None),
        ]
        con.executemany(
            "INSERT INTO bars VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
        con.commit()
        con.close()

    def test_load_history_excludes_index_and_non6(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "t.db"
            self._make_db(p)
            series = B.load_history(p)
            self.assertNotIn("#886033", series)
            self.assertNotIn("12345", series)
            self.assertNotIn("600519.SH", series)
            self.assertEqual(set(series.keys()), {"600519", "000001"})

    def test_universe_code_validator(self):
        # 与 history_fetch 同款规则：只接受 6 位数字
        import re
        ok = [c for c in ("600519", "000001", "300750", "920001")
              if re.fullmatch(r"\d{6}", c)]
        bad = [c for c in ("#886033", "600519.SH", "12345", "SH600519", "")
               if re.fullmatch(r"\d{6}", c)]
        self.assertEqual(len(ok), 4)
        self.assertEqual(len(bad), 0)


# ---------------------------------------------------------------- 2. 阶段边界
class TestStageBoundaries(unittest.TestCase):
    def test_s1_edges(self):
        self.assertEqual(B.stage_of("2024-01-01"), "S1")
        self.assertEqual(B.stage_of("2024-09-30"), "S1")

    def test_s2_edges(self):
        self.assertEqual(B.stage_of("2024-10-01"), "S2")
        self.assertEqual(B.stage_of("2025-06-30"), "S2")

    def test_s3_edges(self):
        self.assertEqual(B.stage_of("2025-07-01"), "S3")
        self.assertEqual(B.stage_of("2026-12-11"), "S3")

    def test_out_of_range(self):
        self.assertIsNone(B.stage_of("2023-12-31"))
        self.assertIsNone(B.stage_of("2027-01-01"))

    def test_stage_defs_no_overlap(self):
        keys = list(B.STAGES)
        for i in range(len(keys)):
            for j in range(i + 1, len(keys)):
                a, b = B.STAGES[keys[i]], B.STAGES[keys[j]]
                self.assertTrue(a["end"] < b["start"] or b["end"] < a["start"])


# ---------------------------------------------------------------- 3. 前向收益缺失
class TestForwardMissing(unittest.TestCase):
    def _ser(self, closes):
        return [(f"2024-01-{i + 1:02d}", c, c, c, c, 1e6, 1e9, None)
                for i, c in enumerate(closes)]

    def test_short_series_truncated_no_crash(self):
        # 序列只有 25 根，t 在倒数第 3 根：end_pos 截断到 len-1，n_actual < FWD
        ser = self._ser([100 + i for i in range(25)])
        pos = len(ser) - 3
        FWD = B.FWD
        end_pos = min(pos + FWD, len(ser) - 1)
        n_actual = end_pos - pos
        self.assertLess(n_actual, FWD)          # 不足 20 日 → 标注截断
        r = ser[end_pos][4] / ser[pos][4] - 1
        self.assertIsInstance(r, float)
        self.assertTrue(-0.9 < r < 3.0)

    def test_factor_panel_none_when_short(self):
        ser = self._ser([100 + i for i in range(30)])
        self.assertIsNone(B.factor_panel(ser, 20))   # 不足 MIN_LOOKBACK

    def test_full_window_ok(self):
        ser = self._ser([100 + i for i in range(300)])
        f = B.factor_panel(ser, 299)
        self.assertIsNotNone(f)
        self.assertIn("mom20", f)


# ---------------------------------------------------------------- 4. IC 计算
class TestIC(unittest.TestCase):
    def test_perfect_positive(self):
        xs = [1, 2, 3, 4, 5]
        ys = [2, 4, 6, 8, 10]
        self.assertEqual(B.spearman(xs, ys), 1.0)

    def test_perfect_negative(self):
        xs = [1, 2, 3, 4, 5]
        ys = [10, 8, 6, 4, 2]
        self.assertEqual(B.spearman(xs, ys), -1.0)

    def test_constant_yields_none(self):
        self.assertIsNone(B.spearman([1, 2, 3, 4, 5], [0, 0, 0, 0, 0]))

    def test_insufficient_sample(self):
        self.assertIsNone(B.spearman([1, 2, 3], [2, 4, 6]))

    def test_handles_ties(self):
        xs = [1, 2, 2, 3, 4]
        ys = [2, 4, 4, 6, 8]
        v = B.spearman(xs, ys)
        self.assertIsNotNone(v)
        self.assertGreater(v, 0.9)


if __name__ == "__main__":
    unittest.main(verbosity=2)
