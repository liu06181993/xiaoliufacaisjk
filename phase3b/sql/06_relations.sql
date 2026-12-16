-- =====================================================================
-- 阶段三迁移 06 · 关系与索引（B1，独立编号，避免与 01/02 抢同一文件）
--   1) industries.code 唯一化 —— 让「申万代码」成为可比对的业务主键
--   2) stocks 补异常证券字段（is_st / suspended / delisted）
--   3) 补三类高频查询索引（缺失导致 SCAN）
--   4) 删 4 处已被覆盖/重复的索引（先建后删，同事务）
-- 不做的两件事（有意收敛，理由写在下方，避免重建表带来的引用风险）：
--   · 不给 industries 加自引用 FK、不给 industry_index_map 加 FK
--     —— SQLite 不能 ALTER 加 FK，需重建表并改名，而 stock_industries.iid、
--        rec_items.industry_id、user_watchlist.industry_id 都指向它，
--        重建期间改名会让这些引用指向不可预期对象；FK 运行时本就关闭，
--        收到的实际收益（孤儿拦截）已由 verify.py 的检查 SQL 覆盖。
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. industries.code 唯一（801010 / 801081 …）
--    现状：industries 155 行（31+124），code 无重复但无唯一约束；
--    行业树每次重建会给 id 重新分配，code 才是稳定业务主键。
-- ---------------------------------------------------------------------
CREATE UNIQUE INDEX IF NOT EXISTS ux_industries_code ON industries(code);

-- ---------------------------------------------------------------------
-- 2. stocks 异常证券字段
--    现状：只有 status（none 5,578 / watch 7），名称含 ST 195 只（ST 108 + *ST 87），
--    `exclude_st` 门槛只能靠名称匹配，不可靠。
-- ---------------------------------------------------------------------
ALTER TABLE stocks ADD COLUMN is_st     INTEGER NOT NULL DEFAULT 0;
ALTER TABLE stocks ADD COLUMN suspended INTEGER NOT NULL DEFAULT 0;  -- 停牌
ALTER TABLE stocks ADD COLUMN delisted  INTEGER NOT NULL DEFAULT 0;  -- 退市（前瞻记录用）

UPDATE stocks
   SET is_st = 1
 WHERE is_st = 0
   AND (name LIKE 'ST%' OR name LIKE '*ST%' OR name LIKE 'SST%' OR name LIKE 'S*ST%');

-- ---------------------------------------------------------------------
-- 3. 补索引（EXPLAIN 实测为 SCAN 的三类查询）
-- ---------------------------------------------------------------------
-- 3.1 概念成分：WHERE cid=? （idx_sc_active 会被误选，加 (cid,code) 覆盖）
CREATE INDEX IF NOT EXISTS idx_sc_cid_code ON stock_concepts(cid, code);
-- 3.2 概念成分历史：WHERE link_id=? （现全表扫 72,585 行）
CREATE INDEX IF NOT EXISTS idx_sc_link ON stock_concept_history(link_id);
-- 3.3 行业指数映射：WHERE index_code=? / JOIN index_daily
CREATE INDEX IF NOT EXISTS idx_iim_index_code ON industry_index_map(index_code);

-- ---------------------------------------------------------------------
-- 4. 删冗余索引（先建后删；每条都有覆盖者，删后查询计划不退化）
-- ---------------------------------------------------------------------
-- 4.1 report_concepts(cid)：与 idx_report_concepts_cid 完全重复
DROP INDEX IF EXISTS idx_rc_cid;
-- 4.2 report_concepts(rid)：PK(rid,cid) 前缀已覆盖
DROP INDEX IF EXISTS idx_report_concepts_rid;
-- 4.3 report_stocks(code)：与 idx_report_stocks_code 完全重复
DROP INDEX IF EXISTS idx_rs_code;
-- 4.4 report_stocks(rid)：PK(rid,code) 前缀已覆盖
DROP INDEX IF EXISTS idx_report_stocks_rid;
-- 4.5 report_forecasts(code)：是 idx_rf_code(code,fiscal_year) 的前缀
DROP INDEX IF EXISTS idx_report_forecasts_code;
-- 4.6 stock_concepts(cid)：被新建的 idx_sc_cid_code(cid,code) 前缀覆盖
DROP INDEX IF EXISTS idx_sc_cid;

-- ---------------------------------------------------------------------
-- 5. 统计信息（迁移后让查询规划器拿到真实分布；不改变数据）
-- ---------------------------------------------------------------------
ANALYZE;
