#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
股票模型数据库 · 数据层 v5（AI 入库 + 关联模型 + 快照导出 + 查询）
================================================================
建表语句见 tools/schema.sql（唯一事实来源）。SQLite 为本地主库，App 通过快照同步。

入库原则：
  * 每条记录都写来源（sources）与入库时间，可追溯；
  * 区分 fact / rumor / inference，AI 推断不得标为 fact；
  * 指纹去重，重复资料只更新不新增，冲突进 conflicts 待人工处理；
  * 所有字段变更写 changelog，关联变更写 stock_concept_history。

命令：
  init | ingest <batch.json> | merge <changes.json> | review <ops.json>
  export | setlink <url>
  stock <代码|名称> | concept <关键词> | search <关键词> | timeline <代码|概念>
  changes [--since YYYY-MM-DD] | conflicts | stats
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(ROOT, "db", "stock.db")
SCHEMA_PATH = os.path.join(ROOT, "tools", "schema.sql")
SNAPSHOT_PATH = os.path.join(ROOT, "sync", "snapshot.json")
SYNC_LINK_PATH = os.path.join(ROOT, "sync", "latest_link.txt")
SCHEMA_VERSION = 6

EVIDENCE = ("fact", "rumor", "inference")
STRENGTHS = ("核心", "相关", "边缘")


def now():
    return dt.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def today():
    return dt.date.today().strftime("%Y-%m-%d")


def fp(*parts):
    base = "|".join(str(p or "").strip() for p in parts)
    return hashlib.sha1(base.encode("utf-8")).hexdigest()[:20]


def pinyin_of(name):
    try:
        from pypinyin import lazy_pinyin
        py = lazy_pinyin(name or "")
        return "".join(p[0] for p in py if p).lower(), "".join(py).lower()
    except Exception:
        return "", ""


def norm_code(code, market=None):
    if not code:
        return code
    c = str(code).strip().upper().replace(" ", "")
    if "." in c:
        return c
    if market:
        return f"{c}.{str(market).strip().upper()}"
    if re.fullmatch(r"\d{6}", c):
        if c.startswith(("60", "68", "51", "58", "90")):
            return f"{c}.SH"
        if c.startswith(("00", "30", "15", "16", "18", "20")):
            return f"{c}.SZ"
        if c.startswith(("43", "83", "87", "92")):
            return f"{c}.BJ"
    return c


def connect():
    os.makedirs(os.path.dirname(DB_PATH), exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=OFF")
    con.execute("PRAGMA journal_mode=WAL")
    return con


def init_db(con):
    with open(SCHEMA_PATH, encoding="utf-8") as f:
        con.executescript(f.read())
    con.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('schema_version',?)", (str(SCHEMA_VERSION),))
    con.commit()


# ===================================================================== 通用
_LOG_MAX = 200


def _logv(v):
    """变更日志里的长文本只留摘要，避免整篇正文进 changelog 把快照撑大。"""
    s = _s(v)
    if len(s) > _LOG_MAX:
        return s[:_LOG_MAX] + f"…（共{len(s)}字，已截断）"
    return s


SILENT_LOG = False


def _log(con, entity_type, entity_id, action, field=None, old=None, new=None,
         reason=None, actor="ai", batch_id=None, source_id=None):
    if SILENT_LOG:
        return
    con.execute(
        "INSERT INTO changelog (ts,entity_type,entity_id,action,field,old_value,new_value,"
        "reason,actor,batch_id,source_id) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (now(), entity_type, str(entity_id), action, field, _logv(old), _logv(new), reason,
         actor, batch_id, source_id))


def _s(v):
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False)
    return str(v)


def _dedup(con, entity_type, fingerprint, title, action, detail=None, batch_id=None):
    con.execute(
        "INSERT INTO dedup_log (ts,entity_type,fingerprint,incoming_title,action,detail,batch_id)"
        " VALUES (?,?,?,?,?,?,?)",
        (now(), entity_type, fingerprint, title, action, detail, batch_id))


def _conflict(con, entity_type, entity_id, field, old, new, src_a, src_b):
    row = con.execute(
        "SELECT id FROM conflicts WHERE entity_type=? AND entity_id=? AND field=? AND status='open'",
        (entity_type, str(entity_id), field)).fetchone()
    if row:
        con.execute("UPDATE conflicts SET value_b=?, source_b=? WHERE id=?",
                    (_s(new), src_b, row[0]))
        return row[0]
    cur = con.execute(
        "INSERT INTO conflicts (entity_type,entity_id,field,value_a,source_a,value_b,source_b,"
        "status,created_at) VALUES (?,?,?,?,?,?,?, 'open', ?)",
        (entity_type, str(entity_id), field, _s(old), src_a, _s(new), src_b, now()))
    return cur.lastrowid


def _source_id(con, d, batch_id=None):
    """d 里可以给 source_id，也可以给 source 字典。"""
    if not d:
        return None
    if d.get("source_id"):
        return int(d["source_id"])
    s = d.get("source")
    if not s:
        return None
    if isinstance(s, str):
        row = con.execute("SELECT id FROM sources WHERE title=?", (s,)).fetchone()
        if row:
            return row[0]
        s = {"title": s}
    f = s.get("fingerprint") or fp(s.get("kind"), s.get("title"), s.get("url"), s.get("publish_date"))
    row = con.execute("SELECT id FROM sources WHERE fingerprint=?", (f,)).fetchone()
    if row:
        return row[0]
    cur = con.execute(
        "INSERT INTO sources (kind,title,publisher,author,url,publish_date,raw_excerpt,locator,"
        "credibility,lang,fingerprint,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (s.get("kind") or "新闻", s.get("title") or "未命名来源", s.get("publisher"), s.get("author"),
         s.get("url"), s.get("publish_date") or today(), s.get("raw_excerpt"), s.get("locator"),
         s.get("credibility") or "B", s.get("lang") or "zh", f, now(), now()))
    return cur.lastrowid


def _apply_updates(con, table, key_col, key_val, row, fields, entity_type, batch_id=None,
                   source_id=None, conflict_fields=(), force=False):
    """通用更新：字段有变化才写；关键字段冲突进 conflicts。返回 (changed, conflicts)。"""
    changed, conflicts = [], []
    upd = {}
    for k, v in fields.items():
        if v in (None, ""):
            continue
        old = row[k] if k in row.keys() else None
        if _s(old) == _s(v):
            continue
        if k in conflict_fields and old not in (None, "") and not force:
            new_conf = float(fields.get("confidence") or 0) > float(row["confidence"] or 0) \
                if "confidence" in row.keys() else False
            if not new_conf:
                _conflict(con, entity_type, key_val, k, old, v, row["source_id"] if "source_id" in row.keys() else None, source_id)
                conflicts.append(k)
                continue
        upd[k] = v
        changed.append(k)
        _log(con, entity_type, key_val, "update", k, old, v, batch_id=batch_id, source_id=source_id)
    if upd:
        upd["updated_at"] = now()
        con.execute(f"UPDATE {table} SET {','.join(k + '=?' for k in upd)} WHERE {key_col}=?",
                    list(upd.values()) + [key_val])
    return changed, conflicts


