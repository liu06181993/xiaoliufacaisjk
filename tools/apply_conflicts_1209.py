#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""登记 2026-12-09 新资料对旧资料的口径覆盖（conflicts + 记录字段 + changelog）。

口径：
  - value_a / value_b 都是两侧资料原文的逐字连续子串，脚本内先用 `in content` 校验，
    任一侧不成立就整条跳过（绝不写「差不多的引文」）。
  - 只登记「同一实体 + 同一字段」的方向/结论相反；证据不足的写进报告，不进 conflicts。
  - 被覆盖的记录字段就地改成新口径（此处载体是 notes.summary 这类派生字段，
    资料正文 notes.content 一律不动），changelog 留 old → new（长文本按 _logv 截到 200 字）。
"""
import sqlite3
import sys

sys.path.insert(0, 'tools')
import stockdb as S

DB = 'db/stock.db'
NEW_NOTE = 18          # 7331 英伟达监管压力升级与美对华芯片管制法案立法进展分析（2026-12-09 08:38）

# (旧 note id, 旧口径逐字片段, 新口径逐字片段, 字段描述)
ITEMS = [
    (13,
     '决定MATCH法案能否成功保留在法案文本中。若保留，然后12月中旬进入两院表决',
     '现任参议院银行委员会主席 Scott 已完成最后签字，确定将三项法案纳入 2026 年国防授权法案（NDAA）',
     'MATCH 法案是否随 NDAA 推进'),
    (16,
     'MATCH法案延后预期升温',
     '2026 年 NDAA 包含三项涉华科技法案，预计 12 月 15-18 日投票',
     'MATCH 法案是否随 NDAA 推进'),
]

UPDATE_NOTE = '（2026-12-09 更新：MATCH 法案已确定纳入 2026 年 NDAA，原口径作废，以 12/9 早《英伟达监管压力升级与美对华芯片管制法案立法进展分析》为准）'


def main():
    con = S.connect()
    S.init_db(con)
    bid = con.execute("SELECT id FROM batches ORDER BY id DESC LIMIT 1").fetchone()[0]
    ok = 0
    for old_id, va, vb, field in ITEMS:
        ca = con.execute("SELECT content FROM notes WHERE id=?", (old_id,)).fetchone()[0]
        cb = con.execute("SELECT content FROM notes WHERE id=?", (NEW_NOTE,)).fetchone()[0]
        assert va in ca, ('旧引文不逐字命中', old_id, va[:40])
        assert vb in cb, ('新引文不逐字命中', NEW_NOTE, vb[:40])
        ts = S.now()
        con.execute("INSERT INTO conflicts (entity_type,entity_id,field,value_a,source_a,value_b,source_b,"
                    "status,resolution,created_at,resolved_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    ('note', str(old_id), field, va, old_id, vb, NEW_NOTE,
                     'resolved', 'new_overrides', ts, ts))
        cid = con.execute("SELECT last_insert_rowid()").fetchone()[0]
        # 被覆盖记录：summary 追加更新说明（正文不动）
        old_sum = con.execute("SELECT summary FROM notes WHERE id=?", (old_id,)).fetchone()[0] or ''
        if UPDATE_NOTE not in old_sum:
            new_sum = old_sum + UPDATE_NOTE
            con.execute("UPDATE notes SET summary=?, updated_at=? WHERE id=?", (new_sum, ts, old_id))
            S._log(con, 'note', str(old_id), 'correct', 'summary', old_sum, new_sum,
                   'MATCH 法案口径被新资料 %d（2026-12-09）覆盖' % NEW_NOTE, 'ai', bid)
        ok += 1
        print('conflict #%d  note %d  %s' % (cid, old_id, field))
    con.commit()
    print('登记冲突 %d 条' % ok)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
