#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导出移动端同步包 v7：kernel + docs + 列式分片。

为什么要拆：
  旧包 core.json 约 4.5MB，其中 2/3 是「资料正文与摘录」（只有翻到资料页才看），
  却每次启动都要整体解析。v7 拆成两包：
    kernel.json  启动必需（股票/概念/事件/来源/索引/分片清单），首屏只解这一个；
    docs.json    资料正文与摘录（notes/excerpts/四张关联表），启动后空闲时再解。
  ths_index 里的 codes 数组是分片 links 的完整复制（约 700KB），v7 直接删掉，
  设备侧要「某概念有哪些股票」时读分片（core 只留 1204 条核心股代码）。

分片 v3（列式，文本一字不改）：
  {"v":3,"kind":"shard","shard":"s01","gen":...,"src":{...},
   "cids":[...],"names":[...],"counts":[...],
   "dates":["2026-12-08","2026-12-09"],   # 同片内出现过的日期，去重
   "texts":["入选理由原文",...],           # 完全相同的文本只存一份
   "rows":[[code,s,ti,di],...]}           # code 去市场后缀；s 0/1/2；ti texts 下标；di dates 下标
  行按 cids 顺序分块，第 i 个概念取 counts[i] 行。

hash：对「kernel(不含 hash) + docs + 47 个分片」的字节一起算，任一分片变了 hash 就变。

用法：
  python3 tools/export_mobile.py
  python3 tools/inject_shards.py urls.json      # 回填 47 条分片 URL 并重算 hash
  python3 tools/export_offline_pack.py
