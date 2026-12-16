#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""口径 3 · B 方案：把 industries / stock_industries 重建为申万两级树。

数据来源（全部官方，无推断）：
  - 申万宏源研究 index_publish/current   ：L1 31 个、L2 124 个的名称与 801xxx 代码
  - 申万宏源研究 details/component_stocks：每个指数的官方成分股
      · 父级判定 = 该 L2 的成分集是否被某个 L1 的成分集包含（实测 124/124 包含率 1.000）
      · 个股归属 = 官方成分表，一票一 L2（实测 0 多归属、0 与 L1 冲突）
  - 日线：index_publish/trend

保留旧口径：原东财 128 个扁平节点与其 5583 条映射完整复制到
  industries_legacy_em / stock_industries_legacy_em，不删除、不改名。

用法：
  python3 tools/fin_supp/p3_sw_tree_load.py --db db/stock.db --dry-run
  python3 tools/fin_supp/p3_sw_tree_load.py --db db/stock.db
"""
import argparse
import collections
import datetime as dt
import json
import pathlib
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
COMP = ROOT / "ingest" / "fin_supp" / "sw_comp"
DAILY = ROOT / "ingest" / "fin_supp" / "sw_l1"
KEEP_BARS = 130


def load_nodes():
    meta = json.loads((ROOT / "audit_rec/scratch_indtree/sw_current.json").read_text("utf-8"))
    l1 = [(x["swindexcode"], x["swindexname"]) for x in meta["一级行业"]]
    l2 = [(x["swindexcode"], x["swindexname"]) for x in meta["二级行业"]]
    return l1, l2


def load_components():
    sets, names = {}, {}
    for p in COMP.glob("*.json"):
        d = json.loads(p.read_text("utf-8"))
        sets[d["code"]] = {r["code"] for r in d["rows"] if r.get("code")}
        names[d["code"]] = d.get("name")
    return sets, names


def derive_parents(l1, l2, sets):
    """父级判定：L2 成分集须被**唯一** L1 成分集包含（≥0.95），否则判为父级待定。"""
    out, pending = {}, []
    for c2, _n2 in l2:
        s2 = sets.get(c2) or set()
        if not s2:
            pending.append((c2, "无官方成分"))
            continue
        ov = sorted(((len(s2 & (sets.get(c1) or set())) / len(s2), c1) for c1, _ in l1),
                    reverse=True)
        best, c1 = ov[0]
        second = ov[1][0] if len(ov) > 1 else 0.0
        if best >= 0.95 and best - second >= 0.03:
            out[c2] = c1
        else:
            pending.append((c2, "包含率 %.3f / 次优 %.3f" % (best, second)))
    return out, pending


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--cutoff", default="2026-12-11")
    a = ap.parse_args()

    l1, l2 = load_nodes()
    sets, _ = load_components()
    parents, pending = derive_parents(l1, l2, sets)
    print("L1 %d / L2 %d | 父级判定成功 %d | 待定 %d"
          % (len(l1), len(l2), len(parents), len(pending)))
    for p in pending:
        print("   父级待定:", p)

    con = sqlite3.connect(a.db, timeout=120)
    con.execute("PRAGMA busy_timeout=120000")
    con.row_factory = sqlite3.Row
    now = dt.datetime.now().isoformat(timespec="seconds")

    # ---------- 1. 旧口径整体备份到 legacy 表（不删原表数据前先复制） ----------
    n_old_i = con.execute("SELECT COUNT(*) FROM industries").fetchone()[0]
    n_old_si = con.execute("SELECT COUNT(*) FROM stock_industries").fetchone()[0]
    if not a.dry_run:
        con.execute("DROP TABLE IF EXISTS industries_legacy_em")
        con.execute("DROP TABLE IF EXISTS stock_industries_legacy_em")
        con.execute("CREATE TABLE industries_legacy_em AS SELECT * FROM industries")
        con.execute("CREATE TABLE stock_industries_legacy_em AS SELECT * FROM stock_industries")
        con.execute("CREATE INDEX IF NOT EXISTS idx_legacy_si_iid "
                    "ON stock_industries_legacy_em(iid)")
    print("旧口径已复制到 legacy：industries_legacy_em %d 行 / stock_industries_legacy_em %d 行"
          % (n_old_i, n_old_si))

    # ---------- 2. industries 重建为申万两级 ----------
    if not a.dry_run:
        con.execute("DELETE FROM stock_industries")
        con.execute("DELETE FROM industries")
        con.execute("DELETE FROM sqlite_sequence WHERE name='industries'")
    id_map = {}
    order = [(c, n, 1, None) for c, n in l1]
    for c, n in l1:
        if a.dry_run:
            id_map[c] = -1
            continue
        cur = con.execute(
            "INSERT INTO industries(name,parent_id,level,definition,source_id,created_at,updated_at)"
            " VALUES(?,?,?,?,NULL,?,?)",
            (n, None, 1, "申万宏源研究 2021 版行业分类 · 一级行业 · 代码 %s" % c, now, now))
        id_map[c] = cur.lastrowid
    for c, n in l2:
        p = parents.get(c)
        pid = id_map.get(p) if p else None
        if a.dry_run:
            id_map[c] = -1
            continue
        cur = con.execute(
            "INSERT INTO industries(name,parent_id,level,definition,source_id,created_at,updated_at)"
            " VALUES(?,?,?,?,NULL,?,?)",
            (n, pid, 2,
             "申万宏源研究 2021 版行业分类 · 二级行业 · 代码 %s · 父级 %s"
             % (c, p or "待定"), now, now))
        id_map[c] = cur.lastrowid
    print("industries 重建：L1 %d + L2 %d = %d 行（待定父级 %d 个挂空）"
          % (len(l1), len(l2), len(l1) + len(l2), len(pending)))

    # ---------- 3. stock_industries 以申万 L2 为叶子 ----------
    leaf_code = {}
    for c2, _ in l2:
        leaf_code[c2] = c2
    stocks = {r[0] for r in con.execute("SELECT code FROM stocks")}
    rows, skipped = [], 0
    for c2 in leaf_code:
        iid = id_map.get(c2)
        for s in sorted(sets.get(c2) or set()):
            code6 = str(s)[:6]
            # 库内代码带后缀，按 6 位前缀匹配
            hits = [x for x in (code6 + ".SH", code6 + ".SZ", code6 + ".BJ") if x in stocks]
            if not hits:
                skipped += 1
                continue
            rows.append((hits[0], iid, c2))
    if not a.dry_run:
        con.executemany(
            "INSERT OR REPLACE INTO stock_industries"
            "(code,iid,role,revenue_share,note,source_id,confidence,created_at) "
            "VALUES(?,?,NULL,NULL,?,NULL,1.0,?)",
            [(r[0], r[1], "申万官方成分 %s" % r[2], now) for r in rows])
        con.commit()
    cover = len({r[0] for r in rows})
    print("stock_industries：%d 行 / 覆盖 %d 只（申万成分里不在库内 %d 条已跳过）"
          % (len(rows), cover, skipped))

    # ---------- 4. 真实行业指数日线（L1 + L2 全覆盖） ----------
    ins = 0
    for c, n in l1 + l2:
        f = DAILY / ("%s.json" % c)
        if not f.exists():
            continue
        d = json.loads(f.read_text("utf-8"))
        name = n or d.get("name") or ""
        bars = [b for b in d.get("rows") or [] if b.get("c") is not None and b["d"] <= a.cutoff]
        bars = bars[-KEEP_BARS:]
        if len(bars) < 21:
            continue
        code = "%s.SI" % c
        for i, b in enumerate(bars):
            pct = None
            if i:
                prev = bars[i - 1]["c"]
                if prev:
                    pct = round((b["c"] / prev - 1) * 100, 4)
            if a.dry_run:
                ins += 1
                continue
            cur = con.execute("SELECT 1 FROM index_daily WHERE date=? AND code=?", (b["d"], code))
            if cur.fetchone():
                continue
            con.execute(
                "INSERT INTO index_daily(date,code,name,open,high,low,close,volume,amount,"
                "pct_chg,source_id,fetched_at,verified) VALUES(?,?,?,NULL,NULL,NULL,?,NULL,NULL,?,NULL,?,1)",
                (b["d"], code, name, b["c"], pct, now))
            ins += 1
        if not a.dry_run:
            con.commit()
    print("index_daily 新增申万指数日线 %d 行" % ins)

    # ---------- 5. industry_index_map 改为「申万节点 → 自身指数」 ----------
    if not a.dry_run:
        con.execute("DROP TABLE IF EXISTS industry_index_map")
        con.execute("""CREATE TABLE industry_index_map(
            node_code TEXT PRIMARY KEY, node_name TEXT, level INTEGER,
            index_code TEXT, index_name TEXT, source TEXT, updated_at TEXT)""")
        con.executemany(
            "INSERT INTO industry_index_map(node_code,node_name,level,index_code,index_name,"
            "source,updated_at) VALUES(?,?,?,?,?,?,?)",
            [(c, n, lv, "%s.SI" % c, n, "SW", now) for c, n, lv in
             [(c, n, 1) for c, n in l1] + [(c, n, 2) for c, n in l2]])
        con.commit()
    print("industry_index_map 重建：%d 行（申万节点自身即行业指数，无需外部映射）"
          % (len(l1) + len(l2)))

    # ---------- 6. 落盘核对 ----------
    if not a.dry_run:
        con.commit()
        q = lambda s: con.execute(s).fetchone()[0]
        print("\n落库核对：industries=%d（L1 %d / L2 %d / level3 %d）| stock_industries=%d | "
              "覆盖股票 %d | 指数日线 %d 行 / %d 码 | legacy %d/%d"
              % (q("SELECT COUNT(*) FROM industries"),
                 q("SELECT COUNT(*) FROM industries WHERE level=1"),
                 q("SELECT COUNT(*) FROM industries WHERE level=2"),
                 q("SELECT COUNT(*) FROM industries WHERE level=3"),
                 q("SELECT COUNT(*) FROM stock_industries"),
                 q("SELECT COUNT(DISTINCT code) FROM stock_industries"),
                 q("SELECT COUNT(*) FROM index_daily WHERE code LIKE '%.SI'"),
                 q("SELECT COUNT(DISTINCT code) FROM index_daily WHERE code LIKE '%.SI'"),
                 q("SELECT COUNT(*) FROM industries_legacy_em"),
                 q("SELECT COUNT(*) FROM stock_industries_legacy_em")))
    con.close()


if __name__ == "__main__":
    main()
