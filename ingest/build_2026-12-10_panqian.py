#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""12/10 盘前资料入库（增量：只写 nid=21 的摘录，老 2,594 条一条不动）。

资料：ingest/raw/2026-12-10_盘前热点事件与昨日复盘.md（用户上传，纯文本，无 URL）
口径：
  * notes.date=2026-12-10、type=盘前纪要、evidence_level=rumor、confidence=0.5（沿用既有口径）
  * sources.kind=用户上传、publisher=未标注、credibility=C、url 留空、locator=文件名
  * 判重：notes.fingerprint = sha256(content) 前 20 位（与既有 20 位格式一致）
  * 摘录：复用 tools/extract_excerpts.py 的 norm_name/_cut/strong_context/split_paragraphs/detect
  * 实体：只用库内 5,585 只股票 + 432 概念的精确名匹配；另加 2 条「代码反查确认」的别名
        万达电影 → 002739.SZ（库内现名：儒意电影）
        信安世纪 → 688201.SH（库内现名：ST信安）

用法：
  python3 ingest/build_2026-12-10_panqian.py --dry-run
  python3 ingest/build_2026-12-10_panqian.py
"""
import argparse
import hashlib
import json
import os
import re
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools"))
DB_PATH = os.path.join(ROOT, "db", "stock.db")
RAW = os.path.join(ROOT, "ingest", "raw", "2026-12-10_盘前热点事件与昨日复盘.md")
LOCATOR = "2026-12-10_盘前热点事件与昨日复盘.md"

import extract_excerpts as X   # noqa: E402

TITLE = "2026/12/10 (早) 盘前热点事件与昨日复盘"
DATE = "2026-12-10"

# 代码反查确认的别名（只用于「资料提及」识别，不写 stock_concepts）
ALIAS = {
    "万达电影": "002739.SZ",
    "信安世纪": "688201.SH",
}

SUMMARY = (
    "【AI 摘要·未核验】12 月 10 日早盘前热点与 12/9 复盘：①昨日热点（消费西安饮食／量子电科网安、大唐电信／"
    "半导体银宝山新／光刻机奥普光电／机器人新坐标）；②美联储加息 25bp 落地至 4.00%–4.25%、2027 年预测中值再"
    "加 50bp，COMEX 金 3858.80 美元（+1.62%）、银 47.16 美元（+3.98%）V 型反转；③美众议院公布 FY2027 NDAA 最新"
    "文本，MATCH／Chip Security Act／BLADE Act 三法案纳入，仍处立法推进阶段（需国会表决＋总统签署），日本新增 6 项"
    "军民两用技术事前通报义务（2027-01-30 施行），外交部 12/9 回应，稀土反制名单；④《流浪地球 3》定档大年初一"
    "（前两部票房 46／40 亿）；⑤行业要闻 8 条（雀巢被黑、元宇宙数字人国标立项、橡胶九年高位、光伏、美参议员拟禁"
    "新建 AI 数据中心一年、BTC 量子破解需 13 台量子机、深圳证监局与上交所稳市）；后半段为昨夜发酵 12 条题材梳理、"
    "个股新增概念 8 条、重要财经信息、今日热点聚焦 8 个板块、以及 20261209 复盘（网安/半导体/机器人/AI 四线）、"
    "德国 12.4GW 储能并网、东方电热液冷、新泉股份、旅游、401(k) 加密新规、Anthropic 政策、宁德时代下调、"
    "圣邦股份、安徽建工、机器人散热、传智教育、安克创新、双环传动、福事特、中国动力、海能达、安孚科技、"
    "良信股份、海南橡胶、中无人机军贸、慧博云通、九号公司、布鲁可、峨眉山 A、大连电瓷、宁波东力/均胜电子/"
    "征和工业交流、CPU×抗量子密码（中国长城/海光信息/综艺股份）等个股纪要。"
)


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    content = open(RAW, encoding="utf-8").read()
    fp = sha(content)[:20]
    print("原文 %d 字符 / %d 行，fingerprint=%s" % (len(content), content.count("\n") + 1, fp))

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    dup = cur.execute("SELECT id FROM notes WHERE fingerprint=?", (fp,)).fetchone()
    if dup:
        print("已存在同指纹资料 nid=%s，退出（幂等）" % dup[0])
        return 0

    # ---------- 词典与识别 ----------
    stocks, us, concepts = X.build_dicts(con)
    pats = X.compile_patterns(stocks, us, concepts)
    code_to_name = {}
    for n, cs in stocks.items():
        for c in cs:
            code_to_name.setdefault(c, n)
    for alias, code in ALIAS.items():
        pats.append((alias, "stock", [code]))

    # 段首「独立名称行」当小标题处理：这类行（「综艺股份」「均胜电子：」「宁波东力」「量子科技」）
    # 只有 4-6 个字，会被 MIN_LEN=18 丢掉，但紧随其后的那段正是讲这只票/这个概念。
    # 判定很硬：整行去掉命中实体和分隔符后必须什么都不剩，才算标题行，避免误挂。
    SEPS = re.compile(r"[：:、，,。;；（）()【】\[\]\s]")

    def paragraphs_all():
        """同 X.split_paragraphs 的切分与偏移口径，但不过滤短段（短段用来识别标题行）。"""
        out, pos = [], 0
        for raw in re.split(r"\n\s*\n", content):
            if not raw.strip():
                pos += len(raw) + 1
                continue
            body = raw.strip()
            st = content.find(body, pos)
            if st < 0:
                st = pos
            pos = st + len(body)
            out.append((body, st, st + len(body)))
        return out

    rows, seq = [], 0
    head_codes, head_cids = set(), set()
    heads = []
    shorts = []
    for text, start, end in paragraphs_all():
        codes, cids = X.detect(text, pats, stocks, code_to_name)
        if len(text) < X.MIN_LEN:
            if not codes and not cids:
                head_codes, head_cids = set(), set()   # 空行/页眉打断标题作用域
                continue
            rest = text
            for pat, kind, payload in pats:
                if pat in text:
                    rest = rest.replace(pat, "")
            if not SEPS.sub("", rest):
                head_codes |= set(codes)
                head_cids |= set(cids)
                heads.append(text)
                continue
            # 短但有内容的枚举行（「1、华为昇腾（苏州科达、慧博云通）」「其他相关公司：飞荣达、朗信电气等」）
            # 也照录：它是资料里真实的一行，且带股票/概念。
            if len(text) >= 8 and re.search(r"[、，,：:（(]", text):
                codes, cids = set(codes), set(cids)
                if head_codes or head_cids:
                    codes |= head_codes
                    cids |= head_cids
                    head_codes, head_cids = set(), set()
                seq += 1
                rows.append((seq, text, start, end, sorted(codes), sorted(cids)))
                shorts.append(text)
                continue
            head_codes, head_cids = set(), set()
            continue
        if X.SKIP_PAT.match(text):
            continue
        codes, cids = set(codes), set(cids)
        if head_codes or head_cids:
            codes |= head_codes
            cids |= head_cids
            head_codes, head_cids = set(), set()
        if not codes and not cids:
            continue
        seq += 1
        rows.append((seq, text, start, end, sorted(codes), sorted(cids)))

    print("标题行归并 %d 行：%s" % (len(heads), "、".join(heads)))
    print("短枚举行收录 %d 行：%s" % (len(shorts), " / ".join(shorts)))

    hit_s = {c for r in rows for c in r[4]}
    hit_c = {c for r in rows for c in r[5]}
    print("摘录 %d 段；股票关联 %d（%d 只）；概念关联 %d（%d 个）"
          % (len(rows), sum(len(r[4]) for r in rows), len(hit_s),
             sum(len(r[5]) for r in rows), len(hit_c)))

    # 偏移自校验：content[start:end] 必须逐字等于 text
    bad = [r for r in rows if content[r[2]:r[3]] != r[1]]
    assert not bad, "偏移不一致 %d 段：%r" % (len(bad), bad[0][1][:60])
    print("切片自校验：%d/%d 段 content[start:end] == text" % (len(rows), len(rows)))

    if args.dry_run:
        return 0

    ts = now()
    src_fp = sha("src|" + content)[:20]
    cur.execute(
        "INSERT INTO sources(kind,title,publisher,author,url,publish_date,raw_excerpt,locator,"
        "credibility,lang,fingerprint,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
        ("用户上传", TITLE, "未标注", None, None, DATE, content[:400], LOCATOR,
         "C", "zh", src_fp, ts, ts))
    sid = cur.lastrowid

    cur.execute(
        "INSERT INTO notes(date,type,title,content,summary,source_id,source_name,url,importance,"
        "fingerprint,evidence_level,confidence,review_status,created_at,updated_at) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (DATE, "盘前纪要", TITLE, content, SUMMARY, sid, "用户上传（未标注）", None, 4,
         fp, "rumor", 0.5, "pending", ts, ts))
    nid = cur.lastrowid
    print("写入 notes nid=%s / sources sid=%s" % (nid, sid))

    ins = 0
    for seq, text, start, end, codes, cids in rows:
        xfp = hashlib.sha1(("%s|%s" % (nid, text)).encode("utf-8")).hexdigest()
        cur.execute(
            "INSERT OR IGNORE INTO excerpts(nid,seq,text,char_start,char_end,kind,fingerprint,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (nid, seq, text, start, end, "资料摘录", xfp, ts, ts))
        xid = cur.lastrowid
        if not xid:
            xid = cur.execute("SELECT id FROM excerpts WHERE fingerprint=?", (xfp,)).fetchone()[0]
        ins += 1
        for c in codes:
            cur.execute("INSERT OR IGNORE INTO excerpt_stocks(xid,code) VALUES(?,?)", (xid, c))
        for c in cids:
            cur.execute("INSERT OR IGNORE INTO excerpt_concepts(xid,cid) VALUES(?,?)", (xid, c))

    cur.execute("INSERT OR IGNORE INTO note_stocks(nid,code) "
                "SELECT DISTINCT e.nid, xs.code FROM excerpts e JOIN excerpt_stocks xs ON xs.xid=e.id "
                "WHERE e.nid=?", (nid,))
    cur.execute("INSERT OR IGNORE INTO note_concepts(nid,cid) "
                "SELECT DISTINCT e.nid, xc.cid FROM excerpts e JOIN excerpt_concepts xc ON xc.xid=e.id "
                "WHERE e.nid=?", (nid,))

    counts = {
        "notes": 1, "sources": 1, "excerpts": ins,
        "excerpt_stocks": sum(len(r[4]) for r in rows),
        "excerpt_concepts": sum(len(r[5]) for r in rows),
        "stocks": len(hit_s), "concepts": len(hit_c),
    }
    cur.execute("INSERT INTO batches(date,summary,counts,status,created_at) VALUES(?,?,?,?,?)",
                (DATE, "12/10 盘前资料入库：%d 段摘录、股票 %d 只、概念 %d 个"
                 % (ins, len(hit_s), len(hit_c)), json.dumps(counts, ensure_ascii=False), "ok", ts))
    bid = cur.lastrowid

    cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ts, "note", str(nid), "create", None, "", TITLE,
                 "用户上传 12/10 盘前资料入库（纯文本，无 URL，摘录 %d 段）" % ins, "ai", bid))
    # 与旧资料的进展关系（详见 conflicts 判定：均判为「进展补充」，不写 conflicts）
    cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ts, "note", "18", "update", "legislative_progress",
                 "Scott 已完成最后签字、三项纳入 NDAA、12/15-18 投票、协商文本 12/8-11 公开",
                 "众议院已公布 FY2027 NDAA 最新文本（MATCH/Chip Security Act/BLADE Act 纳入），"
                 "仍处立法推进阶段；12/9 复盘补充「预计 12/10-11 众议院全院表决、12 月中旬参议院表决、"
                 "圣诞前总统签署」",
                 "进展补充（签字/计划 → 文本公布），非互斥，不建 conflicts", "ai", bid))
    cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ts, "note", "19", "update", "fomc_outcome",
                 "预期：12 月加息 25bp 无悬念，2027 点阵图中位数加息 2 次",
                 "落地：加息 25bp 至 4.00%-4.25%，预测中值显示 2027 年再加 50bp（=2 次）",
                 "预期→兑现，非互斥，不建 conflicts", "ai", bid))

    con.commit()

    print("写入完成：excerpts +%d → 合计 %d；note_stocks=%d；note_concepts=%d"
          % (ins,
             cur.execute("SELECT COUNT(*) FROM excerpts").fetchone()[0],
             cur.execute("SELECT COUNT(*) FROM note_stocks WHERE nid=?", (nid,)).fetchone()[0],
             cur.execute("SELECT COUNT(*) FROM note_concepts WHERE nid=?", (nid,)).fetchone()[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
