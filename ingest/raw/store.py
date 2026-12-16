#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""原始资料层写入器（schema 17 · 第二批 P1）

一条记录 = 采集到的**原始响应**，不是清洗结果：
  - 采集成功即写（哪怕只有标题+链接：parse_status='raw_only'，写明原因）；
  - 解析失败也写，parse_status='failed' + parse_error，原文照留；
  - 原文只增不改：raw_content 上有 BEFORE UPDATE 触发器（schema 17），
    任何「用清洗结果覆盖原文」的写入都会被 SQLite 拒绝；
  - 去重：dedup_key = 类型|来源|content_hash，唯一索引，重复采集只跳过不新增。

事实 / 推断 / 人工确认分开存：raw_items 只放**原文事实**；模型或规则推断写 rec_evidence，
人工确认写 review_status，不回流覆盖 raw_items。
"""
import hashlib
import json
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LAST_ERRORS = []


# raw_items.kind 有 CHECK 约束（policy/announcement/news/oss/research_note）；
# 研报用 research_note，source_type 仍记 report，两者不混用。
KIND_MAP = {"policy": "policy", "announcement": "announcement", "report": "research_note",
            "news": "news", "oss": "oss"}


def content_hash(text):
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def ensure_source(con, kind, title, publisher, url):
    """按 url 找已有来源，找不到就建一条；返回 source_id。"""
    if url:
        r = con.execute("SELECT id FROM sources WHERE url=? LIMIT 1", (url,)).fetchone()
        if r:
            return r[0]
    r = con.execute("SELECT id FROM sources WHERE url IS ? AND title=? AND publisher=? LIMIT 1",
                    (url, title, publisher)).fetchone()
    if r:
        return r[0]
    fp = content_hash("%s|%s|%s" % (kind, title, url))[:20]
    cur = con.execute(
        "INSERT INTO sources(kind,title,publisher,url,credibility,lang,fingerprint,created_at,updated_at)"
        " VALUES(?,?,?,?,'B','zh',?,datetime('now','localtime'),datetime('now','localtime'))",
        (kind, title, publisher, url, fp))
    return cur.lastrowid


def make_record(*, source_type, title, url, publisher, published_at, raw_obj,
                source_id=None, stock_codes=None, industry=None, tags=None,
                content_type="json", parse_status="raw_only", parse_error=None,
                batch_id=None, evidence_level="B"):
    payload = json.dumps(raw_obj, ensure_ascii=False, sort_keys=True)
    return {
        "kind": KIND_MAP.get(source_type, "research_note"),
        "title": (title or "")[:300],
        "content": (raw_obj.get("excerpt") or raw_obj.get("content") or "")[:4000] if isinstance(raw_obj, dict) else "",
        "url": url,
        "publisher": publisher,
        "publish_date": (published_at or "")[:10],
        "source_id": source_id,
        "source_name": publisher,
        "source_type": source_type,
        "source_url": url,
        "published_at": published_at,
        "content_hash": content_hash(payload),
        "raw_content": payload,
        "content_type": content_type,
        "parse_status": parse_status,
        "parse_error": parse_error,
        "related_stock_codes": json.dumps(stock_codes or [], ensure_ascii=False),
        "related_industry": industry,
        "topic_tags": json.dumps(tags or [], ensure_ascii=False),
        "batch_id": batch_id,
        "evidence_level": evidence_level,
    }


def write_items(con, records, batch_id=None, dedup=True):
    """批量写 raw_items。返回 (inserted, skipped, failed)。

    单条失败不影响其它条：失败的那条照样落库（parse_status='failed'），并把异常写进 parse_error。
    """
    ins = skipped = failed = 0
    errors = []
    for rec in records:
        rec = dict(rec)
        rec["batch_id"] = rec.get("batch_id") or batch_id
        rec.setdefault("dedup_key", None)
        if dedup and not rec.get("dedup_key"):
            rec["dedup_key"] = "%s|%s|%s" % (rec.get("source_type"), rec.get("source_id") or rec.get("publisher"),
                                             rec.get("content_hash"))
        try:
            cur = con.execute(
                "INSERT INTO raw_items(kind,title,content,url,publisher,publish_date,collected_at,source_id,"
                "fingerprint,evidence_level,confidence,review_status,batch_id,raw_json,created_at,"
                "source_name,source_type,source_url,published_at,content_hash,raw_content,content_type,"
                "parse_status,parse_error,dedup_key,related_stock_codes,related_industry,topic_tags) "
                "VALUES(?,?,?,?,?,?,datetime('now','localtime'),?,?,?,?,?,?,?,datetime('now','localtime'),"
                "?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (rec.get("kind"), rec.get("title"), rec.get("content"), rec.get("url"), rec.get("publisher"),
                 rec.get("publish_date"), rec.get("source_id"), rec.get("content_hash"), rec.get("evidence_level"),
                 None, "pending", rec.get("batch_id"), rec.get("raw_content"), rec.get("source_name"),
                 rec.get("source_type"), rec.get("source_url"), rec.get("published_at"), rec.get("content_hash"),
                 rec.get("raw_content"), rec.get("content_type"), rec.get("parse_status"), rec.get("parse_error"),
                 rec.get("dedup_key"), rec.get("related_stock_codes"), rec.get("related_industry"),
                 rec.get("topic_tags")))
            ins += 1
        except sqlite3.IntegrityError as e:
            if "UNIQUE" in str(e):
                skipped += 1
                continue
            failed += 1
            errors.append({"title": rec.get("title"), "error": str(e)})
            con.execute(
                "INSERT OR IGNORE INTO raw_items(kind,title,url,publisher,publish_date,collected_at,source_id,"
                "batch_id,raw_json,created_at,source_type,source_url,published_at,content_hash,raw_content,"
                "content_type,parse_status,parse_error,dedup_key) VALUES(?,?,?,?,?,datetime('now','localtime'),"
                "?,?,?,datetime('now','localtime'),?,?,?,?,?,?, 'failed', ?, ?)",
                (rec.get("kind"), rec.get("title"), rec.get("url"), rec.get("publisher"), rec.get("publish_date"),
                 rec.get("source_id"), rec.get("batch_id"), rec.get("raw_content"), rec.get("source_type"),
                 rec.get("source_url"), rec.get("published_at"), rec.get("content_hash"), rec.get("raw_content"),
                 rec.get("content_type"), str(e), rec.get("dedup_key")))
    global LAST_ERRORS
    LAST_ERRORS = errors
    return ins, skipped, failed


def ensure_batch(con, tag, date, counts=None):
    """raw_items.batch_id 有外键指向 batches(id)（整数），所以文本批次标记要先换成 batches 行。"""
    r = con.execute("SELECT id FROM batches WHERE summary=? AND date=? LIMIT 1",
                    ("原始资料层：" + tag, date)).fetchone()
    if r:
        return r[0]
    con.execute("INSERT INTO batches(date,summary,counts,status,created_at) VALUES(?,?,?,'ok',"
                "datetime('now','localtime'))",
                (date, "原始资料层：" + tag, json.dumps(counts or {}, ensure_ascii=False)))
    return con.execute("SELECT last_insert_rowid()").fetchone()[0]


def backfill_dir(con, out_dir, batch_id, types=("policy", "announcement", "report")):
    """把一次采集目录里的 policy/announcements/reports 三类原样收进 raw_items。

    只存采集到的原始 payload（标题/来源/链接/日期/摘录）；正文没抓就 parse_status='raw_only' 并写明原因，
    绝不假装解析成功，也绝不把后续清洗结果写回 raw_items。
    """
    out_dir = Path(out_dir)
    _date = out_dir.name
    if not isinstance(batch_id, int):
        batch_id = ensure_batch(con, str(batch_id), _date)
    stats = {"batch_id": batch_id}
    specs = [("policy", "policy.json", "政策"), ("announcement", "announcements.json", "公告"),
             ("report", "reports.json", "研报")]
    for stype, fname, label in specs:
        if stype not in types:
            continue
        p = out_dir / fname
        if not p.exists():
            stats[stype] = {"file": str(p), "records": 0, "inserted": 0, "skipped": 0, "failed": 0,
                            "note": "文件不存在"}
            continue
        raw = json.loads(p.read_text("utf-8"))
        recs = []
        for it in raw:
            title = it.get("title") or ""
            url = it.get("url") or ""
            pub = it.get("publisher") or it.get("org") or ("巨潮资讯" if stype == "announcement" else "")
            if stype == "policy":
                kindname, pub = "政策", it.get("publisher") or "中国政府网"
            elif stype == "announcement":
                kindname = "公告"
            else:
                kindname, pub = "研报", it.get("org") or ""
            sid = ensure_source(con, kindname, title[:120] or kindname, pub, url)
            has_body = bool(it.get("excerpt") or it.get("content"))
            recs.append(make_record(
                source_type=stype, title=title, url=url, publisher=pub,
                published_at=it.get("publish_date") or it.get("published_at"),
                raw_obj=it, source_id=sid,
                stock_codes=[it["stock_code"]] if it.get("stock_code") else [],
                tags=[x for x in (it.get("column"), it.get("rating")) if x],
                content_type="json",
                parse_status="parsed" if has_body else "raw_only",
                parse_error=None if has_body else "只采到标题/来源/链接，正文未抓取（原文先留存，正文抓取待扩展）",
                batch_id=batch_id, evidence_level="A" if stype == "policy" else "B"))
        ins, sk, fa = write_items(con, recs, batch_id=batch_id)
        stats[stype] = {"file": str(p), "records": len(recs), "inserted": ins, "skipped": sk, "failed": fa}
    con.commit()
    return stats


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "db" / "stock.db"))
    ap.add_argument("--dir", required=True)
    ap.add_argument("--batch-id", default=None)
    a = ap.parse_args()
    con = sqlite3.connect(a.db, isolation_level=None)
    st = backfill_dir(con, a.dir, a.batch_id or Path(a.dir).name)
    print(json.dumps(st, ensure_ascii=False, indent=1))
