#!/usr/bin/env python3
"""架构自查：表结构遗漏 / 关联错误 / 索引不足 / 数据冗余 / 查询性能。

用法：python3 tools/selfcheck.py [--db db/stock.db]
输出：控制台报告 + docs/自查报告.md
"""
import os
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "db", "stock.db")

# 用户要求的 15 个数据模块 → 实际表
MODULE_MAP = [
    ("资料原文摘录（v6）", ["excerpts", "excerpt_stocks", "excerpt_concepts"]),

    ("1 股票基础信息表", ["stocks"]),
    ("2 概念题材表", ["concepts", "concept_relations"]),
    ("3 股票概念关联表", ["stock_concepts", "stock_concept_history"]),
    ("4 行业产业链表", ["industries", "stock_industries", "industry_chain"]),
    ("5 公司业务信息表", ["company_business"]),
    ("6 财务数据表", ["financials", "metrics"]),
    ("7 新闻公告资料表", ["notes", "note_stocks", "note_concepts"]),
    ("8 研究观点表", ["views"]),
    ("9 股票事件表", ["events", "event_stocks", "event_concepts"]),
    ("10 股票关联关系表", ["stock_relations"]),
    ("11 AI 分析记录表", ["ai_analyses"]),
    ("12 数据来源及证据表", ["sources"]),
    ("13 历史变更记录表", ["changelog"]),
    ("14 标签及关键词表", ["tags", "entity_tags"]),
    ("15 自动去重", ["dedup_log", "conflicts", "batches"]),
]

# 关联完整性检查（应全部为 0）
ORPHAN_CHECKS = [
    ("摘录指向不存在的资料", "SELECT COUNT(*) FROM excerpts e LEFT JOIN notes n ON n.id=e.nid WHERE n.id IS NULL"),
    ("摘录-股票关联指向不存在的摘录", "SELECT COUNT(*) FROM excerpt_stocks x LEFT JOIN excerpts e ON e.id=x.xid WHERE e.id IS NULL"),
    ("摘录-股票关联指向不存在的股票", "SELECT COUNT(*) FROM excerpt_stocks x LEFT JOIN stocks s ON s.code=x.code WHERE s.code IS NULL"),
    ("摘录-概念关联指向不存在的概念", "SELECT COUNT(*) FROM excerpt_concepts x LEFT JOIN concepts c ON c.id=x.cid WHERE c.id IS NULL"),

    ("stock_concepts.code 无对应股票", "SELECT COUNT(*) FROM stock_concepts sc LEFT JOIN stocks s ON s.code=sc.code WHERE s.code IS NULL"),
    ("stock_concepts.cid 无对应概念", "SELECT COUNT(*) FROM stock_concepts sc LEFT JOIN concepts c ON c.id=sc.cid WHERE c.id IS NULL"),
    ("stock_concept_history.link_id 无对应关联", "SELECT COUNT(*) FROM stock_concept_history h LEFT JOIN stock_concepts sc ON sc.id=h.link_id WHERE sc.id IS NULL"),
    ("note_stocks.nid 无对应资料", "SELECT COUNT(*) FROM note_stocks ns LEFT JOIN notes n ON n.id=ns.nid WHERE n.id IS NULL"),
    ("note_stocks.code 无对应股票", "SELECT COUNT(*) FROM note_stocks ns LEFT JOIN stocks s ON s.code=ns.code WHERE s.code IS NULL"),
    ("note_concepts.cid 无对应概念", "SELECT COUNT(*) FROM note_concepts nc LEFT JOIN concepts c ON c.id=nc.cid WHERE c.id IS NULL"),
    ("event_stocks.eid 无对应事件", "SELECT COUNT(*) FROM event_stocks es LEFT JOIN events e ON e.id=es.eid WHERE e.id IS NULL"),
    ("report_stocks.rid 无对应研报", "SELECT COUNT(*) FROM report_stocks rs LEFT JOIN reports r ON r.id=rs.rid WHERE r.id IS NULL"),
    ("financials.code 无对应股票", "SELECT COUNT(*) FROM financials f LEFT JOIN stocks s ON s.code=f.code WHERE s.code IS NULL"),
    ("metrics.code 无对应股票", "SELECT COUNT(*) FROM metrics m LEFT JOIN stocks s ON s.code=m.code WHERE s.code IS NULL"),
    ("company_business.code 无对应股票", "SELECT COUNT(*) FROM company_business b LEFT JOIN stocks s ON s.code=b.code WHERE s.code IS NULL"),
    ("stock_relations 两端无对应股票", "SELECT COUNT(*) FROM stock_relations r LEFT JOIN stocks a ON a.code=r.code_a LEFT JOIN stocks b ON b.code=r.code_b WHERE a.code IS NULL OR b.code IS NULL"),
    ("views.code 无对应股票", "SELECT COUNT(*) FROM views v LEFT JOIN stocks s ON s.code=v.code WHERE v.code IS NOT NULL AND s.code IS NULL"),
    ("views.cid 无对应概念", "SELECT COUNT(*) FROM views v LEFT JOIN concepts c ON c.id=v.cid WHERE v.cid IS NOT NULL AND c.id IS NULL"),
    ("entity_tags.tag_id 无对应标签", "SELECT COUNT(*) FROM entity_tags et LEFT JOIN tags t ON t.id=et.tag_id WHERE t.id IS NULL"),
    ("失效关联仍被视图计入", "SELECT COUNT(*) FROM v_stock_concepts WHERE strength IS NULL"),
    ("有效关联缺少依据", "SELECT COUNT(*) FROM stock_concepts WHERE is_active=1 AND (basis IS NULL OR TRIM(basis)='')"),
    ("推断被标成事实（evidence 与 confidence 冲突）", "SELECT COUNT(*) FROM stock_concepts WHERE evidence_level='fact' AND confidence < 0.7"),
]