# ===================================================================== 实体写入
def upsert_stock(con, d, batch_id=None):
    code = norm_code(d.get("code"), d.get("market"))
    name = (d.get("name") or "").strip()
    if not code or not name:
        raise ValueError(f"股票缺少 code/name: {d}")
    sid = _source_id(con, d, batch_id)
    row = con.execute("SELECT * FROM stocks WHERE code=?", (code,)).fetchone()
    fields = {k: d.get(k) for k in (
        "name", "market", "listing_date", "industry", "status", "alias", "profile", "price",
        "price_date", "mcap", "pe_ttm", "pb", "my_view", "evidence_level", "confidence",
        "review_status") if d.get(k) not in (None, "")}
    if d.get("ext") not in (None, "", {}):
        fields["ext"] = d["ext"] if isinstance(d["ext"], str) else json.dumps(d["ext"], ensure_ascii=False)
    fields["source_id"] = sid
    if "market" not in fields and "." in code:
        fields["market"] = code.split(".")[-1]
    if row is None:
        pi, pf = pinyin_of(name)
        fields.update({"code": code, "pinyin": pi, "pinyin_full": pf,
                       "created_at": now(), "updated_at": now(),
                       "review_status": fields.get("review_status") or "pending",
                       "evidence_level": fields.get("evidence_level") or "fact",
                       "confidence": fields.get("confidence") or 0.9})
        con.execute(f"INSERT INTO stocks ({','.join(fields)}) VALUES ({','.join('?' * len(fields))})",
                    list(fields.values()))
        _log(con, "stock", code, "create", new=name, batch_id=batch_id, source_id=sid)
        return code, "new", []
    if fields.get("name"):
        pi, pf = pinyin_of(fields["name"])
        fields["pinyin"], fields["pinyin_full"] = pi, pf
    changed, conflicts = _apply_updates(
        con, "stocks", "code", code, row, fields, "stock", batch_id, sid,
        conflict_fields=("name", "industry", "listing_date", "mcap", "pe_ttm", "pb"))
    _set_tags(con, d.get("tags"), "stock", code, batch_id)
    return code, "updated", conflicts


def upsert_concept(con, d, batch_id=None):
    name = (d.get("name") or "").strip()
    if not name:
        raise ValueError(f"概念缺少 name: {d}")
    sid = _source_id(con, d, batch_id)
    row = con.execute("SELECT * FROM concepts WHERE name=?", (name,)).fetchone()
    fields = {k: d.get(k) for k in ("alias", "keywords", "category", "definition", "chain_note",
                                    "heat", "evidence_level", "confidence") if d.get(k) not in (None, "")}
    if d.get("ext") not in (None, "", {}):
        fields["ext"] = d["ext"] if isinstance(d["ext"], str) else json.dumps(d["ext"], ensure_ascii=False)
    fields["source_id"] = sid
    if row is None:
        fields.update({"name": name, "created_at": now(), "updated_at": now(),
                       "category": fields.get("category") or "概念",
                       "evidence_level": fields.get("evidence_level") or "fact",
                       "confidence": fields.get("confidence") or 0.9,
                       "review_status": d.get("review_status") or "pending"})
        cur = con.execute(f"INSERT INTO concepts ({','.join(fields)}) VALUES ({','.join('?' * len(fields))})",
                          list(fields.values()))
        cid = cur.lastrowid
        _log(con, "concept", cid, "create", new=name, batch_id=batch_id, source_id=sid)
        return cid, "new", []
    cid = row["id"]
    changed, conflicts = _apply_updates(con, "concepts", "id", cid, row, fields, "concept",
                                        batch_id, sid, conflict_fields=("category",))
    _set_tags(con, d.get("tags"), "concept", cid, batch_id)
    return cid, "updated", conflicts


def concept_id(con, name, batch_id=None):
    name = (name or "").strip()
    row = con.execute("SELECT id FROM concepts WHERE name=?", (name,)).fetchone()
    if row:
        return row[0]
    return upsert_concept(con, {"name": name}, batch_id)[0]


def stock_code(con, ident):
    if not ident:
        return None
    ident = str(ident).strip()
    row = con.execute("SELECT code FROM stocks WHERE code=?", (norm_code(ident),)).fetchone()
    if row:
        return row[0]
    row = con.execute("SELECT code FROM stocks WHERE name=? OR alias LIKE ?",
                      (ident, f"%{ident}%")).fetchone()
    return row[0] if row else None


def ensure_stock(con, ident, batch_id=None):
    if not ident:
        return None
    code = stock_code(con, ident)
    if code:
        return code
    ident = str(ident).strip()
    code = norm_code(ident)
    name = code if re.fullmatch(r"[\dA-Z]+\.[A-Z]{2}", code) else ident
    upsert_stock(con, {"code": code, "name": name, "evidence_level": "inference",
                       "confidence": 0.5}, batch_id)
    return code


def link_stock_concept(con, d, batch_id=None):
    code = ensure_stock(con, d.get("code"), batch_id)
    cid = concept_id(con, d.get("concept"), batch_id)
    sid = _source_id(con, d, batch_id)
    strength = d.get("strength") or "相关"
    basis = d.get("basis") or d.get("note")
    ev = d.get("evidence_level") or "fact"
    conf = float(d.get("confidence") or (0.9 if ev == "fact" else 0.6 if ev == "rumor" else 0.5))
    row = con.execute("SELECT * FROM stock_concepts WHERE code=? AND cid=?", (code, cid)).fetchone()
    if row is None:
        cur = con.execute(
            "INSERT INTO stock_concepts (code,cid,strength,basis,evidence_level,confidence,"
            "source_id,valid_from,valid_to,is_active,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?,?,?,1,?,?)",
            (code, cid, strength, basis, ev, conf, sid, d.get("valid_from") or today(),
             d.get("valid_to"), now(), now()))
        con.execute(
            "INSERT INTO stock_concept_history (link_id,code,cid,strength,basis,evidence_level,"
            "confidence,source_id,valid_from,valid_to,changed_at,change_type,reason)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?, 'create', ?)",
            (cur.lastrowid, code, cid, strength, basis, ev, conf, sid,
             d.get("valid_from") or today(), d.get("valid_to"), now(), d.get("reason")))
        _log(con, "link", f"{code}#{cid}", "create", new=f"{strength} | {basis or ''}",
             batch_id=batch_id, source_id=sid)
        return "new"
    if d.get("invalidate"):
        con.execute("UPDATE stock_concepts SET is_active=0, valid_to=?, updated_at=? WHERE id=?",
                    (d.get("valid_to") or today(), now(), row["id"]))
        con.execute(
            "INSERT INTO stock_concept_history (link_id,code,cid,strength,basis,evidence_level,"
            "confidence,source_id,valid_from,valid_to,changed_at,change_type,reason)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?, 'invalidate', ?)",
            (row["id"], code, cid, row["strength"], row["basis"], row["evidence_level"],
             row["confidence"], row["source_id"], row["valid_from"],
             d.get("valid_to") or today(), now(), d.get("reason")))
        _log(con, "link", f"{code}#{cid}", "invalidate", old="有效", new="失效",
             reason=d.get("reason"), batch_id=batch_id, source_id=sid)
        return "invalidated"
    fields = {"strength": strength if d.get("strength") else None,
              "basis": basis, "evidence_level": ev if d.get("evidence_level") else None,
              "confidence": conf if d.get("confidence") else None, "source_id": sid,
              "valid_from": d.get("valid_from")}
    if d.get("restore"):
        fields["is_active"] = 1
        fields["valid_to"] = None
    changed, _ = _apply_updates(con, "stock_concepts", "id", row["id"], row, fields, "link",
                                batch_id, sid)
    if changed:
        r2 = con.execute("SELECT * FROM stock_concepts WHERE id=?", (row["id"],)).fetchone()
        con.execute(
            "INSERT INTO stock_concept_history (link_id,code,cid,strength,basis,evidence_level,"
            "confidence,source_id,valid_from,valid_to,changed_at,change_type,reason)"
            " VALUES (?,?,?,?,?,?,?,?,?,?,?, ?, ?)",
            (r2["id"], code, cid, r2["strength"], r2["basis"], r2["evidence_level"], r2["confidence"],
             r2["source_id"], r2["valid_from"], r2["valid_to"], now(),
             "restore" if d.get("restore") else "update", d.get("reason")))
    return "updated"


