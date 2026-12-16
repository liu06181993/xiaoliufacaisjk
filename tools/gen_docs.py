#!/usr/bin/env python3
"""根据 tools/schema.sql 生成架构文档附录与图示。

产出：
  docs/02_数据表清单.md      全部表 / 字段 / 类型 / 主键 / 外键 / 索引（由真实 DDL 解析）
  docs/03_完整建表SQL.sql    schema.sql 原样副本
  docs/img/architecture.svg  整体架构图
  docs/img/er.svg            ER 关系图
  docs/img/ingest_flow.svg   AI 自动入库流程
  docs/img/link_model.svg    股票-概念关联模型
"""
import os
import re
import shutil
import sqlite3
import subprocess

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(ROOT, "tools", "schema.sql")
DOCS = os.path.join(ROOT, "docs")
IMG = os.path.join(DOCS, "img")

# 表说明（DDL 注释之外的补充，缺失时用 DDL 上方注释）
TABLE_NOTE = {
    "meta": "元信息：schema 版本、最近入库时间等键值",
    "sources": "数据来源与证据：所有记录通过 source_id 追溯依据",
    "stocks": "股票基础信息",
    "concepts": "概念 / 题材 / 行业 / 产业链 / 技术 / 政策",
    "concept_relations": "概念之间的关系（相关 / 包含 / 上游 / 下游 / 替代）",
    "stock_concepts": "股票 ↔ 概念 多对多关联（依据 / 强度 / 证据等级 / 可信度 / 有效时间）",
    "stock_concept_history": "关联历史版本（强度、依据、有效性变化留档）",
    "industries": "行业字典（支持父子层级）",
    "stock_industries": "股票 ↔ 行业 关联（角色、收入占比）",
    "industry_chain": "产业链上下游业务关系（节点可为行业或股票）",
    "company_business": "公司业务信息（主营 / 产品 / 客户 / 供应商 / 技术 / 产能 / 渠道）",
    "financials": "财务数据（报告期 + 披露日期）",
    "metrics": "通用指标（估值 / 经营 / 订单 / 产能 / 股东等）",
    "notes": "新闻 / 公告 / 资料",
    "note_stocks": "资料 ↔ 股票 关联",
    "note_concepts": "资料 ↔ 概念 关联",
    "events": "股票事件（业绩 / 政策 / 订单 / 产能 / 重组 / 技术等）",
    "event_stocks": "事件 ↔ 股票 关联",
    "event_concepts": "事件 ↔ 概念 关联",
    "reports": "机构研报（评级 / 目标价 / 核心观点）",
    "report_stocks": "研报 ↔ 股票 关联",
    "report_concepts": "研报 ↔ 概念 关联",
    "views": "研究观点（投资逻辑 / 判断 / 风险 / 催化）",
    "stock_relations": "股票之间的关系（上下游 / 竞争 / 合作 / 持股）",
    "ai_analyses": "AI 分析记录（结论 / 置信度 / 模型版本 / 证据引用）",
    "tags": "标签字典",
    "entity_tags": "实体 ↔ 标签 关联（多维度分类检索）",
    "changelog": "历史变更记录（新增 / 修改 / 失效 / 修正 / 删除）",
    "batches": "入库批次（原始文本、统计、错误）",
    "dedup_log": "去重记录（指纹命中即跳过或合并）",
    "conflicts": "冲突待处理（同一字段两个来源取值不一致）",
}

ORDER = list(TABLE_NOTE.keys())


def parse_schema():
    sql = open(SCHEMA, encoding="utf-8").read()
    con = sqlite3.connect(":memory:")
    con.executescript(sql)
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    views = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='view'")]
    triggers = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='trigger'")]
    fts = [t for t in tables if t.endswith("_fts")]
    # 排除 FTS5 影子表（*_fts_data / _idx / _content / _docsize / _config）
    real_tables = [t for t in tables if t not in fts and "_fts_" not in t]
    info = {}
    for t in real_tables:
        cols = []
        for cid, name, ctype, notnull, dflt, pk in con.execute(f"PRAGMA table_info({t})"):
            cols.append({"name": name, "type": ctype or "TEXT", "notnull": bool(notnull),
                         "default": dflt, "pk": int(pk)})
        fks = []
        for row in con.execute(f"PRAGMA foreign_key_list({t})"):
            fks.append({"from": row[3], "table": row[2], "to": row[4],
                        "on_delete": row[6], "on_update": row[5]})
        idxs = []
        for row in con.execute(f"PRAGMA index_list({t})"):
            iname, unique = row[1], row[2]
            if iname.startswith("sqlite_autoindex"):
                idxs.append({"name": "(自动唯一索引)", "unique": bool(unique), "cols": []})
                continue
            cols_i = [r[2] for r in con.execute(f"PRAGMA index_info({iname})")]
            idxs.append({"name": iname, "unique": bool(unique), "cols": cols_i})
        info[t] = {"cols": cols, "fks": fks, "idxs": idxs,
                   "sql": con.execute("SELECT sql FROM sqlite_master WHERE name=?",
                                      (t,)).fetchone()[0]}
    # 列注释：从 DDL 文本里抓 `-- 注释`
    for t, d in info.items():
        notes = {}
        for line in d["sql"].splitlines():
            if "--" not in line:
                continue
            left, comment = line.split("--", 1)
            m = re.match(r"\s*([A-Za-z_][\w]*)\s", left)
            if m and comment.strip():
                notes[m.group(1)] = comment.strip()
        d["notes"] = notes
    con.close()
    return info, views, triggers, fts


