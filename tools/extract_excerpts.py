#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""资料实体识别与原文摘录提取（schema v6）。

把 notes 里的资料正文按段落切开，逐段识别提到的股票与概念，把原文片段连同
字符位置写入 excerpts / excerpt_stocks / excerpt_concepts。

设计约束（对应用户红线）：
  * text 逐字照录原文，不改写、不概括、不推断；
  * 关联关系只是「资料提及」，不是业务关联，绝不写入 stock_concepts；
  * 每条摘录带 nid（来源资料）、char_start/char_end（引用位置）、created_at/updated_at；
  * 识别只做字面匹配，不做语义推断；证据不足的宁可漏掉。

用法：
  python3 tools/extract_excerpts.py --dry-run     # 只统计与抽样，不写库
  python3 tools/extract_excerpts.py               # 写库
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
DB_PATH = os.path.join(ROOT, "db", "stock.db")

MIN_LEN = 18            # 段落最短字数，过短的多是标题或残留行
MAX_LEN = 420           # 段落最长字数，超长按句号再切
ASCII_RE = re.compile(r"^[\x20-\x7e]+$")

# 明确无信息量的行，直接跳过（不构成对某只股票/概念的描述）
SKIP_PAT = re.compile(
    r"^(非专业交易意见仅供参考|免责声明|风险提示[:：]|以上内容|本文不构成|投资有风险|"
    r"数据来源[:：]|图片来源|版权声明|欢迎关注|扫码|免责声明[:：])")


def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


# 同花顺股票名带排版空格与全角字母（万  科Ａ / 深 赛 格 / 农 产 品），
# 资料正文里写的是「万科A」「深赛格」，直接字面匹配会整只漏掉，需要归一化别名。
_FULL2HALF = {0xFF21 + i: 0x41 + i for i in range(26)}
_FULL2HALF.update({0xFF41 + i: 0x61 + i for i in range(26)})


def norm_name(name):
    """去掉所有空白、把全角字母转半角，作为匹配别名。"""
    if not name:
        return ""
    return re.sub(r"\s+", "", name).translate(_FULL2HALF)



# ---------------------------------------------------------------- 词典
def build_dicts(con):
    stocks = {}
    for code, name in con.execute("SELECT code, name FROM stocks WHERE name IS NOT NULL"):
        if not name:
            continue
        stocks.setdefault(name, []).append(code)
    # 美股按代码字母匹配（如 COHR / LITE）
    us = {}
    for code, name in con.execute("SELECT code, name FROM stocks WHERE market NOT IN ('SZ','SH','BJ')"):
        if code and "." in code:
            us[code.split(".")[0].upper()] = code
    concepts = {}
    for cid, name, alias in con.execute("SELECT id, name, alias FROM concepts"):
        pats = set()
        for raw in (name, alias):
            if not raw:
                continue
            pats.add(raw.strip())
            # 括号内外都作为独立写法：NPO（近封装光学）-> NPO / 近封装光学
            for m in re.finditer(r"[（(]([^（）()]{2,})[）)]", raw):
                pats.add(m.group(1).strip())
            base = re.sub(r"[（(][^（）()]*[）)]", "", raw).strip()
            if len(base) >= 2:
                pats.add(base)
        for p in pats:
            if len(p) >= 2:
                concepts.setdefault(p, set()).add(cid)
    # 归一化别名：同花顺名字里的空格 / 全角字母（万  科Ａ → 万科A）
    for name, codes in list(stocks.items()):
        nn = norm_name(name)
        if len(nn) >= 2 and nn != name:
            stocks.setdefault(nn, [])
            for c in codes:
                if c not in stocks[nn]:
                    stocks[nn].append(c)
    for p, cids in list(concepts.items()):
        np_ = norm_name(p)
        if len(np_) >= 2 and np_ != p:
            concepts.setdefault(np_, set()).update(cids)
    return stocks, us, concepts


