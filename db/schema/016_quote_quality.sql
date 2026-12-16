-- =====================================================================
-- schema 15 → 16 · 行情字段级质量状态（第一批 P0-2）
--   把「一个 verified 布尔」拆成五态：single_source / verified / conflict / missing / stale
--   纪律：单源永不标 verified；同源镜像不算第二来源（判定在 ingest/market/quality.py）
-- =====================================================================
ALTER TABLE quotes_daily ADD COLUMN quality_status TEXT;
ALTER TABLE quotes_daily ADD COLUMN quality_fields_json TEXT;
ALTER TABLE quotes_daily ADD COLUMN verified_source_id INTEGER;
ALTER TABLE quotes_daily ADD COLUMN verified_at TEXT;
ALTER TABLE quotes_daily ADD COLUMN quality_note TEXT;

CREATE TABLE IF NOT EXISTS quote_quality (
    date              TEXT NOT NULL,
    code              TEXT NOT NULL,
    field             TEXT NOT NULL,
    status            TEXT NOT NULL CHECK (status IN ('single_source','verified','conflict','missing','stale')),
    source_id         INTEGER,
    source_name       TEXT,
    second_source_id  INTEGER,
    second_source_name TEXT,
    value             REAL,
    second_value      REAL,
    delta             REAL,
    tol               REAL,
    collected_at      TEXT,
    note              TEXT,
    updated_at        TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (date, code, field)
);
CREATE INDEX IF NOT EXISTS ix_quote_quality_status ON quote_quality(date, status);
CREATE INDEX IF NOT EXISTS ix_quote_quality_code ON quote_quality(code, date);

CREATE TABLE IF NOT EXISTS quote_quality_watch (
    run_date      TEXT PRIMARY KEY,
    codes         INTEGER,
    fields        INTEGER,
    n_single      INTEGER,
    n_verified    INTEGER,
    n_conflict    INTEGER,
    n_missing     INTEGER,
    n_stale       INTEGER,
    days_observed INTEGER,
    note          TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
