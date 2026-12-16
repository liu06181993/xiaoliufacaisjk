#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 组装条目（把研究层的事实 + 评分层拼成可入库的推荐条目）。

每条 item 结构：
  {kind, ref_type, ref_id, name, score_total, coverage, missing_dims, score{dim},
   confidence, review_status, status, thesis, catalyst, linkage, fundamentals,
   risks, invalidation, watch_indicators, wait_condition, risk_reason,
   related[], evidence_support[], evidence_counter[], _metrics{}}
证据一律来自真实记录（库内表 / 已采集的公开源），每条带 locator 与 excerpt。
"""
import json

from . import research as R
from . import scoring as S

NEG_NEWS = ("下调", "降价", "砍单", "推迟", "取消", "调查", "处罚", "违约", "减持", "预亏",
            "亏损", "下滑", "终止", "失败", "召回", "停产", "限产", "反倾销", "制裁", "退市")
NEG_ANN = ("减持", "风险提示", "问询函", "关注函", "诉讼", "仲裁", "预亏", "业绩下滑", "终止",
           "处罚", "立案", "违规", "担保", "质押", "解禁", "退市", "风险")
ST_MARK = ("ST", "*ST")


def _is_st(name):
    n = (name or "").upper()
    return any(m in n for m in ST_MARK)


def _ev(src_kind, title, url, publisher, publish_date, locator, excerpt,
        level="fact", cred="B", claim="", scope=None):
    """scope: industry / constituent —— 板块多源门槛用它区分「讲行业」与「讲成分股」。"""
    return {"stance": "support", "src_kind": src_kind, "title": title, "url": url,
            "publisher": publisher, "publish_date": publish_date, "locator": locator,
            "excerpt": (excerpt or "")[:300], "evidence_level": level, "credibility": cred,
            "claim": claim, "scope": scope}


def _counter(src_kind, title, url, publisher, publish_date, locator, excerpt, claim,
             level="fact", cred="B"):
    e = _ev(src_kind, title, url, publisher, publish_date, locator, excerpt, level, cred, claim)
    e["stance"] = "counter"
    return e


def _pick_support(bucket, limit=4):
    """支持证据：事实级优先，其次可信度高的；最多 limit 条。"""
    order = {"政策": 0, "公告": 1, "研报": 2, "事件": 3, "新闻": 4, "开源": 5}
    allv = []
    for k in ("policy", "ann", "reports", "events", "news", "oss"):
        for x in bucket.get(k, []):
            allv.append(x)
    allv.sort(key=lambda x: (0 if x.get("evidence_level") == "fact" else 1,
                             order.get(x.get("src_kind"), 9),
                             -(x.get("confidence") or 0)))
    out, seen = [], set()
    for x in allv:
        key = (x.get("title"), x.get("locator"))
        if key in seen:
            continue
        seen.add(key)
        out.append(_ev(x.get("src_kind"), x.get("title"), x.get("url"), x.get("publisher"),
                       x.get("publish_date"), x.get("locator"), x.get("excerpt"),
                       x.get("evidence_level", "fact"), x.get("credibility", "B"),
                       "原文命中「%s」" % (x.get("term") or ""),
                       scope=x.get("match_scope")))
        if len(out) >= limit:
            break
    return out


def _maxdate(items):
    ds = [(str(x.get("publish_date") or ""))[:10] for x in (items or [])]
    ds = [d for d in ds if d]
    return max(ds) if ds else None


def _asof_map(cfg, b, rep_date=None):
    """三个「证据驱动」维度的数据日期与窗口（窗口一律取 data_windows）。"""
    w = cfg["data_windows"]
    it = _maxdate(list(b.get("reports") or []) + list(b.get("news") or [])) or rep_date
    pc = _maxdate(list(b.get("policy") or []) + list(b.get("events") or [])
                  + list(b.get("ann") or []))
    cl = _maxdate(b.get("reports") or []) or rep_date
    return {"industry_trend": (it, max(int(w["report_days"]), int(w["news_days"]))),
            "policy_catalyst": (pc, max(int(w["policy_days"]), int(w["event_days"]),
                                        int(w["announcement_days"]))),
            "company_linkage": (cl, int(w["report_days"]))}


def _negative_hits(records, keywords, field="title"):
    out = []
    for i, x in enumerate(records or []):
        t = str(x.get(field) or "")
        for kw in keywords:
            if kw in t:
                out.append((i, kw, t))
                break
    return out


# ---------------------------------------------------------------- 概念 / 行业板块

def _constituent_roe(fin, codes):
    """成分股 ROE 中位数（只统计有 financials 的成分股）。返回 (中位数, 有效只数)。"""
    vals = []
    for c in codes:
        f = (fin or {}).get(c)
        if not f:
            continue
        v = f.get("ROE")
        if v and v.get("value") is not None:
            # 与 score_roe 同一口径：同期归母净利润 ≤ 0 的成分股，其 ROE 可能是负净资产
            # 造出来的正数（资不抵债），按亏损记 0，不让假象抬高中位数。
            npr = f.get("归母净利润")
            if npr and npr.get("value") is not None and float(npr["value"]) <= 0:
                vals.append(0.0)
            else:
                vals.append(float(v["value"]))
    if not vals:
        return None, 0
    vals.sort()
    return vals[len(vals) // 2], len(vals)


def build_concept_items(con, run_date, cfg, hits, trends, quotes, pe_vals, lhb, cname, fin=None):
    win = cfg["data_windows"]
    lim = cfg["limits"]
    if fin is None:
        fin = R.fin_latest(con, run_date)
    items = []
    trend_by_cid = {t["cid"]: t for t in trends}
    cands = set(trend_by_cid)
    for cid, b in hits.items():
        if len(b["reports"]) >= 3 or len(b["policy"]) >= 1:
            cands.add(cid)
    for c in con.execute("SELECT id FROM concepts WHERE rally_active=1"):
        cands.add(c["id"])
    meta = {c["id"]: dict(c) for c in con.execute(
        "SELECT id,name,category,alias,keywords,ext,core_rule,rally_active,rally_gain,"
        "rally_start,rally_end,rally_ended_days_ago FROM concepts")}

    for cid in cands:
        m = meta.get(cid)
        if not m:
            continue
        cons = R.concept_constituents(con, cid)
        if len(cons) < int(cfg["gates"]["min_constituents"]):
            continue
        bars = R.board_bars(con, cid)
        ps = R.price_stats(bars, run_date)
        core = [c for c in cons if c["strength"] == "核心"]
        codes = [c["code"] for c in cons]
        qrows = [quotes[c] for c in codes if c in quotes]
        pes = sorted(float(q["pe_ttm"]) for q in qrows
                     if q.get("pe_ttm") is not None and float(q["pe_ttm"]) > 0
                     and not R.is_outlier(q))
        neg_pe = [q for q in qrows if R.is_loss(q)]
        amts = sorted(float(q["amount"]) for q in qrows if q.get("amount"))
        amt_all = sorted(float(q["amount"]) for q in quotes.values() if q.get("amount"))
        lhb_codes = [c for c in codes if c in lhb]
        rep_cov = set()
        for c in codes:
            pass
        # 成分股研报覆盖：report_stocks 近 90 天
        import datetime as dt
        start = (dt.date.fromisoformat(run_date) - dt.timedelta(days=90)).isoformat()
        for r in con.execute(
                "SELECT DISTINCT rs.code FROM report_stocks rs JOIN reports r ON r.id=rs.rid "
                "WHERE r.date>=? AND r.date<=?", (start, run_date)):
            rep_cov.add(r["code"])
        cov_ratio = round(len([c for c in codes if c in rep_cov]) / len(codes), 4) if codes else None
        pe_med = pes[len(pes) // 2] if pes else None
        pe_pct = R.pct_rank(pe_med, pe_vals)
        b = hits.get(cid, {"policy": [], "news": [], "reports": [], "ann": [], "events": [], "oss": []})
        t = trend_by_cid.get(cid)

        sub = {
            "industry_trend": {
                "report_coverage": (S.score_report_coverage(len(b["reports"])),
                                    "近 %d 天研报命中 %d 篇" % (win["report_days"], len(b["reports"]))),
                "board_trend": (S.score_ret20(ps["ret20"]) if ps else None,
                                ("板块指数 20 日 %+.2f%%（截至 %s）" % (ps["ret20"] * 100, ps["as_of"]))
                                if ps else None),
                "news_hits": (S.score_news(len(b["news"])),
                              "近 %d 天快讯命中 %d 条" % (win["news_days"], len(b["news"]))),
            },
            "policy_catalyst": {
                "policy_hits": (S.score_policy(len(b["policy"])),
                                "近 %d 天政策命中 %d 条" % (win["policy_days"], len(b["policy"]))),
                "event_hits": (S.score_event_mix(
                    len([x for x in b["events"] if x.get("impact") == "利好"]),
                    len([x for x in b["events"] if x.get("impact") == "利空"])),
                    "近 %d 天事件 %d 条（利好 %d / 利空 %d）" % (
                        win["event_days"], len(b["events"]),
                        len([x for x in b["events"] if x.get("impact") == "利好"]),
                        len([x for x in b["events"] if x.get("impact") == "利空"]))),
                "announcement_hits": (S.score_count(len(b["ann"]), 0, 60, 100),
                                      "近 %d 天公告命中 %d 条" % (win["announcement_days"], len(b["ann"]))),
            },
            "company_linkage": {
                "constituent_quality": (S.score_band_count(len(core), [(2, 50), (10 ** 9, 100)]),
                                        "核心关联 %d 条 / 成分 %d 只" % (len(core), len(cons))),
                "constituent_coverage": (S.score_band_count(
                    len([c for c in codes if c in rep_cov]), [(5, 40), (20, 70), (10 ** 9, 100)]),
                    "近 90 天有研报覆盖的成分股 %d / %d" % (
                        len([c for c in codes if c in rep_cov]), len(codes))),
                "constituent_valuation": (S.score_percentile_inverse(pe_pct),
                                          "成分股 PE 中位数 %s，库内分位 %s" % (
                                              ("%.1f" % pe_med) if pe_med else "—",
                                              ("%.0f%%" % (pe_pct * 100)) if pe_pct is not None else "—")),
            },
            "price_volume": {
                "ret_20d": (S.score_ret20(ps["ret20"]) if ps else None,
                            ("20 日 %+.2f%%" % (ps["ret20"] * 100)) if ps else None),
                "drawdown_from_high": (S.score_drawdown(ps["drawdown"]) if ps else None,
                                       ("距 60 日高点 %.1f%%" % (ps["drawdown"] * 100)) if ps and ps["drawdown"] is not None else None),
                "volatility": (S.score_vol(ps["vol20"]) if ps else None,
                               ("20 日波动率 %.2f%%" % (ps["vol20"] * 100)) if ps else None),
            },
            "capital_attention": {
                "constituent_lhb": (S.score_band_count(len(lhb_codes), [(3, 50), (10 ** 9, 100)]),
                                    "近 %d 日龙虎榜上榜成分股 %d / %d" % (win["lhb_days"], len(lhb_codes), len(codes))),
                "constituent_amount": (S.score_percentile_direct(
                    R.pct_rank(amts[len(amts) // 2], amt_all) if amts else None),
                    "成分股成交额中位数分位"),
            },
            "valuation_risk": {
                "constituent_pe": (S.score_percentile_inverse(pe_pct),
                                   "成分股 PE 中位数分位 %s" % (
                                       ("%.0f%%" % (pe_pct * 100)) if pe_pct is not None else "—")),
                "constituent_loss": (round((1 - len(neg_pe) / max(1, len(qrows))) * 100, 1) if qrows else None,
                                     "负 PE 成分股 %d / 有行情成分股 %d" % (len(neg_pe), len(qrows))),
                "constituent_roe": (S.score_roe(_constituent_roe(fin, codes)[0]),
                                    (lambda mr: "成分股 ROE 中位数 %.2f%%（%d 只有财务数据）"
                                     % (mr[0], mr[1]) if mr[0] is not None
                                     else "成分股无 financials 数据")(_constituent_roe(fin, codes))),
                "overheat": (S.score_overheat(ps["ret20"] if ps else None,
                                              bool(m.get("rally_active") == 0 and m.get("rally_ended_days_ago")
                                                   and int(m.get("rally_ended_days_ago")) <= int(
                                                       cfg["risk_rules"].get("rally_ended_recent_days", 20)))),
                             "20 日涨幅 %s；上涨区间%s" % (
                                 ("%+.1f%%" % (ps["ret20"] * 100)) if ps else "—",
                                 "进行中" if m.get("rally_active") == 1 else
                                 ("已结束 %s 个交易日" % m.get("rally_ended_days_ago") if m.get("rally_ended_days_ago") else "无"))),
            },
        }
        sub, _stale = S.stale_adjust(cfg, sub, _asof_map(cfg, b), run_date)
        sub, _stale = S.stale_adjust(cfg, sub, _asof_map(cfg, b), run_date)
        dims = S.aggregate("concept", cfg, sub)
        total, coverage, missing_dims = S.total(cfg, dims)

        sup = _pick_support(b, limit=4)
        for _e in sup:                       # 板块：区分行业层面 / 成分股层面
            _e["scope"] = "industry" if _e.get("scope") == "industry" else "constituent"
        cnt = []
        for i, kw, title in _negative_hits(
                [x for x in (b["news"] + b["ann"])], NEG_NEWS + NEG_ANN):
            src = None
            for x in b["news"]:
                if x.get("title") == title:
                    src = x
                    break
            if not src:
                for x in b["ann"]:
                    if x.get("title") == title:
                        src = x
                        break
            if src:
                cnt.append(_counter(src.get("src_kind"), src.get("title"), src.get("url"),
                                    src.get("publisher"), src.get("publish_date"),
                                    src.get("locator"), src.get("excerpt"),
                                    "标题含负面词「%s」" % kw,
                                    src.get("evidence_level", "fact"), src.get("credibility", "B")))
        if (m.get("rally_active") == 0 and m.get("rally_ended_days_ago")
                and int(m.get("rally_ended_days_ago")) <= int(
                    cfg["risk_rules"].get("rally_ended_recent_days", 20))):
            cnt.append(_counter("行情", "板块上涨区间已结束", None, "库内 core_rule",
                                run_date, "concepts.id=%s rally_end=%s" % (cid, m.get("rally_end")),
                                "最近一次合格上涨区间已于 %s 结束（%s 个交易日前）" % (
                                    m.get("rally_end"), m.get("rally_ended_days_ago")),
                                "趋势可能已兑现", "fact", "B"))
        if pe_pct is not None and pe_pct >= float(cfg["risk_rules"]["pe_percentile_high"]):
            cnt.append(_counter("估值", "成分股 PE 中位数处于库内高分位", None, "quotes_daily",
                                run_date, "quotes_daily date=%s" % run_date,
                                "成分股 PE 中位数 %.1f，分位 %.0f%%" % (pe_med, pe_pct * 100),
                                "估值偏高，安全边际不足", "fact", "B"))
        if len(neg_pe) / max(1, len(qrows)) > 0.2:
            cnt.append(_counter("估值", "成分股中亏损股占比偏高", None, "quotes_daily", run_date,
                                "quotes_daily date=%s" % run_date,
                                "负 PE 成分股 %d / %d" % (len(neg_pe), len(qrows)),
                                "板块盈利质量分化", "fact", "B"))

        item = {
            "kind": "sector" if m.get("category") in ("行业", "产业链") else "concept",
            "ref_type": "concept", "ref_id": str(cid), "name": m["name"],
            "score_total": total, "coverage": coverage, "missing_dims": missing_dims,
            "score": dims,
            "evidence_support": sup, "evidence_counter": cnt,
            "constituents": len(cons), "ret20": ps["ret20"] if ps else None,
            "pe_percentile": pe_pct, "negative_pe": bool(neg_pe and len(neg_pe) > len(qrows) * 0.5),
            "rally_ended": bool(m.get("rally_active") == 0 and m.get("rally_ended_days_ago")
                                and int(m.get("rally_ended_days_ago")) <= int(
                                    cfg["risk_rules"].get("rally_ended_recent_days", 20))),
            "is_st": False,
            "related": [{"ref_type": "stock", "ref_id": c["code"], "name": c["name"]}
                        for c in (core[:8] or cons[:8])],
            "_metrics": {"constituents": len(cons), "core": len(core),
                         "reports": len(b["reports"]), "policy": len(b["policy"]),
                         "news": len(b["news"]), "ann": len(b["ann"]),
                         "events": len(b["events"]), "oss": len(b["oss"]),
                         "price": ps, "trend": bool(t)},
        }
        item["thesis"] = _concept_thesis(item, t)
        item["catalyst"] = _concept_catalyst(item, b)
        item["linkage"] = "成分股 %d 只，其中核心关联 %d 只；近 90 天有研报覆盖 %d 只。" % (
            len(cons), len(core), len([c for c in codes if c in rep_cov]))
        item["fundamentals"] = _concept_fund(item, ps, pe_med, pe_pct, len(neg_pe), len(qrows))
        item["risks"] = _concept_risks(item, m, ps)
        item["invalidation"] = ("若板块指数跌破 60 日均线且 20 日涨幅转负，或政策/研报命中连续两周归零，"
                                "则本条逻辑失效。")
        item["watch_indicators"] = ("板块指数 20 日涨幅与成交额、后续政策与研报命中数、"
                                    "成分股 PE 中位数分位、亏损股占比。")
        items.append(item)
    items.sort(key=lambda x: -(x["score_total"] or 0))
    return items


def build_sector_items(con, run_date, cfg, ind_hits, quotes, pe_vals, lhb, fin=None):
    """行业板块条目（ref_type='industry'，数据来自 industries / stock_industries）。

    与概念条目共用同一套六维评分与门槛，差异只有三处：
      1) 成分股来自 stock_industries，不是 stock_concepts；
      2) 行情必须用**真实行业指数**（research.industry_index_stats 读 index_daily 里的
         申万 801xxx.SI / 同花顺 881xxx.THS 官方日线）；成分股等权合成指数已退役，
         取不到真实指数的行业直接留空，不得回退合成；
         文案必须写「行业指数」并带上指数代码，不得再写「合成指数」（数值取自真实日线）；
      3) 命中来自 scan_industries（公告/研报按成分股代码归属，政策/快讯按简称归属）。
    """
    win = cfg["data_windows"]
    min_cons = int(cfg["gates"]["min_constituents"])
    if fin is None:
        fin = R.fin_latest(con, run_date)
    import datetime as _dt
    start90 = (_dt.date.fromisoformat(run_date) - _dt.timedelta(days=90)).isoformat()

    inds = [dict(r) for r in con.execute(
        "SELECT id,name,parent_id,level,definition,code FROM industries ORDER BY level,id")]
    if not inds:
        return []

    rep_cov = {r["code"] for r in con.execute(
        "SELECT DISTINCT rs.code FROM report_stocks rs JOIN reports r ON r.id=rs.rid "
        "WHERE r.date>=? AND r.date<=?", (start90, run_date))}
    amt_all = sorted(float(q["amount"]) for q in quotes.values() if q.get("amount"))

    items = []
    for m in inds:
        iid = m["id"]
        rows = [dict(r) for r in con.execute(
            "SELECT si.code, si.role, si.revenue_share, s.name "
            "FROM stock_industries si JOIN stocks s ON s.code=si.code WHERE si.iid=? "
            "ORDER BY si.code", (iid,))]
        cons = [r for r in rows if r["code"] in quotes]
        if len(cons) < min_cons:
            continue
        codes = [r["code"] for r in cons]
        qrows = [quotes[c] for c in codes if c in quotes]
        # 行业板块只用**真实行业指数**（申万 801xxx.SI / 同花顺 881xxx.THS）。
        # 成分股等权合成指数已按用户口径退役，取不到真实指数的行业直接留空。
        # 申万两级树：行业节点代码本身就是申万行业指数代码（801xxx → 801xxx.SI），
        # 直接查 industry_index_map；查不到说明该节点没有官方指数，按口径留空。
        _im = con.execute(
            "SELECT index_code, index_name, source FROM industry_index_map WHERE node_code=?",
            (m.get("code"),)).fetchone()
        idx_code = _im[0] if _im else None
        if not idx_code:
            continue
        ps = R.industry_index_stats(con, idx_code, run_date)
        if not ps:
            continue

        # v9.7 估值口径：亏损股 pe_ttm 已置 NULL 且 pe_flag='loss'；PE>300 标 outlier 不参与分位
        pes = sorted(float(q["pe_ttm"]) for q in qrows
                     if q.get("pe_ttm") is not None and q.get("pe_flag") != "outlier"
                     and float(q["pe_ttm"]) > 0)
        neg_pe = [q for q in qrows if q.get("pe_flag") == "loss"
                  or (q.get("pe_ttm") is not None and float(q["pe_ttm"]) <= 0)]
        outl = [q for q in qrows if q.get("pe_flag") == "outlier"]
        amts = sorted(float(q["amount"]) for q in qrows if q.get("amount"))
        lhb_codes = [c for c in codes if c in lhb]
        pe_med = pes[len(pes) // 2] if pes else None
        pe_pct = R.pct_rank(pe_med, pe_vals)
        cov_n = len([c for c in codes if c[:6] in {x[:6] for x in rep_cov}])
        b = ind_hits.get(iid, {"policy": [], "news": [], "reports": [], "ann": [],
                               "events": [], "oss": []})

        sub = {
            "industry_trend": {
                "report_coverage": (S.score_report_coverage(len(b["reports"])),
                                    "近 %d 天覆盖成分股的研报 %d 篇" % (win["report_days"], len(b["reports"]))),
                "board_trend": (S.score_ret20(ps["ret20"]),
                                "%s 指数（%s）20 日 %+.2f%%（截至 %s）" % (
                                    ps.get("index_name") or m["name"], ps["index_code"],
                                    ps["ret20"] * 100, ps["as_of"])),
                "news_hits": (S.score_news(len(b["news"])),
                              "近 %d 天点名成分股的快讯 %d 条" % (win["news_days"], len(b["news"]))),
            },
            "policy_catalyst": {
                "policy_hits": (S.score_policy(len(b["policy"])),
                                "近 %d 天点名成分股/行业的政策 %d 条（间接）" % (
                                    win["policy_days"], len(b["policy"]))),
                "event_hits": (S.score_event_mix(
                    len([x for x in b["events"] if x.get("impact") == "利好"]),
                    len([x for x in b["events"] if x.get("impact") == "利空"])),
                    "近 %d 天库内事件（间接）" % win["event_days"]),
                # 行业公告已按实质性过滤（research.ann_is_material），0 条记缺失而不是 0 分：
                # 「没有实质性公告」是证据缺失，不是利空。
                "announcement_hits": (S.score_evidence_count(len(b["ann"])),
                                      "近 %d 天成分股实质性公告 %d 条（例行公告已剔除）" % (
                                          win["announcement_days"], len(b["ann"]))),
            },
            "company_linkage": {
                "constituent_quality": (S.score_band_count(len(cons), [(2, 50), (10 ** 9, 100)]),
                                        "行业成分股 %d 只（库内行业归属）" % len(cons)),
                "constituent_coverage": (S.score_band_count(cov_n, [(5, 40), (20, 70), (10 ** 9, 100)]),
                                         "近 90 天有研报覆盖的成分股 %d / %d" % (cov_n, len(codes))),
                "constituent_valuation": (S.score_percentile_inverse(pe_pct),
                                          "成分股 PE 中位数 %s，库内分位 %s" % (
                                              ("%.1f" % pe_med) if pe_med else "—",
                                              ("%.0f%%" % (pe_pct * 100)) if pe_pct is not None else "—")),
            },
            "price_volume": {
                "ret_20d": (S.score_ret20(ps["ret20"]),
                            "行业指数 %s 20 日 %+.2f%%" % (idx_code, ps["ret20"] * 100)),
                "drawdown_from_high": (S.score_drawdown(ps["drawdown"]),
                                       "距 60 日高点 %.1f%%" % ((ps["drawdown"] or 0) * 100)),
                "volatility": (S.score_vol(ps["vol20"]),
                               "行业指数 %s 20 日波动率 %.2f%%" % (idx_code, ps["vol20"] * 100)),
            },
            "capital_attention": {
                "constituent_lhb": (S.score_band_count(len(lhb_codes), [(3, 50), (10 ** 9, 100)]),
                                    "近 %d 日龙虎榜上榜成分股 %d / %d" % (
                                        win["lhb_days"], len(lhb_codes), len(codes))),
                "constituent_amount": (S.score_percentile_direct(
                    R.pct_rank(amts[len(amts) // 2], amt_all) if amts else None),
                    "成分股成交额中位数分位"),
            },
            "valuation_risk": {
                "constituent_pe": (S.score_percentile_inverse(pe_pct),
                                   "成分股 PE 中位数分位 %s" % (
                                       ("%.0f%%" % (pe_pct * 100)) if pe_pct is not None else "—")),
                "constituent_loss": (round((1 - len(neg_pe) / max(1, len(qrows))) * 100, 1) if qrows else None,
                                     "亏损成分股 %d / 有行情成分股 %d" % (len(neg_pe), len(qrows))),
                "constituent_roe": (S.score_roe(_constituent_roe(fin, codes)[0]),
                                    (lambda mr: "成分股 ROE 中位数 %.2f%%（%d 只有财务数据）"
                                     % (mr[0], mr[1]) if mr[0] is not None
                                     else "成分股无 financials 数据")(_constituent_roe(fin, codes))),
                "overheat": (S.score_overheat(ps["ret20"], False),
                             "行业指数 %s 20 日涨幅 %+.1f%%" % (idx_code, ps["ret20"] * 100)),
            },
        }
        dims = S.aggregate("concept", cfg, sub)
        total, coverage, missing_dims = S.total(cfg, dims)

        sup = _pick_support(b, limit=4)
        for _e in sup:                       # 板块：区分行业层面 / 成分股层面
            _e["scope"] = "industry" if _e.get("scope") == "industry" else "constituent"
        cnt = []
        if pe_pct is not None and pe_pct >= float(cfg["risk_rules"]["pe_percentile_high"]):
            cnt.append(_counter("估值", "成分股 PE 中位数处于库内高分位", None, "quotes_daily",
                                run_date, "quotes_daily date=%s" % run_date,
                                "成分股 PE 中位数 %.1f，分位 %.0f%%" % (pe_med, pe_pct * 100),
                                "估值偏高，安全边际不足", "fact", "B"))
        if len(neg_pe) / max(1, len(qrows)) > 0.2:
            cnt.append(_counter("估值", "成分股中亏损股占比偏高", None, "quotes_daily", run_date,
                                "quotes_daily date=%s · pe_flag='loss'" % run_date,
                                "亏损成分股 %d / %d" % (len(neg_pe), len(qrows)),
                                "板块盈利质量分化", "fact", "B"))

        item = {
            "kind": "sector", "ref_type": "industry", "ref_id": str(iid), "name": m["name"],
            # 业务主键：申万行业代码（801054…）。行业树重建后 id 会漂移，code 不会。
            "industry_code": m.get("code"), "industry_level": m.get("level"),
            "score_total": total, "coverage": coverage, "missing_dims": missing_dims,
            "score": dims, "evidence_support": sup, "evidence_counter": cnt,
            "constituents": len(cons), "ret20": ps["ret20"],
            "pe_percentile": pe_pct,
            "negative_pe": bool(neg_pe and len(neg_pe) > len(qrows) * 0.5),
            "rally_ended": False, "is_st": False,
            "related": [{"ref_type": "stock", "ref_id": r["code"], "name": r["name"]}
                        for r in cons[:8]],
            "_metrics": {"constituents": len(cons), "reports": len(b["reports"]),
                         "policy": len(b["policy"]), "news": len(b["news"]),
                         "ann": len(b["ann"]), "events": len(b["events"]),
                         "outliers": len(outl), "price": ps,
                         "level": m.get("level"),
                         "index_code": idx_code, "index_source": (_im[2] if _im else None),
                         "synthetic_index": False},
        }
        item["thesis"] = ("%s（%s级行业）：成分股 %d 只，近 %d 天覆盖成分股的研报 %d 篇、"
                          "公告 %d 条、快讯 %d 条。" % (
                              m["name"], m.get("level") or 1, len(cons), win["report_days"],
                              len(b["reports"]), len(b["ann"]), len(b["news"])))
        item["catalyst"] = _concept_catalyst(item, b)
        item["linkage"] = ("行业归属来自库内 stock_industries（东财行业分类）。"
                           "行情为**真实行业指数** %s（%s 发布），非成分股合成。"
                           "证据是**成分股层面**的（覆盖某只成分股的研报/实质性公告），"
                           "不等于行业层面的直接利好。" % (
                               ps["index_code"],
                               "申万宏源研究" if ps["index_code"].endswith(".SI") else "同花顺"))
        item["fundamentals"] = ("%s 指数（%s）截至 %s：20 日 %+.2f%%、距 60 日高点 %.1f%%、波动率 %.2f%%；"
                                "成分股 PE 中位数 %s（分位 %s），亏损 %d 只，PE>300 剔除 %d 只。" % (
                                    ps.get("index_name") or m["name"], ps["index_code"],
                                    ps["as_of"], ps["ret20"] * 100, (ps["drawdown"] or 0) * 100,
                                    ps["vol20"] * 100,
                                    ("%.1f" % pe_med) if pe_med else "—",
                                    ("%.0f%%" % (pe_pct * 100)) if pe_pct is not None else "—",
                                    len(neg_pe), len(outl)))
        items.append(item)
    return items


def _concept_thesis(item, t):
    parts = ["%s：近 30 天研报命中 %d 篇、政策 %d 条、快讯 %d 条、公告 %d 条。" % (
        item["name"], item["_metrics"]["reports"], item["_metrics"]["policy"],
        item["_metrics"]["news"], item["_metrics"]["ann"])]
    if t:
        parts.append("判定为%s（来源跨度 %d 天）。" % (t["sustainability"], t["span_days"]))
    return "".join(parts)


def _concept_catalyst(item, b):
    out = []
    if b["policy"]:
        out.append("政策：%s" % b["policy"][0]["title"])
    if b["ann"]:
        out.append("公告：%s" % b["ann"][0]["title"])
    if b["reports"]:
        out.append("研报：%s（%s）" % (b["reports"][0]["title"], b["reports"][0]["publisher"]))
    if b["news"]:
        out.append("快讯：%s" % b["news"][0]["title"])
    return "；".join(out) if out else "暂无明确催化"


def _concept_fund(item, ps, pe_med, pe_pct, neg_pe, nq):
    s = []
    if ps:
        s.append("板块指数截至 %s：20 日 %+.2f%%、距 60 日高点 %.1f%%、20 日波动率 %.2f%%。" % (
            ps["as_of"], ps["ret20"] * 100, (ps["drawdown"] or 0) * 100, ps["vol20"] * 100))
    else:
        s.append("板块指数日线缺失，无法给出趋势数据。")
    if pe_med:
        s.append("成分股 PE 中位数 %.1f（库内分位 %s），亏损股 %d/%d。" % (
            pe_med, ("%.0f%%" % (pe_pct * 100)) if pe_pct is not None else "—", neg_pe, nq))
    return "".join(s)


def _concept_risks(item, m, ps):
    r = []
    if ps and ps["ret20"] is not None and ps["ret20"] > 0.25:
        r.append("已明显上涨（20 日 %+.1f%%），追高风险" % (ps["ret20"] * 100))
    if m.get("rally_active") == 0 and m.get("rally_ended_days_ago"):
        r.append("上涨区间已结束 %s 个交易日" % m.get("rally_ended_days_ago"))
    r.append("概念关联不等于成分股实际受益，需逐只核实业务参与度")
    r.append("板块盈利与供需数据缺失，景气度无法量化")
    return "；".join(r)


# ---------------------------------------------------------------- 个股

def _fin_val(fnode, item):
    """从 fin_latest 的结果里取某指标的值；没有返回 None（不估算）。"""
    if not fnode:
        return None
    v = fnode.get(item)
    return v["value"] if v else None


def _fin_basis(fnode, item, unit):
    if not fnode or item not in fnode:
        return "financials 无「%s」（未入库或公告日晚于数据截止日）" % item
    v = fnode[item]
    return "%s %s（%s，公告日 %s）" % (
        item, ("%.2f%s" % (float(v["value"]), unit)) if v["value"] is not None else "—",
        v["period"] or "—", v["disclose_date"] or "—")


def _fin_growth(fnode):
    """营收同比与净利同比合成一个增长分。

    两者都为正 → 取均值（经营杠杆带来的利润快于收入是正常的）；
    任一为负 → 取较低者：收入在萎缩的公司不能因为利润一次性暴增而被记成高增长
    （实测合百集团 2026Q3 营收 -10.5%、归母净利 +129.6%，均值会给出 100 分，
    掩盖了主业收缩）。两者都缺返回 None。
    """
    if not fnode:
        return None
    vals = []
    for item in ("营业收入", "归母净利润"):
        v = fnode.get(item)
        if v and v.get("yoy") is not None:
            vals.append(float(v["yoy"]))
    if not vals:
        return None
    if len(vals) == 1:
        return round(vals[0], 2)
    if min(vals) < 0:
        return round(min(vals), 2)
    return round(sum(vals) / len(vals), 2)


def _fin_growth_basis(fnode):
    if not fnode:
        return "financials 无同比数据"
    parts, vals = [], []
    for item in ("营业收入", "归母净利润"):
        v = fnode.get(item)
        if v and v.get("yoy") is not None:
            parts.append("%s %+.1f%%" % (item, float(v["yoy"])))
            vals.append(float(v["yoy"]))
    if not parts:
        return "financials 无同比数据"
    tail = "（%s，同口径同比）" % (fnode["营业收入"]["period"] or fnode["归母净利润"]["period"] or "—")
    if len(vals) == 2 and min(vals) < 0:
        tail = "（%s，同口径同比；营收与净利背离，按较弱项计）" % (
            fnode["营业收入"]["period"] or "—")
    return "、".join(parts) + tail


def _fin_cash_basis(fnode):
    if not fnode:
        return "financials 无现金流数据"
    ocf = fnode.get("经营活动现金流净额")
    npf = fnode.get("归母净利润")
    if not ocf or not npf:
        return "financials 缺经营现金流或归母净利润"
    if npf["value"] is None or float(npf["value"]) <= 0:
        return "归母净利润 %.2f 元 ≤ 0，比值无意义" % (float(npf["value"] or 0))
    return "经营现金流 %.2f 亿 / 归母净利 %.2f 亿 = %.2f" % (
        float(ocf["value"] or 0) / 1e8, float(npf["value"]) / 1e8,
        float(ocf["value"] or 0) / float(npf["value"]))


def build_stock_items(con, run_date, cfg, concept_items, quotes, pe_vals, lhb, rep_primary,
                      profiles, hits, terms_by_cid, rep_primary_30=None, fin=None):
    win = cfg["data_windows"]
    lim = cfg["limits"]
    # v9.7：财务指标（financials，公告日≤run_date 的最新一期）。不传就现取一次。
    if fin is None:
        fin = R.fin_latest(con, run_date)
    # v9.7：报告覆盖度要按 data_windows.report_days（30 天）算；原先三处共用 90 天字典，
    # 文案却写「近 30 天」，属于窗口与标签不一致（审计 D3）。没传 30 天表时按旧行为回退。
    rep30 = rep_primary_30 if rep_primary_30 is not None else rep_primary
    # v3 过期衰减：每股最近一篇研报日期（窗口放宽到 2×report_days，用于判断超期）
    _rep_latest = {}
    for r in con.execute(
            "SELECT rs.code, MAX(r.date) d FROM report_stocks rs JOIN reports r ON r.id=rs.rid "
            "WHERE r.date IS NOT NULL AND r.date<=? AND r.date>=date(?, ?) GROUP BY rs.code",
            (run_date, run_date, "-%d day" % (2 * int(win["report_days"])))):
        _rep_latest[str(r["code"])[:6]] = str(r["d"])
    top = [c for c in concept_items if c["kind"] == "concept"][:6]
    seen, cands = set(), []
    for ci in top:
        cid = int(ci["ref_id"])
        for c in R.concept_constituents(con, cid, limit=60):
            code = c["code"]
            if code in seen or code not in quotes:
                continue
            if _is_st(c["name"]):
                continue
            bars = R.stock_bars(con, code)
            if not bars:
                continue
            seen.add(code)
            cands.append({"code": code, "name": c["name"], "cid": cid,
                          "strength": c["strength"], "basis": c["basis"],
                          "industry": c["industry"], "concept": ci["name"],
                          "concept_score": ci["score_total"]})
    cands.sort(key=lambda x: (0 if x["strength"] == "核心" else 1,
                              -(rep_primary.get(x["code"], 0)),
                              -(x["concept_score"] or 0)))
    cands = cands[:int(lim["max_company_profile_fetch"])]

    items = []
    for cd in cands:
        code = cd["code"]
        q = quotes[code]
        bars = R.stock_bars(con, code)
        ps = R.price_stats(bars, run_date)
        if not ps:
            continue
        prof = (profiles or {}).get(code[:6]) or {}
        cterms = terms_by_cid.get(cd["cid"], [])
        matched, mkind = R.profile_match(prof, cterms)
        core_links = con.execute(
            "SELECT COUNT(*) n FROM stock_concepts WHERE code=? AND is_active=1 AND strength='核心'",
            (code,)).fetchone()["n"]
        fcs = R.forecasts_for(con, code, run_date, win["forecast_days"])
        pe = q.get("pe_ttm")
        # PE>300 的离群值：保留展示值，但不参与维度打分的分位计算（用户确认口径）
        _outlier = R.is_outlier(q)
        pe_pct = (R.pct_rank(float(pe), pe_vals)
                  if pe is not None and float(pe) > 0 and not _outlier else None)
        amt_all = sorted(float(x["amount"]) for x in quotes.values() if x.get("amount"))
        amt_pct = R.pct_rank(float(q["amount"]), amt_all) if q.get("amount") else None
        turn_all = sorted(float(x["turnover"]) for x in quotes.values() if x.get("turnover") is not None)
        turn_pct = R.pct_rank(float(q["turnover"]), turn_all) if q.get("turnover") is not None else None
        lhb_rows = lhb.get(code, [])
        stk = con.execute("SELECT pb, name, industry FROM stocks WHERE code=?", (code,)).fetchone()
        pb = stk["pb"] if stk else None
        pb_all = sorted(float(r[0]) for r in con.execute(
            "SELECT pb FROM stocks WHERE pb IS NOT NULL AND pb>0"))
        pb_pct = R.pct_rank(float(pb), pb_all) if pb else None
        cid_concept = con.execute("SELECT rally_active,rally_ended_days_ago FROM concepts WHERE id=?",
                                  (cd["cid"],)).fetchone()

        sub = {
            "industry_trend": {
                "report_coverage": (S.score_report_coverage(rep30.get(code, 0)),
                                    "近 %d 天研报覆盖 %d 篇" % (win["report_days"], rep30.get(code, 0))),
                "board_trend": (S.score_ret20(ps["ret20"]),
                                "个股 20 日 %+.2f%%（截至 %s）" % (ps["ret20"] * 100, ps["as_of"])),
                "news_hits": (S.score_news(len([x for x in hits.get(cd["cid"], {}).get("news", [])
                                                if cd["name"] in (x.get("title") or "")])),
                              "当日采集的产业快讯中点名本公司 %d 条" % (len(
                                  [x for x in hits.get(cd["cid"], {}).get("news", [])
                                   if cd["name"] in (x.get("title") or "")]))),
                "earnings_revision": (S.score_revision(fcs),
                                      "窗口内研报预测 %d 条" % len(fcs)),
                # v9.7 基本面：营收/净利同比、毛利率、现金流质量（financials，口径见 research.fin_latest）
                "growth": (S.score_growth(_fin_growth(fin.get(code))),
                           _fin_growth_basis(fin.get(code))),
                "gross_margin": (S.score_gross_margin(_fin_val(fin.get(code), "销售毛利率")),
                                 _fin_basis(fin.get(code), "销售毛利率", "%")),
                "cash_quality": (S.score_cash_quality(_fin_val(fin.get(code), "经营活动现金流净额"),
                                                      _fin_val(fin.get(code), "归母净利润")),
                                 _fin_cash_basis(fin.get(code))),
            },
            "policy_catalyst": {
                "policy_hits": (S.score_policy(len(hits.get(cd["cid"], {}).get("policy", []))),
                                "所属概念近 %d 天政策命中 %d 条（间接）" % (
                                    win["policy_days"], len(hits.get(cd["cid"], {}).get("policy", [])))),
                "event_hits": (S.score_event_mix(
                    len([x for x in hits.get(cd["cid"], {}).get("events", []) if x.get("impact") == "利好"]),
                    len([x for x in hits.get(cd["cid"], {}).get("events", []) if x.get("impact") == "利空"])),
                    "所属概念近 %d 天事件（间接）" % win["event_days"]),
                "announcement_hits": (S.score_evidence_count(
                    len([x for x in hits.get(cd["cid"], {}).get("ann", []) if x.get("code") == code[:6]])),
                    "当日采集的巨潮公告命中本公司 %d 条" % len(
                        [x for x in hits.get(cd["cid"], {}).get("ann", []) if x.get("code") == code[:6]])),
            },
            "company_linkage": {
                "revenue_match": ((100.0 if mkind == "revenue" else 60.0) if matched else
                                  (0.0 if prof else None),
                                  ((("主营构成命中「%s」" if mkind == "revenue" else "经营范围命中「%s」")
                                    % "、".join(matched)) if matched else
                                   ("已抓公司概况但未命中概念词" if prof else "未取得公司概况"))),
                "core_concept_links": (S.score_count(core_links, 0, 60, 100),
                                       "库内核心概念关联 %d 条" % core_links),
                "report_primary": (S.score_evidence_count(rep_primary.get(code, 0)),
                                   "近 90 天主覆盖研报 %d 篇" % rep_primary.get(code, 0)),
                "business_scope_match": ((100.0 if matched else 0.0) if prof else None,
                                         "经营范围命中「%s」" % "、".join(matched) if matched else
                                         ("已抓概况未命中" if prof else "未取得公司概况")),
            },
            "price_volume": {
                "ret_20d": (S.score_ret20(ps["ret20"]), "20 日 %+.2f%%" % (ps["ret20"] * 100)),
                "drawdown_from_high": (S.score_drawdown(ps["drawdown"]),
                                       "距 60 日高点 %.1f%%" % ((ps["drawdown"] or 0) * 100)),
                "volatility": (S.score_vol(ps["vol20"]), "20 日波动率 %.2f%%" % (ps["vol20"] * 100)),
                "turnover_stability": (S.score_turnover_stability(turn_pct),
                                       "当日换手率 %.2f%%，库内分位 %s" % (
                                           float(q["turnover"]) if q.get("turnover") is not None else 0,
                                           ("%.0f%%" % (turn_pct * 100)) if turn_pct is not None else "—")),
            },
            "capital_attention": {
                "lhb_hits": (S.score_evidence_count(len(lhb_rows)),
                             "近 %d 日龙虎榜 %d 次" % (win["lhb_days"], len(lhb_rows))),
                "amount_rank": (S.score_percentile_direct(amt_pct),
                                "当日成交额 %.2f 亿，库内分位 %s" % (
                                    float(q["amount"]) / 1e8 if q.get("amount") else 0,
                                    ("%.0f%%" % (amt_pct * 100)) if amt_pct is not None else "—")),
                "report_density": (S.score_evidence_count(rep30.get(code, 0)),
                    "近 %d 天研报密度 %d 篇" % (win["report_days"], rep30.get(code, 0))),
            },
            "valuation_risk": {
                "pe_percentile": (S.score_percentile_inverse(pe_pct) if pe_pct is not None else
                                  (0.0 if R.is_loss(q) else None),
                                  "PE(TTM) %s，分位 %s%s" % (
                                      ("%.1f" % float(pe)) if pe is not None else "—",
                                      ("%.0f%%" % (pe_pct * 100)) if pe_pct is not None else "—",
                                      "（PE>300 属离群值，不参与分位打分）" if _outlier else
                                      ("（亏损，PE 不适用）" if R.is_loss(q) else ""))),
                "pb_percentile": (S.score_percentile_inverse(pb_pct),
                                  "PB %s，分位 %s" % (
                                      ("%.2f" % float(pb)) if pb else "—",
                                      ("%.0f%%" % (pb_pct * 100)) if pb_pct is not None else "—")),
                "st_flag": (0.0 if _is_st(stk["name"] if stk else cd["name"]) else 100.0,
                            "非 ST" if not _is_st(stk["name"] if stk else cd["name"]) else "ST"),
                "dividend_yield": (S.score_dividend_yield(q.get("dividend_yield")),
                                   ("股息率(TTM) %.2f%%" % float(q["dividend_yield"]))
                                   if q.get("dividend_yield") is not None else "未取得股息率"),
                "roe": (S.score_roe(_fin_val(fin.get(code), "ROE"),
                                    _fin_val(fin.get(code), "归母净利润")),
                        _fin_basis(fin.get(code), "ROE", "%")),
                "debt_ratio": (S.score_debt_ratio(_fin_val(fin.get(code), "资产负债率")),
                               _fin_basis(fin.get(code), "资产负债率", "%")),
                "overheat": (S.score_overheat(ps["ret20"], bool(
                    cid_concept and cid_concept["rally_active"] == 0 and cid_concept["rally_ended_days_ago"]
                    and int(cid_concept["rally_ended_days_ago"]) <= int(
                        cfg["risk_rules"].get("rally_ended_recent_days", 20)))),
                             "20 日 %+.1f%%；所属概念上涨区间%s" % (
                                 ps["ret20"] * 100,
                                 "进行中" if cid_concept and cid_concept["rally_active"] == 1 else "已结束/无")),
            },
        }
        _sb = hits.get(cd["cid"], {}) or {}
        sub, _stale = S.stale_adjust(cfg, sub, _asof_map(cfg, _sb, rep_date=_rep_latest.get(code)),
                                     run_date)
        dims = S.aggregate("stock", cfg, sub)
        total, coverage, missing_dims = S.total(cfg, dims)

        # 证据
        sup = []
        if cd["basis"]:
            sup.append(_ev("概念关联", "%s ↔ %s" % (cd["name"], cd["concept"]), None, "库内 stock_concepts",
                           run_date, "stock_concepts(code=%s,cid=%s).basis" % (code, cd["cid"]),
                           cd["basis"], "fact", "B", "库内概念关联依据"))
        if matched:
            sup.append(_ev("公司概况", "%s 主营/经营范围命中概念词" % cd["name"],
                           prof.get("source_url"), "东方财富 F10", run_date,
                           "company_profile[%s].%s" % (code[:6], mkind),
                           "；".join(x for x in [prof.get("main_business"), prof.get("business_scope")] if x)[:280],
                           "fact", "B", "实际业务参与度（%s）" % ("主营构成" if mkind == "revenue" else "经营范围")))
        for r in con.execute(
                "SELECT r.title,r.org,r.date,r.url,r.rating FROM report_stocks rs "
                "JOIN reports r ON r.id=rs.rid WHERE rs.code=? AND r.date>=? AND r.date<=? "
                "ORDER BY r.date DESC LIMIT 2",
                (code, _days_ago(run_date, win["report_days"]), run_date)):
            sup.append(_ev("研报", r["title"], r["url"], r["org"] or "券商", r["date"],
                           "reports 命中（主覆盖）", r["title"], "fact", "B",
                           "券商覆盖（评级 %s）" % (r["rating"] or "未给")))
        for x in hits.get(cd["cid"], {}).get("policy", [])[:1]:
            sup.append(_ev("政策", x.get("title"), x.get("url"), x.get("publisher"),
                           x.get("publish_date"), x.get("locator"), x.get("excerpt"),
                           "inference", x.get("credibility", "A"),
                           "【间接】所属概念「%s」的政策催化，不等于本公司直接受益" % cd["concept"]))
        for x in hits.get(cd["cid"], {}).get("ann", []):
            if x.get("code") == code[:6]:
                sup.append(_ev("公告", x.get("title"), x.get("url"), x.get("publisher"),
                               x.get("publish_date"), x.get("locator"), x.get("excerpt"),
                               "fact", "A", "本公司公告"))
                break

        # v9.7（审计 D2）：快讯、库内事件也参与 news_hits / event_hits 打分，
        # 必须同样落到证据链；否则用户点开证据链看不到「这条分是怎么来的」。
        for x in hits.get(cd["cid"], {}).get("news", []):
            if cd["name"] in (x.get("title") or ""):
                sup.append(_ev("新闻", x.get("title"), x.get("url"), x.get("publisher"),
                               x.get("publish_date"), x.get("locator"), x.get("excerpt"),
                               "fact", x.get("credibility", "B"),
                               "快讯标题点名本公司"))
                break
        for x in hits.get(cd["cid"], {}).get("events", []):
            sup.append(_ev("事件", x.get("title"), x.get("url"), x.get("publisher"),
                           x.get("publish_date"), x.get("locator"), x.get("excerpt"),
                           "inference", x.get("credibility", "B"),
                           "【间接】所属概念「%s」的库内事件（%s）"
                           % (cd["concept"], x.get("impact") or "未标方向")))
            break

        cnt = []
        for r in con.execute(
                "SELECT r.title,r.org,r.date,r.url,r.rating FROM report_stocks rs "
                "JOIN reports r ON r.id=rs.rid WHERE rs.code=? AND r.date>=? AND r.date<=?",
                (code, _days_ago(run_date, win["report_days"]), run_date)):
            if (r["rating"] or "") in ("中性", "减持", "卖出"):
                cnt.append(_counter("研报", r["title"], r["url"], r["org"] or "券商", r["date"],
                                    "reports 命中（主覆盖）", r["title"],
                                    "券商评级为「%s」，非看多" % r["rating"], "fact", "B"))
        for i, kw, title in _negative_hits(
                [x for x in hits.get(cd["cid"], {}).get("ann", []) if x.get("code") == code[:6]],
                NEG_ANN):
            cnt.append(_counter("公告", title, None, "巨潮资讯", run_date,
                                "公告命中负面词「%s」" % kw, title, "公告含风险信号", "fact", "A"))
        if R.is_loss(q):
            cnt.append(_counter("估值", "PE(TTM) 为负", None, "quotes_daily", run_date,
                                "quotes_daily(date=%s,code=%s) · pe_flag='loss'" % (run_date, code),
                                "PE(TTM)=%s，公司处于亏损" % (
                                    q.get("pe_ttm_raw") if q.get("pe_ttm_raw") is not None else "负值"),
                                "基本面亏损", "fact", "B"))
        elif pe_pct is not None and pe_pct >= float(cfg["risk_rules"]["pe_percentile_high"]):
            cnt.append(_counter("估值", "PE 处于库内高分位", None, "quotes_daily", run_date,
                                "quotes_daily(date=%s,code=%s)" % (run_date, code),
                                "PE(TTM)=%.1f，分位 %.0f%%" % (float(pe), pe_pct * 100),
                                "估值偏高", "fact", "B"))
        if ps["ret20"] > float(cfg["risk_rules"]["overheat_ret_20d"]):
            cnt.append(_counter("行情", "近 20 日涨幅过热", None, "bar_cache", ps["as_of"],
                                "bar_cache(code=%s) 近 20 日" % code[:6],
                                "20 日涨幅 %+.2f%%" % (ps["ret20"] * 100), "已大幅上涨，追高风险", "fact", "B"))
        for row in lhb_rows:
            if row["net"] is not None and float(row["net"]) < 0:
                cnt.append(_counter("资金", "龙虎榜净卖出", None, "东方财富龙虎榜", row["date"],
                                    "lhb(date=%s,code=%s)" % (row["date"], code),
                                    "净卖出 %.0f 元" % float(row["net"]), "资金净流出", "fact", "B"))
                break
        if not matched and prof:
            cnt.append(_counter("公司概况", "主营未命中概念关键词", prof.get("source_url"),
                                "东方财富 F10", run_date, "company_profile[%s]" % code[:6],
                                (prof.get("main_business") or prof.get("business_scope") or "")[:200],
                                "概念关联可能不等于实际受益", "fact", "B"))

        item = {
            "kind": "stock", "ref_type": "stock", "ref_id": code, "name": cd["name"],
            "score_total": total, "coverage": coverage, "missing_dims": missing_dims,
            "score": dims, "evidence_support": sup, "evidence_counter": cnt,
            "constituents": None, "ret20": ps["ret20"], "pe_percentile": pe_pct,
            "negative_pe": bool(R.is_loss(q)),
            "rally_ended": bool(cid_concept and cid_concept["rally_active"] == 0
                                and cid_concept["rally_ended_days_ago"]
                                and int(cid_concept["rally_ended_days_ago"]) <= int(
                                    cfg["risk_rules"].get("rally_ended_recent_days", 20))),
            "is_st": _is_st(stk["name"] if stk else cd["name"]),
            "related": [{"ref_type": "concept", "ref_id": str(cd["cid"]), "name": cd["concept"]}],
            "_metrics": {"price": ps, "pe": pe, "pb": pb, "core_links": core_links,
                         "reports": rep_primary.get(code, 0), "matched": matched,
                         "match_kind": mkind, "industry": cd["industry"],
                         "profile_ok": bool(prof)},
        }
        item["thesis"] = ("%s（%s）：所属概念「%s」，核心关联 %d 条；%s。" % (
            cd["name"], code, cd["concept"], core_links,
            (("主营构成命中「%s」" if mkind == "revenue" else "经营范围命中「%s」")
             % "、".join(matched)) if matched else
            ("公司概况未命中概念词" if prof else "未取得公司概况")))
        item["catalyst"] = _stock_catalyst(hits.get(cd["cid"], {}), cd)
        item["linkage"] = ("实际业务关联：%s。库内核心概念关联 %d 条，关联依据：%s" % (
            ((("主营构成逐字命中「%s」" if mkind == "revenue" else "仅经营范围逐字命中「%s」，未进收入构成")
               % "、".join(matched)) if matched else "未取得直接证据"),
            core_links, (cd["basis"] or "无")[:120]))
        item["fundamentals"] = ("行情截至 %s：20 日 %+.2f%%、距 60 日高点 %.1f%%、波动率 %.2f%%；"
                               "当日收盘 %s、成交额 %s 亿、换手 %s%%；PE(TTM) %s、PB %s。" % (
                                   ps["as_of"], ps["ret20"] * 100, (ps["drawdown"] or 0) * 100,
                                   ps["vol20"] * 100, q.get("close"),
                                   round(float(q["amount"]) / 1e8, 2) if q.get("amount") else "—",
                                   q.get("turnover"),
                                   ("%.1f" % float(pe)) if pe is not None else "—",
                                   ("%.2f" % float(pb)) if pb else "—"))
        item["risks"] = _stock_risks(item, ps, pe, pe_pct)
        item["invalidation"] = ("若主营构成中相关业务收入占比下降、或概念政策/研报命中连续两周归零、"
                               "或股价跌破 60 日均线且成交额萎缩，则本条逻辑失效。")
        item["watch_indicators"] = ("主营相关业务收入占比与订单公告、概念政策与研报命中数、"
                                    "PE 分位与成交额变化、后续业绩预告。")
        items.append(item)
    items.sort(key=lambda x: -(x["score_total"] or 0))
    return items


def _days_ago(run_date, days):
    import datetime as dt
    return (dt.date.fromisoformat(run_date) - dt.timedelta(days=days)).isoformat()


def _stock_catalyst(bucket, cd):
    out = []
    if bucket.get("policy"):
        out.append("所属概念政策：%s" % bucket["policy"][0]["title"])
    if bucket.get("ann"):
        mine = [x for x in bucket["ann"] if x.get("code") == cd["code"][:6]]
        if mine:
            out.append("公司公告：%s" % mine[0]["title"])
    if bucket.get("reports"):
        out.append("研报：%s" % bucket["reports"][0]["title"])
    return "；".join(out) if out else "暂无明确催化"


def _stock_risks(item, ps, pe, pe_pct):
    r = []
    if pe is not None and float(pe) <= 0:
        r.append("公司当前亏损（PE 为负）")
    elif pe_pct is not None and pe_pct >= 0.85:
        r.append("估值处于库内高分位（%.0f%%）" % (pe_pct * 100))
    if ps["ret20"] > 0.25:
        r.append("近 20 日已上涨 %+.1f%%，追高风险" % (ps["ret20"] * 100))
    if not item["_metrics"]["matched"]:
        r.append("主营未逐字命中概念关键词，概念关联≠实际受益")
    r.append("研报观点为单一机构意见，不等于市场共识")
    return "；".join(r)
