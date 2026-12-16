-- =====================================================================
-- 阶段三迁移 04 · 数据回填（全部幂等，可重复执行）
-- 性质：只写「本次新增的列」与「本次新增的表」，不修改任何既有列的既有值。
-- 前置：01 / 02 / 03 已执行；触发器（05）尚未创建。
-- 回滚：99_rollback.sql（新增列直接 DROP，新增表直接 DROP）
-- =====================================================================

-- ---------------------------------------------------------------------
-- 1. rec_items 强类型引用回填
--    现状：kind=stock 的 ref_id 全部能匹配 stocks.code（0 条匹配失败）；
--          kind=concept 的 ref_id 全部能匹配 concepts.id（0 条匹配失败）。
-- ---------------------------------------------------------------------
UPDATE rec_items
   SET stock_code = ref_id
 WHERE kind = 'stock' AND stock_code IS NULL AND ref_id IS NOT NULL
   AND EXISTS (SELECT 1 FROM stocks s WHERE s.code = rec_items.ref_id);

UPDATE rec_items
   SET concept_id = CAST(ref_id AS INTEGER)
 WHERE kind = 'concept' AND concept_id IS NULL AND ref_id IS NOT NULL
   AND EXISTS (SELECT 1 FROM concepts c WHERE c.id = CAST(rec_items.ref_id AS INTEGER));

-- 1.3 板块：ref_id 存的是 industries.id（自增代理键）。
--     行业树重建过一次（东财 128 扁平 → 申万 155 两级），代理键会随之漂移；
--     因此把「申万代码」固化为业务主键 industry_code，并记下层级。
--     回填依据：industries.id → (code, level)，实测 16/16 命中、0 歧义。
UPDATE rec_items
   SET industry_id    = CAST(ref_id AS INTEGER),
       industry_code  = (SELECT x.code  FROM industries x WHERE x.id = CAST(rec_items.ref_id AS INTEGER)),
       industry_level = (SELECT x.level FROM industries x WHERE x.id = CAST(rec_items.ref_id AS INTEGER))
 WHERE kind = 'sector' AND industry_code IS NULL AND ref_id IS NOT NULL
   AND EXISTS (SELECT 1 FROM industries x WHERE x.id = CAST(rec_items.ref_id AS INTEGER));

-- 2. rec_items 评分版本（与所属 run 一致）
UPDATE rec_items
   SET score_version = (SELECT r.scoring_version FROM rec_runs r WHERE r.id = rec_items.run_id)
 WHERE score_version IS NULL;

-- 3. rec_items 排名（同 run 同 kind 内按总分降序；并列时按 id 升序，保证稳定）
UPDATE rec_items
   SET rank_no = (
        SELECT t.rn FROM (
            SELECT id, ROW_NUMBER() OVER (
                       PARTITION BY run_id, kind
                       ORDER BY score_total DESC, id ASC
                   ) AS rn
              FROM rec_items
        ) t WHERE t.id = rec_items.id
   )
 WHERE rank_no IS NULL;

-- 4. rec_items 观察周期默认值
--    不做推断：仅对已有 status='recommended' 的条目写 20（默认观察周期），
--    其余保持 NULL，由后续流水线显式写入。band/等级同样不推断。
UPDATE rec_items
   SET horizon_days = 20
 WHERE horizon_days IS NULL AND status = 'recommended';

-- ---------------------------------------------------------------------
-- 5. rec_runs 三类行情实际日期
--    quotes_date / index_date 取快照表实际最大日期；
--    bars_date 取 bar_cache 末根日期的最大值（批次级参考，
--    逐票新鲜度以 bar_cache.bars_as_of 为准）。
-- ---------------------------------------------------------------------
UPDATE rec_runs
   SET quotes_date = (SELECT MAX(date) FROM quotes_daily),
       index_date  = (SELECT MAX(date) FROM index_daily),
       bars_date   = (SELECT MAX(substr(json_extract(bars,'$[#-1][0]'),1,4)||'-'
                                     ||substr(json_extract(bars,'$[#-1][0]'),5,2)||'-'
                                     ||substr(json_extract(bars,'$[#-1][0]'),7,2))
                        FROM bar_cache)
 WHERE quotes_date IS NULL AND index_date IS NULL AND bars_date IS NULL;

