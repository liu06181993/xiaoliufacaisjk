#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取同花顺 F10「概念题材」页：概念名称 + 板块代码(cid) + 完整入选理由 + 龙头股。

页面：http://basic.10jqka.com.cn/{code}/concept.html（GBK）
结构：<table class="gnContent"> 内每行 <td class="gnName" clid="...">概念名</td>
      <td class="wider"> 摘要；紧随其后的 <tr class="extend_content"> 里是完整理由。

输出：ingest/ths/concepts.jsonl（每行一只股票），支持断点续抓。
"""
import concurrent.futures as cf
import html
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "ingest" / "ths"
OUT.mkdir(parents=True, exist_ok=True)
JSONL = OUT / "concepts.jsonl"
FAILED = OUT / "failed.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
lock = threading.Lock()
WORKERS = int(os.environ.get("THS_WORKERS", "3"))
DELAY = float(os.environ.get("THS_DELAY", "0.35"))
BLOCKED = threading.Event()
_b403 = [0]


def note_403():
    with lock:
        _b403[0] += 1
        if _b403[0] >= 5:
            BLOCKED.set()


def note_ok():
    with lock:
        _b403[0] = 0


def fetch(code, tries=4):
    """同花顺有频控：403 时退避更久，避免整段被封。"""
    url = f"http://basic.10jqka.com.cn/{code}/concept.html"
    for i in range(tries):
        if BLOCKED.is_set():
            return None, url
        try:
            data = subprocess.run(
                ["curl", "-s", "-L", "-m", "30", "-A", UA, "-w", "\n%{http_code}", url],
                capture_output=True).stdout
            body, _, status = data.decode("gbk", "ignore").rpartition("\n")
            st = status.strip()
            if st == "200" and "gnContent" in body:
                note_ok()
                time.sleep(DELAY)
                return body, url
            if st == "404":
                return None, url
            if st == "403":
                note_403()
                if BLOCKED.is_set():
                    return None, url
                time.sleep(20 * (i + 1))
                continue
        except Exception:
            pass
        time.sleep(3 * (i + 1))
    return None, url


def clean(x):
    x = re.sub(r"<[^>]+>", "", x or "")
    return re.sub(r"\s+", " ", html.unescape(x)).strip()


def parse(body):
    items = []
    for tbl in re.findall(r'<table class="gnContent">(.*?)</table>', body, re.S):
        # 保留 <tr> 开标签，extend_content 在开标签上
        rows = re.findall(r"(<tr[^>]*>)(.*?)</tr>", tbl, re.S)
        for i, (open_tag, tr) in enumerate(rows):
            m = re.search(r'<td class="gnName"[^>]*clid="(\d+)"[^>]*>(.*?)</td>', tr, re.S)
            if not m:
                continue
            cid, name = m.group(1), clean(m.group(2))
            if not name:
                continue
            # 展开按钮上的 cid 才是「概念板块」代码（与 q.10jqka.com.cn/gn/ 列表一致）
            board = re.search(r'<span[^>]*cid="(\d+)"[^>]*class="retractCon"', tr) \
                or re.search(r'cid="(\d+)"[^>]*class="retractCon"', tr)
            board_code = board.group(1) if board else None
            summary = ""
            w = re.search(r'<td class="wider">(.*?)</td>', tr, re.S)
            if w:
                summary = clean(w.group(1)).replace("展开", "").strip()
            reason = summary
            if i + 1 < len(rows) and "extend_content" in rows[i + 1][0]:
                full = clean(rows[i + 1][1])
                if len(full) > len(reason):
                    reason = full
            leaders = re.findall(r'<a class="gnltg"[^>]*code="(\d+)"[^>]*>([^<]+)</a>', tr)
            items.append({
                "concept": name, "clid": cid, "board_code": board_code, "reason": reason,
                "leaders": [{"code": c, "name": n.strip()} for c, n in leaders],
            })
    # 同一概念可能出现在多个表里，按 (cid, concept) 去重，保留理由更长的
    best = {}
    for it in items:
        k = (it.get("board_code") or it["clid"], it["concept"])
        if k not in best or len(it["reason"]) > len(best[k]["reason"]):
            best[k] = it
    return list(best.values())


def load_done():
    done = set()
    if JSONL.exists():
        for line in JSONL.read_text("utf-8").splitlines():
            if line.strip():
                try:
                    done.add(json.loads(line)["code"])
                except Exception:
                    pass
    return done


def main():
    uni = json.loads((OUT / "universe.json").read_text("utf-8"))
    done = load_done()
    todo = [u for u in uni if u["code"] not in done]
    print("股票池 %d，已完成 %d，待抓 %d" % (len(uni), len(done), len(todo)))
    if not todo:
        return 0
    limit = int(sys.argv[1]) if len(sys.argv) > 1 else len(todo)
    todo = todo[:limit]
    failed = []
    fh = open(JSONL, "a", encoding="utf-8")
    t0 = time.time()
    n = 0

    def work(u):
        body, url = fetch(u["code"])
        if body is None:
            return u, None, url
        return u, parse(body), url

    ex = cf.ThreadPoolExecutor(max_workers=WORKERS)
    blocked = False
    try:
        for u, items, url in ex.map(work, todo):
            if BLOCKED.is_set():
                blocked = True
                break
            n += 1
            if items is None:
                failed.append({"code": u["code"], "name": u["name"], "url": url})
            else:
                rec = {"code": u["code"], "name": u["name"], "market": u["market"],
                       "url": url, "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "concepts": items}
                with lock:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    fh.flush()
            if n % 100 == 0:
                el = time.time() - t0
                print("进度 %d/%d  用时 %.0fs  速率 %.1f 只/s  失败 %d"
                      % (n, len(todo), el, n / el, len(failed)), flush=True)
    finally:
        ex.shutdown(wait=False, cancel_futures=True)
        fh.close()
    if failed:
        old = json.loads(FAILED.read_text("utf-8")) if FAILED.exists() else []
        FAILED.write_text(json.dumps(old + failed, ensure_ascii=False, indent=1), "utf-8")
    print("完成 %d 只，失败 %d 只，用时 %.0fs" % (n, len(failed), time.time() - t0))
    if blocked:
        print("检测到整站限流（连续 403），提前退出以便稍后续抓", flush=True)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