def _set_tags(con, tags, entity_type, entity_id, batch_id=None):
    for name in tags or []:
        name = str(name).strip()
        if not name:
            continue
        row = con.execute("SELECT id FROM tags WHERE name=?", (name,)).fetchone()
        tid = row[0] if row else con.execute(
            "INSERT INTO tags (name,kind,created_at) VALUES (?,?,?)",
            (name, "标签", now())).lastrowid
        con.execute("INSERT OR IGNORE INTO entity_tags (tag_id,entity_type,entity_id,created_at)"
                    " VALUES (?,?,?,?)", (tid, entity_type, str(entity_id), now()))


def _bind(con, table, col, rid, codes, batch_id=None):
    for ident in codes or []:
        code = ensure_stock(con, ident, batch_id)
        if code:
            con.execute(f"INSERT OR IGNORE INTO {table} ({col},code) VALUES (?,?)", (rid, code))


def _bind_concepts(con, table, col, rid, names, batch_id=None):
    for n in names or []:
        cid = concept_id(con, n, batch_id)
        con.execute(f"INSERT OR IGNORE INTO {table} ({col},cid) VALUES (?,?)", (rid, cid))


def _generic(con, table, entity_type, d, fields, key_cols, fingerprint, batch_id, sid,
             conflict_fields=()):
    """notes / events / reports / business / financials / metrics 通用 upsert。"""
    row = con.execute(f"SELECT * FROM {table} WHERE fingerprint=?", (fingerprint,)).fetchone()
    if row is None:
        data = dict(fields)
        data.update({"fingerprint": fingerprint, "created_at": now(), "updated_at": now(),
                     "source_id": sid})
        cur = con.execute(f"INSERT INTO {table} ({','.join(data)}) VALUES ({','.join('?' * len(data))})",
                          list(data.values()))
        rid = cur.lastrowid
        _log(con, entity_type, rid, "create", new=fields.get("title") or fields.get("name")
             or fields.get("item"), batch_id=batch_id, source_id=sid)
        return rid, "new"
    upd_fields = {k: v for k, v in fields.items() if k != "batch_id"}
    changed, conflicts = _apply_updates(con, table, "id", row["id"], row, upd_fields, entity_type,
                                        batch_id, sid, conflict_fields=conflict_fields)
    if conflicts:
        _dedup(con, entity_type, fingerprint, fields.get("title") or fields.get("name") or "",
               "conflict", ",".join(conflicts), batch_id)
    else:
        _dedup(con, entity_type, fingerprint, fields.get("title") or fields.get("name") or "",
               "merged", None, batch_id)
    return row["id"], "dup"


def upsert_note(con, d, batch_id=None):
    title = (d.get("title") or "").strip()
    if not title:
        raise ValueError(f"资料缺少 title: {d}")
    sid = _source_id(con, d, batch_id)
    f = d.get("fingerprint") or fp("note", title, d.get("date"), d.get("source_name"))
    fields = {k: d.get(k) for k in ("date", "type", "title", "content", "summary", "source_name",
                                    "url", "importance", "evidence_level", "confidence")
              if d.get(k) not in (None, "")}
    fields.setdefault("date", today())
    fields.setdefault("type", "其他")
    fields.setdefault("evidence_level", "fact")
    fields.setdefault("confidence", 0.8)
    fields["batch_id"] = batch_id
    nid, status = _generic(con, "notes", "note", d, fields, None, f, batch_id, sid)
    _bind(con, "note_stocks", "nid", nid, d.get("stocks"), batch_id)
    _bind_concepts(con, "note_concepts", "nid", nid, d.get("concepts"), batch_id)
    _set_tags(con, d.get("tags"), "note", nid, batch_id)
    return nid, status


def upsert_event(con, d, batch_id=None):
    title = (d.get("title") or "").strip()
    if not title:
        raise ValueError(f"事件缺少 title: {d}")
    sid = _source_id(con, d, batch_id)
    f = d.get("fingerprint") or fp("event", title, d.get("date"))
    fields = {k: d.get(k) for k in ("date", "title", "desc", "kind", "impact", "url",
                                    "evidence_level", "confidence") if d.get(k) not in (None, "")}
    fields.setdefault("date", today())
    fields.setdefault("kind", "其他")
    fields.setdefault("impact", "中性")
    fields.setdefault("evidence_level", "fact")
    fields.setdefault("confidence", 0.8)
    eid, status = _generic(con, "events", "event", d, fields, None, f, batch_id, sid)
    _bind(con, "event_stocks", "eid", eid, d.get("stocks"), batch_id)
    _bind_concepts(con, "event_concepts", "eid", eid, d.get("concepts"), batch_id)
    _set_tags(con, d.get("tags"), "event", eid, batch_id)
    return eid, status


def upsert_report(con, d, batch_id=None):
    title = (d.get("title") or "").strip()
    if not title:
        raise ValueError(f"研报缺少 title: {d}")
    sid = _source_id(con, d, batch_id)
    f = d.get("fingerprint") or fp("report", d.get("org"), title, d.get("date"))
    fields = {k: d.get(k) for k in ("date", "org", "title", "rating", "target_price", "summary",
                                    "url", "evidence_level", "confidence") if d.get(k) not in (None, "")}
    fields.setdefault("date", today())
    fields.setdefault("evidence_level", "fact")
    fields.setdefault("confidence", 0.8)
    rid, status = _generic(con, "reports", "report", d, fields, None, f, batch_id, sid)
    _bind(con, "report_stocks", "rid", rid, d.get("stocks"), batch_id)
    _bind_concepts(con, "report_concepts", "rid", rid, d.get("concepts"), batch_id)
    _set_tags(con, d.get("tags"), "report", rid, batch_id)
    return rid, status


def upsert_business(con, d, batch_id=None):
    code = ensure_stock(con, d.get("code"), batch_id)
    if not code or not d.get("name"):
        raise ValueError(f"业务缺少 code/name: {d}")
    sid = _source_id(con, d, batch_id)
    f = d.get("fingerprint") or fp("biz", code, d.get("kind"), d.get("name"), d.get("share_period"))
    fields = {k: d.get(k) for k in ("kind", "name", "detail", "revenue_share", "share_period",
                                    "evidence_level", "confidence") if d.get(k) not in (None, "")}
    fields["code"] = code
    fields.setdefault("kind", "主营")
    fields.setdefault("evidence_level", "fact")
    fields.setdefault("confidence", 0.8)
    bid, status = _generic(con, "company_business", "business", d, fields, None, f, batch_id, sid,
                           conflict_fields=("revenue_share",))
    return bid, status


def upsert_financial(con, d, batch_id=None):
    code = ensure_stock(con, d.get("code"), batch_id)
    if not code or not d.get("item"):
        raise ValueError(f"财务缺少 code/item: {d}")
    sid = _source_id(con, d, batch_id)
    f = d.get("fingerprint") or fp("fin", code, d.get("item"), d.get("period"))
    fields = {k: d.get(k) for k in ("statement", "item", "period", "period_end", "disclose_date",
                                    "value", "value_text", "unit", "yoy", "evidence_level",
                                    "confidence") if d.get(k) not in (None, "")}
    fields["code"] = code
    fields.setdefault("statement", "主要指标")
    fields.setdefault("period", "")
    fields.setdefault("evidence_level", "fact")
    fields.setdefault("confidence", 0.9)
    fid, status = _generic(con, "financials", "financial", d, fields, None, f, batch_id, sid,
                           conflict_fields=("value",))
    return fid, status


