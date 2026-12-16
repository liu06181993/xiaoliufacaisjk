-- =====================================================================
-- 典型查询 SQL（可直接在 db/stock.db 上执行，参数已替换为示例值）
-- 约定：金额单位「亿元」；evidence_level = fact / rumor / inference；
--       is_active = 1 表示关联当前有效；日期格式 YYYY-MM-DD。
-- 说明：REST API 与 CLI 内部使用的就是这些语句（见 tools/stockdb.py）。
-- =====================================================================

-- ---------------------------------------------------------------------
-- Q1 按概念关键词查相关股票 + 关联依据（含强度、证据等级、可信度、来源）
--     需求 3：输入概念关键词，返回相关股票及关联依据
-- ---------------------------------------------------------------------
SELECT c.name        AS 概念,
       c.category    AS 分类,
       s.code        AS 代码,
       s.name        AS 名称,
       s.industry    AS 行业,
       sc.strength   AS 关联强度,
       sc.basis      AS 关联依据,
       sc.evidence_level AS 证据等级,
       sc.confidence AS 可信度,
       src.title     AS 依据来源,
       src.credibility AS 来源可信度,
       sc.valid_from AS 生效时间
FROM stock_concepts sc
JOIN concepts c ON c.id = sc.cid
JOIN stocks   s ON s.code = sc.code
LEFT JOIN sources src ON src.id = sc.source_id
WHERE sc.is_active = 1
  AND (c.name LIKE '%固态电池%' OR c.alias LIKE '%固态电池%' OR c.keywords LIKE '%固态电池%')
ORDER BY CASE sc.strength WHEN '核心' THEN 0 WHEN '相关' THEN 1 ELSE 2 END,
         sc.confidence DESC;

-- ---------------------------------------------------------------------
-- Q2 按股票代码查全部关联资料（基本面 / 概念 / 业务 / 财务 / 指标）
--     需求 4：集中展示该股票的基本面、行业概念、题材、财务数据
-- ---------------------------------------------------------------------
SELECT s.code, s.name, s.market, s.industry, s.listing_date, s.status,
       s.price, s.price_date, s.mcap, s.pe_ttm, s.pb, s.profile, s.my_view,
       s.evidence_level, s.confidence, s.review_status, s.created_at, s.updated_at
FROM stocks s
WHERE s.code = '300750.SZ';

-- 2a 该股票的概念与关联依据
SELECT c.name AS 概念, c.category AS 分类, sc.strength AS 强度, sc.basis AS 依据,
       sc.evidence_level AS 证据等级, sc.confidence AS 可信度
FROM stock_concepts sc
JOIN concepts c ON c.id = sc.cid
WHERE sc.code = '300750.SZ' AND sc.is_active = 1
ORDER BY CASE sc.strength WHEN '核心' THEN 0 WHEN '相关' THEN 1 ELSE 2 END;

-- 2b 主营业务 / 产品 / 客户 / 供应商 / 产能
SELECT kind, name, detail, revenue_share, share_period
FROM company_business
WHERE code = '300750.SZ'
ORDER BY kind, COALESCE(revenue_share, 0) DESC;

-- 2c 财务数据（按报告期倒序，含披露日期与同比）
SELECT statement, item, period, period_end, disclose_date, value, unit, yoy
FROM financials
WHERE code = '300750.SZ'
ORDER BY period DESC, item;

-- 2d 通用指标（估值 / 经营 / 订单 / 产能 / 股东）
SELECT category, name, value, value_text, unit, period, date
FROM metrics
WHERE code = '300750.SZ'
ORDER BY category, date DESC;

-- ---------------------------------------------------------------------
-- Q3 某只股票涉及的所有概念与产业链位置
--     需求 3：查询股票涉及的所有概念及产业链
-- ---------------------------------------------------------------------
SELECT '概念' AS 维度, c.name AS 名称, c.category AS 类型, sc.strength AS 角色, sc.basis AS 说明
FROM stock_concepts sc JOIN concepts c ON c.id = sc.cid
WHERE sc.code = '300750.SZ' AND sc.is_active = 1
UNION ALL
SELECT '产业链' AS 维度,
       CASE WHEN ic.up_type = 'stock' AND ic.up_id = '300750.SZ' THEN '下游' ELSE '上游' END AS 名称,
       ic.relation AS 类型,
       CASE WHEN ic.up_type = 'stock' AND ic.up_id = '300750.SZ' THEN ic.down_type ELSE ic.up_type END AS 角色,
       ic.business_note AS 说明
