#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""构建全量 A 股股票池（代码 + 名称 + 市场）。

来源优先级：
1. 深交所官方 A 股列表接口（CATALOGID=1110）
2. 上交所官方股票列表接口（getStockListData2.do）
3. 北交所：新浪行情中心 hs_a 节点里 bj 前缀部分（交易所官网无公开 JSON 接口）
输出：ingest/ths/universe.json
"""
import json
import pathlib
import re
import subprocess
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "ingest" / "ths"
OUT.mkdir(parents=True, exist_ok=True)
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")


def curl(url, referer=None, binary=False):
    cmd = ["curl", "-s", "-L", "-m", "40", "-A", UA]
    if referer:
        cmd += ["-e", referer]
    cmd.append(url)
    data = subprocess.run(cmd, capture_output=True).stdout
    return data if binary else data.decode("utf-8", "ignore")


def szse():
    """深交所 A 股列表：分页 JSON。"""
    out = []
    page = 1
    while True:
        u = ("https://www.szse.cn/api/report/ShowReport/data?SHOWTYPE=JSON&CATALOGID=1110"
             f"&TABKEY=tab1&PAGENO={page}")
        t = curl(u, referer="https://www.szse.cn/market/product/stock/list/index.html")
        try:
            d = json.loads(t)[0]
        except Exception:
            break
        meta = d.get("metadata") or {}
        for row in d.get("data") or []:
            code = (row.get("A股代码") or "").strip()
            name = (row.get("A股简称") or "").strip()
            if re.fullmatch(r"\d{6}", code) and name:
                out.append({"code": code, "name": name, "market": "SZ",
                            "source": "深交所 A股列表接口"})
        if page >= int(meta.get("pagecount") or 1):
            break
        page += 1
        time.sleep(0.2)
    return out


def sse():
    out = []
    page = 1
    while True:
        u = ("http://query.sse.com.cn/security/stock/getStockListData2.do?isPagination=true"
             "&stockCode=&csrcCode=&areaName=&stockType=1&pageHelp.cacheSize=1"
             f"&pageHelp.beginPage={page}&pageHelp.pageSize=1000&pageHelp.pageNo={page}")
        t = curl(u, referer="http://www.sse.com.cn/")
        try:
            d = json.loads(t)
        except Exception:
            break
        rows = ((d.get("pageHelp") or {}).get("data")) or []
        for row in rows:
            code = (row.get("SECURITY_CODE_A") or "").strip()
            name = (row.get("SECURITY_ABBR_A") or "").strip()
            if re.fullmatch(r"\d{6}", code) and name:
                out.append({"code": code, "name": name, "market": "SH",
                            "source": "上交所股票列表接口"})
        total = int((d.get("pageHelp") or {}).get("total") or 0)
        if len(out) >= total or not rows:
            break
        page += 1
        time.sleep(0.2)
    return out


def bse_via_sina():
    out, page = [], 1
    while True:
        u = ("http://vip.stock.finance.sina.com.cn/quotes_service/api/json_v2.php/"
             f"Market_Center.getHQNodeData?page={page}&num=100&sort=symbol&asc=1&node=hs_bjs")
        t = curl(u)
        try:
            rows = json.loads(t)
        except Exception:
            break
        if not rows:
            break
        for r in rows:
            code = (r.get("code") or "").strip()
            name = (r.get("name") or "").strip()
            if re.fullmatch(r"\d{6}", code) and name:
                out.append({"code": code, "name": name, "market": "BJ",
                            "source": "新浪行情中心 hs_bjs（北交所）"})
        page += 1
        time.sleep(0.2)
    return out


def main():
    uni = {}
    for fn in (szse, sse, bse_via_sina):
        try:
            rows = fn()
        except Exception as e:
            print("失败:", fn.__name__, e)
            rows = []
        print("%s: %d" % (fn.__name__, len(rows)))
        for r in rows:
            uni.setdefault(r["code"], r)
    data = sorted(uni.values(), key=lambda x: x["code"])
    (OUT / "universe.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
    by = {}
    for r in data:
        by[r["market"]] = by.get(r["market"], 0) + 1
    print("合计 %d 只：%s" % (len(data), by))
    print("样例:", data[:3], data[-3:])


if __name__ == "__main__":
    main()
