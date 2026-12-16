#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v3 四项参数口径的单元测试（2026-12-13 用户确认）。"""
import json
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.opportunity import config as C          # noqa: E402
from tools.opportunity import scoring as S          # noqa: E402
from tools.opportunity import tracking as T         # noqa: E402


class TestFourParams(unittest.TestCase):
    def setUp(self):
        self.cfg = C.load()

    # ---------------- 1. 反向证据扣减 ----------------
    def test_counter_penalty_counts_ab_only_and_caps(self):
        cs = [{"title": "t%d" % i, "locator": "L%d" % i, "credibility": "B"} for i in range(5)]
        sd, cd, counted, ignored = S.counter_penalty(self.cfg, cs)
        self.assertEqual((sd, cd), (12.0, 0.16))            # 5 条 ×3=15 封顶 12；×0.04=0.2 封顶 0.16
        self.assertEqual(len(counted), 5)

    def test_counter_penalty_ignores_cd(self):
        cs = [{"title": "t", "locator": "L", "credibility": "C"},
              {"title": "t2", "locator": "L2", "credibility": "D"}]
        sd, cd, counted, ignored = S.counter_penalty(self.cfg, cs)
        self.assertEqual((sd, cd, len(counted), len(ignored)), (0.0, 0.0, 0, 2))

    def test_counter_penalty_dedupes_same_material(self):
        cs = [{"title": "同一篇", "locator": "L", "credibility": "A"}] * 3
        sd, _, counted, _ = S.counter_penalty(self.cfg, cs)
        self.assertEqual((sd, len(counted)), (3.0, 1))

    def test_apply_counter_penalty_changes_score(self):
        it = {"kind": "sector", "score_total": 73.5,
              "evidence_counter": [{"title": "a", "locator": "1", "credibility": "B"},
                                   {"title": "b", "locator": "2", "credibility": "A"}]}
        sd, cd = S.apply_counter_penalty(self.cfg, it)
        self.assertEqual((sd, cd), (6.0, 0.08))
        self.assertEqual(it["score_total"], 67.5)
        self.assertEqual(it["counter_penalty"]["counted"], 2)

    def test_confidence_floor_is_20pct(self):
        v = S.confidence(self.cfg, 0.7, {"missing_dim", "no_counter", "rumor_only", "stale_data"},
                         extra_pen=0.16, floor=(self.cfg.get("counter_penalty") or {}).get("confidence_floor"))
        self.assertEqual(v, 0.2)

    # ---------------- 2. 多源门槛 ----------------
    def _item(self, **kw):
        base = {"kind": "sector", "coverage": 1.0, "missing_dims": [], "is_st": False,
                "constituents": 10, "ret20": 0.02, "evidence_counter": []}
        base.update(kw)
        return base

    def test_single_source_blocked(self):
        it = self._item(evidence_support=[{"credibility": "A", "url": "https://x/1"}] * 3)
        fails = S.gate_multisource(self.cfg, it)
        self.assertTrue(any("来源仅 1 个" in f for f in fails))

    def test_two_sources_one_ab_pass(self):
        it = self._item(evidence_support=[
            {"credibility": "A", "url": "https://x/1", "scope": "industry"},
            {"credibility": "C", "url": "https://y/2", "scope": "constituent"}])
        self.assertEqual(S.gate_multisource(self.cfg, it), [])

    def test_all_cd_blocked(self):
        it = self._item(evidence_support=[{"credibility": "C", "url": "https://x/1"},
                                          {"credibility": "D", "url": "https://y/2"}])
        self.assertTrue(any("无 A/B" in f for f in S.gate_multisource(self.cfg, it)))

    def test_sector_needs_industry_scope(self):
        sup = [{"credibility": "A", "url": "https://x/1", "scope": "constituent"},
               {"credibility": "B", "url": "https://y/2", "scope": "constituent"}]
        it = self._item(evidence_support=sup)
        self.assertTrue(any("行业层面直接证据" in f for f in S.gate_multisource(self.cfg, it)))
        sup2 = [dict(sup[0], scope="industry"), sup[1]]
        self.assertEqual(S.gate_multisource(self.cfg, self._item(evidence_support=sup2)), [])

    # ---------------- 3. 过期线性衰减 ----------------
    def test_stale_factor_states(self):
        f, st, age = S.stale_factor(self.cfg, "2026-11-11", "2026-12-11", 30)   # 恰 30 天
        self.assertEqual((f, st, age), (1.0, "fresh", 30))
        f, st, age = S.stale_factor(self.cfg, "2026-10-27", "2026-12-11", 30)   # 45 天，超 15
        self.assertEqual((f, st), (0.5, "decayed"))                             # 1-15/30=0.5
        f, st, age = S.stale_factor(self.cfg, "2026-11-06", "2026-12-11", 30)   # 35 天，超 5
        self.assertAlmostEqual(f, 0.833, places=3)
        f, st, age = S.stale_factor(self.cfg, "2026-09-01", "2026-12-11", 30)   # 超 1 倍窗口
        self.assertEqual((f, st), (0.0, "missing"))

    def test_stale_adjust_marks_dim_missing(self):
        sub = {"industry_trend": {"report_coverage": (100.0, "x")}}
        sub2, notes = S.stale_adjust(self.cfg, sub, {"industry_trend": ("2026-08-01", 30)}, "2026-12-11")
        self.assertIsNone(sub2["industry_trend"]["report_coverage"][0])
        self.assertEqual(notes[0]["state"], "missing")

    # ---------------- 4. MA60 降级 ----------------
    def _bars(self, closes):
        return [{"date": "2026-01-%02d" % (i + 1), "close": c} for i, c in enumerate(closes)]

    def test_ma60_small_break_is_only_a_note(self):
        bars = self._bars([100.0] * 60 + [96.0])          # 收盘低于 MA60 约 4%
        st = T.ma60_state(self.cfg, bars, bars[-1]["date"])
        self.assertFalse(st["broken"])
        self.assertIsNotNone(st["note"])

    def test_ma60_deep_break_is_candidate(self):
        bars = self._bars([100.0] * 60 + [90.0])          # 跌破 >5%
        st = T.ma60_state(self.cfg, bars, bars[-1]["date"])
        self.assertTrue(st["broken"])
        self.assertTrue(st["by_drop"])

    def test_ma60_three_days_below_is_candidate(self):
        bars = self._bars([100.0] * 60 + [99.5, 99.4, 99.3])   # 幅度小但连续 3 日
        st = T.ma60_state(self.cfg, bars, bars[-1]["date"])
        self.assertTrue(st["broken"])
        self.assertTrue(st["by_days"])

    # ---------------- 版本与口径守卫 ----------------
    def test_version_bumped_and_hash_changed(self):
        # v3 确认四项参数；v4 只确认权重（A 为唯一正式基准），权重数值与 bands 均未动。
        self.assertEqual(self.cfg["scoring_version"], "v4")
        v2 = json.loads((ROOT / "backup" / "scoring_v2_20261213.json").read_text("utf-8"))
        self.assertNotEqual(self.cfg["_hash"],
                            __import__("hashlib").sha256(
                                (ROOT / "backup" / "scoring_v2_20261213.json").read_bytes()
                            ).hexdigest()[:12])
        self.assertEqual(v2["dimensions"], self.cfg["dimensions"])   # 权重未动
        self.assertEqual(v2["bands"], self.cfg["bands"])             # bands 未动
        self.assertTrue(self.cfg["weights_status"].startswith("已确认"),
                        "v4 起 weights_status 必须是已确认（A 为唯一正式基准）")

    def test_config_hash_is_stable_across_loads(self):
        self.assertEqual(C.load()["_hash"], self.cfg["_hash"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
