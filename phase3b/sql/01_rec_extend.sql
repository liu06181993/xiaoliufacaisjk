-- =====================================================================
-- 阶段三迁移 01 · 推荐模块扩列（rec_runs / rec_items / rec_evidence / rec_tracking）
-- 目标库：db/stock.db（schema v14 → v15）
-- 性质：只加列、只加索引，不改任何既有列的定义、不删数据、不改既有行。
-- 所有新增列均可空（DEFAULT NULL），旧代码与旧数据包不受影响。
-- 执行前提：财务数据任务已释放主库；本脚本先在库副本验证通过。
-- 回滚：见 99_rollback.sql
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. rec_runs ＝ 逻辑 recommendation_runs
--    补：编排作业 ID、模型/提示词/流水线版本、数据完整度、起止时间、
--        失败原因、三类行情实际日期（解决 T-1/T-0 混用无法从库判定）
-- ---------------------------------------------------------------------
ALTER TABLE rec_runs ADD COLUMN job_id            INTEGER NULL;  -- → job_runs(id)
ALTER TABLE rec_runs ADD COLUMN model_version     TEXT    NULL;  -- 分析/生成所用模型版本
ALTER TABLE rec_runs ADD COLUMN prompt_version    TEXT    NULL;  -- 提示词版本
ALTER TABLE rec_runs ADD COLUMN pipeline_version  TEXT    NULL;  -- 代码流水线版本（git 短哈希）
ALTER TABLE rec_runs ADD COLUMN data_completeness REAL    NULL;  -- 数据完整度标量 0~1
ALTER TABLE rec_runs ADD COLUMN started_at        TEXT    NULL;  -- 任务开始时间
ALTER TABLE rec_runs ADD COLUMN finished_at       TEXT    NULL;  -- 任务完成时间
ALTER TABLE rec_runs ADD COLUMN failure_reason    TEXT    NULL;  -- status='failed' 时必填
ALTER TABLE rec_runs ADD COLUMN quotes_date       TEXT    NULL;  -- quotes_daily 实际日期
ALTER TABLE rec_runs ADD COLUMN index_date        TEXT    NULL;  -- index_daily 实际日期
ALTER TABLE rec_runs ADD COLUMN bars_date         TEXT    NULL;  -- 历史行情（bar_cache/bars_daily）末根日期
ALTER TABLE rec_runs ADD COLUMN bars_stale_count  INTEGER NULL;  -- bars_as_of 早于 quotes_date 的票数（防止 bars_date 取最大值掩盖滞后）

CREATE INDEX IF NOT EXISTS idx_rec_runs_job    ON rec_runs(job_id);
CREATE INDEX IF NOT EXISTS idx_rec_runs_status ON rec_runs(status, run_date);

-- ---------------------------------------------------------------------
-- 2. rec_items ＝ 逻辑 recommendations
--    补：排名、推荐等级、观察周期、强类型实体引用、评分版本、快照 ID
--    注意：既有 ref_type/ref_id 保留不动（App 导出与旧包依赖）
-- ---------------------------------------------------------------------
ALTER TABLE rec_items ADD COLUMN rank_no       INTEGER NULL;  -- 同 run 同 kind 内排名
ALTER TABLE rec_items ADD COLUMN grade         TEXT    NULL;  -- 推荐等级（与 status 桶分离）
ALTER TABLE rec_items ADD COLUMN horizon_days  INTEGER NULL;  -- 建议观察周期 1/5/10/20/60
ALTER TABLE rec_items ADD COLUMN stock_code    TEXT    NULL REFERENCES stocks(code);   -- kind='stock' 时非空
ALTER TABLE rec_items ADD COLUMN concept_id    INTEGER NULL REFERENCES concepts(id);  -- kind='concept' 时非空
ALTER TABLE rec_items ADD COLUMN industry_id   INTEGER NULL REFERENCES industries(id);-- kind='sector' 时非空（代理键，可重建）
ALTER TABLE rec_items ADD COLUMN industry_code TEXT    NULL;  -- 申万行业代码 801054 / 801081（业务主键，重建树不变）
ALTER TABLE rec_items ADD COLUMN industry_level INTEGER NULL; -- 1=一级 / 2=二级
ALTER TABLE rec_items ADD COLUMN score_version TEXT    NULL;  -- 评分规则版本（与 run 冗余，便于单条追溯）
ALTER TABLE rec_items ADD COLUMN snapshot_id   INTEGER NULL;  -- → rec_snapshots(id)

