#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 评分层（步骤 6）。

铁律：
  - 权重只从 config 读（DIMS + sub/sub_concept），本模块不改权重、不做归一。
  - 子指标取不到数据 → 返回 None → 该维度记为「缺失」，不补齐、不估算。
  - 维度分 = Σ(子指标权重 × 子指标分)；总分 = Σ(维度权重 × 维度分) / Σ(可用维度权重)。
    注意：除以「可用维度权重」只是为了给出可比较的分数，coverage 会同时记录，
    coverage < gates.min_coverage 时不得成为 approved 推荐。
"""
from . import config as cfgmod

DIMS = cfgmod.DIMS


def _band(v, table):
    """table: [(上限, 分值)]，按上限升序；v 为 None 返回 None。"""
    if v is None:
        return None
    for upper, score in table:
        if v <= upper:
            return score
    return table[-1][1]


def score_report_coverage(n):
    """0 篇 = 窗口内没检索到覆盖证据 → 记缺失（不是 0 分，也不是补齐）。"""
    if not n:
        return None
    return _band(n, [(2, 40), (5, 70), (10 ** 9, 100)])


def score_news(n):
    if not n:
        return None
    return _band(n, [(2, 50), (5, 75), (10 ** 9, 100)])


def score_policy(n):
    if not n:
        return None
    return _band(n, [(2, 60), (10 ** 9, 100)])


def score_count(n, zero=0, one=60, many=100):
    if n is None:
        return None
    if n <= 0:
        return zero
    if n == 1:
        return one
    return many


def score_evidence_count(n, one=60, many=100):
    """证据型计数：0 记缺失（未检索到 ≠ 利空），1 起评分。"""
    if not n:
        return None
    return one if n == 1 else many


def score_band_count(n, table):
    """按家数/篇数分档（table: [(上限, 分值)] 升序）；0 记缺失。"""
    if not n:
        return None
    return _band(n, table)


def score_ret20(ret):
    """倒 U：温和上涨最优，过热与下跌都扣分。"""
    if ret is None:
        return None
    if ret > 0.35:
        return 25
    if ret > 0.15:
        return 60
    if ret >= 0:
        return 85
    if ret >= -0.10:
        return 55
    return 30


def score_drawdown(dd):
    if dd is None:
        return None
    return _band(-dd, [(0.05, 90), (0.15, 70), (0.30, 45), (10 ** 9, 25)])


def score_vol(vol):
    if vol is None:
        return None
    return _band(vol, [(0.02, 80), (0.035, 65), (0.05, 45), (10 ** 9, 25)])


def score_percentile_inverse(p):
    """分位越低越好（估值）。"""
    return None if p is None else round((1 - p) * 100, 1)


def score_percentile_direct(p):
    return None if p is None else round(p * 100, 1)


def score_turnover_stability(p):
    """换手分位居中最稳：|p-0.5| 越大扣分。"""
    if p is None:
        return None
    return round(max(0.0, min(100.0, 100 - abs(p - 0.5) * 120)), 1)


def score_event_mix(pos, neg):
    """事件命中：一条都没有 → 缺失；有利好/利空才评分。"""
    if (pos or 0) + (neg or 0) == 0:
        return None
    pos = pos or 0
    neg = neg or 0
    return float(max(0, min(100, 50 + 25 * (pos - neg))))


def score_overheat(ret20, rally_ended):
    if ret20 is None and rally_ended is None:
        return None
    if ret20 is not None and ret20 > 0.35:
        return 20.0
    if rally_ended:
        return 50.0
    return 85.0


# ---------------------------------------------------------------- 财务指标（v9.7 新增）
# 口径：只吃 financials 表里「公告日 ≤ 数据截止日」的最新一期，取不到一律 None（不估算）。
# 分档是相对 A 股整体的经验区间，不是行业中性化——页面必须写明「未做行业中性化」。

def score_roe(roe, net_profit=None):
    """ROE（%）。<0 记 0 分（亏损），不记缺失——亏损是事实，不是没数据。

    net_profit（同期归母净利润，元）用于识别**负净资产导致的符号假象**：
    净资产为负或接近 0 时，ROE = 净利/净资产 会算出一个很大的正数
    （实测日海智能 2025FY ROE 480%、兴源环境 1007%，同期归母净利润都是负的）。
    这类数字按面值打 100 分等于把资不抵债当成分红机器，所以只要同期归母净利润 ≤ 0，
    一律按亏损记 0 分。
    """
    if roe is None:
        return None
    if net_profit is not None and float(net_profit) <= 0:
        return 0
    return _band(float(roe), [(0, 0), (5, 30), (10, 55), (15, 80), (10 ** 9, 100)])


def score_gross_margin(gm):
    """销售毛利率（%）。"""
    if gm is None:
        return None
    return _band(float(gm), [(5, 20), (15, 45), (30, 70), (50, 90), (10 ** 9, 100)])


def score_growth(g):
    """营收/净利同比（%）。负增长给低分但不归零——负增长也是事实。"""
    if g is None:
        return None
    return _band(float(g), [(-20, 10), (-5, 30), (5, 50), (20, 75), (40, 90), (10 ** 9, 100)])


def score_cash_quality(ocf, netprofit):
    """经营现金流净额 / 归母净利润。≥1 说明利润有现金支撑；≤0 说明利润不落袋。
    分母为负或为 0 时不给分（比值无意义），返回 None 而不是硬算。"""
    if ocf is None or netprofit is None:
        return None
    try:
        np_ = float(netprofit)
        if np_ <= 0:
            return None
        r = float(ocf) / np_
    except (TypeError, ValueError, ZeroDivisionError):
        return None
    return _band(r, [(0, 15), (0.5, 45), (0.8, 70), (1.2, 90), (10 ** 9, 100)])


def score_debt_ratio(dr):
    """资产负债率（%）。越低越安全；>70% 明显偏紧。"""
    if dr is None:
        return None
    return _band(float(dr), [(30, 100), (50, 80), (65, 55), (75, 30), (10 ** 9, 10)])


def score_dividend_yield(dy):
    """股息率（%，TTM）。0 是「有分红但很低」还是「没分红」从数据本身分不出来，
    所以 0 按低分处理但不算缺失。"""
    if dy is None:
        return None
    return _band(float(dy), [(0, 30), (1, 50), (2.5, 75), (4, 90), (10 ** 9, 100)])


def score_revision(forecasts):
    """研报预测方向：**同一财年**的最近一版 EPS 与该财年最早一版比较。

    v9.7 修正：原实现直接取 rows[0] / rows[-1]。库内同一份研报常同时给出
    2026E/2027E/2028E 三个财年，EPS 天然逐年递增，跨年比较会把「正常增长」
    误判成「预测上调」（审计实例：冰轮环境 0.88→1.58 被判 80 分）。
    现在按 fiscal_year 分组，只在同一财年内比较版本先后；没有同财年的两版
    就记缺失（不猜）。
    """
    rows = [f for f in (forecasts or []) if f.get("eps") is not None]
    groups = {}
    for f in rows:
        fy = f.get("fiscal_year")
        if fy is None:
            continue
        groups.setdefault(str(fy), []).append(f)
    best = None
    for fy, arr in groups.items():
        if len(arr) < 2:
            continue
        # 同一财年内按发布日期排先后（research.forecasts_for 已按 r.date 升序，这里再稳一次）
        arr = sorted(arr, key=lambda x: str(x.get("date") or ""))
        first, last = arr[0], arr[-1]
        try:
            a, b = float(first["eps"]), float(last["eps"])
        except Exception:
            continue
        if a == 0:
            continue
        # 多财年都有两版时，取覆盖最全（比较次数多）的那个财年
        if best is None or len(arr) > best[0]:
            best = (len(arr), a, b, fy)
    if best is None:
        return None
    _, a, b, _fy = best
    if b > a * 1.02:
        return 80.0
    if b < a * 0.98:
        return 30.0
    return 60.0


# ---------------------------------------------------------------- 维度聚合

def aggregate(kind, cfg, sub_scores):
    """sub_scores: {dim: {sub_name: (score|None, basis)}} → {dim: {score, weight, basis, missing}}

    v9.7：额外给出 subs_have / subs_total —— 维度分只在「本维度里真拿到数据的那几个子指标」
    之间按权重归一，所以只剩 1 个子指标时它一个人就能撑满整个维度（审计实例：company_linkage
    只靠 core_concept_links 一项撑出 100 分、占 0.22 权重）。分数不动，但把「几项里验了几项」
    显式报出来，页面才不会被误读成「这个维度全面达标」。
    """
    out = {}
    for dim in DIMS:
        weights = cfgmod.sub_weights(cfg, dim, kind)
        got = sub_scores.get(dim) or {}
        num = den = 0.0
        parts, missing = [], []
        for name, w in weights.items():
            sc, basis = got.get(name, (None, None))
            if sc is None:
                missing.append(name)
                parts.append("%s 缺失（权重 %.2f）" % (name, w))
                continue
            num += w * float(sc)
            den += w
            parts.append("%s=%.0f（权重 %.2f，%s）" % (name, sc, w, basis or ""))
        subs_total = len(weights)
        subs_have = subs_total - len(missing)
        if den <= 0:
            out[dim] = {"score": None, "weight": cfg["_weights"][dim],
                        "basis": "全部子指标缺失", "missing": missing,
                        "subs_have": 0, "subs_total": subs_total}
        else:
            out[dim] = {"score": round(num / den, 1), "weight": cfg["_weights"][dim],
                        "basis": "；".join(parts), "missing": missing,
                        "subs_have": subs_have, "subs_total": subs_total}
    return out


def total(cfg, dim_scores):
    """总分与权重覆盖度。

    权重不做重归一：总分 = Σ(维度权重 × 维度分)，缺失维度按 0 计入分子（不参与分母换算），
    这样「证据缺失」会直接压低总分，而不是把权重偷偷挪给其他维度。
    coverage = 有分维度的权重之和，用于门槛与置信度。

    v9.7 修正：旧 docstring 写的是「除以可用维度权重」，与实现（返回 num，不除 den）
    和 config `_readme` 都对不上，容易让人以为缺失维度会被摊平。这里只改注释，行为不变。
    """
    num = 0.0
    den = 0.0
    missing_dims = []
    for dim in DIMS:
        node = dim_scores.get(dim) or {}
        w = cfg["_weights"][dim]
        if node.get("score") is None:
            missing_dims.append(dim)
            continue
        num += w * float(node["score"])
        den += w
    coverage = round(den, 4)
    return round(num, 1), coverage, missing_dims


def confidence(cfg, coverage, flags, extra_pen=0.0, floor=None):
    """置信度 = coverage − 罚分 − 额外罚分（反向证据），截断。

    v3：``extra_pen`` 承接避免重复计的「A/B 级反向证据」罚分（每条 0.04、封顶 0.16）；
    ``floor`` 默认取 confidence.min，v3 配置把最终下限抬到 0.20。
    """
    c = cfg["confidence"]
    pen = 0.0
    table = {
        "missing_dim": c["penalty_missing_dim"],
        "no_counter": c["penalty_no_counter"],
        "rumor_only": c["penalty_rumor_only"],
        "stale_data": c["penalty_stale_data"],
        "low_credibility": c["penalty_low_credibility"],
    }
    for f in flags:
        pen += float(table.get(f, 0.0))
    val = float(coverage) - pen - float(extra_pen or 0.0)
    lo = float(c["min"] if floor is None else floor)
    return round(max(lo, min(float(c["max"]), val)), 3)


# ---------------------------------------------------------------- v3 四项参数

def counter_penalty(cfg, counters):
    """A/B 级反向证据的扣分口径。返回 (score_delta, conf_delta, counted, ignored)。

    · 每条 −3.0 分，单条推荐封顶 −12.0（≥4 条不再多扣）
    · 置信度每条 −0.04，封顶 −0.16
    · 只认 A/B 级；C/D 级（传闻、无 url、仅标题）返回在 ignored 里，只记不计分
    同一 (title, locator) 只算一次，避免同一份材料多路命中被重复扣分。
    """
    p = cfg.get("counter_penalty") or {}
    if not p.get("enabled"):
        return 0.0, 0.0, [], []
    cred_ok = set(p.get("count_credibility") or ["A", "B"])
    counted, ignored, seen = [], [], set()
    for e in counters or []:
        key = (e.get("title"), e.get("locator"))
        if key in seen:
            continue
        seen.add(key)
        (counted if (e.get("credibility") or "B") in cred_ok else ignored).append(e)
    n = len(counted)
    s_delta = min(n * float(p.get("score_per_counter", 3.0)),
                  float(p.get("score_cap", 12.0)))
    c_delta = min(n * float(p.get("confidence_per_counter", 0.04)),
                  float(p.get("confidence_cap", 0.16)))
    return round(s_delta, 2), round(c_delta, 4), counted, ignored


def apply_counter_penalty(cfg, item):
    """把反向证据扣分写进 item（总分、置信度罚分、留痕）。返回 (s_delta, c_delta)。"""
    p = cfg.get("counter_penalty") or {}
    if not p.get("enabled") or item.get("kind") not in (p.get("apply_to_kinds") or
                                                       ["stock", "concept", "sector"]):
        return 0.0, 0.0
    s_delta, c_delta, counted, ignored = counter_penalty(cfg, item.get("evidence_counter"))
    if s_delta and item.get("score_total") is not None:
        item["score_total"] = round(max(0.0, float(item["score_total"]) - s_delta), 1)
    item["counter_penalty"] = {
        "score_delta": s_delta, "confidence_delta": c_delta,
        "counted": len(counted), "ignored_low_cred": len(ignored),
        "cap_hit": bool(s_delta >= float(p.get("score_cap", 12.0)) > 0),
        "note": "每条 A/B 级 counter −%.1f 分（封顶 −%.1f）、置信度 −%.2f（封顶 −%.2f）；"
                "C/D 级只记不计" % (float(p.get("score_per_counter", 3.0)),
                                float(p.get("score_cap", 12.0)),
                                float(p.get("confidence_per_counter", 0.04)),
                                float(p.get("confidence_cap", 0.16)))}
    item["_counter_conf_delta"] = c_delta
    return s_delta, c_delta


def stale_factor(cfg, as_of, run_date, window_days):
    """数据时效系数。返回 (factor, state, age_days)。

    state: fresh（未超窗口）/ decayed（超窗口 0–1 倍，线性衰减到 floor）/ missing（超 1 倍）
    窗口一律由调用方从 cfg["data_windows"] 取，不另设。
    """
    m = cfg.get("stale_decay") or {}
    if not m.get("enabled") or not as_of or not window_days:
        return 1.0, "fresh", None
    import datetime as _dt
    try:
        age = (_dt.date.fromisoformat(str(run_date)[:10])
               - _dt.date.fromisoformat(str(as_of)[:10])).days
    except Exception:
        return 1.0, "fresh", None
    if age <= 0:
        return 1.0, "fresh", 0
    win = float(window_days)
    if age <= win:
        return 1.0, "fresh", age
    over = age - win
    if over > win * float(m.get("missing_after_windows", 1.0)):
        return 0.0, "missing", age
    return round(max(float(m.get("floor", 0.5)), 1.0 - over / win), 3), "decayed", age


def stale_adjust(cfg, sub, asof, run_date):
    """按维度把过期衰减作用到子指标分上；返回 (新 sub, notes)。

    asof: {dim: (数据日期, 窗口天数)}，由 build 从 cfg["data_windows"] 取。
    衰减到 missing 时整维子分置 None，aggregate 会把该维记缺失并进 missing_dims。
    """
    notes = []
    for dim, (d, win) in (asof or {}).items():
        if dim not in sub or not d:
            continue
        f, state, age = stale_factor(cfg, d, run_date, win)
        if state == "fresh":
            continue
        if state == "missing":
            sub[dim] = {k: (None, "%s；数据 %s 超期 %s 天 > 窗口 %s 天的 2 倍，按缺失处理"
                            % (b or "", d, age, win))
                        for k, (sc, b) in sub[dim].items()}
            notes.append({"dim": dim, "state": "missing", "age": age, "window": win})
        else:
            sub[dim] = {k: (None if sc is None else round(float(sc) * f, 2),
                            "%s；过期衰减 ×%.2f（数据 %s，窗口 %s 天，超期 %s 天）"
                            % (b or "", f, d, win, age))
                        for k, (sc, b) in sub[dim].items()}
            notes.append({"dim": dim, "state": "decayed", "factor": f,
                          "age": age, "window": win})
    return sub, notes


def _source_key(e):
    """来源去重键：有 url 用 url，否则 publisher+日期+locator/标题（与写库 source_id 对应）。"""
    url = (e.get("url") or "").strip()
    if url:
        return "url:" + url
    return "meta:%s|%s|%s" % (e.get("publisher") or "",
                              (e.get("publish_date") or "")[:10],
                              e.get("locator") or e.get("title") or "")


def gate_multisource(cfg, item):
    """多源门槛：≥2 个不同来源 + 至少 1 条 A/B 级；板块另需行业层面直接证据。"""
    m = cfg.get("multi_source_gate") or {}
    if not m.get("enabled"):
        return []
    sup = item.get("evidence_support") or []
    fails = []
    keys = {_source_key(e) for e in sup}
    if len(keys) < int(m.get("min_sources", 2)):
        fails.append("来源仅 %d 个 < %d（需多源交叉）" % (len(keys), int(m.get("min_sources", 2))))
    cred_ok = set(m.get("require_credibility") or ["A", "B"])
    if sup and not any((e.get("credibility") or "C") in cred_ok for e in sup):
        fails.append("支持证据无 A/B 级来源（全部 C/D）")
    se = m.get("sector_direct_evidence") or {}
    if se.get("enabled") and item.get("kind") == "sector":
        n = len([e for e in sup if e.get("scope") == "industry"])
        if n < int(se.get("min", 1)):
            fails.append("板块缺行业层面直接证据（政策/行业研报/行业公告）%d 条 < %d"
                         % (n, int(se.get("min", 1))))
    return fails


def counter_missing(cfg, item):
    """是否「没找到反向证据」。这**不是**硬门槛，只决定推荐能不能自动 approved。

    v9.7 修正：原先 require_counter_evidence 被当成 gates() 里的硬性失败项，
    结果是「系统没自动找到反方材料」直接挡死推荐——本批 3 条 70 分以上
    （合百集团 83.2 / 云鼎科技 77.1 / 神州数码 71.9）其余门槛全过，唯一卡点就是它。
    契约（docs/v9.6_数据契约.md）写的处置是 review_status=pending（等人工补反方证据），
    所以这里改成软标记：仍然进推荐，但不自动 approved。
    """
    if not cfg["gates"].get("require_counter_evidence"):
        return False
    return not item.get("evidence_counter")


def gates(cfg, item):
    """逐条 gate 检查，返回未通过原因列表（只管能不能进推荐桶，不含反向证据）。"""
    g = cfg["gates"]
    fails = []
    if item["coverage"] < float(g["min_coverage"]):
        fails.append("权重覆盖 %.2f < %.2f（缺失维度：%s）" % (
            item["coverage"], float(g["min_coverage"]), "、".join(item["missing_dims"]) or "无"))
    sup = item["evidence_support"]
    fact = [e for e in sup if e.get("evidence_level") == "fact"]
    if len(sup) < int(g["min_support_evidence"]):
        fails.append("支持证据 %d 条 < %d" % (len(sup), int(g["min_support_evidence"])))
    if len(fact) < int(g["min_fact_evidence"]):
        fails.append("事实级支持证据 %d 条 < %d" % (len(fact), int(g["min_fact_evidence"])))
    if g.get("forbid_rumor_only") and sup and all(e.get("evidence_level") == "rumor" for e in sup):
        fails.append("支持证据全部为传闻")
    if g.get("exclude_st") and item.get("is_st"):
        fails.append("ST 标的排除")
    if item.get("constituents") is not None and item["constituents"] < int(g["min_constituents"]):
        fails.append("成分股 %d 只 < %d" % (item["constituents"], int(g["min_constituents"])))
    fails.extend(gate_multisource(cfg, item))
    r20 = item.get("ret20")
    if r20 is not None and r20 > float(g["max_ret_20d_for_recommend"]):
        fails.append("近 20 日涨幅 %.1f%% 超过推荐上限 %.0f%%（不追高）" % (
            r20 * 100, float(g["max_ret_20d_for_recommend"]) * 100))
    return fails


def classify(cfg, item, gate_fails, risk_flags):
    """返回 (status, review_status, reason)。"""
    b = cfg["bands"]
    score = item["score_total"]
    if risk_flags:
        return "risk", "pending", "；".join(risk_flags)
    if score is None:
        return "watch", "pending", "无法评分（全部维度缺失）"
    if score >= float(b["recommend_min_score"]) and not gate_fails:
        if counter_missing(cfg, item):
            return "recommended", "pending", "缺少反向证据（未完成反向验证），待人工复核"
        return "recommended", "approved", ""
    if score >= float(b["watch_min_score"]):
        why = "；".join(gate_fails) if gate_fails else "总分未达推荐线"
        return "watch", "pending", why
    return "rejected", "pending", "总分 %.1f 低于观察线 %.0f" % (score, float(b["watch_min_score"]))


def risk_flags(cfg, item):
    r = cfg["risk_rules"]
    out = []
    ret20 = item.get("ret20")
    if ret20 is not None and ret20 > float(r["overheat_ret_20d"]):
        out.append("近 20 日涨幅 %.1f%% 已过热" % (ret20 * 100))
    pe_pct = item.get("pe_percentile")
    if pe_pct is not None and pe_pct >= float(r["pe_percentile_high"]):
        out.append("PE 分位 %.0f%% 处于高位" % (pe_pct * 100))
    if r.get("negative_pe") and item.get("negative_pe"):
        out.append("PE 为负（亏损）")
    if r.get("rally_ended") and item.get("rally_ended"):
        out.append("上涨区间已结束")
    if item.get("is_st"):
        out.append("ST 标的")
    if item.get("negative_news"):
        out.append("存在负面消息：%s" % item["negative_news"])
    return out