def md_tables(info, views, triggers, fts):
    out = []
    out.append("# 数据表清单（由 tools/schema.sql 自动解析生成）\n")
    out.append("本文件由 `python3 tools/gen_docs.py` 生成，字段、类型、主键、外键、索引均取自真实 DDL，"
               "与 `docs/03_完整建表SQL.sql` 完全一致。\n")
    out.append("## 1. 总览\n")
    out.append(f"- 业务表：{len(info)} 张")
    out.append(f"- 全文检索虚拟表（FTS5 trigram）：{len(fts)} 张（{', '.join(fts)}）")
    out.append(f"- 视图：{len(views)} 个（{', '.join(views)}）")
    out.append(f"- 触发器：{len(triggers)} 个（维护 FTS 索引同步）\n")
    out.append("| # | 表名 | 说明 | 字段数 | 索引数 | 外键数 |")
    out.append("|---|---|---|---|---|---|")
    names = [t for t in ORDER if t in info] + [t for t in info if t not in ORDER]
    for i, t in enumerate(names, 1):
        d = info[t]
        out.append(f"| {i} | `{t}` | {TABLE_NOTE.get(t, '')} | {len(d['cols'])} | "
                   f"{len(d['idxs'])} | {len(d['fks'])} |")
    out.append("")
    out.append("## 2. 逐表字段\n")
    for i, t in enumerate(names, 1):
        d = info[t]
        out.append(f"### 2.{i} `{t}` — {TABLE_NOTE.get(t, '')}\n")
        out.append("| 字段 | 类型 | 主键 | 非空 | 默认值 | 说明 |")
        out.append("|---|---|---|---|---|---|")
        for c in d["cols"]:
            pk = "PK" if c["pk"] else ""
            dflt = "" if c["default"] is None else str(c["default"])
            note = d["notes"].get(c["name"], "")
            out.append(f"| `{c['name']}` | {c['type']} | {pk} | {'是' if c['notnull'] else ''} | "
                       f"{dflt} | {note} |")
        out.append("")
        pks = [c["name"] for c in d["cols"] if c["pk"]]
        if pks:
            out.append(f"**主键**：{', '.join('`' + p + '`' for p in pks)}")
        if d["fks"]:
            out.append("\n**外键**：\n")
            out.append("| 本表字段 | 引用表 | 引用字段 | 删除行为 |")
            out.append("|---|---|---|---|")
            for f in d["fks"]:
                out.append(f"| `{f['from']}` | `{f['table']}` | `{f['to']}` | {f['on_delete'] or 'RESTRICT'} |")
        if d["idxs"]:
            out.append("\n**索引**：\n")
            out.append("| 索引名 | 唯一 | 字段 |")
            out.append("|---|---|---|")
            for x in d["idxs"]:
                out.append(f"| `{x['name']}` | {'是' if x['unique'] else ''} | "
                           f"{', '.join('`' + c + '`' for c in x['cols']) or '（见 DDL）'} |")
        out.append("")
    out.append("## 3. 视图\n")
    for v in views:
        out.append(f"- `{v}`")
    out.append("\n## 4. 全文检索表与触发器\n")
    out.append("| FTS 表 | 内容表 | 索引字段 | 触发器 |")
    out.append("|---|---|---|---|")
    for f in fts:
        base = f[:-4]
        cols = {"notes": "title, summary, content, source_name", "events": "title, desc",
                "reports": "title, org, summary", "views": "title, content"}.get(base, "")
        trig = ", ".join(t for t in triggers if t.startswith(base + "_"))
        out.append(f"| `{f}` | `{base}` | {cols} | {trig} |")
    out.append("\n分词器统一为 `trigram`，适配中文子串匹配；检索入口见 `tools/stockdb.py: search()`。\n")
    return "\n".join(out)


