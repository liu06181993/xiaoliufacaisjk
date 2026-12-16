#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
股票模型数据库 · 数据层
======================
SQLite 为唯一事实来源；App 通过 sync/snapshot.json 快照同步。

常用命令：
  python3 tools/stockdb.py init
  python3 tools/stockdb.py ingest ingest/2026-12-08.json      # 每日资料入库
  python3 tools/stockdb.py export                              # 生成 App 快照
  python3 tools/stockdb.py sync                                # 导出 + 上传 + 打印同步链接
  python3 tools/stockdb.py stock 600519                        # 查个股全部信息
  python3 tools/stockdb.py concept 固态电池                    # 查概念及相关股票
  python3 tools/stockdb.py search 关键词                        # 全库检索
  python3 tools/stockdb.py merge changes.json                  # 合并 App 端回传的编辑
  python3 tools/stockdb.py stats
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "db", "stock.db")
SNAPSHOT_PATH = os.path.join(ROOT, "sync", "snapshot.json")
SYNC_LINK_PATH = os.path.join(ROOT, "sync", "latest_link.txt")
SCHEMA_VERSION = 3

MARKETS = {"SH", "SZ", "BJ", "HK", "US"}


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    return dt.date.today().strftime("%Y-%m-%d")


def pinyin_initials(name):
    try:
        from pypinyin import lazy_pinyin
        return "".join(p[0] for p in lazy_pinyin(name) if p).lower()
    except Exception:
        return ""


def norm_code(code, market=None):
    """统一成 600519.SH / 00700.HK / AAPL.US 形式。"""
    if not code:
        return code
    c = str(code).strip().upper().replace(" ", "")
    if "." in c:
        return c
    if market:
        return f"{c}.{str(market).strip().upper()}"
    if re.fullmatch(r"\d{6}", c):
        if c.startswith(("60", "68", "51", "58", "90")):
            return f"{c}.SH"
        if c.startswith(("00", "30", "15", "16", "18", "20")):
            return f"{c}.SZ"
        if c.startswith(("43", "83", "87", "92")):
            return f"{c}.BJ"
    return c


SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (k TEXT PRIMARY KEY, v TEXT);

CREATE TABLE IF NOT EXISTS stocks (
  code TEXT PRIMARY KEY,
  name TEXT NOT NULL,
  market TEXT,
  industry TEXT,
  status TEXT DEFAULT 'watch',
  alias TEXT,
  pinyin TEXT,
  price REAL, price_date TEXT,
  mcap REAL, pe REAL, pb REAL,
  my_view TEXT,
  tags TEXT,
  created_at TEXT, updated_at TEXT
);

CREATE TABLE IF NOT EXISTS concepts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT UNIQUE NOT NULL,
  alias TEXT,
  category TEXT,
  desc TEXT,
  heat INTEGER DEFAULT 0,
  created_at TEXT, updated_at TEXT
);

CREATE TABLE IF NOT EXISTS stock_concepts (
  code TEXT NOT NULL,
  cid INTEGER NOT NULL,
  strength TEXT DEFAULT '相关',
  note TEXT,
  PRIMARY KEY (code, cid)
);

CREATE TABLE IF NOT EXISTS notes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT,
  type TEXT,
  title TEXT NOT NULL,
  content TEXT,
  summary TEXT,
  source TEXT,
  url TEXT,
  importance INTEGER DEFAULT 3,
  tags TEXT,
  batch_id INTEGER,
  fingerprint TEXT UNIQUE,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS note_stocks (
  nid INTEGER NOT NULL, code TEXT NOT NULL, PRIMARY KEY (nid, code)
);
CREATE TABLE IF NOT EXISTS note_concepts (
  nid INTEGER NOT NULL, cid INTEGER NOT NULL, PRIMARY KEY (nid, cid)
);

CREATE TABLE IF NOT EXISTS metrics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  code TEXT NOT NULL,
  name TEXT NOT NULL,
  value REAL,
  value_text TEXT,
  unit TEXT,
  period TEXT,
  date TEXT,
  source TEXT,
  note_id INTEGER,
  fingerprint TEXT UNIQUE,
  created_at TEXT
);

