#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补抓 fix_boards.py 里 partial/fail 的板块（串行、慢速、多轮退避），结果写 /tmp/boards_retry.json。"""
import json
import pathlib
import re
import subprocess
import sys
import time

SRC = pathlib.Path("/tmp/boards_fix.json")
OUT = pathlib.Path("/tmp/boards_retry.json")
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def get(url, tries=6):
    for i in range(tries):
        p = subprocess.run(["curl", "-s", "-m", "30", "-A", UA,
                            "-H", "Referer: https://q.10jqka.com.cn/gn/",
                            "--compressed", "-w", "\n%{http_code}", url],
                           capture_output=True)
        body, _, st = p.stdout.decode("gbk", "ignore").rpartition("\n")
        st = st.strip()
        if st == "200":
            return body
        time.sleep(5 * (i + 1))
    return None


def parse_rows(body):
    out = []
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", body, re.S):
        cells = [re.sub(r"<[^>]+>", "", x).strip()
                 for x in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S)]
        if len(cells) >= 3 and re.fullmatch(r"\d{6}", cells[1]):
            out.append([cells[1], cells[2]])
    return out


def total_pages(body):
    m = re.search(r'page_info">\s*\d+\s*/\s*(\d+)', body)
    return int(m.group(1)) if m else 1


def main():
    data = json.loads(SRC.read_text("utf-8"))
    todo = [(v["cid"], v["board_code"], v["name"], v.get("pages") or 0)
            for v in data.values() if v.get("status") in ("partial", "fail", "error")]
    print("待补抓", len(todo), flush=True)
    res = {}
    for cid, bc, nm, pages in todo:
        body = get(f"https://q.10jqka.com.cn/gn/detail/code/{bc}/")
        if body is None:
            res[str(cid)] = {"status": "fail", "board_code": bc, "name": nm, "stocks": []}
            print("fail", cid, nm, flush=True)
            continue
        np_ = total_pages(body)
        stocks, seen, ok = [], set(), True
        for r in parse_rows(body):
            if r[0] not in seen:
                seen.add(r[0]); stocks.append(r)
        for page in range(2, np_ + 1):
            b = get(f"https://q.10jqka.com.cn/gn/detail/code/{bc}/page/{page}/")
            if b is None:
                ok = False
                break
            for r in parse_rows(b):
                if r[0] not in seen:
                    seen.add(r[0]); stocks.append(r)
            time.sleep(0.4)
        res[str(cid)] = {"status": "rebuilt" if ok else "partial", "board_code": bc,
                         "name": nm, "pages": np_, "stocks": stocks}
        print(cid, nm, "pages", np_, "got", len(stocks), res[str(cid)]["status"], flush=True)
    OUT.write_text(json.dumps(res, ensure_ascii=False), "utf-8")
    print("done", len(res))


main()