# 3 字股票名里与行业词、地名、日常用语重合的，单独列出：
# 这些名字即使出现在条目位置也可能是指行业/地名/数据源，必须有代码或公司后缀佐证。
AMBIGUOUS = {
    "机器人", "太阳能", "太平洋", "老百姓", "指南针", "数字人", "新世界", "新天地", "新城市",
    "新产业", "新经典", "新坐标", "白云山", "张家界", "长白山", "陆家嘴", "连云港", "青岛港",
    "广州港", "宁波港", "天津港", "日照港", "珠海港", "重庆港", "唐山港", "向日葵", "百合花",
    "黑牡丹", "红太阳", "黑芝麻", "步步高", "孩子王", "欢乐家", "值得买", "同花顺", "数据港",
    "人民网", "新华网", "汤姆猫", "生物谷", "电子城", "电科院", "清水源", "探路者", "漫步者",
    "大东方", "大西洋", "大智慧", "大悦城", "大北农", "大名城", "水井坊", "王府井", "獐子岛",
    "火星人", "好上好", "倍轻松", "优刻得", "挖金客", "聚合顺", "聚赛龙", "四方达", "指南针",
    "动力源", "北大荒", "南极光", "外高桥", "多氟多", "夜光明", "大东南", "天下秀", "天地源",
    "天目湖", "天广实", "太阳能", "奇安信", "奥佳华", "奥普特", "威派格", "安德利", "富安娜",
    "富森美", "山外山", "希荻微", "广和通", "广州港", "康比特", "建科院", "建研院", "开普云",
    "徐家汇", "得利斯", "德林海", "思泰克", "怡合达", "恒运昌", "惠而浦", "戈碧迦", "拓尔思",
    "指南针", "斯莱克", "斯迪克", "新亚强", "新国都", "新大正", "新天力", "新威凌", "新安洁",
    "新宏泰", "新宏泽", "新巨丰", "新广益", "新开普", "新开源", "新强联", "新恒汇", "新恒泰",
    "新时达", "新洁能", "新洋丰", "新益昌", "新相微", "新美星", "新莱福", "新赣江", "新迅达",
    "新通联", "新里程", "新金路", "新雷能", "新风光", "新黄浦", "日月明", "易思维", "易普力",
    "易联众", "星帅尔", "星德胜", "映翰通", "普利特", "普莱得", "普莱柯", "普蕊斯", "普路通",
    "景嘉微", "晶华微", "智动力", "智明达", "智立方", "曼卡龙", "有研硅", "木林森", "朱老六",
    "李子园", "来伊份", "杰华特", "杰普特", "杰美特", "柏星龙", "格利尔", "格力博", "格林美",
    "格林达", "格科微", "桂发祥", "梅安森", "梓橦宫", "梦百合", "森麒麟", "楚天龙", "欣旺达",
    "欧普泰", "欧科亿", "欧菲光", "欧陆通", "歌力思", "比亚迪", "民士达", "永安行", "永泰运",
    "永茂泰", "永顺泰", "汇创达", "汇金通", "江化微", "江波龙", "沃尔德", "泉阳泉", "法尔胜",
    "法狮龙", "泰凌微", "泰凯英", "泰恩康", "泰慕士", "泸天化", "派斯林", "派特尔", "浩欧博",
    "海伦哲", "海兰信", "海利尔", "海思科", "海普瑞", "海泰科", "海洋王", "海目星", "海能达",
    "海菲曼", "海达尔", "深信服", "深城交", "深科技", "深科达", "深高速", "溢多利", "潮宏基",
    "澳柯玛", "煌上煌", "燕东微", "爱乐达", "爱仕达", "爱司凯", "爱婴室", "爱施德", "爱柯迪",
    "爱美客", "爱迪特", "牧高笛", "特瑞斯", "特锐德", "狄耐克", "玉禾田", "珀莱雅", "珍宝岛",
    "瑞华泰", "瑞可达", "瑞尔特", "瑞芯微", "瑞迈特", "璞泰来", "甘咨询", "百奥泰", "百瑞吉",
    "百迈科", "皮阿诺", "盈建科", "盈方微", "益诺思", "盛景微", "盟固利", "真视通", "硕贝德",
    "碧水源", "福事特", "福斯特", "福斯达", "福然德", "福瑞达", "福立旺", "福莱特", "福龙马",
    "秋田微", "科净源", "科力尔", "科力远", "科博达", "科士达", "科威尔", "科安达", "科拜尔",
    "科沃斯", "科瑞思", "科达利", "立昂微", "立达信", "竞业达", "精智达", "索菲亚", "红四方",
    "红蜻蜓", "纳百川", "纳芯微", "纽泰格", "维信诺", "维尔利", "维海德", "维通利", "绿岛风",
    "罗普特", "美之高", "美凯龙", "美利云", "美利信", "美德乐", "美思德", "美盈森", "美芯晟",
    "美诺华", "美迪凯", "美迪西", "翔丰华", "老凤祥", "舒泰神", "航宇微", "艾力斯", "艾可蓝",
    "艾布鲁", "艾比森", "艾能聚", "艾芬达", "芯朋微", "芯源微", "芯瑞达", "苏交科", "苏博特",
    "苏美达", "若羽臣", "英华特", "英可瑞", "英威腾", "英思特", "英搏尔", "英洛华", "英派斯",
    "英维克", "英诺特", "英集芯", "英飞特", "药易购", "菲利华", "菲沃泰", "蘅东光", "蜂助手",
    "裕太微", "西上海", "西大门", "西高院", "设研院", "诺唯赞", "诺思格", "豪尔赛", "贝因美",
    "贝斯特", "贝斯美", "贝泰妮", "贝特利", "贝特瑞", "赛力斯", "赛恩斯", "赛福天", "赢时胜",
    "赤天化", "超频三", "跨境通", "轻纺城", "达仁堂", "迅捷兴", "迈信林", "迪威尔", "迪生力",
    "通达海", "道道全", "酒鬼酒", "金三江", "金信诺", "金力泰", "金太阳", "金奥博", "金徽酒",
    "金新农", "金橙子", "金正大", "金海通", "金现代", "金百泽", "金诚信", "金达威", "金达莱",
    "金迪克", "金银河", "金麒麟", "金龙羽", "金龙鱼", "鑫宏业", "鑫汇科", "钶锐锶", "铂力特",
    "铭利达", "银之杰", "锴威特", "长盈通", "阿为特", "阿尔特", "阿拉丁", "阿特斯", "阿石创",
    "阿科力", "阿莱德", "雅戈尔", "雅葆轩", "雪迪龙", "雷尔伟", "雷迪克", "霍莱沃", "风语筑",
    "飞亚达", "飞利信", "飞力达", "飞荣达", "香飘飘", "马应龙", "驱动力", "骏鼎达", "高伟达",
    "高新兴", "鸿仕达", "鸿富瀚", "鸿富诚", "鸿日达", "麦澜德", "鼎熔岩", "鼎际得", "龙利得",
}

