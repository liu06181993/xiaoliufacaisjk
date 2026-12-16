#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 库结构（schema v14）与写入helper。

表：rec_runs / rec_items / rec_evidence / rec_tracking / source_probes
纪律：
  - 一个库一个入口：全部落 db/stock.db，随 tools/export_mobile.py 一起导出。
  - 不可变：rec_runs / rec_items / rec_evidence / rec_tracking 只 INSERT；
    唯一允许的 UPDATE 是把旧版本条目的 is_current 翻成 0（内容一字不改）。
  - 可回溯：每次运行写一行 batches，所有条目与证据写 changelog。
"""
import datetime as dt
import json
import pathlib
import shutil
import sqlite3
from pathlib import Path

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DB = ROOT / "db" / "stock.db"
BACKUP_DIR = ROOT / "backup"
SCHEMA_VERSION = 15   # phase3b：rec_factors / rec_snapshots / industry_code / raw_items 等

DDL = [
    """CREATE TABLE IF NOT EXISTS rec_runs (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        run_date        TEXT NOT NULL,
        version         INTEGER NOT NULL DEFAULT 1,
        scoring_version TEXT NOT NULL,
        config_hash     TEXT,
        weights_json    TEXT NOT NULL,
        data_cutoff     TEXT,
        market_state    TEXT,
        risk_level      TEXT,
        market_env_json TEXT,
        data_quality_json TEXT,
        trends_json     TEXT,
        status          TEXT NOT NULL DEFAULT 'ok',
        summary         TEXT,
        batch_id        INTEGER REFERENCES batches(id),
        created_at      TEXT NOT NULL,
        -- phase3b：批次可复现所需的口径与数据截止
        job_id          INTEGER,
        model_version   TEXT,
        prompt_version  TEXT,
        pipeline_version TEXT,
        data_completeness REAL,
        started_at      TEXT,
        finished_at     TEXT,
        failure_reason  TEXT,
        quotes_date     TEXT,
        index_date      TEXT,
        bars_date       TEXT,
        bars_stale_count INTEGER,
        UNIQUE (run_date, version)
    )""",
    """CREATE TABLE IF NOT EXISTS rec_items (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id          INTEGER NOT NULL REFERENCES rec_runs(id) ON DELETE CASCADE,
        kind            TEXT NOT NULL,
        ref_type        TEXT,
        ref_id          TEXT,
        name            TEXT,
        score_total     REAL,
        score_json      TEXT,
        coverage        REAL,
        missing_dims    TEXT,
        confidence      REAL,
        review_status   TEXT NOT NULL DEFAULT 'pending',
        status          TEXT NOT NULL DEFAULT 'candidate',
        thesis          TEXT,
        catalyst        TEXT,
        linkage         TEXT,
        fundamentals    TEXT,
        risks           TEXT,
        invalidation    TEXT,
        watch_indicators TEXT,
        wait_condition  TEXT,
        risk_reason     TEXT,
        related_json    TEXT,
        version         INTEGER NOT NULL DEFAULT 1,
        supersedes_id   INTEGER REFERENCES rec_items(id),
        is_current      INTEGER NOT NULL DEFAULT 1,
        created_at      TEXT NOT NULL,
        -- phase3b：代理键 + 业务主键（industry_code 重建行业树后不变）
        rank_no         INTEGER,
        grade           TEXT,
        horizon_days    INTEGER,
        stock_code      TEXT,
        concept_id      INTEGER,
        industry_id     INTEGER,
        industry_code   TEXT,
        industry_level  INTEGER,
        score_version   TEXT,
        snapshot_id     INTEGER
    )""",
    """CREATE TABLE IF NOT EXISTS rec_evidence (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id         INTEGER NOT NULL REFERENCES rec_items(id) ON DELETE CASCADE,
        stance          TEXT NOT NULL DEFAULT 'support',
        claim           TEXT,
        source_id       INTEGER REFERENCES sources(id),
        url             TEXT,
        publisher       TEXT,
        publish_date    TEXT,
        locator         TEXT,
        excerpt         TEXT,
        evidence_level  TEXT NOT NULL DEFAULT 'fact',
        credibility     TEXT NOT NULL DEFAULT 'B',
        review_status   TEXT NOT NULL DEFAULT 'pending',
        created_at      TEXT NOT NULL
    )""",
    """CREATE TABLE IF NOT EXISTS rec_tracking (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id         INTEGER NOT NULL REFERENCES rec_items(id) ON DELETE CASCADE,
        as_of_date      TEXT NOT NULL,
        horizon_days    INTEGER NOT NULL,
        ret_abs         REAL,
        ret_rel         REAL,
        max_drawdown    REAL,
        logic_status    TEXT,
        fail_reason     TEXT,
        data_quality    TEXT,
        score_reasonable TEXT,
        source_id       INTEGER REFERENCES sources(id),
        created_at      TEXT NOT NULL,
        start_price     REAL,
        end_price       REAL,
        bench_code      TEXT,
        bench_ret       REAL,
        excess_ret      REAL,
        price_source    TEXT,
        adj_flag        TEXT,
        review_note     TEXT,
        UNIQUE (item_id, as_of_date, horizon_days)
    )""",
    """CREATE TABLE IF NOT EXISTS source_probes (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        url         TEXT,
        method      TEXT DEFAULT 'GET',
        status      TEXT NOT NULL,
        http_code   INTEGER,
        bytes       INTEGER,
        latency_ms  INTEGER,
        note        TEXT,
        checked_at  TEXT NOT NULL
    )""",
    "CREATE INDEX IF NOT EXISTS ix_rec_items_run ON rec_items(run_id, kind)",
    "CREATE INDEX IF NOT EXISTS ix_rec_items_ref ON rec_items(ref_type, ref_id)",
    "CREATE INDEX IF NOT EXISTS ix_rec_evidence_item ON rec_evidence(item_id, stance)",
    "CREATE INDEX IF NOT EXISTS ix_rec_tracking_item ON rec_tracking(item_id, as_of_date)",
    "CREATE INDEX IF NOT EXISTS ix_source_probes_name ON source_probes(name, checked_at)",
]


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def connect(db=None, readonly=False):
    path = pathlib.Path(db) if db else DB
    if readonly:
        con = sqlite3.connect("file:%s?mode=ro" % path, uri=True)
    else:
        con = sqlite3.connect(str(path))
    con.row_factory = sqlite3.Row
    return con


def tables_ready(con):
    have = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'rec_%'")}
    return {"rec_runs", "rec_items", "rec_evidence", "rec_tracking"} <= have


def backup_db(db=None, tag="pre_v14"):
    path = pathlib.Path(db) if db else DB
    BACKUP_DIR.mkdir(parents=True, exist_ok=True)
    dst = BACKUP_DIR / ("%s_%s.db" % (path.stem, tag))
    if dst.exists():
        return dst
    shutil.copy2(path, dst)
    return dst


def migrate(db=None, do_backup=True):
    """唯一迁移入口：一律交给 tools/db_migrate.py（DatabaseMigrationRunner）。

    这里保留函数是为了兼容旧调用点，但**不再自己写 DDL、不再自己改 schema_version**——
    以前 `opportunity/db.py` 加列 + `phase3b/sql` 升级两条路，新装会缺 9 张表。
    返回 (changed, backup_path)。
    """
    import sys as _sys
    _sys.path.insert(0, str(ROOT / "tools"))
    from db_migrate import main as runner_main  # 同一套 manifest / 同一套版本定义
    dbp = Path(db or DB)
    log = []
    rc = runner_main(["up", "--db", str(dbp), "--allow-main"])
    if rc != 0:
        raise RuntimeError("数据库迁移失败（exit %s），见 logs/migrate_*.log" % rc)
    return True, None


def new_batch(con, date, summary, counts=None, status="ok", error=None):
    cur = con.execute(
        "INSERT INTO batches(date,summary,raw_text,counts,status,error,created_at) "
        "VALUES(?,?,?,?,?,?,?)",
        (date, summary, None, json.dumps(counts or {}, ensure_ascii=False),
         status, error, now()))
    return cur.lastrowid


def log_change(con, entity_type, entity_id, action, field=None, old=None, new=None,
               reason=None, batch_id=None, source_id=None, actor="ai"):
    con.execute(
        "INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
        "reason,actor,batch_id,source_id) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (now(), entity_type, str(entity_id), action, field,
         None if old is None else str(old), None if new is None else str(new),
         reason, actor, batch_id, source_id))


def ensure_source(con, kind, title, publisher, url=None, publish_date=None,
                  locator=None, credibility="B", raw_excerpt=None, fingerprint=None):
    """按 fingerprint 复用已有来源；没有 fingerprint 时按 (title,url) 查重，绝不重复插。"""
    if fingerprint:
        row = con.execute("SELECT id FROM sources WHERE fingerprint=?", (fingerprint,)).fetchone()
        if row:
            return row[0]
    else:
        row = con.execute("SELECT id FROM sources WHERE title=? AND IFNULL(url,'')=IFNULL(?,'')",
                          (title, url)).fetchone()
        if row:
            return row[0]
    cur = con.execute(
        "INSERT INTO sources(kind,title,publisher,url,publish_date,raw_excerpt,locator,"
        "credibility,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (kind, title, publisher, url, publish_date, raw_excerpt, locator, credibility,
         fingerprint, now(), now()))
    return cur.lastrowid


def run_versions(con, run_date):
    return [dict(r) for r in con.execute(
        "SELECT id,version,status,created_at FROM rec_runs WHERE run_date=? ORDER BY version",
        (run_date,))]