"""
import gzip
import hashlib
import json
import pathlib
import sqlite3
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "db" / "stock.db"
OUT = ROOT / "sync" / "mobile"
SHARDS = OUT / "shards"
THS_URL_PREFIX = "http://basic.10jqka.com.cn/"
MAX_SHARDS = 47
MAX_SHARD_BYTES = 460_000
RECENT_ROWS = 500
HISTORY_DAYS = 90
CHANGELOG_ROWS = 100

STOCK_FIELDS = ("code", "name", "market", "industry", "listing_date", "status",
                "alias", "pinyin", "price", "price_date", "mcap", "pe_ttm", "pb", "my_view")

STRENGTH_CODE = {"核心": 0, "相关": 1, "边缘": 2}


GEN = ""          # 数据生成时刻（= 库里最新 updated_at），由 data_gen() 一次性确定


ALERT_TTL_DAYS = 7


def alerts_rows(con):
    try:
        return rows(con, "SELECT id,note_id,kind,level,code,name,label,detail,event_date,expire_at,"
                         "source_id FROM alerts ORDER BY kind, event_date, id")
    except sqlite3.OperationalError:
        return []          # 老库没有 alerts 表 → 空数组，App 侧按「无时效资料」处理


# ---------------------------------------------------------------- 研报（v6.2 / db schema 9）
# 研报随 docs 包下发（不占启动必需路径）：reports 本体 + 两张关联表 + 预测 + 变化。
# hash 覆盖 kernel + docs + 47 片，所以新增一篇研报必然换 hash，App 侧靠 hash 判「有没有新东西」。

def _json_list(v):
    """库内 analysts / key_points / risks 存 JSON 字符串，下发成真数组；坏值降级为空数组。"""
    if v is None or v == "":
        return []
    if isinstance(v, list):
        return v
    try:
        out = json.loads(v)
        return out if isinstance(out, list) else []
    except (ValueError, TypeError):
        return [v]


def report_rows(con):
    try:
        items = rows(con, "SELECT * FROM reports ORDER BY date DESC, id DESC")
    except sqlite3.OperationalError:
        return []
    for r in items:
        for k in ("analysts", "key_points", "risks", "org_facts"):
            r[k] = _json_list(r.get(k))
        # AI 摘要里可能带出原文 HTML 的引号残渣（`摘要要点：\">`），导出前统一剥掉；
        # ai_inference 是空占位（`{}` / `[]`）时不带出，前端就不会渲染空的「推断」块。
        sa = r.get("summary_ai")
        if isinstance(sa, str) and sa.strip():
            import re as _re
            sa = _re.sub(r'(摘要要点[：:])[\s\u3000]*([">》“”\'’]+)[\s\u3000]*', r'\1', sa)
            sa = _re.sub(r'^[\s\u3000]*([">》“”\'’]+)[\s\u3000]*', '', sa)
            r["summary_ai"] = sa.replace('">', '').replace('}>', '')
        else:
            r["summary_ai"] = None
        if isinstance(r.get("ai_inference"), str) and r["ai_inference"].strip() in ('{}', '[]', ''):
            r["ai_inference"] = None
        ev = r.get("evidence")
        if isinstance(ev, str) and ev.strip():
            try:
                r["evidence"] = json.loads(ev)
            except ValueError:
                pass          # 不是合法 JSON 就原样带出，前端按纯文本显示
        r.setdefault("status", "active")
    return items


def report_link_rows(con, table, key, extra_cols):
    sql = "SELECT rid,%s,%s FROM %s" % (key, ",".join(extra_cols), table)
    try:
        return rows(con, sql)
    except sqlite3.OperationalError:
        return []


def report_concept_rows(con):
    """研报→概念关联：v13 起带命中证据（evidence/locator/matched_term/confidence/review_status）。"""
    full = ("role", "evidence", "locator", "matched_term", "confidence", "review_status")
    for cols in (full, ("role",)):
        try:
            return rows(con, "SELECT rid,cid,%s FROM report_concepts" % ",".join(cols))
        except sqlite3.OperationalError:
            continue
    return []


def report_forecast_rows(con):
    # locators / metric_status 是 v12 才有；老库没有这两列时退回旧选择，别让导出整体挂掉
    try:
        return rows(con, "SELECT rid,code,fiscal_year,revenue,net_profit,eps,pe,currency,unit,"
                         "source_locator,locators,metric_status FROM report_forecasts "
                         "ORDER BY rid, fiscal_year")
    except sqlite3.OperationalError:
        try:
            return rows(con, "SELECT rid,code,fiscal_year,revenue,net_profit,eps,pe,currency,unit,"
                             "source_locator FROM report_forecasts ORDER BY rid, fiscal_year")
        except sqlite3.OperationalError:
            return []


# ---------------------------------------------------------------- 行情快照 / 龙虎榜（v6.2 / db schema 10）
# 手机端只带当日快照（列式编码：日期与代码各存一份）。

# 行情/指数/龙虎榜是**快照**（2026-12-10 用户修正）：库里只留最新一个交易日，包内也只带这一日。
# 不再积累历史、不再用于回测/涨跌归因；要做回测另立项建独立表。
MARKET_QUOTE_DAYS = 1      # 个股日线：仅最新交易日
MARKET_INDEX_DAYS = 1      # 指数：仅最新交易日
MARKET_LHB_DAYS = 1        # 龙虎榜：仅最新交易日


def _market_dates(con, table, n):
    try:
        return [r[0] for r in con.execute(
            "SELECT DISTINCT date FROM %s ORDER BY date DESC LIMIT ?" % table, (n,))]
    except sqlite3.OperationalError:
        return []


# ---------------------------------------------------------------- 机会推荐（v9.6 / db schema 14）
# 推荐批次随 docs 包下发（不占启动路径）；kernel 只带计数与最新批次状态。
# 历史批次最多带 REC_MAX_RUNS 个，App 可切换查看；原始版本不覆盖。

REC_MAX_RUNS = 5


def _rec_tables(con):
    have = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'rec_%'")}
    return {"rec_runs", "rec_items", "rec_evidence", "rec_tracking"} <= have





def _sector_watch(con, top=12):
    """板块趋势观察区（第四批 P2-8）：**观察项，不构成正式推荐**。

    正式推荐门槛不动（只认行业级直接证据）；这里只展示行业指数的趋势、成交变化与成分股广度，
    数据全部来自真实行业指数（index_daily 801xxx.SI）与成分股行情（bar_cache），不用合成指数。
    """
    try:
        rows = con.execute(
            "SELECT m.node_code AS code, m.node_name AS name, d.date, d.close, d.amount "
            "FROM index_daily d JOIN industry_index_map m ON m.index_code = d.code "
            "WHERE d.code LIKE '801%.SI' "
            "ORDER BY d.code, d.date").fetchall()
    except sqlite3.Error:
        return None
    by = {}
    for r in rows:
        d = by.setdefault(r["code"], {"name": r["name"], "series": {}})
        d["series"][r["date"]] = (r["close"], r["amount"])      # 同日重复只留最后一条
    for d in by.values():
        d["bars"] = [(k, v[0], v[1]) for k, v in sorted(d["series"].items())]
    # 成分股广度：5 日上涨占比（用 bar_cache 的后复权收盘）
    code6 = {r[0][:6]: r[0] for r in con.execute("SELECT code FROM stocks")}
    ind_map = {}
    for r in con.execute(
            "SELECT s.code, COALESCE(m.index_code, i.code) FROM stock_industries s "
            "JOIN industries i ON i.id = s.iid "
            "LEFT JOIN industry_index_map m ON m.node_code = i.code "
            "WHERE COALESCE(m.index_code, i.code) LIKE '801%'"):
        ind_map.setdefault(str(r[1]).split(".")[0], []).append(r[0][:6])
    bars = {}
    for r in con.execute("SELECT code, bars FROM bar_cache"):
        try:
            arr = json.loads(r[1])
        except Exception:
            continue
        if len(arr) >= 6:
            bars[r[0]] = [float(x[4]) for x in arr[-6:]]
    out = []
    for code, v in by.items():
        b = v["bars"]
        if len(b) < 21:
            continue
        c0, c5, c20 = b[-1][1], b[-6][1], b[-21][1]
        if not c20:
            continue
        amt5 = [x[2] or 0 for x in b[-5:]]
        amt20 = [x[2] or 0 for x in b[-20:]]
        breadth = None
        mem = ind_map.get(str(code).split(".")[0]) or []
        if mem:
            ups = 0
            cnt = 0
            for m in mem:
                ser = bars.get(m)
                if not ser or len(ser) < 6 or not ser[-6]:
                    continue
                cnt += 1
                if ser[-1] > ser[-6]:
                    ups += 1
            breadth = round(ups / cnt, 3) if cnt else None
        out.append({
            "code": code, "name": v["name"], "date": b[-1][0],
            "ret5": round(c0 / c5 - 1, 4) if c5 else None,
            "ret20": round(c0 / c20 - 1, 4),
            "amount_ratio": (round((sum(amt5) / max(len(amt5), 1)) / (sum(amt20) / max(len(amt20), 1)), 3)
                             if sum(amt20) else None),
            "breadth5": breadth, "constituents": len(mem) or None,
        })
    out.sort(key=lambda x: -(x["ret20"] or 0))
    return {"label": "观察项，不构成正式推荐", "policy": "正式板块推荐仍只认行业级直接证据（政策），"
            "此处仅展示真实行业指数趋势/成交变化/成分股广度，不用合成指数、不参与推荐",
            "as_of": out[0]["date"] if out else None, "items": out[:top], "total": len(out)}

def _schema_info():
    """schema 版本与 manifest 指纹：与 Android 资产共用同一份 db/schema/manifest.json。"""
    try:
        p = ROOT / "db" / "schema" / "manifest.json"
        raw = p.read_text("utf-8")
        m = json.loads(raw)
        return int(m.get("schema_version") or 0), hashlib.sha256(raw.encode()).hexdigest()[:12]
    except Exception:
        return 0, ""


def _quality_summary(con):
    """行情字段级质量摘要（schema 16）：只做汇总，不在这里编造 verified。"""
    try:
        w = con.execute("SELECT * FROM quote_quality_watch ORDER BY run_date DESC LIMIT 1").fetchone()
        if not w:
            return None
        d = dict(w)
        d["fields_status"] = {r[0]: r[1] for r in con.execute(
            "SELECT status,COUNT(*) FROM quote_quality WHERE date=? GROUP BY status", (d["run_date"],))}
        d["policy"] = ("独立第二源同字段一致（容差内）才标 verified；单源可展示但显著标注；"
                       "冲突不取平均；同 publisher/镜像域名不算第二源")
        return d
    except sqlite3.Error:
        return None


# ---------------------------------------------------------------- v9.8 新增：抽检 / 原始层 / DQ / 跟踪面板
# 这些都是「如实计数 + 状态透出」，不做任何推断，也不因为表还没迁移就报错。

def _cols(con, table):
    try:
        return {r[1] for r in con.execute("PRAGMA table_info(%s)" % table)}
    except sqlite3.Error:
        return set()


def _opt_cols(con, table, cols):
    have = _cols(con, table)
    return [c for c in cols if c in have]


def _spot_check(con):
    """行情随机抽检摘要（schema 19）：抽检一致**不等于** verified，verified 仍为 0。"""
    try:
        r = con.execute("SELECT * FROM quote_spot_check_run ORDER BY run_date DESC LIMIT 1"
                        ).fetchone()
    except sqlite3.Error:
        return None
    if not r:
        return None
    d = dict(r)
    d["policy"] = ("抽检只说明样本一致率，不等于逐字段 verified；"
                   "verified 只由独立第二源逐字段核验产生")
    return d


def _raw_layer(con):
    """原始资料层 + 正文抓取状态（schema 21）：已写入 raw_items ≠ 已取得正文。"""
    try:
        rows_ = con.execute(
            "SELECT r.kind, COALESCE(b.status,'(未抓取)') st, COUNT(*) n "
            "FROM raw_items r LEFT JOIN raw_item_bodies b ON b.raw_id = r.id "
            "GROUP BY r.kind, st ORDER BY r.kind, st").fetchall()
    except sqlite3.Error:
        try:
            rows_ = con.execute("SELECT kind, '(未迁移)' st, COUNT(*) FROM raw_items "
                                "GROUP BY kind").fetchall()
        except sqlite3.Error:
            return None
    if not rows_:
        return None
    by_kind, total, with_body, chars = {}, 0, 0, 0
    for kind, st, n in rows_:
        by_kind.setdefault(kind, {})[st] = n
        total += n
        if st == "ok":
            with_body += n
    try:
        chars = con.execute("SELECT SUM(COALESCE(chars,0)) FROM raw_item_bodies "
                            "WHERE status='ok'").fetchone()[0] or 0
    except sqlite3.Error:
        pass
    return {"total": total, "with_body": with_body, "body_chars": chars,
            "body_rate": round(with_body / total, 4) if total else 0.0,
            "by_kind": by_kind,
            "policy": "无正文的材料不得伪装成完整证据；原文只增不改，抽取文本是派生结果，"
                      "正文只用于阅读与证据追溯，不直接进评分"}


def _dq_ledger(con):
    """DQ 台账状态分布（schema 23）：默认「待评估」，系统不得自动替用户批准风险。"""
    try:
        rows_ = con.execute("SELECT severity, status, COUNT(*) n FROM dq_findings "
                            "GROUP BY severity, status").fetchall()
    except sqlite3.Error:
        return None
    if not rows_:
        return None
    by_status, by_sev, total = {}, {}, 0
    for sev, st, n in rows_:
        by_status[st] = by_status.get(st, 0) + n
        by_sev[sev] = by_sev.get(sev, 0) + n
        total += n
    return {"total": total, "by_status": by_status, "by_severity": by_sev,
            "policy": "默认「待评估」；接受风险须负责人、理由、批准时间、复查日期与失效条件"}


def _dividend_cov(con):
    """股息率覆盖（schema 22）：已确认无分红=0 与资料缺失=NULL 必须分得开。"""
    try:
        rows_ = con.execute(
            "SELECT COALESCE(data_status,'(未迁移)') st, COUNT(*) n, "
            "SUM(CASE WHEN yield_pct IS NULL THEN 1 ELSE 0 END) nulls "
            "FROM dividend_ttm GROUP BY st").fetchall()
    except sqlite3.Error:
        return None
    if not rows_:
        return None
    out = {"by_status": {r[0]: r[1] for r in rows_},
           "null_yield": sum(r[2] or 0 for r in rows_),
           "policy": "只计已实施现金分红；未达标前不纳入 valuation_risk、不进正式评分"}
    try:
        out["events"] = con.execute("SELECT COUNT(*) FROM dividend_events").fetchone()[0]
    except sqlite3.Error:
        out["events"] = None
    return out


_TRACK_STATE_ZH = {
    "未到期": "due", "待观察": "due", "已完成": "completed", "完成": "completed",
    "已兑现": "completed", "未兑现": "completed",
    "缺行情": "missing_quote", "停牌": "suspended", "退市": "delisted", "无效": "invalid",
}


def _track_state(logic_status, state=None):
    """v9.8.1：跟踪状态统一成机器码。老库存的是 logic_status 中文（未到期等），
    新库有 state 列；两者都认，未识别的值给 unknown，绝不把内部键/中文原样透给页面。"""
    v = (state or logic_status or "").strip()
    if v in ("due", "completed", "missing_quote", "suspended", "delisted", "invalid"):
        return v
    if v == "unknown":
        return "unknown"
    return _TRACK_STATE_ZH.get(v, "unknown") if v else "unknown"


def _tracking_panel(con):
    """跟踪面板：样本数 / 完成率 / 时间跨度；样本不足标「统计未成熟」。"""
    try:
        cols = _cols(con, "rec_tracking")
        has_state = "state" in cols
        sel = "horizon_days,logic_status" + (",state" if has_state else "")
        rows_ = con.execute("SELECT %s FROM rec_tracking" % sel).fetchall()
        span = con.execute("SELECT MIN(as_of_date), MAX(as_of_date) FROM rec_tracking").fetchone()
    except sqlite3.Error:
        return None
    if not rows_:
        return None
    agg = {}
    for r in rows_:
        st = _track_state(r[1], r[2] if has_state else None)
        hz = str(r[0])
        agg.setdefault(hz, {})
        agg[hz][st] = agg[hz].get(st, 0) + 1
    rows_ = [(h, st, n) for h, m in agg.items() for st, n in m.items()]
    total = sum(r[2] for r in rows_)
    done = sum(r[2] for r in rows_ if r[1] == "completed")
    by_h = {}
    for h, st, n in rows_:
        by_h.setdefault(str(h), {})[st] = n
    mature = done >= 30
    return {"total": total, "completed": done,
            "completion_rate": round(done / total, 4) if total else 0.0,
            "span_start": span[0], "span_end": span[1],
            "by_horizon": by_h,
            "mature": mature,
            "note": ("样本充足" if mature else
                     "统计未成熟：样本不足，不展示看似精确的胜率或 IC；未到期不算模块失效")}


def _sector_gate(con, cur_items, run_id):
    """板块推荐位为空时的可核验口径（v3）：只认行业级直接证据（政策），
    不放宽 multi_source_gate.sector_direct_evidence.kinds，也不用成分股证据/合成指数凑数。

    这里只做「计数如实」，不做任何推断：无任何支持证据 N1 条、有证据但全是成分股归属 N2 条、
    scope=industry（政策）命中 N3 条。数据来自 rec_items.wait_condition 与 rec_evidence。
    """
    sec = [i for i in cur_items if i["kind"] == "sector"]
    rec = [i for i in sec if i["status"] == "recommended"]
    no_ev, only_const, policy_hit = 0, 0, 0
    for i in sec:
        n = con.execute("SELECT COUNT(*) FROM rec_evidence WHERE item_id=? AND stance='support'",
                        (i["id"],)).fetchone()[0]
        wc = (i["wait_condition"] or "")
        if n == 0:
            no_ev += 1
        elif "行业层面直接证据" in wc or "政策" in wc:
            only_const += 1
        else:
            only_const += 1
    try:
        policy_hit = con.execute(
            "SELECT COUNT(*) FROM rec_evidence e JOIN rec_items i ON i.id=e.item_id "
            "WHERE i.run_id=? AND i.kind='sector' AND e.stance='support' "
            "AND (e.claim LIKE '%政策%' OR e.claim LIKE '%规划%' OR e.claim LIKE '%指导意见%')",
            (run_id,)).fetchone()[0]
    except sqlite3.Error:
        policy_hit = 0
    if rec:
        reason = None
    else:
        reason = ("板块推荐位 0 条：门槛只认行业级直接证据（政策/规划类，命中 %d 条）；"
                  "本次 %d 个板块有支持证据但全为成分股归属，%d 个板块无任何支持证据。"
                  "按既定口径不放宽门槛，也不用成分股证据或合成指数凑数。"
                  % (policy_hit, only_const, no_ev))
    return {
        "gate": "multi_source_gate.sector_direct_evidence.kinds=[policy]",
        "recommended": len(rec), "watch_or_risk": len(sec) - len(rec),
        "no_evidence": no_ev, "only_constituent": only_const, "policy_hit": policy_hit,
        "reason": reason,
    }

def rec_payload(con):
    """组装 docs.rec。库结构不是 v14 时返回 None（App 显示空态）。"""
    if not _rec_tables(con):
        return None
    runs = rows(con, "SELECT id,run_date,version,scoring_version,config_hash,weights_json,"
                     "data_cutoff,market_state,risk_level,market_env_json,data_quality_json,"
                     "trends_json,status,summary,created_at FROM rec_runs "
                     "ORDER BY run_date DESC, version DESC LIMIT %d" % REC_MAX_RUNS)
    if not runs:
        return None
    # 同一 run_date 重跑会生成 v1/v2/v3…… App 的批次切换按「日期」认知，
    # 所以每个日期只保留最新版本作为该日批次（旧版本仍在库里留痕，不下发）
    _seen_dates, _keep = set(), []
    for r in runs:
        if r["run_date"] in _seen_dates:
            continue
        _seen_dates.add(r["run_date"])
        _keep.append(r)
    runs = _keep
    run_ids = [r["id"] for r in runs]
    ph = ",".join("?" * len(run_ids))
    items = rows(con, "SELECT id,run_id,kind,ref_type,ref_id,name,score_total,score_json,coverage,"
                      "missing_dims,confidence,review_status,status,thesis,catalyst,linkage,"
                      "fundamentals,risks,invalidation,watch_indicators,wait_condition,risk_reason,"
                      "related_json,version,supersedes_id,is_current,created_at "
                      "FROM rec_items WHERE run_id IN (%s) ORDER BY run_id DESC, "
                      "CASE status WHEN 'recommended' THEN 0 WHEN 'watch' THEN 1 "
                      "WHEN 'risk' THEN 2 ELSE 3 END, score_total DESC" % ph, run_ids)
    # 证据/跟踪也只按「最新批次」的条目取，否则会把上一版批次（同一天 v1）的证据一起带下去
    item_ids = [i["id"] for i in items if i["run_id"] == runs[0]["id"]]
    ev, tr = [], []
    if item_ids:
        iph = ",".join("?" * len(item_ids))
        ev_cols = _opt_cols(con, "rec_evidence",
                            ["raw_item_id", "raw_text_id", "char_start", "char_end", "para_index"])
        tr_cols = _opt_cols(con, "rec_tracking", ["state", "due_date", "matured_at", "terminal"])
        ev = rows(con, "SELECT id,item_id,stance,claim,source_id,url,publisher,publish_date,"
                       "locator,excerpt,evidence_level,credibility,review_status,created_at"
                       + ("," + ",".join(ev_cols) if ev_cols else "")
                       + " FROM rec_evidence WHERE item_id IN (%s) ORDER BY item_id, "
                       "CASE stance WHEN 'support' THEN 0 ELSE 1 END, id" % iph, item_ids)
        tr = rows(con, "SELECT id,item_id,as_of_date,horizon_days,ret_abs,ret_rel,max_drawdown,"
                       "logic_status,fail_reason,data_quality,score_reasonable,created_at"
                       + ("," + ",".join(tr_cols) if tr_cols else "")
                       + " FROM rec_tracking WHERE item_id IN (%s) ORDER BY item_id, horizon_days" % iph,
                   item_ids)
        for _t in tr:
            _t["state"] = _track_state(_t.get("logic_status"),
                                       _t.get("state") if "state" in tr_cols else None)
        # 证据可追溯：raw_item_id → 原文链接 / 采集状态 / 是否有正文（无正文不得伪装成完整证据）
        raw_ids = sorted({e["raw_item_id"] for e in ev if e.get("raw_item_id")})
        raw_map = {}
        body_map = {}
        if raw_ids and "raw_items" in {r[0] for r in con.execute(
                "SELECT name FROM sqlite_master WHERE type='table'")}:
            rc = _opt_cols(con, "raw_items", ["source_url", "title", "parse_status"])
            if rc:
                rph = ",".join("?" * len(raw_ids))
                for r in con.execute("SELECT id,%s FROM raw_items WHERE id IN (%s)" % (
                        ",".join(rc), rph), raw_ids):
                    raw_map[r["id"]] = dict(r)
            # 正文状态以 raw_item_bodies 为准（schema 21）：ok 才算「已取得正文」
            if "raw_item_bodies" in {r[0] for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'")}:
                rph = ",".join("?" * len(raw_ids))
                for r in con.execute("SELECT raw_id,status,sha256,chars FROM raw_item_bodies "
                                     "WHERE raw_id IN (%s)" % rph, raw_ids):
                    body_map[r["raw_id"]] = dict(r)
        for e in ev:
            ri = raw_map.get(e.get("raw_item_id")) if e.get("raw_item_id") else None
            if not ri:
                e["raw_trace"] = None
                continue
            b = body_map.get(e.get("raw_item_id")) or {}
            st = b.get("status") or ri.get("parse_status")
            has_body = st == "ok"
            e["raw_trace"] = {
                "raw_item_id": e.get("raw_item_id"),
                "title": ri.get("title"),
                "source_url": ri.get("source_url"),
                "fetch_status": st,
                "has_body": has_body,
                "body_sha256": b.get("sha256"),
                "body_chars": b.get("chars"),
                "char_start": e.get("char_start"), "char_end": e.get("char_end"),
                "para_index": e.get("para_index"),
                "note": ("已取得正文，可定位到片段" if has_body else
                         "该材料未取得正文（%s），只能作为链接/元数据线索，不得当作完整证据" % (st or "未知")),
            }
    latest = runs[0]
    try:
        weights = json.loads(latest.get("weights_json") or "{}")
    except (ValueError, TypeError):
        weights = {}
    try:
        market_env = json.loads(latest.get("market_env_json") or "{}")
    except (ValueError, TypeError):
        market_env = {}
    try:
        dq = json.loads(latest.get("data_quality_json") or "{}")
    except (ValueError, TypeError):
        dq = {}
    try:
        trends = json.loads(latest.get("trends_json") or "[]")
    except (ValueError, TypeError):
        trends = []
    dim_weights = {k: v.get("weight") for k, v in (weights.get("dimensions") or {}).items()}
    cur_items = [i for i in items if i["run_id"] == latest["id"]]
    counts = {"concept": 0, "sector": 0, "stock": 0, "watch": 0, "risk": 0,
              "evidence": len(ev), "tracking": len(tr)}
    for i in cur_items:
        if i["status"] == "recommended":
            counts[i["kind"]] = counts.get(i["kind"], 0) + 1
        elif i["status"] in ("watch", "risk"):
            counts[i["status"]] += 1
    empty = not any(i["status"] == "recommended" for i in cur_items)
    sector_gate = _sector_gate(con, cur_items, latest["id"])
    db_schema, db_manifest_hash = _schema_info()
    # v9.7：只下发最新批次的条目。历史批次的明细不下发（App 用 meta.runs 的计数显示
    # 「该批次明细未随本次同步下发」）。原先把所有批次的条目一起下发，同一天出 v2 后
    # App 会把 v1+v2 的条目叠在一起显示（26 条变 52 条）。
    out_items = []
    for i in cur_items:
        try:
            score = json.loads(i.get("score_json") or "{}")
        except (ValueError, TypeError):
            score = {}
        try:
            missing = json.loads(i.get("missing_dims") or "[]")
        except (ValueError, TypeError):
            missing = []
        try:
            related = json.loads(i.get("related_json") or "[]")
        except (ValueError, TypeError):
            related = []
        out_items.append({
            "id": i["id"], "run_id": i["run_id"], "kind": i["kind"], "ref_type": i["ref_type"],
            "ref_id": i["ref_id"], "name": i["name"], "score_total": i["score_total"],
            "score": score, "coverage": i["coverage"], "missing_dims": missing,
            "confidence": i["confidence"], "review_status": i["review_status"],
            "status": i["status"], "thesis": i["thesis"], "catalyst": i["catalyst"],
            "linkage": i["linkage"], "fundamentals": i["fundamentals"], "risks": i["risks"],
            "invalidation": i["invalidation"], "watch_indicators": i["watch_indicators"],
            "wait_condition": i["wait_condition"], "risk_reason": i["risk_reason"],
            "related": related, "version": i["version"], "supersedes_id": i["supersedes_id"],
            "is_current": i["is_current"], "created_at": i["created_at"],
        })
    return {
        "meta": {
            "schema": 1, "latest_run_id": latest["id"], "run_date": latest["run_date"],
            "version": latest["version"], "scoring_version": latest["scoring_version"],
            "config_hash": latest["config_hash"], "weights": dim_weights,
            "weights_status": weights.get("weights_status", ""),
            "data_cutoff": latest["data_cutoff"], "status": latest["status"],
            "empty": empty,
            "sector_gate": sector_gate,
            "db_schema_version": db_schema,
            "db_schema_manifest_hash": db_manifest_hash,
            "quote_quality": _quality_summary(con),
            "spot_check": _spot_check(con),
            "raw_layer": _raw_layer(con),
            "dq_ledger": _dq_ledger(con),
            "dividend": _dividend_cov(con),
            "tracking_panel": _tracking_panel(con),
            "sector_watch": _sector_watch(con),
            "empty_reason": (latest.get("summary") or "今日暂无符合标准的推荐") if empty else None,
            "counts": counts,
            "runs": [{"id": r["id"], "run_date": r["run_date"], "version": r["version"],
                      "status": r["status"], "scoring_version": r["scoring_version"],
                      "items": len([i for i in items if i["run_id"] == r["id"]]),
                      "created_at": r["created_at"]} for r in runs],
            "disclaimer": "评分不是上涨概率，不构成投资建议；概念关联不等于公司实际受益；"
                          "开源项目热度不等于上市公司盈利；单一研报观点不等于市场共识；传闻不作推荐依据。",
        },
        "market_env": market_env,
        "data_quality": dq,
        "trends": trends,
        "items": out_items,
        "evidence": ev,
        "tracking": tr,
    }


def market_payload(con):
    """返回 (market_dict, counts)。缺表 → 空结构，App 按「暂无行情」处理。"""
    out = {"quote_dates": [], "quote": {"codes": [], "rows": []},
           "index_dates": [], "index": {"codes": [], "names": [], "rows": []},
           "lhb": [], "meta": {}}
    counts = {"quotes": 0, "quote_dates": 0, "index_rows": 0, "lhb": 0}
    qd = _market_dates(con, "quotes_daily", MARKET_QUOTE_DAYS)
    if qd:
        di = {d: i for i, d in enumerate(sorted(qd))}
        try:
            codes = [r[0] for r in con.execute(
                "SELECT DISTINCT code FROM quotes_daily WHERE date>=? ORDER BY code", (min(qd),))]
        except sqlite3.OperationalError:
            codes = []
        ci = {c: i for i, c in enumerate(codes)}
        qrows = []          # 注意：不能叫 rows，会遮蔽模块级函数 rows()
        try:
            cur = con.execute(
                "SELECT date,code,open,high,low,close,volume,amount,turnover,pct_chg,pe_ttm,"
                "dividend_yield,total_mv,float_mv FROM quotes_daily WHERE date>=? "
                "ORDER BY date, code", (min(qd),))
            for d, code, o, h, l, c, v, amt, turn, pct, pe, dy, tmv, fmv in cur:
                if code not in ci:
                    continue
                qrows.append([di[d], ci[code], o, h, l, c, v, amt, turn, pct, pe, dy, tmv, fmv])
        except sqlite3.OperationalError:
            pass
        out["quote_dates"] = sorted(qd)
        out["quote"] = {"codes": codes, "rows": qrows}
        counts["quotes"] = len(qrows)
        counts["quote_dates"] = len(qd)

    idates = _market_dates(con, "index_daily", MARKET_INDEX_DAYS)
    if idates:
        di = {d: i for i, d in enumerate(sorted(idates))}
        try:
            metas = rows(con, "SELECT code, MAX(name) FROM index_daily WHERE date>=? "
                              "GROUP BY code ORDER BY code", (min(idates),))
        except sqlite3.OperationalError:
            metas = []
        codes = [m["code"] for m in metas]
        names = [m.get("MAX(name)") or m.get("name") or m["code"] for m in metas]
        ci = {c: i for i, c in enumerate(codes)}
        irows = []
        try:
            cur = con.execute(
                "SELECT date,code,open,high,low,close,volume,amount,pct_chg FROM index_daily "
                "WHERE date>=? ORDER BY date, code", (min(idates),))
            for d, code, o, h, l, c, v, amt, pct in cur:
                if code in ci:
                    irows.append([di[d], ci[code], o, h, l, c, v, amt, pct])
        except sqlite3.OperationalError:
            pass
        out["index_dates"] = sorted(idates)
        out["index"] = {"codes": codes, "names": names, "rows": irows}
        counts["index_rows"] = len(irows)

    try:
        ld = _market_dates(con, "lhb", MARKET_LHB_DAYS)
        if ld:
            for r in rows(con, "SELECT date,code,name,reason,buy_amt,sell_amt,net_amt,"
                               "buy_seats_json,sell_seats_json,pct_chg,turnover FROM lhb "
                               "WHERE date>=? ORDER BY date DESC, ABS(COALESCE(net_amt,0)) DESC",
                          (min(ld),)):
                for k in ("buy_seats_json", "sell_seats_json"):
                    # NULL 表示「未获取到席位明细」，[] 表示「确认没有」——两者不能混
                    v = r.get(k)
                    if v is None or v == "":
                        r[k] = None
                        continue
                    try:
                        r[k] = json.loads(v)
                    except (ValueError, TypeError):
                        r[k] = None
                out["lhb"].append({
                    "date": r["date"], "code": r["code"], "name": r["name"], "reason": r["reason"],
                    "buy": r["buy_amt"], "sell": r["sell_amt"], "net": r["net_amt"],
                    "buy_seats": r["buy_seats_json"], "sell_seats": r["sell_seats_json"],
                    "pct": r["pct_chg"], "turnover": r["turnover"],
                })
            counts["lhb"] = len(out["lhb"])
    except sqlite3.OperationalError:
        pass
    # 股息率（v9.8）：只做展示，不进评分。按 data_status 区分「确认无分红（0）」与
    # 「资料缺失/incomplete（null）」；quotes_daily.dividend_yield 保持 NULL 不动，
    # 这里是独立自算的 TTM，页面须标明口径，不得混入 valuation_risk。
    try:
        dv_codes, dv_y, dv_st, dv_n, dv_as_of = [], [], [], [], []
        # 同一代码可能有多个 as_of 快照：逐只取「不晚于截止日（最新快照日）的 MAX(as_of)」那一条，
        # 并把这只有效快照日期一并导出，不让一个全局日期代表全部股票。
        dv_cut = con.execute("SELECT MAX(as_of) FROM dividend_ttm").fetchone()[0]
        if dv_cut:
            for r in con.execute(
                    "SELECT d.code, d.yield_pct, COALESCE(d.data_status,''), d.n_events, d.as_of "
                    "FROM dividend_ttm d JOIN ("
                    "  SELECT code, MAX(as_of) AS mx FROM dividend_ttm WHERE as_of <= ? GROUP BY code"
                    ") x ON d.code = x.code AND d.as_of = x.mx ORDER BY d.code", (dv_cut,)):
                dv_codes.append(r[0]); dv_y.append(r[1]); dv_st.append(r[2])
                dv_n.append(r[3]); dv_as_of.append(r[4])
        if dv_codes:
            out["dividend"] = {"codes": dv_codes, "yield_pct": dv_y,
                               "data_status": dv_st, "n_events": dv_n,
                               "as_of": dv_cut, "as_of_by_code": dv_as_of,
                               "policy": "自算 TTM=过去 12 个月已实施现金分红/现价；只展示，不参与评分"}
            counts["dividend_rows"] = len(dv_codes)
    except sqlite3.OperationalError:
        pass
    quote_date = out["quote_dates"][-1] if out["quote_dates"] else (
        out["index_dates"][-1] if out["index_dates"] else None)
    out["meta"] = {"quote_date": quote_date, "snapshot": True,
                   "quote_days": MARKET_QUOTE_DAYS, "index_days": MARKET_INDEX_DAYS,
                   "lhb_days": MARKET_LHB_DAYS, **counts}
    return out, counts


def bank_div_payload(con):
    """银行股息分析（v9.12）：42 家上市银行的月度序列 + 现货指标 + 简介，供 App 子页面使用。

    口径（页面与导出包都按这三条写，不另算一套）：
      - 现货（收盘/涨跌/PE-TTM/市值/换手）取 quotes_daily 最新交易日；股息率取 dividend_ttm（自算 TTM）。
      - 月度股价取腾讯月K的前复权口径；腾讯的加性前复权在高分红银行会出现负数，
        这里整体平移常数 K（保持加性复权的差值关系）让序列落在正区间，页面标注「复权价」。
      - 月度 PE / 股息率是估算：PE_t = PE_now × raw_t / raw_now，yield_t = yield_now × raw_now / raw_t；
        只用于看趋势，不参与任何评分。
    """
    out = {"as_of": None, "div_as_of": None, "months": [], "banks": [],
           "note": ("股价为加性前复权（整体平移至正区间）；月度 PE / 股息率按当前 PE-TTM 与 TTM 每股分红"
                    "锚定不复权价估算，只用于看趋势，不参与评分；缺数据留空，不补 0。")}
    try:
        qdate = con.execute("SELECT MAX(date) FROM quotes_daily").fetchone()[0]
        ddate = con.execute("SELECT MAX(as_of) FROM dividend_ttm").fetchone()[0]
    except sqlite3.OperationalError:
        return None
    if not qdate:
        return None
    out["as_of"] = qdate
    out["div_as_of"] = ddate

    BOARDS = {"国有大型银行Ⅱ": "国有大行", "股份制银行Ⅱ": "股份制银行", "城商行Ⅱ": "城商行", "农商行Ⅱ": "农商行"}
    boards = {}
    for r in con.execute("SELECT si.code, i.name FROM stock_industries si JOIN industries i ON i.id=si.iid "
                         "WHERE i.name IN ('国有大型银行Ⅱ','股份制银行Ⅱ','城商行Ⅱ','农商行Ⅱ')"):
        boards[r[0]] = BOARDS.get(r[1], r[1])

    quotes = {}
    for r in con.execute("SELECT code, close, pct_chg, pe_ttm, total_mv, turnover FROM quotes_daily "
                         "WHERE date=?", (qdate,)):
        quotes[r[0]] = {"close": r[1], "pct": r[2], "pe": r[3], "mcap": (r[4] / 1e8 if r[4] else None),
                        "turnover": r[5]}
    divs = {}
    # 同一代码多快照时只取 as_of 最新的一条（MAX(as_of)），并把该快照日期记到这只银行上
    for r in con.execute(
            "SELECT d.code, d.yield_pct, COALESCE(d.data_status,''), d.n_events, d.as_of "
            "FROM dividend_ttm d JOIN ("
            "  SELECT code, MAX(as_of) AS mx FROM dividend_ttm WHERE as_of <= ? GROUP BY code"
            ") x ON d.code = x.code AND d.as_of = x.mx", (ddate,)):
        divs[r[0]] = {"y": r[1], "st": r[2], "n": r[3], "as_of": r[4]}
    prof = {}
    try:
        for r in con.execute("SELECT * FROM bank_profile WHERE COALESCE(is_active,1)=1"):
            prof[r["code"]] = r
    except sqlite3.OperationalError:
        pass

    try:
        bank_codes = [r[0] for r in con.execute(
            "SELECT code FROM stocks WHERE (name LIKE '%银行%' OR name LIKE '%农商行%' OR name='张家港行') "
            "AND COALESCE(delisted,0)=0 ORDER BY code")]
    except sqlite3.OperationalError:
        return None
    if not bank_codes:
        return None

    # 月度序列：只保留 2007-01 之后（更早的腾讯加性前复权数据为负、无参考意义）
    months = set()
    series = {}
    for code in bank_codes:
        rows = con.execute("SELECT month, qfq_close, raw_close FROM bank_monthly "
                           "WHERE code=? AND month>='2007-01' ORDER BY month", (code,)).fetchall()
        if not rows:
            continue
        series[code] = rows
        months.update(r[0] for r in rows)
    months = sorted(months)
    mi = {m: i for i, m in enumerate(months)}
    out["months"] = months

    for code in bank_codes:
        rows = series.get(code)
        if not rows:
            continue
        q = quotes.get(code) or {}
        dv = divs.get(code) or {}
        raw_now = next((r[2] for r in reversed(rows) if r[2]), None)
        pe_now, dy_now = q.get("pe"), dv.get("y")
        kmin = min([r[1] for r in rows if r[1] is not None] or [0])
        shift = (-kmin + 1.0) if kmin <= 0 else 0.0
        adj = [None] * len(months)
        pe_s = [None] * len(months)
        dy_s = [None] * len(months)
        for m, qfq, raw in rows:
            i = mi.get(m)
            if i is None:
                continue
            if qfq is not None:
                adj[i] = round(qfq + shift, 2)
            if raw and raw_now and raw_now > 0:
                if pe_now is not None:
                    pe_s[i] = round(pe_now * raw / raw_now, 2)
                # 0.0 是「确认无分红」的有效值（yield_pct=0），不能用真假判断当成缺失
                if dy_now is not None:
                    dy_s[i] = round(dy_now * raw_now / raw, 2)
        p = prof.get(code)
        name = con.execute("SELECT name FROM stocks WHERE code=?", (code,)).fetchone()
        out["banks"].append({
            "code": code,
            "name": (name[0] if name else code),
            "board": boards.get(code) or (p["board"] if p else "其他银行"),
            "close": q.get("close"), "pct": q.get("pct"), "pe": pe_now,
            "dy": dy_now, "dy_status": dv.get("st") or "", "dy_events": dv.get("n"),
            "dy_as_of": dv.get("as_of") or None,
            "mcap": round(q["mcap"], 2) if q.get("mcap") else None,
            "turnover": q.get("turnover"),
            "adj": adj, "pe_s": pe_s, "dy_s": dy_s,
            "profile": ({
                "controller": p["controller"],
                "highlights": _json_list(p["highlights_json"]),
                "risks": _json_list(p["risks_json"]),
                "growth": p["forecast_growth"], "target": p["target_price"],
                "source": p["source"], "url": p["source_url"], "as_of": p["as_of"],
            } if p else None),
        })
    if not out["banks"]:
        return None
    return out


def report_revision_rows(con):
    try:
        return rows(con, "SELECT rid,code,org,analyst,fiscal_year,metric,old_value,new_value,"
                         "changed_at,source_report_id,note FROM report_revisions ORDER BY changed_at, id")
    except sqlite3.OperationalError:
        return []


def data_gen(con):
    """用「库内最新更新时间」当产出时间戳。

    以前写 time.strftime 会在每次导出时变，导致同一份数据每次 hash 都不同、
    分片字节也不一样；改成数据时间后，同库重导 → 同字节 → 同 hash。
    """
    global GEN
    for sql in ("SELECT MAX(updated_at) FROM notes",
                "SELECT MAX(updated_at) FROM stock_concepts",
                "SELECT MAX(created_at) FROM batches"):
        r = con.execute(sql).fetchone()[0]
        if r:
            GEN = str(r)[:19]
            return GEN
    GEN = "1970-01-01 00:00:00"
    return GEN


def gz_write(dst_path, src_bytes):
    """gzip 副本写成确定性字节（mtime=0）：同一份内容重复导出，上传文件也逐字节一致。"""
    with open(dst_path, "wb") as raw:
        with gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0,
                           compresslevel=9) as gz:
            gz.write(src_bytes)


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args)]


def utf16_offsets(docs):
    """把摘录的 char_start / char_end 从 Unicode 码点换算成 UTF-16 码元（WebView 口径）。"""
    notes = {n["id"]: (n.get("content") or "") for n in docs.get("notes") or []}
    fixed = 0
    for x in docs.get("excerpts") or []:
        s = notes.get(x.get("nid"))
        cs, ce = x.get("char_start"), x.get("char_end")
        if not s or cs is None or ce is None:
            continue
        if ce > len(s):
            continue
        pre = s[:cs]
        seg = s[cs:ce]
        if len(pre) == len(pre.encode("utf-16-le")) // 2 and \
                len(seg) == len(seg.encode("utf-16-le")) // 2:
            continue
        u16_start = len(pre.encode("utf-16-le")) // 2
        x["char_start"] = u16_start
        x["char_end"] = u16_start + len(seg.encode("utf-16-le")) // 2
        fixed += 1
    if fixed:
        print("摘录偏移换算为 UTF-16 码元：%d 条" % fixed)


STOCK_COLS = ("code", "name", "market", "industry", "listing_date", "status",
              "alias", "pinyin", "price", "price_date", "mcap", "pe_ttm", "pb", "my_view")


def slim_stocks(items):
    """股票按列存：5585 行 × 13 个字段名，对象数组光键名就 490KB。

    列式后每行只是一条数组，App 侧解包成对象（decodeStocks），改动局限在存储层。
    """
    rows = []
    for r in items:
        rows.append([r.get(c) if r.get(c) not in ("",) else None for c in STOCK_COLS])
    return {"cols": list(STOCK_COLS), "rows": rows}


def split_code(code):
    """000001.SZ → ('000001','SZ')；没有后缀的原样返回。"""
    if "." in code:
        a, b = code.rsplit(".", 1)
        if len(b) == 2 and b.isalpha():
            return a, b.upper()
    return code, ""


def dumps(obj):
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def build_shards(links_ths, cname):
    """按概念名排序后贪心装箱，输出 v3 列式分片。"""
    by_cid = {}
    for l in links_ths:
        by_cid.setdefault(l["cid"], []).append(l)

    def est_rows(cid):
        return sum(len(l["basis"] or "") * 3 + 40 for l in by_cid[cid]) + 600

    order = sorted(by_cid, key=lambda c: cname.get(c, ""))

    def pack(limit):
        packs, cur, cur_bytes = [], [], 0
        for cid in order:
            e = est_rows(cid)
            if cur and cur_bytes + e > limit:
                packs.append(cur)
                cur, cur_bytes = [], 0
            cur.append(cid)
            cur_bytes += e
        if cur:
            packs.append(cur)
        return packs

    # 分片数固定 47：正好对上 App 的 47 个 shard 键与 47 条 URL，
    # 分片越大单包 gzip 窗口利用越充分。用二分找出能得到 47 片的装箱上限。
    total = sum(est_rows(c) for c in order)
    lo, hi = int(total / (MAX_SHARDS + 3)), total
    best = pack(MAX_SHARD_BYTES)
    while lo < hi:
        mid = (lo + hi) // 2
        got = pack(mid)
        if len(got) > MAX_SHARDS:
            lo = mid + 1
        else:
            hi = mid
            if len(got) == MAX_SHARDS:
                best = got
    packs = pack(lo)
    print("装箱上限 %d 字节 → %d 片" % (lo, len(packs)))

    shard_meta, payloads = {}, {}
    for i, cids in enumerate(packs):
        sid = "s%02d" % (i + 1)
        dates, date_ix = [], {}
        texts, text_ix = [], {}
        confs, conf_ix = [], {}
        out_rows, counts = [], []
        for cid in cids:
            items = by_cid[cid]
            counts.append(len(items))
            for l in items:
                d = l["valid_from"] or ""
                if d not in date_ix:
                    date_ix[d] = len(dates)
                    dates.append(d)
                b = l["basis"] or ""
                ti = -1
                if b:
                    if b not in text_ix:
                        text_ix[b] = len(texts)
                        texts.append(b)
                    ti = text_ix[b]
                c = l["confidence"]
                ci = 0
                if c is not None:
                    pct = int(round(float(c) * 100))
                    if pct not in conf_ix:
                        conf_ix[pct] = len(confs)
                        confs.append(pct)
                    ci = conf_ix[pct]
                code, _mk = split_code(l["code"])
                out_rows.append([code, STRENGTH_CODE.get(l["strength"], 1), ti, date_ix[d], ci])
        payload = {
            "v": 3, "kind": "shard", "shard": sid,
            "gen": GEN,
            "cids": cids, "names": [cname.get(c) for c in cids], "counts": counts,
            "dates": dates, "texts": texts, "confs": confs, "rows": out_rows,
            "src": {"publisher": "同花顺", "credibility": "B", "kind": "数据库",
                    "title": "同花顺 F10 概念题材页（概念解析列）",
                    "locator": "basic.10jqka.com.cn/{code}/concept.html 的“概念解析”列",
                    "url_pattern": "http://basic.10jqka.com.cn/{code}/concept.html"},
        }
        payloads[sid] = payload
        shard_meta[sid] = {"cids": cids, "links": len(out_rows), "url": None}
    for sid, payload in payloads.items():
        p = SHARDS / f"{sid}.json"
        p.write_text(dumps(payload), "utf-8")
        shard_meta[sid]["bytes"] = p.stat().st_size
    return shard_meta, payloads, by_cid


def hash_all(kernel, docs, shard_payloads):
    """对全部产出内容算 hash（kernel 的 hash 字段先置空，避免自指）。"""
    h = hashlib.sha256()
    k = dict(kernel)
    k["meta"] = dict(kernel["meta"], hash="")
    h.update(dumps(k).encode())
    h.update(dumps(docs).encode())
    for sid in sorted(shard_payloads):
        h.update(dumps(shard_payloads[sid]).encode())
    return h.hexdigest()[:12]


def file_sha256(data):
    return hashlib.sha256(data).hexdigest()


def write_packages(kernel, docs, shard_payloads):
    """落盘 kernel/docs + 算 hash + 重写 + gzip 副本。返回 hash。

    docs_size 是 docs.json 的 UTF-16 码元数（= JS 的 String.length），
    同步时 App 用它核对「资料正文包有没有下全」，避免截断包被当成完整包。
    v9.14：每个文件再带一份明文 JSON（UTF-8）的 SHA-256 —— kernel.meta.docs_sha256、
    kernel.shards[sid].sha256；kernel 本体与 manifest 的 kernel_sha256 由 publish_manifest.py 记录。
    App 下载后先算 sha256 再解析/写盘，单文件被截断或混版会被当场拒绝。
    """
    kernel["meta"]["hash"] = ""
    docs_text = dumps(docs)
    kernel["meta"]["docs_size"] = len(docs_text.encode("utf-16-le")) // 2
    kernel["meta"]["docs_sha256"] = file_sha256(docs_text.encode("utf-8"))
    kernel["meta"]["hashes"] = "sha256"
    for sid in kernel.get("shards") or {}:
        sp = SHARDS / ("%s.json" % sid)
        if sp.exists() and sid in shard_payloads:
            kernel["shards"][sid]["sha256"] = file_sha256(sp.read_bytes())
    h = hash_all(kernel, docs, shard_payloads)
    kernel["meta"]["hash"] = h
    kp = OUT / "kernel.json"
    dp = OUT / "docs.json"
    kp.write_text(dumps(kernel), "utf-8")
    dp.write_text(docs_text, "utf-8")
    up = OUT / "upload"
    (up / "shards").mkdir(parents=True, exist_ok=True)
    gz_write(up / "kernel.json.gz", kp.read_bytes())
    gz_write(up / "docs.json.gz", dp.read_bytes())
    for sid in shard_payloads:
        gz_write(up / "shards" / f"{sid}.json.gz", (SHARDS / f"{sid}.json").read_bytes())
    for stale in (OUT / "core.json", up / "core.json.gz"):
        if stale.exists():
            stale.unlink()          # 旧单包格式不再产出，清掉免得误传
    return h


def main():
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row
    print("数据时间戳 gen=%s" % data_gen(con))
    OUT.mkdir(parents=True, exist_ok=True)
    SHARDS.mkdir(parents=True, exist_ok=True)
    for old in SHARDS.glob("s*.json"):
        old.unlink()

    ths_link = ("SELECT sc.* FROM stock_concepts sc JOIN sources s ON s.id=sc.source_id"
                " WHERE s.url LIKE ?")
    own_link = ("SELECT sc.* FROM stock_concepts sc LEFT JOIN sources s ON s.id=sc.source_id"
                " WHERE s.url IS NULL OR s.url NOT LIKE ?")

    concepts = rows(con, "SELECT * FROM concepts ORDER BY name")
    stocks = rows(con, "SELECT * FROM stocks ORDER BY code")
    links_own = rows(con, own_link, (THS_URL_PREFIX + "%",))
    links_ths = rows(con, ths_link, (THS_URL_PREFIX + "%",))
    print("概念 %d，股票 %d，自有关联 %d，同花顺关联 %d"
          % (len(concepts), len(stocks), len(links_own), len(links_ths)))
    cname = {c["id"]: c["name"] for c in concepts}

    shard_meta, payloads, by_cid = build_shards(links_ths, cname)
    print("分片 %d，合计 %.2f MB raw"
          % (len(shard_meta), sum(v["bytes"] for v in shard_meta.values()) / 1e6))

    # 趋势核心（v9.2 core_rule=trend_top）：cid → [[code, rank, gain, 起收, 止收], ...]
    trend_by_cid = {}
    for r in con.execute("select cid, code, core_rank, rally_gain, rally_p0, rally_p1"
                         " from stock_concepts"
                         " where core_rule='trend_top' and core_rank is not null and is_active=1"
                         " order by cid, core_rank"):
        trend_by_cid.setdefault(r["cid"], []).append(
            [r["code"], r["core_rank"],
             round(float(r["rally_gain"]), 4) if r["rally_gain"] is not None else None,
             round(float(r["rally_p0"]), 2) if r["rally_p0"] is not None else None,
             round(float(r["rally_p1"]), 2) if r["rally_p1"] is not None else None])

    index = []
    for sid, meta in shard_meta.items():
        for cid in meta["cids"]:
            items = by_cid[cid]
            e = {"cid": cid, "n": len(items), "shard": sid,
                 "core": [l["code"] for l in items if l["strength"] == "核心"]}
            if cid in trend_by_cid:
                e["trend"] = trend_by_cid[cid]
            index.append(e)

    core_sources = rows(con, "SELECT * FROM sources WHERE url IS NULL OR url NOT LIKE ?",
                        (THS_URL_PREFIX + "%",))
    history = rows(con,
                   "SELECT code,cid,strength,confidence,valid_from,valid_to,changed_at,change_type"
                   " FROM stock_concept_history"
                   " WHERE date(changed_at) >= date('now','-%d day')"
                   " ORDER BY id DESC LIMIT %d" % (HISTORY_DAYS, RECENT_ROWS))

    kernel = {
        "format": "v7", "kind": "kernel",
        "meta": {
            "schema": 7, "mobile": 1, "format": "v7",
            "generated_at": GEN,
            "date": (GEN or "")[:10],
            "source": "stockdb",
            "counts": {"stocks": len(stocks), "concepts": len(concepts),
                       "links": len(links_own) + len(links_ths),
                       "links_own": len(links_own), "links_ths": len(links_ths),
                       "shards": len(shard_meta), "sources": len(core_sources),
                       "notes": 0, "excerpts": 0},
            "core_rule": {"rule": "trend_top", "trend_concepts": len(trend_by_cid),
                          "trend_core_rows": sum(len(v) for v in trend_by_cid.values())},
            "hash": "",
            "docs_url": "",
            "ttl_days": ALERT_TTL_DAYS,
        },
        "stocks": slim_stocks(stocks),
        "concepts": concepts,
        "links": links_own,
        "ths_index": index,
        "shards": shard_meta,
        "link_history": history,
        "concept_relations": rows(con, "SELECT * FROM concept_relations"),
        "industries": rows(con, "SELECT * FROM industries"),
        "stock_industries": rows(con, "SELECT * FROM stock_industries"),
        "chain": rows(con, "SELECT * FROM industry_chain"),
        "business": rows(con, "SELECT * FROM company_business"),
        "financials": rows(con, "SELECT * FROM financials"),
        "metrics": rows(con, "SELECT * FROM metrics"),
        "events": rows(con, "SELECT * FROM events ORDER BY date DESC, id DESC"),
        "event_stocks": rows(con, "SELECT * FROM event_stocks"),
        "event_concepts": rows(con, "SELECT * FROM event_concepts"),
        "views": rows(con, "SELECT * FROM views"),
        "stock_relations": rows(con, "SELECT * FROM stock_relations"),
        "sources": core_sources,
        "tags": rows(con, "SELECT * FROM tags"),
        "entity_tags": rows(con, "SELECT * FROM entity_tags"),
        "ai_analyses": rows(con, "SELECT * FROM ai_analyses"),
        "batches": rows(con, "SELECT * FROM batches ORDER BY id DESC LIMIT 50"),
        "changelog": rows(con, "SELECT * FROM changelog ORDER BY id DESC LIMIT %d" % CHANGELOG_ROWS),
        "conflicts": rows(con, "SELECT * FROM conflicts"),
    }

    docs = {
        "format": "v7", "kind": "docs",
        "notes": rows(con, "SELECT * FROM notes ORDER BY date DESC, id DESC"),
        "note_stocks": rows(con, "SELECT * FROM note_stocks"),
        "note_concepts": rows(con, "SELECT * FROM note_concepts"),
        "excerpts": rows(con, "SELECT id,nid,seq,text,char_start,char_end,kind,created_at,updated_at"
                              " FROM excerpts ORDER BY nid, seq"),
        "excerpt_stocks": rows(con, "SELECT xid,code FROM excerpt_stocks"),
        "excerpt_concepts": rows(con, "SELECT xid,cid FROM excerpt_concepts"),
        # v6.1 时效条目（避雷针）：解禁 / 风险监控 / 严重异动，event_date 与 expire_at 分开 
        "alerts": alerts_rows(con),
        # v6.2 研报：本体 + 主覆盖/提及角色 + 预测 + 评级目标价变化（随资料包下发，不占启动路径）
        "reports": report_rows(con),
        "report_stocks": report_link_rows(con, "report_stocks", "code", ("role", "evidence")),
        "report_concepts": report_concept_rows(con),
        "report_forecasts": report_forecast_rows(con),
        "report_revisions": report_revision_rows(con),
    }
    # v6.2 行情快照 + 龙虎榜（列式，最近 N 个交易日；历史全量留在库）
    market, mcounts = market_payload(con)
    docs["market"] = market
    rec = rec_payload(con)
    if rec is not None:
        docs["rec"] = rec
    # v9.12 银行股息分析子页面：42 家上市银行的月度序列与现货指标（随资料包下发，不占启动路径）
    bank_div = bank_div_payload(con)
    if bank_div is not None:
        docs["bank_div"] = bank_div
    covers = []
    for c in kernel["conflicts"]:
        sa, sb, va = c.get("source_a"), c.get("source_b"), (c.get("value_a") or "")
        if sa is None or sb is None or not va:
            continue
        for x in docs["excerpts"]:
            if x.get("nid") != sa:
                continue
            t = x.get("text") or ""
            if va in t or (len(t) >= 12 and t in va):
                covers.append([x["id"], sb])
    docs["excerpt_covers"] = covers
    docs["meta"] = {"notes": len(docs["notes"]), "excerpts": len(docs["excerpts"]),
                    "excerpt_covers": len(covers), "alerts": len(docs.get("alerts") or []),
                    "reports": len(docs["reports"]),
                    "reports_active": len([r for r in docs["reports"] if (r.get("status") or "active") == "active"]),
                    "ttl_days": ALERT_TTL_DAYS}
    kernel["meta"]["counts"]["excerpt_covers"] = len(covers)
    kernel["meta"]["counts"]["alerts"] = len(docs.get("alerts") or [])
    kernel["meta"]["counts"]["notes"] = len(docs["notes"])
    kernel["meta"]["counts"]["excerpts"] = len(docs["excerpts"])
    # 研报计数进 meta：手机端设置页与同步结果直接读，不依赖扫描数据
    kernel["meta"]["counts"]["reports"] = len(docs["reports"])
    kernel["meta"]["counts"]["reports_active"] = len(
        [r for r in docs["reports"] if (r.get("status") or "active") == "active"])
    kernel["meta"]["counts"]["report_stocks"] = len(docs["report_stocks"])
    kernel["meta"]["counts"]["report_concepts"] = len(docs["report_concepts"])
    kernel["meta"]["counts"]["report_forecasts"] = len(docs["report_forecasts"])
    kernel["meta"]["counts"]["report_revisions"] = len(docs["report_revisions"])
    kernel["meta"]["counts"]["quotes"] = mcounts["quotes"]
    kernel["meta"]["counts"]["quote_dates"] = mcounts["quote_dates"]
    kernel["meta"]["counts"]["index_rows"] = mcounts["index_rows"]
    kernel["meta"]["counts"]["lhb"] = mcounts["lhb"]
    kernel["meta"]["counts"]["events"] = len(kernel["events"])
    kernel["meta"]["counts"]["batch_date"] = (GEN or "")[:10]
    kernel["meta"]["counts"]["snapshot"] = (market.get("meta") or {}).get("quote_date") or ""
    if rec is not None:
        kernel["meta"]["counts"]["rec_runs"] = len(rec["meta"]["runs"])
        kernel["meta"]["counts"]["rec_items"] = len(rec["items"])
        kernel["meta"]["counts"]["rec_evidence"] = len(rec["evidence"])
        kernel["meta"]["counts"]["rec_tracking"] = len(rec["tracking"])
        kernel["meta"]["counts"]["rec_run_date"] = rec["meta"]["run_date"]
        kernel["meta"]["counts"]["rec_status"] = rec["meta"]["status"]
        kernel["meta"]["counts"]["rec_empty"] = 1 if rec["meta"]["empty"] else 0
    else:
        kernel["meta"]["counts"]["rec_runs"] = 0
    kernel["meta"]["counts"]["trend_concepts"] = len(trend_by_cid)
    kernel["meta"]["counts"]["trend_core_rows"] = sum(len(v) for v in trend_by_cid.values())
    utf16_offsets(docs)

    h = write_packages(kernel, docs, payloads)
    up = OUT / "upload"
    gz_shards = sum((up / "shards" / f"{s}.json.gz").stat().st_size for s in shard_meta)
    print("kernel %.2f MB（gz %.2f MB）、docs %.2f MB（gz %.2f MB）、分片 %.2f MB（gz %.2f MB）"
          % ((OUT / "kernel.json").stat().st_size / 1e6,
             (up / "kernel.json.gz").stat().st_size / 1e6,
             (OUT / "docs.json").stat().st_size / 1e6,
             (up / "docs.json.gz").stat().st_size / 1e6,
             sum(v["bytes"] for v in shard_meta.values()) / 1e6,
             gz_shards / 1e6))
    print("hash %s；kernel：stocks=%d concepts=%d links=%d ths_index=%d"
          % (h, len(stocks), len(concepts), len(links_own), len(index)))
    print("研报：%d 篇（active %d / withdrawn %d）· 关联 %d 只股票 / %d 个概念 · 预测 %d 行 · 变化 %d 行"
          % (len(docs["reports"]), kernel["meta"]["counts"]["reports_active"],
             len(docs["reports"]) - kernel["meta"]["counts"]["reports_active"],
             len(docs["report_stocks"]), len(docs["report_concepts"]),
             len(docs["report_forecasts"]), len(docs["report_revisions"])))
    print("行情：%d 条个股日线（%d 个交易日）· %d 条指数日线 · 龙虎榜 %d 条"
          % (mcounts["quotes"], mcounts["quote_dates"], mcounts["index_rows"], mcounts["lhb"]))
    if rec is not None:
        print("机会推荐：%s v%d · 条目 %d（推荐 %d / 观察 %d / 风险 %d）· 证据 %d · 跟踪 %d · 批次 %d"
              % (rec["meta"]["run_date"], rec["meta"]["version"], len(rec["items"]),
                 sum(v for k, v in rec["meta"]["counts"].items()
                     if k in ("concept", "sector", "stock")),
                 rec["meta"]["counts"]["watch"], rec["meta"]["counts"]["risk"],
                 len(rec["evidence"]), len(rec["tracking"]), len(rec["meta"]["runs"])))
    else:
        print("机会推荐：库内无 rec_* 表或无批次，导出包不带 rec（App 显示空态）")
    print("docs_size=%d（UTF-16 码元，App 用它核对正文包完整性）"
          % kernel["meta"]["docs_size"])
    con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
