-- =====================================================================
-- 股票模型数据库 · 完整建表语句 (schema v5 · SQLite 3.35+)
-- 原则：每条记录可追溯来源；区分事实/传闻/AI 推断；关联带强度与可信度；
--       变更留痕；去重靠指纹；全文检索用 FTS5(trigram，适配中文)。
-- 单位约定：金额单位统一为「亿元」，市值 mcap 单位「亿元」，比率用小数或 % 需带 unit。
-- =====================================================================

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------
-- 0. 元信息
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS meta (
  k TEXT PRIMARY KEY,
  v TEXT
);

-- ---------------------------------------------------------------------
-- 1. 数据来源与证据（所有记录通过 source_id 追溯依据）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS sources (
  id            INTEGER PRIMARY KEY AUTOINCREMENT,
  kind          TEXT NOT NULL DEFAULT '新闻',   -- 新闻/研报/公告/政策/调研/数据库/个人/AI
  title         TEXT NOT NULL,                  -- 资料标题
  publisher     TEXT,                           -- 机构 / 媒体 / 平台
  author        TEXT,
  url           TEXT,                           -- 原文地址
  publish_date  TEXT,                           -- 发布时间 YYYY-MM-DD
  raw_excerpt   TEXT,                           -- 原始资料片段（证据正文）
  locator       TEXT,                           -- 引用位置：页码 / 段落 / 章节
  credibility   TEXT NOT NULL DEFAULT 'B',      -- 可信度 A=权威一手 B=一般 C=待考
  lang          TEXT DEFAULT 'zh',
  fingerprint   TEXT UNIQUE,                    -- 去重指纹
  created_at    TEXT NOT NULL,
  updated_at    TEXT
);
CREATE INDEX IF NOT EXISTS idx_sources_date ON sources(publish_date);
CREATE INDEX IF NOT EXISTS idx_sources_kind ON sources(kind);

-- ---------------------------------------------------------------------
-- 2. 股票基础信息
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stocks (
  code           TEXT PRIMARY KEY,               -- 600519.SH / 00700.HK / AAPL.US
  name           TEXT NOT NULL,
  market         TEXT,                           -- SH/SZ/BJ/HK/US
  listing_date   TEXT,
  industry       TEXT,                           -- 所属行业（冗余字段，便于列表展示）
  status         TEXT NOT NULL DEFAULT 'watch',  -- hold 持仓 / watch 关注 / track 跟踪 / archived 归档
  alias          TEXT,
  pinyin         TEXT,                           -- 拼音首字母 gzmt
  pinyin_full    TEXT,                           -- 全拼 guizhoumaotai
  profile        TEXT,                           -- 基本面简介
  price          REAL,                           -- 最新价
  price_date     TEXT,
  mcap           REAL,                           -- 总市值（亿元）
  pe_ttm         REAL,
  pb             REAL,
  my_view        TEXT,                           -- 我的观点（人工维护）
  source_id      INTEGER REFERENCES sources(id),
  evidence_level TEXT NOT NULL DEFAULT 'fact',   -- fact 事实 / rumor 传闻 / inference AI 推断
  confidence     REAL NOT NULL DEFAULT 0.9,      -- 0~1
  review_status  TEXT NOT NULL DEFAULT 'pending',-- pending 待审 / approved 已审 / rejected 驳回
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  ext            TEXT                            -- JSONB 等价：扩展字段
);
CREATE INDEX IF NOT EXISTS idx_stocks_name ON stocks(name);
CREATE INDEX IF NOT EXISTS idx_stocks_pinyin ON stocks(pinyin);
CREATE INDEX IF NOT EXISTS idx_stocks_industry ON stocks(industry);
CREATE INDEX IF NOT EXISTS idx_stocks_status ON stocks(status);

