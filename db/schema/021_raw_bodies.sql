-- =====================================================================
-- schema 20 → 21 · 原文正文表（raw_item_bodies）
--   背景：第二批只把标题/链接落进 raw_items（parse_status=raw_only），正文未取；
--   本轮补抓 1,290 条正文（政策/公告/研报），正文属于「原始资料」的延伸，
--   但 raw_items 有「原文只增不改」触发器，故不覆盖原表，单开正文表：
--     - 与 raw_items 1:1（raw_id 主键 + 外键），一条原文最多一份正文；
--     - 保留抓取状态、HTTP 码、字符数、sha256、原始响应路径与正文路径，可逐条审计；
--     - 抓不到就写 status（access_restricted / no_text_layer / http_error），不冒充成功；
--     - body_text 只用于阅读与证据追溯，不改写原文标题/链接/哈希，不直接进评分。
-- =====================================================================
CREATE TABLE IF NOT EXISTS raw_item_bodies (
    raw_id       INTEGER PRIMARY KEY REFERENCES raw_items(id) ON DELETE CASCADE,
    status       TEXT NOT NULL
                 CHECK (status IN ('ok','empty','no_text_layer','access_restricted','http_error','blocked','failed')),
    http_code    INTEGER,
    chars        INTEGER,
    sha256       TEXT,
    body_text    TEXT,
    raw_path     TEXT,
    txt_path     TEXT,
    truncated    INTEGER NOT NULL DEFAULT 0,
    error        TEXT,
    fetched_at   TEXT,
    created_at   TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);
CREATE INDEX IF NOT EXISTS ix_raw_bodies_status ON raw_item_bodies(status);