-- ---------------------------------------------------------------------
-- 6. rec_snapshots · 每个已有 run 生成一条快照元数据
--    只固化「当时的数据版本」，不复制条目行。
-- ---------------------------------------------------------------------
INSERT OR IGNORE INTO rec_snapshots
    (run_id, snapshot_date, quotes_date, index_date, bars_date,
     items_count, evidence_count, counts_json, created_at)
SELECT
    r.id,
    r.run_date,
    r.quotes_date,
    r.index_date,
    r.bars_date,
    (SELECT COUNT(*) FROM rec_items i WHERE i.run_id = r.id),
    (SELECT COUNT(*) FROM rec_evidence e
       JOIN rec_items i2 ON i2.id = e.item_id WHERE i2.run_id = r.id),
    (SELECT json_group_object(k, c) FROM (
        SELECT i3.kind || ':' || i3.status AS k, COUNT(*) AS c
          FROM rec_items i3 WHERE i3.run_id = r.id GROUP BY i3.kind, i3.status)),
    datetime('now','localtime')
FROM rec_runs r;

-- ---------------------------------------------------------------------
-- 7. bar_cache 升级列回填
--    7.1 复权口径：src='qfq' → adj='qfq'；src='raw' → adj='none'（8 行新股不复权）
--    7.2 带后缀代码：5583 条可唯一匹配 stocks（0 条歧义）；
--        385 条 '#' 前缀为同花顺板块指数，无 stocks 映射，标记为 THS:<code>
--    7.3 末根日期：由 bars JSON 末元素提取，格式化为 YYYY-MM-DD
--    7.4 verified 保持 0（行情双源验证当前失效，见硬伤修复方案，不在迁移中伪造）
-- ---------------------------------------------------------------------
UPDATE bar_cache SET adj = CASE WHEN src = 'qfq' THEN 'qfq' ELSE 'none' END
 WHERE adj IS NULL;

UPDATE bar_cache
   SET code_full = (SELECT s.code FROM stocks s
                     WHERE s.code LIKE bar_cache.code || '.%' LIMIT 1)
 WHERE code_full IS NULL
   AND EXISTS (SELECT 1 FROM stocks s WHERE s.code LIKE bar_cache.code || '.%');

UPDATE bar_cache
   SET code_full = 'THS:' || code
 WHERE code_full IS NULL AND code LIKE '#%';

UPDATE bar_cache
   SET bars_as_of = substr(json_extract(bars,'$[#-1][0]'),1,4)||'-'
                  || substr(json_extract(bars,'$[#-1][0]'),5,2)||'-'
                  || substr(json_extract(bars,'$[#-1][0]'),7,2)
 WHERE bars_as_of IS NULL AND json_extract(bars,'$[#-1][0]') IS NOT NULL;

UPDATE bar_cache
   SET note = '板块指数（无 stocks 映射）'
 WHERE note IS NULL AND code LIKE '#%';

-- 7.5 滞后票数（必须放在 bars_as_of 回填之后，否则恒为 0）
--     bars_date 取的是最大值，会掩盖「多数票滞后一天」的事实，
--     因此单独记录 bars_as_of 早于 quotes_date 的票数，供数据质量门槛判定。
UPDATE rec_runs
   SET bars_stale_count = (SELECT COUNT(*) FROM bar_cache b
                            WHERE b.bars_as_of IS NOT NULL
                              AND b.bars_as_of < rec_runs.quotes_date)
 WHERE bars_stale_count IS NULL AND quotes_date IS NOT NULL;

-- ---------------------------------------------------------------------
-- 8. user_watchlist 种子：从 stocks.status='watch' 迁移（7 条）
--    App 侧现状无收藏功能，status 是唯一相近的用户标注，迁移避免丢失。
-- ---------------------------------------------------------------------
INSERT OR IGNORE INTO user_watchlist
    (target_type, target_key, stock_code, list_name, note, is_active, created_at, updated_at)
SELECT 'stock', 'stock:' || s.code, s.code, '自选',
       '由 stocks.status=watch 迁移（阶段三）', 1,
       datetime('now','localtime'), datetime('now','localtime')
  FROM stocks s
 WHERE s.status = 'watch';

-- ---------------------------------------------------------------------
-- 9. rec_factors 回填不在本文件：需要解析 score_json 与 basis 文本，
--    由 phase3/migrate.py 的 backfill_factors() 完成（同一套硬守卫与事务）。
-- ---------------------------------------------------------------------