def upsert_metric(con, d, batch_id=None):
    code = ensure_stock(con, d.get("code"), batch_id)
    if not code or not d.get("name"):
        raise ValueError(f"指标缺少 code/name: {d}")
    sid = _source_id(con, d, batch_id)
    f = d.get("fingerprint") or fp("metric", code, d.get("name"), d.get("period"), d.get("date"))
    fields = {k: d.get(k) for k in ("category", "name", "value", "value_text", "unit", "period",
                                    "date", "evidence_level", "confidence") if d.get(k) not in (None, "")}
    fields["code"] = code
    fields.setdefault("category", "财务")
    fields.setdefault("evidence_level", "fact")
    fields.setdefault("confidence", 0.8)
    mid, status = _generic(con, "metrics", "metric", d, fields, None, f, batch_id, sid,
                           conflict_fields=("value", "value_text"))
    return mid, status


def upsert_view(con, d, batch_id=None):
    if not d.get("content"):
        raise ValueError(f"观点缺少 content: {d}")
    sid = _source_id(con, d, batch_id)
    code = ensure_stock(con, d.get("code"), batch_id) if d.get("code") else None
    cid = concept_id(con, d.get("concept"), batch_id) if d.get("concept") else None
    cur = con.execute(
        "INSERT INTO views (code,cid,kind,title,content,stance,author,confidence,model_version,"
        "source_id,valid_from,valid_to,is_current,created_at,updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)",
        (code, cid, d.get("kind") or "逻辑", d.get("title"), d.get("content"),
         d.get("stance") or "中性", d.get("author") or "我", float(d.get("confidence") or 0.7),
         d.get("model_version"), sid, d.get("valid_from") or today(), d.get("valid_to"), now(), now()))
    vid = cur.lastrowid
    _log(con, "view", vid, "create", new=d.get("title") or (d.get("content") or "")[:40],
         batch_id=batch_id, source_id=sid)
    _set_tags(con, d.get("tags"), "view", vid, batch_id)
    return vid, "new"


def upsert_stock_relation(con, d, batch_id=None):
    a = ensure_stock(con, d.get("a"), batch_id)
    b = ensure_stock(con, d.get("b"), batch_id)
    if not a or not b or a == b:
        raise ValueError(f"股票关系无效: {d}")
    sid = _source_id(con, d, batch_id)
    row = con.execute("SELECT * FROM stock_relations WHERE code_a=? AND code_b=? AND relation=?",
                      (a, b, d.get("relation") or "合作")).fetchone()
    fields = {k: d.get(k) for k in ("relation", "detail", "stake_pct", "evidence_level",
                                    "confidence", "valid_from", "valid_to") if d.get(k) not in (None, "")}
    fields["source_id"] = sid
    if row is None:
        fields.update({"code_a": a, "code_b": b, "relation": d.get("relation") or "合作",
                       "created_at": now(), "updated_at": now(),
                       "evidence_level": fields.get("evidence_level") or "fact",
                       "confidence": fields.get("confidence") or 0.7})
        con.execute(f"INSERT INTO stock_relations ({','.join(fields)}) VALUES ({','.join('?' * len(fields))})",
                    list(fields.values()))
        _log(con, "stock_relation", f"{a}-{b}", "create", new=fields["relation"], batch_id=batch_id)
        return "new"
    _apply_updates(con, "stock_relations", "id", row["id"], row, fields, "stock_relation",
                   batch_id, sid)
    return "updated"


def upsert_concept_relation(con, d, batch_id=None):
    a = concept_id(con, d.get("a"), batch_id)
    b = concept_id(con, d.get("b"), batch_id)
    if a == b:
        return "skip"
    sid = _source_id(con, d, batch_id)
    con.execute(
        "INSERT OR IGNORE INTO concept_relations (cid_a,cid_b,relation,note,source_id,confidence,"
        "valid_from,valid_to,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
        (a, b, d.get("relation") or "相关", d.get("note"), sid, float(d.get("confidence") or 0.7),
         d.get("valid_from") or today(), d.get("valid_to"), now()))
    return "ok"


def upsert_industry(con, d, batch_id=None):
    name = (d.get("name") or "").strip()
    if not name:
        return None
    row = con.execute("SELECT * FROM industries WHERE name=?", (name,)).fetchone()
    parent = None
    if d.get("parent"):
        prow = con.execute("SELECT id FROM industries WHERE name=?", (d["parent"],)).fetchone()
        parent = prow[0] if prow else upsert_industry(con, {"name": d["parent"]}, batch_id)
    sid = _source_id(con, d, batch_id)
    if row is None:
        return con.execute(
            "INSERT INTO industries (name,parent_id,level,definition,source_id,created_at,updated_at)"
            " VALUES (?,?,?,?,?,?,?)",
            (name, parent, int(d.get("level") or 1), d.get("definition"), sid, now(), now())).lastrowid
    con.execute("UPDATE industries SET parent_id=COALESCE(?,parent_id), definition=COALESCE(?,definition),"
                " updated_at=? WHERE id=?", (parent, d.get("definition"), now(), row["id"]))
    return row["id"]


def upsert_stock_industry(con, d, batch_id=None):
    code = ensure_stock(con, d.get("code"), batch_id)
    iid = upsert_industry(con, {"name": d.get("industry")}, batch_id)
    sid = _source_id(con, d, batch_id)
    con.execute(
        "INSERT INTO stock_industries (code,iid,role,revenue_share,note,source_id,confidence,created_at)"
        " VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(code,iid) DO UPDATE SET"
        " role=COALESCE(excluded.role,role), revenue_share=COALESCE(excluded.revenue_share,revenue_share),"
        " note=COALESCE(excluded.note,note)",
        (code, iid, d.get("role"), d.get("revenue_share"), d.get("note"), sid,
         float(d.get("confidence") or 0.8), now()))
    return "ok"


def upsert_chain(con, d, batch_id=None):
    sid = _source_id(con, d, batch_id)

    def node(t, ident):
        if t == "stock":
            return ensure_stock(con, ident, batch_id)
        row = con.execute("SELECT id FROM industries WHERE name=?", (ident,)).fetchone()
        return str(row[0]) if row else str(upsert_industry(con, {"name": ident}, batch_id))

    up = node(d.get("up_type") or "stock", d.get("up"))
    down = node(d.get("down_type") or "stock", d.get("down"))
    con.execute(
        "INSERT INTO industry_chain (up_type,up_id,down_type,down_id,relation,business_note,"
        "source_id,evidence_level,confidence,valid_from,valid_to,created_at,updated_at)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(up_type,up_id,down_type,down_id,relation)"
        " DO UPDATE SET business_note=COALESCE(excluded.business_note,business_note),"
        " confidence=excluded.confidence, updated_at=excluded.updated_at",
        (d.get("up_type") or "stock", up, d.get("down_type") or "stock", down,
         d.get("relation") or "供应", d.get("business_note"), sid,
         d.get("evidence_level") or "fact", float(d.get("confidence") or 0.7),
         d.get("valid_from") or today(), d.get("valid_to"), now(), now()))
    return "ok"


def add_ai_analysis(con, d, batch_id=None):
    con.execute(
        "INSERT INTO ai_analyses (target_type,target_id,question,conclusion,confidence,"
        "model_version,prompt_version,evidence_refs,is_current,created_at)"
        " VALUES (?,?,?,?,?,?,?,?,1,?)",
        (d.get("target_type") or "stock", str(d.get("target_id") or ""), d.get("question"),
         d.get("conclusion") or "", float(d.get("confidence") or 0.6), d.get("model_version"),
         d.get("prompt_version"), json.dumps(d.get("evidence_refs") or [], ensure_ascii=False), now()))
    return "ok"


