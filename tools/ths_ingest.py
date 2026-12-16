#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把同花顺「概念板块 - 成分股 - 入选理由」写入数据库。

流程：
  1. 来源：板块列表 1 条 + 股票池 1 条 + 每只股票的 F10 概念页 1 条（共 5582 条）
  2. 概念：361 个板块（含板块代码、龙头股、成分股数），外加个股页里出现但不在板块表的补充概念
  3. 股票：全市场 A 股 5582 只（库中已有且已核验的不覆盖）
  4. 关联：每股每概念一条，basis = 同花顺「概念解析」入选理由原文；龙头股标「核心」

用法：
  python3 tools/ths_ingest.py            # 全量入库
  python3 tools/ths_ingest.py --dry      # 只统计不写库
"""
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import stockdb as S  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent
THS = ROOT / "ingest" / "ths"
FETCH_DATE = "2026-12-08"
BOARD_PAGE = "https://q.10jqka.com.cn/gn/"
UNIVERSE_URL = ("http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
                "Market_Center.getHQNodeData?node=hs_a")
CHUNK = 6000


def load():
    # 概念板块：优先用 akshare 拉的同花顺概念全表（375 个，含板块代码）
    bpath = THS / "boards_ak.json" if (THS / "boards_ak.json").exists() else THS / "boards.json"
    boards = json.loads(bpath.read_text("utf-8"))
    # 股票基础信息：优先用交易所官方列表（代码 / 简称 / 上市日期）
    spath = THS / "stocks_ak.json" if (THS / "stocks_ak.json").exists() else THS / "universe.json"
    uni = json.loads(spath.read_text("utf-8"))
    print("板块源 %s（%d），股票源 %s（%d）" % (bpath.name, len(boards), spath.name, len(uni)))
    recs = []
    for line in (THS / "concepts.jsonl").read_text("utf-8").splitlines():
        if line.strip():
            recs.append(json.loads(line))
    return boards, uni, recs


def build(boards, uni, recs):
    name2code = {b["name"]: b["board_code"] for b in boards}
    uni_market = {u["code"]: u["market"] for u in uni}

    concepts = {}
    for b in boards:
        concepts[b["board_code"]] = {"name": b["name"], "board_code": b["board_code"],
                                     "clid": None, "leaders": {}, "n": 0, "extra": False}
    extra = {}
    for r in recs:
        for c in r["concepts"]:
            key = c.get("board_code")
            if not key or key not in concepts:
                key = name2code.get(c["concept"])
            if not key:
                key = "extra:" + c["concept"]
                if key not in concepts:
                    concepts[key] = {"name": c["concept"], "board_code": c.get("board_code"),
                                     "clid": c.get("clid"), "leaders": {}, "n": 0, "extra": True}
                    extra[c["concept"]] = 0
                extra[c["concept"]] += 1
            item = concepts[key]
            item["n"] += 1
            if not item.get("clid") and c.get("clid"):
                item["clid"] = c.get("clid")
            for ld in c.get("leaders") or []:
                item["leaders"][ld["code"]] = ld["name"]

    links = []
    for r in recs:
        code = "%s.%s" % (r["code"], uni_market.get(r["code"], r.get("market") or "SZ"))
        src_url = r["url"]
        day = (r.get("fetched_at") or "")[:10] or FETCH_DATE
        for c in r["concepts"]:
            key = c.get("board_code")
            if not key or key not in concepts:
                key = name2code.get(c["concept"]) or ("extra:" + c["concept"])
            item = concepts[key]
            is_core = r["code"] in item["leaders"] or (c.get("code") or "") in item["leaders"]
            links.append({
                "code": code, "concept": item["name"],
                "strength": "核心" if is_core else "相关",
                "basis": c.get("reason") or "",
                "evidence_level": "fact", "confidence": 0.85 if is_core else 0.8,
                "valid_from": day, "_src": src_url,
            })
    return concepts, extra, links


def main():
    dry = "--dry" in sys.argv
    boards, uni, recs = load()
    concepts, extra, links = build(boards, uni, recs)
    uni_detail = {u["code"]: u for u in uni}
    n_extra = sum(1 for c in concepts.values() if c["extra"])
    print("板块 %d，补充概念 %d，已抓股票 %d 只（占股票池 %.0f%%），关联 %d 条"
          % (len(boards), n_extra, len(recs), 100.0 * len(recs) / len(uni), len(links)))
    if dry:
        for name, n in sorted(extra.items(), key=lambda x: -x[1])[:12]:
            print("  补充概念 %-16s %d 只" % (name, n))
        return 0

    con = S.connect()
    S.init_db(con)

    # ---------- 1. 来源（先建，后面只用 id 引用）
    t0 = time.time()
    src_board = S.upsert_source(con, {
        "kind": "数据库", "title": "同花顺概念板块列表（%d 个板块）" % len(boards),
        "publisher": "同花顺", "publish_date": FETCH_DATE, "credibility": "B",
        "url": BOARD_PAGE, "locator": "q.10jqka.com.cn/gn/ 概念板块索引",
        "raw_excerpt": "概念板块_同花顺行情中心：共 %d 个概念板块" % len(boards)})[0]
    src_uni = S.upsert_source(con, {
        "kind": "数据库", "title": "沪深北交易所 A 股列表（%d 只）" % len(uni),
        "publisher": "上海/深圳/北京证券交易所", "publish_date": FETCH_DATE, "credibility": "A",
        "url": "https://akshare.akfamily.xyz/data/stock/stock.html#id7",
        "locator": "akshare stock_info_sh_name_code / stock_info_sz_name_code / stock_info_bj_name_code",
        "raw_excerpt": "上交所主板A股+科创板、深交所A股列表、北交所，合计 %d 只（含上市日期）" % len(uni)})[0]
    url2sid = {}
    for r in recs:
        sid = S.upsert_source(con, {
            "kind": "数据库", "title": "同花顺 F10 概念题材 · %s(%s)" % (r["name"], r["code"]),
            "publisher": "同花顺", "publish_date": (r.get("fetched_at") or "")[:10] or FETCH_DATE,
            "credibility": "B", "url": r["url"],
            "locator": "F10「概念题材」页的“概念解析”列（概念名 + 入选理由 + 龙头股）",
            "raw_excerpt": (r["concepts"][0]["reason"][:160] if r["concepts"] else "")})[0]
        url2sid[r["url"]] = sid
    con.commit()
    print("来源 %d 条，用时 %.0fs" % (len(recs) + 2, time.time() - t0), flush=True)

    # ---------- 2. 概念
    bid = con.execute("INSERT INTO batches (date,summary,raw_text,status,created_at)"
                      " VALUES (?,?,?,'ok',?)",
                      (FETCH_DATE, "同花顺概念板块入库：%d 个板块 + %d 个补充概念" % (len(boards), n_extra),
                       "ingest/ths/boards.json + concepts.jsonl", S.now())).lastrowid
    n_new = 0
    for key, c in concepts.items():
        ext = {"board_code": c.get("board_code"), "clid": c.get("clid"),
               "leaders": c.get("leaders") or {}, "stock_count": c["n"],
               "src": "同花顺概念板块" if not c["extra"] else "同花顺 F10（未列入板块列表）"}
        res = S.upsert_concept(con, {
            "name": c["name"], "category": "概念", "ext": ext,
            "keywords": c["name"].replace("(", ",").replace(")", "").replace("（", ",").replace("）", ""),
            "evidence_level": "fact", "confidence": 0.85, "review_status": "pending",
            "source_id": src_board,
        }, bid)
        n_new += 1
    con.commit()
    print("概念写入 %d 个" % n_new, flush=True)

    # ---------- 3. 股票
    have = {r[0] for r in con.execute("SELECT code FROM stocks")}
    added = 0
    for u in uni:
        code = "%s.%s" % (u["code"], u["market"])
        payload = {
            "code": code, "name": u["name"], "market": u["market"],
            "listing_date": (u.get("listing_date") or "").replace("/", "-") or None,
            "evidence_level": "fact", "confidence": 0.95, "review_status": "approved",
            "source_id": src_uni}
        if u.get("industry"):
            payload["industry"] = u["industry"]
        if code in have:
            # 已有股票只补缺失的上市日期，不改名、不覆盖已核验行情与来源
            if payload.get("listing_date"):
                con.execute("UPDATE stocks SET listing_date=?, updated_at=?"
                            " WHERE code=? AND (listing_date IS NULL OR listing_date='')",
                            (payload["listing_date"], S.now(), code))
            continue
        S.upsert_stock(con, payload, bid)
        added += 1
    con.commit()
    print("股票写入 %d 只（库中已有 %d 只仅补上市日期）" % (added, len(have)), flush=True)

    # ---------- 4. 关联（分块入库）
    total = len(links)
    done = 0
    t1 = time.time()
    for i in range(0, total, CHUNK):
        part = links[i:i + CHUNK]
        data = {
            "batch": {"date": FETCH_DATE, "quiet_changelog": True,
                      "summary": "同花顺概念成分股与入选理由 %d-%d / %d" % (i + 1, min(i + CHUNK, total), total),
                      "raw": "ingest/ths/concepts.jsonl"},
            "links": [{k: v for k, v in l.items() if k != "_src"} | {"source_id": url2sid.get(l["_src"])}
                      for l in part],
        }
        rep = S.ingest(con, data)
        n_new_link = rep["report"].get("links", {}).get("new", 0) + rep["report"].get("links", {}).get("updated", 0)
        done += len(part)
        err = len(rep["errors"])
        print("关联 %d/%d（本块新增/更新 %d，错误 %d，用时 %.0fs）"
              % (done, total, n_new_link, err, time.time() - t1), flush=True)
        if err:
            for e in rep["errors"][:3]:
                print("   错误示例:", e["error"][:160])

    con.close()
    print("全部完成，用时 %.0fs" % (time.time() - t0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
