#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""行情采集套件公共工具：DB 连接、source 注册、原始响应留存、数值清洗。

口径铁律（与任务书一致）：
- 金额统一「元」，成交量统一「手」；
- 缺失一律 NULL，禁止 0 顶替、禁止前值填充；
- 每行可追溯 source_id + fetched_at；
- 本模块只提供基础能力，不写业务表。
"""
import pathlib
import sqlite3
import time

ROOT = pathlib.Path(__file__).resolve().parents[2]          # stockdb/
DEFAULT_DB = ROOT / "db" / "stock.db"
RAW_ROOT = ROOT / "ingest" / "raw" / "market"


# ---------- 数值清洗 ----------

def fnum(x):
    """安全转 float；空串/None/'--'/'-' 一律返回 None，绝不返回 0。"""
    if x is None:
        return None
    if isinstance(x, (int, float)):
        return float(x)
    s = str(x).strip().replace(",", "")
    if s in ("", "--", "-", "None", "null"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def now_iso():
    return time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())


# ---------- DB ----------

def connect(db_path=None):
    con = sqlite3.connect(str(db_path or DEFAULT_DB), timeout=30)
    con.execute("PRAGMA foreign_keys = ON")
    con.execute("PRAGMA busy_timeout = 30000")
    return con


def ensure_source(con, kind, title, publisher, url=None, credibility="B", fingerprint=None):
    """注册（或复用）sources 行，返回 source_id。

    匹配顺序：fingerprint 精确 > (title,url) 组合；命中复用，未命中插入新行。
    """
    cur = con.execute
    if fingerprint:
        row = cur("SELECT id FROM sources WHERE fingerprint=?", (fingerprint,)).fetchone()
        if row:
            return row[0]
    if title and url:
        row = cur("SELECT id FROM sources WHERE title=? AND url=?", (title, url)).fetchone()
        if row:
            return row[0]
    cur(
        "INSERT INTO sources(kind,title,publisher,url,credibility,fingerprint,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?)",
        (kind, title, publisher, url, credibility, fingerprint, now_iso(), now_iso()),
    )
    return cur("SELECT last_insert_rowid()").fetchone()[0]


# ---------- 原始响应留存 ----------

def save_raw(adapter, trade_date, page_name, content, ext="txt"):
    """把原始响应落盘到 ingest/raw/market/<date>/<adapter>/<page>.<ext>。

    content: str 或 bytes。返回保存路径（相对 stockdb 根）。
    """
    d = RAW_ROOT / trade_date / adapter
    d.mkdir(parents=True, exist_ok=True)
    p = d / f"{page_name}.{ext}"
    if isinstance(content, bytes):
        p.write_bytes(content)
    else:
        p.write_text(content, encoding="utf-8")
    return str(p.relative_to(ROOT))


# ---------- crawler_runs 辅助 ----------

def begin_run(con, adapter, target, trade_date):
    cur = con.execute(
        "INSERT INTO crawler_runs(started_at, adapter, target, trade_date, status) "
        "VALUES(?,?,?,?, 'running')",
        (now_iso(), adapter, target, trade_date),
    )
    return cur.lastrowid


def finish_run(con, run_id, fetched=0, parsed=0, inserted=0, failed=0,
               status="ok", error=None):
    con.execute(
        "UPDATE crawler_runs SET ended_at=?, fetched=?, parsed=?, inserted=?, failed=?, "
        "status=?, error=? WHERE id=?",
        (now_iso(), fetched, parsed, inserted, failed, status, error, run_id),
    )
    con.commit()