# ===================================================================== ingest
# 证据纪律：标为「事实」但没有来源的记录，一律降级为「推断」并压低可信度。
# 这是写入层的硬约束，防止把未经核实的判断当成事实留在库里。
POLICY_TABLES = ["stocks", "concepts", "stock_concepts", "industry_chain", "company_business",
                 "financials", "metrics", "notes", "events", "reports", "stock_relations"]
POLICY_HAS_REVIEW = {"stocks", "concepts", "notes", "events", "reports"}


def enforce_evidence_policy(con, batch_id=None):
    """把「fact 且无来源」的记录降级为 inference，并记录到 changelog。返回各表修正条数。"""
    fixed = {}
    for t in POLICY_TABLES:
        rows = con.execute(
            f"SELECT rowid, COALESCE(confidence,0.8) AS c FROM {t}"
            f" WHERE evidence_level='fact' AND source_id IS NULL").fetchall()
        if not rows:
            continue
        for rid, conf in rows:
            new_conf = min(float(conf), 0.6)
            if t in POLICY_HAS_REVIEW:
                con.execute(
                    f"UPDATE {t} SET evidence_level='inference', confidence=?,"
                    f" review_status='pending', updated_at=? WHERE rowid=?",
                    (new_conf, now(), rid))
            else:
                con.execute(
                    f"UPDATE {t} SET evidence_level='inference', confidence=?, updated_at=?"
                    f" WHERE rowid=?", (new_conf, now(), rid))
            _log(con, t, rid, "correct", "evidence_level", "fact", "inference",
                 reason="无来源，证据纪律自动降级", actor="policy", batch_id=batch_id)
        fixed[t] = len(rows)
    return fixed


def upsert_source(con, d, batch_id=None):
    """预建来源记录，返回 id，供大批量关联用 source_id 直接引用。"""
    f = d.get("fingerprint") or fp(d.get("kind"), d.get("title"), d.get("url"), d.get("publish_date"))
    row = con.execute("SELECT id FROM sources WHERE fingerprint=?", (f,)).fetchone()
    if row:
        return row[0], "dup", []
    cur = con.execute(
        "INSERT INTO sources (kind,title,publisher,author,url,publish_date,raw_excerpt,locator,"
        "credibility,lang,fingerprint,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (d.get("kind") or "新闻", d.get("title") or "未命名来源", d.get("publisher"), d.get("author"),
         d.get("url"), d.get("publish_date") or today(), d.get("raw_excerpt"), d.get("locator"),
         d.get("credibility") or "B", d.get("lang") or "zh", f, now(), now()))
    return cur.lastrowid, "new", []


INGEST_MAP = [
    ("sources", upsert_source),
    ("stocks", upsert_stock), ("concepts", upsert_concept), ("links", link_stock_concept),
    ("notes", upsert_note), ("events", upsert_event), ("reports", upsert_report),
    ("business", upsert_business), ("financials", upsert_financial), ("metrics", upsert_metric),
    ("views", upsert_view), ("stock_relations", upsert_stock_relation),
    ("concept_relations", upsert_concept_relation), ("industries", upsert_industry),
    ("stock_industries", upsert_stock_industry), ("chain", upsert_chain),
    ("ai_analyses", add_ai_analysis),
]


def ingest(con, data, actor="ai"):
    global SILENT_LOG
    b = data.get("batch") or {}
    if b.get("quiet_changelog"):
        SILENT_LOG = True
    cur = con.execute("INSERT INTO batches (date,summary,raw_text,counts,status,created_at)"
                      " VALUES (?,?,?,?, 'ok', ?)",
                      (b.get("date") or today(), b.get("summary"), b.get("raw"),
                       json.dumps({}, ensure_ascii=False), now()))
    bid = cur.lastrowid
    rep, errors, conflicts = {}, [], []
    for key, fn in INGEST_MAP:
        items = data.get(key) or []
        rep[key] = {}
        for it in items:
            try:
                res = fn(con, it, bid)
                status = res[1] if isinstance(res, tuple) else "ok"
                rep[key][status] = rep[key].get(status, 0) + 1
                if isinstance(res, tuple) and len(res) > 2 and res[2]:
                    conflicts.append({"entity": key, "item": it.get("code") or it.get("name")
                                      or it.get("title"), "fields": res[2]})
            except Exception as e:  # 入库失败记录，不中断整批
                errors.append({"entity": key, "item": str(it)[:120], "error": str(e)})
                rep[key]["error"] = rep[key].get("error", 0) + 1
    con.execute("UPDATE batches SET counts=?, status=?, error=? WHERE id=?",
                (json.dumps(rep, ensure_ascii=False),
                 "partial" if errors else "ok",
                 json.dumps(errors, ensure_ascii=False) if errors else None, bid))
    policy_fixed = enforce_evidence_policy(con, bid)
    con.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('last_ingest',?)", (now(),))
    con.commit()
    SILENT_LOG = False
    return {"ok": True, "batch_id": bid, "report": rep, "errors": errors,
            "conflicts": conflicts, "policy_fixed": policy_fixed}


def cmd_ingest(args):
    with open(args.file, encoding="utf-8") as f:
        data = json.load(f)
    con = connect()
    init_db(con)
    print(json.dumps(ingest(con, data), ensure_ascii=False, indent=2))


# ===================================================================== App 回传
def apply_ops(con, ops):
    """App 端编辑：[{op: upsert|delete|verify, table, data}]"""
    rep = {}
    for op in ops or []:
        t, d, action = op.get("table"), op.get("data") or {}, op.get("op")
        if action == "delete":
            if t == "notes":
                con.execute("DELETE FROM notes WHERE id=?", (d.get("id"),))
            elif t == "events":
                con.execute("DELETE FROM events WHERE id=?", (d.get("id"),))
            elif t == "reports":
                con.execute("DELETE FROM reports WHERE id=?", (d.get("id"),))
            elif t == "metrics":
                con.execute("DELETE FROM metrics WHERE id=?", (d.get("id"),))
            elif t == "financials":
                con.execute("DELETE FROM financials WHERE id=?", (d.get("id"),))
            elif t == "business":
                con.execute("DELETE FROM company_business WHERE id=?", (d.get("id"),))
            elif t == "views":
                con.execute("DELETE FROM views WHERE id=?", (d.get("id"),))
            elif t == "links":
                cid = con.execute("SELECT id FROM concepts WHERE name=?", (d.get("concept"),)).fetchone()
                if cid:
                    con.execute("UPDATE stock_concepts SET is_active=0, valid_to=?, updated_at=?"
                                " WHERE code=? AND cid=?", (today(), now(), norm_code(d.get("code")), cid[0]))
            rep["deleted"] = rep.get("deleted", 0) + 1
            continue
        if action == "verify":
            table = {"stocks": "stocks", "concepts": "concepts", "notes": "notes", "events": "events",
                     "reports": "reports", "metrics": "metrics", "financials": "financials",
                     "business": "company_business", "views": "views"}.get(t)
            if table:
                key = "code" if t == "stocks" else "id"
                con.execute(f"UPDATE {table} SET review_status=?, updated_at=? WHERE {key}=?",
                            ("approved" if d.get("verified") else "pending", now(), d.get(key)))
                _log(con, t, d.get(key), "correct", "review_status", "",
                     "approved" if d.get("verified") else "pending", actor="user")
                rep["verified"] = rep.get("verified", 0) + 1
            continue
        fn = dict(INGEST_MAP).get(t)
        if fn:
            fn(con, d)
        elif t == "links":
            link_stock_concept(con, d)
        rep[t] = rep.get(t, 0) + 1
    policy_fixed = enforce_evidence_policy(con)
    con.execute("INSERT OR REPLACE INTO meta(k,v) VALUES('last_merge',?)", (now(),))
    con.commit()
    return {"ok": True, "report": rep, "policy_fixed": policy_fixed}