CREATE INDEX IF NOT EXISTS idx_rec_items_run_kind_rank ON rec_items(run_id, kind, rank_no);
CREATE INDEX IF NOT EXISTS idx_rec_items_stock    ON rec_items(stock_code);
CREATE INDEX IF NOT EXISTS idx_rec_items_concept  ON rec_items(concept_id);
CREATE INDEX IF NOT EXISTS idx_rec_items_industry ON rec_items(industry_id);
CREATE INDEX IF NOT EXISTS idx_rec_items_industry_code ON rec_items(industry_code);
CREATE INDEX IF NOT EXISTS idx_rec_items_current  ON rec_items(run_id, is_current);

-- ---------------------------------------------------------------------
-- 3. rec_evidence ＝ 逻辑 recommendation_evidence
--    补：证据类型、指向原始记录的外键、采集时间、证据强度、快照 ID
--    现状：383 条中 164 条无 url，且全部只挂 source_id
-- ---------------------------------------------------------------------
ALTER TABLE rec_evidence ADD COLUMN evidence_type TEXT    NULL;  -- policy/report/news/announcement/event/quote/f10/oss/note
ALTER TABLE rec_evidence ADD COLUMN excerpt_id    INTEGER NULL REFERENCES excerpts(id);
ALTER TABLE rec_evidence ADD COLUMN report_id     INTEGER NULL REFERENCES reports(id);
ALTER TABLE rec_evidence ADD COLUMN event_id      INTEGER NULL REFERENCES events(id);
ALTER TABLE rec_evidence ADD COLUMN note_id       INTEGER NULL REFERENCES notes(id);
ALTER TABLE rec_evidence ADD COLUMN raw_item_id   INTEGER NULL;  -- → raw_items(id)（03 脚本建表后生效）
ALTER TABLE rec_evidence ADD COLUMN collected_at  TEXT    NULL;  -- 采集时间（既有 created_at 为入库时间）
ALTER TABLE rec_evidence ADD COLUMN strength      REAL    NULL;  -- 证据强度 0~1（与 credibility 来源可信度分离）
ALTER TABLE rec_evidence ADD COLUMN snapshot_id   INTEGER NULL;  -- → rec_snapshots(id)

CREATE INDEX IF NOT EXISTS idx_rec_ev_excerpt ON rec_evidence(excerpt_id);
CREATE INDEX IF NOT EXISTS idx_rec_ev_report  ON rec_evidence(report_id);
CREATE INDEX IF NOT EXISTS idx_rec_ev_event   ON rec_evidence(event_id);
CREATE INDEX IF NOT EXISTS idx_rec_ev_note    ON rec_evidence(note_id);
CREATE INDEX IF NOT EXISTS idx_rec_ev_raw     ON rec_evidence(raw_item_id);
CREATE INDEX IF NOT EXISTS idx_rec_ev_stance  ON rec_evidence(item_id, stance);

-- ---------------------------------------------------------------------
-- 4. rec_tracking ＝ 逻辑 recommendation_outcomes
--    补：起止价格、基准指数与基准收益、显式超额收益、价格来源、复权口径、复盘说明
--    现状：0 行；既有 ret_abs / ret_rel / max_drawdown / logic_status / fail_reason 保留
-- ---------------------------------------------------------------------
ALTER TABLE rec_tracking ADD COLUMN start_price  REAL NULL;  -- 起始收盘价
ALTER TABLE rec_tracking ADD COLUMN end_price    REAL NULL;  -- 结束收盘价
ALTER TABLE rec_tracking ADD COLUMN bench_code   TEXT NULL;  -- 基准指数代码（如 000300.SH）
ALTER TABLE rec_tracking ADD COLUMN bench_ret    REAL NULL;  -- 基准收益
ALTER TABLE rec_tracking ADD COLUMN excess_ret   REAL NULL;  -- 超额收益 = ret_abs − bench_ret
ALTER TABLE rec_tracking ADD COLUMN price_source TEXT NULL;  -- bar_cache / bars_daily / quotes_daily
ALTER TABLE rec_tracking ADD COLUMN adj_flag     TEXT NULL;  -- 复权口径 qfq / none
ALTER TABLE rec_tracking ADD COLUMN review_note  TEXT NULL;  -- 复盘说明

CREATE INDEX IF NOT EXISTS idx_rec_tracking_item ON rec_tracking(item_id, horizon_days);
