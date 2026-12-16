#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""P2b · 东财 F10 主营构成（zygcfx）与经营范围（zyfw）采集器。

只做采集与落盘缓存，不写任何数据库。
用法：
    python3 tools/fin_supp/p2b_collect.py --db audit_rec/scratch_p2b/stock.db --budget-min 75
    python3 tools/fin_supp/p2b_collect.py --max 50 --layer 1
    python3 tools/fin_supp/p2b_collect.py --resume        # 默认即断点续跑，已缓存代码跳过

限速：同 host 串行（host 锁 + 最小间隔 1.0s），全局并发 ≤3；403/429/5xx/超时按 1s/2s/4s 指数
退避，最多重试 3 次。抓不到就记录失败原因，绝不编造。
"""
import argparse
import datetime as dt
import json
import os
import pathlib
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

_HOST = "emweb.securities.eastmoney.com"
_BASE = f"https://{_HOST}/PC_HSF10/BusinessAnalysis/PageAjax"
_HOST_GAP = {_HOST: 1.0}
_DEFAULT_GAP = 1.0
_BACKOFF = [1.0, 2.0, 4.0]
_MAX_RETRIES = 3
_TIMEOUT = 20
_MAX_WORKERS = 3

_HOST_LOCKS = {}
_LOCK_GUARD = threading.Lock()
_LAST_REQ = {}


def _host_lock(host):
    with _LOCK_GUARD:
        if host not in _HOST_LOCKS:
            _HOST_LOCKS[host] = threading.Lock()
        return _HOST_LOCKS[host]


def _throttle(host):
    gap = _HOST_GAP.get(host, _DEFAULT_GAP)
    now = time.time()
    last = _LAST_REQ.get(host, 0.0)
    wait = gap - (now - last)
    if wait > 0:
        time.sleep(wait)
    _LAST_REQ[host] = time.time()


def em_code(code: str):
    """600519.SH -> SH600519；000001.SZ -> SZ000001；920000.BJ -> BJ920000；US 返回 None。"""
    m = re.match(r"^(\d+)\.([A-Z]{2})$", code)
    if not m:
        return None
    num, suffix = m.groups()
    if suffix == "US":
        return None
    return f"{suffix}{num}"


def fetch_one(emcode: str):
    """带退避的单只抓取。返回 (payload, err_dict)。payload 为 dict 或 None。"""
    host = _HOST
    lock = _host_lock(host)
    headers = {
        "User-Agent": UA,
        "Referer": f"https://emweb.securities.eastmoney.com/pc_hsf10/pages/index.html?code={emcode}",
        "Accept": "application/json, text/plain, */*",
    }
    last_err = None
    for attempt in range(_MAX_RETRIES + 1):
        with lock:
            _throttle(host)
            t0 = time.time()
            try:
                s = requests.Session()
                s.headers.update({"User-Agent": UA})
                r = s.get(_BASE, params={"code": emcode}, headers=headers,
                          timeout=_TIMEOUT, allow_redirects=True)
                el = time.time() - t0
                if r.status_code in (429, 403) or 500 <= r.status_code < 600:
                    raise requests.HTTPError(f"HTTP {r.status_code}")
                text = r.text
                try:
                    payload = r.json()
                except ValueError:
                    return None, {"reason": "parse_failed", "http_code": r.status_code,
                                   "bytes": len(text), "latency_ms": round(el * 1000),
                                   "note": "非 JSON 返回"}
                return {"meta": {"emcode": emcode, "http_code": r.status_code,
                                  "bytes": len(text), "latency_ms": round(el * 1000),
                                  "fetched_at": dt.datetime.now().isoformat(timespec="seconds")},
                        "raw": payload}, None
            except Exception as e:
                el = time.time() - t0
                last_err = f"{type(e).__name__}: {e}"
                code = getattr(getattr(e, "response", None), "status_code", None)
                if code in (429, 403):
                    reason = "forbidden"
                elif "timeout" in type(e).__name__.lower() or "Timeout" in last_err:
                    reason = "timeout"
                elif isinstance(e, requests.ConnectionError):
                    reason = "conn_error"
                else:
                    reason = "request_error"
                if attempt < _MAX_RETRIES:
                    time.sleep(_BACKOFF[attempt])
                else:
                    return None, {"reason": reason, "http_code": code,
                                  "bytes": 0, "latency_ms": round(el * 1000),
                                  "note": last_err}
    return None, {"reason": "unknown", "note": last_err}


def build_queue(db_path: str, layer_filter=None):
    """分层：L1 核心概念(is_active=1 AND strength='核心')；L2 其余 active 关联；L3 其余。"""
    import sqlite3
    con = sqlite3.connect(db_path)
    cur = con.cursor()
    rows = cur.execute(
        """
        SELECT s.code, s.name, s.market,
               MAX(CASE WHEN c.strength='核心' AND c.is_active=1 THEN 1 ELSE 0 END) AS is_core,
               MAX(CASE WHEN c.is_active=1 THEN 1 ELSE 0 END) AS has_active
        FROM stocks s
        LEFT JOIN stock_concepts c ON c.code = s.code
        GROUP BY s.code
        ORDER BY is_core DESC, has_active DESC, s.code
        """
    ).fetchall()
    con.close()
    queue = []
    for code, name, market, is_core, has_active in rows:
        layer = 1 if is_core else (2 if has_active else 3)
        if layer_filter and layer != layer_filter:
            continue
        queue.append({"code": code, "name": name, "market": market, "layer": layer})
    return queue


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=str(ROOT / "db" / "stock.db"))
    ap.add_argument("--out", default=str(ROOT / "ingest" / "fin_supp" / "p2b"))
    ap.add_argument("--budget-min", type=float, default=75.0, help="时间预算（分钟），到点停止派发新任务")
    ap.add_argument("--max", type=int, default=0, help="最多处理只数（0=不限）")
    ap.add_argument("--layer", type=int, choices=[1, 2, 3], default=0)
    ap.add_argument("--workers", type=int, default=_MAX_WORKERS)
    args = ap.parse_args()

    out = pathlib.Path(args.out)
    cache_dir = out / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    status_path = out / "status.jsonl"
    fail_path = out / "failures.jsonl"

    queue = build_queue(args.db, args.layer or None)
    todo = []
    skipped_existing = 0
    for item in queue:
        em = em_code(item["code"])
        item["emcode"] = em
        if em is None:
            # 美股等东财 F10 不覆盖，直接记录为不支持
            with open(fail_path, "a", encoding="utf-8") as f:
                f.write(json.dumps({"code": item["code"], "layer": item["layer"],
                                    "reason": "unsupported_market",
                                    "ts": dt.datetime.now().isoformat(timespec="seconds")},
                                   ensure_ascii=False) + "\n")
            continue
        cf = cache_dir / f"{em}.json"
        if cf.exists():
            skipped_existing += 1
            continue
        todo.append(item)

    if args.max:
        todo = todo[:args.max]

    total = len(todo)
    print(f"[P2b] 队列待抓 {total}，已缓存跳过 {skipped_existing}，"
          f"预算 {args.budget_min}min，workers={args.workers}")

    started = time.time()
    budget_sec = args.budget_min * 60.0
    done = 0
    stop = False
    lock = threading.Lock()

    def worker(item):
        nonlocal done, stop
        em = item["emcode"]
        cf = cache_dir / f"{em}.json"
        payload, err = fetch_one(em)
        rec = {"code": item["code"], "emcode": em, "name": item["name"],
               "market": item["market"], "layer": item["layer"],
               "ts": dt.datetime.now().isoformat(timespec="seconds")}
        if err is None:
            raw = payload["raw"]
            zyg = raw.get("zygcfx") or []
            zyw = raw.get("zyfw") or []
            latest = None
            if zyg:
                latest = max(x.get("REPORT_DATE") for x in zyg if x.get("REPORT_DATE"))
            n_latest = 0
            if latest:
                n_latest = sum(1 for x in zyg if x.get("REPORT_DATE") == latest)
            if not zyg and not zyw:
                # 接口 200 但无主营/经营范围数据（空返回）
                rec.update(status="empty", reason="empty_payload",
                           http_code=payload["meta"]["http_code"],
                           latest=None, items=0)
                err = {"reason": "empty_payload"}
            else:
                cf.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                rec.update(status="ok", latest=latest, items=n_latest,
                           scope=len(zyw), http_code=payload["meta"]["http_code"],
                           bytes=payload["meta"]["bytes"])
        else:
            rec.update(status="fail", reason=err["reason"],
                       http_code=err.get("http_code"), note=err.get("note", ""))
        with lock:
            done += 1
            with open(status_path, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if err and err["reason"] != "empty_payload":
                with open(fail_path, "a", encoding="utf-8") as f:
                    f.write(json.dumps({**rec, **err}, ensure_ascii=False) + "\n")
            if done % 25 == 0:
                el = (time.time() - started) / 60
                print(f"[P2b] {done}/{total} 用时 {el:.1f}min layer={item['layer']} "
                      f"last={item['code']} {rec.get('status')}")
        return rec

    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        futures = {}
        for item in todo:
            if stop:
                break
            if time.time() - started > budget_sec:
                print("[P2b] 时间预算到，停止派发新任务")
                stop = True
                break
            futures[ex.submit(worker, item)] = item
        for fut in as_completed(futures):
            try:
                fut.result()
            except Exception as e:
                print("[P2b] worker 异常:", e)

    el = (time.time() - started) / 60
    print(f"[P2b] 结束：处理 {done}/{total}，用时 {el:.1f}min，缓存目录 {cache_dir}")


if __name__ == "__main__":
    main()