CREATE TABLE IF NOT EXISTS batches (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  date TEXT, summary TEXT, raw TEXT, count INTEGER, created_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_notes_date ON notes(date);
CREATE INDEX IF NOT EXISTS idx_metrics_code ON metrics(code);
CREATE INDEX IF NOT EXISTS idx_sc_cid ON stock_concepts(cid);
"""


def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=OFF")
    return con


def cmd_init(args):
    con = connect()
    con.executescript(SCHEMA)
    con.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
    con.commit()
    print(f"数据库就绪：{DB_PATH}")


# ---------------------------------------------------------------- 内部工具
def _upsert_stock(con, s):
    code = norm_code(s.get("code"), s.get("market"))
    name = (s.get("name") or "").strip()
    if not code or not name:
        raise ValueError(f"股票缺少 code/name: {s}")
    row = con.execute("SELECT * FROM stocks WHERE code=?", (code,)).fetchone()
    fields = {
        "name": name,
        "market": s.get("market") or (code.split(".")[-1] if "." in code else None),
        "industry": s.get("industry"),
        "status": s.get("status"),
        "alias": s.get("alias"),
        "price": s.get("price"),
        "price_date": s.get("price_date"),
        "mcap": s.get("mcap"),
        "pe": s.get("pe"),
        "pb": s.get("pb"),
        "my_view": s.get("my_view"),
        "tags": s.get("tags"),
    }
    if row is None:
        fields.update({
            "code": code, "pinyin": pinyin_initials(name),
            "created_at": now(), "updated_at": now(),
        })
        cols = ",".join(fields)
        con.execute(f"INSERT INTO stocks ({cols}) VALUES ({','.join('?' * len(fields))})",
                    list(fields.values()))
        return code, "new"
    upd = {k: v for k, v in fields.items() if v not in (None, "")}
    if upd:
        upd["updated_at"] = now()
        if upd.get("name"):
            upd["pinyin"] = pinyin_initials(upd["name"])
        con.execute(f"UPDATE stocks SET {','.join(k + '=?' for k in upd)} WHERE code=?",
                    list(upd.values()) + [code])
    return code, "updated"


def _upsert_concept(con, c):
    name = (c.get("name") or "").strip()
    if not name:
        raise ValueError(f"概念缺少 name: {c}")
    row = con.execute("SELECT * FROM concepts WHERE name=?", (name,)).fetchone()
    if row is None:
        con.execute(
            "INSERT INTO concepts (name, alias, category, desc, heat, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (name, c.get("alias"), c.get("category"), c.get("desc"),
             c.get("heat") or 0, now(), now()))
        return con.execute("SELECT last_insert_rowid()").fetchone()[0], "new"
    upd = {k: c.get(k) for k in ("alias", "category", "desc", "heat") if c.get(k) not in (None, "")}
    if upd:
        upd["updated_at"] = now()
        con.execute(f"UPDATE concepts SET {','.join(k + '=?' for k in upd)} WHERE id=?",
                    list(upd.values()) + [row["id"]])
    return row["id"], "updated"


def _concept_id(con, name):
    name = (name or "").strip()
    row = con.execute("SELECT id FROM concepts WHERE name=?", (name,)).fetchone()
    if row:
        return row[0]
    cid, _ = _upsert_concept(con, {"name": name})
    return cid


def _stock_code(con, ident):
    """按代码或名称定位股票代码。"""
    if not ident:
        return None
    ident = str(ident).strip()
    row = con.execute("SELECT code FROM stocks WHERE code=?", (norm_code(ident),)).fetchone()
    if row:
        return row[0]
    row = con.execute("SELECT code FROM stocks WHERE name=? OR alias LIKE ?",
                      (ident, f"%{ident}%")).fetchone()
    return row[0] if row else None


def _link(con, code, cid, strength=None, note=None):
    row = con.execute("SELECT * FROM stock_concepts WHERE code=? AND cid=?", (code, cid)).fetchone()
    if row is None:
        con.execute("INSERT INTO stock_concepts (code,cid,strength,note) VALUES (?,?,?,?)",
                    (code, cid, strength or "相关", note))
        return "new"
    upd = {}
    if strength:
        upd["strength"] = strength
    if note:
        upd["note"] = note
    if upd:
        con.execute(f"UPDATE stock_concepts SET {','.join(k + '=?' for k in upd)} WHERE code=? AND cid=?",
                    list(upd.values()) + [code, cid])
    return "updated"


def _ensure_stock(con, ident):
    """定位股票；不存在时建一个占位股票，保证资料关联不丢。"""
    if not ident:
        return None
    code = _stock_code(con, ident)
    if code:
        return code
    ident = str(ident).strip()
    code = norm_code(ident)
    name = code if re.fullmatch(r"[\dA-Z]+\.[A-Z]{2}", code) else ident
    _upsert_stock(con, {"code": code, "name": name})
    return code


def _note_fp(n):
    base = f"{(n.get('title') or '').strip()}|{(n.get('date') or '').strip()}|{(n.get('source') or '').strip()}"
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:20]


def _insert_note(con, n, batch_id):
    title = (n.get("title") or "").strip()
    if not title:
        raise ValueError(f"资料缺少 title: {n}")
    fp = n.get("fingerprint") or _note_fp(n)
    dup = con.execute("SELECT id FROM notes WHERE fingerprint=?", (fp,)).fetchone()
    if dup:
        nid = dup[0]
        upd = {k: n.get(k) for k in
               ("content", "summary", "url", "importance", "tags", "type", "source", "date")
               if n.get(k) not in (None, "")}
        if upd:
            con.execute(f"UPDATE notes SET {','.join(k + '=?' for k in upd)} WHERE id=?",
                        list(upd.values()) + [nid])
        status = "dup"
    else:
        con.execute(
            "INSERT INTO notes (date,type,title,content,summary,source,url,importance,tags,"
            "batch_id,fingerprint,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (n.get("date") or today(), n.get("type") or "其他", title, n.get("content"),
             n.get("summary"), n.get("source"), n.get("url"),
             int(n.get("importance") or 3), n.get("tags"), batch_id, fp, now()))
        nid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
        status = "new"

    for ident in n.get("stocks") or []:
        code = _ensure_stock(con, ident)
        if code:
            con.execute("INSERT OR IGNORE INTO note_stocks (nid,code) VALUES (?,?)", (nid, code))
    for cname in n.get("concepts") or []:
        cid = _concept_id(con, cname)
        con.execute("INSERT OR IGNORE INTO note_concepts (nid,cid) VALUES (?,?)", (nid, cid))
    return nid, status


def _metric_fp(m):
    base = f"{m.get('code')}|{m.get('name')}|{m.get('period')}|{m.get('date')}"
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:20]


def _insert_metric(con, m):
    code = _ensure_stock(con, m.get("code"))
    if not code or not m.get("name"):
        raise ValueError(f"指标缺少 code/name: {m}")
    fp = m.get("fingerprint") or _metric_fp({**m, "code": code})
    row = con.execute("SELECT id FROM metrics WHERE fingerprint=?", (fp,)).fetchone()
    vals = (m.get("value"), m.get("value_text"), m.get("unit"), m.get("period"),
            m.get("date"), m.get("source"))
    if row:
        con.execute("UPDATE metrics SET value=?,value_text=?,unit=?,period=?,date=?,source=? WHERE id=?",
                    vals + (row[0],))
        return row[0], "dup"
    con.execute(
        "INSERT INTO metrics (code,name,value,value_text,unit,period,date,source,fingerprint,created_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?)",
        (code, m.get("name")) + vals + (fp, now()))
    return con.execute("SELECT last_insert_rowid()").fetchone()[0], "new"


# ---------------------------------------------------------------- ingest
def cmd_ingest(args):
    with open(args.file, encoding="utf-8") as f:
        data = json.load(f)
    con = connect()
    con.executescript(SCHEMA)
    rep = {"stocks": {}, "concepts": {}, "links": 0, "notes": {}, "metrics": {}}
    b = data.get("batch") or {}
    cur = con.execute("INSERT INTO batches (date,summary,raw,count,created_at) VALUES (?,?,?,?,?)",
                      (b.get("date") or today(), b.get("summary"), b.get("raw"), 0, now()))
    batch_id = cur.lastrowid

    for s in data.get("stocks") or []:
        _, st = _upsert_stock(con, s)
        rep["stocks"][st] = rep["stocks"].get(st, 0) + 1

    for c in data.get("concepts") or []:
        _, st = _upsert_concept(con, c)
        rep["concepts"][st] = rep["concepts"].get(st, 0) + 1

    for l in data.get("links") or []:
        code = _stock_code(con, l.get("code")) or norm_code(l.get("code"))
        cid = _concept_id(con, l.get("concept"))
        _link(con, code, cid, l.get("strength"), l.get("note"))
        rep["links"] += 1

    for n in data.get("notes") or []:
        _, st = _insert_note(con, n, batch_id)
        rep["notes"][st] = rep["notes"].get(st, 0) + 1

    for m in data.get("metrics") or []:
        _, st = _insert_metric(con, m)
        rep["metrics"][st] = rep["metrics"].get(st, 0) + 1

    total = sum(rep["notes"].values()) + sum(rep["metrics"].values())
    con.execute("UPDATE batches SET count=? WHERE id=?", (total, batch_id))
    con.commit()
    con.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('last_ingest',?)", (now(),))
    con.commit()
    print(json.dumps({"ok": True, "batch_id": batch_id, "report": rep}, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------- merge（App 端编辑回传）
def cmd_merge(args):
    with open(args.file, encoding="utf-8") as f:
        data = json.load(f)
    con = connect()
    con.executescript(SCHEMA)
    rep = {"stocks": 0, "concepts": 0, "links": 0, "notes": 0, "metrics": 0, "deleted": 0}
    for op in data.get("ops") or []:
        t = op.get("table")
        d = op.get("data") or {}
        if op.get("op") == "delete":
            if t == "notes":
                con.execute("DELETE FROM notes WHERE id=?", (d.get("id"),))
                con.execute("DELETE FROM note_stocks WHERE nid=?", (d.get("id"),))
                con.execute("DELETE FROM note_concepts WHERE nid=?", (d.get("id"),))
            elif t == "metrics":
                con.execute("DELETE FROM metrics WHERE id=?", (d.get("id"),))
            elif t == "links":
                cid = con.execute("SELECT id FROM concepts WHERE name=?", (d.get("concept"),)).fetchone()
                if cid:
                    con.execute("DELETE FROM stock_concepts WHERE code=? AND cid=?",
                                (norm_code(d.get("code")), cid[0]))
            rep["deleted"] += 1
            continue
        if t == "stocks":
            _upsert_stock(con, d); rep["stocks"] += 1
        elif t == "concepts":
            _upsert_concept(con, d); rep["concepts"] += 1
        elif t == "links":
            code = _stock_code(con, d.get("code")) or norm_code(d.get("code"))
            _link(con, code, _concept_id(con, d.get("concept")), d.get("strength"), d.get("note"))
            rep["links"] += 1
        elif t == "notes":
            _insert_note(con, d, None); rep["notes"] += 1
        elif t == "metrics":
            _insert_metric(con, d); rep["metrics"] += 1
    con.commit()
    print(json.dumps({"ok": True, "report": rep}, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------- export
def build_snapshot(con):
    def rows(sql, *p):
        return [dict(r) for r in con.execute(sql, p).fetchall()]

    snap = {
        "meta": {
            "schema": SCHEMA_VERSION,
            "generated_at": now(),
            "date": today(),
            "source": "stockdb",
        },
        "stocks": rows("SELECT * FROM stocks ORDER BY code"),
        "concepts": rows("SELECT * FROM concepts ORDER BY name"),
        "links": rows("SELECT sc.code, sc.cid, sc.strength, sc.note FROM stock_concepts sc"),
        "notes": rows("SELECT * FROM notes ORDER BY date DESC, id DESC"),
        "note_stocks": rows("SELECT nid, code FROM note_stocks"),
        "note_concepts": rows("SELECT nid, cid FROM note_concepts"),
        "metrics": rows("SELECT * FROM metrics ORDER BY code, date DESC, id DESC"),
        "batches": rows("SELECT id,date,summary,count,created_at FROM batches ORDER BY id DESC LIMIT 60"),
    }
    m = snap["meta"]
    m["counts"] = {
        "stocks": len(snap["stocks"]), "concepts": len(snap["concepts"]),
        "links": len(snap["links"]), "notes": len(snap["notes"]),
        "metrics": len(snap["metrics"]),
    }
    payload = json.dumps(snap, ensure_ascii=False, separators=(",", ":"))
    m["hash"] = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]
    return snap


def cmd_export(args):
    con = connect()
    snap = build_snapshot(con)
    os.makedirs(os.path.dirname(SNAPSHOT_PATH), exist_ok=True)
    with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, separators=(",", ":"))
    size = os.path.getsize(SNAPSHOT_PATH)
    print(json.dumps({"ok": True, "path": SNAPSHOT_PATH, "size_kb": round(size / 1024, 1),
                      "meta": snap["meta"]}, ensure_ascii=False, indent=2))


# ---------------------------------------------------------------- 查询
def cmd_stock(args):
    con = connect()
    ident = args.ident
    code = _stock_code(con, ident)
    if not code:
        print(f"未找到股票：{ident}")
        return
    s = dict(con.execute("SELECT * FROM stocks WHERE code=?", (code,)).fetchone())
    concepts = [dict(r) for r in con.execute(
        "SELECT c.name, c.category, sc.strength, sc.note FROM stock_concepts sc"
        " JOIN concepts c ON c.id=sc.cid WHERE sc.code=? ORDER BY sc.strength", (code,))]
    notes = [dict(r) for r in con.execute(
        "SELECT n.* FROM notes n JOIN note_stocks ns ON ns.nid=n.id WHERE ns.code=?"
        " ORDER BY n.date DESC, n.id DESC", (code,))]
    metrics = [dict(r) for r in con.execute(
        "SELECT * FROM metrics WHERE code=? ORDER BY date DESC, name", (code,))]
    print(json.dumps({"stock": s, "concepts": concepts, "notes": notes, "metrics": metrics},
                     ensure_ascii=False, indent=2))


def cmd_concept(args):
    con = connect()
    kw = args.keyword
    row = con.execute("SELECT * FROM concepts WHERE name LIKE ? OR alias LIKE ?",
                      (f"%{kw}%", f"%{kw}%")).fetchone()
    if not row:
        print(f"未找到概念：{kw}")
        return
    cid = row["id"]
    stocks = [dict(r) for r in con.execute(
        "SELECT s.*, sc.strength, sc.note FROM stock_concepts sc JOIN stocks s ON s.code=sc.code"
        " WHERE sc.cid=? ORDER BY sc.strength, s.code", (cid,))]
    notes = [dict(r) for r in con.execute(
        "SELECT n.* FROM notes n JOIN note_concepts nc ON nc.nid=n.id WHERE nc.cid=?"
        " ORDER BY n.date DESC, n.id DESC", (cid,))]
    print(json.dumps({"concept": dict(row), "stocks": stocks, "notes": notes},
                     ensure_ascii=False, indent=2))


def cmd_search(args):
    con = connect()
    kw = f"%{args.keyword}%"
    out = {
        "stocks": [dict(r) for r in con.execute(
            "SELECT * FROM stocks WHERE code LIKE ? OR name LIKE ? OR alias LIKE ? OR pinyin LIKE ?"
            " OR industry LIKE ? OR tags LIKE ? OR my_view LIKE ?", (kw,) * 7)],
        "concepts": [dict(r) for r in con.execute(
            "SELECT * FROM concepts WHERE name LIKE ? OR alias LIKE ? OR desc LIKE ? OR category LIKE ?",
            (kw,) * 4)],
        "notes": [dict(r) for r in con.execute(
            "SELECT * FROM notes WHERE title LIKE ? OR content LIKE ? OR summary LIKE ? OR tags LIKE ?"
            " OR source LIKE ? ORDER BY date DESC LIMIT 40", (kw,) * 5)],
        "metrics": [dict(r) for r in con.execute(
            "SELECT * FROM metrics WHERE name LIKE ? OR value_text LIKE ? LIMIT 40", (kw, kw))],
    }
    print(json.dumps(out, ensure_ascii=False, indent=2))


def cmd_setlink(args):
    os.makedirs(os.path.dirname(SYNC_LINK_PATH), exist_ok=True)
    with open(SYNC_LINK_PATH, "w", encoding="utf-8") as f:
        f.write(f"{now()}\t{args.url}\t{args.note or ''}\n")
    print(f"已记录同步链接：{args.url}")


def cmd_stats(args):
    con = connect()
    def c(sql):
        return con.execute(sql).fetchone()[0]
    print(json.dumps({
        "stocks": c("SELECT COUNT(*) FROM stocks"),
        "concepts": c("SELECT COUNT(*) FROM concepts"),
        "links": c("SELECT COUNT(*) FROM stock_concepts"),
        "notes": c("SELECT COUNT(*) FROM notes"),
        "metrics": c("SELECT COUNT(*) FROM metrics"),
        "batches": c("SELECT COUNT(*) FROM batches"),
        "last_ingest": (con.execute("SELECT v FROM meta WHERE k='last_ingest'").fetchone() or ["-"])[0],
        "db_path": DB_PATH,
    }, ensure_ascii=False, indent=2))


def main():
    p = argparse.ArgumentParser(description="股票模型数据库")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").set_defaults(fn=cmd_init)
    a = sub.add_parser("ingest"); a.add_argument("file"); a.set_defaults(fn=cmd_ingest)
    a = sub.add_parser("merge"); a.add_argument("file"); a.set_defaults(fn=cmd_merge)
    sub.add_parser("export").set_defaults(fn=cmd_export)
    a = sub.add_parser("stock"); a.add_argument("ident"); a.set_defaults(fn=cmd_stock)
    a = sub.add_parser("concept"); a.add_argument("keyword"); a.set_defaults(fn=cmd_concept)
    a = sub.add_parser("search"); a.add_argument("keyword"); a.set_defaults(fn=cmd_search)
    a = sub.add_parser("setlink"); a.add_argument("url"); a.add_argument("--note"); a.set_defaults(fn=cmd_setlink)
    sub.add_parser("stats").set_defaults(fn=cmd_stats)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