FROM industry_chain ic
WHERE (ic.up_type = 'stock' AND ic.up_id = '300750.SZ')
   OR (ic.down_type = 'stock' AND ic.down_id = '300750.SZ');

-- 所属行业（含收入占比）
SELECT i.name AS 行业, i.parent_id, si.role AS 角色, si.revenue_share AS 收入占比, si.note AS 说明
FROM stock_industries si JOIN industries i ON i.id = si.iid
WHERE si.code = '300750.SZ';

-- ---------------------------------------------------------------------
-- Q4 某个概念的历史变化（关联新增 / 更新 / 失效全过程）
--     需求 4：查询某个概念的历史变化
-- ---------------------------------------------------------------------
SELECT h.changed_at   AS 变更时间,
       h.change_type  AS 变更类型,   -- create / update / invalidate / restore
       s.code, s.name AS 股票,
       h.strength     AS 强度,
       h.basis        AS 依据,
       h.evidence_level AS 证据等级,
       h.confidence   AS 可信度,
       h.valid_from   AS 生效,
       h.valid_to     AS 失效,
       h.reason       AS 原因
FROM stock_concept_history h
JOIN stocks s ON s.code = h.code
WHERE h.cid = (SELECT id FROM concepts WHERE name = '固态电池')
ORDER BY h.changed_at DESC;

-- 概念定义与关键词的历史修订（来自 changelog）
SELECT ts, action, field, old_value, new_value, actor, reason
FROM changelog
WHERE entity_type = 'concept'
  AND entity_id = (SELECT CAST(id AS TEXT) FROM concepts WHERE name = '固态电池')
ORDER BY ts DESC;

-- ---------------------------------------------------------------------
-- Q5 某只股票的新闻 / 公告 / 研报 / 事件（时间线）
--     需求 5：查询某只股票的新闻、公告、研报和事件
-- ---------------------------------------------------------------------
SELECT n.date, '资料' AS 类型, n.type AS 细分, n.title, n.summary, n.source_name,
       n.evidence_level, n.confidence, n.review_status
FROM notes n JOIN note_stocks ns ON ns.nid = n.id
WHERE ns.code = '300750.SZ'
UNION ALL
SELECT e.date, '事件' AS 类型, e.kind AS 细分, e.title, e.desc AS summary, NULL,
       e.evidence_level, e.confidence, e.review_status
FROM events e JOIN event_stocks es ON es.eid = e.id
WHERE es.code = '300750.SZ'
UNION ALL
SELECT r.date, '研报' AS 类型, r.org AS 细分, r.title, r.summary, r.rating,
       r.evidence_level, r.confidence, r.review_status
FROM reports r JOIN report_stocks rs ON rs.rid = r.id
WHERE rs.code = '300750.SZ'
ORDER BY date DESC;

-- ---------------------------------------------------------------------
-- Q6 两个概念之间的关联（直接关系 + 共同持股/共同股票）
--     需求 6：查询两个概念之间的关联
-- ---------------------------------------------------------------------
-- 6a 直接关系
SELECT ca.name AS 概念A, cb.name AS 概念B, cr.relation AS 关系, cr.note AS 说明,
       cr.confidence AS 可信度, cr.valid_from AS 生效时间
FROM concept_relations cr
JOIN concepts ca ON ca.id = cr.cid_a
JOIN concepts cb ON cb.id = cr.cid_b
WHERE (ca.name = '储能' AND cb.name = '固态电池')
   OR (ca.name = '固态电池' AND cb.name = '储能');

-- 6b 共同股票（两个概念都覆盖的公司，按覆盖数排序）
SELECT s.code, s.name,
       GROUP_CONCAT(c.name || '(' || sc.strength || ')', '、') AS 覆盖概念