# 冗余检查
REDUNDANCY_CHECKS = [
    ("同一资料内重复摘录", "SELECT COUNT(*) FROM (SELECT nid,text,COUNT(*) c FROM excerpts GROUP BY nid,text HAVING c>1)"),
    ("摘录关联重复（股票）", "SELECT COUNT(*) FROM (SELECT xid,code,COUNT(*) c FROM excerpt_stocks GROUP BY xid,code HAVING c>1)"),

    ("同一股票同一概念重复关联", "SELECT COUNT(*) FROM (SELECT code,cid,COUNT(*) c FROM stock_concepts GROUP BY code,cid HAVING c>1)"),
    ("资料指纹重复", "SELECT COUNT(*) FROM (SELECT fingerprint,COUNT(*) c FROM notes WHERE fingerprint IS NOT NULL GROUP BY fingerprint HAVING c>1)"),
    ("事件指纹重复", "SELECT COUNT(*) FROM (SELECT fingerprint,COUNT(*) c FROM events WHERE fingerprint IS NOT NULL GROUP BY fingerprint HAVING c>1)"),
    ("研报指纹重复", "SELECT COUNT(*) FROM (SELECT fingerprint,COUNT(*) c FROM reports WHERE fingerprint IS NOT NULL GROUP BY fingerprint HAVING c>1)"),
    ("来源指纹重复", "SELECT COUNT(*) FROM (SELECT fingerprint,COUNT(*) c FROM sources WHERE fingerprint IS NOT NULL GROUP BY fingerprint HAVING c>1)"),
    ("财务同一科目同一报告期重复", "SELECT COUNT(*) FROM (SELECT code,item,period,COUNT(*) c FROM financials GROUP BY code,item,period HAVING c>1)"),
    ("指标同一名称同一日期重复", "SELECT COUNT(*) FROM (SELECT code,name,date,COUNT(*) c FROM metrics GROUP BY code,name,date HAVING c>1)"),
]

# 关键查询（用于 EXPLAIN 与计时）
PERF_QUERIES = [
    ("按概念查股票", """SELECT s.code,s.name,sc.strength,sc.basis FROM stock_concepts sc
        JOIN concepts c ON c.id=sc.cid JOIN stocks s ON s.code=sc.code
        WHERE sc.is_active=1 AND c.name LIKE '%固态%'"""),
    ("按股票查概念", "SELECT c.name,sc.strength FROM stock_concepts sc JOIN concepts c ON c.id=sc.cid WHERE sc.code='300750.SZ' AND sc.is_active=1"),
    ("股票时间线（资料）", "SELECT n.* FROM notes n JOIN note_stocks ns ON ns.nid=n.id WHERE ns.code='300750.SZ' ORDER BY n.date DESC"),
    ("概念历史", "SELECT * FROM stock_concept_history WHERE cid=1 ORDER BY changed_at DESC"),
    ("时间段新增关联", "SELECT * FROM stock_concepts WHERE created_at >= '2026-12-01' ORDER BY created_at DESC"),
    ("变更记录", "SELECT * FROM changelog ORDER BY ts DESC LIMIT 200"),
    ("全文检索", "SELECT n.id,n.title FROM notes_fts f JOIN notes n ON n.id=f.rowid WHERE notes_fts MATCH '\"固态电池\"'"),
    ("冲突待处理", "SELECT * FROM conflicts WHERE status='open' ORDER BY created_at DESC"),
    ("来源筛选", "SELECT n.id FROM notes n JOIN sources s ON s.id=n.source_id WHERE s.credibility='A' AND n.date BETWEEN '2026-01-01' AND '2026-12-31'"),
]


