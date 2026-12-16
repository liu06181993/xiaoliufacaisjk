#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 每日单入口。

    python3 tools/opportunity/run_daily.py --date 2026-12-11

一条命令完成：前置自检 → 采集 → 研究 → 评分 → 入库 → 日报 → 历史跟踪 → 导出 → 校验。
性质：
  - 幂等：同一 run_date 已有完成批次时默认跳过，不重复生成、不覆盖历史版本。
  - 无人值守：任何一步失败都打印「已完成到哪一步」并以非零码退出。
  - 只读权重：本脚本不含任何写 config/scoring.json 的路径。
  - 未就绪即停：上游数据没更新就输出原因并 exit 2，绝不用旧数据冒充当日结论。

退出码：0 成功 / 2 未就绪 / 3 运行失败 / 4 幂等跳过（已存在完成批次）
"""
import argparse
import json
import sqlite3
import pathlib
import subprocess
import sys
import time

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT))

from tools.opportunity import build as B          # noqa: E402
from tools.opportunity import config as C         # noqa: E402
from tools.opportunity import db as D             # noqa: E402
from tools.opportunity import ingest as I         # noqa: E402
from tools.opportunity import readiness as RD     # noqa: E402
from tools.opportunity import report as RP        # noqa: E402
from tools.opportunity import research as R       # noqa: E402
from tools.opportunity import scoring as S        # noqa: E402
from tools.opportunity import tracking as T       # noqa: E402

STEPS = []


def step(name):
    STEPS.append(name)
    print("[%s] %s" % (time.strftime("%H:%M:%S"), name), flush=True)


def fail(msg, code=3):
    print("\n失败：%s" % msg, file=sys.stderr)
    print("已完成到第 %d 步：%s" % (len(STEPS), " → ".join(STEPS) or "（无）"), file=sys.stderr)
    raise SystemExit(code)


def _export_trends(trends):
    """趋势落库用的精简结构（证据引用不带原文，避免重复体积）。"""
    out = []
    for i, t in enumerate(trends, 1):
        out.append({"id": i, "cid": t["cid"], "name": t["name"], "title": t["name"],
                    "hits": t["hits"], "source": t["source"],
                    "impact_path": t["impact_path"],
                    "sustainability": t["sustainability"], "span_days": t["span_days"],
                    "kinds": t["kinds"]})
    return out


BASE_ITEMS = ["policy", "announcements", "news", "reports", "opensource", "index_history"]


def run_collect(date, outdir, only=None, codes_file=None, dry=False, no_resume=False):
    script = HERE / "collect.py"
    if not script.exists():
        fail("缺少采集器 tools/opportunity/collect.py，无法采集公开源", 2)
    cmd = [sys.executable, str(script), "--date", date, "--out", str(outdir)]
    if only:
        cmd += ["--only", ",".join(only)]
    if codes_file:
        cmd += ["--codes-file", str(codes_file)]
    if no_resume:
        cmd.append("--no-resume")
    if dry:
        cmd.append("--dry-run")
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
    if p.returncode != 0:
        print(p.stdout[-3000:])
        print(p.stderr[-2000:], file=sys.stderr)
        fail("采集失败（exit=%s）" % p.returncode, 3)
    return p.stdout.strip().splitlines()[-1] if p.stdout.strip() else ""



def _quote_quality_penalty(con, it):
    """关键行情字段单源 → 置信度扣分（策略参数在 config/quality.json，不改 scoring_version）。"""
    try:
        q = json.loads((ROOT / "config" / "quality.json").read_text("utf-8"))
    except Exception:
        return 0.0, ""
    code = it.get("stock_code") or (it.get("ref_id") if it.get("ref_type") == "stock" else None)
    if not code:
        return 0.0, ""
    try:
        r = con.execute("SELECT quality_status FROM quotes_daily WHERE code=? "
                        "ORDER BY date DESC LIMIT 1", (code,)).fetchone()
    except sqlite3.Error:
        return 0.0, ""
    if not r or (r[0] or "") in ("verified", ""):
        return 0.0, ""
    if (r[0] or "") == "single_source":
        return float(q.get("single_source_confidence_pen") or 0.0), "quote_single_source"
    return 0.0, ""

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None,
                    help="研究基准日 YYYY-MM-DD；省略时取北京时间今天")
    ap.add_argument("--db", default=None)
    ap.add_argument("--out", default=None, help="采集输出目录，默认 ingest/research/<date>")
    ap.add_argument("--dry-run", action="store_true", help="只跑研究与评分，不写库、不导出")
    ap.add_argument("--skip-collect", action="store_true", help="复用已有采集结果")
    ap.add_argument("--no-export", action="store_true")
    ap.add_argument("--force-new-version", action="store_true",
                    help="同一天已有完成批次时，仍生成新版本（旧版本保留）")
    a = ap.parse_args()
    if a.date:
        date = a.date
    else:
        try:
            from zoneinfo import ZoneInfo
            import datetime as _dt
            date = _dt.datetime.now(ZoneInfo("Asia/Shanghai")).date().isoformat()
        except Exception:
            import datetime as _dt
            date = _dt.date.today().isoformat()
        print("未指定 --date，按北京时间今天：%s" % date)
    outdir = pathlib.Path(a.out) if a.out else ROOT / "ingest" / "research" / date
    outdir.mkdir(parents=True, exist_ok=True)

    step("读取评分配置（只读）")
    cfg = C.load()
    snapshot = C.weights_snapshot(cfg)
    print("  scoring_version=%s config_hash=%s weights_status=%s"
          % (cfg["scoring_version"], cfg["_hash"], cfg.get("weights_status")))

    step("库结构检查与迁移（schema v15）")
    con = D.connect(a.db)
    changed, bpath = D.migrate(a.db)
    if bpath:
        print("  已备份：%s" % bpath)
    print("  表就绪：%s" % D.tables_ready(con))

    step("评分口径变更检查（防静默改分）")
    _last = con.execute(
        "SELECT version, scoring_version, config_hash FROM rec_runs "
        "ORDER BY id DESC LIMIT 1").fetchone()
    if _last:
        _lv, _lsv, _lh = _last[0], _last[1], _last[2]
        if _lh and _lh != cfg["_hash"]:
            if _lsv == cfg["scoring_version"]:
                # 口径变了却没升版本号：这是最危险的情况，必须硬失败，
                # 否则同一份 scoring_version 下会出现两套打分，历史批次无法解释。
                raise SystemExit(
                    "评分口径静默变更，已中止：\n"
                    "  上一批次 v%s 用的是 scoring_version=%s config_hash=%s\n"
                    "  本次配置是 scoring_version=%s config_hash=%s\n"
                    "config_hash 变了但 scoring_version 没变——同一版本号下出现两套口径。\n"
                    "处理办法：递增 config/scoring.json 的 scoring_version（并在 _readme 写明变更），"
                    "或把配置还原成 %s。" % (_lv, _lsv, _lh, cfg["scoring_version"],
                                            cfg["_hash"], _lh))
            print("  ⚠ 评分口径已变更：v%s 用的是 %s/%s，本次为 %s/%s"
                  % (_lv, _lsv, _lh, cfg["scoring_version"], cfg["_hash"]))
            print("    两版分数不可直接比较；本次批次会在 rec_runs 记录新 config_hash。")
        else:
            print("  口径未变（config_hash %s，与上一批次 v%s 一致）" % (cfg["_hash"], _lv))
    else:
        print("  无历史批次，跳过比对")

    step("前置自检（上游是否更新）")
    checks = RD.check(con, date, cfg)
    ok, msg = RD.summarize(checks)
    print("  " + msg.replace("\n", "\n  "))
    if not ok:
        con.close()
        print("\n未就绪：上游数据未更新到 %s，本次不产出任何推荐。" % date)
        print("已完成到第 %d 步：%s" % (len(STEPS), " → ".join(STEPS)))
        raise SystemExit(2)

    step("幂等检查")
    version, skip_reason = I.next_version(con, date, a.force_new_version)
    if skip_reason:
        print("  " + skip_reason)
        con.close()
        print("\n跳过：%s" % skip_reason)
        raise SystemExit(4)
    print("  本次将生成 v%d" % version)

    step("采集公开源（政策/公告/快讯/研报/开源/指数历史）")
    if a.skip_collect and (outdir / "policy.json").exists():
        print("  复用已有采集结果：%s" % outdir)
    else:
        # 公司概况不在这一步抓：需要先有候选代码，否则会写出空 {} 并被 resume 跳过
        tail = run_collect(date, outdir, only=BASE_ITEMS, dry=a.dry_run)
        print("  " + (tail or "采集完成"))
    collected = R.load_collected(outdir)

    step("步骤1 市场环境")
    env = R.market_env(con, date, collected)
    print("  状态=%s 风险=%s 广度=%s 成交额=%s亿" % (
        env["state"], env["risk_level"], env["metrics"].get("breadth"),
        env["metrics"].get("amount_yi")))

    step("步骤2 扫描政策/公告/研报/快讯/事件/开源")
    hits, terms = R.scan(con, date, collected, cfg)
    terms_by_cid = {}
    for cid, term, kind in terms:
        terms_by_cid.setdefault(cid, []).append(term)
    print("  命中概念 %d 个" % len(hits))

    step("步骤3 产业趋势判定")
    trends = R.trends(con, hits, date)
    for t in trends:
        print("  - %s：命中 %d，%s" % (t["name"], t["hits"], t["sustainability"]))

    step("步骤4/5 候选标的与业务关联")
    quotes = R.quote_map(con, date)
    pe_vals = R.pe_sorted(quotes)
    lhb = R.lhb_recent(con, date, cfg["data_windows"]["lhb_days"])
    rep_primary = R.report_primary_counts(con, date, 90)   # 公司关联维度：90 天覆盖
    rep_primary_30 = R.report_primary_counts(con, date, int(cfg["data_windows"]["report_days"]))
    cname = {c["id"]: c["name"] for c in con.execute("SELECT id,name FROM concepts")}
    # v9.7：财务指标整批取一次（公告日≤数据截止日的最新一期），概念/板块/个股共用
    fin = R.fin_latest(con, date)
    print("  财务指标：%d 只股票有可用数据（公告日 ≤ %s）" % (len(fin), date))
    concept_items = B.build_concept_items(con, date, cfg, hits, trends, quotes, pe_vals, lhb,
                                          cname, fin)
    print("  概念/板块候选 %d 条" % len(concept_items))

    codes = []
    for it in concept_items[:6]:
        for r in it.get("related") or []:
            if r["ref_type"] == "stock" and r["ref_id"] not in codes:
                codes.append(r["ref_id"])
    codes = codes[:int(cfg["limits"]["max_company_profile_fetch"])]
    codes_file = outdir / "candidate_codes.txt"
    codes_file.write_text("\n".join(c[:6] for c in codes), "utf-8")
    step("步骤5 抓取候选公司概况（东财 F10，限速）")
    if codes and not a.dry_run:
        # 概况必须重抓：主采集阶段留下的空 {} 会被 collect 的断点续跑判为「已完成」而跳过
        stale = outdir / "company_profile.json"
        if stale.exists():
            try:
                if not json.loads(stale.read_text("utf-8")):
                    stale.unlink()
            except Exception:
                stale.unlink()
        run_collect(date, outdir, only=["company_profile"], codes_file=codes_file,
                    no_resume=True)
        collected = R.load_collected(outdir)
    profiles = collected.get("company_profile") or {}
    print("  候选 %d 只，已取概况 %d 只" % (len(codes), len(profiles)))

    stock_items = B.build_stock_items(con, date, cfg, concept_items, quotes, pe_vals, lhb,
                                      rep_primary, profiles, hits, terms_by_cid, rep_primary_30, fin)
    print("  个股候选 %d 条" % len(stock_items))

    # ---- 行业板块（v9.7 新增）：数据来自 industries / stock_industries，四表为空时整段跳过，
    #      不影响原有的概念/个股流程。
    sector_items = []
    ind_meta = {}
    try:
        ind_meta = {r["id"]: dict(r) for r in con.execute(
            "SELECT id,name,parent_id,level,code FROM industries")}
    except Exception:
        ind_meta = {}
    if ind_meta:
        code2iids, name2iids = {}, {}
        for r in con.execute("SELECT code,iid FROM stock_industries"):
            code2iids.setdefault(str(r["code"])[:6], set()).add(r["iid"])
        for iid, m in ind_meta.items():
            name2iids.setdefault(m["name"], set()).add(iid)
        # 成分股简称 → 行业：政策/快讯没有股票代码，只能靠标题点名
        stock_name2iids = {}
        for r in con.execute(
                "SELECT si.code, si.iid, s.name FROM stock_industries si "
                "JOIN stocks s ON s.code=si.code WHERE s.name IS NOT NULL"):
            nm = (r["name"] or "").strip()
            if len(nm) >= 3:
                stock_name2iids.setdefault(nm, set()).add(r["iid"])
        name2iids["__stocks__"] = stock_name2iids
        ind_hits = R.scan_industries(con, date, collected, cfg, ind_meta, code2iids, name2iids)
        sector_items = B.build_sector_items(con, date, cfg, ind_hits, quotes, pe_vals, lhb, fin)
        print("  行业板块候选 %d 条（行业 %d 个，命中行业 %d 个）" % (
            len(sector_items), len(ind_meta), len(ind_hits)))
    else:
        print("  行业板块跳过：industries 表为空（需先补行业分类）")

    step("步骤6/7 评分、门槛与反向验证")
    items = concept_items + sector_items + stock_items
    # 本批量价数据的最新截止日：用来判断「某条特别旧」还是「整批管道都落后一天」
    _as_of = [(it["_metrics"].get("price") or {}).get("as_of") for it in items]
    _as_of = [x for x in _as_of if x]
    batch_as_of = max(_as_of) if _as_of else date
    for it in items:
        flags = set()
        if it["missing_dims"]:
            flags.add("missing_dim")
        if not it["evidence_counter"]:
            flags.add("no_counter")
        sup = it["evidence_support"]
        if sup and all(e.get("evidence_level") == "rumor" for e in sup):
            flags.add("rumor_only")
        if any(e.get("credibility") == "C" for e in sup):
            flags.add("low_credibility")
        # stale_data 只罚「比同批其他条目更旧」的条目：bar_cache 整体落后一天属于管道滞后，
        # 26 条一律扣 0.10 只是噪声，改到数据质量报告的「行情时效」里说清。
        if it["_metrics"].get("price") and it["_metrics"]["price"]["as_of"] != batch_as_of:
            flags.add("stale_data")
        # v3：反向证据进总分（A/B 级每条 −3.0、封顶 −12.0）+ 置信度同步扣（封顶 −16%、下限 20%）
        S.apply_counter_penalty(cfg, it)
        _cp = cfg.get("counter_penalty") or {}
        if it.get("counter_penalty", {}).get("ignored_low_cred"):
            flags.add("counter_low_cred")      # C/D 级反方证据：只留痕，不扣分
        _pen = it.pop("_counter_conf_delta", 0.0)
        # 行情质量：关键字段只有单源（未做独立双源核验）→ 按 config/quality.json 扣置信度并留 flag；
        # 单源永远不算 verified，也不改写 quotes_daily.verified（schema 16 的五态在 quote_quality 里）
        _qpen, _qflag = _quote_quality_penalty(con, it)
        if _qpen:
            _pen += _qpen
            flags.add(_qflag)
        it["confidence"] = S.confidence(cfg, it["coverage"], flags,
                                        extra_pen=_pen,
                                        floor=_cp.get("confidence_floor"))
        gfails = S.gates(cfg, it)
        rflags = S.risk_flags(cfg, it)
        status, review, reason = S.classify(cfg, it, gfails, rflags)
        it["status"] = status
        it["review_status"] = review
        if status == "watch":
            it["wait_condition"] = reason or "等待门槛条件满足"
        if status == "recommended" and review == "pending":
            # 进推荐桶但没自动 approved：原因挂到 wait_condition，详情页显示「待人工复核」
            it["wait_condition"] = reason or "待人工复核"
        if status == "risk":
            it["risk_reason"] = reason
        it["_gate_fails"] = gfails
        it["_risk_flags"] = rflags

    lim = cfg["limits"]
    buckets = {"recommended": {"concept": [], "sector": [], "stock": []},
               "watch": [], "risk": [], "rejected": []}
    for it in items:
        if it["status"] == "recommended":
            buckets["recommended"].setdefault(it["kind"], []).append(it)
        else:
            buckets[it["status"]].append(it)
    final = []
    final += buckets["recommended"].get("concept", [])[:int(lim["max_concepts"])]
    final += buckets["recommended"].get("sector", [])[:int(lim["max_sectors"])]
    final += buckets["recommended"].get("stock", [])[:int(lim["max_stocks"])]
    final += sorted(buckets["watch"], key=lambda x: -(x["score_total"] or 0))[:int(lim["max_watch"])]
    final += sorted(buckets["risk"], key=lambda x: -(x["score_total"] or 0))[:int(lim["max_risk"])]
    truncated = sum(max(0, len(v) - int(lim["max_" + k])) for k, v in
                    (("concepts", buckets["recommended"].get("concept", [])),
                     ("sectors", buckets["recommended"].get("sector", [])),
                     ("stocks", buckets["recommended"].get("stock", []))))
    truncated += max(0, len(buckets["watch"]) - int(lim["max_watch"]))
    truncated += max(0, len(buckets["risk"]) - int(lim["max_risk"]))
    print("  推荐 %d（概念 %d / 板块 %d / 个股 %d）· 观察 %d · 风险 %d · 淘汰 %d" % (
        len([i for i in final if i["status"] == "recommended"]),
        len([i for i in final if i["kind"] == "concept" and i["status"] == "recommended"]),
        len([i for i in final if i["kind"] == "sector" and i["status"] == "recommended"]),
        len([i for i in final if i["kind"] == "stock" and i["status"] == "recommended"]),
        len([i for i in final if i["status"] == "watch"]),
        len([i for i in final if i["status"] == "risk"]),
        len(buckets["rejected"])))

    step("步骤8 数据质量报告")
    # ---- 证据可信度：按条计数，并把「没有原文链接」的条数单独报出来（用户要判断能不能点开核）
    cred = {}
    no_url = 0
    for it in final:
        for e in it["evidence_support"] + it["evidence_counter"]:
            k = e.get("credibility", "B")
            cred[k] = cred.get(k, 0) + 1
            if not e.get("url"):
                no_url += 1

    # ---- 行情时效：评分里的量价来自 bar_cache（日线缓存），quotes_daily/index_daily 是当日快照
    def _one(sql, args=()):
        r = con.execute(sql, args).fetchone()
        return r[0] if r else None

    quotes_date = _one("SELECT MAX(date) FROM quotes_daily")
    index_date = _one("SELECT MAX(date) FROM index_daily")
    bar_dates = {}
    for it in final:
        d = (it["_metrics"].get("price") or {}).get("as_of")
        if d:
            bar_dates[d] = bar_dates.get(d, 0) + 1

    # ---- 各节上限与实际入选：取代原先那个无法复现的「超限截断 N 条」标量
    section_caps = []
    for label, got, cap in (
            ("推荐概念", len(buckets["recommended"].get("concept", [])), int(lim["max_concepts"])),
            ("推荐行业板块", len(buckets["recommended"].get("sector", [])), int(lim["max_sectors"])),
            ("推荐股票", len(buckets["recommended"].get("stock", [])), int(lim["max_stocks"])),
            ("观察名单", len(buckets["watch"]), int(lim["max_watch"])),
            ("风险名单", len(buckets["risk"]), int(lim["max_risk"]))):
        if got > cap:
            section_caps.append({"section": label, "cap": cap, "kept": cap, "dropped": got - cap})

    # ---- 缺失维度：只报「哪些条目缺、缺几条」，不再写成整批全局缺失
    scope = {}
    for it in final:
        for d in it["missing_dims"]:
            scope.setdefault(d, []).append(it["name"])
    missing_dims_scope = [{"dim": d, "count": len(v), "names": v[:8]}
                          for d, v in sorted(scope.items())]

    sample = {
        "quotes": _one("SELECT COUNT(*) FROM quotes_daily WHERE date=?", (quotes_date,)) if quotes_date else None,
        "reports": _one("SELECT COUNT(*) FROM reports"),
        "events": _one("SELECT COUNT(*) FROM events"),
        "notes": _one("SELECT COUNT(*) FROM notes"),
    }
    freshness = {
        "reports_latest": _one("SELECT MAX(date) FROM reports"),
        # schema v14 的 notes/events 没有 published_at / event_date，按实际字段取（v9.7 修正）
        "notes_latest": _one("SELECT MAX(COALESCE(date, created_at)) FROM notes"),
        "events_latest": _one("SELECT MAX(COALESCE(date, created_at)) FROM events"),
    }

    # v9.7（审计 D11/D12）：采集源自身的「最后一篇是什么时候」必须让用户看见，
    # 否则「政策命中 3 条」会被误读成「今天有 3 条政策」。
    def _latest(rows, *keys):
        vals = []
        for r in rows or []:
            for k in keys:
                v = r.get(k)
                if v:
                    vals.append(str(v)[:10])
                    break
        return max(vals) if vals else None

    _src = (("政策（发改委/国务院）", _latest(collected.get("policy"),
                                             "publish_date", "pub_date", "date")),
            ("巨潮公告", _latest(collected.get("announcements"), "publish_date", "ann_date", "date")),
            ("产业快讯", _latest(collected.get("news"), "publish_date", "pub_time", "date")))
    source_freshness, _old_src = [], []
    for name, latest in _src:
        if not latest:
            source_freshness.append({"source": name, "latest": None, "lag_days": None})
            _old_src.append("%s 本轮未采到内容" % name)
            continue
        try:
            import datetime as _dt2
            lag = (_dt2.date.fromisoformat(date) - _dt2.date.fromisoformat(latest)).days
        except Exception:
            lag = None
        source_freshness.append({"source": name, "latest": latest, "lag_days": lag})
        if lag is not None and lag >= 2:
            _old_src.append("%s 最新一条为 %s（滞后 %d 天，源站尚未更新，非采集失败）" % (name, latest, lag))
    freshness["sources"] = source_freshness

    # ---- v9.7 新增数据源的覆盖情况：财务指标 / 股息率 / 行业分类 / 主营构成 / PE 清洗
    def _cnt(sql, args=()):
        try:
            r = con.execute(sql, args).fetchone()
            return r[0] if r else 0
        except Exception:
            return 0

    n_fin = _cnt("SELECT COUNT(*) FROM financials")
    n_fin_code = _cnt("SELECT COUNT(DISTINCT code) FROM financials WHERE disclose_date<=?", (date,))
    n_ind = _cnt("SELECT COUNT(*) FROM industries")
    n_si = _cnt("SELECT COUNT(DISTINCT code) FROM stock_industries")
    n_cb = _cnt("SELECT COUNT(DISTINCT code) FROM company_business")
    n_dy = _cnt("SELECT COUNT(*) FROM quotes_daily WHERE date=? AND dividend_yield IS NOT NULL",
                (quotes_date,)) if quotes_date else 0
    n_q = _cnt("SELECT COUNT(*) FROM quotes_daily WHERE date=?", (quotes_date,)) if quotes_date else 0
    n_loss = _cnt("SELECT COUNT(*) FROM quotes_daily WHERE date=? AND pe_flag='loss'",
                  (quotes_date,)) if quotes_date else 0
    n_outl = _cnt("SELECT COUNT(*) FROM quotes_daily WHERE date=? AND pe_flag='outlier'",
                  (quotes_date,)) if quotes_date else 0
    supp = {
        "financials_rows": n_fin, "financials_stocks": n_fin_code,
        "industries": n_ind, "stock_industries_stocks": n_si,
        "company_business_stocks": n_cb,
        "quotes": n_q, "dividend_yield_covered": n_dy,
        "pe_loss": n_loss, "pe_outlier": n_outl,
    }

    dq_missing = ([("采集缺失文件：%s" % "、".join(collected.get("_missing") or []))]
                  if collected.get("_missing") else [])
    empties = [name for name, sql in (
        ("financials", "SELECT COUNT(*) FROM financials"),
        ("industries", "SELECT COUNT(*) FROM industries"),
        ("company_business", "SELECT COUNT(*) FROM company_business"),
        ("lhb", "SELECT COUNT(*) FROM lhb")) if not (_one(sql) or 0)]
    if empties:
        dq_missing.append("结构化数据缺失：%s 表为空（行业景气度/盈利、主营构成、龙虎榜因此用不上）"
                          % "、".join(empties))
    dq_missing.append("研报正文不可得（列表接口无摘要、详情页需 JS 渲染、PDF 直链为少量字节空壳），"
                      "研报只到标题级")
    if not n_fin:
        dq_missing.append("financials 表为空：ROE / 毛利率 / 同比 / 现金流质量 / 资产负债率 "
                          "五个子指标全部记为缺失，估值与风险维度只剩 PE/PB/ST/过热")
    elif n_fin_code < n_q:
        dq_missing.append("financials 仅覆盖 %d / %d 只有行情的股票：其余标的的财务子指标记为缺失"
                          "（公告日晚于数据截止日或未披露），不做估算" % (n_fin_code, n_q))
    if not n_dy:
        dq_missing.append("股息率(dividend_yield) %d / %d 只为空：估值维度的股息率子指标全部记为缺失"
                          % (n_dy, n_q))
    if not n_ind or not n_si:
        dq_missing.append("industries / stock_industries 为空：行业板块维度无法计算，"
                          "「推荐行业板块」本轮不出条目")
    elif sector_items:
        # 行业维度已经能算了，但没出推荐时必须说清卡在哪，不能只留一个空节
        _srec = [i for i in sector_items if i["status"] == "recommended"]
        _sgate = [i for i in sector_items if not i.get("_gate_fails")]
        _n_ev0 = len([i for i in sector_items if not i["evidence_support"]])
        if not _srec:
            _best = max(_sgate, key=lambda x: -(x["score_total"] or 0)) if _sgate else None
            _n_ev0 = len([i for i in sector_items if not i["evidence_support"]])
            dq_missing.append(
                "行业板块已可计算（候选 %d 个，过门槛 %d 个），但本轮无推荐：%s。"
                "行业层面证据偏薄——研报只覆盖 %d 个行业、实质性公告 %d 个、政策 %d 个；"
                "例行公告（担保/董事会决议/变更会计师等）已剔除，不充当支持证据"
                % (len(sector_items), len(_sgate),
                   ("最高分 %s %.1f 未达推荐线 %.0f" % (
                       _best["name"], _best["score_total"], float(cfg["bands"]["recommend_min_score"]))
                    if _best else "无行业通过门槛"),
                   len([1 for b in ind_hits.values() if b["reports"]]),
                   len([1 for b in ind_hits.values() if b["ann"]]),
                   len([1 for b in ind_hits.values() if b["policy"]])))
        _gap = con.execute(
            "SELECT node_name FROM industry_index_map WHERE index_code IS NULL "
            "ORDER BY node_name").fetchall()
        if _gap:
            dq_missing.append(
                "缺少真实行业指数的行业 %d 个，本轮不参与板块推荐（申万/同花顺两源均无对应指数，"
                "已按口径留空，不用合成指数凑数）：%s"
                % (len(_gap), "、".join(r[0] for r in _gap)))
        _lv3 = con.execute("SELECT COUNT(*) FROM industries WHERE level=3").fetchone()[0]
        if not _lv3:
            dq_missing.append(
                "行业分类为申万两级（L1 %d / L2 %d），无三级——已按口径不建 level=3 节点；"
                "后续拿到权威三级名称与父子关系再以新增节点方式扩展，不回退两级结构"
                % (con.execute("SELECT COUNT(*) FROM industries WHERE level=1").fetchone()[0],
                   con.execute("SELECT COUNT(*) FROM industries WHERE level=2").fetchone()[0]))
        if _n_ev0:
            dq_missing.append("行业板块中 %d 个候选没有任何支持证据（只有行情与成分股名单）" % _n_ev0)
    if not n_cb:
        dq_missing.append("company_business 为空：主营构成无法核对，"
                          "「主营构成命中」退化为仅经营范围命中（60 分）")

    dq_anomalies = []
    if n_loss or n_outl:
        dq_anomalies.append(
            "估值清洗：亏损 %d 只的 pe_ttm 已置 NULL（原值保留在 pe_ttm_raw，靠 pe_flag='loss' "
            "保留亏损信号）；PE>300 的 %d 只标 pe_flag='outlier'，保留展示值但不参与分位打分"
            % (n_loss, n_outl))
    if n_fin:
        dq_anomalies.append(
            "财务指标只取「公告日 ≤ %s」的最新一期（防未来函数）；营收/净利同比为同口径累计同比，"
            "ROE/毛利率/资产负债率未做行业中性化，跨行业不可直接横比" % date)
    if bar_dates and quotes_date:
        latest_bars = sorted(bar_dates)[-1]
        if latest_bars != quotes_date:
            dq_anomalies.append(
                "量价缓存（bar_cache）最新 %s，行情快照 %s：20 日涨幅/回撤/波动率/板块趋势按缓存计算，"
                "落后 1 个交易日；当日成交额、换手、估值分位用的是 %s 快照"
                % (latest_bars, quotes_date, quotes_date))

    dq_anomalies.extend(_old_src)

    dq = {
        "scope": "库内 stocks/concepts/stock_concepts/quotes_daily/index_daily/reports/"
                 "report_concepts/report_forecasts/events/notes + 当日采集的政策/公告/快讯/研报/开源/指数历史",
        "cutoff": env.get("data_cutoff"),
        # 数据时效与样本量：用户判断「这份结论有多新、覆盖多广」的第一手信息
        "as_of": {"quotes": quotes_date, "index": index_date, "bars": bar_dates},
        "sample": sample,
        "supplement": supp,
        "freshness": freshness,
        "missing": dq_missing,
        "anomalies": dq_anomalies,
        "section_caps": section_caps,
        # credibility 保留人话字符串给日报用；credibility_detail 给 App 分行展示
        "credibility": "、".join("%s 级 %d 条" % (k, v) for k, v in sorted(cred.items())) or "无",
        "credibility_detail": {"grades": dict(sorted(cred.items())), "no_url": no_url},
        "missing_dims_scope": missing_dims_scope,
        "unverified": ["GitHub 开源项目仅作技术进展参考，不构成盈利依据",
                       "未取得 url 的公告与快讯仅保留标题级证据（本轮 %d 条无链接）" % no_url,
                       "公司主营构成来自东财 F10 公开页，未经年报逐项核对"],
        "known_gaps": ["研报—概念/股票关联停在标题级 + 个股反推（用户已决策不接 PDF 正文）",
                       "概念词表不扩充（用户已决策），标题无命中的研报保持「关联不足」",
                       "行业板块维度数据不足，本轮不强行推荐",
                       "公告与快讯按「当日单次采集」口径统计（配置窗口分别为 3 天 / 7 天，历史未回补）",
                       "指数历史（index_history）为 T-1 收盘，指数趋势判定落后 1 个交易日"],
        "limits": {"max_concepts": lim["max_concepts"], "max_sectors": lim["max_sectors"],
                   "max_stocks": lim["max_stocks"], "max_watch": lim["max_watch"],
                   "max_risk": lim["max_risk"]},
    }
    print("  缺失项 %d / 异常项 %d / 证据可信度 %s（无链接 %d）" % (
        len(dq["missing"]), len(dq["anomalies"]), dq["credibility"], no_url))

    step("步骤9 入库（batches + changelog，不可变）")
    if a.dry_run:
        print("  --dry-run：跳过写库")
        run_id = None
        batch_id = None
    else:
        batch_id = D.new_batch(con, date,
                               "机会推荐 v%d（scoring %s）" % (version, cfg["scoring_version"]),
                               counts={"items": len(final), "trends": len(trends)})
        empty = not any(i["status"] == "recommended" for i in final)
        run_id = I.write_run(con, date, version, cfg, snapshot, env, dq,
                             status="ok", summary=("今日暂无符合标准的推荐" if empty else
                                                   "推荐 %d 条" % len([i for i in final if i["status"] == "recommended"])),
                             batch_id=batch_id, trends=_export_trends(trends))
        written = I.write_items(con, run_id, date, final, batch_id)
        I.write_probes(con, collected.get("_probe") or [], batch_id)
        con.commit()
        print("  run_id=%s batch_id=%s 条目 %d 条，证据 %d 条" % (
            run_id, batch_id, len(final), sum(written.values())))

    step("步骤10 生成八节日报")
    run_meta = {"run_date": date, "version": version,
                "data_cutoff": env.get("data_cutoff"),
                "created_at": D.now()}
    text = RP.render(run_meta, cfg, env, trends, final, dq)
    if not a.dry_run:
        p = RP.write(date, version, text)
        print("  已落盘：%s（%d 字符）" % (p, len(text)))
    else:
        print("  --dry-run：日报未落盘（%d 字符）" % len(text))

    step("步骤11 历史跟踪")
    if a.dry_run:
        print("  --dry-run：跳过")
        tracking_rows = []
    else:
        n, tracking_rows = T.update(con, date, collected, batch_id)
        con.commit()
        print("  新增跟踪行 %d" % n)

    step("步骤12 导出与校验")
    if a.dry_run or a.no_export:
        print("  跳过导出")
    else:
        p = subprocess.run([sys.executable, str(ROOT / "tools" / "export_mobile.py")],
                           capture_output=True, text=True, timeout=1800)
        if p.returncode != 0:
            print(p.stdout[-2000:])
            print(p.stderr[-2000:], file=sys.stderr)
            fail("导出失败（exit=%s）" % p.returncode, 3)
        print("  " + "\n  ".join(p.stdout.strip().splitlines()[-6:]))
        docs = json.loads((ROOT / "sync" / "mobile" / "docs.json").read_text("utf-8"))
        kern = json.loads((ROOT / "sync" / "mobile" / "kernel.json").read_text("utf-8"))
        if "rec" not in docs:
            fail("导出包缺少 rec 键", 3)
        cnt = kern["meta"]["counts"]
        print("  校验：docs.rec 存在；kernel counts rec_items=%s rec_run_date=%s rec_status=%s" % (
            cnt.get("rec_items"), cnt.get("rec_run_date"), cnt.get("rec_status")))
        # 本地包自检：docs 长度必须等于 kernel 声明的 docs_size，分片必须 47 片且都有文件
        import gzip as _gz
        dtext = _gz.open(ROOT / "sync" / "mobile" / "upload" / "docs.json.gz", "rt",
                         encoding="utf-8").read()
        want = kern["meta"].get("docs_size")
        got = len(dtext.encode("utf-16-le")) // 2
        if want and got != want:
            fail("本地 docs 长度 %d ≠ kernel.docs_size %d（App 会判「资料正文包不完整」）"
                 % (got, want), 3)
        shard_files = sorted((ROOT / "sync" / "mobile" / "upload" / "shards").glob("s*.json.gz"))
        if len(shard_files) != 47:
            fail("本地分片 %d 个 ≠ 47" % len(shard_files), 3)
        print("  本地包自检通过：docs %d 字符 = docs_size，分片 %d/47" % (got, len(shard_files)))
        print("  ！发布必须走 tools/publish_package.py（先 precheck docs+47 片，"
              "再 finalize 回填，最后 postcheck 真实拉取）；只传 kernel 会造成 docs 为空的残缺包。")

    con.close()
    empty = not any(i["status"] == "recommended" for i in final)
    print("\n完成：%s v%d —— %s" % (
        date, version,
        "今日暂无符合标准的推荐" if empty else
        "推荐 %d 条（概念 %d / 板块 %d / 个股 %d），观察 %d，风险 %d" % (
            len([i for i in final if i["status"] == "recommended"]),
            len([i for i in final if i["kind"] == "concept" and i["status"] == "recommended"]),
            len([i for i in final if i["kind"] == "sector" and i["status"] == "recommended"]),
            len([i for i in final if i["kind"] == "stock" and i["status"] == "recommended"]),
            len([i for i in final if i["status"] == "watch"]),
            len([i for i in final if i["status"] == "risk"]))))
    print("下一步（需联网上传）：把 sync/mobile/upload/ 下的 kernel/docs/47 片上传拿到 URL，"
          "再执行 python3 tools/inject_shards.py <urls.json> <docs_url> && "
          "python3 tools/export_offline_pack.py")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
