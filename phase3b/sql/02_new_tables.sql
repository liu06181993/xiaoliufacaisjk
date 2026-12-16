-- =====================================================================
-- 阶段三迁移 02 · 新增表（评分明细 / 快照 / 复盘 / 观察名单 / 编排状态）
-- 目标库：db/stock.db（schema v14 → v15）
-- 性质：纯新增，不改既有表结构、不动既有数据。
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. rec_factors ＝ 逻辑 recommendation_factors
--    目的：把 rec_items.score_json 的维度/子指标拆成行级明细，
--          使任一总分可拆解、可复算、可换权重重算。
--    现状缺口：子指标原始值只嵌在 score_json 的 basis 自由文本里。
--    score_source：'basis_text' = 由迁移从 basis 文本回填（精度受文本舍入限制）
--                  'runtime'    = 由流水线直接写入（精确值）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS rec_factors (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id       INTEGER NOT NULL REFERENCES rec_items(id) ON DELETE CASCADE,
    dim           TEXT    NOT NULL,           -- 维度键：industry_trend / policy_catalyst / company_linkage
                                              --        / price_volume / capital_attention / valuation_risk
    sub           TEXT    NULL,               -- 子指标键；维度汇总行 sub=NULL
    weight        REAL    NOT NULL,           -- 该层权重（维度权重或子项权重）
    raw_score     REAL    NULL,               -- 原始得分；缺失为 NULL，禁止写 0
    adj_score     REAL    NULL,               -- 调整后得分（缺失降权/过期降权后）
    is_missing    INTEGER NOT NULL DEFAULT 0, -- 1 = 该子项数据缺失
    basis         TEXT    NULL,               -- 评分依据文案
    source_refs   TEXT    NULL,               -- JSON 数组：指向 sources/excerpts/reports/events/raw_items
    data_as_of    TEXT    NULL,               -- 该维度所用数据的日期（解决 T-1/T-0 混用）
    score_version TEXT    NOT NULL,           -- 评分规则版本
    score_source  TEXT    NOT NULL DEFAULT 'runtime',
    created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (item_id, dim, sub)
);
CREATE INDEX IF NOT EXISTS idx_rec_factors_dim  ON rec_factors(dim, sub);
CREATE INDEX IF NOT EXISTS idx_rec_factors_item ON rec_factors(item_id);

-- ---------------------------------------------------------------------
-- 2. rec_snapshots ＝ 逻辑 recommendation_snapshots
--    目的：固化「当时的数据版本」，证明历史推荐未因后续数据更新而改变。
--    条目级不可变性由 rec_items（append-only + is_current + supersedes_id）承担，
--    本表只存批次级元数据，不复制条目行。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS rec_snapshots (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id         INTEGER NOT NULL REFERENCES rec_runs(id) ON DELETE CASCADE,
    snapshot_date  TEXT    NOT NULL,          -- 快照所属交易日
    data_version   TEXT    NULL,              -- 基础数据包 hash（与 sync/mobile/publish_*.json 对应）
    quotes_date    TEXT    NULL,
    index_date     TEXT    NULL,
    bars_date      TEXT    NULL,
    items_count    INTEGER NULL,
    evidence_count INTEGER NULL,
    counts_json    TEXT    NULL,              -- 按 kind/status 拆分的计数
    payload_hash   TEXT    NULL,              -- 本次对外发布的推荐分片 hash
    published_at   TEXT    NULL,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (run_id)
);
CREATE INDEX IF NOT EXISTS idx_rec_snapshots_date ON rec_snapshots(snapshot_date);

