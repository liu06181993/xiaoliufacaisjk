#!/usr/bin/env bash
# =====================================================================
# 发财数据助手 · 数据库备份脚本
# 用法：bash tools/backup.sh [备份目录] [保留份数]
# 默认：备份到 backup/，保留最近 14 份
# 产出：
#   backup/stock-YYYYmmdd-HHMMSS.db.gz      主库热备份（SQLite backup API，WAL 安全）
#   backup/stock-YYYYmmdd-HHMMSS.snapshot.json  App 快照（可直接给手机同步）
#   backup/stock-YYYYmmdd-HHMMSS.manifest.txt  校验信息（行数 / sha256 / schema 版本）
# =====================================================================
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB="$ROOT/db/stock.db"
OUT="${1:-$ROOT/backup}"
KEEP="${2:-14}"
TS="$(date +%Y%m%d-%H%M%S)"
mkdir -p "$OUT"

[ -f "$DB" ] || { echo "找不到数据库：$DB" >&2; exit 1; }

BASE="$OUT/stock-$TS"
TMP="$BASE.db"

# 1) 热备份（不阻塞读写，保证 WAL 模式下的一致性）
python3 - "$DB" "$TMP" <<'PY'
import sqlite3, sys
src = sqlite3.connect(sys.argv[1])
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
dst.close(); src.close()
PY

# 2) 完整性校验
python3 - "$TMP" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
res = con.execute("PRAGMA integrity_check").fetchone()[0]
if res != "ok":
    raise SystemExit(f"备份完整性校验失败：{res}")
print("integrity_check: ok")
PY

gzip -9 "$TMP"   # 产出 $BASE.db.gz

# 3) 导出 App 快照
python3 "$ROOT/tools/stockdb.py" export >/dev/null
cp "$ROOT/sync/snapshot.json" "$BASE.snapshot.json"

# 4) 校验信息
{
  echo "backup_time: $(date '+%Y-%m-%d %H:%M:%S')"
  echo "db_file: $BASE.db.gz"
  echo "sha256: $(sha256sum "$BASE.db.gz" | cut -d' ' -f1)"
  echo "schema: $(python3 -c "import sqlite3;print(sqlite3.connect('$DB').execute(\"SELECT v FROM meta WHERE k='schema_version'\").fetchone()[0])" 2>/dev/null || echo unknown)"
  echo "--- 行数统计 ---"
  python3 - "$DB" <<'PY'
import sqlite3, sys
con = sqlite3.connect(sys.argv[1])
for t in ("stocks", "concepts", "stock_concepts", "stock_concept_history", "notes", "events",
          "reports", "views", "financials", "metrics", "company_business", "sources",
          "changelog", "batches", "conflicts"):
    try:
        n = con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
    except Exception:
        n = "-"
    print(f"{t}: {n}")
PY
} > "$BASE.manifest.txt"

# 5) 轮转旧备份
ls -1t "$OUT"/stock-*.db.gz 2>/dev/null | tail -n +$((KEEP + 1)) | while read -r f; do
  base="${f%.db.gz}"
  rm -f "$f" "$base.snapshot.json" "$base.manifest.txt"
  echo "已清理旧备份：$(basename "$f")"
done

echo "备份完成：$BASE.db.gz"
echo "快照：$BASE.snapshot.json"
echo "校验：$BASE.manifest.txt"
