#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""同花顺 F10「概念题材」页补充抓取：修复 td.gnStockList 漏失。

原 tools/ths_crawl.py 的 parse() 只认 <td class="gnName" clid="...">（常规概念），
页面里还有 <td class="gnStockList" cid="..." tag="新兴概念-xxx"> 与 tag="其他概念-xxx"
两组（新兴概念 / 其他概念），旧解析整组丢弃。本脚本同时解析三组，并用 group 字段标注来源段落。

输出：ingest/ths/concepts_supp.jsonl（每行一只股票），支持断点续抓。
用法：python3 tools/ths_crawl2.py [codes.txt] [limit]
"""
import concurrent.futures as cf
import html
import json
import pathlib
import re
import subprocess
import sys
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "ingest" / "ths"
OUT.mkdir(parents=True, exist_ok=True)
JSONL = OUT / "concepts_supp.jsonl"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")
lock = threading.Lock()
WORKERS = 2
DELAY = 0.5


def fetch(code, tries=4):
    url = "http://basic.10jqka.com.cn/%s/concept.html" % code
    for i in range(tries):
        try:
            data = subprocess.run(
                ["curl", "-s", "-L", "-m", "30", "-A", UA, "-w", "\n%{http_code}", url],
                capture_output=True).stdout
            body, _, status = data.decode("gbk", "ignore").rpartition("\n")
            st = status.strip()
            if st == "200" and "gnContent" in body:
                time.sleep(DELAY)
                return body, url
            if st == "404":
                return None, url
            if st == "403":
                time.sleep(15 * (i + 1))
                continue
        except Exception:
            pass
        time.sleep(3 * (i + 1))
    return None, url


def clean(x):
    x = re.sub(r"<[^>]+>", "", x or "")
    return re.sub(r"\s+", " ", html.unescape(x).replace("\xa0", " ")).strip()


GROUP_NAME = {"concept": "常规概念", "emerging": "新兴概念", "other": "其他概念"}


def parse(body):
    items = []
    for tm in re.finditer(r'<table class="gnContent">(.*?)</table>', body, re.S):
        tbl = tm.group(1)
        head = body[:tm.start()]
        ms = list(re.finditer(r'<div class="m_box" id="([a-zA-Z]+)"', head))
        gid = ms[-1].group(1) if ms else "?"
        group = GROUP_NAME.get(gid, gid)
        rows = re.findall(r"(<tr[^>]*>)(.*?)</tr>", tbl, re.S)
        for i, (open_tag, tr) in enumerate(rows):
            # 页面的 td 有时写成 `<td  class="gnStockList"`（多个空格），必须用 \s+ 匹配
            cell = re.search(r'<td[^>]*class="(gnName|gnStockList)"[^>]*>(.*?)</td>', tr, re.S)
            if not cell:
                continue
            kind, name = cell.group(1), clean(cell.group(2))
            attrs = cell.group(0)[:cell.group(0).find(">")]
            clid = re.search(r'\bclid="(\d+)"', attrs)
            cid = re.search(r'\bcid="(\d+)"', attrs)
            clid = clid.group(1) if clid else None
            board_code = cid.group(1) if cid else None
            if not name:
                continue
            tag = re.search(r'\btag="([^"]*)"', tr)
            board = (re.search(r'<span[^>]*cid="(\d+)"[^>]*class="retractCon"', tr)
                     or re.search(r'cid="(\d+)"[^>]*class="retractCon"', tr))
            bc = board.group(1) if board else board_code
            w = re.search(r'<td\s+class="wider"[^>]*>(.*?)</td>', tr, re.S)
            reason = clean(w.group(1)).replace("展开", "").strip() if w else ""
            if i + 1 < len(rows) and "extend_content" in rows[i + 1][0]:
                full = clean(rows[i + 1][1])
                if len(full) > len(reason):
                    reason = full
            leaders = re.findall(r'<a class="gnltg"[^>]*code="(\d+)"[^>]*>([^<]+)</a>', tr)
            items.append({
                "concept": name, "kind": kind, "group": group,
                "clid": clid, "board_code": bc, "tag": tag.group(1) if tag else None,
                "reason": reason,
                "leaders": [{"code": c, "name": n.strip()} for c, n in leaders],
            })
    best = {}
    for it in items:
        k = (it["concept"], it.get("board_code") or it.get("clid"))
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
    codes_file = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else OUT / "supp_codes.txt"
    codes = [x.strip() for x in codes_file.read_text("utf-8").splitlines() if x.strip()]
    done = load_done()
    todo = [c for c in codes if c not in done]
    limit = int(sys.argv[2]) if len(sys.argv) > 2 else len(todo)
    todo = todo[:limit]
    print("待补抓 %d 只（已抓 %d）" % (len(todo), len(done)), flush=True)
    if not todo:
        return 0
    failed = []
    fh = open(JSONL, "a", encoding="utf-8")
    t0 = time.time()

    def work(code):
        body, url = fetch(code)
        return code, body, url

    with cf.ThreadPoolExecutor(max_workers=WORKERS) as ex:
        for n, (code, body, url) in enumerate(ex.map(work, todo), 1):
            if body is None:
                failed.append({"code": code, "url": url})
            else:
                rec = {"code": code, "url": url,
                       "fetched_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                       "concepts": parse(body)}
                with lock:
                    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
                    fh.flush()
            if n % 50 == 0:
                print("进度 %d/%d 用时 %.0fs 失败 %d" % (n, len(todo), time.time() - t0, len(failed)),
                      flush=True)
    fh.close()
    print("完成 %d 只，失败 %d 只，用时 %.0fs" % (len(todo) - len(failed), len(failed),
                                            time.time() - t0))
    if failed:
        print("失败名单:", ",".join(x["code"] for x in failed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