# ------------------------------------------------------------------ 图示
ARCH_DOT = r'''
digraph G {
  graph [rankdir=TB, bgcolor="white", fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", nodesep=0.35, ranksep=0.55, pad=0.3];
  node  [shape=box, style="rounded,filled", fillcolor="#F5F5F7", color="#D1D1D6", fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", fontsize=11, margin="0.18,0.10"];
  edge  [color="#8E8E93", arrowsize=0.7, fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", fontsize=9];

  subgraph cluster_in {
    label="① 资料输入层"; style="rounded,dashed"; color="#C7C7CC";
    src1 [label="新闻 / 公告 / 政策"];
    src2 [label="研报 / 调研纪要"];
    src3 [label="财务与行情数据"];
    src4 [label="个人研究观点"];
  }
  subgraph cluster_ai {
    label="② AI 处理层（tools/stockdb.py ingest）"; style="rounded,dashed"; color="#0A84FF";
    p1 [label="内容解析\n实体识别", fillcolor="#EAF3FF"];
    p2 [label="股票代码匹配\n概念识别", fillcolor="#EAF3FF"];
    p3 [label="关系提取\n依据抽取", fillcolor="#EAF3FF"];
    p4 [label="指纹去重\n事实核验", fillcolor="#EAF3FF"];
    p5 [label="结构化\n入库", fillcolor="#EAF3FF"];
    p1 -> p2 -> p3 -> p4 -> p5;
  }
  subgraph cluster_db {
    label="③ 数据层（SQLite · schema v5）"; style="rounded,dashed"; color="#34C759";
    d1 [label="主体\nstocks / concepts / industries", fillcolor="#EAF9EE"];
    d2 [label="关联\nstock_concepts / stock_concept_history\nconcept_relations / stock_relations / industry_chain", fillcolor="#EAF9EE"];
    d3 [label="内容\nnotes / events / reports / views\ncompany_business", fillcolor="#EAF9EE"];
    d4 [label="数据\nfinancials / metrics", fillcolor="#EAF9EE"];
    d5 [label="证据与治理\nsources / ai_analyses / tags\nchangelog / batches / dedup_log / conflicts", fillcolor="#EAF9EE"];
    d6 [label="全文检索\nnotes_fts / events_fts\nreports_fts / views_fts", fillcolor="#EAF9EE"];
  }
  subgraph cluster_svc {
    label="④ 服务层"; style="rounded,dashed"; color="#FF9F0A";
    s1 [label="REST API\ntools/api.py（/api/v1）", fillcolor="#FFF4E5"];
    s2 [label="快照导出\nbuild_snapshot → sync/snapshot.json", fillcolor="#FFF4E5"];
    s3 [label="人工审核\nreview / merge / conflicts", fillcolor="#FFF4E5"];
  }
  subgraph cluster_app {
    label="⑤ 客户端"; style="rounded,dashed"; color="#AF52DE";
    a1 [label="发财数据助手（Android）\n概念 / 股票 / 资料 / 搜索 / 设置", fillcolor="#F5ECFB"];
    a2 [label="本地编辑队列\n导出回传", fillcolor="#F5ECFB"];
  }

  src1 -> p1; src2 -> p1; src3 -> p1; src4 -> p1;
  p5 -> d1; p5 -> d2; p5 -> d3; p5 -> d4; p5 -> d5;
  d3 -> d6 [dir=both, label="触发器同步"];
  d1 -> s1; d2 -> s1; d3 -> s1; d4 -> s1; d5 -> s1; d6 -> s1;
  d1 -> s2; d2 -> s2; d3 -> s2; d4 -> s2; d5 -> s2;
  s1 -> a1 [label="实时（需公网）"];
  s2 -> a1 [label="快照同步（当前）"];
  a2 -> s3 [label="回传 ops"];
  s3 -> d5;
}
'''