-- ---------------------------------------------------------------------
-- 3. rec_review · 批次级复盘汇总
--    目的：胜率/平均超额/按类型与市场环境分组/逻辑兑现率/评分有效性。
--    前置：rec_tracking 有数据后才产出。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS rec_review (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id         INTEGER NOT NULL REFERENCES rec_runs(id) ON DELETE CASCADE,
    horizon_days   INTEGER NOT NULL,
    n_items        INTEGER NULL,
    win_rate       REAL    NULL,
    avg_ret        REAL    NULL,
    avg_excess     REAL    NULL,
    avg_mdd        REAL    NULL,
    logic_hit_rate REAL    NULL,
    score_ic       REAL    NULL,              -- 评分与收益相关性（评分有效性）
    by_kind_json   TEXT    NULL,
    by_market_json TEXT    NULL,
    conclusion     TEXT    NULL,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (run_id, horizon_days)
);

-- ---------------------------------------------------------------------
-- 4. user_watchlist · 用户观察与收藏
--    App 侧现状：无收藏/自选功能，仅 stocks.status 标签（none/watch），
--    迁移时以 status='watch' 作为种子数据。
--    target_key：规范化唯一键（如 stock:300308.SZ / concept:12 / industry:3 / rec_item:79），
--    避免 SQLite 中 NULL 不参与唯一约束的问题。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS user_watchlist (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    target_type   TEXT    NOT NULL CHECK (target_type IN ('stock','concept','industry','rec_item')),
    target_key    TEXT    NOT NULL,
    stock_code    TEXT    NULL REFERENCES stocks(code),
    concept_id    INTEGER NULL REFERENCES concepts(id),
    industry_id   INTEGER NULL REFERENCES industries(id),
    rec_item_id   INTEGER NULL REFERENCES rec_items(id),
    list_name     TEXT    NOT NULL DEFAULT '默认',
    note          TEXT    NULL,
    source_run_id INTEGER NULL REFERENCES rec_runs(id),
    is_active     INTEGER NOT NULL DEFAULT 1,
    created_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    updated_at    TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (list_name, target_key)
);
CREATE INDEX IF NOT EXISTS idx_watchlist_active ON user_watchlist(is_active, list_name);
CREATE INDEX IF NOT EXISTS idx_watchlist_stock  ON user_watchlist(stock_code);

-- ---------------------------------------------------------------------
-- 5. job_runs / job_steps · 每日任务编排状态（22 步）
--    目的：断点恢复、失败重试、重复执行幂等、执行状态查询。
--    幂等键：(job_date, job_type, attempt) 与 (job_id, step_no, attempt)
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS job_runs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    job_date       TEXT    NOT NULL,
    job_type       TEXT    NOT NULL,          -- daily_recommend / daily_review / backfill
    attempt        INTEGER NOT NULL DEFAULT 1,
    status         TEXT    NOT NULL DEFAULT 'pending'
                   CHECK (status IN ('pending','running','succeeded','failed','partial')),
    last_step      INTEGER NULL,
    failure_reason TEXT    NULL,
    params_json    TEXT    NULL,
    started_at     TEXT    NULL,
    finished_at    TEXT    NULL,
    created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (job_date, job_type, attempt)
);
CREATE INDEX IF NOT EXISTS idx_job_runs_status ON job_runs(status, job_date);

CREATE TABLE IF NOT EXISTS job_steps (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id            INTEGER NOT NULL REFERENCES job_runs(id) ON DELETE CASCADE,
    step_no           INTEGER NOT NULL,
    step_key          TEXT    NOT NULL,
    status            TEXT    NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending','running','done','failed','skipped')),
    attempt           INTEGER NOT NULL DEFAULT 1,
    input_fingerprint TEXT    NULL,           -- 输入指纹，用于幂等判定
    output_ref        TEXT    NULL,           -- 产出引用（表名+主键 / 文件路径）
    error             TEXT    NULL,
    started_at        TEXT    NULL,
    finished_at       TEXT    NULL,
    UNIQUE (job_id, step_no, attempt)
);
CREATE INDEX IF NOT EXISTS idx_job_steps_job ON job_steps(job_id, status);

-- 触发器不在本文件创建：rec_items 的不可变触发器会拦截回填 UPDATE，
-- 因此触发器统一放在 05_triggers.sql，由迁移器在回填（04）完成后再创建。

