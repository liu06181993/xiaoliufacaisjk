#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""研报 JSON 包入库前校验 v2（严格版）：格式 + 真实日历 + 类型/长度/范围 + 包级上限。

设计（对齐 v9.4 源码审查建议 3，不引入 JSON Schema 依赖）：
  - 规则即代码：每个字段一条 check_*，错误信息统一「第 n 条 (id=…) 字段 路径：原因，实际值」；
  - 日期必须是真实日历日（2026-02-30 会被拒），不是只看正则；
  - 取字符串前先判类型，错误类型不会再让校验器崩掉；
  - 包级：schema_version / 文件大小 / 记录数 / 附件路径 上限；
  - 外键：给了 --db 才查库（stocks.code / concepts.id），不给则只做格式校验。

用法：
  python3 tools/report_agent/validate_pack.py pack.json
  python3 tools/report_agent/validate_pack.py pack.json --db db/stock.db
  python3 tools/report_agent/validate_pack.py pack.json --max-bytes 52428800 --max-items 5000
退出码：0=OK；1=校验错误；2=文件/解析/包级错误。
"""
import argparse
import datetime as dt
import json
import pathlib
import re
import sqlite3
import sys

CODE_RE = re.compile(r"^\d{6}\.(SH|SZ|BJ)$")
ROLES = {"primary", "primary_coverage", "material", "incidental"}
REPORT_TYPES = {"first_coverage", "company_deep", "earnings_review", "industry_deep",
                "morning_meeting", "strategy", "other",
                "company", "earnings", "industry", "morning", "weekly"}
PARSE_STATUS = {"parsed", "partial", "needs_review", "failed"}
ACCESS_LEVEL = {"public_metadata", "licensed_fulltext", "link_only", "restricted"}
STATUSES = {"active", "withdrawn"}
REVISION_METRICS = {"rating", "target_price", "revenue", "net_profit", "eps"}
FY_BASIS = {"publish_date", "report_date", "query_window_end", "manual"}
FY_STATUS = {"pending", "verified", "disputed"}
URL_RE = re.compile(r"^https?://", re.IGNORECASE)
FY_RE = re.compile(r"^(\d{4})E$")

MAX_BYTES = 50 * 1024 * 1024
MAX_ITEMS = 5000
LIMITS = {"title": 200, "org": 80, "summary": 20000, "max_key_points": 50,
          "key_point": 1000, "max_analysts": 60, "analyst": 40,
          "url": 2000, "max_attachments": 10, "attachment": 300}
RANGES = {
    "target_price": (0, 100000),
    "target_price_from": (0, 100000),
    "revenue": (-1e7, 1e7),
    "net_profit": (-1e7, 1e7),
    "eps": (-1000, 1000),
    "pe": (-10000, 10000),
}
REPORT_NUMERIC = ("target_price", "target_price_from")
FORECAST_NUMERIC = ("revenue", "net_profit", "eps", "pe")


# ------------------------------------------------------------------ 基础工具
def as_str(value):
    """安全取字符串：非 str 返回 None（绝不抛 AttributeError）。"""
    return value if isinstance(value, str) else None


def clip(value, n=80):
    s = value if isinstance(value, str) else repr(value)
    return s if len(s) <= n else s[:n] + "…"


def where(idx, item):
    rid = as_str(item.get("id")) or ""
    return "第 %d 条%s" % (idx, ("（id=%s）" % rid) if rid else "")


def err(errors, idx, item, path, msg, value=None):
    tail = "" if value is None else "，实际 %s" % clip(value)
    errors.append("%s 字段 %s：%s%s" % (where(idx, item), path, msg, tail))


def parse_iso(value):
    if isinstance(value, str) and value.endswith("Z"):
        value = value[:-1] + "+00:00"
    return dt.datetime.fromisoformat(value)


def is_real_date(value):
    """真实日历日：格式 + 存在性（2026-02-30 返回 False）。"""
    if not isinstance(value, str) or not re.match(r"^\d{4}-\d{2}-\d{2}$", value):
        return False
    try:
        dt.date.fromisoformat(value)
        return True
    except ValueError:
        return False


def check_date(errors, idx, item, field, value, required=False):
    if value is None or value == "":
        if required:
            err(errors, idx, item, field, "必填")
        return
    if not isinstance(value, str):
        err(errors, idx, item, field, "应为字符串（YYYY-MM-DD）", value)
        return
    if not is_real_date(value):
        err(errors, idx, item, field, "不是真实日历日期（YYYY-MM-DD）", value)


def check_iso(errors, idx, item, field, value):
    if value is None or value == "":
        return
    if not isinstance(value, str):
        err(errors, idx, item, field, "应为 ISO 8601 字符串", value)
        return
    try:
        parse_iso(value)
    except (ValueError, TypeError):
        err(errors, idx, item, field, "不是合法 ISO 8601 时间", value)


def check_url(errors, idx, item, field, value):
    if value is None or value == "":
        return
    if not isinstance(value, str):
        err(errors, idx, item, field, "应为字符串 URL", value)
        return
    v = value.strip()
    if not URL_RE.match(v):
        err(errors, idx, item, field, "只允许 http:// 或 https:// 开头", value)
        return
    rest = v.split("://", 1)[1]
    host = rest.split("/", 1)[0].split("?", 1)[0]
    if not host or "." not in host:
        err(errors, idx, item, field, "缺少有效主机名", value)
    if len(v) > LIMITS["url"]:
        err(errors, idx, item, field, "URL 超长（>%d）" % LIMITS["url"], len(v))


def check_str_len(errors, idx, item, field, value, limit, required=False):
    if value is None or value == "":
        if required:
            err(errors, idx, item, field, "必填")
        return
    if not isinstance(value, str):
        err(errors, idx, item, field, "应为字符串", value)
        return
    if len(value) > limit:
        err(errors, idx, item, field, "超长（>%d 字符）" % limit, len(value))


def check_numeric(errors, idx, item, path, field, value):
    if value is None or value == "":
        return
    full = path + "." + field if path else field
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        err(errors, idx, item, full, "应为数字（不接受数字字符串）", value)
        return
    lo, hi = RANGES.get(field, (None, None))
    if lo is not None and not (lo <= float(value) <= hi):
        err(errors, idx, item, full, "超出合理范围 %s..%s" % (lo, hi), value)


def check_code(errors, idx, item, path, code):
    if not isinstance(code, str) or not CODE_RE.match(code.strip().upper()):
        err(errors, idx, item, path + ".code", "股票代码应形如 600519.SH", code)
        return False
    return True


def check_fy(errors, idx, item, path, fy):
    m = FY_RE.match(fy if isinstance(fy, str) else "")
    if not m:
        err(errors, idx, item, path + ".fiscal_year", "应形如 2026E", fy)
        return None
    y = int(m.group(1))
    if not (1990 <= y <= 2100):
        err(errors, idx, item, path + ".fiscal_year", "年份超出 1990..2100", fy)
        return None
    return y


# ------------------------------------------------------------------ 分块校验
def validate_stocks(errors, idx, item, stocks):
    if stocks is None:
        return
    if not isinstance(stocks, list):
        err(errors, idx, item, "stocks", "应为数组", stocks)
        return
    for j, entry in enumerate(stocks, start=1):
        path = "stocks[%d]" % j
        if isinstance(entry, str):
            check_code(errors, idx, item, path, entry)
            continue
        if not isinstance(entry, dict):
            err(errors, idx, item, path, "应为字符串或对象", entry)
            continue
        check_code(errors, idx, item, path, entry.get("code"))
        role = entry.get("role") or "primary"
        if role not in ROLES:
            err(errors, idx, item, path + ".role", "应为 primary/material/incidental", role)
        ev = entry.get("evidence")
        if ev is not None and not isinstance(ev, str):
            err(errors, idx, item, path + ".evidence", "应为字符串", ev)
        elif isinstance(ev, str) and len(ev) > 500:
            err(errors, idx, item, path + ".evidence", "超长（>500 字符）", len(ev))


def validate_concepts(errors, idx, item, concepts, concept_ids):
    if concepts is not None:
        if not isinstance(concepts, list):
            err(errors, idx, item, "concepts", "应为数组", concepts)
        else:
            for j, entry in enumerate(concepts, start=1):
                path = "concepts[%d]" % j
                if not isinstance(entry, dict):
                    err(errors, idx, item, path, "应为对象（含 cid 或 name）", entry)
                    continue
                cid = entry.get("cid")
                name = entry.get("name")
                if cid is None and not (isinstance(name, str) and name.strip()):
                    err(errors, idx, item, path, "缺少 cid 或 name")
                if cid is not None and (isinstance(cid, bool) or not isinstance(cid, int)):
                    err(errors, idx, item, path + ".cid", "应为整数", cid)
                if name is not None:
                    check_str_len(errors, idx, item, path + ".name", name, 80)
                role = entry.get("role") or "primary"
                if role not in ROLES:
                    err(errors, idx, item, path + ".role", "应为 primary/material/incidental", role)
                conf = entry.get("confidence")
                if conf is not None and (isinstance(conf, bool)
                                         or not isinstance(conf, (int, float))
                                         or not 0 <= float(conf) <= 1):
                    err(errors, idx, item, path + ".confidence", "应为 0..1 的数字", conf)
                ev = entry.get("evidence")
                if ev is not None and not isinstance(ev, str):
                    err(errors, idx, item, path + ".evidence", "应为字符串", ev)
    if concept_ids is not None:
        if not isinstance(concept_ids, list) or any(
                isinstance(x, bool) or not isinstance(x, int) for x in concept_ids):
            err(errors, idx, item, "concept_ids", "应为整数数组", concept_ids)


def validate_forecasts(errors, idx, item, forecasts):
    if forecasts is None:
        return
    if not isinstance(forecasts, list):
        err(errors, idx, item, "forecasts", "应为数组", forecasts)
        return
    if len(forecasts) > 30:
        err(errors, idx, item, "forecasts", "条目过多（>30）", len(forecasts))
    seen = set()
    for j, f in enumerate(forecasts, start=1):
        path = "forecasts[%d]" % j
        if not isinstance(f, dict):
            err(errors, idx, item, path, "应为对象", f)
            continue
        check_code(errors, idx, item, path, f.get("code"))
        check_fy(errors, idx, item, path, f.get("fiscal_year"))
        key = (as_str(f.get("code")), as_str(f.get("fiscal_year")))
        if key in seen:
            err(errors, idx, item, path, "同一包内 code+fiscal_year 重复", key)
        seen.add(key)
        for field in FORECAST_NUMERIC:
            check_numeric(errors, idx, item, path, field, f.get(field))
        if all(f.get(k) in (None, "") for k in FORECAST_NUMERIC):
            err(errors, idx, item, path, "revenue/net_profit/eps/pe 至少一个非空")
        unit = f.get("unit")
        if unit is not None and not isinstance(unit, str):
            err(errors, idx, item, path + ".unit", "应为字符串", unit)
        basis = f.get("fiscal_year_basis")
        if basis is not None and basis not in FY_BASIS:
            err(errors, idx, item, path + ".fiscal_year_basis",
                "应为 %s" % "/".join(sorted(FY_BASIS)), basis)
        status = f.get("fiscal_year_status")
        if status is not None and status not in FY_STATUS:
            err(errors, idx, item, path + ".fiscal_year_status",
                "应为 %s" % "/".join(sorted(FY_STATUS)), status)


def validate_forecast_clears(errors, idx, item, clears):
    if clears is None:
        return
    if not isinstance(clears, list):
        err(errors, idx, item, "forecast_clears", "应为数组", clears)
        return
    for j, c in enumerate(clears, start=1):
        path = "forecast_clears[%d]" % j
        if not isinstance(c, dict):
            err(errors, idx, item, path, "应为对象", c)
            continue
        check_code(errors, idx, item, path, c.get("code"))
        check_fy(errors, idx, item, path, c.get("fiscal_year"))
        fields = c.get("fields")
        if not isinstance(fields, list) or not fields:
            err(errors, idx, item, path + ".fields",
                "应为非空数组（revenue/net_profit/eps/pe）", fields)
        else:
            bad = [x for x in fields if x not in FORECAST_NUMERIC]
            if bad:
                err(errors, idx, item, path + ".fields", "含非法字段", bad)
        rsn = c.get("reason")
        if rsn is not None and (not isinstance(rsn, str) or len(rsn) > 200):
            err(errors, idx, item, path + ".reason", "应为 ≤200 字符字符串", rsn)


def validate_revisions(errors, idx, item, revisions):
    if revisions is None:
        return
    if not isinstance(revisions, list):
        err(errors, idx, item, "revisions", "应为数组", revisions)
        return
    for j, rv in enumerate(revisions, start=1):
        path = "revisions[%d]" % j
        if not isinstance(rv, dict):
            err(errors, idx, item, path, "应为对象", rv)
            continue
        check_code(errors, idx, item, path, rv.get("code"))
        metric = rv.get("metric")
        if metric not in REVISION_METRICS:
            err(errors, idx, item, path + ".metric",
                "应为 rating/target_price/revenue/net_profit/eps", metric)
        check_iso(errors, idx, item, path + ".changed_at", rv.get("changed_at"))
        for field in ("old_value", "new_value", "note"):
            v = rv.get(field)
            if v is not None and not isinstance(v, str):
                err(errors, idx, item, path + "." + field, "应为字符串", v)


def validate_attachments(errors, idx, item, atts):
    if atts is None:
        return
    if not isinstance(atts, list):
        err(errors, idx, item, "attachments", "应为数组", atts)
        return
    if len(atts) > LIMITS["max_attachments"]:
        err(errors, idx, item, "attachments",
            "附件过多（>%d）" % LIMITS["max_attachments"], len(atts))
    for j, a in enumerate(atts, start=1):
        path = "attachments[%d]" % j
        val = a.get("path") if isinstance(a, dict) else a
        if not isinstance(val, str):
            err(errors, idx, item, path, "附件路径应为字符串", val)
            continue
        if len(val) > LIMITS["attachment"]:
            err(errors, idx, item, path, "路径超长", len(val))
        if val.startswith("/") or ".." in val.split("/"):
            err(errors, idx, item, path, "只允许包内相对路径，禁止绝对路径或 ..", val)


WARNINGS = []


def validate_item(idx, item, seen, errors):
    if not isinstance(item, dict):
        errors.append("第 %d 条：应为对象，实际 %s" % (idx, clip(item, 40)))
        return
    check_str_len(errors, idx, item, "title", item.get("title"), LIMITS["title"], required=True)
    check_str_len(errors, idx, item, "org", item.get("org"), LIMITS["org"], required=True)
    check_str_len(errors, idx, item, "summary", item.get("summary"), LIMITS["summary"])
    check_date(errors, idx, item, "date", item.get("date"), required=True)
    check_iso(errors, idx, item, "published_at", item.get("published_at"))
    check_iso(errors, idx, item, "collected_at", item.get("collected_at"))
    check_url(errors, idx, item, "url", item.get("url"))
    check_url(errors, idx, item, "canonical_url", item.get("canonical_url"))
    src = item.get("source")
    if src is not None and not isinstance(src, dict):
        err(errors, idx, item, "source", "应为对象", src)
    elif isinstance(src, dict):
        check_url(errors, idx, item, "source.url", src.get("url"))

    rid = item.get("id")
    if rid is not None and (not isinstance(rid, str) or not rid.strip()):
        err(errors, idx, item, "id", "应为非空字符串", rid)

    for field, allowed in (("report_type", REPORT_TYPES), ("parse_status", PARSE_STATUS),
                           ("access_level", ACCESS_LEVEL), ("status", STATUSES)):
        v = item.get(field)
        if v is not None and v not in allowed:
            err(errors, idx, item, field, "非法取值（应为 %s）" % "/".join(sorted(allowed)), v)

    for field in REPORT_NUMERIC:
        check_numeric(errors, idx, item, "", field, item.get(field))

    kp = item.get("key_points")
    if kp is not None:
        if not isinstance(kp, list):
            err(errors, idx, item, "key_points", "应为数组", kp)
        elif len(kp) > LIMITS["max_key_points"]:
            err(errors, idx, item, "key_points",
                "条目过多（>%d）" % LIMITS["max_key_points"], len(kp))
        else:
            for j, k in enumerate(kp, start=1):
                check_str_len(errors, idx, item, "key_points[%d]" % j, k,
                              LIMITS["key_point"], required=True)

    risks = item.get("risks")
    if risks is not None and not isinstance(risks, list):
        err(errors, idx, item, "risks", "应为数组", risks)

    analysts = item.get("analysts")
    if analysts is not None:
        if not isinstance(analysts, list):
            err(errors, idx, item, "analysts", "应为数组", analysts)
        elif len(analysts) > LIMITS["max_analysts"]:
            err(errors, idx, item, "analysts",
                "人数过多（>%d）" % LIMITS["max_analysts"], len(analysts))
        else:
            for j, a in enumerate(analysts, start=1):
                check_str_len(errors, idx, item, "analysts[%d]" % j, a,
                              LIMITS["analyst"], required=True)

    validate_stocks(errors, idx, item, item.get("stocks"))
    validate_concepts(errors, idx, item, item.get("concepts"), item.get("concept_ids"))
    validate_forecasts(errors, idx, item, item.get("forecasts"))
    validate_forecast_clears(errors, idx, item, item.get("forecast_clears"))
    validate_revisions(errors, idx, item, item.get("revisions"))
    validate_attachments(errors, idx, item, item.get("attachments"))

    # 批内唯一性：id / content_hash / (org, 标题, 日期)
    ch = as_str(item.get("content_hash"))
    if ch:
        if ("hash", ch) in seen:
            err(errors, idx, item, "content_hash", "本批重复", ch)
        seen.add(("hash", ch))
    if isinstance(rid, str) and rid.strip():
        if ("id", rid.strip()) in seen:
            err(errors, idx, item, "id", "本批重复", rid)
        seen.add(("id", rid.strip()))
    org = as_str(item.get("org")) or ""
    title = re.sub(r"\s+", " ", as_str(item.get("title")) or "").strip()
    date = as_str(item.get("date")) or ""
    if org and title and date:
        k = ("ott", "%s|%s|%s" % (org, title, date))
        if k in seen:
            # 源站会重复发布同标题同日期的不同 infoCode（如券商周报重发），只提示不入错
            WARNINGS.append("%s org/title/date：本批重复（同机构同标题同日期）" % where(idx, item))
        seen.add(k)


def check_foreign_keys(errors, items, db_path):
    """给了库才检查外键：股票代码、概念 id 是否在库（不存在即报错，可定位到记录）。"""
    con = sqlite3.connect("file:%s?mode=ro" % db_path, uri=True)
    codes = {r[0] for r in con.execute("SELECT code FROM stocks")}
    cids = {r[0] for r in con.execute("SELECT id FROM concepts")}
    for idx, item in enumerate(items, start=1):
        if not isinstance(item, dict):
            continue
        for j, s in enumerate(item.get("stocks") or [], start=1):
            code = (s.get("code") if isinstance(s, dict) else s)
            code = as_str(code or "")
            if code and code.upper() not in codes:
                err(errors, idx, item, "stocks[%d].code" % j, "库内无此股票（外键失败）", code)
        for j, c in enumerate(item.get("concepts") or [], start=1):
            if isinstance(c, dict) and isinstance(c.get("cid"), int) and c["cid"] not in cids:
                err(errors, idx, item, "concepts[%d].cid" % j, "库内无此概念 id（外键失败）", c["cid"])
        for j, cid in enumerate(item.get("concept_ids") or [], start=1):
            if isinstance(cid, int) and cid not in cids:
                err(errors, idx, item, "concept_ids[%d]" % j, "库内无此概念 id（外键失败）", cid)
        for j, f in enumerate(item.get("forecasts") or [], start=1):
            code = as_str((f or {}).get("code") or "")
            if code and code.upper() not in codes:
                err(errors, idx, item, "forecasts[%d].code" % j, "库内无此股票（外键失败）", code)


def main(argv):
    ap = argparse.ArgumentParser(description="研报 JSON 包入库前校验（严格版）")
    ap.add_argument("pack")
    ap.add_argument("--db", help="给了就校验外键（股票/概念是否在库）")
    ap.add_argument("--max-bytes", type=int, default=MAX_BYTES)
    ap.add_argument("--max-items", type=int, default=MAX_ITEMS)
    args = ap.parse_args(argv)

    p = pathlib.Path(args.pack)
    if not p.exists():
        print("错误：文件不存在：%s" % p)
        return 2
    size = p.stat().st_size
    if size > args.max_bytes:
        print("错误：包过大 %d 字节 > 上限 %d" % (size, args.max_bytes))
        return 2
    try:
        data = json.loads(p.read_text("utf-8"))
    except (ValueError, json.JSONDecodeError) as e:
        print("错误：JSON 解析失败：%s" % e)
        return 2

    if isinstance(data, dict):
        items = data.get("items")
        if not isinstance(items, list):
            print("错误：对象包必须含 items 数组")
            return 2
        ver = data.get("schema_version")
        if ver is not None and (isinstance(ver, bool) or not isinstance(ver, int)):
            print("错误：schema_version 应为整数，实际 %r" % (ver,))
            return 2
    elif isinstance(data, list):
        items = data
    else:
        print("错误：顶层应为数组或含 items 的对象")
        return 2

    if len(items) > args.max_items:
        print("错误：记录数 %d 超上限 %d" % (len(items), args.max_items))
        return 2

    errors, seen = [], set()
    WARNINGS.clear()
    for i, item in enumerate(items, start=1):
        validate_item(i, item, seen, errors)
    if args.db:
        if not pathlib.Path(args.db).exists():
            print("错误：--db 指向的库不存在：%s" % args.db)
            return 2
        check_foreign_keys(errors, items, args.db)

    if errors:
        print("校验未通过（%s，%d 条记录，%d 处错误）：" % (p.name, len(items), len(errors)))
        for e in errors[:200]:
            print("  - %s" % e)
        if len(errors) > 200:
            print("  … 其余 %d 处略" % (len(errors) - 200))
        return 1
    if WARNINGS:
        print("提示（不计错误，%d 处）：" % len(WARNINGS))
        for w in WARNINGS[:20]:
            print("  - %s" % w)
    print("OK：%s，%d 条记录通过校验%s" % (
        p.name, len(items), "（含外键）" if args.db else "（未查外键，可加 --db）"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
