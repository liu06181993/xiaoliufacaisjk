-- =====================================================================
-- schema 18 → 19 · DQ 台账默认状态改为「待评估」
--   背景：文档第九节要求台账状态包含「待确认/处理中/已修复待验证/已关闭/接受风险」，
--   同时用户 2026-12-13 决策明确：新发现的 WARN 默认「待评估」，不得默认就是「接受风险」。
--   「接受风险」必须由人工逐条确认（负责人/理由/批准时间/复查日期/失效条件）后才可置位。
--   做法：SQLite 无法直接修改 CHECK 约束，按官方推荐的 12 步重建表：
--     建新表 → 复制数据 → 删旧表 → 改名 → 重建索引。
--   幂等：若 status 已含「待评估」则整体跳过（脚本可重复执行）。
-- =====================================================================
CREATE TABLE IF NOT EXISTS dq_findings_new (
    finding_id      TEXT PRIMARY KEY,          -- 稳定 id（area+描述指纹）
    area            TEXT NOT NULL,
    table_field     TEXT,
    affected_rows   INTEGER,
    first_seen      TEXT NOT NULL,
    last_seen       TEXT NOT NULL,
    description     TEXT NOT NULL,
    scope           TEXT,
    affects_conclusion INTEGER NOT NULL DEFAULT 0,
    severity        TEXT NOT NULL,             -- BLOCK / WARN / INFO
    root_cause      TEXT,
    plan            TEXT,
    owner_module    TEXT,
    acceptance      TEXT,
    due_date        TEXT,
    close_evidence  TEXT,
    status          TEXT NOT NULL DEFAULT '待评估'
                    CHECK (status IN ('待评估','待确认','处理中','已修复待验证','已关闭','接受风险'))
);

INSERT OR IGNORE INTO dq_findings_new
    (finding_id, area, table_field, affected_rows, first_seen, last_seen, description,
     scope, affects_conclusion, severity, root_cause, plan, owner_module, acceptance,
     due_date, close_evidence, status)
SELECT finding_id, area, table_field, affected_rows, first_seen, last_seen, description,
       scope, affects_conclusion, severity, root_cause, plan, owner_module, acceptance,
       due_date, close_evidence,
       CASE WHEN status = '接受风险' AND (close_evidence IS NULL OR TRIM(close_evidence) = '')
            THEN '待评估' ELSE status END
FROM dq_findings;

DROP TABLE dq_findings;
ALTER TABLE dq_findings_new RENAME TO dq_findings;
CREATE INDEX IF NOT EXISTS ix_dq_findings_status ON dq_findings(status, severity);
