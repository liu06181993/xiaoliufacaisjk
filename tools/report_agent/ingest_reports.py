#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""研报 JSON 包入库（v9 研报模型，幂等）。

读取一个 JSON 数组（每项一篇研报），写入 db/stock.db 的：
  reports / report_stocks / report_concepts / report_forecasts / report_revisions
并配套写 sources / batches / changelog / dedup_log / conflicts。

去重口径（与库内既有 reports.fingerprint 唯一约束一致）：
  1. 有 content_hash：按 content_hash 命中；
  2. 无 content_hash：按 (org, 规范化标题, date) 的 sha256 存 fingerprint 命中。
命中后只 UPDATE（无变化则记 dedup_log 跳过），不新增重复行。

用法：
  python3 tools/report_agent/ingest_reports.py --input pack.json
  python3 tools/report_agent/ingest_reports.py --input pack.json --db db/stock.db
  python3 tools/report_agent/ingest_reports.py --input pack.json --dry-run
  python3 tools/report_agent/ingest_reports.py --input pack.json --batch-date 2026-12-10
"""
import argparse
import datetime as dt
import hashlib
import json
import pathlib
import re
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
DEFAULT_DB = ROOT / "db" / "stock.db"

CODE_RE = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")
# primary_coverage 与 primary 同义（主覆盖）；material 实质提及；incidental 顺带提及
ROLES = {"primary", "primary_coverage", "material", "incidental"}
# 新映射六类 + other；兼容旧包的 company/earnings/industry/morning/weekly
REPORT_TYPES = {"first_coverage", "company_deep", "earnings_review", "industry_deep",
                "morning_meeting", "strategy", "other",
                "company", "earnings", "industry", "morning", "weekly"}
PARSE_STATUS = {"parsed", "partial", "needs_review", "failed"}
ACCESS_LEVEL = {"public_metadata", "licensed_fulltext", "link_only", "restricted"}
REVISION_METRICS = {"rating", "target_price", "revenue", "net_profit", "eps"}


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    return dt.date.today().strftime("%Y-%m-%d")


def norm_title(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def fp_report(org, title, date):
    base = "report|%s|%s|%s" % (org or "", norm_title(title), date or "")
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def fp_source(kind, title, publisher, publish_date, url):
    if url:
        return hashlib.sha256(("source|url|" + url).encode("utf-8")).hexdigest()
    base = "source|%s|%s|%s|%s" % (kind or "", title or "", publisher or "", publish_date or "")
    return hashlib.sha256(base.encode("utf-8")).hexdigest()


def load_input(path):
    raw = pathlib.Path(path).read_text("utf-8")
    data = json.loads(raw)
    if not isinstance(data, list):
        raise ValueError("输入必须是 JSON 数组（每项一篇研报）")
    return data


# ---------------------------------------------------------------- sources
def ensure_source(con, item, source_kind, batch_date):
    """一篇研报一行来源；同 url 不重复插入。返回 source_id。"""
    s = item.get("source") or {}
    url = (s.get("url") or item.get("url") or "").strip() or None
    title = (s.get("title") or item.get("title") or "").strip()
    publisher = (s.get("publisher") or item.get("org") or "").strip() or None
    author = s.get("author")
    publish_date = (s.get("publish_date") or item.get("date") or batch_date).strip() or None
    fingerprint = fp_source(source_kind, title, publisher, publish_date, url)

    row = None
    if url:
        row = con.execute("SELECT id FROM sources WHERE url=?", (url,)).fetchone()
    if row is None:
        row = con.execute("SELECT id FROM sources WHERE fingerprint=?", (fingerprint,)).fetchone()
    if row:
        return row[0]

    cur = con.execute(
        "INSERT INTO sources (kind,title,publisher,author,url,publish_date,raw_excerpt,"
        "locator,credibility,lang,fingerprint,created_at,updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (source_kind, title, publisher, author, url, publish_date,
         s.get("raw_excerpt"), s.get("locator"),
         s.get("credibility") or "B", s.get("lang") or "zh",
         fingerprint, now(), now()))
    return cur.lastrowid


# ---------------------------------------------------------------- 关联解析
def resolve_stock(con, code):
    """code 必须在 stocks 表存在；返回 (row, None) 或 (None, 原因)。"""
    code = (code or "").strip().upper()
    if not CODE_RE.match(code):
        return None, "代码格式不符 %s" % code
    row = con.execute("SELECT code,name FROM stocks WHERE code=?", (code,)).fetchone()
    if row is None:
        return None, "库内无此股票 %s" % code
    return row, None


def resolve_concept(con, entry):
    """支持 {"cid": 15} 或 {"name": "共封装光学(CPO)"}。返回 (cid, name, None)。"""
    if isinstance(entry, dict):
        cid = entry.get("cid")
        if cid is not None:
            row = con.execute("SELECT id,name FROM concepts WHERE id=?", (int(cid),)).fetchone()
            if row is None:
                return None, None, "库内无此概念 id=%s" % cid
            return row[0], row[1], None
        name = (entry.get("name") or "").strip()
        if name:
            row = con.execute("SELECT id,name FROM concepts WHERE name=?", (name,)).fetchone()
            if row is None:
                return None, None, "库内无此概念「%s」" % name
            return row[0], row[1], None
    return None, None, "概念条目缺少 cid 或 name"


def open_conflict(con, entity_type, entity_id, field, value):
    """待确认关联写 conflicts（同键 open 行不重复）。"""
    row = con.execute(
        "SELECT id FROM conflicts WHERE entity_type=? AND entity_id=? AND field=?"
        " AND status='open'", (entity_type, str(entity_id), field)).fetchone()
    if row:
        con.execute("UPDATE conflicts SET value_b=?, created_at=? WHERE id=?",
                    (str(value), now(), row[0]))
        return
    con.execute(
        "INSERT INTO conflicts (entity_type,entity_id,field,value_a,source_a,"
        "value_b,source_b,status,created_at) VALUES (?,?,?,?,?,?,?, 'open', ?)",
        (entity_type, str(entity_id), field, str(value), None, str(value), None, now()))


def bind_stocks(con, rid, stocks_in, conflicts):
    """stocks: ["300308.SZ"] 或 [{"code","role","evidence"}]。返回命中的 (code,name) 列表。"""
    bound = []
    for entry in stocks_in or []:
        if isinstance(entry, str):
            entry = {"code": entry, "role": "primary"}
        code = (entry.get("code") or "").strip().upper()
        role = entry.get("role") or "primary"
        if role not in ROLES:
            conflicts.append("report_stock %s：role 非法 %s（应为 primary/material/incidental）"
                             % (code, role))
            open_conflict(con, "report_stock", code, "role", role)
            continue
        row, err = resolve_stock(con, code)
        if row is None:
            conflicts.append("report_stock %s：%s" % (code, err))
            open_conflict(con, "report_stock", code, "code", code)
            continue
        con.execute(
            "INSERT INTO report_stocks (rid,code,role,evidence) VALUES (?,?,?,?) "
            "ON CONFLICT(rid,code) DO UPDATE SET role=excluded.role,"
            " evidence=excluded.evidence",
            (rid, row[0], role, entry.get("evidence")))
        bound.append((row[0], row[1]))
    return bound


def bind_concepts(con, rid, concepts_in, concept_ids, conflicts):
    bound = []
    entries = list(concepts_in or [])
    for cid in concept_ids or []:
        entries.append({"cid": cid})
    for entry in entries:
        cid, cname, err = resolve_concept(con, entry)
        if err:
            conflicts.append("report_concept %s：%s" % (entry, err))
            key = entry.get("cid") if isinstance(entry, dict) else None
            open_conflict(con, "report_concept",
                          key if key is not None else entry.get("name"),
                          "cid" if key is not None else "name", entry)
            continue
        con.execute(
            "INSERT INTO report_concepts (rid,cid,role) VALUES (?,?,?) "
            "ON CONFLICT(rid,cid) DO UPDATE SET role=excluded.role",
            (rid, cid, (entry.get("role") if isinstance(entry, dict) else None) or "primary"))
        bound.append((cid, cname))
    return bound


FORECAST_VALUE_FIELDS = ("revenue", "net_profit", "eps", "pe")


def _log_forecast(con, rid, code, fiscal_year, action, field, old, new, reason,
                  batch_id=None):
    con.execute(
        "INSERT INTO changelog (ts,entity_type,entity_id,action,field,old_value,"
        "new_value,reason,actor,batch_id,source_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (now(), "report_forecast", "%s:%s:%s" % (rid, code, fiscal_year), action,
         field, None if old is None else str(old), None if new is None else str(new),
         reason, "ai", batch_id, None))


def upsert_forecasts(con, rid, forecasts_in, conflicts, batch_id=None):
    """预测写入：新值非 NULL 才覆盖旧值（NULL 不等于删除）。

    - 稀疏包（只有 EPS、没有 revenue/PE）不会把库内已有 revenue/net_profit 擦成 NULL；
    - 每次覆盖逐字段写 changelog（entity_type=report_forecast），可回溯；
    - 撤销/更正旧值必须走包内 forecast_clears 显式标记，不能拿 NULL 当删除指令。
    """
    n = 0
    for f in forecasts_in or []:
        code = (f.get("code") or "").strip().upper()
        fiscal_year = (f.get("fiscal_year") or "").strip()
        if not fiscal_year:
            conflicts.append("report_forecast %s：缺少 fiscal_year" % code)
            open_conflict(con, "report_forecast", code, "fiscal_year", fiscal_year)
            continue
        row, err = resolve_stock(con, code)
        if row is None:
            conflicts.append("report_forecast %s：%s" % (code, err))
            open_conflict(con, "report_forecast", code, "code", code)
            continue
        before = con.execute(
            "SELECT * FROM report_forecasts WHERE rid=? AND code=? AND fiscal_year=?",
            (rid, row[0], fiscal_year)).fetchone()
        con.execute(
            "INSERT INTO report_forecasts (rid,code,fiscal_year,revenue,net_profit,eps,pe,"
            "currency,unit,source_locator,fiscal_year_basis,fiscal_year_status,"
            "metric_status,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(rid,code,fiscal_year) DO UPDATE SET "
            " revenue=COALESCE(excluded.revenue, report_forecasts.revenue),"
            " net_profit=COALESCE(excluded.net_profit, report_forecasts.net_profit),"
            " eps=COALESCE(excluded.eps, report_forecasts.eps),"
            " pe=COALESCE(excluded.pe, report_forecasts.pe),"
            " currency=COALESCE(excluded.currency, report_forecasts.currency),"
            " unit=COALESCE(excluded.unit, report_forecasts.unit),"
            " source_locator=COALESCE(excluded.source_locator, report_forecasts.source_locator),"
            " fiscal_year_basis=COALESCE(excluded.fiscal_year_basis, report_forecasts.fiscal_year_basis),"
            " fiscal_year_status=CASE WHEN excluded.fiscal_year_status='verified'"
            "   THEN 'verified' ELSE COALESCE(report_forecasts.fiscal_year_status,"
            "   excluded.fiscal_year_status) END,"
            " metric_status=COALESCE(report_forecasts.metric_status, excluded.metric_status)",
            (rid, row[0], fiscal_year, f.get("revenue"), f.get("net_profit"),
             f.get("eps"), f.get("pe"), f.get("currency") or "CNY",
             f.get("unit") or "亿元", f.get("source_locator"),
             f.get("fiscal_year_basis"), f.get("fiscal_year_status"), "ok", now()))
        after = con.execute(
            "SELECT * FROM report_forecasts WHERE rid=? AND code=? AND fiscal_year=?",
            (rid, row[0], fiscal_year)).fetchone()
        if before is not None:
            for field in FORECAST_VALUE_FIELDS + ("fiscal_year_basis", "fiscal_year_status"):
                old_v, new_v = before[field], after[field]
                if str(old_v) != str(new_v) and new_v is not None and old_v is not None:
                    _log_forecast(con, rid, row[0], fiscal_year, "update", field,
                                  old_v, new_v, "研报预测覆盖（新值非空）", batch_id)
                elif old_v is None and new_v is not None:
                    _log_forecast(con, rid, row[0], fiscal_year, "update", field,
                                  None, new_v, "补齐缺失预测字段", batch_id)
        n += 1
    return n


def apply_forecast_clears(con, rid, clears_in, conflicts, batch_id=None):
    """显式更正：把指定预测字段置 NULL，并留痕（action=invalidate, metric_status=cleared）。

    包结构：[{"code":"300308.SZ","fiscal_year":"2026E","fields":["eps","pe"],
              "reason":"原始记录有误，撤回"}]
    """
    n = 0
    for c in clears_in or []:
        code = str((c or {}).get("code") or "").strip().upper()
        fiscal_year = str((c or {}).get("fiscal_year") or "").strip()
        fields = [x for x in ((c or {}).get("fields") or []) if x in FORECAST_VALUE_FIELDS]
        reason = (c or {}).get("reason") or "显式更正：撤回旧预测值"
        row, err = resolve_stock(con, code)
        if row is None or not fiscal_year or not fields:
            conflicts.append("forecast_clear %s/%s：%s" % (code, fiscal_year, err or "缺字段"))
            open_conflict(con, "report_forecast", code, "forecast_clear", c)
            continue
        before = con.execute(
            "SELECT * FROM report_forecasts WHERE rid=? AND code=? AND fiscal_year=?",
            (rid, row[0], fiscal_year)).fetchone()
        if before is None:
            conflicts.append("forecast_clear %s/%s：库内无此预测行" % (code, fiscal_year))
            open_conflict(con, "report_forecast", code, "forecast_clear_missing", fiscal_year)
            continue
        for field in fields:
            if before[field] is None:
                continue
            con.execute(
                "UPDATE report_forecasts SET %s=NULL, metric_status='cleared' "
                "WHERE rid=? AND code=? AND fiscal_year=?" % field,
                (rid, row[0], fiscal_year))
            _log_forecast(con, rid, row[0], fiscal_year, "invalidate", field,
                          before[field], None, reason, batch_id)
            n += 1
    return n


def append_revisions(con, rid, item, revisions_in, conflicts):
    n = 0
    for rv in revisions_in or []:
        code = (rv.get("code") or "").strip().upper()
        metric = (rv.get("metric") or "").strip()
        if metric not in REVISION_METRICS:
            conflicts.append("report_revision %s：metric 非法 %s" % (code, metric))
            open_conflict(con, "report_revision", code, "metric", metric)
            continue
        changed_at = (rv.get("changed_at") or "").strip()
        if not changed_at:
            conflicts.append("report_revision %s：缺少 changed_at" % code)
            open_conflict(con, "report_revision", code, "changed_at", changed_at)
            continue
        cur = con.execute(
            "INSERT OR IGNORE INTO report_revisions (rid,code,org,analyst,fiscal_year,"
            "metric,old_value,new_value,changed_at,source_report_id,note,created_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (rid, code, rv.get("org") or item.get("org"),
             rv.get("analyst") or (item.get("analysts") or [None])[0],
             rv.get("fiscal_year"), metric,
             rv.get("old_value"), rv.get("new_value"), changed_at,
             rv.get("source_report_id"), rv.get("note"), now()))
        n += cur.rowcount
    return n


# ---------------------------------------------------------------- 主流程
def report_payload(item, source_id, batch_date):
    """组装 reports 行字段（不含 id/created_at/updated_at/fingerprint）。"""
    published_at = (item.get("published_at") or "").strip() or None
    date = (published_at[:10] if published_at else (item.get("date") or "").strip()) or batch_date
    payload = {
        "date": date,
        "org": (item.get("org") or "").strip() or None,
        "title": (item.get("title") or "").strip(),
        "rating": item.get("rating"),
        "target_price": item.get("target_price"),
        "summary": item.get("summary"),
        "url": (item.get("canonical_url") or item.get("url") or "").strip() or None,
        "source_id": source_id,
        "published_at": published_at,
        "collected_at": (item.get("collected_at") or "").strip() or None,
        "report_type": item.get("report_type"),
        "raw_report_type": item.get("raw_report_type"),
        "analysts": json.dumps(item.get("analysts") or [], ensure_ascii=False),
        "rating_from": item.get("rating_from"),
        "target_price_from": item.get("target_price_from"),
        "key_points": json.dumps(item.get("key_points") or [], ensure_ascii=False),
        "risks": json.dumps(item.get("risks") or [], ensure_ascii=False),
        "currency": item.get("currency") or "CNY",
        "access_level": item.get("access_level"),
        "parse_status": item.get("parse_status") or "parsed",
        "source_type": item.get("source_type"),
        "content_hash": (item.get("content_hash") or "").strip() or None,
        "status": item.get("status") or "active",
        # 库内主键为 INTEGER AUTOINCREMENT 不可写文本；包内稳定 id（rep_+infoCode）
        # 落到独立的 stable_id 列，作为跨批次身份键，不占用行号。
        "stable_id": (item.get("id") or "").strip() or None,
    }
    return {k: v for k, v in payload.items() if v is not None}


def row_to_payload(row, cols):
    return {c: row[c] for c in cols if c in row.keys() and row[c] is not None}


def main(argv):
    ap = argparse.ArgumentParser(description="研报 JSON 包入库（幂等）")
    ap.add_argument("--input", required=True, help="研报 JSON 文件（数组）")
    ap.add_argument("--db", default=str(DEFAULT_DB), help="库路径（默认 db/stock.db）")
    ap.add_argument("--dry-run", action="store_true", help="只统计不写库")
    ap.add_argument("--batch-date", default=today(), help="批次日期 YYYY-MM-DD（默认今天）")
    ap.add_argument("--source-kind", default="研报", help="sources.kind（默认 研报）")
    args = ap.parse_args(argv)

    if not pathlib.Path(args.input).exists():
        print("错误：输入文件不存在：%s" % args.input)
        return 2
    try:
        items = load_input(args.input)
    except (ValueError, json.JSONDecodeError) as e:
        print("错误：输入 JSON 解析失败：%s" % e)
        return 2

    con = sqlite3.connect(args.db)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")

    # raw_report_type：映射失败时保留接口原始类型（轻量补列，不改 schema.sql / 迁移脚本）
    # stable_id：包内给的稳定 id（rep_+infoCode），行号仍是自增，稳定键存此列
    have = {r[1] for r in con.execute("PRAGMA table_info(reports)")}
    if "raw_report_type" not in have:
        con.execute("ALTER TABLE reports ADD COLUMN raw_report_type TEXT")
    if "stable_id" not in have:
        con.execute("ALTER TABLE reports ADD COLUMN stable_id TEXT")

    # v13：预测口径与「显式更正」所需列，老库/新库都补齐（可重入）
    fcols = {r[1] for r in con.execute("PRAGMA table_info(report_forecasts)")}
    for col in ("fiscal_year_basis", "fiscal_year_status", "metric_status", "locators"):
        if col not in fcols:
            con.execute("ALTER TABLE report_forecasts ADD COLUMN %s TEXT" % col)
    ccols = {r[1] for r in con.execute("PRAGMA table_info(report_concepts)")}
    for col in ("evidence", "locator", "matched_term", "match_kind", "confidence",
                "review_status", "created_at"):
        if col not in ccols:
            con.execute("ALTER TABLE report_concepts ADD COLUMN %s TEXT" % col)

    stats = {"new": 0, "updated": 0, "withdrawn": 0, "skipped": 0,
             "skipped_url": 0, "skipped_fp": 0, "skipped_hash": 0, "skipped_stable": 0,
             "forecasts": 0, "revisions": 0}
    stocks_seen, concepts_seen = {}, {}
    conflicts = []

    batch_id = None
    try:
        # 先建批次行（changelog 需要 batch_id 引用）
        cur = con.execute(
            "INSERT INTO batches (date,summary,raw_text,counts,status,created_at)"
            " VALUES (?,?,?,?, 'ok', ?)",
            (args.batch_date, "研报入库批次（待填充统计）",
             str(args.input), "{}", now()))
        batch_id = cur.lastrowid

        for idx, item in enumerate(items, start=1):
            title = (item.get("title") or "").strip()
            org = (item.get("org") or "").strip()
            status = item.get("status") or "active"
            published_at = (item.get("published_at") or "").strip()
            date = (published_at[:10] if published_at else (item.get("date") or "").strip()) \
                or args.batch_date
            content_hash = (item.get("content_hash") or "").strip() or None
            canonical_url = (item.get("canonical_url") or item.get("url") or "").strip() or None
            provided_id = (item.get("id") or "").strip() or None
            # fingerprint 恒为 (org, 规范化标题, date) 的 sha256，与 content_hash 相互独立，
            # 保证「带哈希的包」与「不带哈希的包」都能互相命中。
            fingerprint = fp_report(org, title, date)

            # 命中已有行：包内稳定 id → canonical_url → content_hash → 指纹
            row = None
            hit_kind = None
            if provided_id:
                row = con.execute("SELECT * FROM reports WHERE stable_id=?",
                                   (provided_id,)).fetchone()
                if row:
                    hit_kind = "stable_id"
            if row is None and canonical_url:
                row = con.execute("SELECT * FROM reports WHERE url=?",
                                   (canonical_url,)).fetchone()
                if row:
                    hit_kind = "canonical_url"
            if row is None and content_hash:
                row = con.execute("SELECT * FROM reports WHERE content_hash=?",
                                  (content_hash,)).fetchone()
                if row:
                    hit_kind = "content_hash"
            if row is None:
                row = con.execute("SELECT * FROM reports WHERE fingerprint=?",
                                   (fingerprint,)).fetchone()
                if row:
                    hit_kind = "fingerprint"

            # ---- 撤回：只标记，不物理删除，关联表保留 ----
            if status == "withdrawn":
                if row is None:
                    conflicts.append("第 %d 篇：撤回目标在库中不存在，跳过：%s" % (idx, title))
                    stats["skipped"] += 1
                    continue
                if row["status"] == "withdrawn":
                    con.execute(
                        "INSERT INTO dedup_log (ts,entity_type,fingerprint,incoming_title,"
                        "action,detail,batch_id) VALUES (?,?,?,?,?,?,?)",
                        (now(), "report", fingerprint, title, "skipped",
                         "已是 withdrawn", batch_id))
                    stats["skipped"] += 1
                    continue
                con.execute("UPDATE reports SET status='withdrawn', updated_at=? WHERE id=?",
                            (now(), row["id"]))
                con.execute(
                    "INSERT INTO changelog (ts,entity_type,entity_id,action,field,"
                    "old_value,new_value,reason,actor,batch_id,source_id)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (now(), "report", row["id"], "invalidate", "status",
                     "active", "withdrawn", "研报撤回", "ai", batch_id,
                     row["source_id"]))
                stats["withdrawn"] += 1
                continue

            # ---- 新增 / 命中轻触 ----
            source_id = ensure_source(con, item, args.source_kind, args.batch_date)
            payload = report_payload(item, source_id, args.batch_date)
            payload["fingerprint"] = fingerprint

            if row is None:
                # 新增：行号自增；包内稳定 id 写入 stable_id 列
                payload["created_at"] = now()
                payload["updated_at"] = now()
                cols = list(payload.keys())
                cur = con.execute(
                    "INSERT INTO reports (%s) VALUES (%s)"
                    % (",".join(cols), ",".join("?" * len(cols))),
                    [payload[c] for c in cols])
                rid = cur.lastrowid
                con.execute(
                    "INSERT INTO changelog (ts,entity_type,entity_id,action,field,"
                    "old_value,new_value,reason,actor,batch_id,source_id)"
                    " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (now(), "report", rid, "create", None, "", title,
                     None, "ai", batch_id, source_id))
                stats["new"] += 1
            else:
                # 命中：只更新抓取状态（collected_at / parse_status），不新增、不重绑
                rid = row["id"]
                sets, vals = ["updated_at=?"], [now()]
                if payload.get("collected_at"):
                    sets.append("collected_at=?")
                    vals.append(payload["collected_at"])
                if payload.get("parse_status"):
                    sets.append("parse_status=?")
                    vals.append(payload["parse_status"])
                if provided_id and row["stable_id"] is None:
                    sets.append("stable_id=?")
                    vals.append(provided_id)
                vals.append(rid)
                con.execute("UPDATE reports SET %s WHERE id=?" % ",".join(sets), vals)
                con.execute(
                    "INSERT INTO dedup_log (ts,entity_type,fingerprint,incoming_title,"
                    "action,detail,batch_id) VALUES (?,?,?,?,?,?,?)",
                    (now(), "report", fingerprint, title, "skipped",
                     "命中 %s" % hit_kind, batch_id))
                stats["skipped"] += 1
                if hit_kind == "stable_id":
                    stats["skipped_stable"] += 1
                elif hit_kind == "canonical_url":
                    stats["skipped_url"] += 1
                elif hit_kind == "fingerprint":
                    stats["skipped_fp"] += 1
                else:
                    stats["skipped_hash"] += 1
                continue

            # ---- 关联 / 预测 / 变化（幂等 upsert / 追加，仅新增行执行）----
            for code, name in bind_stocks(con, rid, item.get("stocks"), conflicts):
                stocks_seen[code] = name
            for cid, cname in bind_concepts(
                    con, rid, item.get("concepts"), item.get("concept_ids"), conflicts):
                concepts_seen[cid] = cname
            stats["forecasts"] += upsert_forecasts(con, rid, item.get("forecasts"),
                                                   conflicts, batch_id)
            stats["forecast_clears"] = stats.get("forecast_clears", 0) + \
                apply_forecast_clears(con, rid, item.get("forecast_clears"),
                                      conflicts, batch_id)
            stats["revisions"] += append_revisions(
                con, rid, item, item.get("revisions"), conflicts)

        # ---- 批次行统计回填 ----
        counts = {
            "reports": {"new": stats["new"], "updated": stats["updated"],
                        "withdrawn": stats["withdrawn"], "skipped": stats["skipped"]},
            "report_stocks": {"bound": len(stocks_seen)},
            "report_concepts": {"bound": len(concepts_seen)},
            "report_forecasts": {"upserted": stats["forecasts"]},
            "report_revisions": {"appended": stats["revisions"]},
            "conflicts": {"open": len(conflicts)},
        }
        con.execute(
            "UPDATE batches SET summary=?, counts=? WHERE id=?",
            ("研报入库 %s：新增 %d / 更新 %d / 撤回 %d / 跳过 %d；"
             "覆盖股票 %d 只、概念 %d 个；预测 %d 行、变化 %d 行；待确认 %d 条"
             % (args.batch_date, stats["new"], stats["updated"], stats["withdrawn"],
                stats["skipped"], len(stocks_seen), len(concepts_seen),
                stats["forecasts"], stats["revisions"], len(conflicts)),
             json.dumps(counts, ensure_ascii=False), batch_id))

        if args.dry_run:
            con.rollback()
            print("【--dry-run】未写库，以下为预览统计：")
        else:
            con.commit()
    except Exception:
        con.rollback()
        raise
    finally:
        con.close()

    # ---------------------------------------------------------------- 统计输出
    print("新增 %d 篇 / 更新 %d 篇 / 撤回 %d 篇 / 跳过重复 %d 篇"
          % (stats["new"], stats["updated"], stats["withdrawn"], stats["skipped"]))
    print("跳过明细：stable_id %d / canonical_url %d / 指纹 %d / content_hash %d"
          % (stats["skipped_stable"], stats["skipped_url"],
             stats["skipped_fp"], stats["skipped_hash"]))
    print("覆盖股票 %d 只（前 10）：%s"
          % (len(stocks_seen),
             "；".join("%s %s" % (n, c) for c, n in list(stocks_seen.items())[:10])
             or "无"))
    print("概念 %d 个（前 10）：%s"
          % (len(concepts_seen),
             "；".join(list(concepts_seen.values())[:10]) or "无"))
    print("预测 %d 行、变化 %d 行；待确认关联 %d 条"
          % (stats["forecasts"], stats["revisions"], len(conflicts)))
    if conflicts:
        print("---- 待确认关联（需人工核对，未写入关联表）----")
        for c in conflicts:
            print("  - %s" % c)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
