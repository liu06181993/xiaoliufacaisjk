#!/usr/bin/env python3
"""清空数据库中的全部业务数据（保留表结构与 schema 版本）。

用法：python3 tools/reset_db.py [--yes]

说明：
  - 删除 31 张业务表中的所有行（含来源、变更记录、批次、去重、冲突），
    只保留 meta.schema_version，避免结构版本丢失。
  - 清空后执行 VACUUM 回收空间，并做完整性校验。
  - 不动 schema.sql、工具脚本与文档。
"""
import os
import sqlite3
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB = os.path.join(ROOT, "db", "stock.db")

KEEP_META_KEYS = {"schema_version"}


def main():
    if "--yes" not in sys.argv:
        ans = input("确认清空全部业务数据？（输入 yes 继续）").strip()
        if ans != "yes":
            print("已取消")
            return
    con = sqlite3.connect(DB)
    con.execute("PRAGMA foreign_keys=OFF")
    tables = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
    real = [t for t in tables if not t.endswith("_fts") and "_fts_" not in t]
    before = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in real}
    for t in real:
        if t == "meta":
            con.execute("DELETE FROM meta WHERE k NOT IN ({})".format(
                ",".join("?" * len(KEEP_META_KEYS))), tuple(KEEP_META_KEYS))
        else:
            con.execute(f"DELETE FROM {t}")
    con.commit()
    con.execute("VACUUM")
    con.execute("PRAGMA foreign_keys=ON")
    after = {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in real}
    ic = con.execute("PRAGMA integrity_check").fetchone()[0]
    fk = con.execute("PRAGMA foreign_key_check").fetchall()
    con.close()

    print("表".ljust(28), "清空前", "清空后")
    for t in real:
        print(t.ljust(28), str(before[t]).rjust(6), str(after[t]).rjust(6))
    print(f"\nintegrity_check: {ic}；foreign_key_check 异常：{len(fk)}")
    print("剩余行数合计：", sum(after.values()))


if __name__ == "__main__":
    main()
