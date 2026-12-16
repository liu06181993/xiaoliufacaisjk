#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取申万官方指数成分股（index_publish/details/component_stocks）。

用途：为「申万两级行业树」提供**官方**父级证据——
某 L2 的成分集是否被某个 L1 的成分集包含；同时给出官方个股→L1/L2 归属。
输出：ingest/fin_supp/sw_comp/{code}.json
"""
import json, pathlib, time, requests, urllib3
urllib3.disable_warnings()
ROOT = pathlib.Path(__file__).resolve().parent.parent.parent
OUT = ROOT / "ingest" / "fin_supp" / "sw_comp"
API = ("https://www.swsresearch.com/institute-sw/api/index_publish/details/"
       "component_stocks/?page=%d&page_size=500&swindexcode=%s")
H = {"User-Agent": "Mozilla/5.0", "Referer": "https://www.swsresearch.com/"}


def fetch(code):
    out, page, total = [], 1, None
    while page <= 10:
        for attempt in range(3):
            try:
                r = requests.get(API % (page, code), headers=H, verify=False, timeout=60)
                if r.status_code != 200:
                    time.sleep(2); continue
                d = r.json().get("data") or {}
                break
            except Exception:
                time.sleep(2); d = None
        else:
            return None
        if d is None:
            return None
        total = d.get("count")
        for x in d.get("results") or []:
            out.append({"code": x.get("stockcode"), "name": x.get("stockname"),
                        "weight": x.get("newweight"), "begin": (x.get("beginningdate") or "")[:10]})
        if not d.get("next"):
            break
        page += 1
        time.sleep(0.25)
    return {"code": code, "count": total, "rows": out}


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    meta = json.loads((ROOT / "audit_rec/scratch_indtree/sw_current.json").read_text("utf-8"))
    codes = [(x["swindexcode"], "L1", x["swindexname"]) for x in meta["一级行业"]] + \
            [(x["swindexcode"], "L2", x["swindexname"]) for x in meta["二级行业"]]
    for code, lv, name in codes:
        p = OUT / ("%s.json" % code)
        if p.exists():
            print("skip", code, flush=True); continue
        d = fetch(code)
        if not d:
            print("FAIL", code, name, flush=True); continue
        d["level"], d["name"] = lv, name
        p.write_text(json.dumps(d, ensure_ascii=False), "utf-8")
        print(code, lv, name, len(d["rows"]), flush=True)
        time.sleep(0.3)
    print("DONE", flush=True)