FROM stock_concepts sc
JOIN stocks s ON s.code = sc.code
JOIN concepts c ON c.id = sc.cid
WHERE sc.is_active = 1
  AND sc.code IN (SELECT code FROM stock_concepts WHERE cid = (SELECT id FROM concepts WHERE name = '储能') AND is_active = 1)
  AND sc.code IN (SELECT code FROM stock_concepts WHERE cid = (SELECT id FROM concepts WHERE name = '固态电池') AND is_active = 1)
GROUP BY s.code, s.name
ORDER BY COUNT(*) DESC;

-- 6c 概念之间的共同股票数量矩阵（用于概念关系挖掘）
SELECT c1.name AS 概念A, c2.name AS 概念B, COUNT(*) AS 共同股票数
FROM stock_concepts a
JOIN stock_concepts b ON a.code = b.code AND a.cid < b.cid
JOIN concepts c1 ON c1.id = a.cid
JOIN concepts c2 ON c2.id = b.cid
WHERE a.is_active = 1 AND b.is_active = 1
GROUP BY c1.name, c2.name
HAVING COUNT(*) >= 2
ORDER BY 共同股票数 DESC;

-- ---------------------------------------------------------------------
-- Q7 某时间段新增的股票关联信息
--     需求 7：查询某个时间段新增的股票关联信息
-- ---------------------------------------------------------------------
SELECT sc.created_at AS 入库时间, s.code, s.name AS 股票, c.name AS 概念,
       sc.strength AS 强度, sc.basis AS 依据, sc.evidence_level AS 证据等级,
       sc.confidence AS 可信度
FROM stock_concepts sc
JOIN stocks s ON s.code = sc.code
JOIN concepts c ON c.id = sc.cid
WHERE sc.created_at >= '2026-12-01' AND sc.created_at < '2026-12-09'
ORDER BY sc.created_at DESC;

-- ---------------------------------------------------------------------
-- Q8 按资料来源、时间、可信度筛选
--     需求 8：按资料来源、时间和可信度筛选
-- ---------------------------------------------------------------------
SELECT n.date, n.type, n.title, src.publisher AS 发布方, src.credibility AS 来源可信度,
       n.evidence_level AS 证据等级, n.confidence AS 置信度, n.review_status AS 核实状态,
       src.url AS 原文地址
FROM notes n
LEFT JOIN sources src ON src.id = n.source_id
WHERE n.date BETWEEN '2026-12-01' AND '2026-12-31'
  AND (src.credibility = 'A' OR n.evidence_level = 'fact')
  AND n.review_status = 'approved'
ORDER BY n.date DESC;

-- 只看高可信来源的全部记录（跨资料/事件/研报）
SELECT '资料' AS 类型, n.id, n.title, src.publisher, src.credibility
FROM notes n JOIN sources src ON src.id = n.source_id WHERE src.credibility = 'A'
UNION ALL
SELECT '事件', e.id, e.title, src.publisher, src.credibility
FROM events e JOIN sources src ON src.id = e.source_id WHERE src.credibility = 'A'
UNION ALL
SELECT '研报', r.id, r.title, src.publisher, src.credibility
FROM reports r JOIN sources src ON src.id = r.source_id WHERE src.credibility = 'A';

-- ---------------------------------------------------------------------
-- Q9 全文搜索与模糊搜索
--     需求 9：支持全文搜索和模糊搜索（中文用 trigram，≥3 字走 FTS，2 字走 LIKE）
-- ---------------------------------------------------------------------
-- 9a FTS5 全文检索（notes/events/reports/views）
SELECT n.id, n.date, n.title, n.summary
FROM notes_fts f JOIN notes n ON n.id = f.rowid
WHERE notes_fts MATCH '"固态电池"'
ORDER BY n.date DESC;

SELECT e.id, e.date, e.title, e.desc FROM events_fts f JOIN events e ON e.id = f.rowid
WHERE events_fts MATCH '"中试线"';

