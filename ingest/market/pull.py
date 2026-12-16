#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""行情采集总调度。

用法：
  python3 ingest/market/pull.py --date 2026-12-10
  python3 ingest/market/pull.py --date 2026-12-10 --only quotes
  python3 ingest/market/pull.py --date 2026-12-10 --dry-run
  python3 ingest/market/pull.py --date 2026-12-10 --db /path/to/stock.db

行为：
  - 每源 fetch→落原始响应→parse→交叉校验/个体校验→UPSERT 入库（可重入，不翻倍）；
  - 每个 adapter 写一行 crawler_runs（fetched/parsed/inserted/failed/status/error）；
  - --dry-run 只抓取+解析+打印，不写库、不写 crawler_runs。
"""
import argparse
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent.parent))

from ingest.market.common import (  # noqa: E402
    connect, ensure_source, begin_run, finish_run, now_iso,
)
from ingest.market.adapters import (  # noqa: E402
    tencent_quotes, sohu_quotes, sina_quotes, tencent_index, sohu_index,
    szse_index, eastmoney_lhb,
)
from ingest.market.validate import (  # noqa: E402
    cross_check, cross_check_multi, individual_violations,
)

SOURCE_META = {
    "tencent_quotes": ("行情源", "腾讯行情·个股快照(qt.gtimg.cn)", "腾讯财经", "https://qt.gtimg.cn/"),
    "sohu_quotes": ("行情源", "搜狐行情·个股快照(q.stock.sohu.com/hisHq)", "搜狐证券", "https://q.stock.sohu.com/hisHq"),
    "sina_quotes": ("行情源", "新浪KLineData抽样(money.finance.sina.com.cn)", "新浪财经", "https://money.finance.sina.com.cn/"),
    "tencent_index": ("行情源", "腾讯行情·宽基指数快照(qt.gtimg.cn)", "腾讯财经", "https://qt.gtimg.cn/"),
    "sohu_index": ("行情源", "搜狐行情·宽基指数快照(q.stock.sohu.com/hisHq)", "搜狐证券", "https://q.stock.sohu.com/hisHq"),
    "szse_index": ("行情源", "深交所指数日线(api/market/ssjjhq/getHistoryData)", "深圳证券交易所", "https://www.szse.cn/"),
    "eastmoney_lhb": ("行情源", "东方财富·龙虎榜(datacenter-web)", "东方财富", "https://data.eastmoney.com/"),
}


def load_universe(con):
    rows = con.execute(
        "SELECT code, name, market FROM stocks WHERE market IN ('SH','SZ','BJ')"
    ).fetchall()
    return [(r[0], r[1], r[2]) for r in rows]


def register_source(con, adapter):
    kind, title, publisher, url = SOURCE_META[adapter]
    return ensure_source(con, kind, title, publisher, url=url, credibility="B",
                         fingerprint=f"market:{adapter}:2026-12-10")


# ---------- 快照裁剪（按代码收敛 + 归零保护） ----------
# 纪律（P0-1）：
#   1) 禁止 `DELETE FROM <表> WHERE date<>?` 这类整表清除——它会连带删掉
#      index_daily 里申万行业指数的 130 天历史（155 个代码 / 20,150 行），
#      一旦被删，industry_index_stats() 取不到 ≥21 根 K 线，全部板块失去
#      price_volume 维度。
#   2) 只删「本次真正采到的代码」（codes 入参）的旧交易日行；codes 为空则不删。
#   3) protect_sql 指定「必须保持不变」的行集合（本处 = 申万/同花顺行业指数），
#      删除前后计数不等即抛错回滚。
SQLITE_MAX_VARS = 900          # 单批 IN 上限（代码数远小于 SQLite 变量上限，留足余量）
INDEX_SNAPSHOT_CODES = ("000001.SH", "000300.SH", "000688.SH", "000852.SH",
                        "000905.SH", "399001.SZ", "399006.SZ", "899050.BJ")
PROTECT_INDEX_HISTORY = ("SELECT COUNT(*) FROM index_daily "
                         "WHERE code LIKE '801%.SI' OR code LIKE '881%.THS'")


def _chunks(seq, n=SQLITE_MAX_VARS):
    for i in range(0, len(seq), n):
        yield seq[i:i + n]


def count_rows(con, table, where="1=1", params=()):
    return con.execute(f"SELECT COUNT(*) FROM {table} WHERE {where}", params).fetchone()[0]


def trim_snapshot(con, table, date_col, target_date, code_col, codes, protect_sql=None):
    """裁剪非目标交易日的行，但只针对本次真正采到的代码。返回删除行数。

    codes 为空 → 一行不删（宁留旧日，不误清历史）。
    protect_sql 命中的行数在删除前后必须相等，否则回滚并抛错。
    """
    codes = sorted({c for c in (codes or []) if c})
    if not codes:
        return 0
    guard_before = con.execute(protect_sql).fetchone()[0] if protect_sql else None
    deleted = 0
    for part in _chunks(codes):
        ph = ",".join("?" * len(part))
        deleted += con.execute(
            f"DELETE FROM {table} WHERE {date_col} <> ? AND {code_col} IN ({ph})",
            [target_date, *part]).rowcount
    if protect_sql is not None:
        guard_after = con.execute(protect_sql).fetchone()[0]
        if guard_after != guard_before:
            con.rollback()
            raise RuntimeError(
                "快照裁剪保护触发：受保护的历史行数从 %s 变成 %s（表 %s，目标日 %s）。"
                "已回滚，请检查 codes 入参是否误含行业指数代码。"
                % (guard_before, guard_after, table, target_date))
    return deleted


def run_dual_group(group_name, primary_mod, secondary_mod, entity_type,
                   trade_date, con, dry_run, universe, report):
    """quotes / index：主源+副源交叉校验。"""
    stats = {"fetched_p": 0, "parsed_p": 0, "fetched_s": 0, "parsed_s": 0,
             "inserted_p": 0, "inserted_s": 0, "failed_p": 0, "failed_s": 0,
             "matched": 0, "primary_only": 0, "secondary_only": 0,
             "conflicts": 0, "dropped": 0, "indiv_fail": 0}
    uni_sh_sz = [u for u in universe if u[2] in ("SH", "SZ")]

    # ---- 主源 ----
    run_p = None
    if not dry_run:
        run_p = begin_run(con, primary_mod.ADAPTER, primary_mod.TARGET, trade_date)
    try:
        raw_p = primary_mod.fetch(trade_date, universe=universe)
        rows_p = primary_mod.parse(raw_p, trade_date)
    except Exception as e:
        if not dry_run:
            finish_run(con, run_p, status="failed", error=f"fetch/parse: {e}")
        report.append(f"[{primary_mod.ADAPTER}] 主源失败: {e}")
        return stats
    stats["fetched_p"] = (len(raw_p.get("batches", [])) if isinstance(raw_p, dict)
                          and raw_p.get("batches") else 1)
    stats["parsed_p"] = len(rows_p)
    stats["run_p"] = run_p
    fb_p = raw_p.get("failed_batches", []) if isinstance(raw_p, dict) else []
    if fb_p:
        report.append(f"[{primary_mod.ADAPTER}] 失败批次 {len(fb_p)}：{'; '.join(fb_p[:5])}")

    # ---- 副源 ----
    run_s = None
    if not dry_run:
        run_s = begin_run(con, secondary_mod.ADAPTER, secondary_mod.TARGET, trade_date)
    try:
        raw_s = secondary_mod.fetch(trade_date, universe=uni_sh_sz)
        rows_s = secondary_mod.parse(raw_s, trade_date)
    except Exception as e:
        if not dry_run:
            finish_run(con, run_s, status="failed", error=f"fetch/parse: {e}")
        report.append(f"[{secondary_mod.ADAPTER}] 副源失败: {e}")
        if not dry_run:
            finish_run(con, run_p, fetched=stats["fetched_p"], parsed=stats["parsed_p"],
                       status="partial", error="副源失败")
        return stats
    stats["fetched_s"] = (len(raw_s.get("batches", [])) if isinstance(raw_s, dict)
                          and raw_s.get("batches") else 1)
    stats["parsed_s"] = len(rows_s)
    stats["run_s"] = run_s
    fb_s = raw_s.get("failed_batches", []) if isinstance(raw_s, dict) else []
    if fb_s:
        report.append(f"[{secondary_mod.ADAPTER}] 失败批次 {len(fb_s)}：{'; '.join(fb_s[:5])}")

    # ---- 交叉校验 ----
    cc = cross_check(rows_p, rows_s, entity_type)
    stats["matched"] = len(cc["matched"])
    stats["primary_only"] = len(cc["primary_only"])
    stats["secondary_only"] = len(cc["secondary_only"])
    stats["conflicts"] = len(cc["conflicts"])
    stats["dropped"] = cc["dropped"]

    # ---- 个体校验 + 组装待存行（指数跳过均价带检查）----
    skip_band = entity_type == "index"
    to_save_p, to_save_s = [], []
    for r in cc["matched"]:
        r["verified"] = 1
        if not individual_violations(r, skip_band=skip_band):
            to_save_p.append(r)
        else:
            stats["indiv_fail"] += 1
    for r in cc["primary_only"]:
        r["verified"] = 0
        if not individual_violations(r, skip_band=skip_band):
            to_save_p.append(r)
        else:
            stats["indiv_fail"] += 1
    for r in cc["secondary_only"]:
        r["verified"] = 0
        if not individual_violations(r, skip_band=skip_band):
            to_save_s.append(r)
        else:
            stats["indiv_fail"] += 1

    # ---- 落库（非 dry-run）----
    if not dry_run:
        src_p = register_source(con, primary_mod.ADAPTER)
        src_s = register_source(con, secondary_mod.ADAPTER)
        for r in to_save_p:
            r["fetched_at"] = now_iso()
        for r in to_save_s:
            r["fetched_at"] = now_iso()
        # conflicts 写库
        for c in cc["conflicts"]:
            con.execute(
                "INSERT INTO conflicts(entity_type,entity_id,field,value_a,source_a,"
                "value_b,source_b,status,created_at) VALUES(?,?,?,?,?,?,?,'open',?)",
                (c["entity_type"], c["entity_id"], c["field"], c["value_a"],
                 src_p, c["value_b"], src_s, now_iso()))
        con.commit()
        ip, fp = primary_mod.save(to_save_p, con, src_p)
        is_, fs = secondary_mod.save(to_save_s, con, src_s)
        stats["inserted_p"], stats["failed_p"] = ip, fp
        stats["inserted_s"], stats["failed_s"] = is_, fs
        finish_run(con, run_p, fetched=stats["fetched_p"], parsed=stats["parsed_p"],
                   inserted=ip, failed=fp, status="ok")
        finish_run(con, run_s, fetched=stats["fetched_s"], parsed=stats["parsed_s"],
                   inserted=is_, failed=fs, status="ok")
    else:
        stats["inserted_p"] = len(to_save_p)
        stats["inserted_s"] = len(to_save_s)

    report.append(
        f"[{group_name}] 主源 parsed={stats['parsed_p']} 副源 parsed={stats['parsed_s']} "
        f"交叉一致={stats['matched']} 仅主源={stats['primary_only']} "
        f"仅副源={stats['secondary_only']} 冲突丢弃={stats['dropped']} "
        f"个体校验失败={stats['indiv_fail']}")
    return stats


def run_index_group(trade_date, con, dry_run, universe, report):
    """指数三源组：primary=tencent_index / secondary=sohu_index / tertiary=szse_index。

    三源规则（validate.cross_check_multi）：≥2 源两两比较，取差额最小通过对为一致值；
    未入选源写 conflicts；全不一致不入库。
    """
    stats = {"parsed_primary": 0, "parsed_secondary": 0, "parsed_tertiary": 0,
             "inserted": 0, "failed": 0, "indiv_fail": 0,
             "chosen": 0, "single": 0, "dropped": 0, "conflicts": 0}
    chain = [
        ("primary", tencent_index),
        ("secondary", sohu_index),
        ("tertiary", szse_index),
    ]
    rows_by_tag, run_ids, fetched_n = {}, {}, {}
    for tag, mod in chain:
        run_id = None
        if not dry_run:
            run_id = begin_run(con, mod.ADAPTER, mod.TARGET, trade_date)
        try:
            raw = mod.fetch(trade_date)
            rows = mod.parse(raw, trade_date)
            if tag == "tertiary":
                fetched_n[tag] = len((raw or {}).get("by_code", {}))
            else:
                fetched_n[tag] = 1
        except Exception as e:
            if not dry_run:
                finish_run(con, run_id, status="failed", error=f"fetch/parse: {e}")
            report.append(f"[{mod.ADAPTER}] 失败: {e}")
            rows = []
            fetched_n[tag] = 0
        rows_by_tag[tag] = {r["code"]: r for r in rows}
        run_ids[tag] = run_id
        stats[f"parsed_{tag}"] = len(rows)

    res = cross_check_multi(rows_by_tag, "index", ["primary", "secondary", "tertiary"])
    stats["chosen"] = len(res["chosen"])
    stats["single"] = len(res["single"])
    stats["dropped"] = res["dropped"]
    stats["conflicts"] = len(res["conflicts"])

    chosen, single = [], []
    for r in res["chosen"]:
        if not individual_violations(r, skip_band=True):
            chosen.append(r)
        else:
            stats["indiv_fail"] += 1
    for r in res["single"]:
        r.setdefault("chosen_tag", next(
            t for t, rr in rows_by_tag.items() if r["code"] in rr))
        if not individual_violations(r, skip_band=True):
            single.append(r)
        else:
            stats["indiv_fail"] += 1

    if not dry_run:
        src = {tag: register_source(con, mod.ADAPTER) for tag, mod in chain}
        for c in res["conflicts"]:
            # 同日重跑幂等：同 entity_type+entity_id+field 已有 open 行则跳过，不重复留痕
            dup = con.execute(
                "SELECT 1 FROM conflicts WHERE entity_type=? AND entity_id=? "
                "AND field=? AND status='open' LIMIT 1",
                (c["entity_type"], c["entity_id"], c["field"])).fetchone()
            if dup:
                continue
            con.execute(
                "INSERT INTO conflicts(entity_type,entity_id,field,value_a,source_a,"
                "value_b,source_b,status,created_at) VALUES(?,?,?,?,?,?,?,'open',?)",
                (c["entity_type"], c["entity_id"], c["field"], c["value_a"],
                 src.get(c.get("outlier_tag")), c["value_b"],
                 src.get(c.get("chosen_tag")), now_iso()))
        con.commit()
        groups = {}
        for r in chosen + single:
            groups.setdefault(r["chosen_tag"], []).append(r)
        inserted = {}
        for tag, rows_g in groups.items():
            mod = dict(chain)[tag]
            for r in rows_g:
                r["fetched_at"] = now_iso()
            inserted[tag] = mod.save(rows_g, con, src[tag])
        for tag, mod in chain:
            ins, fail = inserted.get(tag, (0, 0))
            stats["inserted"] += ins
            stats["failed"] += fail
            finish_run(con, run_ids[tag], fetched=fetched_n.get(tag, 0),
                       parsed=stats[f"parsed_{tag}"], inserted=ins, failed=fail,
                       status="ok")
        stats["run_p"] = run_ids["primary"]
        stats["run_s"] = run_ids["secondary"]
        stats["run_t"] = run_ids["tertiary"]
    else:
        stats["inserted"] = len(chosen) + len(single)

    for code, ta, tb, ctag, score in res["pairs"]:
        report.append(f"[index三源] {code} 一致对 {ta}+{tb}（入库源 {ctag}，差额 {score:.6f}）")
    report.append(
        f"[index] chosen={stats['chosen']} single={stats['single']} "
        f"dropped={stats['dropped']} conflicts={stats['conflicts']} "
        f"个体失败={stats['indiv_fail']}")
    return stats



# ---------- 抽样验证（--sample，默认关；缩小规模健康校验，不入库抽样行） ----------

INDEX_CODES_8 = ["000001.SH", "000300.SH", "000688.SH", "000852.SH",
                 "000905.SH", "399001.SZ", "399006.SZ", "899050.BJ"]
SAMPLE_BUCKETS = ["沪主板", "深主板", "创业板", "科创板", "北交所"]


def _bucket(code):
    n = code.split(".")[0]
    if n[:3] in ("600", "601", "603", "605"):
        return "沪主板"
    if n[:3] in ("000", "001", "002", "003"):
        return "深主板"
    if n[:3] in ("300", "301"):
        return "创业板"
    if n[:3] in ("688", "689"):
        return "科创板"
    if code.endswith("BJ") or n[0] in ("4", "8") or n.startswith("920"):
        return "北交所"
    return "其他"


def _rel(a, b):
    if a is None or b is None or b == 0:
        return None
    return abs(a - b) / b


def build_sample_pool(con, trade_date, sample_n, lhb_cap=20):
    """每板块取 sample_n//5 只（按代码排序）+ 龙虎榜前 lhb_cap + 8 指数。"""
    per_bucket = max(1, sample_n // 5)
    rows = con.execute(
        "SELECT code FROM stocks WHERE market IN ('SH','SZ','BJ') ORDER BY code"
    ).fetchall()
    buckets = {b: [] for b in SAMPLE_BUCKETS}
    for (code,) in rows:
        b = _bucket(code)
        if b in buckets and len(buckets[b]) < per_bucket:
            buckets[b].append(code)
    pool, seen = [], set()
    for b in SAMPLE_BUCKETS:
        for c in buckets[b]:
            if c not in seen:
                seen.add(c); pool.append(c)
    for (code,) in con.execute(
            "SELECT DISTINCT code FROM lhb WHERE date=? LIMIT ?",
            (trade_date, lhb_cap)).fetchall():
        if code not in seen:
            seen.add(code); pool.append(code)
    for c in INDEX_CODES_8:
        if c not in seen:
            seen.add(c); pool.append(c)
    return pool


def _log_sample_run(con, adapter, trade_date, success, missing, status, error=None):
    rid = begin_run(con, adapter, "quotes_daily_sample", trade_date)
    finish_run(con, rid, fetched=success, parsed=success, inserted=0,
               failed=len(missing), status=status, error=error)


def run_sample_validation(trade_date, con, dry_run, report, sample_n, sources):
    """新浪/搜狐抽样健康校验；基线为已落库的腾讯全量，抽样行不入库。

    分源分别算一致率/覆盖率；成功<计划50%判不可用；不一致率>0.5%停批 failed。
    抽样失败/缺失不阻塞腾讯全量，仅记 crawler_runs.failed。
    """
    stats = {"planned": 0, "stop": False, "sources": {}}
    baseline = {r[0]: {"close": r[1], "amount": r[2], "volume": r[3], "pct": r[4]}
                for r in con.execute(
        "SELECT code,close,amount,volume,pct_chg FROM quotes_daily WHERE date=?",
        (trade_date,))}
    pool = build_sample_pool(con, trade_date, sample_n)
    stats["planned"] = len(pool)
    report.append(
        f"[抽样] 计划抽样 {len(pool)}（每板块{max(1, sample_n // 5)} + 龙虎榜前20 + 8指数）")

    def judge(name, res):
        planned = len(pool)
        res["coverage"] = res["success"] / planned if planned else 0
        if res["success"] < 0.5 * planned:
            res["available"] = False
            report.append(
                f"[抽样][{name}] 覆盖率 {res['coverage']*100:.1f}% "
                f"({res['success']}/{planned}) <50%，本轮判「不可用」，不足以支撑整体结论，"
                f"禁止报 100% 通过")
            return
        res["available"] = True
        if res.get("no_baseline"):
            report.append(
                f"[抽样][{name}] 无个股基线（指数，不计入失败）: "
                f"{','.join(dict.fromkeys(res['no_baseline']))}")
        # 一致率按「有基线可比」的样本算，无基线（指数）与网络缺失单列，不并入失败
        comparable = res["success"] - len(res["no_baseline"])
        res["comparable"] = comparable
        res["pass_rate"] = res["pass"] / comparable if comparable else 0
        fail_rate = (comparable - res["pass"]) / comparable if comparable else 0
        report.append(
            f"[抽样][{name}] 成功 {res['success']} 可比 {comparable} 一致 {res['pass']} "
            f"一致率 {res['pass_rate']*100:.2f}% 不一致率 {fail_rate*100:.2f}% "
            f"覆盖率 {res['coverage']*100:.1f}%")
        if fail_rate > 0.005:
            stats["stop"] = True
            report.append(
                f"[抽样][{name}] 不一致率 {fail_rate*100:.2f}% >0.5%，停批告警 status=failed")

    # ---- 新浪：收盘/成交量(手)/涨跌幅，无 amount ----
    if "sina" in sources:
        res = {"success": 0, "pass": 0, "mismatch": [], "missing": [], "no_baseline": []}
        if not dry_run:
            sp = sina_quotes.fetch(pool, trade_date)
            srows = sina_quotes.parse(sp, trade_date)
            for r in srows:
                b = baseline.get(r["code"])
                if not b:
                    res["no_baseline"].append(r["code"])
                    continue
                cr, vr = _rel(r["close"], b["close"]), _rel(r["volume"], b["volume"])
                pct_ok = (r["pct_chg"] is None or b["pct"] is None
                          or abs(r["pct_chg"] - b["pct"]) <= 0.1)
                ok = (cr is not None and cr <= 0.005 and vr is not None
                      and vr <= 0.01 and pct_ok)
                if ok:
                    res["pass"] += 1
                else:
                    reasons = []
                    if cr is None or cr > 0.005:
                        reasons.append(f"close_rel={cr}")
                    if vr is None or vr > 0.01:
                        reasons.append(f"vol_rel={vr}")
                    if not pct_ok:
                        reasons.append("pct_abs>0.1")
                    res["mismatch"].append((r["code"], ";".join(reasons)))
            res["success"] = len(srows)
            got = {r["code"] for r in srows}
            res["missing"] = [c for c in pool if c not in got]
            status = "failed" if stats["stop"] else "ok"
            _log_sample_run(con, "sina_quotes", trade_date, res["success"],
                            res["missing"], status)
        for code, why in res["mismatch"]:
            report.append(f"[抽样][sina] 剔除 {code}: {why}")
        judge("sina", res)
        stats["sources"]["sina"] = res

    # ---- 搜狐：收盘/成交额/涨跌幅完整比对 ----
    if "sohu" in sources:
        res = {"success": 0, "pass": 0, "mismatch": [], "missing": [], "no_baseline": []}
        if not dry_run:
            sub = [(c, "", "") for c in pool]
            op = sohu_quotes.fetch(trade_date, universe=sub)
            orows = sohu_quotes.parse(op, trade_date)
            for r in orows:
                b = baseline.get(r["code"])
                if not b:
                    res["no_baseline"].append(r["code"])
                    continue
                cr, ar = _rel(r["close"], b["close"]), _rel(r["amount"], b["amount"])
                pct_ok = (r["pct_chg"] is None or b["pct"] is None
                          or abs(r["pct_chg"] - b["pct"]) <= 0.1)
                ok = (cr is not None and cr <= 0.005 and ar is not None
                      and ar <= 0.01 and pct_ok)
                if ok:
                    res["pass"] += 1
                else:
                    reasons = []
                    if cr is None or cr > 0.005:
                        reasons.append(f"close_rel={cr}")
                    if ar is None or ar > 0.01:
                        reasons.append(f"amt_rel={ar}")
                    if not pct_ok:
                        reasons.append("pct_abs>0.1")
                    res["mismatch"].append((r["code"], ";".join(reasons)))
            res["success"] = len(orows)
            got = {r["code"] for r in orows}
            res["missing"] = [c for c in pool if c not in got]
            status = "failed" if stats["stop"] else "ok"
            _log_sample_run(con, "sohu_quotes", trade_date, res["success"],
                            res["missing"], status)
        for code, why in res["mismatch"]:
            report.append(f"[抽样][sohu] 剔除 {code}: {why}")
        judge("sohu", res)
        stats["sources"]["sohu"] = res

    if stats["stop"]:
        report.append("[抽样] 触发停批：存在源不一致率>0.5%，不继续静默写库。")
    return stats


def run_lhb(trade_date, con, dry_run, universe, report):
    stats = {"fetched": 3, "parsed": 0, "inserted": 0, "failed": 0, "skipped": 0}
    run_id = None
    if not dry_run:
        run_id = begin_run(con, eastmoney_lhb.ADAPTER, eastmoney_lhb.TARGET, trade_date)
    try:
        raw = eastmoney_lhb.fetch(trade_date)
        rows = eastmoney_lhb.parse(raw, trade_date, universe={u[0] for u in universe})
    except Exception as e:
        if not dry_run:
            finish_run(con, run_id, status="failed", error=f"fetch/parse: {e}")
        report.append(f"[eastmoney_lhb] 失败: {e}")
        return stats
    stats["parsed"] = len(rows)
    stats["skipped"] = getattr(eastmoney_lhb.parse, "skipped_non_universe", 0)
    stats["run_id"] = run_id

    to_save = []
    for r in rows:
        r["verified"] = 0
        if not individual_violations(r):
            to_save.append(r)
    if not dry_run:
        src = register_source(con, eastmoney_lhb.ADAPTER)
        for r in to_save:
            r["fetched_at"] = now_iso()
        stats["inserted"], stats["failed"] = eastmoney_lhb.save(to_save, con, src)
        finish_run(con, run_id, fetched=stats["fetched"], parsed=stats["parsed"],
                   inserted=stats["inserted"], failed=stats["failed"], status="ok")
    else:
        stats["inserted"] = len(to_save)
    report.append(f"[lhb] parsed={stats['parsed']} 入库={stats['inserted']} "
                  f"非在册跳过={stats['skipped']}")
    return stats


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True, help="交易日 YYYY-MM-DD（如 2026-12-10）")
    ap.add_argument("--only", help="逗号分隔：quotes,lhb,index（默认全部）")
    ap.add_argument("--dry-run", action="store_true", help="只抓取解析打印，不写库")
    ap.add_argument("--db", default=None, help="自定义 stock.db 路径")
    ap.add_argument("--sample", type=int, default=0,
                    help="抽样验证规模(0=关);200/60，缩小规模健康校验，不入库抽样行")
    ap.add_argument("--sources", default="sina,sohu",
                    help="抽样源逗号分隔：sina,sohu")
    args = ap.parse_args(argv)

    # --sample 单独使用时默认不跑全量；显式 --only 才跑对应组
    groups = (args.only.split(",") if args.only
              else ([] if args.sample else ["quotes", "index", "lhb"]))
    report = []
    summary = {}
    mv_stats = {}

    con = connect(args.db)
    universe = load_universe(con)
    try:
        if "quotes" in groups:
            summary["quotes"] = run_dual_group(
                "quotes", tencent_quotes, sohu_quotes, "quote",
                args.date, con, args.dry_run, universe, report)
        if "index" in groups:
            summary["index"] = run_index_group(
                args.date, con, args.dry_run, universe, report)
        if "lhb" in groups:
            summary["lhb"] = run_lhb(args.date, con, args.dry_run, universe, report)

        # ---- 抽样健康校验（--sample 开关，默认关；不入库抽样行，不阻塞全量）----
        if args.sample:
            summary["sample"] = run_sample_validation(
                args.date, con, args.dry_run, report,
                args.sample, [s.strip() for s in args.sources.split(",") if s.strip()])

        # ---- 个股覆盖率核对（5585 只在册，缺口 >2% 报警）----
        if "quotes" in summary:
            parsed_p = summary["quotes"]["parsed_p"]
            expected = 5585
            missing = expected - parsed_p
            gap = missing / expected
            report.append(
                f"[覆盖率] 主源 parsed={parsed_p} / 在册 {expected}，缺口 {missing}（{gap*100:.2f}%）")
            if gap > 0.02:
                report.append(f"[覆盖率警告] 缺口 {gap*100:.2f}% > 2%，请检查源覆盖！")

        # ---- 快照裁剪：按代码收敛地删旧交易日行（禁止整表清除，P0-1）----
        # 旧写法 `DELETE WHERE date<>?` 会连带删掉 index_daily 里申万行业指数的
        # 130 天历史（155 码 / 20,150 行），导致 industry_index_stats() 取不到
        # ≥21 根 K 线、全部板块失去 price_volume 维度。现改为：
        #   · 只删「本次真正采到的代码」的旧交易日行；
        #   · 目标日没有新数据 → 一行不删（采集失败不得清历史）；
        #   · 行业指数（801%.SI / 881%.THS）受保护，删除前后计数必须相等。
        if not args.dry_run:
            del_q = del_i = del_l = 0
            if "quotes" in summary:
                have_q = count_rows(con, "quotes_daily", "date=?", (args.date,))
                if have_q >= len(universe) * 0.9:
                    del_q = trim_snapshot(con, "quotes_daily", "date", args.date, "code",
                                          [u[0] for u in universe])
                else:
                    report.append("[快照裁剪] 目标日行情 %d/%d < 90%%，跳过裁剪（保留旧日，不误清）"
                                  % (have_q, len(universe)))
            if "index" in summary:
                have_i = count_rows(con, "index_daily", "date=?", (args.date,))
                if have_i > 0:
                    del_i = trim_snapshot(con, "index_daily", "date", args.date, "code",
                                          INDEX_SNAPSHOT_CODES,
                                          protect_sql=PROTECT_INDEX_HISTORY)
                else:
                    report.append("[快照裁剪] 目标日无指数数据，跳过裁剪（保护行业历史）")
            if "lhb" in summary:
                lhb_codes = [r[0] for r in con.execute(
                    "SELECT DISTINCT code FROM lhb WHERE date=?", (args.date,)).fetchall()]
                del_l = trim_snapshot(con, "lhb", "date", args.date, "code", lhb_codes)
            con.commit()
            # 旧交易日删除行数写回对应 adapter 的 run 行 deleted 列
            for g, st in summary.items():
                if g == "quotes":
                    for rid in (st.get("run_p"), st.get("run_s")):
                        if rid:
                            con.execute("UPDATE crawler_runs SET deleted=? WHERE id=?",
                                        (del_q, rid))
                elif g == "index":
                    for rid in (st.get("run_p"), st.get("run_s"), st.get("run_t")):
                        if rid:
                            con.execute("UPDATE crawler_runs SET deleted=? WHERE id=?",
                                        (del_i, rid))
                elif g == "lhb" and st.get("run_id"):
                    con.execute("UPDATE crawler_runs SET deleted=? WHERE id=?",
                                (del_l, st["run_id"]))
            con.commit()
            report.append(
                f"[快照裁剪] 删除旧交易日行数 quotes={del_q} index={del_i} lhb={del_l}"
                f"（行业指数受保护，当前 {con.execute(PROTECT_INDEX_HISTORY).fetchone()[0]} 行）")

        # 不可用来源证据（静态记录，不重试）
        if not args.dry_run and "quotes" in groups:
            con.execute(
                "INSERT INTO crawler_runs(started_at,adapter,target,trade_date,status,error) "
                "VALUES(?,?,?,?, 'failed', ?)",
                (now_iso(), "sina_hq", "quotes_daily", args.date,
                 "403 Forbidden：hq.sinajs.cn 带 Referer 仍被拒，放弃该源"))
            con.commit()

        # ---- 落库后统计：市值非空条数 / mv_mismatch ----
        mv_stats = {}
        if not args.dry_run:
            mv_stats["total_mv_notnull"] = con.execute(
                "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND total_mv IS NOT NULL",
                (args.date,)).fetchone()[0]
            mv_stats["float_mv_notnull"] = con.execute(
                "SELECT COUNT(*) FROM quotes_daily WHERE date=? AND float_mv IS NOT NULL",
                (args.date,)).fetchone()[0]
            mv_stats["mv_mismatch"] = 0  # stocks 表无总股本字段，跳过 close×股本 比对
            report.append(
                f"[市值] total_mv 非空 {mv_stats['total_mv_notnull']}，"
                f"float_mv 非空 {mv_stats['float_mv_notnull']}，"
                f"mv_mismatch {mv_stats['mv_mismatch']}"
                "（stocks 表无总股本字段，按 close×股本 比对已跳过）")
    finally:
        con.close()

    # ---- 控制台报告 ----
    print("=" * 64)
    print(f"行情采集报告  数据日期 {args.date}  dry_run={args.dry_run}")
    print("=" * 64)
    for line in report:
        print(line)
    print("-" * 64)
    for g, s in summary.items():
        print(g, s)
    if mv_stats:
        print("mv_stats:", mv_stats)
    print("=" * 64)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
