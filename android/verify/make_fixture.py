#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
「资料原文摘录」合成测试夹具生成器。

只读参考：``sync/mobile/core.json``（绝不写回 sync/）。
在内存里注入三个顶层数组，覆盖契约第 1 节要求的边界情况，
产物写到本目录（android/verify/）：

  - ``fixture.json``  可直接写入页面 IndexedDB（库名 stockdb / objectStore kv / key snapshot）的快照
  - ``expected.json`` 期望值清单：每篇资料应有几条摘录、每只股票/概念被几条摘录提及、被丢弃的脏记录数

边界覆盖（与契约第 5 节、验收标准一一对应）：
  1. 缺字段：缺 text、缺 kind、缺 seq
  2. nid 非法：null、"abc"、指向不存在的资料 999999（均应丢弃）
  3. id 缺失：用 x_${nid}_${seq} 兜底键（契约 §3）
  4. seq 缺失；同一资料两条摘录 seq 相同（重复）
  5. 未知 kind："research_note"（原样显示，不抛异常）；kind=null
  6. 超长文本（约 300+ 字）
  7. 含 HTML 标签 / 双引号 / 单引号 / & 符号（验证 esc() 转义，页面不出现裸标签）
  8. char_start / char_end 为 null；另有非数字位置（规范化后置 null）
  9. 孤立 xid 引用（mention 行指向不存在的摘录）；code/cid 为空
 10. 重复提及：同一 (xid, code) / (xid, cid) 两行，去重后只计一次
 11. 同一篇资料多条摘录；至少 2 篇资料有摘录；至少 3 只股票、3 个概念被提及
 12. 限量展开路径：故意造一篇 25 条摘录的资料（>20），一只股票 / 一个概念被 28 条摘录提及（>20），
     覆盖「默认渲染前 20 条 + data-exc=expand 展开全部」。

运行：
    python3 make_fixture.py
