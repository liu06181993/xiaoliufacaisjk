#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""phase3b 正文补抓单测（本地 fixture，不发网络请求）。

覆盖四类：
  T1 gov.cn 正文抽取（.pages_content，剔除脚本/导航）
  T2 PDF 无文本层判定（扫描件 → no_text_layer；含文本 → 正常）
  T3 access_restricted 判定（反爬/验证页命中；普通页面不误伤）
  T4 断点跳过（txt 存在且 sha 一致 → 跳过；sha 不符/缺文件 → 不跳）
"""
import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

import pymupdf  # noqa: E402
from ingest.raw import fetch_body as F  # noqa: E402


GOV_FIXTURE = """<!DOCTYPE html>
<html><head><meta charset="utf-8">
<script>var ads = 'xxxx';</script>
<style>.nav{display:none}</style>
</head><body>
<div class="header">网站导航 首页 政策 服务</div>
<div class="pages_content">
<p>为深入推进基础教育高质量发展，加快建设教育强国，现提出如下意见。</p>
<p>一、总体要求：坚持党的全面领导，落实立德树人根本任务。</p>
<p>二、主要任务：完善政策体系，加大投入力度。</p>
</div>
<div class="footer">版权所有 中国政府网 联系我们</div>
</body></html>
"""

VERIFY_FIXTURE = """<html><head><title>访问受限</title></head>
<body><div class="captcha">请输入验证码，完成人机验证后继续访问</div>
<script>window.location='/captcha';</script></body></html>
"""

NORMAL_FIXTURE = """<html><head><title>研报</title></head>
<body><div class="report-content"><p>本报告基于公开资料，聚焦AI终端与半导体长期成长。</p>
<p>盈利预测：预计2026年营收保持较快增长，风险提示：行业竞争加剧。</p></div>
</body></html>
"""


def _blank_pdf() -> bytes:
    """无任何文字层的扫描件样式 PDF（空白页）。"""
    doc = pymupdf.open()
    doc.new_page(width=595, height=842)
    data = doc.tobytes()
    doc.close()
    return data


def _text_pdf() -> bytes:
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((72, 120), "公告正文：本公司董事会审议通过相关议案。",
                     fontname="china-s", fontsize=12)
    data = doc.tobytes()
    doc.close()
    return data


class FetchBodyTest(unittest.TestCase):
    # T1 gov.cn 抽取
    def test_gov_extract_pages_content(self):
        text = F.extract_gov_body(GOV_FIXTURE)
        self.assertIn("基础教育高质量发展", text)
        self.assertIn("总体要求", text)
        self.assertIn("主要任务", text)
        # 脚本/样式/导航/版权均被剔除
        self.assertNotIn("var ads", text)
        self.assertNotIn("display:none", text)
        self.assertNotIn("网站导航", text)
        self.assertNotIn("版权所有", text)
        # 段落换行保留
        self.assertIn("\n", text)

    # T2 PDF 无文本层判定
    def test_pdf_no_text_layer(self):
        text, status = F.extract_pdf_text(_blank_pdf())
        self.assertEqual(status, "no_text_layer")
        self.assertEqual(text, "")

    def test_pdf_with_text_ok(self):
        text, status = F.extract_pdf_text(_text_pdf())
        self.assertIsNone(status)
        self.assertIn("董事会", text)

    # T3 access_restricted 判定
    def test_access_restricted_marker(self):
        self.assertTrue(F.is_access_restricted(VERIFY_FIXTURE))
        self.assertTrue(F.is_access_restricted("安全验证 访问被拒绝"))
        self.assertFalse(F.is_access_restricted(NORMAL_FIXTURE))
        self.assertFalse(F.is_access_restricted(""))

    def test_classify_host(self):
        self.assertEqual(F.classify_host("https://www.gov.cn/zhengce/1.htm"), "gov")
        self.assertEqual(F.classify_host("http://static.cninfo.com.cn/finalpage/x.PDF"), "cninfo")
        self.assertEqual(F.classify_host("https://data.eastmoney.com/report/info/AP.html"), "eastmoney")
        self.assertEqual(F.classify_host("https://example.com/a"), "other")

    # T4 断点跳过
    def test_resume_skip_matching_sha(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "123.txt"
            content = "断点续跑正文"
            p.write_text(content, encoding="utf-8")
            sha = hashlib.sha256(content.encode("utf-8")).hexdigest()
            rec = {"raw_id": 123, "status": "ok", "sha256": sha,
                   "txt_path": str(p)}
            self.assertTrue(F.should_skip(rec, p))

    def test_resume_skip_mismatch_sha(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "123.txt"
            p.write_text("旧正文", encoding="utf-8")
            rec = {"raw_id": 123, "status": "ok",
                   "sha256": hashlib.sha256("另一版正文".encode("utf-8")).hexdigest()}
            self.assertFalse(F.should_skip(rec, p))

    def test_resume_skip_missing_txt(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "123.txt"
            rec = {"raw_id": 123, "status": "ok",
                   "sha256": hashlib.sha256(b"x").hexdigest()}
            self.assertFalse(F.should_skip(rec, p))

    def test_failed_record_not_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "123.txt"
            rec = {"raw_id": 123, "status": "http_error", "sha256": None}
            self.assertFalse(F.should_skip(rec, p))


if __name__ == "__main__":
    unittest.main(verbosity=2)