ER_DOT = r'''
digraph ER {
  graph [rankdir=LR, bgcolor="white", fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", nodesep=0.3, ranksep=0.75, pad=0.3];
  node  [shape=box, style="rounded,filled", fillcolor="#FFFFFF", color="#C7C7CC", fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", fontsize=10, margin="0.14,0.08"];
  edge  [color="#8E8E93", arrowsize=0.6, fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", fontsize=9];

  stocks    [label="stocks\nPK code", fillcolor="#EAF3FF"];
  concepts  [label="concepts\nPK id", fillcolor="#EAF3FF"];
  industries[label="industries\nPK id", fillcolor="#EAF3FF"];
  sc        [label="stock_concepts\nPK id · UK(code,cid)", fillcolor="#FFF4E5"];
  sch       [label="stock_concept_history\nPK id", fillcolor="#FFF4E5"];
  crel      [label="concept_relations\nPK id", fillcolor="#FFF4E5"];
  srel      [label="stock_relations\nPK id", fillcolor="#FFF4E5"];
  chain     [label="industry_chain\nPK id", fillcolor="#FFF4E5"];
  si        [label="stock_industries\nPK id", fillcolor="#FFF4E5"];
  biz       [label="company_business\nPK id", fillcolor="#EAF9EE"];
  fin       [label="financials\nPK id", fillcolor="#EAF9EE"];
  met       [label="metrics\nPK id", fillcolor="#EAF9EE"];
  notes     [label="notes\nPK id", fillcolor="#F5ECFB"];
  events    [label="events\nPK id", fillcolor="#F5ECFB"];
  reports   [label="reports\nPK id", fillcolor="#F5ECFB"];
  views     [label="views\nPK id", fillcolor="#F5ECFB"];
  ns        [label="note_stocks", fillcolor="#F5ECFB"];
  nc        [label="note_concepts", fillcolor="#F5ECFB"];
  es        [label="event_stocks", fillcolor="#F5ECFB"];
  ec        [label="event_concepts", fillcolor="#F5ECFB"];
  rs        [label="report_stocks", fillcolor="#F5ECFB"];
  rc        [label="report_concepts", fillcolor="#F5ECFB"];
  sources   [label="sources\nPK id · UK fingerprint", fillcolor="#FFF8E1"];
  ai        [label="ai_analyses\nPK id", fillcolor="#FFF8E1"];
  tags      [label="tags\nPK id", fillcolor="#FFF8E1"];
  et        [label="entity_tags", fillcolor="#FFF8E1"];
  chg       [label="changelog", fillcolor="#F2F2F7"];
  bat       [label="batches", fillcolor="#F2F2F7"];
  dedup     [label="dedup_log", fillcolor="#F2F2F7"];
  conf      [label="conflicts", fillcolor="#F2F2F7"];

  stocks -> sc [label="1:N"];
  concepts -> sc [label="1:N"];
  sc -> sch [label="1:N 留档"];
  concepts -> crel [label="1:N"];
  stocks -> srel [label="1:N"];
  stocks -> chain [label="节点"];
  industries -> chain [label="节点"];
  industries -> si [label="1:N"];
  stocks -> si [label="1:N"];
  stocks -> biz [label="1:N"];
  stocks -> fin [label="1:N"];
  stocks -> met [label="1:N"];
  notes -> ns [label="1:N"]; stocks -> ns [label="1:N"];
  notes -> nc [label="1:N"]; concepts -> nc [label="1:N"];
  events -> es [label="1:N"]; stocks -> es [label="1:N"];
  events -> ec [label="1:N"]; concepts -> ec [label="1:N"];
  reports -> rs [label="1:N"]; stocks -> rs [label="1:N"];
  reports -> rc [label="1:N"]; concepts -> rc [label="1:N"];
  stocks -> views [label="1:N"];
  concepts -> views [label="1:N"];
  sources -> sc [label="依据"];
  sources -> notes [label="依据"];
  sources -> events [label="依据"];
  sources -> reports [label="依据"];
  sources -> fin [label="依据"];
  sources -> met [label="依据"];
  sources -> biz [label="依据"];
  sources -> views [label="依据"];
  tags -> et [label="1:N"];
  ai -> sources [label="引用"];
  bat -> notes [label="批次"];
  chg -> sources [label="留痕"];
}
'''

