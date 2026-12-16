#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 研究层（步骤 1~5）。

只做「读库 + 读已采集的公开源 → 产出可评分的事实与证据」，不写库、不打分。
铁律：
  - 词表只用库内 concepts.name / alias / keywords（用户已决策：不扩词表）。
  - 命中必须能在原文里定位（记录 title[s:e] 或条目序号），不做语义猜测。
  - 任何取不到的数据返回 None，由评分层记为「缺失」，绝不补齐。
"""
import json
import math
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent

# ---------------------------------------------------------------- 通用小工具

def d2s(yyyymmdd):
    s = str(yyyymmdd)
    return "%s-%s-%s" % (s[:4], s[4:6], s[6:8]) if len(s) == 8 else s


def within(date_str, run_date, days):
    """date_str 在 [run_date - days, run_date] 内返回 True。"""
    if not date_str:
        return False
    d = str(date_str)[:10]
    if d > run_date:
        return False
    import datetime as dt
    try:
        return (dt.date.fromisoformat(run_date) - dt.date.fromisoformat(d)).days <= days
    except Exception:
        return False


def pct_rank(value, sorted_vals):
    """value 在升序数组里的分位（0~1）。空数组返回 None。"""
    if value is None or not sorted_vals:
        return None
    import bisect
    i = bisect.bisect_left(sorted_vals, value)
    return round(i / len(sorted_vals), 4)


# ---------------------------------------------------------------- 词表（不扩充）

GENERIC = {"概念", "题材", "行业", "指数", "板块", "股票", "公司", "中国", "国内", "全球",
           "市场", "产业", "技术", "产品", "服务", "系统", "方案", "应用", "发展", "投资"}
NUM_RE = re.compile(r"^[0-9\.]+$")


def term_index(con):
    """[(cid, term, kind)]；kind ∈ name/alias/keyword。≥3 字，2 字只允许概念名本身。"""
    out = []
    for c in con.execute("SELECT id,name,alias,keywords FROM concepts"):
        cid = c["id"]
        name = (c["name"] or "").strip()
        if name and len(name) >= 2 and not NUM_RE.match(name):
            out.append((cid, name, "name"))
        for raw, kind in ((c["alias"] or "", "alias"), (c["keywords"] or "", "keyword")):
            for t in re.split(r"[,，;；、\s]+", raw):
                t = t.strip()
                if not t or t in GENERIC or NUM_RE.match(t):
                    continue
                if len(t) < 3:
                    continue
                out.append((cid, t, kind))
    # 长词优先，避免「无人驾驶航空器」里的「无人驾驶」抢命中
    out.sort(key=lambda x: -len(x[1]))
    return out


# 通用实体词：国家/地区、政策期别之类，出现在任何标题里都不构成「这条讲的是该概念」。
# 审计 D6：cid44「生物制造」用关键词「十五五」命中《文化遗产保护传承"十五五"规划》这类无关政策。
GENERIC_TERMS = frozenset((
    "中国", "我国", "全国", "美国", "日本", "韩国", "印度", "越南", "俄罗斯", "欧洲", "欧盟",
    "新加坡", "东南亚", "中东", "非洲", "拉美", "全球", "海外",
    "十五五", "十四五", "十三五", "两会", "国务院常务会议",
))


def match_terms(text, terms, max_hits=6):
    """在 text 里找词表命中。返回 [{cid,term,kind,start,end}]，同一 cid 只留最长的一条。"""
    if not text:
        return []
    hits, seen = [], set()
    for cid, term, kind in terms:
        if term in GENERIC_TERMS:
            continue
        i = text.find(term)
        if i < 0:
            continue
        if cid in seen:
            continue
        seen.add(cid)
        hits.append({"cid": cid, "term": term, "kind": kind, "start": i, "end": i + len(term)})
        if len(hits) >= max_hits:
            break
    return hits


# ---------------------------------------------------------------- 采集结果读取

def load_collected(outdir):
    """读 collect.py 落盘的 JSON；缺文件返回空结构并记 missing。"""
    d = pathlib.Path(outdir)
    data, missing = {}, []
    for key, fname in (("policy", "policy.json"), ("announcements", "announcements.json"),
                       ("news", "news.json"), ("reports", "reports.json"),
                       ("opensource", "opensource.json"), ("company_profile", "company_profile.json"),
                       ("index_history", "index_history.json")):
        p = d / fname
        if not p.exists():
            data[key] = [] if key != "company_profile" and key != "index_history" else {}
            missing.append(fname)
            continue
        try:
            data[key] = json.loads(p.read_text("utf-8"))
        except Exception:
            data[key] = [] if key not in ("company_profile", "index_history") else {}
            missing.append(fname + "(解析失败)")
    log = {}
    lp = d / "collect_log.json"
    if lp.exists():
        try:
            log = json.loads(lp.read_text("utf-8"))
        except Exception:
            log = {}
    probe = []
    pp = d / "probe.json"
    if pp.exists():
        try:
            probe = json.loads(pp.read_text("utf-8"))
        except Exception:
            probe = []
    data["_log"] = log
    data["_probe"] = probe
    data["_missing"] = missing
    return data


# ---------------------------------------------------------------- 步骤1 市场环境

def _limit_threshold(code, name=None):
    """按板块给涨跌停阈值（%）。ST / *ST 的限幅是 5%，必须优先判断。

    v9.7 修正：原实现不认 ST，导致 *ST八钢 +6.77%、*ST利源 +8.05% 这类 ST 涨停
    被漏算，同时 *ST瑞茂 -10.14%、ST中路 +10.06% 这种超出 ST 限幅的记录又被按
    主板 9.8% 算成涨跌停（审计复算：漏算 10 只、误算 8 只）。
    """
    n = (name or "").upper().replace(" ", "")
    if "ST" in n:
        return 5.0
    c = str(code)
    if c.startswith(("300", "301", "688", "689")):
        return 19.8
    if c.startswith(("8", "920", "43")):
        return 29.8
    return 9.8


def market_env(con, run_date, collected):
    # 带出股票名称：ST 的涨跌停是 5%，只按代码前缀判断会把 ST 的涨跌停算错
    rows = con.execute(
        "SELECT q.code,q.pct_chg,q.amount,q.turnover,q.close,s.name AS name "
        "FROM quotes_daily q LEFT JOIN stocks s ON s.code=q.code WHERE q.date=?",
        (run_date,)).fetchall()
    adv = dec = flat = lmt_up = lmt_dn = 0
    amount = 0.0
    turn = []
    for r in rows:
        p = r["pct_chg"]
        if p is None:
            continue
        if p > 0:
            adv += 1
        elif p < 0:
            dec += 1
        else:
            flat += 1
        th = _limit_threshold(r["code"], r["name"])
        if p >= th:
            lmt_up += 1
        if p <= -th:
            lmt_dn += 1
        if r["amount"]:
            amount += float(r["amount"])
        if r["turnover"] is not None:
            turn.append(float(r["turnover"]))
    total = adv + dec + flat
    breadth = round(adv / (adv + dec), 4) if (adv + dec) else None
    metrics = {
        "quotes": len(rows), "advancers": adv, "decliners": dec, "flat": flat,
        "limit_up": lmt_up, "limit_down": lmt_dn,
        "amount_yi": round(amount / 1e8, 1) if amount else None,
        "breadth": breadth,
        "avg_turnover": round(sum(turn) / len(turn), 2) if turn else None,
    }

    idx = {r["code"]: dict(r) for r in con.execute(
        "SELECT code,name,close,pct_chg,amount FROM index_daily WHERE date=?", (run_date,))}
    hist = (collected or {}).get("index_history") or {}
    basis, trend = [], {}
    for code, r in idx.items():
        # 采集端的指数键是 sh000001 / sz399001 / bj899050 形式，库内是 000001.SH
        alt = None
        if "." in code:
            num, mk = code.split(".")
            alt = "%s%s" % (mk.lower(), num)
        bars = hist.get(code) or (hist.get(alt) if alt else None) or []
        ret20 = ret5 = None
        if len(bars) >= 21:
            try:
                ret20 = round(bars[-1]["close"] / bars[-21]["close"] - 1, 4)
                ret5 = round(bars[-1]["close"] / bars[-6]["close"] - 1, 4)
            except Exception:
                pass
        trend[code] = {"ret20": ret20, "ret5": ret5, "bars": len(bars)}
        basis.append({
            "label": r["name"] or code,
            "value": "%s（%s%s）" % (r["close"], "+" if (r["pct_chg"] or 0) >= 0 else "",
                                     "%.2f%%" % r["pct_chg"] if r["pct_chg"] is not None else "—"),
            "note": "20日 %s / 5日 %s · 成交额 %s 亿 · 数据源：%s" % (
                ("%+.2f%%" % (ret20 * 100)) if ret20 is not None else "—",
                ("%+.2f%%" % (ret5 * 100)) if ret5 is not None else "—",
                round(r["amount"] / 1e8, 1) if r["amount"] else "—",
                "腾讯行情快照 + 新浪日线历史" if bars else "腾讯行情快照"),
        })
    if metrics["amount_yi"] is not None:
        basis.append({"label": "两市成交额", "value": "%.1f 亿" % metrics["amount_yi"],
                      "note": "quotes_daily 当日全市场合计"})
    if breadth is not None:
        basis.append({"label": "市场广度", "value": "涨 %d / 跌 %d / 平 %d（广度 %.2f）" % (
            adv, dec, flat, breadth), "note": "全市场个股涨跌家数"})
    basis.append({"label": "涨跌停", "value": "涨停 %d / 跌停 %d" % (lmt_up, lmt_dn),
                  "note": "按板块涨跌停阈值统计（ST 5% / 主板 9.8% / 创业科创 19.8% / 北交 29.8%）"})

    hs300 = trend.get("000300.SH") or {}
    r20 = hs300.get("ret20")
    if r20 is None:
        state = "数据不足"
        state_note = "缺少沪深300 近 20 日数据，无法判定"
    elif r20 >= 0.05 and (breadth or 0) >= 0.55:
        state = "强势"
        state_note = "沪深300 近 20 日 %+.2f%%，广度 %.2f ≥ 0.55" % (r20 * 100, breadth or 0)
    elif r20 >= 0.01:
        state = "震荡偏强"
        state_note = "沪深300 近 20 日 %+.2f%%（≥ +1%%）" % (r20 * 100)
    elif r20 > -0.02:
        state = "震荡"
        state_note = "沪深300 近 20 日 %+.2f%%（-2%% ~ +1%% 之间）" % (r20 * 100)
    elif r20 > -0.05:
        state = "震荡偏弱"
        state_note = "沪深300 近 20 日 %+.2f%%（-5%% ~ -2%% 之间）" % (r20 * 100)
    else:
        state = "弱势"
        state_note = "沪深300 近 20 日 %+.2f%%（≤ -5%%）" % (r20 * 100)
    # 当日盘面另外说清：只看沪深300 的 20 日趋势会漏掉「指数今天一起跌」这种事实
    dn_idx = len([r for r in idx.values() if (r.get("pct_chg") or 0) < 0])
    up_idx = len([r for r in idx.values() if (r.get("pct_chg") or 0) > 0])
    if idx:
        state_note += "；当日 %d 个指数 %d 跌 %d 涨" % (len(idx), dn_idx, up_idx)

    risk = "中等"
    risk_note = "跌停 %d 家、广度 %s，未触及风险阈值" % (lmt_dn, "%.2f" % breadth if breadth is not None else "—")
    if breadth is not None and breadth < 0.35:
        risk = "偏高"
        risk_note = "上涨家数占比 %.2f < 0.35（跌多涨少）" % breadth
    if lmt_dn >= 10 or (breadth is not None and breadth < 0.25):
        risk = "高"
        risk_note = ("跌停 %d 家 ≥ 10" % lmt_dn) if lmt_dn >= 10 else ("广度 %.2f < 0.25" % breadth)
    if state in ("强势",) and (breadth or 0) > 0.6 and lmt_dn <= 3:
        risk = "偏低"
        risk_note = "强势市场、广度 %.2f > 0.6、跌停 %d 家 ≤ 3" % (breadth or 0, lmt_dn)
    return {"state": state, "risk_level": risk, "basis": basis, "metrics": metrics,
            "index_trend": trend, "data_cutoff": "%s 收盘" % run_date,
            "state_note": state_note, "risk_note": risk_note}


# ---------------------------------------------------------------- 步骤2 扫描

def scan(con, run_date, collected, cfg):
    """按概念统计各类来源命中，产出可挂证据的命中记录。"""
    win = cfg["data_windows"]
    terms = term_index(con)
    hits = {}

    def bucket(cid):
        return hits.setdefault(cid, {"policy": [], "news": [], "reports": [], "ann": [],
                                     "events": [], "oss": []})

    # 政策
    for i, p in enumerate(collected.get("policy") or []):
        if not within(p.get("publish_date"), run_date, win["policy_days"]):
            continue
        for m in match_terms(p.get("title", ""), terms):
            bucket(m["cid"])["policy"].append({
                "title": p.get("title"), "url": p.get("url"),
                "publisher": p.get("publisher") or "中国政府网",
                "publish_date": p.get("publish_date"),
                "locator": "政策列表第 %d 条 · title[%d:%d]" % (i + 1, m["start"], m["end"]),
                "excerpt": p.get("title"), "term": m["term"], "kind": m["kind"],
                "evidence_level": "fact", "credibility": "A", "src_kind": "政策"})

    # 产业快讯
    for i, n in enumerate(collected.get("news") or []):
        if not within(n.get("publish_date"), run_date, win["news_days"]):
            continue
        text = n.get("title") or ""
        for m in match_terms(text, terms):
            bucket(m["cid"])["news"].append({
                "title": text, "url": n.get("url"), "publisher": n.get("publisher") or "快讯",
                "publish_date": (n.get("publish_date") or "")[:16],
                "locator": "快讯第 %d 条 · title[%d:%d]" % (i + 1, m["start"], m["end"]),
                "excerpt": (n.get("excerpt") or text)[:120], "term": m["term"], "kind": m["kind"],
                "evidence_level": "fact", "credibility": "B", "src_kind": "新闻"})

    # 公告（只保留 A 股：6 位数字代码，排除港股与债券等）
    import re as _re
    for i, a in enumerate(collected.get("announcements") or []):
        code = str(a.get("code") or "")
        if not _re.match(r"^(0|3|6|8|92)\d{5}$", code):
            continue
        if not within(a.get("publish_date"), run_date, win["announcement_days"]):
            continue
        for m in match_terms(a.get("title", ""), terms):
            bucket(m["cid"])["ann"].append({
                "title": a.get("title"), "url": a.get("url"),
                "publisher": "巨潮资讯（%s %s）" % (a.get("name") or "", a.get("code") or ""),
                "publish_date": a.get("publish_date"),
                "locator": "公告列表第 %d 条 · title[%d:%d]" % (i + 1, m["start"], m["end"]),
                "excerpt": a.get("title"), "term": m["term"], "kind": m["kind"],
                "evidence_level": "fact", "credibility": "A", "src_kind": "公告",
                "code": a.get("code")})

    # 库内研报（标题级关联，v9.5 已建）
    q = ("SELECT rc.cid, rc.evidence, rc.locator, rc.matched_term, rc.confidence, "
         "r.id rid, r.title, r.org, r.date, r.url, r.rating "
         "FROM report_concepts rc JOIN reports r ON r.id=rc.rid "
         "WHERE r.date IS NOT NULL")
    for r in con.execute(q):
        if not within(r["date"], run_date, win["report_days"]):
            continue
        bucket(r["cid"])["reports"].append({
            "title": r["title"], "url": r["url"], "publisher": r["org"] or "券商",
            "publish_date": r["date"], "locator": r["locator"] or "标题命中",
            "excerpt": r["evidence"] or r["title"], "term": r["matched_term"],
            "confidence": r["confidence"], "rid": r["rid"],
            "evidence_level": "fact", "credibility": "B", "src_kind": "研报",
            "rating": r["rating"]})

    # 当日新抓的研报列表（东财）
    for i, rp in enumerate(collected.get("reports") or []):
        if not within(rp.get("publish_date"), run_date, win["report_days"]):
            continue
        for m in match_terms(rp.get("title", ""), terms):
            bucket(m["cid"])["reports"].append({
                "title": rp.get("title"), "url": rp.get("url"),
                "publisher": rp.get("org") or "券商", "publish_date": rp.get("publish_date"),
                "locator": "研报列表第 %d 条 · title[%d:%d]" % (i + 1, m["start"], m["end"]),
                "excerpt": rp.get("title"), "term": m["term"],
                "evidence_level": "fact", "credibility": "B", "src_kind": "研报",
                "rating": rp.get("rating")})

    # 库内事件
    for e in con.execute("SELECT id,date,title,kind,impact,url,source_id FROM events"):
        if not within(e["date"], run_date, win["event_days"]):
            continue
        for m in match_terms(e["title"], terms):
            bucket(m["cid"])["events"].append({
                "title": e["title"], "url": e["url"], "publisher": "库内事件",
                "publish_date": e["date"],
                "locator": "events.id=%s · title[%d:%d]" % (e["id"], m["start"], m["end"]),
                "excerpt": e["title"], "term": m["term"], "impact": e["impact"],
                "evidence_level": "fact", "credibility": "B", "src_kind": "事件"})

    # 开源项目（只作技术进展证据，不作盈利依据）
    for i, o in enumerate(collected.get("opensource") or []):
        text = "%s %s" % (o.get("repo") or "", o.get("description") or "")
        for m in match_terms(text, terms):
            bucket(m["cid"])["oss"].append({
                "title": o.get("repo"), "url": o.get("url"), "publisher": "GitHub",
                "publish_date": (o.get("pushed_at") or "")[:10],
                "locator": "GitHub 搜索结果第 %d 条（query=%s）" % (i + 1, o.get("query")),
                "excerpt": (o.get("description") or "")[:120], "term": m["term"],
                "evidence_level": "inference", "credibility": "C", "src_kind": "开源",
                "stars": o.get("stars")})
    return hits, terms


# 行业命中用的公告实质性过滤。
# 行业没有概念词表，公告只能按「成分股代码」归属，结果是任何一家成分股的例行公告
# （变更会计师、董事会决议、担保进展、股东大会资料）都会被算成行业的支持证据——
# 实测 8 个行业全靠这类例行公告凑够 min_support_evidence=2 门槛，等于没有门槛。
# 所以这里只认「对经营有实质影响」的公告，其余一律不作为行业证据。
MATERIAL_ANN = (
    "增持", "回购", "业绩预增", "业绩预盈", "扭亏", "中标", "中标候选", "签订", "重大合同",
    "重大订单", "订单", "收购", "并购", "重组", "资产注入", "获批", "取得", "获得",
    "专利", "投产", "扩产", "产能", "投产项目", "战略合作", "合作协议", "授权", "许可",
    "分红", "派息", "利润分配", "减持计划期限届满", "限售股上市流通", "发行", "定增",
    "要约", "重大事项", "停牌筹划",
)
ROUTINE_ANN = (
    "担保", "董事会决议", "监事会决议", "股东大会会议资料", "股东会会议资料", "职工代表董事",
    "签字注册会计师", "会计师事务所", "章程", "工作制度", "管理制度", "议事规则",
    "法律意见书", "核查意见", "保荐", "持续督导", "募集资金存放", "闲置募集资金",
    "现金管理", "衍生品交易", "风险处置预案", "异常波动", "股票交易异常波动",
    "简式权益变动", "股份冻结", "过户", "董事辞职", "高级管理人员", "补选", "聘任",
    "投资者关系", "业绩说明会", "回复", "问询函", "关注函", "监管工作函",
)


def ann_is_material(title):
    """公告标题是否对经营有实质影响。例行公告返回 False，不作为行业支持证据。"""
    t = str(title or "")
    if not t:
        return False
    if any(k in t for k in MATERIAL_ANN):
        # 实质性词命中，但若同时是例行事项（如「关于为子公司提供担保进展的公告」含「担保」）
        # 以例行为准
        if any(k in t for k in ROUTINE_ANN):
            return False
        return True
    return False


def scan_industries(con, run_date, collected, cfg, ind_names, code2iids, name2iids):
    """按行业统计各类来源命中（给「推荐行业板块」用）。

    行业没有概念词表（concepts.keywords），所以命中判定换两条路径：
      1) 公告 / 研报：按**成分股代码**归属——最可靠，不会因为标题没出现行业名而漏；
      2) 政策 / 快讯 / 事件：按**成分股简称**或**行业名**出现在标题里归属，标 inference，
         因为「标题点名某只成分股」不等于「这条讲的是这个行业」。
    返回结构与 scan() 的 hits 同构：{iid: {policy, news, reports, ann, events, oss}}。
    """
    win = cfg["data_windows"]
    hits = {}

    def bucket(iid):
        return hits.setdefault(iid, {"policy": [], "news": [], "reports": [], "ann": [],
                                     "events": [], "oss": []})

    def by_name_scoped(text):
        """标题命中的行业 id → 'industry'（按行业名命中）/ 'stock'（按成分股简称命中）。

        v3：多源门槛要求板块必须有「行业层面直接证据」，必须能区分
        「这条讲的是这个行业」与「这条只点名了行业里某只股票」。
        """
        out = {}
        if not text:
            return out
        for nm, iids in name2iids.items():
            if nm == "__stocks__":
                continue
            if nm and len(nm) >= 2 and nm in text:
                for iid in (iids if isinstance(iids, (set, list, tuple)) else {iids}):
                    out.setdefault(iid, "industry")
        for nm, iids in (name2iids.get("__stocks__") or {}).items():
            if nm and nm in text:
                for iid in (iids if isinstance(iids, (set, list, tuple)) else {iids}):
                    out.setdefault(iid, "stock")
        return out

    def by_name(text):
        return set(by_name_scoped(text))

    # 公告：按成分股代码归属（事实级）
    import re as _re2
    for i, a in enumerate(collected.get("announcements") or []):
        code = str(a.get("code") or "")
        if not _re2.match(r"^(0|3|6|8|92)\d{5}$", code):
            continue
        if not within(a.get("publish_date"), run_date, win["announcement_days"]):
            continue
        if not ann_is_material(a.get("title")):
            continue
        for iid in code2iids.get(code, ()):
            bucket(iid)["ann"].append({
                "title": a.get("title"), "url": a.get("url"),
                "publisher": "巨潮资讯（%s %s）" % (a.get("name") or "", code),
                "publish_date": a.get("publish_date"),
                "locator": "公告列表第 %d 条 · 成分股 %s（实质性事项）" % (i + 1, code),
                "excerpt": a.get("title"), "code": code,
                "evidence_level": "fact", "credibility": "A", "src_kind": "公告"})

    # 库内研报：按 report_stocks 的成分股代码归属（事实级，券商覆盖）
    q = ("SELECT rs.code, r.title, r.org, r.date, r.url, r.rating "
         "FROM report_stocks rs JOIN reports r ON r.id=rs.rid WHERE r.date IS NOT NULL")
    for r in con.execute(q):
        if not within(r["date"], run_date, win["report_days"]):
            continue
        code = str(r["code"])[:6]
        for iid in code2iids.get(code, ()):
            bucket(iid)["reports"].append({
                "title": r["title"], "url": r["url"], "publisher": r["org"] or "券商",
                "publish_date": r["date"],
                "locator": "report_stocks 命中成分股 %s" % code,
                "excerpt": r["title"], "code": code, "rating": r["rating"],
                "evidence_level": "fact", "credibility": "B", "src_kind": "研报"})

    # 快讯 / 政策 / 事件：按成分股简称或行业名（推断级）
    for i, n in enumerate(collected.get("news") or []):
        if not within(n.get("publish_date"), run_date, win["news_days"]):
            continue
        text = n.get("title") or ""
        for iid, _scope in by_name_scoped(text).items():
            bucket(iid)["news"].append({
                "match_scope": _scope,
                "title": text, "url": n.get("url"), "publisher": n.get("publisher") or "快讯",
                "publish_date": (n.get("publish_date") or "")[:16],
                "locator": "快讯第 %d 条 · 标题点名成分股/行业" % (i + 1),
                "excerpt": (n.get("excerpt") or text)[:120],
                "evidence_level": "inference", "credibility": "B", "src_kind": "新闻"})
    for i, pl in enumerate(collected.get("policy") or []):
        if not within(pl.get("publish_date"), run_date, win["policy_days"]):
            continue
        text = pl.get("title") or ""
        for iid, _scope in by_name_scoped(text).items():
            bucket(iid)["policy"].append({
                "match_scope": _scope,
                "title": text, "url": pl.get("url"),
                "publisher": pl.get("publisher") or "中国政府网",
                "publish_date": pl.get("publish_date"),
                "locator": "政策列表第 %d 条 · 标题点名成分股/行业" % (i + 1),
                "excerpt": text,
                "evidence_level": "inference", "credibility": "A", "src_kind": "政策"})
    for e in con.execute("SELECT id,date,title,kind,impact,url FROM events"):
        if not within(e["date"], run_date, win["event_days"]):
            continue
        for iid, _scope in by_name_scoped(e["title"]).items():
            bucket(iid)["events"].append({
                "match_scope": _scope,
                "title": e["title"], "url": e["url"], "publisher": "库内事件",
                "publish_date": e["date"],
                "locator": "events.id=%s · 标题点名成分股/行业" % e["id"],
                "excerpt": e["title"], "impact": e["impact"],
                "evidence_level": "inference", "credibility": "B", "src_kind": "事件"})
    return hits


# ---------------------------------------------------------------- 步骤3 产业趋势

def trends(con, hits, run_date, limit=6):
    """把命中聚成「今日重点产业趋势」，并判断持续性 vs 短期事件。"""
    names = {c["id"]: c["name"] for c in con.execute("SELECT id,name FROM concepts")}
    out = []
    for cid, b in hits.items():
        kinds = [k for k in ("policy", "reports", "news", "ann", "events", "oss") if b[k]]
        if not kinds:
            continue
        n = sum(len(b[k]) for k in kinds)
        if n < 3:
            continue
        dates = sorted({(x.get("publish_date") or "")[:10] for k in kinds for x in b[k] if x.get("publish_date")})
        span = 0
        if len(dates) >= 2:
            import datetime as dt
            try:
                span = (dt.date.fromisoformat(dates[-1]) - dt.date.fromisoformat(dates[0])).days
            except Exception:
                span = 0
        # 持续性判据：多类来源同时命中且时间跨度 > 7 天；否则视为短期事件
        sustained = len(kinds) >= 3 and span > 7
        srcs = []
        if b["policy"]:
            srcs.append("国务院政策 %d 条" % len(b["policy"]))
        if b["reports"]:
            srcs.append("券商研报 %d 篇" % len(b["reports"]))
        if b["news"]:
            srcs.append("产业快讯 %d 条" % len(b["news"]))
        if b["ann"]:
            srcs.append("上市公司公告 %d 条" % len(b["ann"]))
        if b["events"]:
            srcs.append("库内事件 %d 条" % len(b["events"]))
        if b["oss"]:
            srcs.append("开源项目 %d 个" % len(b["oss"]))
        impact = "政策/研报/快讯多源共振" if len(kinds) >= 3 else "单一来源驱动"
        out.append({
            "cid": cid, "name": names.get(cid, str(cid)), "hits": n, "kinds": kinds,
            "span_days": span, "sustainability": "持续性产业变化" if sustained else "短期事件",
            "source": " + ".join(srcs), "impact_path": impact,
            "evidence_refs": b, "score_hint": n + 3 * len(kinds) + (5 if sustained else 0),
        })
    out.sort(key=lambda x: -x["score_hint"])
    return out[:limit]


# ---------------------------------------------------------------- 步骤4/5 标的与业务关联

def board_bars(con, cid):
    """概念板块指数日线（bar_cache 里 '#clid'）。"""
    row = con.execute("SELECT ext FROM concepts WHERE id=?", (cid,)).fetchone()
    if not row or not row["ext"]:
        return None
    try:
        ext = json.loads(row["ext"])
    except Exception:
        return None
    clid = ext.get("clid")
    if not clid:
        return None
    b = con.execute("SELECT bars,src FROM bar_cache WHERE code=?", ("#%s" % clid,)).fetchone()
    if not b:
        return None
    try:
        bars = json.loads(b["bars"])
    except Exception:
        return None
    return [{"date": d2s(x[0]), "open": x[1], "high": x[2], "low": x[3], "close": x[4]}
            for x in bars if len(x) >= 5]


def stock_bars(con, code):
    b = con.execute("SELECT bars FROM bar_cache WHERE code=?", (str(code)[:6],)).fetchone()
    if not b:
        return None
    try:
        bars = json.loads(b["bars"])
    except Exception:
        return None
    return [{"date": d2s(x[0]), "open": x[1], "high": x[2], "low": x[3], "close": x[4]}
            for x in bars if len(x) >= 5]


def sector_price_stats(con, codes, run_date, min_n=5):
    """【已退役 · 禁止调用】成分股等权合成板块指数。

    用户已明确否决合成口径：「推荐行业板块」必须使用真实行业指数
    （申万/同花顺/交易所发布），取不到真实指数的行业直接留空，不得用合成指数凑数。
    本函数保留签名仅为让误用立刻暴露，任何调用都会抛错。
    真实指数请用 industry_index_stats()。
    """
    raise RuntimeError(
        "sector_price_stats 已退役：行业板块不得使用成分股等权合成指数。"
        "请改用 industry_index_stats(con, index_code, run_date) 读取 index_daily 里的真实行业指数。")


def industry_index_stats(con, index_code, run_date):
    """真实行业指数的价格统计（给 industries 用）。

    数据来自 index_daily 中申万（801xxx.SI）或同花顺（881xxx.THS）官方发布的日线，
    口径与个股 price_stats 同构：ret20 / 60 日回撤 / 20 日波动率。
    取不到足够日线时返回 None，调用方必须跳过该行业（留空），不得回退合成。
    """
    if not index_code:
        return None
    rows = con.execute(
        "SELECT date, close, name FROM index_daily WHERE code=? AND date<=? "
        "AND close IS NOT NULL ORDER BY date", (index_code, run_date)).fetchall()
    if len(rows) < 21:
        return None
    closes = [float(r[1]) for r in rows]
    dates = [str(r[0]) for r in rows]
    last = closes[-1]
    ret20 = last / closes[-21] - 1
    win60 = closes[-60:] if len(closes) >= 60 else closes
    hi = max(win60)
    dd = last / hi - 1 if hi else None
    r = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 20, len(closes))]
    mean = sum(r) / len(r)
    vol = math.sqrt(sum((x - mean) ** 2 for x in r) / max(1, len(r) - 1))
    return {"as_of": dates[-1], "last": round(last, 4), "ret20": round(ret20, 4),
            "drawdown": round(dd, 4) if dd is not None else None,
            "vol20": round(vol, 4), "bars": len(closes),
            "synthetic": False, "index_code": index_code,
            "index_name": rows[-1][2]}


def price_stats(bars, run_date):
    """从日线算 20 日涨幅、距 60 日高点回撤、20 日波动率。数据不足返回 None。"""
    if not bars:
        return None
    usable = [b for b in bars if b["date"] <= run_date]
    if len(usable) < 21:
        return None
    closes = [b["close"] for b in usable]
    last = closes[-1]
    ret20 = last / closes[-21] - 1
    win60 = closes[-60:] if len(closes) >= 60 else closes
    hi = max(win60)
    dd = last / hi - 1 if hi else None
    rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 20, len(closes))]
    mean = sum(rets) / len(rets)
    vol = math.sqrt(sum((x - mean) ** 2 for x in rets) / max(1, len(rets) - 1))
    return {"as_of": usable[-1]["date"], "last": last, "ret20": round(ret20, 4),
            "drawdown": round(dd, 4) if dd is not None else None,
            "vol20": round(vol, 4), "bars": len(usable)}


def concept_constituents(con, cid, limit=None):
    q = ("SELECT sc.code, sc.strength, sc.confidence, sc.basis, s.name, s.market, s.industry "
         "FROM stock_concepts sc JOIN stocks s ON s.code=sc.code "
         "WHERE sc.cid=? AND sc.is_active=1 ORDER BY sc.strength, sc.code")
    rows = [dict(r) for r in con.execute(q, (cid,))]
    return rows[:limit] if limit else rows


FIN_ITEMS = ("营业收入", "归母净利润", "ROE", "销售毛利率",
             "经营活动现金流净额", "资产负债率")


def fin_latest(con, run_date, codes=None):
    """每只股票「公告日 ≤ run_date」的最新一期财务指标（防未来函数）。

    返回 {code: {item: {"value","yoy","period","period_end","disclose_date"}}}。
    - 只看 disclose_date 非空且 ≤ run_date 的记录；公告日缺失的一律不取（宁缺勿滥）；
    - 同一指标多期时取 period_end 最大的一期；period_end 相同取 disclose_date 最新的；
    - codes 为 None 时取全库。
    """
    try:
        n = con.execute("SELECT COUNT(*) FROM financials").fetchone()[0]
    except Exception:
        return {}
    if not n:
        return {}
    sql = ("SELECT code,item,value,yoy,period,period_end,disclose_date FROM financials "
           "WHERE disclose_date IS NOT NULL AND disclose_date<=?")
    args = [run_date]
    if codes:
        ph = ",".join("?" * len(codes))
        sql += " AND code IN (%s)" % ph
        args += list(codes)
    out = {}
    for r in con.execute(sql, args):
        code = r["code"]
        item = r["item"]
        if item not in FIN_ITEMS:
            continue
        cur = out.setdefault(code, {}).get(item)
        key = (r["period_end"] or "", r["disclose_date"] or "")
        if cur is None or key > (cur["period_end"] or "", cur["disclose_date"] or ""):
            out[code][item] = {"value": r["value"], "yoy": r["yoy"],
                               "period": r["period"], "period_end": r["period_end"],
                               "disclose_date": r["disclose_date"]}
    return out


def _quotes_cols(con):
    """quotes_daily 现有列名。v9.7 的 P0 清洗会加 pe_ttm_raw / pe_flag，
    库还没清洗时退回旧列，保证老库也能跑。"""
    try:
        return {r[1] for r in con.execute("PRAGMA table_info(quotes_daily)")}
    except Exception:
        return set()


def quote_map(con, run_date):
    cols = _quotes_cols(con)
    want = ["code", "close", "pct_chg", "amount", "turnover", "pe_ttm", "total_mv", "float_mv"]
    for extra in ("pe_flag", "pe_ttm_raw", "dividend_yield"):
        if extra in cols:
            want.append(extra)
    return {r["code"]: dict(r) for r in con.execute(
        "SELECT %s FROM quotes_daily WHERE date=?" % ",".join(want), (run_date,))}


def is_loss(q):
    """亏损判定。P0 清洗后 pe_ttm 已置 NULL，靠 pe_flag='loss' 保留信号；
    清洗前退回 pe_ttm<=0 的老口径。"""
    f = q.get("pe_flag")
    if f is not None:
        return f == "loss"
    return q.get("pe_ttm") is not None and float(q["pe_ttm"]) <= 0


def is_outlier(q):
    """PE>300 的离群值：保留展示但不参与维度打分的分位计算。"""
    return q.get("pe_flag") == "outlier"


def pe_sorted(quotes):
    """参与分位计算的 PE 样本：剔亏损、剔 PE>300 的离群值。"""
    vals = sorted(float(q["pe_ttm"]) for q in quotes.values()
                  if q.get("pe_ttm") is not None and float(q["pe_ttm"]) > 0
                  and not is_outlier(q))
    return vals


def lhb_recent(con, run_date, days):
    import datetime as dt
    try:
        start = (dt.date.fromisoformat(run_date) - dt.timedelta(days=days * 2)).isoformat()
    except Exception:
        start = run_date
    out = {}
    for r in con.execute("SELECT date,code,net_amt FROM lhb WHERE date>=? AND date<=?",
                         (start, run_date)):
        out.setdefault(r["code"], []).append({"date": r["date"], "net": r["net_amt"]})
    return out


def report_primary_counts(con, run_date, days):
    import datetime as dt
    try:
        start = (dt.date.fromisoformat(run_date) - dt.timedelta(days=days)).isoformat()
    except Exception:
        start = run_date
    out = {}
    for r in con.execute(
            "SELECT rs.code, COUNT(*) n FROM report_stocks rs JOIN reports r ON r.id=rs.rid "
            "WHERE r.date>=? AND r.date<=? AND rs.role='primary_coverage' GROUP BY rs.code",
            (start, run_date)):
        out[r["code"]] = r["n"]
    return out


def forecasts_for(con, code, run_date, days):
    import datetime as dt
    try:
        start = (dt.date.fromisoformat(run_date) - dt.timedelta(days=days)).isoformat()
    except Exception:
        start = run_date
    return [dict(r) for r in con.execute(
        "SELECT rf.fiscal_year, rf.eps, rf.pe, rf.revenue, rf.net_profit, rf.metric_status, r.date "
        "FROM report_forecasts rf JOIN reports r ON r.id=rf.rid "
        "WHERE rf.code=? AND r.date>=? AND r.date<=? ORDER BY r.date",
        (code, start, run_date))]


def profile_match(profile, terms_for_cid):
    """公司主营/经营范围是否逐字命中该概念的词。返回 (matched_terms, kind)。"""
    if not profile:
        return [], None
    text = " ".join(str(profile.get(k) or "") for k in
                    ("business_scope", "main_business", "products"))
    text += " " + " ".join(str(x.get("item") or "") for x in (profile.get("revenue_breakdown") or []))
    hit = []
    for term in terms_for_cid:
        # 去重：概念的 name 与 keywords 常常是同一个词，会拼出「人形机器人、人形机器人」（审计 D5）
        if term and term in text and term not in hit:
            hit.append(term)
    if not hit:
        return [], None
    rev = [str(x.get("item") or "") for x in (profile.get("revenue_breakdown") or [])]
    in_rev = any(any(t in r for t in hit) for r in rev)
    return hit, ("revenue" if in_rev else "scope")
