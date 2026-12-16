#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""研报 ↔ 概念 证据化关联（v9.5 batch2）。

原则（对齐 v9.4 源码审查「关联必须有证据」）：
  1. 只用研报自身原文（title 字段，逐字来自东财接口）做命中，记录命中片段 + 字符位置；
  2. 名字命中 > 别名命中 > 关键词命中 > 个股反推（inference），confidence 依次递减；
  3. 低置信度（<0.8）一律 review_status=pending，进待确认，不当确定事实展示；
  4. 行业/策略报告不强制绑个股：本脚本只写概念关系，不写 report_stocks。

用词表：concepts.name / alias / keywords（逗号或顿号分隔），长度 ≥3 才算强词，
2 字词只允许在「名字本身就只有 2 字」时参与（如「光伏」），避免「芯片」这类泛词污染。

写库：report_concepts(rid,cid,role,evidence,locator,matched_term,match_kind,confidence,
review_status,created_at)，幂等（同 rid+cid 只在置信度更高时覆盖），并写 batches + changelog。

用法：
  python3 tools/report_agent/associate_concepts.py --dry-run            # 只看统计与前 20 条样例
  python3 tools/report_agent/associate_concepts.py                     # 写库
  python3 tools/report_agent/associate_concepts.py --only-pending      # 只处理尚无任何概念关联的研报
  python3 tools/report_agent/associate_concepts.py --verify 20         # 抽 20 条回查 title 片段