def main():
    db = sys.argv[sys.argv.index("--db") + 1] if "--db" in sys.argv else DB
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    out = []
    w = out.append

    w("# 架构自查报告\n")
    w(f"生成时间：{time.strftime('%Y-%m-%d %H:%M:%S')}　数据库：`{os.path.relpath(db, ROOT)}`\n")

    # 1 完整性
    w("## 1. 库文件与外键完整性\n")
    ic = con.execute("PRAGMA integrity_check").fetchone()[0]
    fk = con.execute("PRAGMA foreign_key_check").fetchall()
    w(f"- `PRAGMA integrity_check`：**{ic}**")
    w(f"- `PRAGMA foreign_key_check`：{len(fk)} 处异常")
    for r in fk[:10]:
        w(f"  - {tuple(r)}")
    w("")

    # 2 模块覆盖
    w("## 2. 数据模块覆盖（用户要求的 15 个模块）\n")
    w("| 要求模块 | 实际表 | 是否覆盖 |")
    w("|---|---|---|")
    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    for name, ts in MODULE_MAP:
        miss = [t for t in ts if t not in tables]
        w(f"| {name} | {'、'.join('`' + t + '`' for t in ts)} | {'是' if not miss else '缺：' + '、'.join(miss)} |")
    w("")

    # 3 关联错误
    w("## 3. 关联完整性与事实/推断边界\n")
    w("| 检查项 | 结果 | 判定 |")
    w("|---|---|---|")
    bad = 0
    for name, sql in ORPHAN_CHECKS:
        n = con.execute(sql).fetchone()[0]
        ok = n == 0
        if not ok:
            bad += 1
        w(f"| {name} | {n} | {'通过' if ok else '需处理'} |")
    w("")

    # 4 冗余
    w("## 4. 数据冗余与重复\n")
    w("| 检查项 | 结果 | 判定 |")
    w("|---|---|---|")
    for name, sql in REDUNDANCY_CHECKS:
        try:
            n = con.execute(sql).fetchone()[0]
        except Exception as e:
            n = f"跳过（{e}）"
        ok = n == 0
        w(f"| {name} | {n} | {'通过' if ok else '需处理'} |")
    w("")

    # 5 索引覆盖：外键列是否有索引
    w("## 5. 索引覆盖（外键列与高频筛选列）\n")
    w("| 表 | 外键列 | 是否有索引 |")
    w("|---|---|---|")
    missing_idx = []
    for t in sorted(x for x in tables if not x.endswith("_fts") and "_fts_" not in x):
        try:
            fks = list(con.execute(f"PRAGMA foreign_key_list({t})"))
        except Exception:
            continue
        if not fks:
            continue
        idx_cols = set()
        for r in con.execute(f"PRAGMA index_list({t})"):
            for c in con.execute(f"PRAGMA index_info({r[1]})"):
                idx_cols.add(c[2])
        for fk in fks:
            col = fk[3]
            has = col in idx_cols
            if not has:
                missing_idx.append((t, col))
            w(f"| `{t}` | `{col}` | {'有' if has else '缺'} |")
    w("")
    if missing_idx:
        w("缺失索引（建议补充）：" + "、".join(f"`{t}.{c}`" for t, c in missing_idx))
    else:
        w("外键列均已建立索引。")
    w("")

    # 6 查询计划与耗时
    w("## 6. 关键查询执行计划与耗时\n")
    w("| 查询 | 耗时(ms) | 行数 | 执行计划要点 |")
    w("|---|---|---|---|")
    for name, sql in PERF_QUERIES:
        t0 = time.perf_counter()
        try:
            rows = con.execute(sql).fetchall()
        except Exception as e:
            w(f"| {name} | - | - | 失败：{e} |")
            continue
        ms = (time.perf_counter() - t0) * 1000
        plan = con.execute("EXPLAIN QUERY PLAN " + sql).fetchall()
        key = "；".join(f"{r['detail']}" for r in plan)
        w(f"| {name} | {ms:.2f} | {len(rows)} | {key[:180]} |")
    w("")

    # 7 规模
    w("## 7. 数据规模\n")
    w("| 表 | 行数 |")
    w("|---|---|")
    for t in ("stocks", "concepts", "stock_concepts", "stock_concept_history", "concept_relations",
              "industries", "stock_industries", "industry_chain", "company_business", "financials",
              "metrics", "notes", "events", "reports", "views", "stock_relations", "sources",
              "tags", "entity_tags", "ai_analyses", "changelog", "batches", "dedup_log", "conflicts"):
        try:
            n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        except Exception:
            n = "-"
        w(f"| `{t}` | {n} |")
    w("")

    w("## 8. 结论\n")
    w(f"- 关联异常项：{bad} 个；缺失外键索引：{len(missing_idx)} 个。")
    w("- 详见上文各表；如需修复，按「建议」列执行对应 SQL。")
    con.close()

    text = "\n".join(out) + "\n"
    path = os.path.join(ROOT, "docs", "自查报告.md")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)
    print("已写入：", path)


if __name__ == "__main__":
    main()