# 地名 / 交通设施 / 景区型名称：文中常指地点而非上市公司。
# 这类名称要求「条目式位置」或「公司后缀」或「同段出现代码」才认定为股票。
PLACE_LIKE_RE = re.compile(r"(临港|机场|高速|铁路|旅游|港口|港务|远洋|海运|地铁|隧道|新区|景区|大桥)")

COMPANY_SUFFIX = r"(公司|股份|集团|科技|电子|实业|控股|有限|微电子|光电|智能|材料|生物|医药|能源|装备)"


def strong_context(text, name):
    """条目式位置：【名称】、序号、名称：、名称（代码），或「：A、B、C」式的并列枚举。"""
    m = re.match(r"^[\s\-\*•·]*(\d{1,3}\s*[、.．)]\s*)?[【「\[（(]?\s*"
                 + re.escape(name) + r"\s*[】」\]）)]?\s*[：:，,、]", text)
    if m:
        return "entry"
    if re.search(re.escape(name) + COMPANY_SUFFIX, text):
        return "suffix"
    # 并列枚举：前后都是顿号/逗号/冒号/括号，说明它是列举中的一个条目
    if re.search(r"[：:、，,（(【\[「]\s?" + re.escape(name) + r"\s?[、，,）)】\]」]", text):
        return "list"
    return ""


def compile_patterns(stocks, us, concepts):
    """返回 [(pattern, kind, payload)]，中文按子串，ASCII 按词边界。"""
    pats = []
    for name, codes in stocks.items():
        pats.append((name, "stock", codes))
    for tick, code in us.items():
        pats.append((tick, "stock", [code]))
    for pat, cids in concepts.items():
        pats.append((pat, "concept", sorted(cids)))
    return pats


def find_all(text, pat):
    """返回 pattern 在 text 中出现的所有位置。"""
    if ASCII_RE.match(pat):
        # 纯 ASCII 用词边界，避免 AI 命中 AIG、CXL 命中 CXLP
        m = re.finditer(r"(?<![A-Za-z0-9])" + re.escape(pat) + r"(?![A-Za-z0-9])",
                        text, flags=re.IGNORECASE)
        return [x.start() for x in m]
    out = []
    i = text.find(pat)
    while i >= 0:
        out.append(i)
        i = text.find(pat, i + 1)
    return out


# ---------------------------------------------------------------- 分段
def _cut(raw, start):
    """把一段原文切成 (去首尾空白的正文, 精确 char_start, char_end)。

    偏移必须指向 strip 之后的正文，否则 App 里 content.slice(start,end) != text。
    """
    lead = len(raw) - len(raw.lstrip())
    body = raw.strip()
    s = start + lead
    return body, s, s + len(body)