"""
import argparse
import datetime as dt
import json
import pathlib
import re
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DEFAULT_DB = ROOT / "db" / "stock.db"

SPLIT_RE = re.compile(r"[,，、/;；\s]+")
GENERIC = {"行业", "公司", "板块", "概念", "市场", "股票", "数据", "产品", "业务", "产业",
           "中国", "全球", "国内", "海外", "增速", "龙头", "深度", "报告", "策略", "研究",
           "周报", "月报", "晨会", "点评", "分析", "展望", "投资", "价值", "机会", "趋势"}

CONF = {"name": 0.92, "alias": 0.88, "keyword": 0.70, "stock_link": 0.50}
ROLE = {"name": "material", "alias": "material", "keyword": "incidental", "stock_link": "incidental"}


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def norm(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def load_terms(con):
    """[(term, cid, cname, kind)]，去掉泛词与过短词。"""
    terms, seen = [], set()
    for row in con.execute("SELECT id,name,alias,keywords FROM concepts"):
        cid, name, alias, kws = row
        pool = [(norm(name), "name")]
        for part in SPLIT_RE.split(alias or ""):
            if part and part != norm(name):
                pool.append((norm(part), "alias"))
        for kw in SPLIT_RE.split(kws or ""):
            if kw:
                pool.append((norm(kw), "keyword"))
        for term, kind in pool:
            if not term or term in GENERIC:
                continue
            # 纯数字/纯年份（如概念名误收成「2027」）一律不当词
            if not re.search(r"[\u4e00-\u9fa5A-Za-z]", term):
                continue
            # 强词门槛：≥3 字；2 字只接受「概念名本身 2 字 + 非泛词」
            if len(term) < 3 and not (kind == "name" and len(term) == 2):
                continue
            if len(term) < 2:
                continue
            key = (term, cid)
            if key in seen:
                continue
            seen.add(key)
            terms.append((term, cid, norm(name), kind))
    terms.sort(key=lambda x: (-len(x[0]), x[1]))
    return terms


CJK = re.compile(r"[\u4e00-\u9fa5]")


def _embedded(title, pos, term):
    """命中词左右紧邻都是汉字 → 很可能只是长词的一部分（如「无人驾驶」在「无人驾驶航空器」里）。"""
    left = title[pos - 1] if pos > 0 else ""
    right = title[pos + len(term)] if pos + len(term) < len(title) else ""
    return bool(CJK.match(left or "")) and bool(CJK.match(right or ""))


def match_title(title, terms):
    """最长优先、同一概念只留一条；返回 [{cid,name,term,kind,start,end,snippet}]"""
    hits, used = [], set()
    if not title:
        return hits
    for term, cid, cname, kind in terms:
        if cid in used:
            continue
        pos = title.find(term)
        if pos < 0:
            continue
        used.add(cid)
        s, e = max(0, pos - 12), min(len(title), pos + len(term) + 12)
        kind_eff = kind
        conf = CONF[kind]
        # 嵌在长词里的 4 字以内命中：降级为待确认（0.60），不当作确定覆盖
        if len(term) <= 4 and _embedded(title, pos, term):
            conf = 0.60
        hits.append({"cid": cid, "name": cname, "term": term, "kind": kind_eff,
                     "start": pos, "end": pos + len(term), "snippet": title[s:e],
                     "confidence": conf})
    return hits


def user_stock_links(con):
    """个股反推：report_stocks 里的 (rid, code) → 该股票的强概念（strength=核心/相关）。"""
    out = {}
    rows = con.execute(
        "SELECT rs.rid, sc.cid, c.name, rs.role FROM report_stocks rs "
        "JOIN stock_concepts sc ON sc.code = rs.code "
        "JOIN concepts c ON c.id = sc.cid "
        "WHERE sc.is_active = 1 AND sc.strength = '核心' "
        "  AND rs.role IN ('primary', 'primary_coverage')").fetchall()
    for rid, cid, cname, role in rows:
        out.setdefault(rid, []).append((cid, cname, role))
    return out


def main(argv):
    ap = argparse.ArgumentParser(description="研报↔概念 证据化关联")
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--only-pending", action="store_true", help="只处理目前没有任何概念关联的研报")
    ap.add_argument("--max-per-report", type=int, default=8, help="单篇最多几个概念（默认 8）")
    ap.add_argument("--verify", type=int, default=0, help="抽 N 条回查 title 片段是否对得上")
    ap.add_argument("--batch-date", default=dt.date.today().strftime("%Y-%m-%d"))
    args = ap.parse_args(argv)

    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row
    terms = load_terms(con)
    link_map = user_stock_links(con)

    reports = con.execute("SELECT id,title,report_type,date,org FROM reports ORDER BY id").fetchall()
    existing = {}
    for r in con.execute("SELECT rid,cid,confidence FROM report_concepts"):
        existing[(r["rid"], r["cid"])] = r["confidence"] or 0

    have_any = {rid for (rid, _cid) in existing}
    rows, stats = [], {"title": 0, "link": 0, "reports_hit": 0, "reports_zero": 0,
                       "pending": 0, "approved": 0, "skipped": 0}
    for rep in reports:
        rid = rep["id"]
        if args.only_pending and rid in have_any:
            stats["skipped"] += 1
            continue
        hits = match_title(norm(rep["title"]), terms)
        if len(hits) > args.max_per_report:
            hits = hits[:args.max_per_report]
        if hits:
            stats["reports_hit"] += 1
        else:
            stats["reports_zero"] += 1
        for h in hits:
            rows.append({"rid": rid, "cid": h["cid"], "role": ROLE[h["kind"]],
                         "evidence": h["snippet"], "locator": "title[%d:%d]" % (h["start"], h["end"]),
                         "matched_term": h["term"], "match_kind": h["kind"],
                         "confidence": h["confidence"],
                         "review_status": "approved" if h["confidence"] >= 0.8 else "pending"})
            stats["title"] += 1
        # 个股反推（只对标题没有任何命中的研报补，避免过度绑定）
        if not hits:
            seen_cid = set(h["cid"] for h in hits)
            for cid, cname, role in (link_map.get(rid) or [])[:2]:
                if cid in seen_cid:
                    continue
                seen_cid.add(cid)
                rows.append({"rid": rid, "cid": cid, "role": "incidental",
                             "evidence": "研报主覆盖标的所属概念（个股反推，非原文点名）",
                             "locator": "stock_link",
                             "matched_term": cname, "match_kind": "stock_link",
                             "confidence": CONF["stock_link"], "review_status": "pending"})
                stats["link"] += 1

    for r in rows:
        (stats["approved"] if r["review_status"] == "approved" else stats["pending"]).__class__  # noqa
    stats["approved"] = sum(1 for r in rows if r["review_status"] == "approved")
    stats["pending"] = sum(1 for r in rows if r["review_status"] == "pending")

    print("研报 %d 篇；词表 %d 条；命中研报 %d 篇，零命中 %d 篇"
          % (len(reports), len(terms), stats["reports_hit"], stats["reports_zero"]))
    print("拟写关联 %d 条（标题命中 %d / 个股反推 %d）；approved %d / pending %d"
          % (len(rows), stats["title"], stats["link"], stats["approved"], stats["pending"]))
    for r in rows[:20]:
        print("  rid=%s cid=%s %s [%s] conf=%.2f loc=%s ev=「%s」"
              % (r["rid"], r["cid"], r["matched_term"], r["match_kind"],
                 r["confidence"], r["locator"], r["evidence"][:40]))

    if args.verify:
        bad = 0
        for r in rows[: args.verify]:
            t = con.execute("SELECT title FROM reports WHERE id=?", (r["rid"],)).fetchone()[0]
            m = re.match(r"title\[(\d+):(\d+)\]$", r["locator"])
            if not m:
                continue
            s, e = int(m.group(1)), int(m.group(2))
            if norm(t)[s:e] != r["matched_term"]:
                bad += 1
                print("  ✗ 校验失败 rid=%s loc=%s 期望「%s」实际「%s」"
                      % (r["rid"], r["locator"], r["matched_term"], norm(t)[s:e]))
        print("抽查 %d 条，位置/词不符 %d 条" % (min(args.verify, len(rows)), bad))

    if args.dry_run:
        print("dry-run：未写库")
        return 0

    cur = con.execute(
        "INSERT INTO batches (date,summary,raw_text,counts,status,created_at)"
        " VALUES (?,?,?,?, 'ok', ?)",
        (args.batch_date, "v9.5 研报↔概念证据化关联", "tools/report_agent/associate_concepts.py",
         json.dumps(stats, ensure_ascii=False), now()))
    batch_id = cur.lastrowid
    ins = upd = 0
    for r in rows:
        old = existing.get((r["rid"], r["cid"]))
        if old is not None and old >= r["confidence"]:
            continue
        con.execute(
            "INSERT INTO report_concepts (rid,cid,role,evidence,locator,matched_term,"
            "match_kind,confidence,review_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(rid,cid) DO UPDATE SET role=excluded.role,"
            " evidence=excluded.evidence, locator=excluded.locator,"
            " matched_term=excluded.matched_term, match_kind=excluded.match_kind,"
            " confidence=excluded.confidence, review_status=excluded.review_status",
            (r["rid"], r["cid"], r["role"], r["evidence"], r["locator"], r["matched_term"],
             r["match_kind"], r["confidence"], r["review_status"], now()))
        if old is None:
            ins += 1
        else:
            upd += 1
    con.execute(
        "INSERT INTO changelog (ts,entity_type,entity_id,action,field,old_value,new_value,"
        "reason,actor,batch_id,source_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (now(), "report_concept", "*", "create", "link",
         None, "ins=%d,upd=%d" % (ins, upd),
         "标题原文命中 + 个股反推（低置信进 pending）", "ai", batch_id, None))
    con.commit()
    total = con.execute("SELECT count(*) FROM report_concepts").fetchone()[0]
    print("写库完成：新增 %d / 更新 %d，report_concepts 现有 %d 条，batch=%s"
          % (ins, upd, total, batch_id))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
