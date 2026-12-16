#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从详情页 HTML 提取 zwinfo.attach_url，生成 PDF 下载清单（manifest）。

用法：
  python3 tools/report_agent/pdf_manifest.py --limit 30 --out /tmp/pdf_manifest.json
"""
import argparse, json, pathlib, re, sqlite3, time, urllib.request
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/126.0 Safari/537.36")


def fetch(url, retries=3):
    for _ in range(retries):
        try:
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Referer": "https://data.eastmoney.com/"})
            return urllib.request.urlopen(req, timeout=25).read().decode("utf-8", "replace")
        except Exception:
            time.sleep(1.5)
    return None


def main(argv):
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "db/stock.db"))
    ap.add_argument("--limit", type=int, default=30)
    ap.add_argument("--out", default="/tmp/pdf_manifest.json")
    a = ap.parse_args(argv)

    con = sqlite3.connect(a.db); con.row_factory = sqlite3.Row
    rows = con.execute(
        """SELECT r.id, r.stable_id, r.published_at, r.org, rs.code
           FROM reports r
           JOIN report_stocks rs ON rs.rid=r.id AND rs.role='primary_coverage'
           ORDER BY r.published_at DESC, r.id DESC LIMIT ?""", (a.limit,)).fetchall()

    manifest, miss = [], []
    for r in rows:
        info = r["stable_id"].replace("rep_", "", 1)
        html = fetch(f"https://data.eastmoney.com/report/info/{info}.html")
        url = None
        if html:
            m = re.search(r'"attach_url"\s*:\s*"([^"]+)"', html)
            if m:
                url = m.group(1).replace("\\/", "/")
        if not url:
            miss.append(r["id"])
            continue
        manifest.append({
            "rid": r["id"], "info_code": info, "org": r["org"],
            "code": r["code"], "published_at": (r["published_at"] or "")[:10],
            "attach_url": url,
        })
        time.sleep(0.3)

    path = pathlib.Path(a.out)
    path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1), "utf-8")
    print("manifest %d 条，缺 attach_url %d 条：%s" % (len(manifest), len(miss), miss))
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(main(sys.argv[1:]))
