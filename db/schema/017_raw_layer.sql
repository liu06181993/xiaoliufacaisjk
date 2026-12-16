-- =====================================================================
-- schema 16 → 17 · 原始资料层字段补齐（第二批 P1-3）
--   目标：raw_items 成为唯一原始入口——采集成功即写原文，解析失败也留原文+原因，
--   原文可反查到来源/批次/哈希，且不被清洗结果覆盖（raw_content 只能 INSERT）。
-- =====================================================================
ALTER TABLE raw_items ADD COLUMN source_name TEXT;
ALTER TABLE raw_items ADD COLUMN source_type TEXT;          -- policy / announcement / report / news
ALTER TABLE raw_items ADD COLUMN source_url TEXT;
ALTER TABLE raw_items ADD COLUMN published_at TEXT;
ALTER TABLE raw_items ADD COLUMN content_hash TEXT;
ALTER TABLE raw_items ADD COLUMN raw_content TEXT;
ALTER TABLE raw_items ADD COLUMN content_type TEXT;         -- json / html / text / pdf-meta
ALTER TABLE raw_items ADD COLUMN parse_status TEXT;         -- raw_only / parsed / failed
ALTER TABLE raw_items ADD COLUMN parse_error TEXT;
ALTER TABLE raw_items ADD COLUMN dedup_key TEXT;
ALTER TABLE raw_items ADD COLUMN related_stock_codes TEXT;
ALTER TABLE raw_items ADD COLUMN related_industry TEXT;
ALTER TABLE raw_items ADD COLUMN topic_tags TEXT;

CREATE UNIQUE INDEX IF NOT EXISTS ux_raw_items_dedup ON raw_items(dedup_key) WHERE dedup_key IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_raw_items_type ON raw_items(source_type, published_at);
CREATE INDEX IF NOT EXISTS ix_raw_items_hash ON raw_items(content_hash);

CREATE TRIGGER IF NOT EXISTS trg_raw_items_no_overwrite
BEFORE UPDATE OF raw_content, content_hash ON raw_items
WHEN OLD.raw_content IS NOT NULL AND NEW.raw_content IS NOT OLD.raw_content
BEGIN
    SELECT RAISE(ABORT, 'raw_items.raw_content 不可覆盖（原文只增不改）');
END;