FLOW_DOT = r'''
digraph Flow {
  graph [rankdir=TB, bgcolor="white", fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", nodesep=0.3, ranksep=0.45, pad=0.3];
  node  [shape=box, style="rounded,filled", fillcolor="#F5F5F7", color="#D1D1D6", fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", fontsize=11, margin="0.16,0.09"];
  edge  [color="#8E8E93", arrowsize=0.7, fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", fontsize=9];

  a [label="① 原始资料接收\n批次 JSON（batch + 16 类实体）", fillcolor="#EAF3FF"];
  b [label="② 内容解析\n正文清洗 / 段落切分 / 引用位置定位"];
  c [label="③ 实体识别\n公司名 / 股票代码 / 概念 / 行业 / 事件"];
  d [label="④ 股票代码匹配\nnorm_code 归一 + 拼音索引 + 名称反查"];
  e [label="⑤ 概念识别\n概念名 / 别名 / 关键词 命中，必要时新建"];
  f [label="⑥ 关系提取\n关联依据 basis、强度 strength、上下游、竞争合作"];
  g [label="⑦ 重复检测\n指纹 fingerprint 命中 → 合并或跳过，写 dedup_log", fillcolor="#FFF4E5"];
  h [label="⑧ 事实核验\n证据等级 fact / rumor / inference + 可信度 + 来源可信度", fillcolor="#FFF4E5"];
  i [label="⑨ 数据结构化\n字段映射到 16 类实体结构"];
  j [label="⑩ 入库\n单条失败不中断整批；冲突写 conflicts；变更写 changelog", fillcolor="#EAF9EE"];
  k [label="⑪ 更新关联索引\nFTS 触发器同步 + 关联历史 stock_concept_history", fillcolor="#EAF9EE"];
  l [label="⑫ 人工审核与修正\nreview approve / reject / correct", fillcolor="#F5ECFB"];
  m [label="⑬ 导出快照\nbuild_snapshot → 同步链接 → App", fillcolor="#F5ECFB"];

  a -> b -> c -> d -> e -> f -> g -> h -> i -> j -> k -> l -> m;
  g -> i [label="新资料", style=dashed];
  h -> c [label="证据不足退回补证", style=dashed];
  l -> j [label="修正回写", style=dashed];
}
'''

LINK_DOT = r'''
digraph Link {
  graph [rankdir=LR, bgcolor="white", fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", nodesep=0.4, ranksep=0.8, pad=0.3];
  node  [shape=box, style="rounded,filled", fillcolor="#FFFFFF", color="#C7C7CC", fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", fontsize=10, margin="0.16,0.10"];
  edge  [color="#8E8E93", arrowsize=0.7, fontname="PingFang SC,Microsoft YaHei,Noto Sans CJK SC", fontsize=9];

  s [label="stocks\ncode PK\nname / industry", fillcolor="#EAF3FF"];
  c [label="concepts\nid PK\nname / category / alias / keywords", fillcolor="#EAF3FF"];
  l [label="stock_concepts（关联表）\nid PK\ncode FK → stocks.code\ncid FK → concepts.id\nstrength 核心/相关/边缘\nbasis 关联依据（必填）\nevidence_level fact/rumor/inference\nconfidence 0-1\nsource_id FK → sources.id\nvalid_from / valid_to\nis_active\ncreated_at / updated_at\nUNIQUE(code, cid)", fillcolor="#FFF4E5"];
  h [label="stock_concept_history\nlink_id / code / cid\nstrength / basis / evidence_level / confidence\nvalid_from / valid_to\nchanged_at / change_type\ncreate·update·invalidate·restore\nreason", fillcolor="#FFF4E5"];
  src [label="sources\ntitle / publisher / url\npublish_date / locator\ncredibility A/B/C\nraw_excerpt 原文片段", fillcolor="#FFF8E1"];
  v [label="v_stock_concepts（视图）\n只保留 is_active = 1 的当前关联", fillcolor="#EAF9EE"];

  s -> l [label="1"];
  c -> l [label="N"];
  l -> h [label="每次变化留档"];
  src -> l [label="依据可追溯"];
  l -> v [label="查询入口"];
}
'''


def render(name, dot):
    os.makedirs(IMG, exist_ok=True)
    path = os.path.join(IMG, name + ".dot")
    with open(path, "w", encoding="utf-8") as f:
        f.write(dot.strip() + "\n")
    out = os.path.join(IMG, name + ".svg")
    subprocess.run(["dot", "-Tsvg", path, "-o", out], check=True)
    os.remove(path)
    return out


def main():
    os.makedirs(DOCS, exist_ok=True)
    info, views, triggers, fts = parse_schema()
    with open(os.path.join(DOCS, "02_数据表清单.md"), "w", encoding="utf-8") as f:
        f.write(md_tables(info, views, triggers, fts))
    shutil.copyfile(SCHEMA, os.path.join(DOCS, "03_完整建表SQL.sql"))
    for name, dot in (("architecture", ARCH_DOT), ("er", ER_DOT),
                      ("ingest_flow", FLOW_DOT), ("link_model", LINK_DOT)):
        print("图示：", render(name, dot))
    print("表数量：", len(info), "视图：", len(views), "触发器：", len(triggers), "FTS：", len(fts))


if __name__ == "__main__":
    main()