SELECT r.id, r.date, r.org, r.title, r.rating FROM reports_fts f JOIN reports r ON r.id = f.rowid
WHERE reports_fts MATCH '"产能"';

SELECT v.id, v.kind, v.stance, v.title, v.content FROM views_fts f JOIN views v ON v.id = f.rowid
WHERE views_fts MATCH '"渗透率"';

-- 9b 模糊搜索：股票（代码 / 名称 / 拼音首字母 / 全拼）
SELECT code, name, industry FROM stocks
WHERE code LIKE '%3007%' OR name LIKE '%宁德%' OR pinyin LIKE '%ndsd%' OR pinyin_full LIKE '%ningde%';

-- 9c 模糊搜索：概念（名称 / 别名 / 关键词 / 定义）
SELECT id, name, category, alias, keywords FROM concepts
WHERE name LIKE '%电池%' OR alias LIKE '%电池%' OR keywords LIKE '%电池%' OR definition LIKE '%电池%';

-- 9d 资料 → 公司 → 股票 → 概念 全链路（视图 v_note_links）
SELECT n.date, n.type, n.title, n.code, c.name AS 概念
FROM v_note_links n
LEFT JOIN concepts c ON c.id = n.cid
WHERE n.code = '300750.SZ' OR c.name = '固态电池'
ORDER BY n.date DESC;

-- ---------------------------------------------------------------------
-- Q10 股票之间的业务与产业链关系
--      需求：查询股票之间的业务及产业链关系
-- ---------------------------------------------------------------------
SELECT a.name AS 股票A, b.name AS 股票B, r.relation AS 关系, r.detail AS 说明,
       r.evidence_level AS 证据等级, r.confidence AS 可信度, r.valid_from AS 生效时间
FROM stock_relations r
JOIN stocks a ON a.code = r.code_a
JOIN stocks b ON b.code = r.code_b
WHERE r.code_a = '300750.SZ' OR r.code_b = '300750.SZ';

-- 产业链上下游（节点可为行业或股票，递归向上/向下各 2 层）
WITH RECURSIVE up(node_type, node_id, depth, path) AS (
  SELECT ic.up_type, ic.up_id, 1, ic.down_id
  FROM industry_chain ic WHERE ic.down_type = 'stock' AND ic.down_id = '300750.SZ'
  UNION ALL
  SELECT ic.up_type, ic.up_id, up.depth + 1, up.path || '>' || ic.down_id
  FROM industry_chain ic JOIN up ON ic.down_type = up.node_type AND ic.down_id = up.node_id
  WHERE up.depth < 3
)
SELECT depth AS 层级, node_type AS 节点类型, node_id AS 节点, path AS 链路 FROM up ORDER BY depth;

-- ---------------------------------------------------------------------
-- Q11 追踪逻辑、基本面与市场观点的变化
--      需求：追踪股票逻辑、基本面和市场观点变化
-- ---------------------------------------------------------------------
-- 11a 我的观点与机构观点的时间序列
SELECT v.created_at AS 时间, v.kind AS 类型, v.stance AS 立场, v.author AS 作者,
       v.title AS 标题, v.content AS 内容
FROM views v
WHERE v.code = '300750.SZ'
ORDER BY v.created_at DESC;

-- 11b 研报评级与目标价变化
SELECT r.date, r.org, r.rating, r.target_price, r.title
FROM reports r JOIN report_stocks rs ON rs.rid = r.id
WHERE rs.code = '300750.SZ'
ORDER BY r.date DESC;

-- 11c 财务与指标的关键字段变更轨迹（changelog）
SELECT ts, entity_type, entity_id, action, field, old_value, new_value, actor, reason
FROM changelog
WHERE entity_id = '300750.SZ' OR entity_id IN (SELECT CAST(id AS TEXT) FROM financials WHERE code = '300750.SZ')
ORDER BY ts DESC;

-- ---------------------------------------------------------------------
-- Q12 资料来源与历史版本查询
--      需求：查询资料来源及历史版本
-- ---------------------------------------------------------------------
-- 12a 某条记录的依据链（记录 → 来源 → 原文片段与引用位置）
SELECT n.id, n.title, src.kind, src.title AS 来源标题, src.publisher, src.url,
       src.publish_date, src.locator AS 引用位置, src.credibility, src.raw_excerpt AS 原文片段
