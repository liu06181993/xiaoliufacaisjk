#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""全量重抓同花顺 F10 概念题材页（三组解析），带节流与全局 403 退避，支持断点续抓。

用法：python3 /tmp/ths_full2.py [workers] [delay]
"""
import concurrent.futures as cf
import html
import json
import os
import pathlib
import re
import sqlite3
import sys
import threading
import time

import requests

ROOT = pathlib.Path("/home/user/Doubao/chats/38459202879031810/stockdb")
DB = ROOT / "db" / "stock.db"
OUT = ROOT / "ingest" / "ths" / "concepts_full.jsonl"
PIDF = pathlib.Path("/tmp/ths_full.pid")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
GROUP = {"concept": "常规概念", "other": "其他概念", "emerging": "新兴概念"}
WORKERS = int(sys.argv[1]) if len(sys.argv) > 1 else 5
DELAY = float(sys.argv[2]) if len(sys.argv) > 2 else 0.5
_tl = threading.local()
PL = threading.Lock()
PAUSE = {"until": 0.0}
STAT = {"n403": 0, "ok": 0, "fail": 0, "empty": 0, "items": 0}


def sess():
    s = getattr(_tl, "s", None)
    if s is None:
        s = requests.Session()
        s.headers.update({"User-Agent": UA, "Referer": "http://basic.10jqka.com.cn/",
                          "Accept-Language": "zh-CN,zh;q=0.9"})
        _tl.s = s
    return s


def _gate():
    while True:
        with PL:
            w = PAUSE["until"] - time.time()
        if w <= 0:
            return
        time.sleep(min(w, 2.0))


def fetch(code, tries=6):
    url = "http://basic.10jqka.com.cn/%s/concept.html" % code
    for i in range(tries):
        _gate()
        try:
            r = sess().get(url, timeout=12)
            if r.status_code == 200:
                body = r.content.decode("gbk", "ignore")
                return (body, url) if "gnContent" in body else (None, url)
            if r.status_code == 404:
                return None, url
            if r.status_code in (403, 429, 503):
                with PL:
                    STAT["n403"] += 1
                    PAUSE["until"] = max(PAUSE["until"], time.time() + 20 + 8 * i)
                continue
            time.sleep(2 * (i + 1))
        except Exception:
            time.sleep(2 * (i + 1))
        finally:
            time.sleep(DELAY)
    return None, url


def clean(x):
    x = re.sub(r"<[^>]+>", " ", x or "")
    x = html.unescape(x).replace("\xa0", " ").replace("\u3000", " ")
    return re.sub(r"\s+", " ", x).strip()


def parse(body):
    items = []
    for tm in re.finditer(r'<table class="gnContent">(.*?)</table>', body, re.S):
        tbl = tm.group(1)
        boxes = list(re.finditer(r'<div class="m_box" id="([a-zA-Z]+)"', body[:tm.start()]))
        group = GROUP.get(boxes[-1].group(1)) if boxes else None
        if group is None:
            continue
        rows = re.findall(r"(<tr[^>]*>)(.*?)</tr>", tbl, re.S)
        for i, (open_tag, tr) in enumerate(rows):
            m = re.search(r'<td[^>]*class="(gnName|gnStockList)"[^>]*>(.*?)</td>', tr, re.S)
            if not m:
                continue
            name = clean(m.group(2))
            if not name:
                continue
            attrs = m.group(0)
            clid = re.search(r'\bclid="(\d+)"', attrs)
            cid = re.search(r'\bcid="(\d+)"', attrs)
            tag = re.search(r'\btag="([^"]*)"', tr)
            w = re.search(r'<td\s+class="wider"[^>]*>(.*?)</td>', tr, re.S)
            reason = ""
            if w:
                inner = w.group(1)
                mc = re.search(r'class="tdContent[^"]*"[^>]*>(.*?)</div>', inner, re.S)
                reason = clean(mc.group(1) if mc else inner).replace("展开", "").strip()
            if i + 1 < len(rows) and "extend_content" in rows[i + 1][0]:
                full = clean(rows[i + 1][1])
                if len(full) > len(reason):
                    reason = full
            leaders = re.findall(r'<a class="gnltg"[^>]*code="(\d+)"[^>]*>([^<]+)</a>', tr)
            items.append({"concept": name, "kind": m.group(1), "group": group,
                          "clid": clid.group(1) if clid else None,
                          "board_code": cid.group(1) if cid else None,
                          "tag": tag.group(1) if tag else None, "reason": reason,
                          "leaders": [{"code": c, "name": clean(n)} for c, n in leaders]})
    best = {}
    for it in items:
        k = (it["concept"], it["board_code"] or it["clid"])
        if k not in best or len(it["reason"]) > len(best[k]["reason"]):
            best[k] = it
    return list(best.values())


def load_done():
    done = set()
    if OUT.exists():
        for line in OUT.read_text("utf-8", errors="ignore").splitlines():
            if line.strip():
                try:
                    done.add(json.loads(line)["code"])
                except Exception:
                    pass
    return done


def main():
    PIDF.write_text(str(os.getpid()))
    con = sqlite3.connect("file:%s?mode=ro" % DB, uri=True)
    codes = [c.split(".")[0] for (c,) in con.execute("SELECT code FROM stocks")]
    codes = [c for c in codes if re.fullmatch(r"\d{6}", c)]
    done = load_done()
    todo = [c for c in codes if c not in done]
    print("总 %d 已抓 %d 待抓 %d workers=%d delay=%.2f"
          % (len(codes), len(done), len(todo), WORKERS, DELAY), flush=True)
    fh = open(OUT, "a", encoding="utf-8")

    def work(code):
        body, url = fetch(code)
        if body is None:
            return code, url, None
        return code, url, parse(body)

    t0 = time.time()
    with cf.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for n, f in enumerate(cf.as_completed([pool.submit(work, c) for c in todo]), 1):
            code, url, items = f.result()
            if items is None:
                STAT["fail"] += 1
            elif not items:
                STAT["empty"] += 1
            else:
                STAT["ok"] += 1
                STAT["items"] += len(items)
            if items is not None:
                with PL:
                    fh.write(json.dumps({"code": code, "url": url,
                                         "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                         "concepts": items}, ensure_ascii=False) + "\n")
                    fh.flush()
            if n % 100 == 0:
                rate = n / max(1e-9, time.time() - t0)
                print(n, STAT, "%.2f/s" % rate, flush=True)
    fh.close()
    print("done", STAT, flush=True)


main()