def cmd_merge(args):
    with open(args.file, encoding="utf-8") as f:
        data = json.load(f)
    con = connect()
    init_db(con)
    print(json.dumps(apply_ops(con, data.get("ops")), ensure_ascii=False, indent=2))


def cmd_review(args):
    """人工审核：[{table, id|code, action: approve|reject|correct, data}]"""
    with open(args.file, encoding="utf-8") as f:
        items = json.load(f)
    con = connect()
    init_db(con)
    tables = {"stocks": ("stocks", "code"), "concepts": ("concepts", "id"), "notes": ("notes", "id"),
              "events": ("events", "id"), "reports": ("reports", "id"), "metrics": ("metrics", "id"),
              "financials": ("financials", "id"), "business": ("company_business", "id"),
              "views": ("views", "id"), "links": ("stock_concepts", "id")}
    rep = {}
    for it in items if isinstance(items, list) else items.get("items", []):
        t = it.get("table")
        if t not in tables:
            continue
        table, key = tables[t]
        rid = it.get("id") if key == "id" else it.get("code")
        act = it.get("action")
        if act in ("approve", "reject"):
            con.execute(f"UPDATE {table} SET review_status=?, updated_at=? WHERE {key}=?",
                        ("approved" if act == "approve" else "rejected", now(), rid))
            _log(con, t, rid, "correct", "review_status", "", act, actor="user")
            rep[act] = rep.get(act, 0) + 1
        elif act == "correct":
            for k, v in (it.get("data") or {}).items():
                old = con.execute(f"SELECT {k} FROM {table} WHERE {key}=?", (rid,)).fetchone()
                if old is None:
                    continue
                con.execute(f"UPDATE {table} SET {k}=?, updated_at=? WHERE {key}=?", (v, now(), rid))
                _log(con, t, rid, "correct", k, old[0], v, reason=it.get("reason"), actor="user")
            rep["correct"] = rep.get("correct", 0) + 1
    con.commit()
    print(json.dumps({"ok": True, "report": rep}, ensure_ascii=False, indent=2))


# ===================================================================== 快照
def build_snapshot(con):
    def rows(sql, *p):
        return [dict(r) for r in con.execute(sql, p).fetchall()]

    snap = {
        "meta": {"schema": SCHEMA_VERSION, "generated_at": now(), "date": today(), "source": "stockdb"},
        "stocks": rows("SELECT * FROM stocks ORDER BY code"),
        "concepts": rows("SELECT * FROM concepts ORDER BY category, heat DESC, name"),
        "links": rows("SELECT * FROM stock_concepts ORDER BY code"),
        "link_history": rows("SELECT * FROM stock_concept_history ORDER BY id DESC LIMIT 400"),
        "concept_relations": rows("SELECT * FROM concept_relations"),
        "industries": rows("SELECT * FROM industries ORDER BY name"),
        "stock_industries": rows("SELECT * FROM stock_industries"),
        "chain": rows("SELECT * FROM industry_chain ORDER BY id DESC"),
        "business": rows("SELECT * FROM company_business ORDER BY code, kind, name"),
        "financials": rows("SELECT * FROM financials ORDER BY code, period DESC, item"),
        "metrics": rows("SELECT * FROM metrics ORDER BY code, category, name, date DESC"),
        "notes": rows("SELECT * FROM notes ORDER BY date DESC, id DESC"),
        "note_stocks": rows("SELECT * FROM note_stocks"),
        "note_concepts": rows("SELECT * FROM note_concepts"),
        "excerpts": rows("SELECT * FROM excerpts ORDER BY nid, seq"),
        "excerpt_stocks": rows("SELECT * FROM excerpt_stocks"),
        "excerpt_concepts": rows("SELECT * FROM excerpt_concepts"),
        "events": rows("SELECT * FROM events ORDER BY date DESC, id DESC"),
        "event_stocks": rows("SELECT * FROM event_stocks"),
        "event_concepts": rows("SELECT * FROM event_concepts"),
        "reports": rows("SELECT * FROM reports ORDER BY date DESC, id DESC"),
        "report_stocks": rows("SELECT * FROM report_stocks"),
        "report_concepts": rows("SELECT * FROM report_concepts"),
        "views": rows("SELECT * FROM views ORDER BY id DESC"),
        "stock_relations": rows("SELECT * FROM stock_relations"),
        "sources": rows("SELECT * FROM sources ORDER BY id DESC LIMIT 4000"),
        "tags": rows("SELECT * FROM tags"),
        "entity_tags": rows("SELECT * FROM entity_tags"),
        "ai_analyses": rows("SELECT * FROM ai_analyses WHERE is_current=1 ORDER BY id DESC LIMIT 200"),
        "batches": rows("SELECT id,date,summary,counts,status,created_at FROM batches"
                        " ORDER BY id DESC LIMIT 90"),
        "changelog": rows("SELECT * FROM changelog ORDER BY id DESC LIMIT 400"),
        "conflicts": rows("SELECT * FROM conflicts WHERE status='open' ORDER BY id DESC LIMIT 100"),
    }
    m = snap["meta"]
    m["counts"] = {k: len(snap[k]) for k in (
        "stocks", "concepts", "links", "notes", "events", "reports", "financials", "metrics",
        "business", "views", "sources")}
    payload = json.dumps({k: v for k, v in snap.items() if k != "meta"},
                         ensure_ascii=False, separators=(",", ":"))
    m["hash"] = hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]
    return snap


def cmd_export(args):
    con = connect()
    # 只在空库时建表：schema.sql 里带 ALTER TABLE，对已存在的库重复执行会报
    # duplicate column name（如 expire_at）。导出是只读动作，不该改写 schema。
    has_tables = con.execute(
        "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name='stocks'").fetchone()[0]
    if not has_tables:
        init_db(con)
    snap = build_snapshot(con)
    os.makedirs(os.path.dirname(SNAPSHOT_PATH), exist_ok=True)
    with open(SNAPSHOT_PATH, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps({"ok": True, "path": SNAPSHOT_PATH,
                      "size_kb": round(os.path.getsize(SNAPSHOT_PATH) / 1024, 1),
                      "meta": snap["meta"]}, ensure_ascii=False, indent=2))


def cmd_setlink(args):
    os.makedirs(os.path.dirname(SYNC_LINK_PATH), exist_ok=True)
    with open(SYNC_LINK_PATH, "w", encoding="utf-8") as f:
        f.write(f"{now()}\t{args.url}\t{args.note or ''}\n")
    print(f"已记录同步链接：{args.url}")


# ===================================================================== 查询
def _rows(con, sql, *p):
    if len(p) == 1 and isinstance(p[0], (list, tuple)):
        p = tuple(p[0])
    return [dict(r) for r in con.execute(sql, p).fetchall()]


