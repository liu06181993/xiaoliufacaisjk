#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2b · company_business 幂等 loader。

读取 ingest/fin_supp/p2b/cache/ 下东财 F10 原始缓存，解析最近一个报告期的主营构成与经营范围，
写入 company_business 表（仅写此表）。fingerprint 唯一去重，重复执行幂等。

用法：
    python3 tools/fin_supp/p2b_company_business_load.py --db audit_rec/scratch_p2b/stock.db
    python3 tools/fin_supp/p2b_company_business_load.py --db db/stock.db --dry-run
    python3 tools/fin_supp/p2b_company_business_load.py --stats --db audit_rec/scratch_p2b/stock.db

字段映射：
  zygcfx 最近报告期行  -> kind=主营, name=ITEM_NAME, revenue_share=MBI_RATIO,
                          share_period=REPORT_DATE 日期部分, detail=收入/毛利辅助证据
  zyfw[0].BUSINESS_SCOPE -> kind=产品, name=经营范围, detail=登记经营范围原文,
                          revenue_share=NULL, share_period=NULL
"""
import argparse
import datetime as dt
import hashlib
import json
import pathlib
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent

MAINOP_LABEL = {"1": "按行业", "2": "按产品", "3": "按地区"}


def fp(*parts):
    return hashlib.sha1("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()


def fmt_income(v):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return None
    if v >= 1e8:
        return f"{v / 1e8:.4f}亿元"
    if v >= 1e4:
        return f"{v / 1e4:.2f}万元"
    return f"{v:.2f}元"


def parse_cache(path: pathlib.Path):
    """返回 (rows, meta)；rows 为待插入字典列表。解析失败返回 ([], None)。"""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return [], None
    raw = data.get("raw") if isinstance(data, dict) else None
    if not isinstance(raw, dict):
        return [], None
    zyg = raw.get("zygcfx") or []
    zyw = raw.get("zyfw") or []
    # 先解析 SECUCODE（形如 600519.SH），保证 fingerprint 稳定
    code = None
    for x in zyg:
        if x.get("SECUCODE"):
            code = x["SECUCODE"]
            break
    if not code and zyw and zyw[0].get("SECUCODE"):
        code = zyw[0]["SECUCODE"]
    rows = []

    # --- 主营构成：仅最近一个报告期 ---
    dates = [x.get("REPORT_DATE") for x in zyg if x.get("REPORT_DATE")]
    latest = max(dates) if dates else None
    if latest:
        period = latest.split(" ")[0]  # 2026-09-30 00:00:00 -> 2026-09-30
        for x in zyg:
            if x.get("REPORT_DATE") != latest:
                continue
            name = (x.get("ITEM_NAME") or "").strip()
            if not name:
                continue
            ratio = x.get("MBI_RATIO")
            try:
                ratio = float(ratio)
            except (TypeError, ValueError):
                ratio = None
            detail_parts = []
            inc_raw = x.get("MAIN_BUSINESS_INCOME")
            inc = fmt_income(inc_raw)
            if inc:
                detail_parts.append(f"营业收入 {inc}")
            gpm = x.get("GROSS_RPOFIT_RATIO")
            if gpm is not None:
                try:
                    detail_parts.append(f"毛利率 {float(gpm) * 100:.2f}%")
                except (TypeError, ValueError):
                    pass
            mt = MAINOP_LABEL.get(str(x.get("MAINOP_TYPE")), "")
            if mt:
                detail_parts.append(mt)
            # 指纹含收入与比值：T1按行业/T2按产品 同名不同口径的行分别保留，
            # 完全相同（收入、比值一致）的重复行去重。
            rows.append({
                "kind": "主营",
                "name": name,
                "detail": "；".join(detail_parts) or None,
                "revenue_share": ratio,
                "share_period": period,
                "fingerprint": fp(code or path.stem, "主营", name, period,
                                  repr(inc_raw), repr(ratio)),
            })

    # --- 经营范围：zyfw[0].BUSINESS_SCOPE ---
    if zyw:
        sc = zyw[0].get("BUSINESS_SCOPE")
        if isinstance(sc, str) and sc.strip():
            rows.append({
                "kind": "产品",
                "name": "经营范围",
                "detail": sc.strip(),
                "revenue_share": None,
                "share_period": None,
                "fingerprint": fp(code or path.stem, "产品", "经营范围"),
            })

    meta = {"code": code, "latest": latest}
    return rows, meta


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "db" / "stock.db"))
    ap.add_argument("--cache", default=str(ROOT / "ingest" / "fin_supp" / "p2b" / "cache"))
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--stats", action="store_true")
    args = ap.parse_args()

    con = sqlite3.connect(args.db)
    cur = con.cursor()

    if args.stats:
        print("== company_business 统计 ==")
        print("总行数:", cur.execute("SELECT COUNT(*) FROM company_business").fetchone()[0])
        for kind, n in cur.execute("SELECT kind, COUNT(*) FROM company_business GROUP BY kind"):
            print(f"  kind={kind}: {n}")
        print("覆盖股票数:", cur.execute("SELECT COUNT(DISTINCT code) FROM company_business").fetchone()[0])
        print("有收入占比的行:", cur.execute(
            "SELECT COUNT(*) FROM company_business WHERE revenue_share IS NOT NULL").fetchone()[0])
        return

    cache_dir = pathlib.Path(args.cache)
    files = sorted(cache_dir.glob("*.json"))
    now = dt.datetime.now().isoformat(timespec="seconds")
    inserted = skipped = parsed_ok = parse_fail = 0
    covered = set()
    per_code = {}

    for p in files:
        rows, meta = parse_cache(p)
        if meta is None and not rows:
            parse_fail += 1
            continue
        parsed_ok += 1
        for r in rows:
            code = meta.get("code")
            if not code:
                # 缓存里没有 SECUCODE，用文件名反查（emcode -> code 需库内映射，跳过）
                continue
            cur.execute(
                "SELECT id FROM company_business WHERE fingerprint=?", (r["fingerprint"],))
            if cur.fetchone():
                skipped += 1
                continue
            if args.dry_run:
                inserted += 1
                covered.add(code)
                per_code[code] = per_code.get(code, 0) + 1
                continue
            cur.execute(
                """INSERT INTO company_business
                   (code, kind, name, detail, revenue_share, share_period,
                    source_id, evidence_level, confidence, fingerprint, created_at, updated_at)
                   VALUES (?,?,?,?,?,?,NULL,'fact',?,?,?,?)""",
                (code, r["kind"], r["name"], r["detail"], r["revenue_share"],
                 r["share_period"], 0.85 if r["kind"] == "主营" else 0.8,
                 r["fingerprint"], now, now))
            inserted += 1
            covered.add(code)
            per_code[code] = per_code.get(code, 0) + 1

    if not args.dry_run:
        con.commit()
    con.close()
    print(f"{'[DRY-RUN] ' if args.dry_run else ''}"
          f"缓存文件 {len(files)}，可解析 {parsed_ok}，解析失败 {parse_fail}；"
          f"插入 {inserted}，指纹已存在跳过 {skipped}，覆盖股票 {len(covered)}")


if __name__ == "__main__":
    main()
