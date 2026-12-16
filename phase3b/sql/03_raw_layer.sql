-- =====================================================================
-- 阶段三迁移 03 · 原始数据层（D2 / D3 落地）
--   D2：历史行情与指数历史必须落库为可复算事实
--       · 指数历史 → 新建 index_history（宽基，体积可忽略）
--       · 个股历史行情 → 就地升级 bar_cache（物理表名不变，逻辑名记为 bars_daily）
--         理由：bar_cache 已占 183.8 MB（整库 337.9 MB 的 57%），新建平行表会让库再增约 180 MB；
--         就地升级既满足「带来源、带复权口径、可复算」，又不产生第二份真相。
--         core_rule.py / bars_cache.py 继续按原表名与原列读取，零改造。
--   D3：外部原始资料（政策/公告/快讯/开源/产业资料）统一落库
--       → 新建 raw_items + raw_item_entities
-- 性质：新增表 + 对 bar_cache 只加可空列；不改既有列、不删数据。
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. index_history · 宽基指数日线历史（支撑基准收益与超额收益）
--    现状缺口：指数历史只在跑批时抓取、不落库、不可复算；
--              index_daily 仅 7 行且缺 399006.SZ，6/7 条 verified=0。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS index_history (
    code       TEXT    NOT NULL,              -- 带后缀，如 000300.SH
    date       TEXT    NOT NULL,              -- YYYY-MM-DD
    open       REAL    NULL,
    high       REAL    NULL,
    low        REAL    NULL,
    close      REAL    NULL,
    volume     REAL    NULL,
    amount     REAL    NULL,
    pct_chg    REAL    NULL,
    adj        TEXT    NOT NULL DEFAULT 'none',  -- 指数不做复权，固定 none
    source_id  INTEGER NULL REFERENCES sources(id),
    fetched_at TEXT    NULL,
    verified   INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (code, date)
);
CREATE INDEX IF NOT EXISTS idx_index_history_date ON index_history(date);

-- ---------------------------------------------------------------------
-- 2. raw_items · 外部原始资料统一落库
--    现状缺口：政策/公告/快讯/开源只在跑批时抓取、不入库（collect.py / research.py 无 INSERT），
--              导致证据只能靠 run 当时的内存/JSON，不可追溯、不可复算。
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS raw_items (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    kind           TEXT    NOT NULL CHECK (kind IN ('policy','announcement','news','oss','research_note')),
    title          TEXT    NULL,
    content        TEXT    NULL,
    url            TEXT    NULL,
    publisher      TEXT    NULL,
    publish_date   TEXT    NULL,
    collected_at   TEXT    NOT NULL,          -- 采集时间（原始资料四件套之一）
    source_id      INTEGER NULL REFERENCES sources(id),
    fingerprint    TEXT    NULL,              -- 去重指纹
    evidence_level TEXT    NOT NULL DEFAULT 'fact',
    confidence     REAL    NULL,
    review_status  TEXT    NOT NULL DEFAULT 'pending',
    batch_id       INTEGER NULL REFERENCES batches(id),
    raw_json       TEXT    NULL,              -- 原始响应留档（不得被 AI 改写）
    created_at     TEXT    NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_raw_items_fp   ON raw_items(fingerprint);
CREATE INDEX IF NOT EXISTS        idx_raw_items_kind ON raw_items(kind, publish_date);
CREATE INDEX IF NOT EXISTS        idx_raw_items_src  ON raw_items(source_id);

-- 2.1 raw_item_entities · 外部资料 ↔ 股票/概念/行业
--     字段设计复用 report_concepts 的成熟口径
CREATE TABLE IF NOT EXISTS raw_item_entities (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    raw_item_id  INTEGER NOT NULL REFERENCES raw_items(id) ON DELETE CASCADE,
    entity_type  TEXT    NOT NULL CHECK (entity_type IN ('stock','concept','industry')),
    entity_id    TEXT    NOT NULL,            -- stock 用 code，concept/industry 用 id
    match_kind   TEXT    NULL,                -- keyword / stock_link / board / manual
    matched_term TEXT    NULL,
    locator      TEXT    NULL,
    confidence   REAL    NULL,
    review_status TEXT   NOT NULL DEFAULT 'pending',
    created_at   TEXT    NOT NULL DEFAULT (datetime('now','localtime')),
    UNIQUE (raw_item_id, entity_type, entity_id, match_kind)
);
CREATE INDEX IF NOT EXISTS idx_raw_entities_ent ON raw_item_entities(entity_type, entity_id);

-- ---------------------------------------------------------------------
-- 3. bar_cache 就地升级为历史行情事实表（逻辑名 bars_daily）
--    现状：5968 行（5583 股 + 385 板块），src=qfq，仅 OHLC（无成交量），
--          代码无后缀（与 stocks.code 无法直接 JOIN），不含宽基指数，
--          fetched_at 全为 2026-12-11 09:27–09:33，末根 K 线停在 2026-12-10。
--    升级内容：补来源、复权口径、验证标记、带后缀代码、末根日期（用于缓存新鲜度判定）
--    不做的事：不在本次迁移回填成交量（无历史来源，留待下次重抓时补），
--              不改 bars JSON 结构，不改既有列。
-- ---------------------------------------------------------------------
ALTER TABLE bar_cache ADD COLUMN source_id   INTEGER NULL REFERENCES sources(id);
ALTER TABLE bar_cache ADD COLUMN adj         TEXT    NULL;   -- 复权口径：qfq / none（既有 src 列保留）
ALTER TABLE bar_cache ADD COLUMN verified    INTEGER NOT NULL DEFAULT 0;
ALTER TABLE bar_cache ADD COLUMN code_full   TEXT    NULL;   -- 带后缀代码，如 300308.SZ
ALTER TABLE bar_cache ADD COLUMN bars_as_of  TEXT    NULL;   -- bars 末根日期 YYYY-MM-DD，用于新鲜度判定
ALTER TABLE bar_cache ADD COLUMN note        TEXT    NULL;

CREATE INDEX IF NOT EXISTS idx_bar_cache_code_full ON bar_cache(code_full);
CREATE INDEX IF NOT EXISTS idx_bar_cache_as_of     ON bar_cache(bars_as_of);
