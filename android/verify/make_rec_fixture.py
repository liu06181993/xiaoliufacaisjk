#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
v9.6「机会推荐」合成测试夹具生成器。

只读工程目录，绝不写回 sync/ 与 db/。产物写到本目录 fixtures_rec/：

  - docs.json        带 rec 键的资料正文包（八节全非空 + support/counter 证据 +
                     missing_dims + tracking + 多个 runs）
  - kernel.json      主数据包（meta.counts 带 rec_runs / rec_items / rec_evidence /
                     rec_tracking / rec_run_date / rec_status / rec_empty）
  - docs_empty.json  meta.empty=true 的空包（整页只显示空态与 empty_reason）

覆盖点（与 docs/v9.6_数据契约.md 第 2 节、verify_rec_v96.py 断言一一对应）：
  1. market_env：state / risk_level / data_cutoff / basis / metrics 全字段
  2. trends：1 条重点产业趋势（source / impact_path / sustainability / evidence_ids）
  3. items 五种 kind：concept ×2、sector ×1、stock ×65（>60 触发分块）、watch ×1、risk ×1
  4. evidence：support ×3（含 fact / inference / rumor）+ counter ×1，含 url / locator / excerpt
  5. missing_dims：两个条目显式列出缺失维度
  6. tracking：2 条（含未兑现失败原因）
  7. meta.runs：2 个批次（最新 + 历史），供批次切换
  8. data_quality：数据范围 / 截止时间 / 缺失项 / 异常项 / 可信度分布 / 未能核验资料

运行：
    python3 make_rec_fixture.py
