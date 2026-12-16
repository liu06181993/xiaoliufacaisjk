#!/usr/bin/env bash
# 每日流水线：行情迁移采集 → 研报迁移/校验/入库 → 导出 kernel/docs/分片 → 回填 URL → 离线全量包
#
# 用法：
#   bash tools/report_agent/daily_pipeline.sh --input pack.json
#   bash tools/report_agent/daily_pipeline.sh --input pack.json --date 2026-12-09
#   bash tools/report_agent/daily_pipeline.sh --input pack.json --urls sync/mobile/urls_1210_v62.json
#   bash tools/report_agent/daily_pipeline.sh --skip-ingest      # 只重跑导出链，不入库
#   bash tools/report_agent/daily_pipeline.sh --skip-market      # 跳过行情采集
#
# 说明：
#   - migrate_market_v10.py / migrate_market_v11.py / migrate_reports_v9.py 幂等，可反复跑；
#   - ingest/market/pull.py 由采集侧提供：缺失或失败只告警并继续，不中断整条流水线，
#     但退出码会反映「有步骤失败」；
#   - ingest_reports.py 幂等，同一份包连跑两次第二次新增 0；
#   - 分片 URL 文件缺失时只给提示并退出 3，不会中途崩掉；
#   - 本脚本只做串联，不修改任何既有脚本。
set -u

ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

INPUT=""
SKIP_INGEST=0
SKIP_MARKET=0
TRADE_DATE=""
URLS="sync/mobile/urls_1210_v62.json"
FAIL=0

while [ $# -gt 0 ]; do
  case "$1" in
    --input)       INPUT="${2:-}"; shift 2 ;;
    --skip-ingest) SKIP_INGEST=1; shift ;;
    --skip-market) SKIP_MARKET=1; shift ;;
    --date)        TRADE_DATE="${2:-}"; shift 2 ;;
    --urls)        URLS="${2:-}"; shift 2 ;;
    -h|--help)
      sed -n '2,13p' "$0"
      exit 0 ;;
    *)
      echo "未知参数：$1（可用 --input / --skip-ingest / --skip-market / --date / --urls）"
      exit 2 ;;
  esac
done

PY="${PYTHON:-python3}"

# ============ 1. 行情快照 + 龙虎榜（可 --skip-market 跳过；失败告警不中断，记入 FAIL）============
if [ "$SKIP_MARKET" -eq 0 ]; then
  echo "== 1/6 行情库迁移（幂等） =="
  if ! $PY tools/migrate_market_v11.py; then
    echo "告警：migrate_market_v11.py（含 v10 建表 + 市值列）失败，继续后续步骤"
    FAIL=1
  fi
  echo "== 2/6 行情采集（腾讯批量行情 + 东财龙虎榜） =="
  if [ -f "ingest/market/pull.py" ]; then
    if [ -n "$TRADE_DATE" ]; then
      if ! $PY ingest/market/pull.py --date "$TRADE_DATE"; then
        echo "告警：ingest/market/pull.py 失败（date=$TRADE_DATE），继续后续步骤"
        FAIL=1
      fi
    else
      if ! $PY ingest/market/pull.py; then
        echo "告警：ingest/market/pull.py 失败，继续后续步骤"
        FAIL=1
      fi
    fi
  else
    echo "告警：未找到 ingest/market/pull.py，跳过行情采集（采集侧脚本就位后自动生效）"
    FAIL=1
  fi
else
  echo "== 1/6 跳过行情采集（--skip-market） =="
fi

# ============ 2. 研报迁移 / 校验 / 入库 ============
if [ "$SKIP_INGEST" -eq 0 ]; then
  if [ -z "$INPUT" ]; then
    echo "错误：未提供 --input；只重跑导出链请加 --skip-ingest"
    exit 2
  fi
  echo "== 3/6 研报库迁移（幂等） =="
  $PY tools/migrate_reports_v9.py || exit 1
  echo "== 4/6 校验研报包：$INPUT =="
  $PY tools/report_agent/validate_pack.py "$INPUT" || exit 1
  echo "== 研报入库 =="
  $PY tools/report_agent/ingest_reports.py --input "$INPUT" || exit 1
else
  echo "== 3/6 跳过研报入库（--skip-ingest） =="
fi

# ============ 3. 导出链 ============
echo "== 5/6 导出 kernel / docs / 47 分片 =="
$PY tools/export_mobile.py || exit 1

echo "== 6/6 回填分片 URL 并打离线全量包 =="
if [ ! -f "$URLS" ]; then
  echo "未找到分片 URL 文件：$URLS"
  echo "请先上传 47 个分片并生成 urls json（格式见 sync/mobile/urls_1210_v62.json），再单独执行："
  echo "  $PY tools/inject_shards.py $URLS && $PY tools/export_offline_pack.py"
  exit 3
fi
$PY tools/inject_shards.py "$URLS" || exit 1
$PY tools/export_offline_pack.py || exit 1

# ---- 汇总：新 hash、kernel/docs 大小、研报篇数、行情/龙虎榜条数 ----
export TRADE_DATE
$PY - <<'PYEOF'
import json
import os
import pathlib
import sqlite3

root = pathlib.Path(".")
kernel = json.loads((root / "sync/mobile/kernel.json").read_text("utf-8"))
c = kernel["meta"]["counts"]

con = sqlite3.connect("db/stock.db")
trade_date = os.environ.get("TRADE_DATE", "").strip()
if not trade_date:
    row = con.execute("SELECT MAX(date) FROM quotes_daily").fetchone()
    trade_date = row[0] or ""

def count(table):
    if not trade_date:
        return 0
    return con.execute("SELECT COUNT(*) FROM %s WHERE date=?" % table,
                       (trade_date,)).fetchone()[0]

print("---- 当日产出汇总 ----")
print("hash:", kernel["meta"].get("hash"))
for name in ("kernel.json", "docs.json"):
    p = root / "sync/mobile" / name
    gz = root / "sync/mobile/upload" / (name + ".gz")
    gz_mb = gz.stat().st_size / 1e6 if gz.exists() else 0
    print("%s: %.2f MB（gz %.2f MB）" % (name, p.stat().st_size / 1e6, gz_mb))
print("行情日期：%s" % (trade_date or "（无）"))
print("指数 %d 条 · 个股 %d 条 · 龙虎榜 %d 条"
      % (count("index_daily"), count("quotes_daily"), count("lhb")))
print("研报：%d 篇（active %d / withdrawn %d）· 关联股票 %d · 概念 %d · 预测 %d 行 · 变化 %d 行"
      % (c.get("reports", 0), c.get("reports_active", 0),
         c.get("reports", 0) - c.get("reports_active", 0),
         c.get("report_stocks", 0), c.get("report_concepts", 0),
         c.get("report_forecasts", 0), c.get("report_revisions", 0)))
PYEOF

exit $FAIL
