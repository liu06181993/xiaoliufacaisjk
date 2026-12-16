-- =====================================================================
-- schema 17 → 18 · DQ 台账 + 股息率独立计算（第四批 P2）
--   dq_findings：每条 WARN/BLOCK 的逐项台账（不是只看 WARN=0）
--   dividend_events / dividend_ttm：只记**已实施**的现金分红，自算 TTM 股息率；
--   覆盖不足就留 NULL，不估算、不把预案/单期分红率当 TTM。
-- =====================================================================
CREATE TABLE IF NOT EXISTS dq_findings (
    finding_id      TEXT PRIMARY KEY,          -- 稳定 id（area+描述指纹）
    area            TEXT NOT NULL,
    table_field     TEXT,
    affected_rows   INTEGER,
    first_seen      TEXT NOT NULL,
    last_seen       TEXT NOT NULL,
    description     TEXT NOT NULL,
    scope           TEXT,
    affects_conclusion INTEGER NOT NULL DEFAULT 0,
    severity        TEXT NOT NULL,             -- BLOCK / WARN / INFO
    root_cause      TEXT,
    plan            TEXT,
    owner_module    TEXT,
    acceptance      TEXT,
    due_date        TEXT,
    close_evidence  TEXT,
    status          TEXT NOT NULL DEFAULT '待确认'
                    CHECK (status IN ('待确认','处理中','已修复待验证','已关闭','接受风险'))
);
CREATE INDEX IF NOT EXISTS ix_dq_findings_status ON dq_findings(status, severity);

CREATE TABLE IF NOT EXISTS dividend_events (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    code           TEXT NOT NULL,
    announce_date  TEXT,
    implement_date TEXT NOT NULL,              -- 实施（除权除息）日：只有已实施才计
    per_share      REAL NOT NULL,              -- 每股现金分红（税前）
    tax_basis      TEXT NOT NULL DEFAULT 'pre_tax',
    share_basis    TEXT,                       -- 每股口径说明（如「每 10 股派 3 元 → 0.3 元/股」）
    note           TEXT,                       -- 特别分红/送转拆并股等公司行为说明
    source_id      INTEGER,
    source_url     TEXT,
    raw_ref        TEXT,
    created_at     TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (code, implement_date, per_share, tax_basis)
);
CREATE INDEX IF NOT EXISTS ix_dividend_events_code ON dividend_events(code, implement_date);

CREATE TABLE IF NOT EXISTS dividend_ttm (
    code          TEXT NOT NULL,
    as_of         TEXT NOT NULL,
    window_start  TEXT NOT NULL,
    sum_per_share REAL,
    price         REAL,
    yield_pct     REAL,
    per_share_basis TEXT,
    tax_basis     TEXT,
    complete      INTEGER NOT NULL DEFAULT 0,  -- 1=窗口内分红事件已闭环；0=不完整 → yield_pct 必须 NULL
    note          TEXT,
    computed_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    PRIMARY KEY (code, as_of)
);
