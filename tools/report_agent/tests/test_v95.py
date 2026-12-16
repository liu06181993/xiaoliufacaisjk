#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v9.5 批次1 回归测试：预测年份基准 / 稀疏包不覆盖 / 显式更正 / 导入包严格校验。

直接跑：
  python3 tools/report_agent/tests/test_v95.py            # 全部
  python3 tools/report_agent/tests/test_v95.py -v         # 详细
不依赖外网：collect 用假 fetch_page，数据库用临时空库（schema.sql + v13 迁移）。
"""
import importlib.util
import json
import pathlib
import sqlite3
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT / "tools" / "report_agent"))

import collect_eastmoney as CE          # noqa: E402
import ingest_reports as IR             # noqa: E402
import validate_pack as VP              # noqa: E402
import migrate_reports_v13 as M13       # noqa: E402


def fresh_db():
    """临时库：schema.sql 全量 + v13 加列。"""
    tmp = tempfile.NamedTemporaryFile(suffix=".db", delete=False)
    tmp.close()
    con = sqlite3.connect(tmp.name)
    con.executescript((ROOT / "tools" / "schema.sql").read_text("utf-8"))
    for table, col, typ in M13.ADD:
        con.execute("ALTER TABLE %s ADD COLUMN %s %s" % (table, col, typ))
    con.execute("INSERT OR REPLACE INTO meta (k,v) VALUES ('schema_version','13')")
    con.execute("INSERT OR IGNORE INTO stocks (code,name,market,created_at,updated_at)"
                " VALUES ('300308.SZ','中际旭创','SZ','2026-12-01','2026-12-01')")
    con.execute("INSERT OR IGNORE INTO stocks (code,name,market,created_at,updated_at)"
                " VALUES ('000001.SZ','平安银行','SZ','2026-12-01','2026-12-01')")
    con.execute("INSERT OR IGNORE INTO concepts (id,name,created_at,updated_at)"
                " VALUES (56,'电子布','2026-12-01','2026-12-01')")
    con.commit()
    con.close()
    return tmp.name


# ---------------------------------------------------------------- 1. 年份基准
class TestFiscalBaseYear(unittest.TestCase):
    def test_year_end(self):
        self.assertEqual(CE.fiscal_base_year("2025-12-31T00:00:00+08:00", "2025-12-31", "2026-01-05"),
                         (2025, "publish_date"))

    def test_year_start(self):
        self.assertEqual(CE.fiscal_base_year("2026-01-01T00:00:00+08:00", "2026-01-01", "2026-01-05"),
                         (2026, "publish_date"))

    def test_leap_day(self):
        self.assertEqual(CE.fiscal_base_year("2024-02-29T00:00:00+08:00", "2024-02-29", "2024-03-01"),
                         (2024, "publish_date"))

    def test_fallback_report_date(self):
        self.assertEqual(CE.fiscal_base_year(None, "2024-06-30", "2024-07-01"),
                         (2024, "report_date"))

    def test_fallback_window(self):
        self.assertEqual(CE.fiscal_base_year(None, None, "2023-12-31"),
                         (2023, "query_window_end"))

    def test_collect_uses_publish_year_not_today(self):
        """历史研报（2024-12）补录时，预测年度必须是 2024E/2025E/2026E，而不是今天年份。"""
        row = {
            "infoCode": "AP202412010000001", "title": "中际旭创深度报告",
            "orgSName": "测试证券", "publishDate": "2024-12-01 00:00:00.000",
            "stockCode": "300308", "market": "SHANGHAI",
            "predictThisYearEps": 1.1, "predictNextYearEps": 2.2, "predictNextTwoYearEps": 3.3,
            "predictThisYearPe": 10, "predictNextYearPe": 20, "predictNextTwoYearPe": 30,
            "researcher": "张三", "reportType": 1,
        }
        orig = CE.fetch_page
        CE.fetch_page = lambda begin, end, qtype, page, size=100: (
            {"hits": 1, "data": [row]} if page == 1 else {"hits": 1, "data": []})
        try:
            items, _, _, _ = CE.collect("2024-11-01", "2024-12-31", [0], {"300308.SZ"})
        finally:
            CE.fetch_page = orig
        self.assertEqual(len(items), 1)
        fy = [(f["fiscal_year"], f["fiscal_year_basis"], f["fiscal_year_status"])
              for f in items[0]["forecasts"]]
        self.assertEqual([x[0] for x in fy], ["2024E", "2025E", "2026E"])
        self.assertTrue(all(x[1] == "publish_date" for x in fy))
        self.assertTrue(all(x[2] == "pending" for x in fy), "口径未确认，必须标 pending 待核验")

    def test_collect_missing_publish_date(self):
        row = {
            "infoCode": "AP202312310000002", "title": "年末无发布日期样本",
            "orgSName": "测试证券", "publishDate": "",
            "stockCode": "300308", "market": "SHANGHAI",
            "predictThisYearEps": 0.5, "predictNextYearEps": None, "predictNextTwoYearEps": None,
        }
        orig = CE.fetch_page
        CE.fetch_page = lambda begin, end, qtype, page, size=100: (
            {"hits": 1, "data": [row]} if page == 1 else {"hits": 1, "data": []})
        try:
            items, _, _, _ = CE.collect("2023-12-01", "2023-12-31", [0], {"300308.SZ"})
        finally:
            CE.fetch_page = orig
        f = items[0]["forecasts"][0]
        self.assertEqual(f["fiscal_year"], "2023E")
        # 无发布日期时退回报告日期（此处 day 被窗口末兜底填充），basis 必须显式记明
        self.assertIn(f["fiscal_year_basis"], ("report_date", "query_window_end"))
        self.assertEqual(f["fiscal_year_status"], "pending")


# ---------------------------------------------------------------- 2. 稀疏包
class TestForecastUpsert(unittest.TestCase):
    def setUp(self):
        self.db = fresh_db()
        self.con = sqlite3.connect(self.db)
        self.con.row_factory = sqlite3.Row
        self.rid = 1
        self.con.execute(
            "INSERT INTO reports (id,date,org,title,created_at,updated_at)"
            " VALUES (1,'2026-12-10','测试证券','中际旭创深度','2026-12-10','2026-12-10')")
        self.con.commit()

    def tearDown(self):
        self.con.close()
        pathlib.Path(self.db).unlink(missing_ok=True)

    def _fy(self, fy="2026E", code="300308.SZ"):
        return dict(self.con.execute(
            "SELECT * FROM report_forecasts WHERE rid=? AND code=? AND fiscal_year=?",
            (self.rid, code, fy)).fetchone())

    def test_full_then_sparse_keeps_old_values(self):
        conflicts = []
        IR.upsert_forecasts(self.con, self.rid, [{
            "code": "300308.SZ", "fiscal_year": "2026E",
            "revenue": 500.0, "net_profit": 80.0, "eps": 2.5, "pe": 25.0,
        }], conflicts)
        self.con.commit()
        before = self._fy()
        self.assertEqual((before["revenue"], before["eps"]), (500.0, 2.5))

        # 稀疏包：只有 eps，其余缺字段为 None
        IR.upsert_forecasts(self.con, self.rid, [{
            "code": "300308.SZ", "fiscal_year": "2026E", "eps": 2.8,
            "revenue": None, "net_profit": None, "pe": None,
        }], conflicts)
        self.con.commit()
        after = self._fy()
        self.assertEqual(after["eps"], 2.8, "非空新值应更新")
        self.assertEqual(after["revenue"], 500.0, "NULL 不得擦掉旧 revenue")
        self.assertEqual(after["net_profit"], 80.0, "NULL 不得擦掉旧 net_profit")
        self.assertEqual(after["pe"], 25.0, "NULL 不得擦掉旧 pe")

    def test_all_null_pack_changes_nothing(self):
        IR.upsert_forecasts(self.con, self.rid, [{
            "code": "300308.SZ", "fiscal_year": "2026E", "eps": 1.0, "revenue": 10.0}], [])
        self.con.commit()
        IR.upsert_forecasts(self.con, self.rid, [{
            "code": "300308.SZ", "fiscal_year": "2026E",
            "eps": None, "revenue": None, "net_profit": None, "pe": None}], [])
        self.con.commit()
        row = self._fy()
        self.assertEqual((row["eps"], row["revenue"]), (1.0, 10.0))

    def test_change_logged(self):
        IR.upsert_forecasts(self.con, self.rid, [{
            "code": "300308.SZ", "fiscal_year": "2026E", "eps": 1.0}], [], batch_id=7)
        IR.upsert_forecasts(self.con, self.rid, [{
            "code": "300308.SZ", "fiscal_year": "2026E", "eps": 3.0}], [], batch_id=8)
        self.con.commit()
        rows = self.con.execute(
            "SELECT action,field,old_value,new_value,batch_id FROM changelog "
            "WHERE entity_type='report_forecast' ORDER BY id").fetchall()
        self.assertTrue(rows)
        last = rows[-1]
        self.assertEqual((last["action"], last["field"]), ("update", "eps"))
        self.assertEqual((last["old_value"], last["new_value"]), ("1.0", "3.0"))

    def test_explicit_clear(self):
        IR.upsert_forecasts(self.con, self.rid, [{
            "code": "300308.SZ", "fiscal_year": "2026E", "eps": 2.0, "pe": 20.0}], [])
        self.con.commit()
        n = IR.apply_forecast_clears(self.con, self.rid, [{
            "code": "300308.SZ", "fiscal_year": "2026E", "fields": ["pe"],
            "reason": "原始记录有误，撤回 PE"}], conflicts=[], batch_id=9)
        self.con.commit()
        self.assertEqual(n, 1)
        row = self._fy()
        self.assertIsNone(row["pe"], "显式更正应清空")
        self.assertEqual(row["metric_status"], "cleared")
        self.assertEqual(row["eps"], 2.0, "未列入 fields 的字段不受影响")
        log = self.con.execute(
            "SELECT action,reason FROM changelog WHERE entity_type='report_forecast' "
            "AND action='invalidate'").fetchone()
        self.assertIsNotNone(log)
        self.assertIn("撤回", log["reason"])


# ---------------------------------------------------------------- 3. 校验器
class TestValidatePack(unittest.TestCase):
    def run_pack(self, items, db=None):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump(items, tmp, ensure_ascii=False)
        tmp.close()
        try:
            argv = [tmp.name] + (["--db", db] if db else [])
            return VP.main(argv)
        finally:
            pathlib.Path(tmp.name).unlink(missing_ok=True)

    def good(self, **kw):
        base = {"id": "rep_1", "title": "中际旭创深度报告", "org": "测试证券",
                "date": "2026-12-10", "report_type": "company_deep",
                "forecasts": [{"code": "300308.SZ", "fiscal_year": "2026E", "eps": 2.5,
                               "fiscal_year_basis": "publish_date",
                               "fiscal_year_status": "pending"}]}
        base.update(kw)
        return base

    def test_ok(self):
        self.assertEqual(self.run_pack([self.good()]), 0)

    def test_fake_calendar_date(self):
        self.assertEqual(self.run_pack([self.good(date="2026-02-30")]), 1)

    def test_fake_leap_day(self):
        self.assertEqual(self.run_pack([self.good(date="2025-02-29")]), 1)

    def test_date_wrong_type_does_not_crash(self):
        self.assertEqual(self.run_pack([self.good(date=20261210)]), 1)

    def test_title_wrong_type(self):
        self.assertEqual(self.run_pack([self.good(title={"a": 1})]), 1)

    def test_numeric_string_rejected(self):
        self.assertEqual(self.run_pack([self.good(
            forecasts=[{"code": "300308.SZ", "fiscal_year": "2026E", "eps": "2.5"}])]), 1)

    def test_forecast_range(self):
        self.assertEqual(self.run_pack([self.good(
            forecasts=[{"code": "300308.SZ", "fiscal_year": "2026E", "eps": 99999}])]), 1)

    def test_fiscal_year_format(self):
        self.assertEqual(self.run_pack([self.good(
            forecasts=[{"code": "300308.SZ", "fiscal_year": "2026", "eps": 1}])]), 1)

    def test_url_protocol(self):
        self.assertEqual(self.run_pack([self.good(url="ftp://x.com/a")]), 1)
        self.assertEqual(self.run_pack([self.good(url="javascript:alert(1)")]), 1)
        self.assertEqual(self.run_pack([self.good(url="https://data.eastmoney.com/a")]), 0)

    def test_duplicate_id(self):
        self.assertEqual(self.run_pack([self.good(), self.good()]), 1)

    def test_duplicate_hash(self):
        self.assertEqual(self.run_pack([
            self.good(id="rep_1", content_hash="abc"),
            self.good(id="rep_2", content_hash="abc")]), 1)

    def test_too_many_items(self):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump([self.good(id="rep_%d" % i, title="t%d" % i) for i in range(30)], tmp)
        tmp.close()
        try:
            self.assertEqual(VP.main([tmp.name, "--max-items", "10"]), 2)
        finally:
            pathlib.Path(tmp.name).unlink(missing_ok=True)

    def test_schema_version_type(self):
        tmp = tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8")
        json.dump({"schema_version": "v1", "items": [self.good()]}, tmp)
        tmp.close()
        try:
            self.assertEqual(VP.main([tmp.name]), 2)
        finally:
            pathlib.Path(tmp.name).unlink(missing_ok=True)

    def test_foreign_key_stock(self):
        db = fresh_db()
        try:
            self.assertEqual(self.run_pack([self.good(
                forecasts=[{"code": "999999.SZ", "fiscal_year": "2026E", "eps": 1}])], db=db), 1)
            self.assertEqual(self.run_pack([self.good()], db=db), 0)
        finally:
            pathlib.Path(db).unlink(missing_ok=True)

    def test_foreign_key_concept(self):
        db = fresh_db()
        try:
            self.assertEqual(self.run_pack([self.good(concept_ids=[99999])], db=db), 1)
            self.assertEqual(self.run_pack([self.good(concept_ids=[56])], db=db), 0)
        finally:
            pathlib.Path(db).unlink(missing_ok=True)

    def test_attachment_absolute_path(self):
        self.assertEqual(self.run_pack([self.good(attachments=["/etc/passwd"])]), 1)
        self.assertEqual(self.run_pack([self.good(attachments=["../x.pdf"])]), 1)

    def test_error_message_locates_record_and_field(self):
        import io
        from contextlib import redirect_stdout
        buf = io.StringIO()
        with redirect_stdout(buf):
            self.run_pack([self.good(date="2026-02-30")])
        out = buf.getvalue()
        self.assertIn("第 1 条", out)
        self.assertIn("id=rep_1", out)
        self.assertIn("date", out)


if __name__ == "__main__":
    unittest.main(verbosity=2)
