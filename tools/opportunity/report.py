#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 八节日报（落盘 docs/daily/，不覆盖历史）。"""
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "docs" / "daily"

SECTIONS = ["市场环境", "今日重点产业趋势", "推荐概念", "推荐行业板块",
            "推荐股票", "观察名单", "风险名单", "数据质量报告"]


def _fmt_score(item):
    if item.get("score_total") is None:
        return "无法评分"
    return "%.1f（权重覆盖 %.0f%%，置信度 %.2f）" % (
        item["score_total"], (item.get("coverage") or 0) * 100, item.get("confidence") or 0)


def _dims(item):
    out = []
    for dim, node in (item.get("score") or {}).items():
        if node.get("score") is None:
            out.append("- %s（权重 %.2f）：**缺失**（%s）" % (dim, node.get("weight", 0),
                                                          node.get("basis", "")))
        else:
            out.append("- %s（权重 %.2f）：%.1f —— %s" % (dim, node.get("weight", 0),
                                                        node["score"], node.get("basis", "")))
    return "\n".join(out)


def _evidences(evs, stance):
    rows = [e for e in evs if e.get("stance") == stance]
    if not rows:
        return "- （无）"
    out = []
    for e in rows:
        out.append("- [%s｜%s｜可信度 %s] %s\n  - 来源：%s %s\n  - 定位：%s\n  - 摘录：%s" % (
            e.get("evidence_level"), e.get("src_kind", ""), e.get("credibility", "B"),
            e.get("claim") or "", e.get("publisher") or "—", e.get("publish_date") or "—",
            e.get("locator") or "—", (e.get("excerpt") or "—")[:200]))
    return "\n".join(out)