FROM notes n JOIN sources src ON src.id = n.source_id
WHERE n.id = 1;

-- 12b 某个来源被哪些记录引用
SELECT '资料' AS 类型, n.title AS 标题 FROM notes n WHERE n.source_id = 1
UNION ALL SELECT '事件', e.title FROM events e WHERE e.source_id = 1
UNION ALL SELECT '研报', r.title FROM reports r WHERE r.source_id = 1
UNION ALL SELECT '关联', s.name || ' ↔ ' || c.name
FROM stock_concepts sc JOIN stocks s ON s.code = sc.code JOIN concepts c ON c.id = sc.cid
WHERE sc.source_id = 1;

-- 12c 全部变更历史（可按实体 / 时间 / 操作类型筛选）
SELECT ts, entity_type, entity_id, action, field, old_value, new_value, actor, reason, batch_id
FROM changelog
WHERE ts >= '2026-12-01'
ORDER BY ts DESC
LIMIT 200;

-- ---------------------------------------------------------------------
-- Q13 数据质量巡检（避免幻觉与脏数据）
-- ---------------------------------------------------------------------
-- 13a 缺少来源的记录
SELECT 'stock_concepts' AS 表, COUNT(*) AS 无来源条数 FROM stock_concepts WHERE source_id IS NULL
UNION ALL SELECT 'notes', COUNT(*) FROM notes WHERE source_id IS NULL
UNION ALL SELECT 'events', COUNT(*) FROM events WHERE source_id IS NULL
UNION ALL SELECT 'financials', COUNT(*) FROM financials WHERE source_id IS NULL;

-- 13b 待核实记录
SELECT 'stocks' AS 表, code AS 主键, name AS 标题 FROM stocks WHERE review_status = 'pending'
UNION ALL SELECT 'concepts', CAST(id AS TEXT), name FROM concepts WHERE review_status = 'pending'
UNION ALL SELECT 'notes', CAST(id AS TEXT), title FROM notes WHERE review_status = 'pending'
UNION ALL SELECT 'events', CAST(id AS TEXT), title FROM events WHERE review_status = 'pending';

-- 13c 未处理的冲突
SELECT id, entity_type, entity_id, field, value_a, source_a, value_b, source_b, created_at
FROM conflicts WHERE status = 'open' ORDER BY created_at DESC;

-- 13d 重复资料（指纹相同）
SELECT fingerprint, COUNT(*) AS 次数 FROM notes GROUP BY fingerprint HAVING COUNT(*) > 1;

-- 13e AI 推断占比（推断不应作为事实使用）
SELECT evidence_level, COUNT(*) AS 条数
FROM stock_concepts WHERE is_active = 1 GROUP BY evidence_level;

-- ---------------------------------------------------------------------
-- Q14 库内概览统计
-- ---------------------------------------------------------------------
SELECT '股票' AS 维度, COUNT(*) AS 数量 FROM stocks
UNION ALL SELECT '概念', COUNT(*) FROM concepts
UNION ALL SELECT '有效关联', COUNT(*) FROM stock_concepts WHERE is_active = 1
UNION ALL SELECT '资料', COUNT(*) FROM notes
UNION ALL SELECT '事件', COUNT(*) FROM events
UNION ALL SELECT '研报', COUNT(*) FROM reports
UNION ALL SELECT '观点', COUNT(*) FROM views
UNION ALL SELECT '来源', COUNT(*) FROM sources
UNION ALL SELECT '变更记录', COUNT(*) FROM changelog;

-- 概念热度排行（按关联股票数）
SELECT c.name AS 概念, c.category AS 分类, COUNT(sc.code) AS 关联股票数
FROM concepts c LEFT JOIN stock_concepts sc ON sc.cid = c.id AND sc.is_active = 1
GROUP BY c.id ORDER BY 关联股票数 DESC, c.heat DESC;
