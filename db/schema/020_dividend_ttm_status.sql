-- =====================================================================
-- schema 19 → 20 · 股息率覆盖三态落表（data_status / n_events）
--   背景：018 建 dividend_ttm 时只留了 complete(0/1)，但导出与页面需要区分
--   三态：ok（算得出）/ no_dividend（确认窗口内无已实施现金分红）/ incomplete（送转拆并/缺价，NULL）。
--   同时记录 n_events（窗口内已实施现金分红笔数），便于页面写明「按 N 笔加总」。
--   只加列、不回填历史值：回填由 img 采集脚本 import 时写入，避免把默认值当日志。
-- =====================================================================
ALTER TABLE dividend_ttm ADD COLUMN data_status TEXT;
ALTER TABLE dividend_ttm ADD COLUMN n_events INTEGER;
CREATE INDEX IF NOT EXISTS ix_dividend_ttm_status ON dividend_ttm(data_status);
