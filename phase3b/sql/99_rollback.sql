-- =====================================================================
-- 阶段三回滚 99 · 撤销 01–05 的全部改动
-- 性质：删除本次新增的触发器、索引、表与列；不触碰任何既有表数据。
-- 依赖：SQLite ≥ 3.35（当前 3.49.1，支持 ALTER TABLE ... DROP COLUMN）
-- 注意：DROP COLUMN 不能作用于被索引/触发器/视图引用的列，
--       因此顺序必须是「触发器 → 索引 → 表 → 列」。
-- 用法：python3 phase3/migrate.py --db <库副本或主库> --mode rollback
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. 触发器
-- ---------------------------------------------------------------------
DROP TRIGGER IF EXISTS trg_rec_items_immutable;
DROP TRIGGER IF EXISTS trg_rec_items_kind_check;
DROP TRIGGER IF EXISTS trg_rec_factors_missing;

-- ---------------------------------------------------------------------
-- 2. 本次新增的索引（必须先于列删除）
-- ---------------------------------------------------------------------
DROP INDEX IF EXISTS idx_rec_runs_job;
DROP INDEX IF EXISTS idx_rec_runs_status;
DROP INDEX IF EXISTS idx_rec_items_run_kind_rank;
DROP INDEX IF EXISTS idx_rec_items_stock;
DROP INDEX IF EXISTS idx_rec_items_concept;
DROP INDEX IF EXISTS idx_rec_items_industry;
DROP INDEX IF EXISTS idx_rec_items_current;
DROP INDEX IF EXISTS idx_rec_ev_excerpt;
DROP INDEX IF EXISTS idx_rec_ev_report;
DROP INDEX IF EXISTS idx_rec_ev_event;
DROP INDEX IF EXISTS idx_rec_ev_note;
DROP INDEX IF EXISTS idx_rec_ev_raw;
DROP INDEX IF EXISTS idx_rec_ev_stance;
DROP INDEX IF EXISTS idx_rec_tracking_item;
DROP INDEX IF EXISTS idx_bar_cache_code_full;
DROP INDEX IF EXISTS idx_bar_cache_as_of;

-- ---------------------------------------------------------------------
-- 3. 本次新增的表（先子表后父表）
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS raw_item_entities;
DROP TABLE IF EXISTS raw_items;
DROP TABLE IF EXISTS index_history;
DROP TABLE IF EXISTS job_steps;
DROP TABLE IF EXISTS job_runs;
DROP TABLE IF EXISTS user_watchlist;
DROP TABLE IF EXISTS rec_review;
DROP TABLE IF EXISTS rec_snapshots;
DROP TABLE IF EXISTS rec_factors;

-- ---------------------------------------------------------------------
-- 4. 本次新增的列
-- ---------------------------------------------------------------------
-- 4.1 rec_runs
ALTER TABLE rec_runs DROP COLUMN job_id;
ALTER TABLE rec_runs DROP COLUMN model_version;
ALTER TABLE rec_runs DROP COLUMN prompt_version;
ALTER TABLE rec_runs DROP COLUMN pipeline_version;
ALTER TABLE rec_runs DROP COLUMN data_completeness;
ALTER TABLE rec_runs DROP COLUMN started_at;
ALTER TABLE rec_runs DROP COLUMN finished_at;
ALTER TABLE rec_runs DROP COLUMN failure_reason;
ALTER TABLE rec_runs DROP COLUMN quotes_date;
ALTER TABLE rec_runs DROP COLUMN index_date;
ALTER TABLE rec_runs DROP COLUMN bars_date;
ALTER TABLE rec_runs DROP COLUMN bars_stale_count;

-- 4.2 rec_items
ALTER TABLE rec_items DROP COLUMN rank_no;
ALTER TABLE rec_items DROP COLUMN grade;
ALTER TABLE rec_items DROP COLUMN horizon_days;
ALTER TABLE rec_items DROP COLUMN stock_code;
ALTER TABLE rec_items DROP COLUMN concept_id;
ALTER TABLE rec_items DROP COLUMN industry_id;
ALTER TABLE rec_items DROP COLUMN score_version;
ALTER TABLE rec_items DROP COLUMN snapshot_id;

