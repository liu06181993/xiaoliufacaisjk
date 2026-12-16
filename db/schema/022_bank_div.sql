-- =====================================================================
-- schema 21 → 22 · 银行股息分析（bank_monthly / bank_profile）
--   背景：机会页新增「银行股息分析」子页面（参考用户提供的小刘银行股息分析项目）。
--   数据原则与主库一致：明细入库、可追溯、缺数据留空，不用估算冒充事实。
--
--   bank_monthly：42 家 A 股上市银行的月度序列（腾讯财经月K：前复权 + 不复权），
--     价格为实数，不做任何加工；月度 PE / 股息率是「以当前 EPS-TTM 与每股分红锚定」
--     的估算值，导出时现算、并在页面与导出包里标注「估算」，不落库伪装成事实。
--   bank_profile：实控人 / 业务亮点 / 业务风险 / 一致预期增速 / 目标价，
--     来自用户提供项目的 F10 整理（截至 2026-09），保留来源与 as_of，便于审计与更新。
-- =====================================================================
CREATE TABLE IF NOT EXISTS bank_monthly (
    code       TEXT NOT NULL,
    month      TEXT NOT NULL,              -- YYYY-MM（月K最后一根为该月收盘）
    qfq_close  REAL,                       -- 前复权收盘（画股价曲线用）
    raw_close  REAL,                       -- 不复权收盘（估算历史 PE / 股息率用）
    source_id  INTEGER,
    fetched_at TEXT,
    PRIMARY KEY (code, month)
);
CREATE INDEX IF NOT EXISTS ix_bank_monthly_code ON bank_monthly(code);

CREATE TABLE IF NOT EXISTS bank_profile (
    code            TEXT PRIMARY KEY,
    board           TEXT,                  -- 国有大行 / 股份制银行 / 城商行 / 农商行
    controller      TEXT,                  -- 实控人
    highlights_json TEXT,                  -- 业务亮点（JSON 数组）
    risks_json      TEXT,                  -- 业务风险（JSON 数组）
    forecast_growth TEXT,                  -- 未来两年净利增速均值（券商一致预期口径，文本）
    target_price    TEXT,                  -- 机构目标价（文本，带单位）
    source          TEXT,
    source_url      TEXT,
    as_of           TEXT,                  -- 资料截至日期（YYYY-MM）
    is_active       INTEGER NOT NULL DEFAULT 1,
    created_at      TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);