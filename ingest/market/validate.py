#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""交叉校验 + 个体校验。

阈值（任务书硬指标）：
  收盘价相对差 ≤ 0.5%；成交额相对差 ≤ 1%；涨跌幅绝对差 ≤ 0.1 个百分点。
  任一项超阈值 → 该 (date,code) 两源均不入库，差异写 conflicts 表。
个体校验：
  1) |pct_chg - (close/prev_close-1)*100| < 0.05（拉不到前收则用源给的昨收）；
  2) amount/(volume*100) 均价必须落在 [low*0.98, high*1.02]（volume 手 ×100 股）。
"""

CLOSE_REL_TOL = 0.005     # 0.5%
AMOUNT_REL_TOL = 0.01      # 1%
PCT_ABS_TOL = 0.1          # 0.1 个百分点
PCT_SELF_TOL = 0.05       # 自校容差
AVG_LOW = 0.98
AVG_HIGH = 1.02


def _rel(a, b):
    if a in (None, 0) or b is None:
        return None
    return abs(b - a) / abs(a)


def cross_check(primary_rows, secondary_rows, entity_type):
    """两源交叉比对。

    返回 dict:
      matched      —— 两源一致、待标 verified=1 的 primary 行
      primary_only —— 仅主源覆盖（verified=0）
      secondary_only —— 仅副源覆盖（verified=0）
      conflicts    —— 超阈值条目 [{entity_type,entity_id,field,value_a,value_b,source_a,source_b}]
      dropped      —— 超阈值被拒的 (date,code) 数
    """
    pm = {r["code"]: r for r in primary_rows}
    sm = {r["code"]: r for r in secondary_rows}
    matched, primary_only, secondary_only, conflicts = [], [], [], []
    dropped = 0
    for code, p in pm.items():
        s = sm.get(code)
        if s is None:
            primary_only.append(p)
            continue
        bad_fields = []
        # 收盘价
        d_close = _rel(p.get("close"), s.get("close"))
        if d_close is not None and d_close > CLOSE_REL_TOL:
            bad_fields.append(("close", p.get("close"), s.get("close"), d_close))
        # 成交额（元）
        d_amt = _rel(p.get("amount"), s.get("amount"))
        if d_amt is not None and d_amt > AMOUNT_REL_TOL:
            bad_fields.append(("amount", p.get("amount"), s.get("amount"), d_amt))
        # 涨跌幅
        pv, sv = p.get("pct_chg"), s.get("pct_chg")
        if pv is not None and sv is not None and abs(pv - sv) > PCT_ABS_TOL:
            bad_fields.append(("pct_chg", pv, sv, abs(pv - sv)))
        if bad_fields:
            dropped += 1
            for field, va, vb, diff in bad_fields:
                conflicts.append({
                    "entity_type": entity_type,
                    "entity_id": f"{p['date']}|{code}",
                    "field": field,
                    "value_a": str(va),
                    "value_b": str(vb),
                    "diff": diff,
                })
        else:
            matched.append(p)
    for code, s in sm.items():
        if code not in pm:
            secondary_only.append(s)
    return {
        "matched": matched,
        "primary_only": primary_only,
        "secondary_only": secondary_only,
        "conflicts": conflicts,
        "dropped": dropped,
    }


def _pair_ok(ra, rb):
    """两源同行比较：收盘相对差≤0.5%，成交额相对差≤1%，涨跌幅绝对差≤0.1pp。
    返回 (ok, score, parts)；parts 供冲突留痕。"""
    dc = _rel(ra.get("close"), rb.get("close"))
    da = _rel(ra.get("amount"), rb.get("amount"))
    dp = None
    if ra.get("pct_chg") is not None and rb.get("pct_chg") is not None:
        dp = abs(ra["pct_chg"] - rb["pct_chg"])
    ok = (dc is not None and dc <= CLOSE_REL_TOL
          and da is not None and da <= AMOUNT_REL_TOL
          and dp is not None and dp <= PCT_ABS_TOL)
    score = (dc or 0) + (da or 0) + (dp or 0)
    return ok, score, {"close_rel": dc, "amount_rel": da, "pct_abs": dp}


def cross_check_multi(rows_by_tag, entity_type, tag_order):
    """N 源（≥1）通用交叉判定，指数三源规则。

    rows_by_tag: {tag: {code: row}}；tag_order: 优先级 [primary, secondary, tertiary]。
    规则：
      - 仅 1 源 → single（verified=0）；
      - ≥2 源：两两比较，存在通过阈值的一对 → 取差额最小一对，
        选该对中优先级最高的成员为一致值（verified=1），未入选源写 conflicts；
      - 全部互不一致 → 整条不入库，conflicts 列三方数值与差额。
    返回 {chosen, single, conflicts, dropped, pairs}。
    """
    tags = list(rows_by_tag.keys())
    codes = set()
    for t in tags:
        codes |= set(rows_by_tag[t].keys())
    chosen, single, conflicts = [], [], []
    dropped = 0
    pairs_log = []

    for code in sorted(codes):
        avail = {t: rows_by_tag[t][code] for t in tags if code in rows_by_tag[t]}
        if len(avail) == 1:
            only = next(iter(avail.values()))
            only["verified"] = 0
            single.append(only)
            continue
        # 全部两两比较
        best = None
        tl = list(avail.keys())
        for i in range(len(tl)):
            for j in range(i + 1, len(tl)):
                ta, tb = tl[i], tl[j]
                ok, score, parts = _pair_ok(avail[ta], avail[tb])
                if ok and (best is None or score < best[0]):
                    best = (score, ta, tb, parts)
        if best is None:
            dropped += 1
            # 三方互不一致：留痕，不入库
            summary = "; ".join(
                f"{t}:close={avail[t].get('close')},amount={avail[t].get('amount')},"
                f"pct={avail[t].get('pct_chg')}" for t in tl)
            conflicts.append({
                "entity_type": entity_type,
                "entity_id": f"{avail[tl[0]]['date']}|{code}",
                "field": "three_way_disagree",
                "value_a": summary,
                "value_b": "no_pair_within_tolerance",
            })
            continue
        score, ta, tb, parts = best
        # 一致对中优先级最高的成员作为入库值
        chosen_tag = ta if tag_order.index(ta) <= tag_order.index(tb) else tb
        row = avail[chosen_tag]
        row["consensus_pair"] = (ta, tb)
        row["chosen_tag"] = chosen_tag
        row["verified"] = 1
        chosen.append(row)
        pairs_log.append((code, ta, tb, chosen_tag, score))
        # 未入选源 → conflicts 留痕（三方数值与差额）
        for t in tl:
            if t == chosen_tag or t in (ta, tb):
                continue
            o = avail[t]
            partner = avail[tb] if chosen_tag == ta else avail[ta]
            conflicts.append({
                "entity_type": entity_type,
                "entity_id": f"{row['date']}|{code}",
                "field": "three_way_outlier",
                "outlier_tag": t,
                "chosen_tag": chosen_tag,
                "pair": (ta, tb),
                "value_a": (f"{t}:close={o.get('close')},amount={o.get('amount')},"
                            f"pct={o.get('pct_chg')}"),
                "value_b": (f"pair={ta}+{tb}:close={partner.get('close')},"
                            f"amount={partner.get('amount')},pct={partner.get('pct_chg')};"
                            f"close_rel={parts['close_rel']:.5f},"
                            f"amount_rel={parts['amount_rel']:.5f},"
                            f"pct_abs={parts['pct_abs']:.4f}"),
            })
    return {"chosen": chosen, "single": single, "conflicts": conflicts,
            "dropped": dropped, "pairs": pairs_log}


def individual_violations(row, skip_band=False):
    """返回个体校验违例原因列表；空列表=通过。skip_band=True 跳过均价带（指数无量纲）。"""
    reasons = []
    # 1) 涨跌幅自校：|pct_chg - (close/prev_close-1)*100| < 0.05
    pc, close, pct = row.get("prev_close"), row.get("close"), row.get("pct_chg")
    if pc and close and pct is not None and pc > 0:
        expected = (close / pc - 1) * 100
        if abs(pct - expected) >= PCT_SELF_TOL:
            reasons.append(
                f"pct_self: pct_chg={pct} 与按昨收推算 {expected:.3f} 偏差≥{PCT_SELF_TOL}")
    # 2) 均价带：amount/(volume*100) ∈ [low*0.98, high*1.02]（指数跳过）
    vol, amt, low, high = row.get("volume"), row.get("amount"), row.get("low"), row.get("high")
    if not skip_band and vol and amt and low and high and vol > 0:
        avg = amt / (vol * 100)
        if not (low * AVG_LOW <= avg <= high * AVG_HIGH):
            reasons.append(
                f"avg_price: 均价 {avg:.3f} 不在 [{low*AVG_LOW:.3f}, {high*AVG_HIGH:.3f}]")
    # 3) 市值断言：total_mv >= float_mv（单位元），反了=字段/单位取错，整条拒
    tm, fm = row.get("total_mv"), row.get("float_mv")
    if tm is not None and fm is not None and tm < fm:
        reasons.append(f"mv_order: total_mv={tm} < float_mv={fm}，市值字段/单位异常")
    return reasons
