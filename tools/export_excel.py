#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导出「同花顺概念 - 成分股 - 入选理由」总表（Excel）。

输出：excel/同花顺概念成分股_YYYY-MM-DD.xlsx
  表1 概念成分股：概念 / 板块代码 / 股票代码 / 股票名称 / 关联强度 / 是否龙头 / 入选理由 / 来源
  表2 概念清单：概念 / 板块代码 / 成分股数 / 龙头股
  表3 股票清单：代码 / 名称 / 市场 / 所属概念数
"""
import datetime
import json
import pathlib
import sqlite3

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

ROOT = pathlib.Path(__file__).resolve().parent.parent
DB = ROOT / "db" / "stock.db"
OUT = ROOT / "excel"
THS = "http://basic.10jqka.com.cn/%"


ILLEGAL = dict.fromkeys(range(0, 9), None)
ILLEGAL.update(dict.fromkeys(range(11, 32), None))


def clean(v):
    """去掉 Excel 不接受的控制字符（同花顺原文偶有 \x02 等）。"""
    if isinstance(v, str):
        return v.translate(ILLEGAL)
    return v


def style_header(ws):
    fill = PatternFill("solid", fgColor="F2F2F7")
    for c in ws[1]:
        c.font = Font(bold=True, size=11, color="1C1C1E")
        c.fill = fill
        c.alignment = Alignment(vertical="center")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    day = datetime.date.today().strftime("%Y-%m-%d")
    path = OUT / f"同花顺概念成分股_{day}.xlsx"
    con = sqlite3.connect(DB)
    con.row_factory = sqlite3.Row

    rows = con.execute("""
        SELECT c.name AS concept, c.ext AS cext, sc.code, s.name AS stock_name,
               sc.strength, sc.basis, src.url AS src_url
        FROM stock_concepts sc
        JOIN concepts c ON c.id = sc.cid
        LEFT JOIN stocks s ON s.code = sc.code
        LEFT JOIN sources src ON src.id = sc.source_id
        WHERE sc.is_active = 1 AND src.url LIKE ?
        ORDER BY c.name, sc.strength='核心' DESC, sc.code
    """, (THS + "%",)).fetchall()
    print("关联 %d 条" % len(rows))

    wb = Workbook(write_only=False)
    ws = wb.active
    ws.title = "概念成分股"
    ws.append(["概念", "板块代码", "股票代码", "股票名称", "关联强度", "是否龙头", "入选理由", "来源"])
    for r in rows:
        ext = {}
        try:
            ext = json.loads(r["cext"] or "{}")
        except Exception:
            pass
        ws.append([clean(r["concept"]), ext.get("board_code") or "", r["code"],
                   clean(r["stock_name"] or ""), r["strength"],
                   "是" if r["strength"] == "核心" else "", clean(r["basis"] or ""),
                   "同花顺 F10 概念解析"])
    style_header(ws)
    for col, w in zip("ABCDEFGH", [22, 12, 13, 16, 10, 9, 80, 20]):
        ws.column_dimensions[col].width = w
    ws.freeze_panes = "A2"

    ws2 = wb.create_sheet("概念清单")
    ws2.append(["概念", "板块代码", "成分股数", "龙头股"])
    cs = con.execute("""SELECT name, ext FROM concepts WHERE id IN
        (SELECT DISTINCT cid FROM stock_concepts) ORDER BY name""").fetchall()
    for c in cs:
        ext = {}
        try:
            ext = json.loads(c["ext"] or "{}")
        except Exception:
            pass
        leaders = ext.get("leaders") or {}
        ws2.append([clean(c["name"]), ext.get("board_code") or "", ext.get("stock_count") or "",
                    clean("、".join(f"{n}({k})" for k, n in leaders.items()))])
    style_header(ws2)
    for col, w in zip("ABCD", [24, 12, 10, 60]):
        ws2.column_dimensions[col].width = w
    ws2.freeze_panes = "A2"

    ws3 = wb.create_sheet("股票清单")
    ws3.append(["股票代码", "股票名称", "市场", "所属概念数", "核心概念数"])
    for s in con.execute("""
        SELECT s.code, s.name, s.market,
               COUNT(sc.cid) AS n,
               SUM(CASE WHEN sc.strength='核心' THEN 1 ELSE 0 END) AS core
        FROM stocks s JOIN stock_concepts sc ON sc.code = s.code AND sc.is_active=1
        GROUP BY s.code ORDER BY n DESC, s.code
    """):
        ws3.append([s["code"], clean(s["name"] or ""), s["market"], s["n"], s["core"]])
    style_header(ws3)
    for col, w in zip("ABCDE", [14, 18, 8, 12, 12]):
        ws3.column_dimensions[col].width = w
    ws3.freeze_panes = "A2"

    # 资料原文摘录（v6）：段落级原文 + 提及的股票/概念 + 来源
    ws4 = wb.create_sheet("资料原文摘录")
    ws4.append(["资料标题", "资料日期", "资料类型", "段落序号", "原文摘录",
                "提及股票", "提及概念", "原文地址", "入库时间"])
    for r in con.execute("""
        SELECT e.id, e.seq, e.text, e.created_at, n.title, n.date, n.type, n.url
        FROM excerpts e JOIN notes n ON n.id = e.nid ORDER BY n.date DESC, n.id, e.seq
    """):
        stocks = "、".join("%s(%s)" % (x["name"] or x["code"], x["code"]) for x in con.execute(
            "SELECT s.name, xs.code FROM excerpt_stocks xs LEFT JOIN stocks s ON s.code=xs.code"
            " WHERE xs.xid=? ORDER BY xs.code", (r["id"],)))
        cpts = "、".join(x["name"] for x in con.execute(
            "SELECT c.name FROM excerpt_concepts xc JOIN concepts c ON c.id=xc.cid"
            " WHERE xc.xid=? ORDER BY c.name", (r["id"],)))
        ws4.append([clean(r["title"] or ""), r["date"] or "", r["type"] or "", r["seq"],
                    clean(r["text"] or ""), clean(stocks), clean(cpts),
                    r["url"] or "", r["created_at"] or ""])
    style_header(ws4)
    for col, w in zip("ABCDEFGHI", [34, 12, 10, 10, 90, 40, 30, 34, 20]):
        ws4.column_dimensions[col].width = w
    ws4.freeze_panes = "A2"

    wb.save(path)
    print("已写出 %s（%.2f MB，%d 行明细）" % (path, path.stat().st_size / 1e6, len(rows)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
