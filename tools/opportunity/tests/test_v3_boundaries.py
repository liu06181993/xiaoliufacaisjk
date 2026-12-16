#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3 参数边界网格（第三批 P2-6）

目的不是改规则，而是证明**实现与已确认的 v3 语义逐点一致**：
  · 反向证据：0 / 1 / 达上限(4 条) / 超上限(5 条)
  · 证据年龄：窗口内 / 恰好窗口边界 / 超窗口 / 超 1 倍窗口
  · 逻辑失效：连续下跌 1 / 2 / 3 天，以及跌幅 4.9% / 5.0% / 5.1%
  · 多源门槛：0 / 1 / 2 个来源；有无 A/B；板块行业级证据有无
"""
import pathlib
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.opportunity import config as C      # noqa: E402
from tools.opportunity import scoring as S     # noqa: E402
from tools.opportunity import tracking as T    # noqa: E402


def ev(i, cred="B"):
    return {"title": "材料%d" % i, "locator": "L%d" % i, "credibility": cred}


class CounterBoundary(unittest.TestCase):
    def setUp(self):
        self.cfg = C.load()

    def _caps(self, n):
        return S.counter_penalty(self.cfg, [ev(i) for i in range(n)])

    def test_0_materials(self):
        self.assertEqual(self._caps(0), (0.0, 0.0, [], []))

    def test_1_material(self):
        sd, cd, counted, _ = self._caps(1)
        self.assertEqual((sd, cd, len(counted)), (3.0, 0.04, 1))

    def test_4_materials_hit_cap(self):
        sd, cd, counted, _ = self._caps(4)
        self.assertEqual((sd, cd, len(counted)), (12.0, 0.16, 4))

    def test_5_materials_over_cap_still_capped(self):
        sd, cd, counted, _ = self._caps(5)
        self.assertEqual((sd, cd, len(counted)), (12.0, 0.16, 5), "超上限仍封顶，但条目照记")

    def test_score_impact_0_vs_1(self):
        a = {"kind": "stock", "score_total": 70.0, "evidence_counter": []}
        b = {"kind": "stock", "score_total": 70.0, "evidence_counter": [ev(1)]}
        S.apply_counter_penalty(self.cfg, a)
        S.apply_counter_penalty(self.cfg, b)
        self.assertEqual(a["score_total"], 70.0)
        self.assertEqual(b["score_total"], 67.0)


class StaleBoundary(unittest.TestCase):
    def setUp(self):
        self.cfg = C.load()

    def test_inside_window(self):
        f, st, age = S.stale_factor(self.cfg, "2026-11-20", "2026-12-11", 30)
        self.assertEqual((f, st, age), (1.0, "fresh", 21))

    def test_exact_edge(self):
        f, st, age = S.stale_factor(self.cfg, "2026-11-11", "2026-12-11", 30)
        self.assertEqual((f, st, age), (1.0, "fresh", 30), "恰好到边界仍算窗口内")

    def test_one_day_over(self):
        f, st, _ = S.stale_factor(self.cfg, "2026-11-10", "2026-12-11", 30)
        self.assertEqual(st, "decayed")
        self.assertAlmostEqual(f, 1 - 1 / 30, places=3)

    def test_double_window_is_missing(self):
        # 「超 1 倍窗口」= 年龄 > 2×window（60 天）；恰好 60 天仍在线性衰减区间内 → 0.5
        f, st, _ = S.stale_factor(self.cfg, "2026-10-12", "2026-12-11", 30)
        self.assertEqual((f, st), (0.5, "decayed"), "恰好 60 天 = 窗口 2 倍，仍在衰减段")
        f, st, age = S.stale_factor(self.cfg, "2026-10-01", "2026-12-11", 30)
        self.assertEqual((f, st), (0.0, "missing"), "71 天 > 2 倍窗口 → 按缺失处理")
        self.assertEqual(age, 71)


class LogicBoundary(unittest.TestCase):
    def setUp(self):
        self.cfg = C.load()

    @staticmethod
    def _bars(closes):
        return [{"date": "2026-01-%02d" % (i + 1), "close": c} for i, c in enumerate(closes)]

    def test_down_1_day_not_broken(self):
        bars = self._bars([100.0] * 60 + [94.0])
        st = T.ma60_state(self.cfg, bars, bars[-1]["date"])
        self.assertTrue(st["broken"])           # 跌幅 >5% → 候选
        self.assertTrue(st["by_drop"])
        self.assertFalse(st.get("by_days"))

    def test_flat_1_and_2_days_below(self):
        for n in (1, 2):
            bars = self._bars([100.0] * 60 + [99.8] * n)
            st = T.ma60_state(self.cfg, bars, bars[-1]["date"])
            self.assertFalse(st["broken"], "连续 %d 日不应判失效" % n)

    def test_three_days_below_is_candidate(self):
        bars = self._bars([100.0] * 60 + [99.8, 99.7, 99.6])
        st = T.ma60_state(self.cfg, bars, bars[-1]["date"])
        self.assertTrue(st["broken"] and st["by_days"])

    def test_drop_threshold_both_sides(self):
        below = self._bars([100.0] * 60 + [95.1])      # -4.9%
        at = self._bars([100.0] * 60 + [95.0])         # -5.0%
        above = self._bars([100.0] * 60 + [94.9])      # -5.1%
        self.assertFalse(T.ma60_state(self.cfg, below, below[-1]["date"])["broken"])
        self.assertFalse(T.ma60_state(self.cfg, at, at[-1]["date"])["broken"],
                         "规则是「跌幅 > 5%」，恰好 5.0% 不判失效（严格大于）")
        self.assertTrue(T.ma60_state(self.cfg, above, above[-1]["date"])["broken"])


class GateBoundary(unittest.TestCase):
    def setUp(self):
        self.cfg = C.load()

    def _it(self, sup, **kw):
        base = {"kind": "stock", "coverage": 1.0, "missing_dims": [], "is_st": False,
                "evidence_counter": [], "evidence_support": sup}
        base.update(kw)
        return base

    def test_zero_sources(self):
        fails = S.gate_multisource(self.cfg, self._it([]))
        self.assertTrue(any("来源" in f for f in fails))

    def test_one_source(self):
        fails = S.gate_multisource(self.cfg, self._it([{"credibility": "A", "url": "https://a/1"}]))
        self.assertTrue(any("来源仅 1 个" in f for f in fails))

    def test_two_sources_without_ab(self):
        fails = S.gate_multisource(self.cfg, self._it([
            {"credibility": "C", "url": "https://a/1"}, {"credibility": "D", "url": "https://b/2"}]))
        self.assertTrue(any("无 A/B" in f for f in fails))

    def test_two_sources_with_ab_pass(self):
        self.assertEqual(S.gate_multisource(self.cfg, self._it([
            {"credibility": "B", "url": "https://a/1"}, {"credibility": "D", "url": "https://b/2"}])), [])

    def test_sector_needs_industry_scope_even_with_ab(self):
        sup = [{"credibility": "A", "url": "https://a/1", "scope": "constituent"},
               {"credibility": "B", "url": "https://b/2", "scope": "constituent"}]
        fails = S.gate_multisource(self.cfg, self._it(sup, kind="sector"))
        self.assertTrue(any("行业层面直接证据" in f for f in fails))
        sup[0] = dict(sup[0], scope="industry")
        self.assertEqual(S.gate_multisource(self.cfg, self._it(sup, kind="sector")), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
