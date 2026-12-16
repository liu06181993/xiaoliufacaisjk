#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""24–36 个月多阶段回测 v2 · 历史日线抓取（独立库 db/history.db）。

设计纪律：
  - 主库 db/stock.db **只读**（sqlite3 mode=ro 打开），绝不写入。
  - 全部历史行情写入独立文件 db/history.db，避免与主库抢锁。
  - 代码只接受 6 位数字；#index 伪代码（#886033 等 385 个）与任何非 6 位代码一律过滤。
  - 主源：东方财富 push2his K 线接口（URL 与 fields 按任务规格）；环境不可达时
    自动降级到可达源（同花顺日线 / 新浪指数），并在报告中如实写明实际来源，
    绝不冒充 push2his 数据。
  - 并发 ≤8；单票失败重试 2 次（共 3 次尝试）；--resume 断点续跑（已有 ≥200 根跳过）；
    --max-seconds 分段限时，到点停止派发新任务，在途任务收完即退。

用法：
  python3 tools/history_fetch.py                  # 全量抓取（可反复续跑）
  python3 tools/history_fetch.py --resume         # 等价默认行为（已有≥200根跳过）
  python3 tools/history_fetch.py --max-seconds 1200
  python3 tools/history_fetch.py --workers 8      # 上限 8
  python3 tools/history_fetch.py --validate       # 只输出覆盖与抽样对照报告

源适配器说明（环境实测 2026-12-13）：
  push2his.eastmoney.com 在本执行环境（代理 / 直连 / 本地 tinyproxy）均被断开，
  无法连通；脚本仍按规格实现 EM 适配器并在启动时探测，探测失败才降级，
  降级原因与实际数据源写入 fetch_meta / 报告。
