#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取同花顺概念板块的成分股（q.10jqka.com.cn 板块详情页，可直接翻页）。

页面：https://q.10jqka.com.cn/gn/detail/code/{board}/page/{n}/   每页 10 只
输出：ingest/ths/board_members.jsonl  每行一个板块
支持断点续抓（已完成板块记录在 board_done.json）。
"""
import concurrent.futures as cf
import json
import pathlib
import re
import subprocess
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
THS = ROOT / "ingest" / "ths"
JSONL = THS / "board_members.jsonl"
DONE = THS / "board_done.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
lock = threading.Lock()


def get(url, tries=3):
    for i in range(tries):
        try:
            data = subprocess.run(
                ["curl", "-s", "-L", "-m", "30", "-A", UA, "-w", "\n%{http_code}", url],
                capture_output=True).stdout
            body, _, st = data.decode("gbk", "ignore").rpartition("\n")
            st = st.strip()
            if st == "200":
                time.sleep(0.8)
                return body
            if st == "403":
                time.sleep(25 * (i + 1))
                continue
        except Exception:
            pass
        time.sleep(3 * (i + 1))
    return None


def parse_rows(body):
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        cells = [re.sub(r"<[^>]+>", "", c).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(cells) >= 3 and re.fullmatch(r"\d{6}", cells[1]):
            out.append({"code": cells[1], "name": cells[2]})
    return out


def crawl_board(b):
    code, name = b["board_code"], b["name"]
    stocks, seen, page = [], set(), 1
    while page <= 400:
        body = get(f"https://q.10jqka.com.cn/gn/detail/code/{code}/page/{page}/")
        if body is None:
            return {"board_code": code, "name": name, "stocks": stocks,
                    "pages": page - 1, "partial": True}
        rows = parse_rows(body)
        if not rows:
            break
        new = [r for r in rows if r["code"] not in seen]
        if not new:
            break
        for r in new:
            seen.add(r["code"])
        stocks += new
        page += 1
    return {"board_code": code, "name": name, "stocks": stocks,
            "pages": page - 1, "partial": False}


def main():
    boards = json.loads((THS / "boards.json").read_text("utf-8"))
    done = set(json.loads(DONE.read_text("utf-8"))) if DONE.exists() else set()
    todo = [b for b in boards if b["board_code"] not in done]
    print("板块 %d，已完成 %d，待抓 %d" % (len(boards), len(done), len(todo)))
    fh = open(JSONL, "a", encoding="utf-8")
    t0, n, total = time.time(), 0, 0
    with cf.ThreadPoolExecutor(max_workers=2) as ex:
        for rec in ex.map(crawl_board, todo):
            n += 1
            total += len(rec["stocks"])
            with lock:
                fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                fh.flush()
                done.add(rec["board_code"])
                DONE.write_text(json.dumps(sorted(done)), "utf-8")
            if n % 20 == 0:
                el = time.time() - t0
                print("进度 %d/%d 板块  累计成分股 %d  用时 %.0fs  %.2f 板块/s"
                      % (n, len(todo), total, el, n / el), flush=True)
    fh.close()
    print("完成 %d 板块，成分股记录 %d 条，用时 %.0fs" % (n, total, time.time() - t0))


if __name__ == "__main__":
    main()
