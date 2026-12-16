#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""由 batch_spec.py + ingest/raw/*.txt 生成入库批次 JSON。

核心防线：所有 quote（概念定义 / 关联依据 / 事件描述）必须是对应资料正文里的
逐字片段（忽略空白差异），否则报错退出，不生成批次。
"""
import json
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from batch_spec import (CONCEPT_RELATIONS, CONCEPTS, DOCS, EVENTS, FAILED_URLS, LINKS,
                        LINK_FIX, THS_TAG_LINKS, VERIFIED_STOCKS)

ROOT = pathlib.Path(__file__).resolve().parent.parent
RAW = ROOT / "ingest" / "raw"
OUT = ROOT / "ingest" / "2026-12-08_第一批资料.json"
FETCH_DATE = "2026-12-08"

# 股票在正文中的额外匹配词（简称）
EXTRA_MATCH = {
    "300308.SZ": ["旭创"], "300502.SZ": ["新易盛"], "300394.SZ": ["天孚"],
    "300620.SZ": ["光库"], "688205.SH": ["德科立"],
    "COHR.US": ["Coherent"], "LITE.US": ["Lumentum"],
}


def norm(s):
    return re.sub(r"\s+", "", s or "")


def load_doc(doc_id):
    meta = json.loads((RAW / f"{doc_id}.meta.json").read_text("utf-8"))
    txt = (RAW / f"{doc_id}.txt").read_text("utf-8")
    body = txt.split("=" * 60, 1)[1].strip() if "=" * 60 in txt else txt
    return meta, body


def doc_source(doc_id, meta, body):
    pub = (meta.get("datePublished") or "")[:10]
    return {
        "kind": DOCS[doc_id]["kind"],
        "title": meta["title"],
        "publisher": meta.get("publisher") or "Hi189",
        "author": meta.get("author") or "hi189",
        "url": meta.get("url") or f"https://hi189.com/{doc_id}.html",
        "publish_date": pub,
        "raw_excerpt": body[:300],
        "locator": (f"全文；本地存档 ingest/raw/{doc_id}.txt（抓取日 {FETCH_DATE}，"
                    f"页面发布时间取自页面 JSON-LD datePublished={meta.get('datePublished')}）"),
        "credibility": "C",
        "lang": "zh",
    }


def concept_tokens(c):
    toks = {c["name"]}
    base = re.sub(r"[（(].*?[)）]", "", c["name"]).strip()
    if len(base) >= 2:
        toks.add(base)
    for a in (c.get("alias") or "").split(","):
        a = a.strip()
        if len(a) >= 2:
            toks.add(a)
    return sorted(toks)


def main():
    errors, warns = [], []
    docs = {}
    for doc_id in DOCS:
        meta_p = RAW / f"{doc_id}.meta.json"
        if not meta_p.exists():
            errors.append(f"缺少原始资料 {doc_id}")
            continue
        meta, body = load_doc(doc_id)
        docs[doc_id] = (meta, body, norm(body))

    def check_quote(where, doc_id, quote):
        if doc_id not in docs:
            errors.append(f"{where}: 资料 {doc_id} 不存在")
            return False
        if norm(quote) not in docs[doc_id][2]:
            errors.append(f"{where}: 引用片段不在 {doc_id} 原文中 -> {quote[:60]}")
            return False
        return True

    verified = {s["code"]: s for s in VERIFIED_STOCKS}
    concept_names = {c["name"] for c in CONCEPTS}

    # ---------------- concepts
    out_concepts = []
    for c in CONCEPTS:
        ok = check_quote(f"概念[{c['name']}]", c["doc"], c["quote"])
        if not ok:
            continue
        meta, body, _ = docs[c["doc"]]
        out_concepts.append({
            "name": c["name"], "category": c.get("category") or "概念",
            "alias": c.get("alias"), "keywords": c.get("keywords"),
            "definition": c["quote"],
            "evidence_level": "rumor", "confidence": 0.5, "review_status": "pending",
            "source": doc_source(c["doc"], meta, body),
        })

    # ---------------- stocks
    out_stocks = []
    for s in VERIFIED_STOCKS:
        item = {k: v for k, v in s.items() if k != "ext"}
        item["evidence_level"] = "fact"
        item["confidence"] = 0.95
        item["review_status"] = "approved"
        item["ext"] = json.dumps(s.get("ext") or {}, ensure_ascii=False)
        out_stocks.append(item)

    # ---------------- links
    out_links = []
    for ln in LINKS:
        if ln["code"] not in verified:
            errors.append(f"关联[{ln['code']}]: 股票未核验，禁止建关联")
            continue
        if ln["concept"] not in concept_names:
            errors.append(f"关联[{ln['code']}->{ln['concept']}]: 概念未在 CONCEPTS 中定义")
            continue
        if not check_quote(f"关联[{ln['code']}->{ln['concept']}]", ln["doc"], ln["quote"]):
            continue
        meta, body, _ = docs[ln["doc"]]
        out_links.append({
            "code": ln["code"], "concept": ln["concept"], "strength": ln.get("strength") or "相关",
            "basis": ln["quote"], "evidence_level": "rumor", "confidence": 0.5,
            "valid_from": (meta.get("datePublished") or "")[:10] or FETCH_DATE,
            "source": doc_source(ln["doc"], meta, body),
        })
    for code, cname in THS_TAG_LINKS:
        if code not in verified or cname not in concept_names:
            errors.append(f"同花顺标签关联[{code}->{cname}] 校验失败")
            continue
        s = verified[code]
        out_links.append({
            "code": code, "concept": cname, "strength": "相关",
            "basis": f"同花顺个股基本信息的所属行业标签包含「{cname}」",
            "evidence_level": "fact", "confidence": 0.9,
            "valid_from": s["source"]["publish_date"],
            "source": dict(s["source"]),
        })

    # ---------------- events
    out_events = []
    for ev in EVENTS:
        if not check_quote(f"事件[{ev['title']}]", ev["doc"], ev["quote"]):
            continue
        for c in ev.get("concepts") or []:
            if c not in concept_names:
                errors.append(f"事件[{ev['title']}]: 概念 {c} 未定义")
        for code in ev.get("stocks") or []:
            if code not in verified:
                errors.append(f"事件[{ev['title']}]: 股票 {code} 未核验")
        meta, body, _ = docs[ev["doc"]]
        out_events.append({
            "date": ev["date"], "title": ev["title"], "desc": ev["quote"],
            "kind": ev.get("kind") or "其他", "impact": "中性",
            "url": meta.get("url"), "evidence_level": "rumor", "confidence": 0.5,
            "concepts": ev.get("concepts") or [], "stocks": ev.get("stocks") or [],
            "source": doc_source(ev["doc"], meta, body),
        })

    # ---------------- notes
    out_notes = []
    tok_map = {c["name"]: concept_tokens(c) for c in CONCEPTS}
    for doc_id, spec in DOCS.items():
        if doc_id not in docs:
            continue
        meta, body, nbody = docs[doc_id]
        stocks = []
        for code, s in verified.items():
            toks = [s["name"]] + [a.strip() for a in (s.get("alias") or "").split(",") if a.strip()]
            toks += EXTRA_MATCH.get(code, [])
            if any(norm(t) in nbody for t in toks):
                stocks.append(code)
        concepts = []
        for cname, toks in tok_map.items():
            if any(norm(t) in nbody for t in toks):
                concepts.append(cname)
        out_notes.append({
            "date": (meta.get("datePublished") or "")[:10] or FETCH_DATE,
            "type": spec["type"], "title": meta["title"],
            "content": body, "summary": spec["summary"],
            "source_name": "Hi189（" + spec["kind"] + "）",
            "url": meta.get("url"), "importance": 4 if spec["type"] == "调研" else 3,
            "evidence_level": "rumor", "confidence": 0.5,
            "stocks": sorted(set(stocks)), "concepts": sorted(set(concepts)),
            "source": doc_source(doc_id, meta, body),
        })

    if errors:
        print("校验未通过，未生成批次：")
        for e in errors:
            print("  -", e)
        return 1

    # ---------------- 补丁批次：合并被覆盖的关联依据 + 概念关系
    patch_links, patch_rels = [], []
    for q in LINK_FIX["quotes"]:
        check_quote("关联合并", LINK_FIX["doc"], q)
    if not errors:
        meta, body, _ = docs[LINK_FIX["doc"]]
        patch_links.append({
            "code": LINK_FIX["code"], "concept": LINK_FIX["concept"],
            "strength": LINK_FIX["strength"],
            "basis": "；".join(LINK_FIX["quotes"]),
            "evidence_level": "rumor", "confidence": 0.5,
            "valid_from": (meta.get("datePublished") or "")[:10] or FETCH_DATE,
            "reason": "同一股票-概念的两条原文依据合并保留",
            "source": doc_source(LINK_FIX["doc"], meta, body),
        })
    for r in CONCEPT_RELATIONS:
        if r["a"] not in concept_names or r["b"] not in concept_names:
            errors.append(f"概念关系[{r['a']}->{r['b']}] 概念未定义")
            continue
        if not check_quote(f"概念关系[{r['a']}->{r['b']}]", r["doc"], r["quote"]):
            continue
        meta, body, _ = docs[r["doc"]]
        patch_rels.append({
            "a": r["a"], "b": r["b"], "relation": r["relation"], "note": r["quote"],
            "confidence": 0.5, "valid_from": (meta.get("datePublished") or "")[:10] or FETCH_DATE,
            "source": doc_source(r["doc"], meta, body),
        })
    if errors:
        print("补丁校验未通过：")
        for e in errors:
            print("  -", e)
        return 1
    OUT2 = ROOT / "ingest" / "2026-12-08_补丁_关联合并与概念关系.json"
    OUT2.write_text(json.dumps({
        "batch": {"date": FETCH_DATE,
                  "summary": f"补丁：合并关联依据 {len(patch_links)} 条、新增概念关系 {len(patch_rels)} 条",
                  "raw": "同第一批资料原文"},
        "links": patch_links, "concept_relations": patch_rels,
    }, ensure_ascii=False, indent=2), "utf-8")

    batch = {
        "batch": {
            "date": FETCH_DATE,
            "summary": (f"第一批资料入库：{len(out_notes)} 篇 Hi189 原文（专家纪要 3 篇、观点 1 篇、"
                        f"机构汇总 12 篇）；新建概念 {len(out_concepts)} 个、"
                        f"股票 {len(out_stocks)} 只（代码经同花顺/Wind 核验）、"
                        f"关联 {len(out_links)} 条、事件 {len(out_events)} 条。"
                        f"全部记录证据等级为 rumor（来源为二手汇总/专家纪要，未取得一手文件）。"),
            "raw": "ingest/raw/*.html（原文 HTML 与解析文本已本地存档）",
        },
        "stocks": out_stocks,
        "concepts": out_concepts,
        "links": out_links,
        "notes": out_notes,
        "events": out_events,
    }
    OUT.write_text(json.dumps(batch, ensure_ascii=False, indent=2), "utf-8")
    print(json.dumps({
        "ok": True, "out": str(OUT),
        "notes": len(out_notes), "concepts": len(out_concepts), "stocks": len(out_stocks),
        "links": len(out_links), "events": len(out_events),
        "failed_urls": FAILED_URLS,
        "note_concept_bindings": sum(len(n["concepts"]) for n in out_notes),
        "note_stock_bindings": sum(len(n["stocks"]) for n in out_notes),
    }, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
