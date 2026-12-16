#!/usr/bin/env bash
# =====================================================================
# 发财数据助手 · 数据库恢复脚本（v9.14 加固，复核第 8 项）
# 用法：bash tools/restore.sh <备份文件.db.gz | 备份文件.db> [--yes]
# 流程：解压到临时库 → 临时库完整校验（integrity_check + foreign_key_check + 关键表）
#       → 全部通过才备份当前库 → 覆盖恢复（先写临时文件再原子 mv）→ 恢复后再校验 → 重新导出快照
# 纪律：任何校验不通过都以非 0 退出码中止，绝不覆盖当前库，也不打印「恢复完成」。
# =====================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB="$ROOT/db/stock.db"
SRC="${1:-}"
ASSUME="${2:-}"

[ -n "$SRC" ] || { echo "用法：bash tools/restore.sh <备份.db.gz|备份.db> [--yes]" >&2; exit 1; }
if [ "$#" -gt 2 ] || { [ -n "$ASSUME" ] && [ "$ASSUME" != "--yes" ]; }; then
  echo "参数过多或第二参数只能是 --yes（一次只能恢复一个备份文件）" >&2; exit 1
fi
[ -f "$SRC" ] || { echo "找不到备份文件：$SRC" >&2; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# 1) 解压（若是 .gz）到临时目录，绝不直接动正式库
if [[ "$SRC" == *.gz ]]; then
  if ! gunzip -c "$SRC" > "$WORK/restore.db"; then
    echo "恢复失败：备份文件解压出错（$SRC），当前库未改动" >&2
    exit 2
  fi
else
  cp "$SRC" "$WORK/restore.db"
fi

# 2) 在临时恢复库上做完整校验：任何一项不通过立即失败退出，当前库一个字节都不动
if ! python3 - "$WORK/restore.db" <<'PY'
import sqlite3, sys
path = sys.argv[1]
con = None
try:
    con = sqlite3.connect(path)
    res = con.execute("PRAGMA integrity_check").fetchone()[0]
    if res != "ok":
        raise SystemExit(f"恢复失败：备份文件 integrity_check 未通过（{res}），当前库未改动")
    bad = con.execute("PRAGMA foreign_key_check").fetchall()
    if bad:
        raise SystemExit(f"恢复失败：备份文件外键检查发现 {len(bad)} 条异常，例如 {bad[:3]}，当前库未改动")
    tabs = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    need = {"stocks", "concepts", "stock_concepts", "sources", "changelog"}
    missing = need - tabs
    if missing:
        raise SystemExit(f"恢复失败：备份缺少关键表 {sorted(missing)}，当前库未改动")
    print("临时恢复库校验通过：integrity_check=ok，外键无异常，表数量 %d" % len(tabs))
finally:
    if con is not None:
        con.close()
PY
then
  exit 3
fi

# 3) 校验通过后才备份当前库（防止误恢复）
SAFETY=""
if [ -f "$DB" ]; then
  SAFETY="$ROOT/backup/pre-restore-$(date +%Y%m%d-%H%M%S).db.gz"
  mkdir -p "$ROOT/backup"
  python3 - "$DB" "$WORK/safety.db" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1]); dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
dst.close(); src.close()
PY
  gzip -9 "$WORK/safety.db"
  mv "$WORK/safety.db.gz" "$SAFETY"
  echo "当前库已备份到：$SAFETY"
fi

# 4) 确认
if [ "$ASSUME" != "--yes" ]; then
  read -r -p "确认用该备份覆盖 $DB ？（输入 yes 继续）" ans
  [ "$ans" = "yes" ] || { echo "已取消"; exit 0; }
fi

# 5) 覆盖恢复：先拷到正式库同目录的临时文件，再原子 mv 替换；旧 WAL/SHM 一并清掉
TMPDB="$DB.restore.tmp"
cp "$WORK/restore.db" "$TMPDB"
rm -f "$DB-wal" "$DB-shm"
mv -f "$TMPDB" "$DB"

# 6) 恢复后再校验正式库：异常则以非 0 退出并指明安全备份位置（不再打印「恢复完成」）
if ! python3 - "$DB" "$SAFETY" <<'PY'
import sqlite3, sys
db, safety = sys.argv[1], sys.argv[2]
con = sqlite3.connect(db)
con.execute("PRAGMA foreign_keys=ON")
bad = con.execute("PRAGMA foreign_key_check").fetchall()
res = con.execute("PRAGMA integrity_check").fetchone()[0]
try:
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
finally:
    con.close()
if bad or res != "ok":
    hint = ("；恢复前的库在 " + safety) if safety else ""
    raise SystemExit(f"恢复后校验失败：integrity_check={res}，外键异常 {len(bad)} 条{hint}")
print("恢复后校验通过：integrity_check=ok，外键无异常")
PY
then
  exit 4
fi

# 7) 重新导出快照
python3 "$ROOT/tools/stockdb.py" export >/dev/null
echo "恢复完成，快照已重新导出：$ROOT/sync/snapshot.json"