def split_paragraphs(content):
    """按空行切段；超长段按句号再切。返回 [(text, start, end)]，切片与 text 严格一致。"""
    out = []
    pos = 0
    for raw in re.split(r"\n\s*\n", content):
        if not raw.strip():
            pos += len(raw) + 1
            continue
        body = raw.strip()
        start = content.find(body, pos)
        if start < 0:
            start = pos
        pos = start + len(body)
        if len(body) < MIN_LEN or SKIP_PAT.match(body):
            continue
        if len(body) <= MAX_LEN:
            out.append((body, start, start + len(body)))
            continue
        # 超长：在已 strip 的 body 上按句号/分号切块，偏移相对 body 起点累计
        cur = []
        cur_off = 0
        cur_len = 0
        off = 0
        for piece in re.split(r"(?<=[。；;！!])", body):
            if not piece:
                continue
            if not cur:
                cur_off = off
            cur.append(piece)
            cur_len += len(piece)
            off += len(piece)
            if cur_len >= MAX_LEN:
                txt, s, e = _cut("".join(cur), start + cur_off)
                if len(txt) >= MIN_LEN and not SKIP_PAT.match(txt):
                    out.append((txt, s, e))
                cur, cur_len = [], 0
        if cur:
            txt, s, e = _cut("".join(cur), start + cur_off)
            if len(txt) >= MIN_LEN and not SKIP_PAT.match(txt):
                out.append((txt, s, e))
    return out


# ---------------------------------------------------------------- 识别
CODE_RE = re.compile(r"(?<![0-9])(\d{6})(?![0-9])")
CODE_DOT_RE = re.compile(r"(?<![0-9])(\d{6})\.(SZ|SH|BJ)(?![0-9])")
CODE_BRACKET_RE = re.compile(r"[（(]\s*(\d{6})(?:\.(?:SZ|SH|BJ))?\s*[）)]")