-- ---------------------------------------------------------------------
-- 3. 概念 / 题材 / 行业 / 产业链 / 技术 / 政策
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS concepts (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  name           TEXT NOT NULL UNIQUE,
  alias          TEXT,                           -- 别名，逗号分隔
  keywords       TEXT,                           -- 关键词，逗号分隔（检索用）
  category       TEXT NOT NULL DEFAULT '概念',   -- 概念/题材/行业/产业链/技术/政策/其他
  definition     TEXT,                           -- 定义
  chain_note     TEXT,                           -- 产业链位置说明
  heat           INTEGER NOT NULL DEFAULT 0,     -- 热度 0~100
  source_id      INTEGER REFERENCES sources(id),
  evidence_level TEXT NOT NULL DEFAULT 'fact',
  confidence     REAL NOT NULL DEFAULT 0.9,
  review_status  TEXT NOT NULL DEFAULT 'pending',
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  ext            TEXT
);
CREATE INDEX IF NOT EXISTS idx_concepts_category ON concepts(category);
CREATE INDEX IF NOT EXISTS idx_concepts_heat ON concepts(heat DESC);

-- 概念之间的关系（相关 / 包含 / 上游 / 下游 / 替代）
CREATE TABLE IF NOT EXISTS concept_relations (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  cid_a      INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
  cid_b      INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
  relation   TEXT NOT NULL DEFAULT '相关',
  note       TEXT,
  source_id  INTEGER REFERENCES sources(id),
  confidence REAL NOT NULL DEFAULT 0.7,
  valid_from TEXT,
  valid_to   TEXT,
  created_at TEXT NOT NULL,
  UNIQUE (cid_a, cid_b, relation)
);
CREATE INDEX IF NOT EXISTS idx_crel_a ON concept_relations(cid_a);
CREATE INDEX IF NOT EXISTS idx_crel_b ON concept_relations(cid_b);

-- ---------------------------------------------------------------------
-- 4. 股票 ↔ 概念（多对多 + 依据 + 强度 + 可信度 + 有效时间）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stock_concepts (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  code           TEXT NOT NULL REFERENCES stocks(code) ON DELETE CASCADE,
  cid            INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
  strength       TEXT NOT NULL DEFAULT '相关',   -- 核心 / 相关 / 边缘
  basis          TEXT,                           -- 关联依据（为什么这只票属于这个概念）
  evidence_level TEXT NOT NULL DEFAULT 'fact',   -- fact / rumor / inference
  confidence     REAL NOT NULL DEFAULT 0.8,
  source_id      INTEGER REFERENCES sources(id),
  valid_from     TEXT,
  valid_to       TEXT,                           -- 失效时间（为空表示有效）
  is_active      INTEGER NOT NULL DEFAULT 1,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  UNIQUE (code, cid)
);
CREATE INDEX IF NOT EXISTS idx_sc_code ON stock_concepts(code);
CREATE INDEX IF NOT EXISTS idx_sc_cid ON stock_concepts(cid);
CREATE INDEX IF NOT EXISTS idx_sc_active ON stock_concepts(is_active, strength);
CREATE INDEX IF NOT EXISTS idx_sc_created ON stock_concepts(created_at);

-- 关联历史版本（关联强度/依据/有效性变化时留档）
CREATE TABLE IF NOT EXISTS stock_concept_history (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  link_id        INTEGER NOT NULL,
  code           TEXT NOT NULL,
  cid            INTEGER NOT NULL,
  strength       TEXT,
  basis          TEXT,
  evidence_level TEXT,
  confidence     REAL,
  source_id      INTEGER,
  valid_from     TEXT,
  valid_to       TEXT,
  changed_at     TEXT NOT NULL,
  change_type    TEXT NOT NULL,                  -- create / update / invalidate / restore
  reason         TEXT
);
CREATE INDEX IF NOT EXISTS idx_sch_code ON stock_concept_history(code, changed_at);
CREATE INDEX IF NOT EXISTS idx_sch_cid ON stock_concept_history(cid, changed_at);