"""
import argparse
import concurrent.futures as cf
import json
import os
import re
import sqlite3
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MAIN_DB = ROOT / "db" / "stock.db"
HIST_DB = ROOT / "db" / "history.db"

# ---- 规格给定的东财 push2his 模板（主源，不改动参数口径）----
EM_URL = ("https://push2his.eastmoney.com/api/qt/stock/kline/get?"
          "secid={secid}&klt=101&fqt=1&beg=20231201&end=20261211"
          "&fields1=f1,f2,f3,f4,f5,f6"
          "&fields2=f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61")
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

# 同花顺可达降级源（qfq 日线，年分页）
THS_URL = "https://d.10jqka.com.cn/v6/line/hs_{code}/{period}/{page}.js"
# 新浪指数降级源（000300，指数不复权）
SINA_INDEX = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
              "CN_MarketData.getKLineData?symbol=sh000300&scale=240&ma=no&datalen=1400")

RESUME_MIN = 200          # --resume：已有 ≥200 根跳过
RETRY = 2                 # 失败重试 2 次（共 3 次尝试）
DEFAULT_WORKERS = 8
MAX_WORKERS = 8

_lock = threading.Lock()
_stat = {"ok": 0, "skip": 0, "fail": 0, "fallback_used": False}


# ------------------------------------------------------------------ 通用 HTTP
def http_get(url, referer="https://quote.eastmoney.com/", timeout=15):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": referer})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode("utf-8", errors="replace")


def em_secid(code, market):
    """代码→secid：沪市 1.，深市/北交所 0.（按任务规则）。"""
    return ("1." if market == "SH" else "0.") + code


# ------------------------------------------------------------------ 主源：东财 push2his
def fetch_em(secid):
    """按规格解析 push2his 返回。EM 行序：date,open,close,high,low,volume,amount,
    amplitude(%),pct_chg(%),change,turnover(%)。失败抛异常由上层重试。"""
    body = http_get(EM_URL.format(secid=secid), referer="https://quote.eastmoney.com/")
    d = json.loads(body)
    data = d.get("data") or {}
    rows = []
    for line in data.get("klines") or []:
        p = line.split(",")
        if len(p) < 11:
            continue
        try:
            rows.append({
                "date": p[0], "open": float(p[1]), "close": float(p[2]),
                "high": float(p[3]), "low": float(p[4]),
                "volume": float(p[5]), "amount": float(p[6]),
                "amplitude": float(p[7]), "pct_chg": float(p[8]),
                "turnover": float(p[10]),
            })
        except (ValueError, IndexError):
            continue
    return rows


# ------------------------------------------------------------------ 降级源：同花顺 qfq
def _norm_date(d):
    """统一为 YYYY-MM-DD（THS 给 YYYYMMDD，EM/新浪给 YYYY-MM-DD）。"""
    d = str(d)
    if len(d) == 8 and d.isdigit():
        return "%s-%s-%s" % (d[:4], d[4:6], d[6:])
    return d


def _ths_parse(body):
    m = re.search(r"\((\{.*\})\)\s*;?\s*$", body, re.S)
    if not m:
        return []
    d = json.loads(m.group(1))
    out = []
    for seg in (d.get("data") or "").split(";"):
        seg = seg.strip()
        if not seg:
            continue
        p = seg.split(",")
        if len(p) < 8:
            continue
        try:
            out.append({
                "date": _norm_date(p[0]), "open": float(p[1]), "high": float(p[2]),
                "low": float(p[3]), "close": float(p[4]),
                "volume": float(p[5]), "amount": float(p[6]),
                "turnover": float(p[7]) if p[7] else None,
            })
        except (ValueError, IndexError):
            continue
    return out


def fetch_ths(code):
    """同花顺 qfq：last.js（近140根）+ 2022 年起年文件，按日期合并。"""
    merged = {}
    # last.js
    try:
        body = http_get(THS_URL.format(code=code, period="01", page="last"),
                        referer="https://d.10jqka.com.cn/")
        for b in _ths_parse(body):
            merged[b["date"]] = b
    except Exception:
        pass
    latest_year = int(max(merged)[0:4]) if merged else time.localtime().tm_year
    for y in range(latest_year, 2021, -1):
        try:
            body = http_get(THS_URL.format(code=code, period="01", page=str(y)),
                            referer="https://d.10jqka.com.cn/")
            for b in _ths_parse(body):
                merged.setdefault(b["date"], b)
        except Exception:
            continue
    # 派生 pct_chg / amplitude（%），按日期升序
    bars = [merged[k] for k in sorted(merged)]
    prev = None
    for b in bars:
        if prev:
            b["pct_chg"] = round((b["close"] / prev["close"] - 1) * 100, 4)
            b["amplitude"] = round((b["high"] - b["low"]) / prev["close"] * 100, 4)
        else:
            b["pct_chg"] = None
            b["amplitude"] = None
        prev = b
    return bars


# ------------------------------------------------------------------ 降级源：新浪指数
def fetch_sina_index():
    body = http_get(SINA_INDEX, referer="https://finance.sina.com.cn/")
    arr = json.loads(body)
    out, prev = [], None
    for it in arr:
        bar = {
            "date": it["day"], "open": float(it["open"]), "high": float(it["high"]),
            "low": float(it["low"]), "close": float(it["close"]),
            "volume": float(it["volume"]), "amount": None, "turnover": None,
        }
        if prev:
            bar["pct_chg"] = round((bar["close"] / prev["close"] - 1) * 100, 4)
            bar["amplitude"] = round((bar["high"] - bar["low"]) / prev["close"] * 100, 4)
        else:
            bar["pct_chg"] = None
            bar["amplitude"] = None
        out.append(bar)
        prev = bar
    return out


# ------------------------------------------------------------------ 主库只读：取股票池
def load_universe():
    """从主库 stocks 表取沪深京 A 股；只保留 6 位数字代码。返回 [(code, market)]。"""
    con = sqlite3.connect("file:%s?mode=ro" % MAIN_DB, uri=True)
    rows = con.execute(
        "SELECT code, market FROM stocks WHERE market IN ('SH','SZ','BJ')"
    ).fetchall()
    con.close()
    out = []
    seen = set()
    for full, mkt in rows:
        code = full.split(".")[0]
        if not re.fullmatch(r"\d{6}", code):
            continue
        if code in seen:
            continue
        seen.add(code)
        out.append((code, mkt))
    return out


# ------------------------------------------------------------------ history.db 写入
_th = threading.local()


def _hist_con():
    c = getattr(_th, "con", None)
    if c is None:
        c = sqlite3.connect(str(HIST_DB), timeout=30, check_same_thread=False)
        c.execute("PRAGMA busy_timeout=30000")
        _th.con = c
    return c


def ensure_schema():
    con = sqlite3.connect(str(HIST_DB))
    con.executescript("""
    CREATE TABLE IF NOT EXISTS bars(
        code TEXT NOT NULL,
        date TEXT NOT NULL,
        open REAL, high REAL, low REAL, close REAL,
        volume REAL, amount REAL, amplitude REAL, pct_chg REAL, turnover REAL,
        PRIMARY KEY(code,date)
    );
    CREATE TABLE IF NOT EXISTS fetch_meta(
        code TEXT PRIMARY KEY,
        fetched_at TEXT, n INTEGER, source TEXT, status TEXT
    );
    """)
    con.commit()
    con.close()


def existing_count(con, code):
    return con.execute("SELECT COUNT(*) FROM bars WHERE code=?", (code,)).fetchone()[0]


def save_bars(code, bars, source):
    con = _hist_con()
    rows = [(code, _norm_date(b["date"]), b["open"], b["high"], b["low"], b["close"],
             b.get("volume"), b.get("amount"), b.get("amplitude"),
             b.get("pct_chg"), b.get("turnover")) for b in bars]
    with _lock:
        with con:
            con.executemany(
                "INSERT OR REPLACE INTO bars(code,date,open,high,low,close,volume,amount,"
                "amplitude,pct_chg,turnover) VALUES(?,?,?,?,?,?,?,?,?,?,?)", rows)
            con.execute(
                "INSERT OR REPLACE INTO fetch_meta(code,fetched_at,n,source,status) "
                "VALUES(?,?,?,?,?)",
                (code, time.strftime("%Y-%m-%d %H:%M:%S"), len(rows), source, "ok"))


# ------------------------------------------------------------------ 单票抓取（带重试）
def fetch_one(code, market, use_em):
    last_err = None
    for attempt in range(RETRY + 1):
        try:
            if use_em:
                bars = fetch_em(em_secid(code, market))
                source = "eastmoney_push2his"
            else:
                bars = fetch_ths(code)
                source = "ths_qfq_fallback"
            if bars:
                return bars, source, None
            last_err = "empty"
        except Exception as e:  # noqa: BLE001
            last_err = "%s: %s" % (type(e).__name__, e)
            time.sleep(0.6 * (attempt + 1))
    return None, None, last_err


def probe_em():
    """启动探测：EM 主源是否可达。"""
    try:
        rows = fetch_em("1.600519")
        return bool(rows)
    except Exception as e:  # noqa: BLE001
        print("[probe] 东财 push2his 不可达：%s: %s → 启用可达降级源" % (type(e).__name__, e))
        return False


# ------------------------------------------------------------------ 主流程
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    ap.add_argument("--resume", action="store_true", help="已有≥200根跳过（默认开启）")
    ap.add_argument("--no-resume", action="store_true")
    ap.add_argument("--max-seconds", type=float, default=0, help="分段限时，到点停派新任务")
    ap.add_argument("--validate", action="store_true", help="只跑覆盖与抽样对照")
    args = ap.parse_args()

    workers = min(args.workers, MAX_WORKERS)
    ensure_schema()

    if args.validate:
        print(coverage_report())
        return 0

    use_em = probe_em()
    if not use_em:
        _stat["fallback_used"] = True

    universe = load_universe()
    print("股票池 %d 只（沪深京，仅6位数字代码）；主源=%s" % (
        len(universe), "eastmoney_push2his" if use_em else "fallback"))

    t0 = time.time()
    deadline = t0 + args.max_seconds if args.max_seconds > 0 else None

    con = _hist_con()
    todo = []
    for code, mkt in universe:
        if not args.no_resume and existing_count(con, code) >= RESUME_MIN:
            _stat["skip"] += 1
            continue
        todo.append((code, mkt))
    print("待抓 %d，已跳过(≥%d根) %d" % (len(todo), RESUME_MIN, _stat["skip"]))

    def job(item):
        code, mkt = item
        if deadline and time.time() > deadline:
            return ("stop", code, None, None, None)
        bars, source, err = fetch_one(code, mkt, use_em)
        if bars:
            try:
                save_bars(code, bars, source)
            except Exception as e:  # noqa: BLE001
                return ("fail", code, None, None, "save:%s" % e)
            return ("ok", code, bars, source, None)
        return ("fail", code, None, None, err or "empty")

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        for status, code, bars, source, err in ex.map(job, todo):
            if status == "ok":
                _stat["ok"] += 1
            elif status == "stop":
                pass
            else:
                _stat["fail"] += 1
                if err:
                    print("[fail] %s %s" % (code, err), file=sys.stderr)

    # 指数 000300（规格：history.db 内也抓 1.000300；EM 不可达时用新浪降级）
    idx_saved = False
    if use_em:
        try:
            bars = fetch_em("1.000300")
            if bars:
                save_bars("000300", bars, "eastmoney_push2his")
                idx_saved = True
        except Exception as e:  # noqa: BLE001
            print("[index] EM 000300 失败：%s" % e)
    if not idx_saved:
        try:
            bars = fetch_sina_index()
            save_bars("000300", bars, "sina_index_fallback")
            idx_saved = True
            print("[index] 000300 用新浪指数降级源保存 %d 根" % len(bars))
        except Exception as e:  # noqa: BLE001
            print("[index] 000300 抓取失败：%s" % e)

    print("完成：ok=%d skip=%d fail=%d 用时=%.1fs" % (
        _stat["ok"], _stat["skip"], _stat["fail"], time.time() - t0))
    print(coverage_report())
    return 0


# ------------------------------------------------------------------ 覆盖与对照报告
def coverage_report():
    """输出覆盖统计 + 与主库 bar_cache / quotes_daily 抽样对照。"""
    out = {}
    if not HIST_DB.exists():
        return json.dumps({"error": "history.db 不存在"}, ensure_ascii=False, indent=1)
    hcon = sqlite3.connect("file:%s?mode=ro" % HIST_DB, uri=True)
    # 股票数 / 根数分布 / 最早起始 / 日期范围
    rows = hcon.execute(
        "SELECT code, COUNT(*), MIN(date), MAX(date) FROM bars "
        "WHERE code != '000300' GROUP BY code").fetchall()
    counts = [r[1] for r in rows]
    out["stock_count"] = len(rows)
    if counts:
        counts_sorted = sorted(counts)
        n = len(counts_sorted)
        out["bars_per_code"] = {
            "min": counts_sorted[0], "p25": counts_sorted[n // 4],
            "median": counts_sorted[n // 2], "p75": counts_sorted[3 * n // 4],
            "max": counts_sorted[-1], "mean": round(sum(counts) / n, 1),
        }
    earliest = hcon.execute("SELECT MIN(date), MAX(date) FROM bars").fetchone()
    out["date_range"] = {"min": earliest[0], "max": earliest[1]}
    # 缺失 top10：按股票池内根数最少
    main = sqlite3.connect("file:%s?mode=ro" % MAIN_DB, uri=True)
    uni = set(c.split(".")[0] for c, in main.execute(
        "SELECT code FROM stocks WHERE market IN ('SH','SZ','BJ')"))
    present = set(r[0] for r in rows)
    missing = sorted(uni - present)[:10]
    out["missing_top10"] = missing
    # 根数 < RESUME_MIN 的代码数（覆盖不足）
    out["under_min_count"] = sum(1 for c in counts if c < RESUME_MIN)

    # 抽样对照1：bar_cache 同日收盘（bar_cache 为 qfq，本库降级源同为 qfq，应高度一致）
    import random
    random.seed(20261213)
    sample = random.sample(sorted(present), min(20, len(present)))
    bc = main  # reuse
    bc_rows = {}
    for code in sample:
        r = bc.execute("SELECT bars FROM bar_cache WHERE code=?", (code,)).fetchone()
        if not r or not r[0]:
            continue
        try:
            arr = json.loads(r[0])
        except Exception:
            continue
        # 取 bar_cache 最后一日，在本库找同日
        last = arr[-1]
        bc_date = str(last[0])
        if len(bc_date) == 8:
            bc_date = "%s-%s-%s" % (bc_date[:4], bc_date[4:6], bc_date[6:])
        q = hcon.execute(
            "SELECT close FROM bars WHERE code=? AND date=?", (code, bc_date)).fetchone()
        if q and q[0] and last[4]:
            diff = abs(q[0] / last[4] - 1)
            bc_rows[code] = {"bar_cache_date": bc_date,
                             "bar_cache_close": last[4], "hist_close": q[0],
                             "diff_pct": round(diff * 100, 3)}
    out["vs_bar_cache_sample"] = bc_rows

    # 抽样对照2：quotes_daily 2026-12-11 收盘（原始最新收盘；qfq 锚定最新，应一致）
    qd_rows = {}
    qd = main.execute(
        "SELECT code, close FROM quotes_daily WHERE date='2026-12-11'").fetchall()
    qd_map = {c.split(".")[0]: cl for c, cl in qd}
    for code in random.sample(sorted(present), min(20, len(present))):
        if code not in qd_map or qd_map[code] is None:
            continue
        q = hcon.execute(
            "SELECT close FROM bars WHERE code=? AND date='2026-12-11' ORDER BY date DESC LIMIT 1",
            (code,)).fetchone()
        if q:
            diff = abs(q[0] / qd_map[code] - 1)
            qd_rows[code] = {"quotes_close": qd_map[code], "hist_close": q[0],
                             "diff_pct": round(diff * 100, 3)}
    out["vs_quotes_daily_1211_sample"] = qd_rows
    hcon.close()
    main.close()
    return json.dumps(out, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    sys.exit(main())