def detect(text, pats, name_to_codes, code_to_name):
    """返回 (stock_codes, concept_ids)。只做字面匹配，不做推断。"""
    codes = set()
    cids = set()
    name_hits = {}          # code -> 该股票名是否以强语境出现
    for pat, kind, payload in pats:
        hits = find_all(text, pat)
        if not hits:
            continue
        if kind == "stock":
            ctx = strong_context(text, pat)
            for c in payload:
                if pat in AMBIGUOUS:
                    # 通用词 / 日常用语：必须是公司后缀，或同段出现代码
                    if ctx == "suffix":
                        codes.add(c)
                    else:
                        name_hits.setdefault(c, False)
                elif len(pat) <= 3 or PLACE_LIKE_RE.search(pat):
                    # 3 字名与地名设施型：需条目式位置或公司后缀
                    if ctx:
                        codes.add(c)
                else:
                    codes.add(c)
        else:
            for c in payload:
                cids.add(c)
    # 代码佐证：括号代码 / 带市场后缀代码 直接采纳；裸 6 位数字需同段已有该股票名
    for m in CODE_BRACKET_RE.finditer(text):
        c = m.group(1)
        if c in code_to_name:
            codes.add(c)
    for m in CODE_DOT_RE.finditer(text):
        c = m.group(1)
        if c in code_to_name:
            codes.add(c)
    if codes:
        # 同段裸数字：只有当该股票名已在本段出现（或已在括号/后缀形式出现）才补
        pass
    for m in CODE_RE.finditer(text):
        c = m.group(1)
        if c not in code_to_name:
            continue
        nm = code_to_name[c]
        if nm and nm in text:
            codes.add(c)
    # 歧义名：同段出现其代码即确证
    for c in list(name_hits):
        if re.search(r"(?<![0-9])" + re.escape(c[:6]) + r"(?![0-9])", text):
            codes.add(c)
    return sorted(codes), sorted(cids)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--sample", type=int, default=12)
    args = ap.parse_args()

    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    stocks, us, concepts = build_dicts(con)
    pats = compile_patterns(stocks, us, concepts)
    code_to_name = {c: n for n, cs in stocks.items() for c in cs}

    notes = con.execute("SELECT id, title, content, url, date FROM notes ORDER BY id").fetchall()
    print("资料 %d 篇，股票词典 %d 条，概念词典 %d 条，匹配模式 %d 条"
          % (len(notes), len(stocks), len(concepts), len(pats)))

    rows = []          # (nid, seq, text, start, end, codes, cids)
    for n in notes:
        content = n["content"] or ""
        paras = split_paragraphs(content)
        seq = 0
        for text, start, end in paras:
            codes, cids = detect(text, pats, stocks, code_to_name)
            if not codes and not cids:
                continue
            seq += 1
            rows.append((n["id"], seq, text, start, end, codes, cids))

    n_x = len(rows)
    n_xs = sum(len(r[5]) for r in rows)
    n_xc = sum(len(r[6]) for r in rows)
    hit_stocks = {c for r in rows for c in r[5]}
    hit_concepts = {c for r in rows for c in r[6]}
    print("摘录 %d 段；股票关联 %d 条（涉及 %d 只股票）；概念关联 %d 条（涉及 %d 个概念）"
          % (n_x, n_xs, len(hit_stocks), n_xc, len(hit_concepts)))

    if args.dry_run:
        import random
        random.seed(7)
        for r in random.sample(rows, min(args.sample, len(rows))):
            nid, seq, text, s, e, codes, cids = r
            nm = [code_to_name.get(c, c) for c in codes]
            cn = [con.execute("SELECT name FROM concepts WHERE id=?", (c,)).fetchone()[0] for c in cids]
            print("\n[nid=%s seq=%s] %s" % (nid, seq, text[:150].replace("\n", " ")))
            print("   股票:", "、".join(nm) or "—")
            print("   概念:", "、".join(cn) or "—")
        return 0

    ts = now()
    cur = con.cursor()
    cur.execute("DELETE FROM excerpt_stocks")
    cur.execute("DELETE FROM excerpt_concepts")
    cur.execute("DELETE FROM excerpts")
    ins = 0
    for nid, seq, text, s, e, codes, cids in rows:
        fp = hashlib.sha1(("%s|%s" % (nid, text)).encode("utf-8")).hexdigest()
        cur.execute(
            "INSERT OR IGNORE INTO excerpts(nid,seq,text,char_start,char_end,kind,fingerprint,"
            "created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
            (nid, seq, text, s, e, "资料摘录", fp, ts, ts))
        xid = cur.lastrowid
        if not xid:
            xid = cur.execute("SELECT id FROM excerpts WHERE fingerprint=?", (fp,)).fetchone()[0]
        ins += 1
        for c in codes:
            cur.execute("INSERT OR IGNORE INTO excerpt_stocks(xid,code) VALUES(?,?)", (xid, c))
        for c in cids:
            cur.execute("INSERT OR IGNORE INTO excerpt_concepts(xid,cid) VALUES(?,?)", (xid, c))

    # 资料级关联：由摘录汇总，保持 note_stocks / note_concepts 与摘录一致
    cur.execute("DELETE FROM note_stocks")
    cur.execute("DELETE FROM note_concepts")
    cur.execute("""INSERT OR IGNORE INTO note_stocks(nid,code)
                   SELECT DISTINCT e.nid, xs.code FROM excerpts e JOIN excerpt_stocks xs ON xs.xid=e.id""")
    cur.execute("""INSERT OR IGNORE INTO note_concepts(nid,cid)
                   SELECT DISTINCT e.nid, xc.cid FROM excerpts e JOIN excerpt_concepts xc ON xc.xid=e.id""")

    cur.execute("INSERT INTO batches(date,summary,counts,status,created_at) VALUES(?,?,?,?,?)",
                (time.strftime("%Y-%m-%d"),
                 "资料原文摘录：%d 段，股票关联 %d，概念关联 %d" % (n_x, n_xs, n_xc),
                 json.dumps({"excerpts": n_x, "excerpt_stocks": n_xs, "excerpt_concepts": n_xc},
                            ensure_ascii=False),
                 "done", ts))
    bid = cur.lastrowid
    cur.execute("INSERT INTO changelog(ts,entity_type,entity_id,action,field,old_value,new_value,"
                "reason,actor,batch_id) VALUES(?,?,?,?,?,?,?,?,?,?)",
                (ts, "excerpt", "all", "create", None, "", "提取原文摘录 %d 段" % n_x,
                 "资料实体识别（字面匹配，不做推断）", "ai", bid))
    con.commit()

    print("已写入 excerpts=%d excerpt_stocks=%d excerpt_concepts=%d"
          % (cur.execute("SELECT COUNT(*) FROM excerpts").fetchone()[0],
             cur.execute("SELECT COUNT(*) FROM excerpt_stocks").fetchone()[0],
             cur.execute("SELECT COUNT(*) FROM excerpt_concepts").fetchone()[0]))
    print("note_stocks=%d note_concepts=%d"
          % (cur.execute("SELECT COUNT(*) FROM note_stocks").fetchone()[0],
             cur.execute("SELECT COUNT(*) FROM note_concepts").fetchone()[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