def timeline(con, code=None, cid=None, kinds=None, since=None, until=None, limit=200):
    """资料 / 事件 / 研报 时间线。kinds 可选 note/event/report。"""
    out = []

    def add(kind, rows):
        for r in rows:
            r["kind"] = kind
            out.append(r)

    def rng(alias):
        sql, params = "", []
        if since:
            sql += f" AND {alias}.date >= ?"
            params.append(since)
        if until:
            sql += f" AND {alias}.date <= ?"
            params.append(until)
        return sql, params

    want = set(kinds or ["note", "event", "report"])
    for kind, table, alias, jt, jcol, idcol in (
            ("note", "notes", "n", "note_stocks", "nid", "code"),
            ("event", "events", "e", "event_stocks", "eid", "code"),
            ("report", "reports", "r", "report_stocks", "rid", "code")):
        if kind not in want:
            continue
        extra, params = rng(alias)
        if code:
            add(kind, _rows(con, f"SELECT {alias}.* FROM {table} {alias} JOIN {jt} j ON j.{jcol}={alias}.id"
                                 f" WHERE j.code=?{extra} ORDER BY {alias}.date DESC", code, *params))
        if cid is not None:
            jt2 = {"note": "note_concepts", "event": "event_concepts", "report": "report_concepts"}[kind]
            extra2, params2 = rng(alias)
            add(kind, _rows(con, f"SELECT {alias}.* FROM {table} {alias} JOIN {jt2} j ON j.{jcol}={alias}.id"
                                 f" WHERE j.cid=?{extra2} ORDER BY {alias}.date DESC", cid, *params2))
    out.sort(key=lambda r: (r.get("date") or "", r.get("id") or 0), reverse=True)
    return out[:limit]


def query_stock(con, ident):
    code = stock_code(con, ident)
    if not code:
        return None
    s = dict(con.execute("SELECT * FROM stocks WHERE code=?", (code,)).fetchone())
    res = {"stock": s}
    res["concepts"] = _rows(con,
        "SELECT sc.*, c.name AS concept_name, c.category, c.definition FROM stock_concepts sc"
        " JOIN concepts c ON c.id=sc.cid WHERE sc.code=? ORDER BY sc.is_active DESC, sc.strength", code)
    res["business"] = _rows(con, "SELECT * FROM company_business WHERE code=? ORDER BY kind, name", code)
    res["financials"] = _rows(con, "SELECT * FROM financials WHERE code=? ORDER BY period DESC, item", code)
    res["metrics"] = _rows(con, "SELECT * FROM metrics WHERE code=? ORDER BY category, name, date DESC", code)
    res["industries"] = _rows(con,
        "SELECT si.*, i.name AS industry_name FROM stock_industries si JOIN industries i ON i.id=si.iid"
        " WHERE si.code=?", code)
    res["relations"] = _rows(con,
        "SELECT * FROM stock_relations WHERE code_a=? OR code_b=?", code, code)
    res["chain"] = _rows(con,
        "SELECT * FROM industry_chain WHERE (up_type='stock' AND up_id=?)"
        " OR (down_type='stock' AND down_id=?)", code, code)
    res["views"] = _rows(con, "SELECT * FROM views WHERE code=? ORDER BY is_current DESC, id DESC", code)
    res["ai"] = _rows(con, "SELECT * FROM ai_analyses WHERE target_type='stock' AND target_id=?"
                     " ORDER BY id DESC LIMIT 20", code)
    res["timeline"] = timeline(con, code=code)
    res["tags"] = _rows(con, "SELECT t.name FROM entity_tags et JOIN tags t ON t.id=et.tag_id"
                       " WHERE et.entity_type='stock' AND et.entity_id=?", code)
    res["changes"] = _rows(con, "SELECT * FROM changelog WHERE entity_type='stock' AND entity_id=?"
                          " ORDER BY id DESC LIMIT 50", code)
    return res


def query_concept(con, keyword):
    row = con.execute("SELECT * FROM concepts WHERE name LIKE ? OR alias LIKE ? OR keywords LIKE ?"
                      " ORDER BY heat DESC LIMIT 1", (f"%{keyword}%", f"%{keyword}%", f"%{keyword}%")).fetchone()
    if not row:
        return None
    cid = row["id"]
    res = {"concept": dict(row)}
    res["stocks"] = _rows(con,
        "SELECT sc.*, s.name AS stock_name, s.market, s.industry, s.price, s.mcap FROM stock_concepts sc"
        " JOIN stocks s ON s.code=sc.code WHERE sc.cid=? AND sc.is_active=1"
        " ORDER BY CASE sc.strength WHEN '核心' THEN 0 WHEN '相关' THEN 1 ELSE 2 END, sc.confidence DESC",
        cid)
    res["related_concepts"] = _rows(con,
        "SELECT cr.*, ca.name AS a_name, cb.name AS b_name FROM concept_relations cr"
        " JOIN concepts ca ON ca.id=cr.cid_a JOIN concepts cb ON cb.id=cr.cid_b"
        " WHERE cr.cid_a=? OR cr.cid_b=?", cid, cid)
    res["chain"] = _rows(con,
        "SELECT * FROM industry_chain WHERE (up_type='industry' AND up_id IN"
        " (SELECT CAST(iid AS TEXT) FROM stock_industries si JOIN stock_concepts sc ON sc.code=si.code"
        "  WHERE sc.cid=?)) OR (down_type='industry' AND down_id IN"
        " (SELECT CAST(iid AS TEXT) FROM stock_industries si JOIN stock_concepts sc ON sc.code=si.code"
        "  WHERE sc.cid=?)) LIMIT 60", cid, cid)
    res["views"] = _rows(con, "SELECT * FROM views WHERE cid=? ORDER BY id DESC", cid)
    res["history"] = _rows(con, "SELECT * FROM stock_concept_history WHERE cid=? ORDER BY id DESC LIMIT 80", cid)
    res["timeline"] = timeline(con, cid=cid)
    res["tags"] = _rows(con, "SELECT t.name FROM entity_tags et JOIN tags t ON t.id=et.tag_id"
                       " WHERE et.entity_type='concept' AND et.entity_id=?", str(cid))
    return res


_FTS_COLS = {
    "notes": ["title", "summary", "content", "source_name"],
    "events": ["title", "desc"],
    "reports": ["title", "org", "summary"],
    "views": ["title", "content"],
}


def _fts_ids(con, table, kw, limit=60):
    """≥3 字走 FTS5 trigram，<3 字退化为 LIKE。"""
    if len(kw) >= 3:
        try:
            return [r[0] for r in con.execute(
                f"SELECT rowid FROM {table}_fts WHERE {table}_fts MATCH ? LIMIT {limit}",
                (f'"{kw}"',)).fetchall()]
        except Exception:
            pass
    cols = _FTS_COLS.get(table, ["title"])
    sql = (f"SELECT id FROM {table} WHERE "
           + " OR ".join(f"COALESCE({c},'') LIKE ?" for c in cols)
           + f" LIMIT {limit}")
    return [r[0] for r in con.execute(sql, (f"%{kw}%",) * len(cols)).fetchall()]


