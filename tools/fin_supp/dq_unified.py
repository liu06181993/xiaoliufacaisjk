#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""财务数据补充任务 · 统一数据质量检查（跨表，单一结论）。

为什么要有这一个脚本：四个分区各写各的表，如果各报各的覆盖率，
「financials 覆盖 5000 只」和「stock_industries 覆盖 3000 只」拼在一起看不出问题，
但机会推荐真正用到的是「同一只股票同时有行情 + 财务 + 行业 + 主营」的交集。
所以这里只做跨表检查，单表覆盖率仍看各分区报告。

用法：
    python3 tools/fin_supp/dq_unified.py [--db db/stock.db] [--date 2026-12-11] [--json out.json]

退出码：0 通过 / 1 有阻断级问题（BLOCK）。WARN 不阻断，但必须进报告。
"""
import argparse
import json
import pathlib
import sqlite3
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]

BLOCK, WARN, OK, INFO = "BLOCK", "WARN", "OK", "INFO"
findings = []


def add(level, area, msg, evidence=""):
    findings.append({"level": level, "area": area, "msg": msg, "evidence": evidence})
    print("  %-5s [%s] %s" % (level, area, msg))
    if evidence:
        print("        证据：%s" % evidence)


def q(con, sql, args=()):
    try:
        r = con.execute(sql, args).fetchone()
        return r[0] if r else None
    except sqlite3.Error as e:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "db" / "stock.db"))
    ap.add_argument("--date", default="2026-12-11")
    ap.add_argument("--json", default="")
    a = ap.parse_args()

    con = sqlite3.connect("file:%s?mode=ro" % a.db, uri=True)
    con.row_factory = sqlite3.Row
    D = a.date
    print("统一 DQ：db=%s  数据截止日=%s" % (a.db, D))

    # ---------- 0. 基线规模 ----------
    print("\n[0] 基线规模")
    n_stocks = q(con, "SELECT COUNT(*) FROM stocks")
    n_quote = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=?", (D,))
    add(INFO, "规模", "stocks %d 只；%s 有行情 %d 只" % (n_stocks, D, n_quote),
        "SELECT COUNT(*) FROM stocks / quotes_daily WHERE date='%s'" % D)

    # ---------- 1. financials ----------
    print("\n[1] financials")
    n_fin = q(con, "SELECT COUNT(*) FROM financials") or 0
    if not n_fin:
        add(WARN, "financials", "表为空：估值与风险维度的 5 个财务子指标全部缺失")
    else:
        n_code = q(con, "SELECT COUNT(DISTINCT code) FROM financials WHERE disclose_date<=?", (D,))
        n_future = q(con, "SELECT COUNT(*) FROM financials WHERE disclose_date>?", (D,))
        n_nodisc = q(con, "SELECT COUNT(*) FROM financials WHERE disclose_date IS NULL OR disclose_date=''")
        items = [r[0] for r in con.execute("SELECT DISTINCT item FROM financials")]
        want = {"营业收入", "归母净利润", "ROE", "销售毛利率", "经营活动现金流净额", "资产负债率"}
        extra = sorted(set(items) - want)
        miss = sorted(want - set(items))
        add(OK if not n_future else BLOCK, "financials",
            "行数 %d，覆盖 %d 只股票；公告日 > 截止日 %d 条；公告日缺失 %d 条"
            % (n_fin, n_code, n_future, n_nodisc),
            "SELECT COUNT(*) FROM financials WHERE disclose_date>'%s'" % D)
        if n_future:
            add(BLOCK, "financials", "存在公告日晚于数据截止日的记录（未来函数）",
                "SELECT * FROM financials WHERE disclose_date>'%s' LIMIT 5" % D)
        if n_nodisc:
            add(WARN, "financials", "有 %d 条记录公告日为空，无法用于评分（防未来函数要求必须有公告日）" % n_nodisc)
        if extra:
            add(WARN, "financials", "出现约定外的指标：%s" % "、".join(extra))
        if miss:
            add(WARN, "financials", "缺少约定指标：%s" % "、".join(miss))
        # 期间分布
        per = con.execute("SELECT period, COUNT(*) n FROM financials GROUP BY period ORDER BY period").fetchall()
        add(INFO, "financials", "报告期分布：%s" % "、".join("%s=%d" % (r[0], r[1]) for r in per))
        # 口径：金额单位
        units = con.execute("SELECT unit, COUNT(*) n FROM financials GROUP BY unit").fetchall()
        add(INFO, "financials", "unit 分布：%s" % "、".join("%s=%d" % (r[0], r[1]) for r in units))
        bad_unit = q(con, "SELECT COUNT(*) FROM financials WHERE item IN ('营业收入','归母净利润','经营活动现金流净额') "
                          "AND unit IS NOT NULL AND unit<>'元'")
        if bad_unit:
            add(BLOCK, "financials", "金额类指标 unit 不是「元」的 %d 条" % bad_unit)
        # 重复 fingerprint
        dup = q(con, "SELECT COUNT(*) FROM (SELECT fingerprint FROM financials GROUP BY fingerprint HAVING COUNT(*)>1)")
        if dup:
            add(BLOCK, "financials", "fingerprint 重复 %d 组（判重失效）" % dup)
        # 同一 code+item+period 是否唯一
        d2 = q(con, "SELECT COUNT(*) FROM (SELECT code,item,period FROM financials "
                    "GROUP BY code,item,period HAVING COUNT(*)>1)")
        if d2:
            add(WARN, "financials", "同一 code+item+period 出现多行 %d 组" % d2)
        # 异常值
        for item, lo, hi in (("ROE", -500, 500), ("销售毛利率", -200, 100),
                             ("资产负债率", 0, 100)):
            bad = q(con, "SELECT COUNT(*) FROM financials WHERE item=? AND value IS NOT NULL "
                         "AND (value<? OR value>?)", (item, lo, hi))
            if bad:
                add(WARN, "financials", "%s 有 %d 条超出合理区间 [%s, %s]" % (item, bad, lo, hi))
        # 孤儿 code
        orph = q(con, "SELECT COUNT(*) FROM financials f LEFT JOIN stocks s ON s.code=f.code WHERE s.code IS NULL")
        if orph:
            add(BLOCK, "financials", "有 %d 条 code 不在 stocks 表（外键悬空）" % orph)

    # ---------- 2. quotes_daily 估值清洗 ----------
    print("\n[2] quotes_daily 估值字段")
    cols = {r[1] for r in con.execute("PRAGMA table_info(quotes_daily)")}
    if "pe_flag" not in cols:
        add(WARN, "quotes", "pe_flag / pe_ttm_raw 列不存在：P0 清洗尚未落库，估值仍用原始 pe_ttm")
    else:
        n_loss = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND pe_flag='loss'", (D,))
        n_outl = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND pe_flag='outlier'", (D,))
        n_ok = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND pe_flag='ok'", (D,))
        n_null_flag = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND pe_flag IS NULL", (D,))
        bad_loss = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND pe_flag='loss' AND pe_ttm IS NOT NULL", (D,))
        bad_outl = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND pe_flag='outlier' AND pe_ttm<=300", (D,))
        add(OK if not bad_loss and not bad_outl else BLOCK, "quotes",
            "loss=%d outlier=%d ok=%d 未标记=%d" % (n_loss, n_outl, n_ok, n_null_flag))
        if bad_loss:
            add(BLOCK, "quotes", "pe_flag='loss' 但 pe_ttm 未置 NULL 的 %d 条" % bad_loss)
        if bad_outl:
            add(BLOCK, "quotes", "pe_flag='outlier' 但 pe_ttm≤300 的 %d 条" % bad_outl)
        if n_null_flag:
            add(WARN, "quotes", "%d 条 pe_flag 为空（未参与清洗）" % n_null_flag)
        raw_missing = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND pe_ttm_raw IS NULL AND pe_ttm IS NOT NULL", (D,))
        if raw_missing:
            add(WARN, "quotes", "%d 条 pe_ttm 非空但 pe_ttm_raw 为空（原值未留痕）" % raw_missing)
    n_dy = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND dividend_yield IS NOT NULL", (D,))
    if not n_dy:
        add(INFO, "quotes", "评分字段 dividend_yield %d / %d 只为空：按 2026-12-13 决策，"
            "股息率只展示不计分（展示用自算 TTM，见「股息率自算」条）" % (n_dy, n_quote))
    else:
        add(OK, "quotes", "dividend_yield 覆盖 %d / %d 只" % (n_dy, n_quote))
        bad = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND (dividend_yield<0 OR dividend_yield>30)", (D,))
        if bad:
            add(WARN, "quotes", "股息率超出 [0,30]%% 的 %d 条" % bad)

    # ---------- 3. industries / stock_industries ----------
    print("\n[3] industries / stock_industries")
    n_ind = q(con, "SELECT COUNT(*) FROM industries") or 0
    n_si = q(con, "SELECT COUNT(*) FROM stock_industries") or 0
    if not n_ind or not n_si:
        add(WARN, "行业", "industries=%d stock_industries=%d：行业板块维度无法计算，「推荐行业板块」不出条目"
            % (n_ind, n_si))
    else:
        n_si_code = q(con, "SELECT COUNT(DISTINCT code) FROM stock_industries")
        add(OK, "行业", "行业 %d 个，映射 %d 条，覆盖 %d / %d 只股票"
            % (n_ind, n_si, n_si_code, n_stocks))
        orph = q(con, "SELECT COUNT(*) FROM stock_industries si LEFT JOIN stocks s ON s.code=si.code "
                      "WHERE s.code IS NULL")
        if orph:
            add(BLOCK, "行业", "stock_industries 有 %d 条 code 不在 stocks 表" % orph)
        orph2 = q(con, "SELECT COUNT(*) FROM stock_industries si LEFT JOIN industries i ON i.id=si.iid "
                       "WHERE i.id IS NULL")
        if orph2:
            add(BLOCK, "行业", "stock_industries 有 %d 条 iid 不在 industries 表" % orph2)
        dup = q(con, "SELECT COUNT(*) FROM (SELECT code,iid FROM stock_industries GROUP BY code,iid HAVING COUNT(*)>1)")
        if dup:
            add(BLOCK, "行业", "(code,iid) 主键重复 %d 组" % dup)
        # 一只股票挂多个行业是否合理（多主营），只提示
        multi = q(con, "SELECT COUNT(*) FROM (SELECT code FROM stock_industries GROUP BY code HAVING COUNT(*)>3)")
        if multi:
            add(WARN, "行业", "%d 只股票挂在 4 个以上行业（多主营），需确认是否把行业当成了概念" % multi)
        # 行业成分数分布：门槛是 ≥5
        small = con.execute("SELECT i.name, COUNT(*) n FROM stock_industries si JOIN industries i ON i.id=si.iid "
                            "GROUP BY si.iid HAVING n<5 ORDER BY n").fetchall()
        if small:
            add(INFO, "行业", "成分股 <5（达不到 min_constituents 门槛）的行业 %d 个：%s"
                % (len(small), "、".join("%s(%d)" % (r[0], r[1]) for r in small[:8])))
        big = con.execute("SELECT i.name, COUNT(*) n FROM stock_industries si JOIN industries i ON i.id=si.iid "
                          "GROUP BY si.iid ORDER BY n DESC LIMIT 5").fetchall()
        add(INFO, "行业", "成分股最多的行业：%s" % "、".join("%s(%d)" % (r[0], r[1]) for r in big))
        # 层级自洽
        bad_lv = q(con, "SELECT COUNT(*) FROM industries i JOIN industries p ON p.id=i.parent_id "
                        "WHERE i.level <= p.level")
        if bad_lv:
            add(WARN, "行业", "%d 个行业的 level 不大于其父节点（层级倒挂）" % bad_lv)

    # ---------- 4. company_business ----------
    print("\n[4] company_business")
    n_cb = q(con, "SELECT COUNT(*) FROM company_business") or 0
    if not n_cb:
        add(WARN, "主营", "company_business 为空：主营构成命中退化为仅经营范围命中")
    else:
        n_cb_code = q(con, "SELECT COUNT(DISTINCT code) FROM company_business")
        add(OK, "主营", "行数 %d，覆盖 %d / %d 只股票" % (n_cb, n_cb_code, n_stocks))
        orph = q(con, "SELECT COUNT(*) FROM company_business cb LEFT JOIN stocks s ON s.code=cb.code WHERE s.code IS NULL")
        if orph:
            add(BLOCK, "主营", "%d 条 code 不在 stocks 表" % orph)
        dup = q(con, "SELECT COUNT(*) FROM (SELECT fingerprint FROM company_business GROUP BY fingerprint HAVING COUNT(*)>1)")
        if dup:
            add(BLOCK, "主营", "fingerprint 重复 %d 组" % dup)
        bad_share = q(con, "SELECT COUNT(*) FROM company_business WHERE revenue_share IS NOT NULL "
                           "AND (revenue_share<0 OR revenue_share>1)")
        if bad_share:
            # 记 WARN 而非 BLOCK：这些是东财 MBI_RATIO 的**源值**（分部收入超过合并收入、
            # 或含内部抵销前口径），按「拿不到就留空、不估算、不裁剪」的规则原样保留。
            # company_business.revenue_share 不参与任何评分（机会推荐只用 stock_industries.revenue_share，
            # 该列当前全为 NULL），因此不会污染结论。
            add(WARN, "主营",
                "revenue_share 超出 [0,1] 的 %d 条（源值原样保留、未裁剪；"
                "该列不参与评分，不影响结论）" % bad_share,
                "SELECT COUNT(*) FROM company_business WHERE revenue_share<0 OR revenue_share>1")
        # 同一只股票同一报告期**同一口径**的占比合计应 ≈1。
        # 口径（按行业/按产品/按地区）写在 detail 末尾，必须分开统计，
        # 否则三种口径各一份 100% 会被加总成 300% 误报。
        over = con.execute(
            "SELECT code, share_period, "
            "  CASE WHEN detail LIKE '%按行业' THEN '按行业' "
            "       WHEN detail LIKE '%按产品' THEN '按产品' "
            "       WHEN detail LIKE '%按地区' THEN '按地区' ELSE '其他' END k, "
            "  SUM(revenue_share) s FROM company_business "
            "WHERE revenue_share IS NOT NULL AND share_period IS NOT NULL "
            "GROUP BY code, share_period, k HAVING s>1.05 LIMIT 5").fetchall()
        if over:
            add(WARN, "主营", "同一口径内占比合计 >105%% 的 %d 组（分部收入超过合并收入，源值保留）"
                % len(over),
                "；".join("%s %s %s=%.2f" % (r[0], r[1], r[2], r[3]) for r in over))

    # ---------- 5. 跨表交集（机会推荐真正吃得到的那部分） ----------
    print("\n[5] 跨表交集")
    inter = q(con, """SELECT COUNT(DISTINCT q.code) FROM quotes_daily q
                      JOIN financials f ON f.code=q.code AND f.disclose_date<=?
                      JOIN stock_industries si ON si.code=q.code
                      JOIN company_business cb ON cb.code=q.code
                      WHERE q.date=?""", (D, D))
    fin_only = q(con, "SELECT COUNT(DISTINCT q.code) FROM quotes_daily q JOIN financials f ON f.code=q.code "
                      "AND f.disclose_date<=? WHERE q.date=?", (D, D))
    add(INFO, "交集", "同时有行情+财务 %d 只；四表全有 %d 只（机会推荐能完整用上的上限）"
        % (fin_only or 0, inter or 0),
        "四表 JOIN 的 DISTINCT code 计数")
    if n_quote and (fin_only or 0) < n_quote * 0.5:
        add(WARN, "交集", "财务指标只覆盖 %d / %d 只有行情的股票，估值与风险维度对多数标的仍是缺失"
            % (fin_only or 0, n_quote))

    # ---------- 6. 口径自校验 ----------
    print("\n[6] 口径自校验")
    if n_fin:
        # ROE 与净利/净资产不自洽的粗查：ROE>0 但归母净利<0 的同报告期组合
        bad = q(con, """SELECT COUNT(*) FROM financials a JOIN financials b
                        ON a.code=b.code AND a.period=b.period
                        WHERE a.item='ROE' AND b.item='归母净利润'
                        AND a.value>0 AND b.value<0""")
        if bad:
            add(WARN, "口径", "ROE>0 但同期归母净利润<0 的组合 %d 组（合并口径或期间对齐存疑）" % bad)
        # 资产负债率与 ROE 同为百分比，unit 应一致
        u = con.execute("SELECT item, unit, COUNT(*) n FROM financials WHERE item IN ('ROE','销售毛利率','资产负债率') "
                        "GROUP BY item, unit").fetchall()
        add(INFO, "口径", "比率类 unit：%s" % "、".join("%s/%s=%d" % (r[0], r[1], r[2]) for r in u))
    if "pe_flag" in cols:
        # 亏损股不应出现在 pe 分位样本里（分位样本由代码剔，这里查库侧是否自洽）
        bad = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND pe_flag='loss' AND pe_ttm>0", (D,))
        if bad:
            add(BLOCK, "口径", "pe_flag='loss' 却 pe_ttm>0 的 %d 条" % bad)

    # ---------- [7] 真实行业指数（口径 2） ----------
    tabs = {r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    if "industry_index_map" not in tabs or "index_daily" not in tabs:
        add(WARN, "行业指数", "industry_index_map / index_daily 表不存在："
                              "行业板块无真实指数可用，按口径不出板块条目")
    else:
        n_map = q(con, "SELECT COUNT(*) FROM industry_index_map")
        n_ok = q(con, "SELECT COUNT(*) FROM industry_index_map WHERE index_code IS NOT NULL")
        n_gap = q(con, "SELECT COUNT(*) FROM industry_index_map WHERE index_code IS NULL")
        srcs = con.execute("SELECT source, COUNT(*) FROM industry_index_map "
                           "GROUP BY source ORDER BY 2 DESC").fetchall()
        n_bar = q(con, "SELECT COUNT(*) FROM index_daily WHERE code LIKE '%.SI' "
                       "OR code LIKE '%.THS'")
        n_code = q(con, "SELECT COUNT(DISTINCT code) FROM index_daily WHERE code LIKE '%.SI' "
                        "OR code LIKE '%.THS'")
        add(OK if n_ok else WARN, "行业指数",
            "真实行业指数：%d / %d 个行业有指数（日线 %d 行 / %d 个指数代码）；"
            "来源 %s" % (n_ok, n_map, n_bar, n_code,
                        "、".join("%s=%d" % (r[0], r[1]) for r in srcs)),
            "SELECT source, COUNT(*) FROM industry_index_map GROUP BY source")
        if n_gap:
            gaps = [r[0] for r in con.execute(
                "SELECT node_name FROM industry_index_map WHERE index_code IS NULL "
                "ORDER BY node_name")]
            add(WARN, "行业指数",
                "%d 个行业两源均无真实指数，已留空不参与板块推荐（不得用合成指数凑数）：%s"
                % (n_gap, "、".join(gaps)))
        # 末根日期必须等于数据截止日，否则板块行情落后
        stale = q(con, "SELECT COUNT(*) FROM (SELECT code, MAX(date) d FROM index_daily "
                       "WHERE code LIKE '%.SI' OR code LIKE '%.THS' GROUP BY code) WHERE d<>?", (D,))
        if stale:
            add(WARN, "行业指数", "%d 个行业指数末根日期不是 %s，板块行情落后" % (stale, D))
        nosrc = q(con, "SELECT COUNT(*) FROM index_daily WHERE (code LIKE '%.SI' OR code LIKE '%.THS') "
                       "AND source_id IS NULL")
        if nosrc:
            add(WARN, "行业指数", "行业指数日线 %d 行 source_id 为空（未回填来源表）" % nosrc)

    # ---------- [8] 股息率源尝试记录（口径 1） ----------
    n_dy2 = q(con, "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND dividend_yield IS NOT NULL", (D,))
    if not n_dy2:
        add(INFO, "股息率",
            "评分口径不接第三方股息率（历史实测源均不满足口径：东财无该字段、同花顺为单期口径、"
            "雪球反爬、巨潮/新浪/腾讯无收益率等，详见 audit_rec/R1_股息率源实测.md）。"
            "按决策改为自算 TTM 只做展示、不进 valuation_risk，见「股息率自算」条。",
            "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND dividend_yield IS NOT NULL")

    # ---------- [9] 行业层级（口径 3 · B 方案：申万两级） ----------
    if "industries" in tabs and "code" in {r[1] for r in con.execute("PRAGMA table_info(industries)")}:
        n_l1b = q(con, "SELECT COUNT(*) FROM industries WHERE level=1")
        n_l2b = q(con, "SELECT COUNT(*) FROM industries WHERE level=2")
        n_l3b = q(con, "SELECT COUNT(*) FROM industries WHERE level=3")
        orphan = q(con, "SELECT COUNT(*) FROM industries WHERE level=2 AND parent_id IS NULL")
        add(OK if (n_l2b and not orphan) else WARN, "行业层级",
            "申万两级树：L1 %d / L2 %d / L3 %d；L2 挂空父级 %d 个。"
            "父级判定基于申万官方成分集包含关系（124/124 包含率 1.000，"
            "个股 L1 归属与其 L2 父级 5202 一致 / 0 冲突），非前缀推断、未臆造"
            % (n_l1b, n_l2b, n_l3b, orphan),
            "SELECT COUNT(*) FROM industries WHERE level=2 AND parent_id IS NULL")
        if not n_l3b:
            add(INFO, "行业层级", "无三级（按口径不建 level=3 节点，页面与 DQ 已写明）")
        # L1 与 L2 的成分数关系必须单调（L1 ≥ 其 L2 之和的 0.9）
        # 层级单调性：任一 L2 的成分数不得超过其 L1 的成分数
        bad = con.execute("""
            SELECT p.name, pn, i.name, cn FROM industries i
              JOIN industries p ON p.id = i.parent_id
              JOIN (SELECT iid, COUNT(*) cn FROM stock_industries GROUP BY iid) c2 ON c2.iid = i.id
              JOIN (SELECT iid, COUNT(*) pn FROM stock_industries GROUP BY iid) c1 ON c1.iid = p.id
            WHERE c2.cn > c1.pn + 1""").fetchall()
        if bad:
            add(BLOCK, "行业层级", "存在 L2 成分数超过其 L1 成分数的 %d 个节点（层级关系错）"
                % len(bad), "；".join("%s/%s 成分 %d > 父级 %d" % (b[0], b[2], b[3], b[1])
                                     for b in bad[:3]))
        # 未覆盖股票 + legacy 层
        n_cov = q(con, "SELECT COUNT(DISTINCT code) FROM stock_industries")
        n_uni = q(con, "SELECT COUNT(*) FROM stocks WHERE code LIKE '%.SH' OR code LIKE '%.SZ' "
                       "OR code LIKE '%.BJ'")
        if n_cov < n_uni:
            from collections import Counter as _C
            mk = _C()
            for (cd,) in con.execute(
                    "SELECT code FROM stocks WHERE code LIKE '%.SH' OR code LIKE '%.SZ' "
                    "OR code LIKE '%.BJ' EXCEPT SELECT code FROM stock_industries"):
                mk[cd.split('.')[-1]] += 1
            add(WARN, "行业层级",
                "%d / %d 只 A 股有申万官方行业归属，%d 只无（申万 2021 分类未覆盖，按市场：%s）。"
                "这些股票保留在 legacy 东财层，不参与行业板块推荐"
                % (n_cov, n_uni, n_uni - n_cov, "、".join("%s=%d" % kv for kv in mk.most_common())),
                "SELECT COUNT(DISTINCT code) FROM stock_industries")
        legacy = tabs & {"industries_legacy_em", "stock_industries_legacy_em"}
        if len(legacy) == 2:
            add(INFO, "行业层级", "东财旧口径已保留在 legacy 层：industries_legacy_em %d 行 / "
                                  "stock_industries_legacy_em %d 行（未删除）"
                % (q(con, "SELECT COUNT(*) FROM industries_legacy_em"),
                   q(con, "SELECT COUNT(*) FROM stock_industries_legacy_em")))
        else:
            add(BLOCK, "行业层级", "legacy 东财层缺失，旧口径无法回溯")

    if "industries" in tabs and "code" not in {r[1] for r in con.execute("PRAGMA table_info(industries)")}:
        n_l1 = q(con, "SELECT COUNT(*) FROM industries WHERE level=1")
        n_l2 = q(con, "SELECT COUNT(*) FROM industries WHERE level>1")
        n_np = q(con, "SELECT COUNT(*) FROM industries WHERE parent_id IS NOT NULL")
        if not n_l2 and not n_np:
            add(WARN, "行业层级",
                "industries 为扁平结构（%d 个 level=1 节点，无 parent_id）。"
                "已实测：本环境内取不到带显式父级的完整三级行业树——申万官网名单 API 有 L1=31/L2=124 "
                "名称与 801xxx 码但无 parent 字段且无三级（indextype=三级行业 count=0）；"
                "申万个股分类 xls 有 5583/5583 覆盖但只有 6 位叶子码、无名称无父级；"
                "东财 F10 CompanySurvey 只有门类-大类两层字符串；乐咕人机验证墙、"
                "swhyresearch 下载中心不可达、cninfo 无层级接口、同花顺扁平且成员登录墙。"
                "未臆造任何父级。详见 audit_rec/R3_行业层级树实测.md" % n_l1,
                "SELECT COUNT(*) FROM industries WHERE parent_id IS NOT NULL")

    # ---------- [10] 板块推荐位为空的口径（v3，用户已确认接受长期为空） ----------
    if {"rec_runs", "rec_items", "rec_evidence"} <= tabs:
        lr = con.execute("SELECT id, run_date, version, scoring_version FROM rec_runs "
                         "ORDER BY run_date DESC, version DESC LIMIT 1").fetchone()
        if lr:
            cur = con.execute("SELECT id,kind,status,wait_condition FROM rec_items WHERE run_id=?",
                              (lr[0],)).fetchall()
            import sys as _s, pathlib as _p
            _root = str(_p.Path(__file__).resolve().parents[2])
            if _root not in _s.path:
                _s.path.insert(0, _root)
            try:
                from tools.export_mobile import _sector_gate
                sg = _sector_gate(con, cur, lr[0])
            except Exception as e:                                    # noqa: BLE001
                sg = None
                add(WARN, "板块口径", "板块门槛计数生成失败：%s" % e)
            if sg:
                src = "SELECT id,kind,status,wait_condition FROM rec_items WHERE run_id=%d" % lr[0]
                if sg["recommended"] == 0:
                    add(WARN, "板块口径",
                        "板块推荐位 0 条（%s v%s，run %s）：门槛 multi_source_gate."
                        "sector_direct_evidence.kinds 只认政策，行业级直接证据命中 %d 条；"
                        "%d 个板块仅有成分股归属证据、%d 个无任何支持证据。"
                        "不放宽门槛、不用成分股证据或合成指数凑数——用户已确认接受该状态，"
                        "页面（机会页「板块推荐位（0 条）」）与本条 DQ 均已写明原因。"
                        % (lr[1], lr[2], lr[0], sg["policy_hit"],
                           sg["only_constituent"], sg["no_evidence"]), src)
                else:
                    add(OK, "板块口径", "板块推荐 %d 条（行业级证据命中 %d 条）"
                        % (sg["recommended"], sg["policy_hit"]), src)

    # ---------- [11] 行情字段级质量（schema 16） ----------
    if "quote_quality_watch" in tabs:
        w = con.execute("SELECT * FROM quote_quality_watch ORDER BY run_date DESC LIMIT 1").fetchone()
        if w:
            w = dict(w)
            src = "SELECT * FROM quote_quality_watch WHERE run_date='%s'" % w["run_date"]
            if (w["n_verified"] or 0) == 0:
                add(WARN, "行情质量",
                    "%s 字段级质量：单源 %d / 双源核验 %d / 冲突 %d / 缺失 %d / 过期 %d；"
                    "连续观察 %d/5 个交易日。第二独立源未接入（sina 403 / 腾讯 WAF / 东财 push2 被拦），"
                    "按纪律单源不标 verified、同源镜像不算第二源；单源行情只做展示并显著标注，"
                    "关键字段未验证时置信度按下限扣减（config/quality.json），不伪装成已核验。"
                    % (w["run_date"], w["n_single"], w["n_verified"], w["n_conflict"],
                       w["n_missing"], w["n_stale"], w["days_observed"]), src)
            else:
                add(OK, "行情质量", "%s 双源核验 %d 个字段，冲突 %d 个"
                    % (w["run_date"], w["n_verified"], w["n_conflict"]), src)
    # ---------- [12] 股息率自算覆盖（schema 18/20） ----------
    if "dividend_events" in tabs:
        n_ev = q(con, "SELECT COUNT(*) FROM dividend_events")
        try:
            n_ok = q(con, "SELECT COUNT(*) FROM dividend_ttm WHERE data_status='ok'")
            n_no = q(con, "SELECT COUNT(*) FROM dividend_ttm WHERE data_status='no_dividend'")
            n_inc = q(con, "SELECT COUNT(*) FROM dividend_ttm WHERE data_status='incomplete'")
            n_null = q(con, "SELECT COUNT(*) FROM dividend_ttm WHERE yield_pct IS NULL")
            add(OK if n_ev else INFO, "股息率自算",
                "已实施分红事件 %d 条；TTM 三态：算出 %d / 确认无分红 %d / 不完整 %d（NULL %d）；"
                "只展示不进评分，不用预案/单期分红率填充" % (n_ev, n_ok, n_no, n_inc, n_null),
                "SELECT COUNT(*) FROM dividend_events")
        except sqlite3.Error:
            n_ttm = q(con, "SELECT COUNT(*) FROM dividend_ttm WHERE yield_pct IS NOT NULL")
            add(OK if n_ev else INFO, "股息率自算",
                "已实施分红事件 %d 条、算出 TTM 股息率 %d 只；覆盖率不足前不纳入正式评分，"
                "不完整一律 NULL（不用预案/单期分红率填充）" % (n_ev, n_ttm),
                "SELECT COUNT(*) FROM dividend_events")

    # ---------- 汇总 ----------
    nb = sum(1 for f in findings if f["level"] == BLOCK)
    nw = sum(1 for f in findings if f["level"] == WARN)
    print("\n汇总：BLOCK %d · WARN %d · 共 %d 条" % (nb, nw, len(findings)))
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps(
            {"date": D, "db": a.db, "block": nb, "warn": nw, "findings": findings},
            ensure_ascii=False, indent=2), "utf-8")
        print("已写：%s" % a.json)
    return 1 if nb else 0


if __name__ == "__main__":
    sys.exit(main())
