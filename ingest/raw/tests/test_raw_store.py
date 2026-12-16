#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""原始资料层（schema 17）单测：原文不可覆盖、去重、失败留痕、可追溯。"""
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import db_migrate  # noqa: E402
from ingest.raw import store as R  # noqa: E402


class RawStoreTest(unittest.TestCase):
    def setUp(self):
        self.db = Path(tempfile.mkdtemp()) / "raw.db"
        self.assertEqual(db_migrate.main(["up", "--db", str(self.db), "--fresh"]), 0)
        self.con = sqlite3.connect(str(self.db), isolation_level=None)
        self.con.row_factory = sqlite3.Row
        self.src = R.ensure_source(self.con, "政策", "国务院政策", "中国政府网", "https://www.gov.cn/a.htm")

    def test_insert_and_dedup(self):
        rec = R.make_record(source_type="policy", title="关于X的意见", url="https://www.gov.cn/a.htm",
                            publisher="中国政府网", published_at="2026-12-10",
                            raw_obj={"title": "关于X的意见", "url": "https://www.gov.cn/a.htm"},
                            source_id=self.src, batch_id="b1")
        ins, sk, fa = R.write_items(self.con, [rec, rec])
        self.assertEqual((ins, sk, fa), (1, 1, 0))
        # 再跑一遍，仍然不新增
        ins2, sk2, _ = R.write_items(self.con, [rec])
        self.assertEqual((ins2, sk2), (0, 1))
        n = self.con.execute("SELECT COUNT(*) FROM raw_items").fetchone()[0]
        self.assertEqual(n, 1)

    def test_raw_content_cannot_be_overwritten(self):
        rec = R.make_record(source_type="policy", title="原文", url="https://x/1", publisher="p",
                            published_at="2026-12-10", raw_obj={"a": 1}, source_id=self.src)
        R.write_items(self.con, [rec])
        with self.assertRaises(sqlite3.IntegrityError) as ctx:
            self.con.execute("UPDATE raw_items SET raw_content='{\"cleaned\":true}' WHERE id=1")
        self.assertIn("不可覆盖", str(ctx.exception))

    def test_parse_failure_keeps_raw(self):
        rec = R.make_record(source_type="report", title="研报正文解析失败", url="https://x/2", publisher="某所",
                            published_at="2026-12-11", raw_obj={"title": "研报", "pdf": "binary"},
                            source_id=self.src, parse_status="failed",
                            parse_error="PDF 抽取超时，保留原始响应")
        R.write_items(self.con, [rec])
        row = self.con.execute("SELECT parse_status,parse_error,raw_content,kind FROM raw_items").fetchone()
        self.assertEqual(row["parse_status"], "failed")
        self.assertIn("PDF", row["parse_error"])
        self.assertIn("binary", row["raw_content"])
        self.assertEqual(row["kind"], "research_note")      # 研报映射到 CHECK 允许的 kind

    def test_traceability_columns(self):
        rec = R.make_record(source_type="announcement", title="公告", url="https://x/3", publisher="巨潮",
                            published_at="2026-12-11", raw_obj={"t": "公告"}, source_id=self.src,
                            stock_codes=["600000"], industry="银行", tags=["增持"], batch_id="b9")
        R.write_items(self.con, [rec], batch_id="b9")
        r = self.con.execute("SELECT * FROM raw_items").fetchone()
        for col in ("source_name", "source_type", "source_url", "published_at", "content_hash",
                    "raw_content", "content_type", "parse_status", "dedup_key", "related_stock_codes",
                    "related_industry", "topic_tags", "batch_id"):
            self.assertIsNotNone(r[col], col)
        self.assertIn("600000", r["related_stock_codes"])
        self.assertEqual(r["batch_id"], "b9")


if __name__ == "__main__":
    unittest.main(verbosity=2)