"""

import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
OUT_DIR = os.path.join(HERE, "fixtures_rec")

STOCK_COUNT = 65  # >60，触发「继续加载（还有 N 条）」


def build_items():
    items = []

    # 推荐概念 ×2（其中 1 条带 missing_dims）
    items.append({
        "id": 101, "kind": "concept", "ref_type": "concept", "ref_id": 408,
        "name": "MLCC概念", "score_total": 82.0, "coverage": 0.92, "missing_dims": [],
        "score": {
            "industry_trend": {"score": 85.0, "weight": 0.26, "basis": "消费电子复苏带动多层陶瓷电容器需求回升，行业稼动率上行。"},
            "policy_catalyst": {"score": 70.0, "weight": 0.16, "basis": "国产元器件替代政策列入重点扶持目录。"},
            "company_linkage": {"score": 80.0, "weight": 0.22, "basis": "成分公司覆盖粉体、浆料与成品全链条。"},
        },
        "confidence": 0.78, "review_status": "approved", "status": "recommended",
        "thesis": "MLCC 行业周期触底回升，国产替代与消费电子复苏双轮驱动。",
        "catalyst": "下游终端新机备货季到来，上游涨价函陆续发出。",
        "linkage": "成分公司分别对应粉体材料、电极浆料与成品制造环节。",
        "fundamentals": "行业库存周转天数回落至健康区间，龙头毛利率环比改善。",
        "risks": "终端需求不及预期，涨价传导受阻。",
        "invalidation": "连续两个月稼动率回落且涨价函取消。",
        "watch_indicators": "月度出货量、现货报价、库存周转天数。",
        "wait_condition": None, "risk_reason": None,
        "related": [{"ref_type": "stock", "ref_id": "002484.SZ", "name": "江海股份"}],
        "version": 1, "supersedes_id": None, "created_at": "2026-12-11 17:45:10",
    })
    items.append({
        "id": 102, "kind": "concept", "ref_type": "concept", "ref_id": 512,
        "name": "可控核聚变概念", "score_total": 74.5, "coverage": 0.80,
        "missing_dims": ["capital_attention"],
        "score": {
            "industry_trend": {"score": 88.0, "weight": 0.26, "basis": "聚变实验装置建设进入密集期，配套材料需求长期确定。"},
            "policy_catalyst": {"score": 76.0, "weight": 0.16, "basis": "地方政府设立聚变产业专项基金。"},
        },
        "confidence": 0.66, "review_status": "approved", "status": "recommended",
        "thesis": "可控核聚变从实验走向工程化，配套特种材料先受益。",
        "catalyst": "新一轮实验装置招标公告发布。",
        "linkage": "成分公司提供超导磁体与真空部件配套。",
        "fundamentals": "订单周期长，短期收入贡献有限，以主题催化为主。",
        "risks": "商业化时间表不确定，估值透支远期预期。",
        "invalidation": "实验装置建设计划延期超过一年。",
        "watch_indicators": "招标进度、专项基金落地、主题成交额。",
        "wait_condition": None, "risk_reason": None,
        "related": [],
        "version": 1, "supersedes_id": None, "created_at": "2026-12-11 17:45:10",
    })

    # 推荐行业板块 ×1
    items.append({
        "id": 201, "kind": "sector", "ref_type": "sector", "ref_id": "power_equipment",
        "name": "电力设备行业", "score_total": 71.0, "coverage": 0.90, "missing_dims": [],
        "score": {
            "industry_trend": {"score": 74.0, "weight": 0.26, "basis": "新型电力系统建设带动输配电设备需求。"},
            "company_linkage": {"score": 72.0, "weight": 0.22, "basis": "板块内公司覆盖变压器、开关与储能变流器。"},
        },
        "confidence": 0.71, "review_status": "approved", "status": "recommended",
        "thesis": "电网投资维持高位，特高压与配网改造同步推进。",
        "catalyst": "年度电网投资计划公布，特高压线路核准提速。",
        "linkage": "板块按一次设备、二次设备与储能配套划分。",
        "fundamentals": "订单能见度延伸至次年上半年，应收账款周期稳定。",
        "risks": "原材料铜价波动压缩毛利。",
        "invalidation": "年度电网投资计划同比下滑超过一成。",
        "watch_indicators": "招标金额、中标份额、铜价走势。",
        "wait_condition": None, "risk_reason": None,
        "related": [],
        "version": 1, "supersedes_id": None, "created_at": "2026-12-11 17:45:10",
    })

    # 推荐股票 ×65（>60 触发分块；301 为主证据条目，302 带 missing_dims，其余为占位）
    for i in range(1, STOCK_COUNT + 1):
        sid = 300 + i
        code = f"{600000 + i:06d}.SH"
        if sid == 301:
            items.append({
                "id": sid, "kind": "stock", "ref_type": "stock", "ref_id": code,
                "name": "示例科技", "score_total": 88.0, "coverage": 0.95, "missing_dims": [],
                "score": {
                    "industry_trend": {"score": 90.0, "weight": 0.26, "basis": "处于国产算力产业链核心环节，订单饱满。"},
                    "policy_catalyst": {"score": 78.0, "weight": 0.16, "basis": "列入重点产业链白名单。"},
                    "company_linkage": {"score": 86.0, "weight": 0.22, "basis": "与下游头部服务器厂商签订长期框架协议。"},
                    "price_volume": {"score": 82.0, "weight": 0.14, "basis": "放量突破前期平台，量价配合良好。"},
                    "capital_attention": {"score": 75.0, "weight": 0.08, "basis": "机构调研频次上升。"},
                    "valuation_risk": {"score": 70.0, "weight": 0.14, "basis": "动态估值处于行业中枢偏上，尚未泡沫化。"},
                },
                "confidence": 0.82, "review_status": "approved", "status": "recommended",
                "thesis": "国产算力核心供应商，订单与产能同步扩张，业绩可见度高。",
                "catalyst": "新一代产品量产交付，季度业绩预告超预期。",
                "linkage": "为头部服务器厂商提供核心部件，直接受益算力资本开支。",
                "fundamentals": "在手订单覆盖未来两个季度，经营性现金流改善。",
                "risks": "上游芯片供应受限，客户集中度偏高。",
                "invalidation": "核心客户砍单或新一代产品量产延期一个季度以上。",
                "watch_indicators": "季度订单、产能利用率、机构持仓变化。",
                "wait_condition": None, "risk_reason": None,
                "related": [{"ref_type": "concept", "ref_id": 408, "name": "MLCC概念"}],
                "version": 1, "supersedes_id": None, "created_at": "2026-12-11 17:45:10",
            })
        elif sid == 302:
            items.append({
                "id": sid, "kind": "stock", "ref_type": "stock", "ref_id": code,
                "name": "缺维度示例股", "score_total": 66.0, "coverage": 0.70,
                "missing_dims": ["price_volume", "capital_attention"],
                "score": {
                    "industry_trend": {"score": 72.0, "weight": 0.26, "basis": "行业景气向上，但缺少量价与资金数据。"},
                },
                "confidence": 0.55, "review_status": "pending", "status": "watch",
                "thesis": "行业受益但量价与资金数据缺失，暂列观察。",
                "catalyst": None, "linkage": None, "fundamentals": None,
                "risks": "数据不全，结论可信度有限。",
                "invalidation": "行业景气转弱。", "watch_indicators": "补齐量价数据后复评。",
                "wait_condition": "等待量价与资金数据补齐后复评。", "risk_reason": None, "related": [],
                "version": 1, "supersedes_id": None, "created_at": "2026-12-11 17:45:10",
            })
        else:
            score = round(80.0 - (i - 3) * 0.45, 1)
            items.append({
                "id": sid, "kind": "stock", "ref_type": "stock", "ref_id": code,
                "name": f"测试股票{i:02d}", "score_total": score, "coverage": 0.85,
                "missing_dims": [],
                "score": {
                    "industry_trend": {"score": min(90.0, score + 2), "weight": 0.26, "basis": "行业景气相关，占位条目。"},
                },
                "confidence": 0.60, "review_status": "pending", "status": "watch",
                "thesis": f"测试股票{i:02d}：占位观察条目，用于长列表分块验证。",
                "catalyst": None, "linkage": None, "fundamentals": None,
                "risks": "占位条目，不构成任何参考。",
                "invalidation": None, "watch_indicators": None,
                "wait_condition": "等待量价与资金数据补齐后复评。", "risk_reason": None, "related": [],
                "version": 1, "supersedes_id": None, "created_at": "2026-12-11 17:45:10",
            })

    # 观察名单 ×1（带等待条件）
    items.append({
        "id": 401, "kind": "concept", "ref_type": "concept", "ref_id": "600888.SH",
        "name": "观察示例股", "score_total": 58.0, "coverage": 0.80, "missing_dims": [],
        "score": {
            "industry_trend": {"score": 60.0, "weight": 0.26, "basis": "方向正确但尚未到介入时点。"},
        },
        "confidence": 0.52, "review_status": "pending", "status": "watch",
        "thesis": "基本面改善但价格未确认，列入观察等待信号。",
        "catalyst": None, "linkage": None, "fundamentals": None,
        "risks": "等待期间可能直接踏空。",
        "invalidation": "基本面转弱则移出观察。",
        "watch_indicators": "20 日均线、成交量、季度财报。",
        "wait_condition": "等待放量突破 20 日均线且回踩不破后再介入。",
        "risk_reason": None,
        "related": [],
        "version": 1, "supersedes_id": None, "created_at": "2026-12-11 17:45:10",
    })

    # 风险名单 ×1（带风险原因）
    items.append({
        "id": 501, "kind": "stock", "ref_type": "stock", "ref_id": "300999.SZ",
        "name": "风险示例股", "score_total": 31.0, "coverage": 0.88, "missing_dims": [],
        "score": {
            "valuation_risk": {"score": 28.0, "weight": 0.14, "basis": "商誉占净资产比例过高。"},
        },
        "confidence": 0.74, "review_status": "pending", "status": "risk",
        "thesis": "财务结构脆弱，列入风险名单回避。",
        "catalyst": None, "linkage": None, "fundamentals": "商誉账面余额占净资产六成以上。",
        "risks": "商誉减值可能一次性侵蚀利润。",
        "invalidation": "商誉完成减值且资产负债表修复。",
        "watch_indicators": "年报商誉减值测试结果。",
        "wait_condition": None,
        "risk_reason": "商誉占净资产比例过高，存在大额减值风险，且经营现金流持续为负。",
        "related": [],
        "version": 1, "supersedes_id": None, "created_at": "2026-12-11 17:45:10",
    })

    return items


def build_evidence():
    return [
        {
            "id": 9001, "item_id": 301, "stance": "support",
            "claim": "公司算力订单饱满，产能利用率维持高位",
            "source_id": 6801, "url": "https://example.gov.cn/policy/rising",
            "publisher": "国务院发展研究中心", "publish_date": "2026-12-02",
            "locator": "标题第 1 段", "excerpt": "全国首批昇腾950DT落地大湾区，国产高端算力商业化进程加速，核心供应商订单排至次年二季度。",
            "evidence_level": "fact", "credibility": "A", "review_status": "approved",
            "raw_trace": {"raw_item_id": 1, "title": "国务院关于促进算力产业发展的指导意见",
                          "source_url": "https://example.gov.cn/policy/rising", "fetch_status": "ok",
                          "has_body": True, "body_sha256": "fixture", "char_start": 0, "char_end": 60,
                          "para_index": 1, "note": "已取得正文，可定位到片段"},
        },
        {
            "id": 9002, "item_id": 301, "stance": "support",
            "claim": "券商研报上调公司2027年盈利预测",
            "source_id": 6802, "url": "https://example.com/report/301",
            "publisher": "某证券研究所", "publish_date": "2026-12-05",
            "locator": "title[0:12] / 正文第 3 段",
            "excerpt": "上调2027年归母净利润预测至12.4亿元，维持买入评级，目标价对应35倍动态PE。",
            "evidence_level": "inference", "credibility": "B", "review_status": "approved",
            "raw_trace": {"raw_item_id": 2, "title": "算力产业链跟踪：订单与产能",
                          "source_url": "https://example.com/report/301", "fetch_status": "ok",
                          "has_body": True, "body_sha256": "fixture2", "char_start": 120, "char_end": 220,
                          "para_index": 3, "note": "已取得正文，可定位到片段"},
        },
        {
            "id": 9003, "item_id": 301, "stance": "counter",
            "claim": "当前估值高于行业均值，存在回撤压力",
            "source_id": 6803, "url": None,
            "publisher": "行业观察周刊", "publish_date": "2026-12-08",
            "locator": "PDF 第 3 页",
            "excerpt": "公司动态PE 48倍，高于电力电子行业均值32倍，短期情绪偏热，注意回撤风险。",
            "evidence_level": "inference", "credibility": "B", "review_status": "pending",
        },
        {
            "id": 9004, "item_id": 101, "stance": "support",
            "claim": "MLCC 现货报价连续两周上行",
            "source_id": 6804, "url": "https://example.com/mlcc/quote",
            "publisher": "行业协会价格周报", "publish_date": "2026-12-06",
            "locator": "第 2 节价格表", "excerpt": "通用型MLCC现货均价周环比上涨3.2%，厂商交期拉长至12周。",
            "evidence_level": "fact", "credibility": "A", "review_status": "approved",
        },
        {
            "id": 9005, "item_id": 102, "stance": "support",
            "claim": "传闻聚变装置配套招标将在一月内启动",
            "source_id": 6805, "url": None,
            "publisher": "产业自媒体", "publish_date": "2026-12-09",
            "locator": "社群帖子转述", "excerpt": "据业内人士透露，新一轮配套招标或在一月内启动，未经官方确认。",
            "evidence_level": "rumor", "credibility": "C", "review_status": "pending",
        },
        {
            "id": 9006, "item_id": 201, "stance": "support",
            "claim": "年度电网投资计划同比增长",
            "source_id": 6806, "url": "https://example.com/grid/plan",
            "publisher": "电网公司年度报告", "publish_date": "2026-12-04",
            "locator": "第 1 章第 2 节", "excerpt": "本年度电网固定资产投资计划6200亿元，同比增长6.8%，特高压核准线路4条。",
            "evidence_level": "fact", "credibility": "A", "review_status": "approved",
        },
    ]


def build_tracking():
    return [
        {
            "id": 1, "item_id": 88, "as_of_date": "2026-12-11", "horizon_days": 5,
            "ret_abs": 0.031, "ret_rel": 0.012, "max_drawdown": -0.045,
            "logic_status": "待观察", "fail_reason": None, "data_quality": "A",
            "score_reasonable": "合理", "created_at": "2026-12-11 17:45:10",
        },
        {
            "id": 2, "item_id": 301, "as_of_date": "2026-12-11", "horizon_days": 10,
            "ret_abs": -0.022, "ret_rel": -0.031, "max_drawdown": -0.061,
            "logic_status": "未兑现", "fail_reason": "催化未落地，板块整体回调",
            "data_quality": "B", "score_reasonable": "偏高", "created_at": "2026-12-11 17:45:10",
        },
    ]


def build_docs(empty=False):
    if empty:
        return {
            "format": "v7", "kind": "docs",
            "notes": [], "reports": [],
            "rec": {
                "meta": {
                    "schema": 1, "latest_run_id": 12, "run_date": "2026-12-11",
                    "version": 1, "scoring_version": "v1-draft", "config_hash": "ab12cd34ef56",
                    "weights": {
                        "industry_trend": 0.26, "policy_catalyst": 0.16, "company_linkage": 0.22,
                        "price_volume": 0.14, "capital_attention": 0.08, "valuation_risk": 0.14,
                    },
                    "weights_status": "待用户确认", "data_cutoff": "2026-12-11 15:00",
                    "status": "empty", "empty": True,
                    "empty_reason": "今日全市场无符合评分标准的标的，已跳过推荐。",
                    "counts": {"concept": 0, "sector": 0, "stock": 0, "watch": 0,
                               "risk": 0, "evidence": 0, "tracking": 0},
                    "runs": [
                        {"id": 12, "run_date": "2026-12-11", "version": 1, "status": "empty",
                         "scoring_version": "v1-draft", "items": 0, "created_at": "2026-12-11 17:45:10"},
                    ],
                    "disclaimer": "评分不是上涨概率，不构成投资建议；概念关联不等于公司实际受益。",
                },
                "market_env": None, "trends": [], "items": [], "evidence": [], "tracking": [],
                "data_quality": None,
            },
        }

    items = build_items()

    def _counts(its):
        """按 status 分节计数，与 App 分节口径一致（手写会与真实契约漂移）。"""
        out = {"concept": 0, "sector": 0, "stock": 0, "watch": 0, "risk": 0,
               "evidence": len(build_evidence()), "tracking": len(build_tracking())}
        for x in its:
            if x.get("status") == "recommended":
                out[x.get("kind")] = out.get(x.get("kind"), 0) + 1
            elif x.get("status") in ("watch", "risk"):
                out[x["status"]] += 1
        return out

    return {
        "format": "v7", "kind": "docs",
        "notes": [], "reports": [],
        "rec": {
            "meta": {
                "schema": 1, "latest_run_id": 12, "run_date": "2026-12-11",
                "version": 1, "scoring_version": "v1-draft", "config_hash": "ab12cd34ef56",
                "weights": {
                    "industry_trend": 0.26, "policy_catalyst": 0.16, "company_linkage": 0.22,
                    "price_volume": 0.14, "capital_attention": 0.08, "valuation_risk": 0.14,
                },
                "weights_status": "待用户确认", "data_cutoff": "2026-12-11 15:00",
                "status": "ok", "empty": False, "empty_reason": None,
                "counts": _counts(items),
                "runs": [
                    {"id": 12, "run_date": "2026-12-11", "version": 1, "status": "ok",
                     "scoring_version": "v1-draft", "items": 70, "created_at": "2026-12-11 17:45:10"},
                    {"id": 11, "run_date": "2026-12-10", "version": 1, "status": "ok",
                     "scoring_version": "v1-draft", "items": 64, "created_at": "2026-12-10 17:42:08"},
                ],
                "disclaimer": "评分不是上涨概率，不构成投资建议；概念关联不等于公司实际受益。",
            },
            "market_env": {
                "state": "震荡偏强", "risk_level": "中等", "data_cutoff": "2026-12-11 15:00",
                "basis": [
                    {"label": "上证指数", "value": "3652.71（+0.49%）", "note": "数据源：腾讯行情"},
                    {"label": "深证成指", "value": "11248.30（+0.32%）", "note": "数据源：腾讯行情"},
                ],
                "metrics": {
                    "advancers": 3120, "decliners": 2100, "flat": 362,
                    "limit_up": 45, "limit_down": 3, "amount_yi": 16500.0,
                    "breadth": 0.56, "avg_turnover": 1.8,
                },
            },
            "trends": [
                {
                    "id": 1, "title": "国产算力商业化提速",
                    "source": "国务院政策 / 券商研报 / 产业快讯",
                    "impact_path": "昇腾产业链 → 服务器、光模块与散热需求",
                    "sustainability": "持续性产业变化",
                    "evidence_ids": [9001, 9002],
                },
            ],
            "items": items,
            "evidence": build_evidence(),
            "tracking": build_tracking(),
            "data_quality": {
                "data_range": "2026-12-08 至 2026-12-11 公开披露资料",
                "data_cutoff": "2026-12-11 15:00",
                "missing": ["近 5 日资金流向（数据源未更新）"],
                "anomalies": ["1 篇研报发布时间字段缺失，已按登报日补录"],
                "credibility_distribution": {"A": 4, "B": 2, "C": 1},
                "unverified_sources": ["某自媒体聚变招标传闻，未找到一手出处"],
            },
        },
    }


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    docs_full = build_docs(empty=False)
    docs_empty = build_docs(empty=True)

    kernel = {
        "format": "v7", "kind": "kernel",
        "meta": {
            "schema": 7, "generated_at": "2026-12-11 17:45:10", "hash": "fixturerec0001",
            "counts": {
                "stocks": 0, "concepts": 0, "links": 0,
                "rec_runs": 2, "rec_items": 70, "rec_evidence": 6,
                "rec_tracking": 2, "rec_run_date": "2026-12-11",
                "rec_status": "ok", "rec_empty": False,
            },
        },
    }

    with open(os.path.join(OUT_DIR, "docs.json"), "w", encoding="utf-8") as f:
        json.dump(docs_full, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT_DIR, "kernel.json"), "w", encoding="utf-8") as f:
        json.dump(kernel, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT_DIR, "docs_empty.json"), "w", encoding="utf-8") as f:
        json.dump(docs_empty, f, ensure_ascii=False, indent=1)

    n_items = len(docs_full["rec"]["items"])
    n_ev = len(docs_full["rec"]["evidence"])
    print(f"fixture written to {OUT_DIR}")
    print(f"items={n_items} evidence={n_ev} tracking={len(docs_full['rec']['tracking'])} "
          f"runs={len(docs_full['rec']['meta']['runs'])}")


if __name__ == "__main__":
    main()
