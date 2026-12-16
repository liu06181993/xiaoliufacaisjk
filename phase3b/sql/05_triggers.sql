-- =====================================================================
-- 阶段三迁移 05 · 触发器（必须在 04 回填完成之后创建）
-- 原因：trg_rec_items_immutable 会拦截回填 UPDATE，因此触发器放到最后。
-- =====================================================================

-- 1. rec_items 不可变：只允许 is_current 由 1 翻为 0，其余字段一律禁止 UPDATE。
--    现有唯一 UPDATE 语句是 tools/opportunity/ingest.py 的
--      UPDATE rec_items SET is_current=0 WHERE id=?
--    符合白名单，不会被拦截。
--    回归要求：迁移后必须重跑一次 run_daily 的入库路径验证（本触发器无法只读验证）。
DROP TRIGGER IF EXISTS trg_rec_items_immutable;
CREATE TRIGGER trg_rec_items_immutable
BEFORE UPDATE ON rec_items
FOR EACH ROW
WHEN NOT (
        OLD.is_current = 1 AND NEW.is_current = 0
        AND NEW.id = OLD.id AND NEW.run_id = OLD.run_id
        AND IFNULL(NEW.kind,'')          = IFNULL(OLD.kind,'')
        AND IFNULL(NEW.ref_type,'')      = IFNULL(OLD.ref_type,'')
        AND IFNULL(NEW.ref_id,'')        = IFNULL(OLD.ref_id,'')
        AND IFNULL(NEW.name,'')          = IFNULL(OLD.name,'')
        AND IFNULL(NEW.score_total,-999) = IFNULL(OLD.score_total,-999)
        AND IFNULL(NEW.score_json,'')    = IFNULL(OLD.score_json,'')
        AND IFNULL(NEW.thesis,'')        = IFNULL(OLD.thesis,'')
        AND IFNULL(NEW.risks,'')         = IFNULL(OLD.risks,'')
        AND IFNULL(NEW.invalidation,'')  = IFNULL(OLD.invalidation,'')
        AND IFNULL(NEW.status,'')        = IFNULL(OLD.status,'')
        AND IFNULL(NEW.review_status,'') = IFNULL(OLD.review_status,'')
        AND IFNULL(NEW.version,-1)       = IFNULL(OLD.version,-1)
        AND IFNULL(NEW.supersedes_id,-1) = IFNULL(OLD.supersedes_id,-1)
)
BEGIN
    SELECT RAISE(ABORT, 'rec_items 已冻结：仅允许 is_current 1→0，历史推荐不得被覆盖');
END;

-- 2. rec_items 类型与强类型引用一致性（宽松版）
--    只校验：kind 属于允许集合；强类型引用最多填一个。
--    不强制「kind 必须有对应强类型引用」——既有 104 行与现有写入路径尚未全部回填，
--    收紧属于后续版本，不在本次迁移内。
DROP TRIGGER IF EXISTS trg_rec_items_kind_check;
CREATE TRIGGER trg_rec_items_kind_check
BEFORE INSERT ON rec_items
FOR EACH ROW
WHEN NEW.kind NOT IN ('concept','sector','stock','watch','risk')
  OR (IFNULL(NEW.stock_code,'') <> '' AND IFNULL(NEW.concept_id,0) <> 0)
  OR (IFNULL(NEW.stock_code,'') <> '' AND IFNULL(NEW.industry_id,0) <> 0)
  OR (IFNULL(NEW.concept_id,0) <> 0  AND IFNULL(NEW.industry_id,0) <> 0)
BEGIN
    SELECT RAISE(ABORT, 'rec_items 类型或强类型引用不合法');
END;

-- 3. rec_factors 缺失值保护：is_missing=1 时 raw_score 必须为 NULL（缺失不得写 0）
DROP TRIGGER IF EXISTS trg_rec_factors_missing;
CREATE TRIGGER trg_rec_factors_missing
BEFORE INSERT ON rec_factors
FOR EACH ROW
WHEN NEW.is_missing = 1 AND NEW.raw_score IS NOT NULL
BEGIN
    SELECT RAISE(ABORT, 'rec_factors：缺失子项的 raw_score 必须为 NULL，禁止写 0');
END;