-- ---------------------------------------------------------------------
-- 5. 行业与产业链
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS industries (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  name       TEXT NOT NULL UNIQUE,
  parent_id  INTEGER REFERENCES industries(id),
  level      INTEGER NOT NULL DEFAULT 1,         -- 1 一级 2 二级 3 三级
  definition TEXT,
  source_id  INTEGER REFERENCES sources(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_industries_parent ON industries(parent_id);

CREATE TABLE IF NOT EXISTS stock_industries (
  code         TEXT NOT NULL REFERENCES stocks(code) ON DELETE CASCADE,
  iid          INTEGER NOT NULL REFERENCES industries(id) ON DELETE CASCADE,
  role         TEXT,                             -- 上游 / 中游 / 下游 / 龙头
  revenue_share REAL,                            -- 该行业收入占比 0~1
  note         TEXT,
  source_id    INTEGER REFERENCES sources(id),
  confidence   REAL NOT NULL DEFAULT 0.8,
  created_at   TEXT NOT NULL,
  PRIMARY KEY (code, iid)
);
CREATE INDEX IF NOT EXISTS idx_si_iid ON stock_industries(iid);

-- 产业链业务关系：节点可以是行业或股票
CREATE TABLE IF NOT EXISTS industry_chain (
  id              INTEGER PRIMARY KEY AUTOINCREMENT,
  up_type         TEXT NOT NULL,                 -- industry / stock
  up_id           TEXT NOT NULL,
  down_type       TEXT NOT NULL,
  down_id         TEXT NOT NULL,
  relation        TEXT NOT NULL DEFAULT '供应',  -- 供应 / 配套 / 需求 / 竞争 / 合作 / 持股
  business_note   TEXT,                          -- 具体业务关系
  source_id       INTEGER REFERENCES sources(id),
  evidence_level  TEXT NOT NULL DEFAULT 'fact',
  confidence      REAL NOT NULL DEFAULT 0.7,
  valid_from      TEXT,
  valid_to        TEXT,
  created_at      TEXT NOT NULL,
  updated_at      TEXT NOT NULL,
  UNIQUE (up_type, up_id, down_type, down_id, relation)
);
CREATE INDEX IF NOT EXISTS idx_chain_up ON industry_chain(up_type, up_id);
CREATE INDEX IF NOT EXISTS idx_chain_down ON industry_chain(down_type, down_id);

-- ---------------------------------------------------------------------
-- 6. 公司业务信息（主营 / 产品 / 客户 / 供应商 / 技术 / 产能 / 渠道）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS company_business (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  code           TEXT NOT NULL REFERENCES stocks(code) ON DELETE CASCADE,
  kind           TEXT NOT NULL DEFAULT '主营',   -- 主营/产品/客户/供应商/技术/产能/渠道/子公司
  name           TEXT NOT NULL,                  -- 业务或产品名称
  detail         TEXT,
  revenue_share  REAL,                           -- 收入占比 0~1
  share_period   TEXT,                           -- 占比对应报告期
  source_id      INTEGER REFERENCES sources(id),
  evidence_level TEXT NOT NULL DEFAULT 'fact',
  confidence     REAL NOT NULL DEFAULT 0.8,
  fingerprint    TEXT UNIQUE,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_biz_code ON company_business(code, kind);

-- ---------------------------------------------------------------------
-- 7. 财务数据（报告期 + 披露日期）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS financials (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  code           TEXT NOT NULL REFERENCES stocks(code) ON DELETE CASCADE,
  statement      TEXT NOT NULL DEFAULT '主要指标', -- 利润表/资产负债表/现金流量表/主要指标
  item           TEXT NOT NULL,                  -- 营业收入 / 归母净利润 / 经营现金流 / 资产负债率 ...
  period         TEXT NOT NULL,                  -- 2026Q3 / 2026H1 / 2025FY
  period_end     TEXT,                           -- 2026-09-30
  disclose_date  TEXT,                           -- 披露日期
  value          REAL,
  value_text     TEXT,
  unit           TEXT,                           -- 亿元 / % / 元
  yoy            REAL,                           -- 同比 %
  source_id      INTEGER REFERENCES sources(id),
  evidence_level TEXT NOT NULL DEFAULT 'fact',
  confidence     REAL NOT NULL DEFAULT 0.9,
  fingerprint    TEXT UNIQUE,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_fin_code ON financials(code, item, period);
CREATE INDEX IF NOT EXISTS idx_fin_disclose ON financials(disclose_date);

-- 通用指标（估值 / 经营 / 订单 / 产能 / 股东等）
CREATE TABLE IF NOT EXISTS metrics (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  code           TEXT NOT NULL REFERENCES stocks(code) ON DELETE CASCADE,
  category       TEXT NOT NULL DEFAULT '财务',   -- 财务/估值/经营/订单/产能/股东/其他
  name           TEXT NOT NULL,
  value          REAL,
  value_text     TEXT,
  unit           TEXT,
  period         TEXT,
  date           TEXT,
  source_id      INTEGER REFERENCES sources(id),
  evidence_level TEXT NOT NULL DEFAULT 'fact',
  confidence     REAL NOT NULL DEFAULT 0.8,
  fingerprint    TEXT UNIQUE,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_metrics_code ON metrics(code, category, name);
CREATE INDEX IF NOT EXISTS idx_metrics_date ON metrics(date);

-- ---------------------------------------------------------------------
-- 8. 新闻 / 公告 / 资料
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS notes (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  date           TEXT,                           -- 发布时间
  type           TEXT NOT NULL DEFAULT '其他',   -- 研报/新闻/公告/调研/数据/观点/政策/其他
  title          TEXT NOT NULL,
  content        TEXT,
  summary        TEXT,
  source_id      INTEGER REFERENCES sources(id),
  source_name    TEXT,                           -- 来源名称冗余，便于展示
  url            TEXT,
  importance     INTEGER NOT NULL DEFAULT 3,     -- 1~5
  batch_id       INTEGER REFERENCES batches(id),
  fingerprint    TEXT UNIQUE,
  evidence_level TEXT NOT NULL DEFAULT 'fact',
  confidence     REAL NOT NULL DEFAULT 0.8,
  review_status  TEXT NOT NULL DEFAULT 'pending',
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_notes_date ON notes(date DESC);
CREATE INDEX IF NOT EXISTS idx_notes_type ON notes(type);
CREATE INDEX IF NOT EXISTS idx_notes_batch ON notes(batch_id);

CREATE TABLE IF NOT EXISTS note_stocks (
  nid  INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  code TEXT NOT NULL,
  PRIMARY KEY (nid, code)
);
CREATE INDEX IF NOT EXISTS idx_ns_code ON note_stocks(code);

CREATE TABLE IF NOT EXISTS note_concepts (
  nid INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  cid INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
  PRIMARY KEY (nid, cid)
);
CREATE INDEX IF NOT EXISTS idx_nc_cid ON note_concepts(cid);

-- ---------------------------------------------------------------------
-- 9. 股票事件（政策 / 订单 / 并购 / 业绩 / 技术突破 ...）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS events (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  date           TEXT,
  title          TEXT NOT NULL,
  desc           TEXT,
  kind           TEXT NOT NULL DEFAULT '其他',   -- 业绩/政策/订单/产能/重组/事故/人事/产品/技术/其他
  impact         TEXT NOT NULL DEFAULT '中性',   -- 利好 / 利空 / 中性
  source_id      INTEGER REFERENCES sources(id),
  url            TEXT,
  fingerprint    TEXT UNIQUE,
  evidence_level TEXT NOT NULL DEFAULT 'fact',
  confidence     REAL NOT NULL DEFAULT 0.8,
  review_status  TEXT NOT NULL DEFAULT 'pending',
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_date ON events(date DESC);
CREATE INDEX IF NOT EXISTS idx_events_kind ON events(kind);

CREATE TABLE IF NOT EXISTS event_stocks (
  eid  INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  code TEXT NOT NULL,
  PRIMARY KEY (eid, code)
);
CREATE INDEX IF NOT EXISTS idx_es_code ON event_stocks(code);

CREATE TABLE IF NOT EXISTS event_concepts (
  eid INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  cid INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
  PRIMARY KEY (eid, cid)
);
CREATE INDEX IF NOT EXISTS idx_ec_cid ON event_concepts(cid);

-- ---------------------------------------------------------------------
-- 10. 机构研报 / 机构观点
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS reports (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  date           TEXT,
  org            TEXT,                           -- 机构
  title          TEXT NOT NULL,
  rating         TEXT,                           -- 买入 / 增持 / 中性 / 减持
  target_price   REAL,
  summary        TEXT,
  url            TEXT,
  source_id      INTEGER REFERENCES sources(id),
  fingerprint    TEXT UNIQUE,
  evidence_level TEXT NOT NULL DEFAULT 'fact',
  confidence     REAL NOT NULL DEFAULT 0.8,
  review_status  TEXT NOT NULL DEFAULT 'pending',
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reports_date ON reports(date DESC);
CREATE INDEX IF NOT EXISTS idx_reports_org ON reports(org);

CREATE TABLE IF NOT EXISTS report_stocks (
  rid  INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
  code TEXT NOT NULL,
  PRIMARY KEY (rid, code)
);
CREATE INDEX IF NOT EXISTS idx_rs_code ON report_stocks(code);

CREATE TABLE IF NOT EXISTS report_concepts (
  rid INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
  cid INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
  PRIMARY KEY (rid, cid)
);
CREATE INDEX IF NOT EXISTS idx_rc_cid ON report_concepts(cid);

-- ---------------------------------------------------------------------
-- 11. 研究观点（投资逻辑 / 核心判断 / 风险 / 催化）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS views (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  code           TEXT REFERENCES stocks(code) ON DELETE CASCADE,
  cid            INTEGER REFERENCES concepts(id) ON DELETE CASCADE,
  kind           TEXT NOT NULL DEFAULT '逻辑',   -- 逻辑 / 判断 / 风险 / 催化 / 结论
  title          TEXT,
  content        TEXT NOT NULL,
  stance         TEXT NOT NULL DEFAULT '中性',   -- 看多 / 看空 / 中性
  author         TEXT NOT NULL DEFAULT '我',     -- 我 / AI / 机构名
  confidence     REAL NOT NULL DEFAULT 0.7,
  model_version  TEXT,                           -- AI 生成时记录模型版本
  source_id      INTEGER REFERENCES sources(id),
  valid_from     TEXT,
  valid_to       TEXT,                           -- 观点被推翻时写入失效时间
  is_current     INTEGER NOT NULL DEFAULT 1,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_views_code ON views(code, is_current);
CREATE INDEX IF NOT EXISTS idx_views_cid ON views(cid, is_current);

-- ---------------------------------------------------------------------
-- 12. 股票之间的关联关系（上下游 / 竞争 / 合作 / 持股）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS stock_relations (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  code_a         TEXT NOT NULL REFERENCES stocks(code) ON DELETE CASCADE,
  code_b         TEXT NOT NULL REFERENCES stocks(code) ON DELETE CASCADE,
  relation       TEXT NOT NULL,                  -- 上下游 / 竞争 / 合作 / 持股 / 客户 / 供应商 / 同实控人
  detail         TEXT,
  stake_pct      REAL,                           -- 持股比例 %
  source_id      INTEGER REFERENCES sources(id),
  evidence_level TEXT NOT NULL DEFAULT 'fact',
  confidence     REAL NOT NULL DEFAULT 0.7,
  valid_from     TEXT,
  valid_to       TEXT,
  created_at     TEXT NOT NULL,
  updated_at     TEXT NOT NULL,
  UNIQUE (code_a, code_b, relation)
);
CREATE INDEX IF NOT EXISTS idx_srel_a ON stock_relations(code_a);
CREATE INDEX IF NOT EXISTS idx_srel_b ON stock_relations(code_b);

-- ---------------------------------------------------------------------
-- 13. AI 分析记录（结论 / 置信度 / 模型版本 / 证据引用）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ai_analyses (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  target_type    TEXT NOT NULL,                  -- stock / concept / market
  target_id      TEXT NOT NULL,
  question       TEXT,
  conclusion     TEXT NOT NULL,
  confidence     REAL NOT NULL DEFAULT 0.6,
  model_version  TEXT,
  prompt_version TEXT,
  evidence_refs  TEXT,                           -- JSON：引用的来源 id / 记录 id
  is_current     INTEGER NOT NULL DEFAULT 1,
  created_at     TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_ai_target ON ai_analyses(target_type, target_id, is_current);

-- ---------------------------------------------------------------------
-- 14. 标签与关键词（多维度分类检索）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS tags (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  name       TEXT NOT NULL UNIQUE,
  kind       TEXT NOT NULL DEFAULT '标签',       -- 标签 / 关键词
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS entity_tags (
  tag_id      INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  entity_type TEXT NOT NULL,                     -- stock / concept / note / event / report / view
  entity_id   TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  PRIMARY KEY (tag_id, entity_type, entity_id)
);
CREATE INDEX IF NOT EXISTS idx_et_entity ON entity_tags(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_et_tag ON entity_tags(tag_id);

-- ---------------------------------------------------------------------
-- 15. 历史变更记录（新增 / 修改 / 失效 / 修正 / 删除）
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS changelog (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  ts          TEXT NOT NULL,
  entity_type TEXT NOT NULL,
  entity_id   TEXT NOT NULL,
  action      TEXT NOT NULL,                     -- create / update / invalidate / correct / delete
  field       TEXT,
  old_value   TEXT,
  new_value   TEXT,
  reason      TEXT,
  actor       TEXT NOT NULL DEFAULT 'ai',        -- ai / user / sync
  batch_id    INTEGER,
  source_id   INTEGER
);
CREATE INDEX IF NOT EXISTS idx_chg_ts ON changelog(ts DESC);
CREATE INDEX IF NOT EXISTS idx_chg_entity ON changelog(entity_type, entity_id, ts DESC);

-- ---------------------------------------------------------------------
-- 16. 入库批次 / 去重记录 / 冲突待处理
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS batches (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  date       TEXT,
  summary    TEXT,
  raw_text   TEXT,                               -- 原始资料（可留空）
  counts     TEXT,                               -- JSON：本批各实体数量
  status     TEXT NOT NULL DEFAULT 'ok',         -- ok / partial / failed
  error      TEXT,
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_batches_date ON batches(date DESC);

CREATE TABLE IF NOT EXISTS dedup_log (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  ts             TEXT NOT NULL,
  entity_type    TEXT NOT NULL,
  fingerprint    TEXT,
  incoming_title TEXT,
  action         TEXT NOT NULL,                  -- merged / skipped / conflict
  detail         TEXT,
  batch_id       INTEGER
);
CREATE INDEX IF NOT EXISTS idx_dedup_ts ON dedup_log(ts DESC);

CREATE TABLE IF NOT EXISTS conflicts (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  entity_type TEXT NOT NULL,
  entity_id   TEXT NOT NULL,
  field       TEXT NOT NULL,
  value_a     TEXT, source_a INTEGER,
  value_b     TEXT, source_b INTEGER,
  status      TEXT NOT NULL DEFAULT 'open',      -- open / resolved
  resolution  TEXT,
  created_at  TEXT NOT NULL,
  resolved_at TEXT
);
CREATE INDEX IF NOT EXISTS idx_conflicts_status ON conflicts(status, created_at DESC);

-- ---------------------------------------------------------------------
-- 17. 全文检索（FTS5 trigram，适配中文子串匹配）
-- ---------------------------------------------------------------------
CREATE VIRTUAL TABLE IF NOT EXISTS notes_fts USING fts5(
  title, summary, content, source_name, content='notes', content_rowid='id', tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS notes_ai AFTER INSERT ON notes BEGIN
  INSERT INTO notes_fts(rowid, title, summary, content, source_name)
  VALUES (new.id, new.title, new.summary, new.content, new.source_name);
END;
CREATE TRIGGER IF NOT EXISTS notes_ad AFTER DELETE ON notes BEGIN
  INSERT INTO notes_fts(notes_fts, rowid, title, summary, content, source_name)
  VALUES ('delete', old.id, old.title, old.summary, old.content, old.source_name);
END;
CREATE TRIGGER IF NOT EXISTS notes_au AFTER UPDATE ON notes BEGIN
  INSERT INTO notes_fts(notes_fts, rowid, title, summary, content, source_name)
  VALUES ('delete', old.id, old.title, old.summary, old.content, old.source_name);
  INSERT INTO notes_fts(rowid, title, summary, content, source_name)
  VALUES (new.id, new.title, new.summary, new.content, new.source_name);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS events_fts USING fts5(
  title, desc, content='events', content_rowid='id', tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS events_ai AFTER INSERT ON events BEGIN
  INSERT INTO events_fts(rowid, title, desc) VALUES (new.id, new.title, new.desc);
END;
CREATE TRIGGER IF NOT EXISTS events_ad AFTER DELETE ON events BEGIN
  INSERT INTO events_fts(events_fts, rowid, title, desc) VALUES ('delete', old.id, old.title, old.desc);
END;
CREATE TRIGGER IF NOT EXISTS events_au AFTER UPDATE ON events BEGIN
  INSERT INTO events_fts(events_fts, rowid, title, desc) VALUES ('delete', old.id, old.title, old.desc);
  INSERT INTO events_fts(rowid, title, desc) VALUES (new.id, new.title, new.desc);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS reports_fts USING fts5(
  title, org, summary, content='reports', content_rowid='id', tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS reports_ai AFTER INSERT ON reports BEGIN
  INSERT INTO reports_fts(rowid, title, org, summary) VALUES (new.id, new.title, new.org, new.summary);
END;
CREATE TRIGGER IF NOT EXISTS reports_ad AFTER DELETE ON reports BEGIN
  INSERT INTO reports_fts(reports_fts, rowid, title, org, summary)
  VALUES ('delete', old.id, old.title, old.org, old.summary);
END;
CREATE TRIGGER IF NOT EXISTS reports_au AFTER UPDATE ON reports BEGIN
  INSERT INTO reports_fts(reports_fts, rowid, title, org, summary)
  VALUES ('delete', old.id, old.title, old.org, old.summary);
  INSERT INTO reports_fts(rowid, title, org, summary) VALUES (new.id, new.title, new.org, new.summary);
END;

CREATE VIRTUAL TABLE IF NOT EXISTS views_fts USING fts5(
  title, content, content='views', content_rowid='id', tokenize='trigram');
CREATE TRIGGER IF NOT EXISTS views_ai AFTER INSERT ON views BEGIN
  INSERT INTO views_fts(rowid, title, content) VALUES (new.id, new.title, new.content);
END;
CREATE TRIGGER IF NOT EXISTS views_ad AFTER DELETE ON views BEGIN
  INSERT INTO views_fts(views_fts, rowid, title, content) VALUES ('delete', old.id, old.title, old.content);
END;
CREATE TRIGGER IF NOT EXISTS views_au AFTER UPDATE ON views BEGIN
  INSERT INTO views_fts(views_fts, rowid, title, content) VALUES ('delete', old.id, old.title, old.content);
  INSERT INTO views_fts(rowid, title, content) VALUES (new.id, new.title, new.content);
END;

-- 便捷视图：当前有效的股票-概念关联
CREATE VIEW IF NOT EXISTS v_stock_concepts AS
SELECT sc.code, s.name AS stock_name, sc.cid, c.name AS concept_name, c.category,
       sc.strength, sc.basis, sc.evidence_level, sc.confidence, sc.valid_from, sc.valid_to,
       sc.source_id, sc.updated_at
FROM stock_concepts sc
JOIN stocks s ON s.code = sc.code
JOIN concepts c ON c.id = sc.cid
WHERE sc.is_active = 1;

-- 便捷视图：资料-股票-概念 汇总（用于「资料 → 公司 → 股票 → 概念」链路检索）
CREATE VIEW IF NOT EXISTS v_note_links AS
SELECT n.id AS note_id, n.date, n.type, n.title, ns.code, nc.cid
FROM notes n
LEFT JOIN note_stocks ns ON ns.nid = n.id
LEFT JOIN note_concepts nc ON nc.nid = n.id;

-- ---------------------------------------------------------------------
-- 18. 补充索引（架构自查后追加 · 2026-12-08）
--     目的：按来源筛选（source_id）是高频操作，原先只在业务列建索引，
--     外键列 source_id 无索引会导致「某来源被哪些记录引用」全表扫描。
-- ---------------------------------------------------------------------
CREATE INDEX IF NOT EXISTS idx_stocks_source       ON stocks(source_id);
CREATE INDEX IF NOT EXISTS idx_concepts_source     ON concepts(source_id);
CREATE INDEX IF NOT EXISTS idx_crel_source         ON concept_relations(source_id);
CREATE INDEX IF NOT EXISTS idx_sc_source           ON stock_concepts(source_id);
CREATE INDEX IF NOT EXISTS idx_si_source           ON stock_industries(source_id);
CREATE INDEX IF NOT EXISTS idx_chain_source        ON industry_chain(source_id);
CREATE INDEX IF NOT EXISTS idx_industries_source   ON industries(source_id);
CREATE INDEX IF NOT EXISTS idx_biz_source          ON company_business(source_id);
CREATE INDEX IF NOT EXISTS idx_fin_source          ON financials(source_id);
CREATE INDEX IF NOT EXISTS idx_metrics_source      ON metrics(source_id);
CREATE INDEX IF NOT EXISTS idx_notes_source        ON notes(source_id);
CREATE INDEX IF NOT EXISTS idx_events_source       ON events(source_id);
CREATE INDEX IF NOT EXISTS idx_reports_source      ON reports(source_id);
CREATE INDEX IF NOT EXISTS idx_views_source        ON views(source_id);
CREATE INDEX IF NOT EXISTS idx_srel_source         ON stock_relations(source_id);

-- 核实状态 + 时间 的复合索引（待核实清单、审核队列）
CREATE INDEX IF NOT EXISTS idx_notes_review        ON notes(review_status, date DESC);
CREATE INDEX IF NOT EXISTS idx_events_review       ON events(review_status, date DESC);
CREATE INDEX IF NOT EXISTS idx_reports_review      ON reports(review_status, date DESC);
CREATE INDEX IF NOT EXISTS idx_stocks_review       ON stocks(review_status);
CREATE INDEX IF NOT EXISTS idx_concepts_review     ON concepts(review_status);

-- 资料按类型 + 时间筛选
CREATE INDEX IF NOT EXISTS idx_events_kind         ON events(kind, date DESC);
CREATE INDEX IF NOT EXISTS idx_reports_org         ON reports(org, date DESC);