def render(run, cfg, market_env, trends, items, data_quality, tracking=None):
    by_kind = {}
    for it in items:
        by_kind.setdefault(it["kind"], []).append(it)
    rec_concept = [i for i in by_kind.get("concept", []) if i["status"] == "recommended"]
    rec_sector = [i for i in by_kind.get("sector", []) if i["status"] == "recommended"]
    rec_stock = [i for i in by_kind.get("stock", []) if i["status"] == "recommended"]
    watch = [i for i in items if i["status"] == "watch"]
    risk = [i for i in items if i["status"] == "risk"]

    L = []
    L.append("# 机会推荐日报 · %s（v%d）" % (run["run_date"], run["version"]))
    L.append("")
    L.append("> 评分不是上涨概率，不构成投资建议；概念关联不等于公司实际受益；"
             "开源项目热度不等于上市公司盈利；单一研报观点不等于市场共识；传闻不作推荐依据。")
    L.append("")
    L.append("- 评分版本：`%s`（config_hash `%s`，状态：%s）" % (
        cfg["scoring_version"], cfg["_hash"], cfg.get("weights_status", "")))
    L.append("- 权重（只读 config/scoring.json）：" + "、".join(
        "%s %.2f" % (d, cfg["_weights"][d]) for d in cfg["_weights"]))
    L.append("- 数据截止：%s；生成时间：%s" % (run.get("data_cutoff"), run.get("created_at")))
    L.append("")

    L.append("## 一、市场环境")
    L.append("")
    L.append("- 状态：**%s**；风险水平：**%s**；数据截止：%s" % (
        market_env.get("state"), market_env.get("risk_level"), market_env.get("data_cutoff")))
    L.append("- 依据：")
    for b in market_env.get("basis") or []:
        L.append("  - %s：%s（%s）" % (b.get("label"), b.get("value"), b.get("note")))
    L.append("")

    L.append("## 二、今日重点产业趋势")
    L.append("")
    if not trends:
        L.append("今日未识别到达到阈值的产业趋势（多源命中不足）。")
    else:
        for t in trends:
            L.append("### %s（命中 %d 条）" % (t["name"], t["hits"]))
            L.append("- 来源：%s" % t["source"])
            L.append("- 影响路径：%s" % t["impact_path"])
            L.append("- 持续性判定：**%s**（来源跨度 %d 天）" % (t["sustainability"], t["span_days"]))
            L.append("")

    L.append("## 三、推荐概念")
    L.append("")
    if not rec_concept:
        L.append("今日暂无符合标准的推荐概念。")
    else:
        for it in rec_concept:
            L.append("### %s（概念 id=%s）" % (it["name"], it["ref_id"]))
            L.append("- 评分：%s" % _fmt_score(it))
            L.append("- 催化：%s" % (it.get("catalyst") or "—"))
            L.append("- 核心证据：")
            L.append(_evidences(it["evidence_support"], "support"))
            L.append("- 相关股票：%s" % ("、".join(
                "%s(%s)" % (r["name"], r["ref_id"]) for r in (it.get("related") or [])) or "—"))
            L.append("- 风险：%s" % (it.get("risks") or "—"))
            L.append("- 逻辑失效条件：%s" % (it.get("invalidation") or "—"))
            L.append("- 维度明细：")
            L.append(_dims(it))
            L.append("")

    L.append("## 四、推荐行业板块")
    L.append("")
    if not rec_sector:
        L.append("今日暂无符合标准的推荐行业板块。")
        L.append("")
        L.append("说明：库内行业维度仅有证监会门类（stocks.industry，2909 只有值）与 4 个 category=行业 的概念，"
                 "缺少行业景气度、供需与盈利数据；按「数据缺失不补齐」原则不强行推荐。")
    else:
        for it in rec_sector:
            L.append("### %s（概念 id=%s）" % (it["name"], it["ref_id"]))
            L.append("- 评分：%s" % _fmt_score(it))
            L.append("- 景气度：**数据缺失**（库内无行业景气度指标）")
            L.append("- 供需：**数据缺失**（无产能/价格/库存数据源）")
            L.append("- 盈利变化：**数据缺失**（financials 表为空）")
            L.append("- 市场表现：%s" % (it.get("fundamentals") or "—"))
            L.append("- 代表公司：%s" % ("、".join(
                "%s(%s)" % (r["name"], r["ref_id"]) for r in (it.get("related") or [])) or "—"))
            L.append("- 风险：%s" % (it.get("risks") or "—"))
            L.append("")

    L.append("## 五、推荐股票")
    L.append("")
    if not rec_stock:
        L.append("今日暂无符合标准的推荐股票。")
    else:
        for it in rec_stock:
            L.append("### %s（%s）" % (it["name"], it["ref_id"]))
            L.append("- 评分：%s" % _fmt_score(it))
            L.append("- 行业/概念：%s / %s" % (
                it["_metrics"].get("industry") or "—",
                "、".join(r["name"] for r in (it.get("related") or [])) or "—"))
            L.append("- 实际业务关联：%s" % (it.get("linkage") or "—"))
            L.append("- 核心理由：%s" % (it.get("thesis") or "—"))
            L.append("- 基本面与行情依据：%s" % (it.get("fundamentals") or "—"))
            L.append("- 外部证据（支持）：")
            L.append(_evidences(it["evidence_support"], "support"))
            L.append("- 反向证据：")
            L.append(_evidences(it["evidence_counter"], "counter"))
            L.append("- 风险因素：%s" % (it.get("risks") or "—"))
            L.append("- 逻辑失效条件：%s" % (it.get("invalidation") or "—"))
            L.append("- 后续观察指标：%s" % (it.get("watch_indicators") or "—"))
            L.append("- 维度明细：")
            L.append(_dims(it))
            L.append("")

    L.append("## 六、观察名单")
    L.append("")
    if not watch:
        L.append("今日观察名单为空。")
    else:
        for it in watch:
            L.append("- **%s**（%s，%s）—— 评分 %s" % (
                it["name"], it["kind"], it["ref_id"], _fmt_score(it)))
            L.append("  - 未达标原因：%s" % (it.get("wait_condition") or it.get("risk_reason") or "—"))
            L.append("  - 等待条件：%s" % (it.get("wait_condition") or "—"))
            L.append("  - 后续观察：%s" % (it.get("watch_indicators") or "—"))
    L.append("")

    L.append("## 七、风险名单")
    L.append("")
    if not risk:
        L.append("今日风险名单为空。")
    else:
        for it in risk:
            L.append("- **%s**（%s，%s）—— %s" % (
                it["name"], it["kind"], it["ref_id"], it.get("risk_reason") or "—"))
            L.append("  - 反向证据：")
            L.append(_evidences(it["evidence_counter"], "counter"))
    L.append("")

    L.append("## 八、数据质量报告")
    L.append("")
    dq = data_quality or {}
    L.append("- 数据范围：%s" % (dq.get("scope") or "—"))
    L.append("- 截止时间：%s" % (dq.get("cutoff") or run.get("data_cutoff") or "—"))
    L.append("- 缺失项：")
    for x in (dq.get("missing") or ["无"]):
        L.append("  - %s" % x)
    L.append("- 异常项：")
    for x in (dq.get("anomalies") or ["无"]):
        L.append("  - %s" % x)
    L.append("- 来源可信度分布：%s" % (dq.get("credibility") or "—"))
    L.append("- 未能核验的资料：")
    for x in (dq.get("unverified") or ["无"]):
        L.append("  - %s" % x)
    L.append("- 已知缺口：")
    for x in (dq.get("known_gaps") or ["无"]):
        L.append("  - %s" % x)
    L.append("")

    if tracking:
        L.append("## 附：历史推荐跟踪")
        L.append("")
        for t in tracking:
            L.append("- item_id=%s｜%s｜周期 %s 交易日｜绝对 %s｜相对基准 %s｜最大回撤 %s｜逻辑 %s｜失败原因 %s｜来源质量 %s｜评分是否合理 %s" % (
                t.get("item_id"), t.get("as_of_date"), t.get("horizon_days"),
                t.get("ret_abs"), t.get("ret_rel"), t.get("max_drawdown"),
                t.get("logic_status"), t.get("fail_reason") or "—",
                t.get("data_quality"), t.get("score_reasonable")))
        L.append("")

    return "\n".join(L) + "\n"


def write(run_date, version, text):
    OUT.mkdir(parents=True, exist_ok=True)
    p = OUT / ("机会推荐日报_%s_v%d.md" % (run_date, version))
    p.write_text(text, "utf-8")
    return p