def search(con, kw, types=None, limit=40):
    like = f"%{kw}%"
    out = {}
    if not types or "stocks" in types:
        out["stocks"] = _rows(con,
            "SELECT * FROM stocks WHERE code LIKE ? OR name LIKE ? OR alias LIKE ? OR pinyin LIKE ?"
            " OR pinyin_full LIKE ? OR industry LIKE ? OR profile LIKE ? OR my_view LIKE ?"
            " LIMIT ?", (like,) * 8 + (limit,))
    if not types or "concepts" in types:
        out["concepts"] = _rows(con,
            "SELECT * FROM concepts WHERE name LIKE ? OR alias LIKE ? OR keywords LIKE ?"
            " OR definition LIKE ? OR chain_note LIKE ? OR category LIKE ? LIMIT ?", (like,) * 6 + (limit,))
    if not types or "notes" in types:
        ids = _fts_ids(con, "notes", kw, limit)
        out["notes"] = _rows(con, f"SELECT * FROM notes WHERE id IN ({','.join('?' * len(ids)) or 'NULL'})"
                            " ORDER BY date DESC", *ids) if ids else []
    if not types or "events" in types:
        ids = _fts_ids(con, "events", kw, limit)
        out["events"] = _rows(con, f"SELECT * FROM events WHERE id IN ({','.join('?' * len(ids)) or 'NULL'})"
                             " ORDER BY date DESC", *ids) if ids else []
    if not types or "reports" in types:
        ids = _fts_ids(con, "reports", kw, limit)
        out["reports"] = _rows(con, f"SELECT * FROM reports WHERE id IN ({','.join('?' * len(ids)) or 'NULL'})"
                              " ORDER BY date DESC", *ids) if ids else []
    if not types or "views" in types:
        ids = _fts_ids(con, "views", kw, limit)
        out["views"] = _rows(con, f"SELECT * FROM views WHERE id IN ({','.join('?' * len(ids)) or 'NULL'})"
                            " ORDER BY id DESC", *ids) if ids else []
    if not types or "metrics" in types:
        out["metrics"] = _rows(con, "SELECT * FROM metrics WHERE name LIKE ? OR value_text LIKE ? LIMIT ?",
                               like, like, limit)
    if not types or "business" in types:
        out["business"] = _rows(con, "SELECT * FROM company_business WHERE name LIKE ? OR detail LIKE ?"
                               " LIMIT ?", like, like, limit)
    return out


def cmd_stock(args):
    con = connect()
    res = query_stock(con, args.ident)
    print(json.dumps(res, ensure_ascii=False, indent=2) if res else f"未找到股票：{args.ident}")


def cmd_concept(args):
    con = connect()
    res = query_concept(con, args.keyword)
    print(json.dumps(res, ensure_ascii=False, indent=2) if res else f"未找到概念：{args.keyword}")


def cmd_search(args):
    con = connect()
    print(json.dumps(search(con, args.keyword), ensure_ascii=False, indent=2))


def cmd_timeline(args):
    con = connect()
    code = stock_code(con, args.ident)
    if code:
        print(json.dumps(timeline(con, code=code, since=args.since, until=args.until),
                         ensure_ascii=False, indent=2))
        return
    row = con.execute("SELECT id FROM concepts WHERE name LIKE ?", (f"%{args.ident}%",)).fetchone()
    if row:
        print(json.dumps(timeline(con, cid=row[0], since=args.since, until=args.until),
                         ensure_ascii=False, indent=2))
    else:
        print(f"未找到对象：{args.ident}")


def cmd_changes(args):
    con = connect()
    sql = "SELECT * FROM changelog WHERE 1=1"
    p = []
    if args.since:
        sql += " AND ts >= ?"
        p.append(args.since)
    if args.entity:
        sql += " AND entity_type = ?"
        p.append(args.entity)
    sql += " ORDER BY id DESC LIMIT ?"
    p.append(args.limit)
    print(json.dumps(_rows(con, sql, *p), ensure_ascii=False, indent=2))


def cmd_conflicts(args):
    con = connect()
    print(json.dumps(_rows(con, "SELECT * FROM conflicts WHERE status='open' ORDER BY id DESC"),
                     ensure_ascii=False, indent=2))


def cmd_policy(args):
    """证据纪律检查与修正：fact 且无来源 → 降级为 inference。"""
    con = connect()
    init_db(con)
    before = {t: con.execute(f"SELECT COUNT(*) FROM {t} WHERE evidence_level='fact'"
                             f" AND source_id IS NULL").fetchone()[0] for t in POLICY_TABLES}
    fixed = enforce_evidence_policy(con)
    con.commit()
    after = {t: con.execute(f"SELECT COUNT(*) FROM {t} WHERE evidence_level='fact'"
                            f" AND source_id IS NULL").fetchone()[0] for t in POLICY_TABLES}
    print(json.dumps({"ok": True, "before": {k: v for k, v in before.items() if v},
                      "fixed": fixed,
                      "after": {k: v for k, v in after.items() if v}},
                     ensure_ascii=False, indent=2))


def cmd_stats(args):
    con = connect()
    init_db(con)

    def c(sql):
        return con.execute(sql).fetchone()[0]

    print(json.dumps({
        "stocks": c("SELECT COUNT(*) FROM stocks"),
        "concepts": c("SELECT COUNT(*) FROM concepts"),
        "links_active": c("SELECT COUNT(*) FROM stock_concepts WHERE is_active=1"),
        "link_history": c("SELECT COUNT(*) FROM stock_concept_history"),
        "concept_relations": c("SELECT COUNT(*) FROM concept_relations"),
        "industries": c("SELECT COUNT(*) FROM industries"),
        "chain": c("SELECT COUNT(*) FROM industry_chain"),
        "business": c("SELECT COUNT(*) FROM company_business"),
        "financials": c("SELECT COUNT(*) FROM financials"),
        "metrics": c("SELECT COUNT(*) FROM metrics"),
        "notes": c("SELECT COUNT(*) FROM notes"),
        "events": c("SELECT COUNT(*) FROM events"),
        "reports": c("SELECT COUNT(*) FROM reports"),
        "views": c("SELECT COUNT(*) FROM views"),
        "stock_relations": c("SELECT COUNT(*) FROM stock_relations"),
        "sources": c("SELECT COUNT(*) FROM sources"),
        "tags": c("SELECT COUNT(*) FROM tags"),
        "changelog": c("SELECT COUNT(*) FROM changelog"),
        "open_conflicts": c("SELECT COUNT(*) FROM conflicts WHERE status='open'"),
        "pending_review": c("SELECT COUNT(*) FROM notes WHERE review_status='pending'")
        + c("SELECT COUNT(*) FROM events WHERE review_status='pending'")
        + c("SELECT COUNT(*) FROM concepts WHERE review_status='pending'"),
        "last_ingest": (con.execute("SELECT v FROM meta WHERE k='last_ingest'").fetchone() or ["-"])[0],
        "db_path": DB_PATH,
    }, ensure_ascii=False, indent=2))


def main():
    p = argparse.ArgumentParser(description="股票模型数据库 v5")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init").set_defaults(fn=lambda a: (init_db(connect()), print("数据库就绪 v5"))[1])
    a = sub.add_parser("ingest"); a.add_argument("file"); a.set_defaults(fn=cmd_ingest)
    a = sub.add_parser("merge"); a.add_argument("file"); a.set_defaults(fn=cmd_merge)
    a = sub.add_parser("review"); a.add_argument("file"); a.set_defaults(fn=cmd_review)
    sub.add_parser("export").set_defaults(fn=cmd_export)
    a = sub.add_parser("setlink"); a.add_argument("url"); a.add_argument("--note"); a.set_defaults(fn=cmd_setlink)
    a = sub.add_parser("stock"); a.add_argument("ident"); a.set_defaults(fn=cmd_stock)
    a = sub.add_parser("concept"); a.add_argument("keyword"); a.set_defaults(fn=cmd_concept)
    a = sub.add_parser("search"); a.add_argument("keyword"); a.set_defaults(fn=cmd_search)
    a = sub.add_parser("timeline"); a.add_argument("ident"); a.add_argument("--since"); a.add_argument("--until"); a.set_defaults(fn=cmd_timeline)
    a = sub.add_parser("changes"); a.add_argument("--since"); a.add_argument("--entity"); a.add_argument("--limit", type=int, default=100); a.set_defaults(fn=cmd_changes)
    sub.add_parser("conflicts").set_defaults(fn=cmd_conflicts)
    sub.add_parser("stats").set_defaults(fn=cmd_stats)
    sub.add_parser("policy").set_defaults(fn=cmd_policy)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
