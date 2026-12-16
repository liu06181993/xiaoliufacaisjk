#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 前置自检（未就绪就停，绝不用旧数据冒充当日结论）。

每项检查返回 {name, ok, detail, evidence}；any not ok → 退出码 2。
"""
import datetime as dt


def _days_between(a, b):
    try:
        return (dt.date.fromisoformat(b) - dt.date.fromisoformat(a)).days
    except Exception:
        return None


def check(con, run_date, cfg):
    r = cfg["readiness"]
    out = []

    def add(name, ok, detail, evidence=None):
        out.append({"name": name, "ok": bool(ok), "detail": detail, "evidence": evidence})

    # 1) 目标日是否为交易日（库内 index_daily 有该日即视为交易日）
    idx = con.execute("SELECT COUNT(DISTINCT code) n FROM index_daily WHERE date=?",
                      (run_date,)).fetchone()
    idx_n = idx["n"] if idx else 0
    add("index_daily 当日", idx_n >= int(r["index_min_codes"]),
        "目标日 %s 指数 %d 个（要求 ≥%d）" % (run_date, idx_n, int(r["index_min_codes"])),
        {"rows": idx_n})

    # 2) 个股行情当日
    q = con.execute("SELECT COUNT(*) n FROM quotes_daily WHERE date=?", (run_date,)).fetchone()
    q_n = q["n"] if q else 0
    add("quotes_daily 当日", q_n >= int(r["quotes_min_rows"]),
        "目标日 %s 个股行情 %d 条（要求 ≥%d）" % (run_date, q_n, int(r["quotes_min_rows"])),
        {"rows": q_n})

    # 3) 研报新鲜度
    rep = con.execute("SELECT MAX(COALESCE(published_at, date)) d, COUNT(*) n FROM reports").fetchone()
    rep_d = (rep["d"] or "")[:10] if rep else ""
    gap = _days_between(rep_d, run_date) if rep_d else None
    ok = bool(rep_d) and gap is not None and gap <= int(r["reports_max_staleness_days"])
    add("reports 新鲜度", ok,
        "最新研报 %s，距目标日 %s 天（容忍 %d）" % (rep_d or "无", gap, int(r["reports_max_staleness_days"])),
        {"latest": rep_d, "total": rep["n"] if rep else 0})

    # 4) 资料（notes）新鲜度
    nt = con.execute("SELECT MAX(date) d, COUNT(*) n FROM notes").fetchone()
    nt_d = (nt["d"] or "")[:10] if nt else ""
    gap = _days_between(nt_d, run_date) if nt_d else None
    ok = bool(nt_d) and gap is not None and gap <= int(r["notes_max_staleness_days"])
    add("notes 新鲜度", ok,
        "最新资料 %s，距目标日 %s 天（容忍 %d）" % (nt_d or "无", gap, int(r["notes_max_staleness_days"])),
        {"latest": nt_d, "total": nt["n"] if nt else 0})

    # 5) 事件新鲜度
    ev = con.execute("SELECT MAX(date) d, COUNT(*) n FROM events").fetchone()
    ev_d = (ev["d"] or "")[:10] if ev else ""
    gap = _days_between(ev_d, run_date) if ev_d else None
    ok = bool(ev_d) and gap is not None and gap <= int(r["events_max_staleness_days"])
    add("events 新鲜度", ok,
        "最新事件 %s，距目标日 %s 天（容忍 %d）" % (ev_d or "无", gap, int(r["events_max_staleness_days"])),
        {"latest": ev_d, "total": ev["n"] if ev else 0})

    # 6) 日线缓存（bar_cache）——允许落后 1 个交易日，但会降置信度并写进数据质量报告
    bar = con.execute("SELECT COUNT(*) n FROM bar_cache WHERE code NOT LIKE '#%'").fetchone()
    bar_n = bar["n"] if bar else 0
    latest = None
    if bar_n:
        row = con.execute("SELECT bars FROM bar_cache WHERE code NOT LIKE '#%' LIMIT 1").fetchone()
        try:
            import json as _json
            latest = _json.loads(row["bars"])[-1][0]
            latest = "%s-%s-%s" % (latest[:4], latest[4:6], latest[6:8])
        except Exception:
            latest = None
    gap = _days_between(latest, run_date) if latest else None
    ok = bool(latest) and gap is not None and gap <= 1
    add("bar_cache 日线", ok,
        "日线缓存 %d 只，最新 %s，距目标日 %s 天（容忍 1）" % (bar_n, latest or "无", gap),
        {"codes": bar_n, "latest": latest})

    # 7) 库结构
    have = {x[0] for x in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'rec_%'")}
    need = {"rec_runs", "rec_items", "rec_evidence", "rec_tracking"}
    add("schema v14 表", need <= have,
        "缺少表：%s" % ("、".join(sorted(need - have)) or "无"),
        {"have": sorted(have)})

    return out


def summarize(checks):
    bad = [c for c in checks if not c["ok"]]
    if not bad:
        return True, "前置自检通过（%d 项）" % len(checks)
    lines = ["未就绪：%d/%d 项未通过" % (len(bad), len(checks))]
    for c in bad:
        lines.append("  - %s：%s" % (c["name"], c["detail"]))
    return False, "\n".join(lines)
