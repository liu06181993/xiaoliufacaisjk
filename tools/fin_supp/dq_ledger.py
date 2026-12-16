#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""DQ 逐项台账（第四批 P2-7）

输入：`tools/fin_supp/dq_unified.py --json <path>` 的完整明细（不是只看 BLOCK 0 / WARN 10 的数字）。
输出：`dq_findings` 一行一条，稳定 finding_id（area + 描述指纹），重复运行只更新 last_seen 与明细，
       不覆盖人工填的 status / root_cause / plan / due_date / close_evidence。

状态语义：
  BLOCK → 待确认（阻断发布，必须处理）
  WARN  → 默认「待评估」，必须逐条写明根因/影响边界/处理计划；确认可接受后由人工改为
          「接受风险」（须负责人、理由、批准时间、复查日期与失效条件），不得默认接受。
  不以 WARN=0 为目标：合理 WARN 允许保留，但要有影响边界与风险接受记录。
"""
import argparse
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / "db" / "stock.db"

# 按 area 给根因/处理建议模板（人工可改；模板只是起点，不是结论）
TEMPLATES = {
    "financials": ("财务表覆盖与期间对齐问题", "主库 fin_supp 采集口径，补全后重跑 DQ", "fin_supp"),
    "quotes": ("行情源单一/清洗标记问题", "接入第二独立源后重算 quality；单源不标 verified", "market"),
    "行业": ("申万行业映射覆盖不足", "补北交所映射或明确排除说明", "market"),
    "主营": ("东财 MBI_RATIO 源值逾界", "保留源值、不裁剪；只做展示提示", "fin_supp"),
    "交集": ("四表交集限制评分上限", "补齐财务覆盖或对缺失维度按规则计缺失", "rec"),
    "口径": ("跨表口径自校验异常", "逐条核对合并口径/期间对齐", "fin_supp"),
    "行业指数": ("行业指数源覆盖/时效", "申万指数日线补齐并校验末根日期", "market"),
    "股息率": ("无可用的权威 TTM 股息率源", "自算 TTM（已实施分红/现价），覆盖不足保持 NULL", "fin_supp"),
    "行业层级": ("行业层级与归属缺口", "按申万两级口径保留，缺口写明不臆造", "market"),
    "板块口径": ("板块缺行业级直接证据（门槛未放宽）", "补行业级政策/研报源；不得用成分股/合成指数凑数", "rec"),
    "规模": ("数据规模信息项", "无需处理", "ops"),
}


def fid(area, msg):
    return "DQ-" + hashlib.sha256((area + "|" + msg).encode("utf-8")).hexdigest()[:10].upper()


def upsert(con, date, findings, affects=None):
    now = date
    n_new = n_upd = 0
    for f in findings:
        area = f.get("area") or "?"
        msg = (f.get("msg") or "").strip()
        if not msg:
            continue
        key = fid(area, msg)
        row = con.execute("SELECT finding_id FROM dq_findings WHERE finding_id=?", (key,)).fetchone()
        sev = f.get("level") or "WARN"
        if sev == "OK":        # 健康项不是待办，不进台账
            continue
        root, plan, owner = TEMPLATES.get(area, ("待分析", "待定", area))
        # 影响记录数：能从证据 SQL 里数就数，数不出留 NULL（不猜）
        aff = None
        ev = f.get("evidence") or ""
        if ev.upper().startswith("SELECT") and ("COUNT" in ev.upper()):
            try:
                aff = con.execute(ev).fetchone()[0]
            except sqlite3.Error:
                aff = None
        if row:
            con.execute("UPDATE dq_findings SET last_seen=?, affected_rows=COALESCE(?,affected_rows), "
                        "description=?, severity=? WHERE finding_id=?",
                        (now, aff, msg, sev, key))
            n_upd += 1
        else:
            con.execute(
                "INSERT INTO dq_findings(finding_id,area,table_field,affected_rows,first_seen,last_seen,"
                "description,scope,affects_conclusion,severity,root_cause,plan,owner_module,acceptance,"
                "due_date,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (key, area, f.get("table_field") or _guess_table(ev), aff, now, now, msg,
                 "数据质量（跨表）", 1 if sev == "BLOCK" else 0, sev, root, plan, owner,
                 "DQ 复跑该条转为 OK 或写入风险接受记录",
                 None, "待确认" if sev == "BLOCK" else "待评估"))
            n_new += 1
    con.commit()
    return n_new, n_upd


def _guess_table(ev):
    import re
    m = re.search(r"FROM\s+([A-Za-z_][A-Za-z0-9_]*)", ev or "", re.I)
    return m.group(1) if m else None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", required=True, help="dq_unified.py --json 的产物")
    ap.add_argument("--db", default=str(DB))
    ap.add_argument("--date", default=None)
    a = ap.parse_args(argv)
    data = json.loads(Path(a.json).read_text("utf-8"))
    con = sqlite3.connect(a.db, isolation_level=None)
    n_new, n_upd = upsert(con, a.date or data.get("date"), data.get("findings") or [])
    print("DQ 台账：新增 %d 条、更新 %d 条（累计 %d 条）" % (
        n_new, n_upd, con.execute("SELECT COUNT(*) FROM dq_findings").fetchone()[0]))
    for r in con.execute("SELECT severity,status,COUNT(*) FROM dq_findings GROUP BY 1,2 ORDER BY 1"):
        print("  %-5s %-8s %d" % tuple(r))
    con.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
