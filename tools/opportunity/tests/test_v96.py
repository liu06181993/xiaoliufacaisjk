#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.6 机会推荐 · 单测。

覆盖：配置只读与权重校验、评分口径（缺失不补齐 / 不重归一）、门槛与分档、
前置自检（未就绪即停）、入库不可变与版本关联、历史跟踪幂等、八节日报、导出载荷形状。
运行：python3 tools/opportunity/tests/test_v96.py
"""
import json
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.opportunity import build as B          # noqa: E402
from tools.opportunity import config as C         # noqa: E402
from tools.opportunity import db as D             # noqa: E402
from tools.opportunity import ingest as I         # noqa: E402
from tools.opportunity import readiness as RD     # noqa: E402
from tools.opportunity import report as RP        # noqa: E402
from tools.opportunity import research as R       # noqa: E402
from tools.opportunity import scoring as S        # noqa: E402
from tools.opportunity import tracking as T       # noqa: E402

DATE = "2026-12-11"


def make_db(path):
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript("""
    CREATE TABLE meta(k TEXT PRIMARY KEY, v TEXT);
    CREATE TABLE sources(id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, title TEXT,
      publisher TEXT, author TEXT, url TEXT, publish_date TEXT, raw_excerpt TEXT, locator TEXT,
      credibility TEXT DEFAULT 'B', lang TEXT, fingerprint TEXT UNIQUE, created_at TEXT, updated_at TEXT);
    CREATE TABLE stocks(code TEXT PRIMARY KEY, name TEXT, market TEXT, listing_date TEXT,
      industry TEXT, status TEXT, alias TEXT, pinyin TEXT, pinyin_full TEXT, profile TEXT,
      price REAL, price_date TEXT, mcap REAL, pe_ttm REAL, pb REAL, my_view TEXT, source_id INTEGER,
      evidence_level TEXT, confidence REAL, review_status TEXT, created_at TEXT, updated_at TEXT, ext TEXT);
    CREATE TABLE concepts(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT UNIQUE, alias TEXT,
      keywords TEXT, category TEXT, definition TEXT, chain_note TEXT, heat INTEGER, source_id INTEGER,
      evidence_level TEXT, confidence REAL, review_status TEXT, created_at TEXT, updated_at TEXT,
      ext TEXT, core_rule TEXT, rally_start TEXT, rally_end TEXT, rally_gain REAL, rally_days INTEGER,
      rally_active INTEGER, rally_ended_days_ago INTEGER, rally_ma20_ok INTEGER, core_computed_at TEXT);
    CREATE TABLE stock_concepts(id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT, cid INTEGER,
      strength TEXT, basis TEXT, evidence_level TEXT, confidence REAL, source_id INTEGER,
      valid_from TEXT, valid_to TEXT, is_active INTEGER DEFAULT 1, created_at TEXT, updated_at TEXT,
      core_rank INTEGER, core_rule TEXT, rally_gain REAL, rally_start TEXT, rally_end TEXT,
      adj_needed INTEGER, rally_p0 REAL, rally_p1 REAL, UNIQUE(code,cid));
    CREATE TABLE quotes_daily(date TEXT, code TEXT, open REAL, high REAL, low REAL, close REAL,
      volume REAL, amount REAL, turnover REAL, pct_chg REAL, pe_ttm REAL, dividend_yield REAL,
      source_id INTEGER, fetched_at TEXT, verified INTEGER DEFAULT 0, total_mv REAL, float_mv REAL,
      mv_source TEXT, PRIMARY KEY(date,code));
    CREATE TABLE index_daily(date TEXT, code TEXT, name TEXT, open REAL, high REAL, low REAL,
      close REAL, volume REAL, amount REAL, pct_chg REAL, source_id INTEGER, fetched_at TEXT,
      verified INTEGER DEFAULT 0, PRIMARY KEY(date,code));
    CREATE TABLE reports(id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, org TEXT, title TEXT,
      rating TEXT, target_price REAL, summary TEXT, url TEXT, source_id INTEGER, fingerprint TEXT,
      evidence_level TEXT, confidence REAL, review_status TEXT, created_at TEXT, updated_at TEXT,
      published_at TEXT, collected_at TEXT, report_type TEXT, analysts TEXT, rating_from TEXT,
      target_price_from REAL, key_points TEXT, risks TEXT, currency TEXT, access_level TEXT,
      parse_status TEXT, source_type TEXT, content_hash TEXT, status TEXT, raw_report_type TEXT,
      stable_id TEXT, target_price_currency TEXT, summary_ai TEXT, org_facts TEXT, ai_inference TEXT,
      parsed_at TEXT, evidence TEXT);
    CREATE TABLE report_concepts(rid INTEGER, cid INTEGER, role TEXT, evidence TEXT, locator TEXT,
      matched_term TEXT, match_kind TEXT, confidence REAL, review_status TEXT, created_at TEXT);
    CREATE TABLE report_stocks(rid INTEGER, code TEXT, role TEXT, evidence TEXT, PRIMARY KEY(rid,code));
    CREATE TABLE report_forecasts(id INTEGER PRIMARY KEY AUTOINCREMENT, rid INTEGER, code TEXT,
      fiscal_year TEXT, revenue REAL, net_profit REAL, eps REAL, pe REAL, currency TEXT, unit TEXT,
      source_locator TEXT, created_at TEXT, locators TEXT, metric_status TEXT,
      fiscal_year_basis TEXT, fiscal_year_status TEXT);
    CREATE TABLE events(id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, title TEXT, desc TEXT,
      kind TEXT, impact TEXT, source_id INTEGER, url TEXT, fingerprint TEXT, evidence_level TEXT,
      confidence REAL, review_status TEXT, created_at TEXT, updated_at TEXT);
    CREATE TABLE notes(id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, type TEXT, title TEXT,
      content TEXT, summary TEXT, source_id INTEGER, source_name TEXT, url TEXT, importance INTEGER,
      batch_id INTEGER, fingerprint TEXT, evidence_level TEXT, confidence REAL, review_status TEXT,
      created_at TEXT, updated_at TEXT, expire_at TEXT);
    CREATE TABLE lhb(date TEXT, code TEXT, name TEXT, reason TEXT, buy_amt REAL, sell_amt REAL,
      net_amt REAL, buy_seats_json TEXT, sell_seats_json TEXT, pct_chg REAL, turnover REAL,
      source_id INTEGER, fetched_at TEXT, verified INTEGER DEFAULT 0, PRIMARY KEY(date,code,reason));
    CREATE TABLE bar_cache(code TEXT PRIMARY KEY, period TEXT, src TEXT, fetched_at TEXT, n INTEGER, bars TEXT);
    CREATE TABLE batches(id INTEGER PRIMARY KEY AUTOINCREMENT, date TEXT, summary TEXT, raw_text TEXT,
      counts TEXT, status TEXT, error TEXT, created_at TEXT);
    CREATE TABLE changelog(id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, entity_type TEXT,
      entity_id TEXT, action TEXT, field TEXT, old_value TEXT, new_value TEXT, reason TEXT,
      actor TEXT, batch_id INTEGER, source_id INTEGER);
    """)
    con.execute("INSERT INTO meta(k,v) VALUES('schema_version','13')")
    # 概念：一个有板块指数、一个没有
    con.execute("INSERT INTO concepts(id,name,alias,keywords,category,ext,rally_active,"
                "rally_ended_days_ago,created_at,updated_at) VALUES(1,'测试概念','测试别名',"
                "'测试关键词,另一关键词','概念','{\"clid\":\"886033\"}',0,5,'2026-12-01','2026-12-01')")
    con.execute("INSERT INTO concepts(id,name,category,ext,rally_active,rally_ended_days_ago,"
                "created_at,updated_at) VALUES(2,'行业测试','行业','{}',1,NULL,'2026-12-01','2026-12-01')")
    for i in range(6):
        code = "60000%d.SH" % i
        con.execute("INSERT INTO stocks(code,name,market,industry,pb,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?,?)", (code, "测试股%d" % i, "SH", "C 制造业",
                                               1.5 + i, "2026-12-01", "2026-12-01"))
        con.execute("INSERT INTO stock_concepts(code,cid,strength,basis,is_active,created_at,updated_at)"
                    " VALUES(?,?,?,?,1,?,?)", (code, 1, "核心" if i < 2 else "相关",
                                                "测试依据%d" % i, "2026-12-01", "2026-12-01"))
        con.execute("INSERT INTO quotes_daily(date,code,close,pct_chg,amount,turnover,pe_ttm) "
                    "VALUES(?,?,?,?,?,?,?)", (DATE, code, 10 + i, 1.0 + i, 1e8 * (i + 1),
                                               2.0 + i, 20.0 + i))
        bars = [["202611%02d" % (d + 1), 10, 11, 9, 10 + d * 0.1] for d in range(30)]
        bars += [["202612%02d" % (d + 1), 10, 11, 9, 13 + d * 0.1] for d in range(11)]
        con.execute("INSERT INTO bar_cache(code,period,src,fetched_at,n,bars) VALUES(?,?,?,?,?,?)",
                    (code[:6], "01", "qfq", "2026-12-11T09:00:00", len(bars), json.dumps(bars)))
    con.execute("INSERT INTO bar_cache(code,period,src,fetched_at,n,bars) VALUES('#886033','01','qfq',"
                "'2026-12-11T09:00:00',41,?)", (json.dumps(
                    [["202611%02d" % (d + 1), 100, 101, 99, 100 + d] for d in range(30)] +
                    [["202612%02d" % (d + 1), 100, 101, 99, 130 + d] for d in range(11)]),))
    for i, code in enumerate(("000001.SH", "399001.SZ", "399006.SZ", "000688.SH", "000300.SH")):
        con.execute("INSERT INTO index_daily(date,code,name,close,pct_chg,amount) VALUES(?,?,?,?,?,?)",
                    (DATE, code, "指数%d" % i, 3000 + i, 0.5, 1e11))
    con.execute("INSERT INTO reports(id,date,org,title,rating,url,created_at,updated_at) "
                "VALUES(1,?,?,?,?,?,?,?)", (DATE, "测试证券", "测试概念深度报告", "买入",
                                            "https://example.com/r1", "2026-12-11", "2026-12-11"))
    con.execute("INSERT INTO report_concepts(rid,cid,role,evidence,locator,matched_term,match_kind,"
                "confidence,review_status,created_at) VALUES(1,1,'material','测试概念深度报告',"
                "'title[0:4]','测试概念','name',0.92,'approved','2026-12-11')")
    con.execute("INSERT INTO report_stocks(rid,code,role,evidence) VALUES(1,'600000.SH','primary_coverage','x')")
    con.execute("INSERT INTO report_forecasts(rid,code,fiscal_year,eps,pe,created_at) "
                "VALUES(1,'600000.SH','2026E',1.0,20.0,'2026-12-11')")
    con.execute("INSERT INTO events(id,date,title,kind,impact,url,created_at,updated_at) "
                "VALUES(1,?,'测试概念获政策支持','政策','利好','https://example.com/e1',?,?)",
                (DATE, "2026-12-11", "2026-12-11"))
    con.execute("INSERT INTO notes(id,date,type,title,created_at,updated_at) "
                "VALUES(1,?,'研报','测试资料',?,?)", (DATE, "2026-12-11", "2026-12-11"))
    con.commit()
    return con


class TestConfig(unittest.TestCase):
    def test_weights_sum_to_one(self):
        cfg = C.load()
        self.assertAlmostEqual(sum(cfg["_weights"].values()), 1.0, places=6)

    def test_load_is_read_only(self):
        p = pathlib.Path(C.CONFIG_PATH)
        before = p.read_bytes()
        C.load()
        C.weights_snapshot(C.load())
        self.assertEqual(before, p.read_bytes())

    def test_bad_weights_rejected(self):
        cfg = json.loads(pathlib.Path(C.CONFIG_PATH).read_text("utf-8"))
        cfg["dimensions"]["industry_trend"]["weight"] = 0.9
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
            tmp = f.name
        with self.assertRaises(C.ConfigError):
            C.load(tmp)

    def test_missing_dim_rejected(self):
        cfg = json.loads(pathlib.Path(C.CONFIG_PATH).read_text("utf-8"))
        del cfg["dimensions"]["price_volume"]
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False)
            tmp = f.name
        with self.assertRaises(C.ConfigError):
            C.load(tmp)


class TestScoring(unittest.TestCase):
    def setUp(self):
        self.cfg = C.load()

    def test_zero_evidence_is_missing_not_zero(self):
        self.assertIsNone(S.score_policy(0))
        self.assertIsNone(S.score_news(0))
        self.assertIsNone(S.score_report_coverage(0))
        self.assertIsNone(S.score_event_mix(0, 0))
        self.assertEqual(S.score_policy(1), 60)

    def test_ret20_is_inverted_u(self):
        self.assertEqual(S.score_ret20(0.05), 85)
        self.assertEqual(S.score_ret20(0.30), 60)
        self.assertEqual(S.score_ret20(0.60), 25)
        self.assertEqual(S.score_ret20(-0.20), 30)

    def test_total_does_not_renormalize(self):
        dims = {d: {"score": 100.0, "weight": self.cfg["_weights"][d], "basis": "", "missing": []}
                for d in C.DIMS}
        dims["price_volume"] = {"score": None, "weight": self.cfg["_weights"]["price_volume"],
                                "basis": "缺失", "missing": ["ret_20d"]}
        total, cov, missing = S.total(self.cfg, dims)
        self.assertAlmostEqual(cov, 1.0 - self.cfg["_weights"]["price_volume"], places=4)
        self.assertAlmostEqual(total, (1.0 - self.cfg["_weights"]["price_volume"]) * 100, places=1)
        self.assertIn("price_volume", missing)

    def test_within_dimension_normalizes_available_subs(self):
        sub = {"industry_trend": {"report_coverage": (100.0, "x"), "board_trend": (None, None),
                                  "news_hits": (None, None)}}
        dims = S.aggregate("concept", self.cfg, sub)
        self.assertEqual(dims["industry_trend"]["score"], 100.0)
        self.assertIn("board_trend", dims["industry_trend"]["missing"])

    def test_counter_missing_does_not_block_but_downgrades_to_pending(self):
        """v9.7：没找到反向证据不再当硬门槛（会挡死优质条目），改为不得自动 approved。

        旧行为（v9.6）：gates() 直接 fail「缺少反向证据」→ 只能进观察名单。
        """
        # v3 多源门槛：支持证据需 ≥2 个不同来源且至少 1 条 A/B 级
        item = {"coverage": 1.0, "missing_dims": [], "evidence_support": [
            {"evidence_level": "fact", "url": "https://a.example/1", "credibility": "A"},
            {"evidence_level": "fact", "url": "https://b.example/2", "credibility": "B"}],
            "evidence_counter": [],
            "is_st": False, "constituents": 10, "ret20": 0.05}
        fails = S.gates(self.cfg, item)
        self.assertEqual([f for f in fails if "反向证据" in f], [])
        self.assertTrue(S.counter_missing(self.cfg, item))
        it = dict(item, score_total=83.2)
        st, rv, why = S.classify(self.cfg, it, fails, [])
        self.assertEqual((st, rv), ("recommended", "pending"))
        self.assertIn("反向证据", why)
        # 有反向证据则照旧 approved
        it2 = dict(item, score_total=83.2, evidence_counter=[{"x": 1}])
        st2, rv2, _ = S.classify(self.cfg, it2, S.gates(self.cfg, it2), [])
        self.assertEqual((st2, rv2), ("recommended", "approved"))

    def test_gate_blocks_overheat(self):
        item = {"coverage": 1.0, "missing_dims": [], "evidence_support": [
            {"evidence_level": "fact"}] * 3, "evidence_counter": [{"x": 1}], "is_st": False,
            "constituents": 10, "ret20": 0.5}
        fails = S.gates(self.cfg, item)
        self.assertTrue(any("不追高" in f for f in fails))

    def test_rumor_only_blocked(self):
        item = {"coverage": 1.0, "missing_dims": [], "evidence_support": [
            {"evidence_level": "rumor"}, {"evidence_level": "rumor"}],
            "evidence_counter": [{"x": 1}], "is_st": False, "constituents": 10, "ret20": 0.02}
        fails = S.gates(self.cfg, item)
        self.assertTrue(any("传闻" in f for f in fails))

    def test_classify_bands(self):
        item = {"score_total": 75.0, "coverage": 1.0, "missing_dims": [],
                "evidence_support": [
                    {"evidence_level": "fact", "url": "https://a.example/1", "credibility": "A"},
                    {"evidence_level": "fact", "url": "https://b.example/2", "credibility": "B"}],
                "evidence_counter": [{"title": "c1", "locator": "L1", "credibility": "B"}],
                "is_st": False, "constituents": 10, "ret20": 0.03}
        st, rv, _ = S.classify(self.cfg, item, S.gates(self.cfg, item), S.risk_flags(self.cfg, item))
        self.assertEqual((st, rv), ("recommended", "approved"))
        item2 = dict(item, score_total=60.0)
        st2, rv2, _ = S.classify(self.cfg, item2, S.gates(self.cfg, item2), [])
        self.assertEqual(st2, "watch")
        self.assertEqual(rv2, "pending")

    def test_risk_flags_recent_rally_only(self):
        item = {"ret20": 0.02, "pe_percentile": 0.5, "negative_pe": False,
                "rally_ended": True, "is_st": False}
        self.assertTrue(S.risk_flags(self.cfg, item))
        item["rally_ended"] = False
        self.assertEqual(S.risk_flags(self.cfg, item), [])

    def test_confidence_penalties(self):
        self.assertAlmostEqual(S.confidence(self.cfg, 1.0, set()), 0.95)
        self.assertLessEqual(S.confidence(self.cfg, 1.0, {"no_counter", "rumor_only"}), 0.6)


class TestPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.db = pathlib.Path(self.tmp) / "t.db"
        self.con = make_db(str(self.db))
        D.migrate(str(self.db), do_backup=False)
        self.con.close()
        self.con = D.connect(str(self.db))
        self.cfg = C.load()
        import copy
        self.cfg = copy.deepcopy(self.cfg)
        self.cfg["readiness"]["quotes_min_rows"] = 1
        self.cfg["readiness"]["index_min_codes"] = 1
        self.cfg["gates"]["min_constituents"] = 3
        self.collected = {"policy": [], "announcements": [], "news": [], "reports": [],
                          "opensource": [], "company_profile": {}, "index_history": {},
                          "_missing": [], "_probe": [], "_log": {}}

    def tearDown(self):
        self.con.close()

    def test_readiness_ok_and_not_ready(self):
        checks = RD.check(self.con, DATE, self.cfg)
        ok, msg = RD.summarize(checks)
        self.assertTrue(ok, msg)
        checks = RD.check(self.con, "2026-12-12", self.cfg)
        ok2, msg2 = RD.summarize(checks)
        self.assertFalse(ok2)
        self.assertIn("未就绪", msg2)

    def test_readiness_reports_missing_tables(self):
        con = sqlite3.connect(str(self.db))
        con.execute("DROP TABLE rec_tracking")
        con.commit()
        con.close()
        con2 = D.connect(str(self.db))
        checks = RD.check(con2, DATE, self.cfg)
        con2.close()
        self.assertFalse(RD.summarize(checks)[0])

    def test_scan_and_build_produce_traceable_evidence(self):
        hits, terms = R.scan(self.con, DATE, self.collected, self.cfg)
        self.assertIn(1, hits)
        q = R.quote_map(self.con, DATE)
        pe = R.pe_sorted(q)
        lhb = R.lhb_recent(self.con, DATE, 5)
        cname = {c["id"]: c["name"] for c in self.con.execute("SELECT id,name FROM concepts")}
        tr = [{"cid": 1, "name": "测试概念", "hits": 3, "kinds": ["reports"],
               "span_days": 2, "sustainability": "短期事件", "source": "x",
               "impact_path": "y", "evidence_refs": {}, "score_hint": 9}]
        items = B.build_concept_items(self.con, DATE, self.cfg, hits, tr, q, pe, lhb, cname)
        self.assertTrue(items)
        for it in items:
            for e in it["evidence_support"] + it["evidence_counter"]:
                self.assertTrue(e.get("locator"), "证据必须有原文定位")
                self.assertTrue(e.get("excerpt"), "证据必须有摘录")
                self.assertIn(e.get("evidence_level"), ("fact", "inference", "rumor"))

    def test_stock_item_requires_profile_for_linkage(self):
        hits, terms = R.scan(self.con, DATE, self.collected, self.cfg)
        q = R.quote_map(self.con, DATE)
        pe = R.pe_sorted(q)
        lhb = R.lhb_recent(self.con, DATE, 5)
        rp = R.report_primary_counts(self.con, DATE, 90)
        tb = {}
        for cid, t, k in terms:
            tb.setdefault(cid, []).append(t)
        tr = [{"cid": 1, "name": "测试概念", "hits": 3, "kinds": ["reports"],
               "span_days": 2, "sustainability": "短期事件", "source": "x",
               "impact_path": "y", "evidence_refs": {}, "score_hint": 9}]
        citems = B.build_concept_items(self.con, DATE, self.cfg, hits, tr, q, pe, lhb,
                                       {1: "测试概念", 2: "行业测试"})
        sitems = B.build_stock_items(self.con, DATE, self.cfg, citems, q, pe, lhb, rp, {}, hits, tb)
        self.assertTrue(sitems)
        it = sitems[0]
        self.assertIn("company_linkage", it["score"])
        miss = it["score"]["company_linkage"]["missing"]
        self.assertIn("revenue_match", miss)      # 无公司概况 → 主营子指标记缺失，不补齐
        self.assertIn("business_scope_match", miss)

    def test_ingest_is_immutable_and_versions_link(self):
        hits, terms = R.scan(self.con, DATE, self.collected, self.cfg)
        q = R.quote_map(self.con, DATE)
        tr = [{"cid": 1, "name": "测试概念", "hits": 3, "kinds": ["reports"],
               "span_days": 2, "sustainability": "短期事件", "source": "x",
               "impact_path": "y", "evidence_refs": {}, "score_hint": 9}]
        items = B.build_concept_items(self.con, DATE, self.cfg, hits, tr, q, R.pe_sorted(q),
                                      R.lhb_recent(self.con, DATE, 5),
                                      {1: "测试概念", 2: "行业测试"})
        for it in items:
            it["confidence"] = 0.5
            it["status"] = "watch"
            it["review_status"] = "pending"
        snap = C.weights_snapshot(self.cfg)
        bid = D.new_batch(self.con, DATE, "test")
        rid = I.write_run(self.con, DATE, 1, self.cfg, snap, {"state": "震荡", "risk_level": "中等",
                                                             "data_cutoff": DATE}, {}, batch_id=bid)
        I.write_items(self.con, rid, DATE, items, bid)
        self.con.commit()
        first = self.con.execute("SELECT id,thesis,score_total,is_current FROM rec_items "
                                 "WHERE ref_id='1'").fetchone()
        rid2 = I.write_run(self.con, DATE, 2, self.cfg, snap, {"state": "震荡", "risk_level": "中等",
                                                              "data_cutoff": DATE}, {}, batch_id=bid)
        for it in items:
            it["thesis"] = "第二版理由"
        I.write_items(self.con, rid2, DATE, items, bid)
        self.con.commit()
        rows = self.con.execute("SELECT id,thesis,is_current,supersedes_id,version FROM rec_items "
                                "WHERE ref_id='1' ORDER BY id").fetchall()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["thesis"], first["thesis"])          # 旧版原文未被改写
        self.assertEqual(rows[0]["is_current"], 0)
        self.assertEqual(rows[1]["supersedes_id"], rows[0]["id"])
        self.assertEqual(rows[1]["is_current"], 1)

    def test_evidence_sources_dedup(self):
        ev = {"src_kind": "政策", "title": "T", "url": "https://x", "publisher": "P",
              "publish_date": "2026-12-01", "locator": "l", "excerpt": "e",
              "evidence_level": "fact", "credibility": "A", "claim": "c"}
        a = I._register_source(self.con, ev)
        b = I._register_source(self.con, ev)
        self.assertEqual(a, b)

    def test_idempotent_version_selection(self):
        self.assertEqual(I.next_version(self.con, DATE)[0], 1)
        snap = C.weights_snapshot(self.cfg)
        bid = D.new_batch(self.con, DATE, "t")
        I.write_run(self.con, DATE, 1, self.cfg, snap, {"state": "x", "risk_level": "y",
                                                        "data_cutoff": DATE}, {}, batch_id=bid)
        self.con.commit()
        v, reason = I.next_version(self.con, DATE)
        self.assertTrue(reason and "幂等跳过" in reason)
        v2, reason2 = I.next_version(self.con, DATE, force_new=True)
        self.assertEqual(v2, 2)

    def test_tracking_is_idempotent_and_never_touches_original(self):
        snap = C.weights_snapshot(self.cfg)
        bid = D.new_batch(self.con, DATE, "t")
        rid = I.write_run(self.con, DATE, 1, self.cfg, snap, {"state": "x", "risk_level": "y",
                                                             "data_cutoff": DATE}, {}, batch_id=bid)
        item = {"kind": "stock", "ref_type": "stock", "ref_id": "600000.SH", "name": "测试股0",
                "score_total": 70.0, "coverage": 1.0, "missing_dims": [], "score": {},
                "confidence": 0.7, "review_status": "approved", "status": "recommended",
                "thesis": "原始理由", "evidence_support": [], "evidence_counter": [],
                "related": []}
        I.write_items(self.con, rid, DATE, [item], bid)
        self.con.commit()
        item_id = self.con.execute("SELECT id FROM rec_items").fetchone()[0]
        n1, _ = T.update(self.con, "2026-12-31", {"index_history": {}}, bid)
        n2, _ = T.update(self.con, "2026-12-31", {"index_history": {}}, bid)
        self.assertGreaterEqual(n1, 0)
        self.assertEqual(n2, 0, "同一 (item, as_of, horizon) 不得重复写")
        self.assertEqual(self.con.execute("SELECT thesis FROM rec_items WHERE id=?",
                                          (item_id,)).fetchone()[0], "原始理由")

    def test_report_has_eight_sections_and_empty_state(self):
        run = {"run_date": DATE, "version": 1, "data_cutoff": DATE, "created_at": "2026-12-11 18:00"}
        text = RP.render(run, self.cfg, {"state": "震荡", "risk_level": "中等", "basis": [],
                                         "data_cutoff": DATE}, [], [], {"scope": "x"})
        for name in RP.SECTIONS:
            self.assertIn(name, text)
        self.assertIn("今日暂无符合标准的推荐", text)

    def test_export_payload_shape(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("em", str(ROOT / "tools" / "export_mobile.py"))
        em = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(em)
        snap = C.weights_snapshot(self.cfg)
        bid = D.new_batch(self.con, DATE, "t")
        rid = I.write_run(self.con, DATE, 1, self.cfg, snap,
                          {"state": "震荡", "risk_level": "中等", "basis": [], "metrics": {},
                           "data_cutoff": DATE}, {"scope": "s"}, batch_id=bid,
                          trends=[{"id": 1, "cid": 1, "name": "测试概念", "hits": 3,
                                   "source": "x", "impact_path": "y",
                                   "sustainability": "短期事件", "span_days": 2, "kinds": ["reports"]}])
        item = {"kind": "concept", "ref_type": "concept", "ref_id": "1", "name": "测试概念",
                "score_total": 72.0, "coverage": 1.0, "missing_dims": [], "score": {},
                "confidence": 0.8, "review_status": "approved", "status": "recommended",
                "thesis": "t", "evidence_support": [
                    {"src_kind": "研报", "title": "x", "url": None, "publisher": "p",
                     "publish_date": DATE, "locator": "title[0:4]", "excerpt": "e",
                     "evidence_level": "fact", "credibility": "B", "claim": "c"}],
                "evidence_counter": [], "related": []}
        I.write_items(self.con, rid, DATE, [item], bid)
        self.con.commit()
        rec = em.rec_payload(self.con)
        self.assertIsNotNone(rec)
        self.assertEqual(rec["meta"]["run_date"], DATE)
        self.assertFalse(rec["meta"]["empty"])
        self.assertIn("trends", rec)
        self.assertTrue(rec["items"] and rec["evidence"])
        self.assertIn("data_quality", rec)
        for key in ("meta", "market_env", "items", "evidence", "tracking", "trends", "data_quality"):
            self.assertIn(key, rec)


if __name__ == "__main__":
    unittest.main(verbosity=2)
