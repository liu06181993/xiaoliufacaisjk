-- 基线全量结构（schema 14，对应 v9.7.261212 以前的库）
-- 由 backup/stock-20261213-105935-pre-p3b-migrate.db 的 sqlite_master 导出，供新装从 0 起建库。
-- 生成方式：python3 tools/db_migrate.py dump-base（禁止手改；结构变更走新版本脚本）。

CREATE TABLE ai_analyses (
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

CREATE TABLE alerts (
      id INTEGER PRIMARY KEY AUTOINCREMENT,
      note_id INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
      kind TEXT NOT NULL, level TEXT NOT NULL DEFAULT '中',
      code TEXT, name TEXT NOT NULL, label TEXT, detail TEXT,
      event_date TEXT, expire_at TEXT, source_id INTEGER,
      fingerprint TEXT UNIQUE, created_at TEXT NOT NULL);

CREATE TABLE bar_cache(
        code text primary key, period text, src text, fetched_at text, n integer, bars text);

CREATE TABLE batches (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  date       TEXT,
  summary    TEXT,
  raw_text   TEXT,                               -- 原始资料（可留空）
  counts     TEXT,                               -- JSON：本批各实体数量
  status     TEXT NOT NULL DEFAULT 'ok',         -- ok / partial / failed
  error      TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE changelog (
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

CREATE TABLE company_business (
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

CREATE TABLE concept_relations (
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

CREATE TABLE concepts (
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
, core_rule TEXT, rally_start TEXT, rally_end TEXT, rally_gain REAL, rally_days INTEGER, rally_active INTEGER, rally_ended_days_ago INTEGER, rally_ma20_ok INTEGER, core_computed_at TEXT);

CREATE TABLE conflicts (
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

CREATE TABLE core_runs(
        id integer primary key autoincrement, run_date text not null, rule text not null,
        concepts_total integer, rally_active integer, rally_historical integer, rally_none integer,
        core_total integer, overlap_old integer, old_total integer,
        excluded_adj integer, excluded_short integer, excluded_dirty integer, errors integer,
        elapsed_sec real, report_path text, created_at text default current_timestamp);

CREATE TABLE crawler_runs (
         id         INTEGER PRIMARY KEY AUTOINCREMENT,
         started_at TEXT NOT NULL,
         ended_at   TEXT,
         adapter    TEXT NOT NULL,                 -- tencent_quote / eastmoney_lhb / csindex …
         target     TEXT,                          -- quotes_daily / lhb / index_daily
         trade_date TEXT,
         fetched    INTEGER NOT NULL DEFAULT 0,
         parsed     INTEGER NOT NULL DEFAULT 0,
         inserted   INTEGER NOT NULL DEFAULT 0,
         failed     INTEGER NOT NULL DEFAULT 0,
         status     TEXT NOT NULL DEFAULT 'running', -- ok / partial / failed
         error      TEXT
       , deleted INTEGER NOT NULL DEFAULT 0);

CREATE TABLE dedup_log (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  ts             TEXT NOT NULL,
  entity_type    TEXT NOT NULL,
  fingerprint    TEXT,
  incoming_title TEXT,
  action         TEXT NOT NULL,                  -- merged / skipped / conflict
  detail         TEXT,
  batch_id       INTEGER
);

CREATE TABLE entity_tags (
  tag_id      INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  entity_type TEXT NOT NULL,                     -- stock / concept / note / event / report / view
  entity_id   TEXT NOT NULL,
  created_at  TEXT NOT NULL,
  PRIMARY KEY (tag_id, entity_type, entity_id)
);

CREATE TABLE event_concepts (
  eid INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  cid INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
  PRIMARY KEY (eid, cid)
);

CREATE TABLE event_stocks (
  eid  INTEGER NOT NULL REFERENCES events(id) ON DELETE CASCADE,
  code TEXT NOT NULL,
  PRIMARY KEY (eid, code)
);

CREATE TABLE events (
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

CREATE VIRTUAL TABLE events_fts USING fts5(
  title, desc, content='events', content_rowid='id', tokenize='trigram');

CREATE TABLE 'events_fts_config'(k PRIMARY KEY, v) WITHOUT ROWID;

CREATE TABLE 'events_fts_data'(id INTEGER PRIMARY KEY, block BLOB);

CREATE TABLE 'events_fts_docsize'(id INTEGER PRIMARY KEY, sz BLOB);

CREATE TABLE 'events_fts_idx'(segid, term, pgno, PRIMARY KEY(segid, term)) WITHOUT ROWID;

CREATE TABLE excerpt_concepts (
  xid INTEGER NOT NULL REFERENCES excerpts(id) ON DELETE CASCADE,
  cid INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
  PRIMARY KEY (xid, cid)
);

CREATE TABLE excerpt_stocks (
  xid  INTEGER NOT NULL REFERENCES excerpts(id) ON DELETE CASCADE,
  code TEXT NOT NULL,
  PRIMARY KEY (xid, code)
);

CREATE TABLE excerpts (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  nid         INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  seq         INTEGER NOT NULL,                  -- 段落在该资料内的序号
  text        TEXT NOT NULL,                     -- 原文片段，逐字照录，不改写
  char_start  INTEGER NOT NULL,                  -- 在 notes.content 中的起始字符偏移
  char_end    INTEGER NOT NULL,                  -- 结束偏移（不含）
  kind        TEXT NOT NULL DEFAULT '资料摘录',   -- 段落 / 要点 / 表格行
  fingerprint TEXT UNIQUE,                       -- 去重：nid + 片段哈希
  created_at  TEXT NOT NULL,
  updated_at  TEXT NOT NULL
);

CREATE TABLE financials (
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

CREATE TABLE index_daily (
         date       TEXT NOT NULL,                -- 交易日 YYYY-MM-DD
         code       TEXT NOT NULL,                -- 000001.SH / 399001.SZ / 399006.SZ / 000688.SH …
         name       TEXT,
         open       REAL,
         high       REAL,
         low        REAL,
         close      REAL,
         volume     REAL,                         -- 手（各源口径不同，按 source 说明）
         amount     REAL,                         -- 元
         pct_chg    REAL,                         -- 涨跌幅 %
         source_id  INTEGER REFERENCES sources(id),
         fetched_at TEXT,
         verified   INTEGER NOT NULL DEFAULT 0,   -- 1=两源交叉校验通过
         PRIMARY KEY (date, code)
       );

CREATE TABLE industries (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  name       TEXT NOT NULL UNIQUE,
  parent_id  INTEGER REFERENCES industries(id),
  level      INTEGER NOT NULL DEFAULT 1,         -- 1 一级 2 二级 3 三级
  definition TEXT,
  source_id  INTEGER REFERENCES sources(id),
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
, code TEXT, taxonomy TEXT DEFAULT 'SW2021');

CREATE TABLE industries_legacy_em(
  id INT,
  name TEXT,
  parent_id INT,
  level INT,
  definition TEXT,
  source_id INT,
  created_at TEXT,
  updated_at TEXT
);

CREATE TABLE industry_chain (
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

CREATE TABLE industry_index_map(
            node_code TEXT PRIMARY KEY, node_name TEXT, level INTEGER,
            index_code TEXT, index_name TEXT, source TEXT, updated_at TEXT);

CREATE TABLE lhb (
         date          TEXT NOT NULL,
         code          TEXT NOT NULL,
         name          TEXT,
         reason        TEXT NOT NULL DEFAULT '',   -- 上榜原因（原样保留源文本）
         buy_amt       REAL,                       -- 龙虎榜买入额（元）
         sell_amt      REAL,
         net_amt       REAL,
         buy_seats_json  TEXT,                     -- [{"name":…,"amt":…,"side":"buy"}]
         sell_seats_json TEXT,
         pct_chg       REAL,
         turnover      REAL,
         source_id     INTEGER REFERENCES sources(id),
         fetched_at    TEXT,
         verified      INTEGER NOT NULL DEFAULT 0,
         PRIMARY KEY (date, code, reason)
       );

CREATE TABLE meta (
  k TEXT PRIMARY KEY,
  v TEXT
);

CREATE TABLE metrics (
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

CREATE TABLE note_concepts (
  nid INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  cid INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
  PRIMARY KEY (nid, cid)
);

CREATE TABLE note_stocks (
  nid  INTEGER NOT NULL REFERENCES notes(id) ON DELETE CASCADE,
  code TEXT NOT NULL,
  PRIMARY KEY (nid, code)
);

CREATE TABLE notes (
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
, expire_at TEXT);

CREATE VIRTUAL TABLE notes_fts USING fts5(
  title, summary, content, source_name, content='notes', content_rowid='id', tokenize='trigram');

CREATE TABLE 'notes_fts_config'(k PRIMARY KEY, v) WITHOUT ROWID;

CREATE TABLE 'notes_fts_data'(id INTEGER PRIMARY KEY, block BLOB);

CREATE TABLE 'notes_fts_docsize'(id INTEGER PRIMARY KEY, sz BLOB);

CREATE TABLE 'notes_fts_idx'(segid, term, pgno, PRIMARY KEY(segid, term)) WITHOUT ROWID;

CREATE TABLE quotes_daily (
         date           TEXT NOT NULL,
         code           TEXT NOT NULL,
         open           REAL,
         high           REAL,
         low            REAL,
         close          REAL,
         volume         REAL,                     -- 手
         amount         REAL,                     -- 元
         turnover       REAL,                     -- 换手率 %
         pct_chg        REAL,                     -- 收盘涨跌幅 %
         pe_ttm         REAL,                     -- 市盈率（TTM，口径见 sources.note）
         dividend_yield REAL,                     -- 股息率 %
         source_id      INTEGER REFERENCES sources(id),
         fetched_at     TEXT,
         verified       INTEGER NOT NULL DEFAULT 0, total_mv REAL, float_mv REAL, mv_source TEXT, pe_ttm_raw REAL, pe_flag TEXT,
         PRIMARY KEY (date, code)
       );

CREATE TABLE rec_evidence (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id         INTEGER NOT NULL REFERENCES rec_items(id) ON DELETE CASCADE,
        stance          TEXT NOT NULL DEFAULT 'support',
        claim           TEXT,
        source_id       INTEGER REFERENCES sources(id),
        url             TEXT,
        publisher       TEXT,
        publish_date    TEXT,
        locator         TEXT,
        excerpt         TEXT,
        evidence_level  TEXT NOT NULL DEFAULT 'fact',
        credibility     TEXT NOT NULL DEFAULT 'B',
        review_status   TEXT NOT NULL DEFAULT 'pending',
        created_at      TEXT NOT NULL
    );

CREATE TABLE rec_items (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id          INTEGER NOT NULL REFERENCES rec_runs(id) ON DELETE CASCADE,
        kind            TEXT NOT NULL,
        ref_type        TEXT,
        ref_id          TEXT,
        name            TEXT,
        score_total     REAL,
        score_json      TEXT,
        coverage        REAL,
        missing_dims    TEXT,
        confidence      REAL,
        review_status   TEXT NOT NULL DEFAULT 'pending',
        status          TEXT NOT NULL DEFAULT 'candidate',
        thesis          TEXT,
        catalyst        TEXT,
        linkage         TEXT,
        fundamentals    TEXT,
        risks           TEXT,
        invalidation    TEXT,
        watch_indicators TEXT,
        wait_condition  TEXT,
        risk_reason     TEXT,
        related_json    TEXT,
        version         INTEGER NOT NULL DEFAULT 1,
        supersedes_id   INTEGER REFERENCES rec_items(id),
        is_current      INTEGER NOT NULL DEFAULT 1,
        created_at      TEXT NOT NULL
    );

CREATE TABLE rec_runs (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        run_date        TEXT NOT NULL,
        version         INTEGER NOT NULL DEFAULT 1,
        scoring_version TEXT NOT NULL,
        config_hash     TEXT,
        weights_json    TEXT NOT NULL,
        data_cutoff     TEXT,
        market_state    TEXT,
        risk_level      TEXT,
        market_env_json TEXT,
        data_quality_json TEXT,
        trends_json     TEXT,
        status          TEXT NOT NULL DEFAULT 'ok',
        summary         TEXT,
        batch_id        INTEGER REFERENCES batches(id),
        created_at      TEXT NOT NULL,
        UNIQUE (run_date, version)
    );

CREATE TABLE rec_tracking (
        id              INTEGER PRIMARY KEY AUTOINCREMENT,
        item_id         INTEGER NOT NULL REFERENCES rec_items(id) ON DELETE CASCADE,
        as_of_date      TEXT NOT NULL,
        horizon_days    INTEGER NOT NULL,
        ret_abs         REAL,
        ret_rel         REAL,
        max_drawdown    REAL,
        logic_status    TEXT,
        fail_reason     TEXT,
        data_quality    TEXT,
        score_reasonable TEXT,
        source_id       INTEGER REFERENCES sources(id),
        created_at      TEXT NOT NULL,
        UNIQUE (item_id, as_of_date, horizon_days)
    );

CREATE TABLE report_concepts (
  rid INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
  cid INTEGER NOT NULL REFERENCES concepts(id) ON DELETE CASCADE, role TEXT NOT NULL DEFAULT 'primary', evidence TEXT, locator TEXT, matched_term TEXT, match_kind TEXT, confidence REAL, review_status TEXT, created_at TEXT,
  PRIMARY KEY (rid, cid)
);

CREATE TABLE report_forecasts (
         id            INTEGER PRIMARY KEY AUTOINCREMENT,
         rid           INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
         code          TEXT,                 -- 预测针对的股票（可与主覆盖不同）
         fiscal_year   TEXT NOT NULL,        -- 2026E / 2027E
         revenue       REAL,                 -- 营业收入
         net_profit    REAL,                 -- 归母净利润
         eps           REAL,                 -- 每股收益
         pe            REAL,                 -- 对应 PE
         currency      TEXT NOT NULL DEFAULT 'CNY',
         unit          TEXT NOT NULL DEFAULT '亿元',
         source_locator TEXT,                -- 原文页码/段落
         created_at    TEXT NOT NULL, locators TEXT, metric_status TEXT, fiscal_year_basis TEXT, fiscal_year_status TEXT,
         UNIQUE (rid, code, fiscal_year)
       );

CREATE TABLE report_revisions (
         id               INTEGER PRIMARY KEY AUTOINCREMENT,
         rid              INTEGER REFERENCES reports(id) ON DELETE CASCADE,
         code             TEXT,
         org              TEXT,
         analyst          TEXT,
         fiscal_year      TEXT,
         metric           TEXT NOT NULL,     -- rating/target_price/revenue/net_profit/eps
         old_value        TEXT,
         new_value        TEXT,
         changed_at       TEXT NOT NULL,
         source_report_id INTEGER,
         note             TEXT,
         created_at       TEXT NOT NULL,
         UNIQUE (rid, code, metric, fiscal_year, changed_at)
       );

CREATE TABLE report_stocks (
  rid  INTEGER NOT NULL REFERENCES reports(id) ON DELETE CASCADE,
  code TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'primary', evidence TEXT,
  PRIMARY KEY (rid, code)
);

CREATE TABLE reports (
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
, published_at TEXT, collected_at TEXT, report_type TEXT, analysts TEXT, rating_from TEXT, target_price_from REAL, key_points TEXT, risks TEXT, currency TEXT NOT NULL DEFAULT 'CNY', access_level TEXT, parse_status TEXT NOT NULL DEFAULT 'parsed', source_type TEXT, content_hash TEXT, status TEXT NOT NULL DEFAULT 'active', raw_report_type TEXT, stable_id TEXT, target_price_currency TEXT, summary_ai TEXT, org_facts TEXT, ai_inference TEXT, parsed_at TEXT, evidence TEXT);

CREATE VIRTUAL TABLE reports_fts USING fts5(
  title, org, summary, content='reports', content_rowid='id', tokenize='trigram');

CREATE TABLE 'reports_fts_config'(k PRIMARY KEY, v) WITHOUT ROWID;

CREATE TABLE 'reports_fts_data'(id INTEGER PRIMARY KEY, block BLOB);

CREATE TABLE 'reports_fts_docsize'(id INTEGER PRIMARY KEY, sz BLOB);

CREATE TABLE 'reports_fts_idx'(segid, term, pgno, PRIMARY KEY(segid, term)) WITHOUT ROWID;

CREATE TABLE source_probes (
        id          INTEGER PRIMARY KEY AUTOINCREMENT,
        name        TEXT NOT NULL,
        url         TEXT,
        method      TEXT DEFAULT 'GET',
        status      TEXT NOT NULL,
        http_code   INTEGER,
        bytes       INTEGER,
        latency_ms  INTEGER,
        note        TEXT,
        checked_at  TEXT NOT NULL
    );

CREATE TABLE sources (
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

CREATE TABLE stock_concept_history (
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

CREATE TABLE stock_concepts (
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
  updated_at     TEXT NOT NULL, core_rank INTEGER, core_rule TEXT, rally_gain REAL, rally_start TEXT, rally_end TEXT, adj_needed INTEGER, rally_p0 REAL, rally_p1 REAL,
  UNIQUE (code, cid)
);

CREATE TABLE stock_industries (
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

CREATE TABLE stock_industries_legacy_em(
  code TEXT,
  iid INT,
  role TEXT,
  revenue_share REAL,
  note TEXT,
  source_id INT,
  confidence REAL,
  created_at TEXT
);

CREATE TABLE stock_relations (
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

CREATE TABLE stocks (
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

CREATE TABLE tags (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  name       TEXT NOT NULL UNIQUE,
  kind       TEXT NOT NULL DEFAULT '标签',       -- 标签 / 关键词
  created_at TEXT NOT NULL
);

CREATE TABLE views (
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

CREATE VIRTUAL TABLE views_fts USING fts5(
  title, content, content='views', content_rowid='id', tokenize='trigram');

CREATE TABLE 'views_fts_config'(k PRIMARY KEY, v) WITHOUT ROWID;

CREATE TABLE 'views_fts_data'(id INTEGER PRIMARY KEY, block BLOB);

CREATE TABLE 'views_fts_docsize'(id INTEGER PRIMARY KEY, sz BLOB);

CREATE TABLE 'views_fts_idx'(segid, term, pgno, PRIMARY KEY(segid, term)) WITHOUT ROWID;

CREATE INDEX idx_ai_target ON ai_analyses(target_type, target_id, is_current);

CREATE INDEX idx_alerts_event ON alerts(event_date);

CREATE INDEX idx_alerts_expire ON alerts(expire_at);

CREATE INDEX idx_alerts_note ON alerts(note_id);

CREATE INDEX idx_batches_date ON batches(date DESC);

CREATE INDEX idx_biz_code ON company_business(code, kind);

CREATE INDEX idx_biz_source          ON company_business(source_id);

CREATE INDEX idx_chain_down ON industry_chain(down_type, down_id);

CREATE INDEX idx_chain_source        ON industry_chain(source_id);

CREATE INDEX idx_chain_up ON industry_chain(up_type, up_id);

CREATE INDEX idx_chg_entity ON changelog(entity_type, entity_id, ts DESC);

CREATE INDEX idx_chg_ts ON changelog(ts DESC);

CREATE INDEX idx_concepts_category ON concepts(category);

CREATE INDEX idx_concepts_heat ON concepts(heat DESC);

CREATE INDEX idx_concepts_review     ON concepts(review_status);

CREATE INDEX idx_concepts_source     ON concepts(source_id);

CREATE INDEX idx_conflicts_status ON conflicts(status, created_at DESC);

CREATE INDEX idx_crel_a ON concept_relations(cid_a);

CREATE INDEX idx_crel_b ON concept_relations(cid_b);

CREATE INDEX idx_crel_source         ON concept_relations(source_id);

CREATE INDEX idx_dedup_ts ON dedup_log(ts DESC);

CREATE INDEX idx_ec_cid ON event_concepts(cid);

CREATE INDEX idx_es_code ON event_stocks(code);

CREATE INDEX idx_et_entity ON entity_tags(entity_type, entity_id);

CREATE INDEX idx_et_tag ON entity_tags(tag_id);

CREATE INDEX idx_events_date ON events(date DESC);

CREATE INDEX idx_events_kind ON events(kind);

CREATE INDEX idx_events_review       ON events(review_status, date DESC);

CREATE INDEX idx_events_source       ON events(source_id);

CREATE INDEX idx_excerpts_kind ON excerpts(kind);

CREATE INDEX idx_excerpts_nid ON excerpts(nid, seq);

CREATE INDEX idx_fin_code ON financials(code, item, period);

CREATE INDEX idx_fin_disclose ON financials(disclose_date);

CREATE INDEX idx_fin_source          ON financials(source_id);

CREATE INDEX idx_index_daily_code ON index_daily(code, date DESC);

CREATE UNIQUE INDEX idx_industries_code ON industries(code);

CREATE INDEX idx_industries_parent ON industries(parent_id);

CREATE INDEX idx_industries_source   ON industries(source_id);

CREATE INDEX idx_legacy_si_iid ON stock_industries_legacy_em(iid);

CREATE INDEX idx_lhb_code ON lhb(code, date DESC);

CREATE INDEX idx_lhb_date ON lhb(date DESC);

CREATE INDEX idx_metrics_code ON metrics(code, category, name);

CREATE INDEX idx_metrics_date ON metrics(date);

CREATE INDEX idx_metrics_source      ON metrics(source_id);

CREATE INDEX idx_nc_cid ON note_concepts(cid);

CREATE INDEX idx_notes_batch ON notes(batch_id);

CREATE INDEX idx_notes_date ON notes(date DESC);

CREATE INDEX idx_notes_review        ON notes(review_status, date DESC);

CREATE INDEX idx_notes_source        ON notes(source_id);

CREATE INDEX idx_notes_type ON notes(type);

CREATE INDEX idx_ns_code ON note_stocks(code);

CREATE INDEX idx_quotes_daily_code ON quotes_daily(code, date DESC);

CREATE INDEX idx_quotes_daily_date ON quotes_daily(date);

CREATE INDEX idx_rc_cid ON report_concepts(cid);

CREATE INDEX idx_report_concepts_cid ON report_concepts(cid);

CREATE INDEX idx_report_concepts_rid ON report_concepts(rid);

CREATE INDEX idx_report_forecasts_code ON report_forecasts(code);

CREATE INDEX idx_report_stocks_code ON report_stocks(code);

CREATE INDEX idx_report_stocks_rid ON report_stocks(rid);

CREATE INDEX idx_reports_date ON reports(date DESC);

CREATE INDEX idx_reports_hash ON reports(content_hash);

CREATE INDEX idx_reports_org ON reports(org);

CREATE INDEX idx_reports_pub ON reports(published_at DESC);

CREATE INDEX idx_reports_review      ON reports(review_status, date DESC);

CREATE INDEX idx_reports_source      ON reports(source_id);

CREATE INDEX idx_reports_status ON reports(status, date DESC);

CREATE INDEX idx_rf_code ON report_forecasts(code, fiscal_year);

CREATE INDEX idx_rf_rid ON report_forecasts(rid);

CREATE INDEX idx_rs_code ON report_stocks(code);

CREATE INDEX idx_runs_time ON crawler_runs(started_at DESC);

CREATE INDEX idx_rv_code ON report_revisions(code, changed_at);

CREATE INDEX idx_sc_active ON stock_concepts(is_active, strength);

CREATE INDEX idx_sc_cid ON stock_concepts(cid);

CREATE INDEX idx_sc_code ON stock_concepts(code);

CREATE INDEX idx_sc_created ON stock_concepts(created_at);

CREATE INDEX idx_sc_source           ON stock_concepts(source_id);

CREATE INDEX idx_sch_cid ON stock_concept_history(cid, changed_at);

CREATE INDEX idx_sch_code ON stock_concept_history(code, changed_at);

CREATE INDEX idx_si_iid ON stock_industries(iid);

CREATE INDEX idx_si_source           ON stock_industries(source_id);

CREATE INDEX idx_sources_date ON sources(publish_date);

CREATE INDEX idx_sources_kind ON sources(kind);

CREATE INDEX idx_srel_a ON stock_relations(code_a);

CREATE INDEX idx_srel_b ON stock_relations(code_b);

CREATE INDEX idx_srel_source         ON stock_relations(source_id);

CREATE INDEX idx_stocks_industry ON stocks(industry);

CREATE INDEX idx_stocks_name ON stocks(name);

CREATE INDEX idx_stocks_pinyin ON stocks(pinyin);

CREATE INDEX idx_stocks_review       ON stocks(review_status);

CREATE INDEX idx_stocks_source       ON stocks(source_id);

CREATE INDEX idx_stocks_status ON stocks(status);

CREATE INDEX idx_views_cid ON views(cid, is_current);

CREATE INDEX idx_views_code ON views(code, is_current);

CREATE INDEX idx_views_source        ON views(source_id);

CREATE INDEX idx_xc_cid ON excerpt_concepts(cid);

CREATE INDEX idx_xs_code ON excerpt_stocks(code);

CREATE INDEX ix_rec_evidence_item ON rec_evidence(item_id, stance);

CREATE INDEX ix_rec_items_ref ON rec_items(ref_type, ref_id);

CREATE INDEX ix_rec_items_run ON rec_items(run_id, kind);

CREATE INDEX ix_rec_tracking_item ON rec_tracking(item_id, as_of_date);

CREATE INDEX ix_source_probes_name ON source_probes(name, checked_at);

CREATE TRIGGER events_ad AFTER DELETE ON events BEGIN
  INSERT INTO events_fts(events_fts, rowid, title, desc) VALUES ('delete', old.id, old.title, old.desc);
END;

CREATE TRIGGER events_ai AFTER INSERT ON events BEGIN
  INSERT INTO events_fts(rowid, title, desc) VALUES (new.id, new.title, new.desc);
END;

CREATE TRIGGER events_au AFTER UPDATE ON events BEGIN
  INSERT INTO events_fts(events_fts, rowid, title, desc) VALUES ('delete', old.id, old.title, old.desc);
  INSERT INTO events_fts(rowid, title, desc) VALUES (new.id, new.title, new.desc);
END;

CREATE TRIGGER notes_ad AFTER DELETE ON notes BEGIN
  INSERT INTO notes_fts(notes_fts, rowid, title, summary, content, source_name)
  VALUES ('delete', old.id, old.title, old.summary, old.content, old.source_name);
END;

CREATE TRIGGER notes_ai AFTER INSERT ON notes BEGIN
  INSERT INTO notes_fts(rowid, title, summary, content, source_name)
  VALUES (new.id, new.title, new.summary, new.content, new.source_name);
END;

CREATE TRIGGER notes_au AFTER UPDATE ON notes BEGIN
  INSERT INTO notes_fts(notes_fts, rowid, title, summary, content, source_name)
  VALUES ('delete', old.id, old.title, old.summary, old.content, old.source_name);
  INSERT INTO notes_fts(rowid, title, summary, content, source_name)
  VALUES (new.id, new.title, new.summary, new.content, new.source_name);
END;

CREATE TRIGGER reports_ad AFTER DELETE ON reports BEGIN
  INSERT INTO reports_fts(reports_fts, rowid, title, org, summary)
  VALUES ('delete', old.id, old.title, old.org, old.summary);
END;

CREATE TRIGGER reports_ai AFTER INSERT ON reports BEGIN
  INSERT INTO reports_fts(rowid, title, org, summary) VALUES (new.id, new.title, new.org, new.summary);
END;

CREATE TRIGGER reports_au AFTER UPDATE ON reports BEGIN
  INSERT INTO reports_fts(reports_fts, rowid, title, org, summary)
  VALUES ('delete', old.id, old.title, old.org, old.summary);
  INSERT INTO reports_fts(rowid, title, org, summary) VALUES (new.id, new.title, new.org, new.summary);
END;

CREATE TRIGGER views_ad AFTER DELETE ON views BEGIN
  INSERT INTO views_fts(views_fts, rowid, title, content) VALUES ('delete', old.id, old.title, old.content);
END;

CREATE TRIGGER views_ai AFTER INSERT ON views BEGIN
  INSERT INTO views_fts(rowid, title, content) VALUES (new.id, new.title, new.content);
END;

CREATE TRIGGER views_au AFTER UPDATE ON views BEGIN
  INSERT INTO views_fts(views_fts, rowid, title, content) VALUES ('delete', old.id, old.title, old.content);
  INSERT INTO views_fts(rowid, title, content) VALUES (new.id, new.title, new.content);
END;

CREATE VIEW v_note_links AS
SELECT n.id AS note_id, n.date, n.type, n.title, ns.code, nc.cid
FROM notes n
LEFT JOIN note_stocks ns ON ns.nid = n.id
LEFT JOIN note_concepts nc ON nc.nid = n.id;

CREATE VIEW v_report_forecasts_long AS
SELECT rid          AS report_id,
       code         AS stock_code,
       fiscal_year,
       'revenue'    AS metric,
       revenue      AS value, unit, currency,
       locators     AS locator,
       metric_status
  FROM report_forecasts WHERE revenue IS NOT NULL
UNION ALL
SELECT rid, code, fiscal_year, 'net_profit', net_profit, unit, currency, locators, metric_status
  FROM report_forecasts WHERE net_profit IS NOT NULL
UNION ALL
SELECT rid, code, fiscal_year, 'eps', eps, unit, currency, locators, metric_status
  FROM report_forecasts WHERE eps IS NOT NULL
UNION ALL
SELECT rid, code, fiscal_year, 'pe', pe, unit, currency, locators, metric_status
  FROM report_forecasts WHERE pe IS NOT NULL;

CREATE VIEW v_stock_concepts AS
SELECT sc.code, s.name AS stock_name, sc.cid, c.name AS concept_name, c.category,
       sc.strength, sc.basis, sc.evidence_level, sc.confidence, sc.valid_from, sc.valid_to,
       sc.source_id, sc.updated_at
FROM stock_concepts sc
JOIN stocks s ON s.code = sc.code
JOIN concepts c ON c.id = sc.cid
WHERE sc.is_active = 1;
