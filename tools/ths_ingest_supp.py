#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同花顺 F10 gnStockList 漏失补数（不覆盖既有 63,366 条关联）。

输入：ingest/ths/concepts_supp.jsonl（tools/ths_crawl2.py 产出，含 常规概念/新兴概念/其他概念 三段）
做三件事：
  1) 为每只被重抓的股票建一条独立来源（title 带「gnStockList 补充」，与旧 5,575 条 THS 来源区分）；
  2) 库内没有的概念名，按页面原文新建 concepts（ext 记 board_code / group / src，clid 为空）；
  3) 缺的 (code,cid) 关联按 INSERT OR IGNORE 写入，strength='相关'，basis=页面「概念解析」原文。
既有关联（含旧 63,366 条、含 strength='核心'）一律不动。

用法：python3 tools/ths_ingest_supp.py [--dry]
日志：ingest/raw/core/<date>/ths_supp_ingest.json
"""
import argparse
import hashlib
import json
import pathlib
import sqlite3
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "db" / "stock.db"
SUPP = ROOT / "ingest" / "ths" / "concepts_supp.jsonl"
OUTDIR = ROOT / "ingest" / "raw" / "core"
LOCATOR = "F10「概念题材」页「新兴概念」/「其他概念」段落的 td.gnStockList 行（旧解析器漏失组）"


def fingerprint(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:20]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true")
    args = ap.parse_args()
    con = sqlite3.connect(str(DB), timeout=60)
    con.row_factory = sqlite3.Row
    now = time.strftime("%Y-%m-%d %H:%M:%S")

    code_map = {r["code"].split(".")[0]: r["code"] for r in con.execute("select code from stocks")}
    concept_id = {r["name"]: r["id"] for r in con.execute("select id,name from concepts")}
    existing_links = {(r[0], r[1]) for r in con.execute(
        "select code,cid from stock_concepts where is_active=1")}

    stats = {"stocks": 0, "items": 0, "skip_has_link": 0, "skip_dup_in_page": 0,
             "new_links_existing_concept": 0, "new_concepts": 0, "new_links_new_concept": 0,
             "skip_no_stock": 0, "sources_added": 0, "per_stock": {}}
    detail = []
    recs = [json.loads(l) for l in SUPP.read_text("utf-8").splitlines() if l.strip()]
    cur = con.cursor()
    if not args.dry:
        cur.execute("begin")

    for rec in recs:
        code6 = rec["code"]
        code = code_map.get(code6)
        if not code:
            stats["skip_no_stock"] += 1
            continue
        stats["stocks"] += 1
        # 1) 每股一条独立来源
        fp = fingerprint("ths_supp", code6)
        srow = cur.execute("select id from sources where fingerprint=?", (fp,)).fetchone()
        if srow:
            sid = srow["id"]
        else:
            sid = cur.execute(
                """insert into sources(kind,title,publisher,url,publish_date,raw_excerpt,locator,
                       credibility,fingerprint,created_at,updated_at)
                   values('数据库',?,?,?,?,?,?,'B',?,?,?)""",
                ("同花顺 F10 概念题材 · %s(%s)｜gnStockList 补充" % (rec.get("name") or "", code6),
                 "同花顺", rec["url"], (rec.get("fetched_at") or now)[:10],
                 "；".join(it["reason"] for it in rec["concepts"] if it.get("reason"))[:2000],
                 LOCATOR, fp, now, now)).lastrowid
            stats["sources_added"] += 1
        seen = set()
        added = 0
        for it in rec["concepts"]:
            name = (it.get("concept") or "").strip()
            if not name or name in seen:
                stats["skip_dup_in_page"] += 1
                continue
            seen.add(name)
            stats["items"] += 1
            cid = concept_id.get(name)
            is_new_concept = cid is None
            if is_new_concept:
                ext = {"board_code": it.get("board_code"), "clid": it.get("clid"),
                       "group": it.get("group"), "src": "ths_f10_gnstocklist",
                       "stock_count": None, "leaders": []}
                csrc = cur.execute("select id from sources where fingerprint=?",
                                   (fingerprint("ths_concept_supp", name),)).fetchone()
                if csrc:
                    cid_src = csrc["id"]
                else:
                    cid_src = cur.execute(
                        """insert into sources(kind,title,publisher,url,publish_date,raw_excerpt,
                               locator,credibility,fingerprint,created_at,updated_at)
                           values('数据库',?,?,?,?,?,?,'B',?,?,?)""",
                        ("同花顺 F10 概念题材 · %s（新兴/其他概念）" % name, "同花顺", rec["url"],
                         (rec.get("fetched_at") or now)[:10], it.get("reason") or "",
                         LOCATOR, fingerprint("ths_concept_supp", name), now, now)).lastrowid
                cid = cur.execute(
                    """insert into concepts(name,category,definition,heat,source_id,evidence_level,
                           confidence,review_status,created_at,updated_at,ext)
                       values(?, '概念', ?, 0, ?, 'fact', 0.8, 'pending', ?, ?, ?)""",
                    (name, it.get("reason") or None, cid_src, now, now,
                     json.dumps(ext, ensure_ascii=False))).lastrowid
                concept_id[name] = cid
                stats["new_concepts"] += 1
            if (code, cid) in existing_links:
                stats["skip_has_link"] += 1
                detail.append({"code": code, "concept": name, "action": "has_link"})
                continue
            cur.execute(
                """insert or ignore into stock_concepts(code,cid,strength,basis,evidence_level,
                       confidence,source_id,valid_from,is_active,created_at,updated_at)
                   values(?,?,'相关',?,'fact',0.8,?,?,1,?,?)""",
                (code, cid, it.get("reason") or None, sid, (rec.get("fetched_at") or now)[:10],
                 now, now))
            existing_links.add((code, cid))
            added += 1
            if is_new_concept:
                stats["new_links_new_concept"] += 1
            else:
                stats["new_links_existing_concept"] += 1
            detail.append({"code": code, "concept": name, "action": "added",
                           "new_concept": is_new_concept, "group": it.get("group")})
        stats["per_stock"][code] = added

    # 回填新概念的 stock_count
    if not args.dry:
        for r in cur.execute("""select c.id, count(sc.id) n from concepts c
                                join stock_concepts sc on sc.cid=c.id and sc.is_active=1
                                where c.ext like '%ths_f10_gnstocklist%' group by c.id"""):
            row = cur.execute("select ext from concepts where id=?", (r["id"],)).fetchone()
            try:
                e = json.loads(row["ext"])
            except Exception:
                continue
            e["stock_count"] = r["n"]
            cur.execute("update concepts set ext=?, updated_at=? where id=?",
                        (json.dumps(e, ensure_ascii=False), now, r["id"]))
        con.commit()

    out = OUTDIR / time.strftime("%Y-%m-%d")
    out.mkdir(parents=True, exist_ok=True)
    p = out / "ths_supp_ingest.json"
    now2 = time.strftime("%H:%M:%S")
    p.write_text(json.dumps({"dry": args.dry, "at": now2, "stats": stats, "detail": detail},
                            ensure_ascii=False, indent=1), encoding="utf-8")
    print(json.dumps(stats, ensure_ascii=False, indent=1))
    print("日志：", p)
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