-- 4.3 rec_evidence
ALTER TABLE rec_evidence DROP COLUMN evidence_type;
ALTER TABLE rec_evidence DROP COLUMN excerpt_id;
ALTER TABLE rec_evidence DROP COLUMN report_id;
ALTER TABLE rec_evidence DROP COLUMN event_id;
ALTER TABLE rec_evidence DROP COLUMN note_id;
ALTER TABLE rec_evidence DROP COLUMN raw_item_id;
ALTER TABLE rec_evidence DROP COLUMN collected_at;
ALTER TABLE rec_evidence DROP COLUMN strength;
ALTER TABLE rec_evidence DROP COLUMN snapshot_id;

-- 4.4 rec_tracking
ALTER TABLE rec_tracking DROP COLUMN start_price;
ALTER TABLE rec_tracking DROP COLUMN end_price;
ALTER TABLE rec_tracking DROP COLUMN bench_code;
ALTER TABLE rec_tracking DROP COLUMN bench_ret;
ALTER TABLE rec_tracking DROP COLUMN excess_ret;
ALTER TABLE rec_tracking DROP COLUMN price_source;
ALTER TABLE rec_tracking DROP COLUMN adj_flag;
ALTER TABLE rec_tracking DROP COLUMN review_note;

-- 4.5 bar_cache
ALTER TABLE bar_cache DROP COLUMN source_id;
ALTER TABLE bar_cache DROP COLUMN adj;
ALTER TABLE bar_cache DROP COLUMN verified;
ALTER TABLE bar_cache DROP COLUMN code_full;
ALTER TABLE bar_cache DROP COLUMN bars_as_of;
ALTER TABLE bar_cache DROP COLUMN note;

-- ---------------------------------------------------------------------
-- 5. 回滚后自检（由 phase3/verify.py --stage post-rollback 执行）
--    期望：表结构与迁移前基线完全一致；行数与基线一致。
-- ---------------------------------------------------------------------

-- ---------------------------------------------------------------------
-- 6. 07_meta.sql：版本回退
-- ---------------------------------------------------------------------
UPDATE meta SET v = '14' WHERE k = 'schema_version';
DELETE FROM meta WHERE k IN ('schema_prev_version', 'schema_step', 'schema_migrated_at');

-- ---------------------------------------------------------------------
-- 7. 06_relations.sql 的改动（B1 新增，逆序撤销）
-- ---------------------------------------------------------------------
DROP INDEX IF EXISTS idx_rec_items_industry_code;
DROP INDEX IF EXISTS ux_industries_code;
DROP INDEX IF EXISTS idx_sc_link;
DROP INDEX IF EXISTS idx_iim_index_code;
DROP INDEX IF EXISTS idx_sc_cid_code;

ALTER TABLE rec_items DROP COLUMN industry_level;
ALTER TABLE rec_items DROP COLUMN industry_code;

ALTER TABLE stocks DROP COLUMN is_st;
ALTER TABLE stocks DROP COLUMN suspended;
ALTER TABLE stocks DROP COLUMN delisted;

-- 06 删掉的 6 个冗余索引：回滚时按原定义重建，保证索引集与基线完全一致
CREATE INDEX IF NOT EXISTS idx_rc_cid               ON report_concepts(cid);
CREATE INDEX IF NOT EXISTS idx_report_concepts_rid  ON report_concepts(rid);
CREATE INDEX IF NOT EXISTS idx_rs_code              ON report_stocks(code);
CREATE INDEX IF NOT EXISTS idx_report_stocks_rid    ON report_stocks(rid);
CREATE INDEX IF NOT EXISTS idx_report_forecasts_code ON report_forecasts(code);
CREATE INDEX IF NOT EXISTS idx_sc_cid               ON stock_concepts(cid);