"""

import json
import os
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.abspath(os.path.join(HERE, "..", ".."))
SRC = os.path.join(PROJ, "sync", "mobile", "core.json")
OUT_FIX = os.path.join(HERE, "fixture.json")
OUT_EXP = os.path.join(HERE, "expected.json")

# 资料 12 故意造 25 条摘录（>20），用于限量展开路径
BIG_NOTE = 12
BIG_NOTE_EXCERPTS = 25


def main():
    with open(SRC, encoding="utf-8") as f:
        snap = json.load(f)

    notes = {n["id"]: n for n in snap["notes"]}
    stock_codes = {s["code"] for s in snap["stocks"]}
    concept_ids = {c["id"] for c in snap["concepts"]}

    # 选定实体（必须真实存在于 core.json，避免断言打到空壳实体）
    chosen_stocks = [c for c in ("300308.SZ", "000001.SZ", "688205.SH") if c in stock_codes]
    chosen_concepts = [i for i in (22, 26, 35) if i in concept_ids]
    assert len(chosen_stocks) >= 3, f"股票样本不足: {chosen_stocks}"
    assert len(chosen_concepts) >= 3, f"概念样本不足: {chosen_concepts}"
    A, B, C = chosen_stocks
    K22, K26, K35 = chosen_concepts

    stock_name = {s["code"]: s.get("name", "") for s in snap["stocks"]}
    concept_name = {c["id"]: c.get("name", "") for c in snap["concepts"]}

    long_text = "超长文本段落：" + "行情震荡、板块轮动、资金切换、个股分化。" * 40
    html_text = (
        "含 HTML 与引号：<b>加粗片段</b> “双引号” ‘单引号’ & 符号，"
        "以及 <script>alert(1)</script> 与 <img src=x onerror=alert(1)>。"
    )

    excerpts = []

    def add(**kw):
        excerpts.append(kw)

    # ---- 资料 16：3 条有效摘录 -------------------------------------------------
    add(id=1001, nid=16, seq=1,
        text="本机复盘摘录：人形机器人产业链进展，相关表述仅为资料原文引用。",
        char_start=12, char_end=48, kind="industry")
    add(id=1002, nid=16, seq=2, text=html_text,
        char_start=None, char_end=None, kind=None)                 # kind 缺失 / char 位置 null
    add(id=1003, nid=16, seq=2, text=long_text,                    # seq 重复 + 超长文本
        char_start=None, char_end="not-a-number",                  # 非数字位置 → 规范化 null
        kind="research_note")                                      # 未知 kind

    # ---- 资料 15：2 条有效摘录 -------------------------------------------------
    add(id=1004, nid=15, seq=1,
        text="华为数据通信产品涨价，提及光迅科技、共进股份等个股表现。",
        char_start=5, char_end=40, kind="news")
    add(id=1005, nid=15, seq=None,                                 # seq 缺失
        text="无排序序号的兜底摘录，字符位置留空。",
        char_start=None, char_end=None, kind="news")

    # ---- 资料 14：2 条有效摘录（含 id 缺失兜底） --------------------------------
    add(id=1006, nid=14, seq=1,
        text="大消费与酒类板块复盘摘录，原文提及相关个股。",
        char_start=0, char_end=22, kind="market")
    add(nid=14, seq=3, text="无 id 的兜底摘录，内部键由数据层按 nid+seq 生成。",  # id 缺失
        char_start=None, char_end=None, kind="market")

    # ---- 资料 12：25 条有效摘录（限量展开路径） --------------------------------
    big_ids = []
    for i in range(1, BIG_NOTE_EXCERPTS + 1):
        xid = 3000 + i
        big_ids.append(xid)
        add(id=xid, nid=BIG_NOTE, seq=i,
            text=f"资料 12 第 {i} 条摘录：复盘记录中被原文引用的片段，用于验证默认 20 条限量与展开全部。",
            char_start=(i - 1) * 10, char_end=(i - 1) * 10 + 18, kind="market")

    # ---- 脏数据：应被数据层丢弃并计入 dropped -----------------------------------
    add(id=2001, nid=None, seq=1, text="nid 为空，应丢弃。",
        char_start=None, char_end=None, kind="x")
    add(id=2002, nid="abc", seq=1, text="nid 非数字，应丢弃。",
        char_start=None, char_end=None, kind="x")
    add(id=2003, nid=999999, seq=1, text="nid 指向不存在的资料，应丢弃。",
        char_start=None, char_end=None, kind="x")
    add(id=2004, nid=14, seq=4,                                     # 缺 text 字段（保留，展示占位文案）
        char_start=None, char_end=None, kind="x")

    # ---- 摘录-股票提及 -----------------------------------------------------------
    excerpt_stocks = [
        {"xid": 1001, "code": A},
        {"xid": 1002, "code": A},
        {"xid": 1002, "code": A},          # 重复提及 → 去重后只计一次
        {"xid": 1003, "code": B},
        {"xid": 1003, "code": C},
        {"xid": 1004, "code": A},
        {"xid": 1005, "code": B},
        {"xid": 1006, "code": C},
    ]
    for xid in big_ids:                    # 25 条全部提及 A → A 共 28 次（>20）
        excerpt_stocks.append({"xid": xid, "code": A})
    # 孤立 / 脏引用（应丢弃）
    excerpt_stocks += [
        {"xid": 8888, "code": A},
        {"xid": 1001, "code": ""},
    ]

    # ---- 摘录-概念提及 -----------------------------------------------------------
    excerpt_concepts = [
        {"xid": 1001, "cid": K22},
        {"xid": 1002, "cid": K26},
        {"xid": 1003, "cid": K22},
        {"xid": 1003, "cid": K35},
        {"xid": 1004, "cid": K26},
        {"xid": 1005, "cid": K35},
        {"xid": 1006, "cid": K22},
    ]
    for xid in big_ids:                    # 25 条全部提及 K22 → K22 共 28 次（>20）
        excerpt_concepts.append({"xid": xid, "cid": K22})
    # 孤立 / 脏引用（应丢弃）
    excerpt_concepts += [
        {"xid": 8888, "cid": K26},
        {"xid": 1004, "cid": ""},
    ]

    # 注入快照（先清掉源里可能已存在的同名数组，保证夹具确定性）
    for key in ("excerpts", "excerpt_stocks", "excerpt_concepts"):
        snap.pop(key, None)
    snap["excerpts"] = excerpts
    snap["excerpt_stocks"] = excerpt_stocks
    snap["excerpt_concepts"] = excerpt_concepts

    # ---- 期望值（按契约 §3 规范化口径推算） -------------------------------------
    expected_notes = {
        "16": {"excerpts": 3, "title": notes[16]["title"]},
        "15": {"excerpts": 2, "title": notes[15]["title"]},
        "14": {"excerpts": 2, "title": notes[14]["title"]},
        "12": {"excerpts": BIG_NOTE_EXCERPTS, "title": notes[12]["title"]},
        "13": {"excerpts": 0, "title": notes[13]["title"]},   # 对照：无摘录的资料
    }
    expected_stocks = {
        A: {"mentions": 3 + BIG_NOTE_EXCERPTS, "name": stock_name[A]},
        B: {"mentions": 2, "name": stock_name[B]},
        C: {"mentions": 2, "name": stock_name[C]},
    }
    expected_concepts = {
        str(K22): {"mentions": 3 + BIG_NOTE_EXCERPTS, "name": concept_name[K22]},
        str(K26): {"mentions": 2, "name": concept_name[K26]},
        str(K35): {"mentions": 2, "name": concept_name[K35]},
    }

    expected = {
        "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "source_core": "sync/mobile/core.json",
        "fixture_file": "fixture.json",
        "note_ids_with_excerpts": [16, 15, 14, BIG_NOTE],
        "notes": expected_notes,
        "stocks": expected_stocks,
        "concepts": expected_concepts,
        "dropped": {"excerpts": 3, "mentions": 4},
        "limit": {"default_render": 20, "expand_attr": "data-exc=expand"},
        "boundary_coverage": [
            "缺 text/kind/seq 字段",
            "nid 为空 / 非数字 / 指向未知资料",
            "id 缺失兜底",
            "seq 缺失与重复",
            "未知 kind 原样显示",
            "超长文本",
            "HTML 标签与引号字符（转义）",
            "char_start/char_end 为 null 或非数字",
            "孤立 xid 引用",
            "重复提及去重",
            "同一资料多条摘录",
            "至少 2 篇资料有摘录",
            "至少 3 只股票、3 个概念被提及",
            "默认 20 条限量 + 展开全部（资料 / 股票 / 概念）",
        ],
        "notes_normalization": (
            "nid 为空/非数字/未知资料的摘录计入 dropped；mention 行 xid 找不到摘录或 code/cid 为空计入 dropped；"
            "同一 (xid, code)/(xid, cid) 去重。"
        ),
    }

    with open(OUT_FIX, "w", encoding="utf-8") as f:
        json.dump(snap, f, ensure_ascii=False)
    with open(OUT_EXP, "w", encoding="utf-8") as f:
        json.dump(expected, f, ensure_ascii=False, indent=2)

    kept = 3 + 2 + 2 + BIG_NOTE_EXCERPTS
    print(f"[ok] fixture -> {OUT_FIX} ({os.path.getsize(OUT_FIX) / 1024:.1f} KiB)")
    print(f"[ok] expected -> {OUT_EXP}")
    print(f"[info] 摘录 {len(excerpts)} 条（有效 {kept} / 脏数据 3），"
          f"股票提及 {len(excerpt_stocks)} 行，概念提及 {len(excerpt_concepts)} 行")


if __name__ == "__main__":
    main()
