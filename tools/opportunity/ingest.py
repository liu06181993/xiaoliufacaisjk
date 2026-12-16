#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 入库（步骤 8）。

不可变：rec_runs / rec_items / rec_evidence / rec_tracking 只 INSERT。
唯一允许的 UPDATE：把被新版本取代的旧条目 is_current 翻成 0（内容不改）。
幂等：同一 run_date 已有 status='ok' 的批次时，默认不重复生成（见 run_daily）。
"""
import hashlib
import json

from . import db as D


def _fp(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:20]


def existing_runs(con, run_date):
    return D.run_versions(con, run_date)


def next_version(con, run_date, force_new=False):
    """返回 (version, skip_reason)。已有 ok 批次且未 force → 跳过。"""
    runs = existing_runs(con, run_date)
    ok = [r for r in runs if r["status"] == "ok"]
    if ok and not force_new:
        return ok[-1]["version"], "run_date=%s 已有完成批次 v%d（%s），幂等跳过" % (
            run_date, ok[-1]["version"], ok[-1]["created_at"])
    return (max([r["version"] for r in runs]) + 1) if runs else 1, None


def write_run(con, run_date, version, cfg, snapshot, market_env, data_quality,
              status="ok", summary="", batch_id=None, trends=None):
    cur = con.execute(
        "INSERT INTO rec_runs(run_date,version,scoring_version,config_hash,weights_json,"
        "data_cutoff,market_state,risk_level,market_env_json,data_quality_json,trends_json,"
        "status,summary,batch_id,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (run_date, version, cfg["scoring_version"], cfg["_hash"],
         json.dumps(snapshot, ensure_ascii=False),
         market_env.get("data_cutoff"), market_env.get("state"), market_env.get("risk_level"),
         json.dumps(market_env, ensure_ascii=False),
         json.dumps(data_quality, ensure_ascii=False),
         json.dumps(trends or [], ensure_ascii=False),
         status, summary, batch_id, D.now()))
    run_id = cur.lastrowid
    D.log_change(con, "rec_run", run_id, "create", "run_date", None, run_date,
                 "scoring_version=%s config_hash=%s" % (cfg["scoring_version"], cfg["_hash"]),
                 batch_id=batch_id)
    return run_id


def _register_source(con, ev):
    """给证据在 sources 里落一条可追溯记录（按指纹去重）。"""
    title = ev.get("title") or ev.get("claim") or "（无标题）"
    fp = _fp(ev.get("src_kind"), ev.get("url") or "", title, ev.get("locator") or "")
    return D.ensure_source(
        con, ev.get("src_kind") or "资料", title[:200], ev.get("publisher"),
        url=ev.get("url"), publish_date=(ev.get("publish_date") or "")[:10] or None,
        locator=ev.get("locator"), credibility=ev.get("credibility") or "B",
        raw_excerpt=ev.get("excerpt"), fingerprint="rec:" + fp)


def write_items(con, run_id, run_date, items, batch_id):
    """写条目与证据。返回 {item_id: 证据数}。

    写入时同时落「业务主键」与「代理键」：
      · stock_code / concept_id / industry_id —— 代理键，随实体表重建漂移
      · industry_code（申万 801xxx）—— 板块条目的稳定业务主键，重建行业树后仍指向同一行业
    """
    out = {}
    try:
        _sv = con.execute("SELECT scoring_version FROM rec_runs WHERE id=?", (run_id,)).fetchone()
        run_sv = _sv[0] if _sv else None
    except Exception:
        run_sv = None
    for it in items:
        prev = con.execute(
            "SELECT id,run_id FROM rec_items WHERE kind=? AND ref_type=? AND ref_id=? "
            "AND is_current=1 ORDER BY id DESC LIMIT 1",
            (it["kind"], it["ref_type"], it["ref_id"])).fetchone()
        n_prev = con.execute(
            "SELECT COUNT(*) n FROM rec_items WHERE kind=? AND ref_type=? AND ref_id=?",
            (it["kind"], it["ref_type"], it["ref_id"])).fetchone()["n"]
        _kind = it["kind"]
        _rid = str(it["ref_id"])
        _isnum = _rid.isdigit()
        cur = con.execute(
            "INSERT INTO rec_items(run_id,kind,ref_type,ref_id,name,score_total,score_json,"
            "coverage,missing_dims,confidence,review_status,status,thesis,catalyst,linkage,"
            "fundamentals,risks,invalidation,watch_indicators,wait_condition,risk_reason,"
            "related_json,version,supersedes_id,is_current,created_at,"
            "stock_code,concept_id,industry_id,industry_code,industry_level,"
            "grade,horizon_days,score_version) VALUES("
            ":run_id,:kind,:ref_type,:ref_id,:name,:score_total,:score_json,:coverage,"
            ":missing_dims,:confidence,:review_status,:status,:thesis,:catalyst,:linkage,"
            ":fundamentals,:risks,:invalidation,:watch_indicators,:wait_condition,:risk_reason,"
            ":related_json,:version,:supersedes_id,1,:created_at,"
            ":stock_code,:concept_id,:industry_id,:industry_code,:industry_level,"
            ":grade,:horizon_days,:score_version)",
            {"run_id": run_id, "kind": it["kind"], "ref_type": it["ref_type"],
             "ref_id": it["ref_id"], "name": it["name"], "score_total": it["score_total"],
             "score_json": json.dumps(it["score"], ensure_ascii=False),
             "coverage": it["coverage"],
             "missing_dims": json.dumps(it["missing_dims"], ensure_ascii=False),
             "confidence": it["confidence"], "review_status": it["review_status"],
             "status": it["status"], "thesis": it.get("thesis"), "catalyst": it.get("catalyst"),
             "linkage": it.get("linkage"), "fundamentals": it.get("fundamentals"),
             "risks": it.get("risks"), "invalidation": it.get("invalidation"),
             "watch_indicators": it.get("watch_indicators"),
             "wait_condition": it.get("wait_condition"), "risk_reason": it.get("risk_reason"),
             "related_json": json.dumps(it.get("related") or [], ensure_ascii=False),
             "version": n_prev + 1, "supersedes_id": prev["id"] if prev else None,
             "created_at": D.now(),
             "stock_code": _rid if _kind == "stock" else None,
             "concept_id": int(_rid) if (_kind == "concept" and _isnum) else None,
             "industry_id": int(_rid) if (_kind == "sector" and _isnum) else None,
             "industry_code": it.get("industry_code") if _kind == "sector" else None,
             "industry_level": it.get("industry_level") if _kind == "sector" else None,
             "grade": it.get("grade"),
             "horizon_days": it.get("horizon_days") or (20 if it.get("status") == "recommended" else None),
             "score_version": run_sv})
        item_id = cur.lastrowid
        # 维度分行（sub IS NULL）：与 score_json 一一对应，供 phase3b/verify 的 factors_recompute 复算。
        # 注意 SQLite 的 UNIQUE 对 NULL 不去重，必须先 SELECT 再插（历史坑：一次性回填重复 804 行）。
        for _dim, _node in (it.get("score") or {}).items():
            if not isinstance(_node, dict):
                continue
            _w = _node.get("weight")
            _sc = _node.get("score")
            if _w is None or _sc is None:
                continue
            _has = con.execute("SELECT 1 FROM rec_factors WHERE item_id=? AND dim=? AND sub IS NULL",
                               (item_id, _dim)).fetchone()
            if _has:
                continue
            con.execute(
                "INSERT INTO rec_factors(item_id,dim,sub,weight,raw_score,is_missing,basis,data_as_of,"
                "score_version,score_source) VALUES(?,?,NULL,?,?,0,?,?,?,'runtime')",
                (item_id, _dim, float(_w), float(_sc), (_node.get("basis") or "")[:900],
                 (it.get("data_as_of") or run_date), run_sv or "unknown"))

        # v3：反向证据扣分落 rec_factors 留存（weight=0，raw_score=-扣分，
        # 不进维度加权，只供复算与审计；App 的 score_json 不掺入非维度键）
        _cp = it.get("counter_penalty") or {}
        if _cp.get("score_delta"):
            con.execute(
                "INSERT OR IGNORE INTO rec_factors(item_id,dim,sub,weight,raw_score,is_missing,"
                "basis,data_as_of,score_version,score_source) VALUES(?,?,NULL,0,?,0,?,?,?,'runtime')",
                (item_id, "counter_penalty", -float(_cp["score_delta"]),
                 "反向证据扣减：%s（计入 %d 条 A/B 级，C/D 级 %d 条只记不计）"
                 % (_cp.get("note") or "", int(_cp.get("counted") or 0),
                    int(_cp.get("ignored_low_cred") or 0)),
                 run_date, run_sv or "unknown"))
        if prev:
            con.execute("UPDATE rec_items SET is_current=0 WHERE id=?", (prev["id"],))
            D.log_change(con, "rec_item", prev["id"], "update", "is_current", 1, 0,
                         "被新版本 item_id=%s 取代（内容未改）" % item_id, batch_id=batch_id)
        D.log_change(con, "rec_item", item_id, "create", "status", None, it["status"],
                     "run_id=%s kind=%s score=%s coverage=%s" % (
                         run_id, it["kind"], it["score_total"], it["coverage"]), batch_id=batch_id)
        n = 0
        for ev in list(it["evidence_support"]) + list(it["evidence_counter"]):
            sid = _register_source(con, ev)
            con.execute(
                "INSERT INTO rec_evidence(item_id,stance,claim,source_id,url,publisher,"
                "publish_date,locator,excerpt,evidence_level,credibility,review_status,created_at) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (item_id, ev.get("stance", "support"), ev.get("claim"), sid, ev.get("url"),
                 ev.get("publisher"), (ev.get("publish_date") or "")[:10] or None,
                 ev.get("locator"), ev.get("excerpt"), ev.get("evidence_level", "fact"),
                 ev.get("credibility", "B"),
                 "approved" if ev.get("evidence_level") == "fact" else "pending", D.now()))
            n += 1
        out[item_id] = n
    return out


def write_probes(con, probes, batch_id=None):
    n = 0
    for p in probes or []:
        con.execute(
            "INSERT INTO source_probes(name,url,method,status,http_code,bytes,latency_ms,note,"
            "checked_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (p.get("name"), p.get("url"), p.get("method", "GET"), p.get("status"),
             p.get("http_code"), p.get("bytes"), p.get("latency_ms"), p.get("note"),
             p.get("checked_at") or D.now()))
        n += 1
    if n:
        D.log_change(con, "source_probe", "batch", "create", "rows", None, n,
                     "数据源可用性记录", batch_id=batch_id)
    return n


def finalize(con, run_id, status, summary):
    """run 的 status/summary 属于运行元数据，允许在同一次运行内补写一次。"""
    con.execute("UPDATE rec_runs SET status=?, summary=? WHERE id=?", (status, summary, run_id))
