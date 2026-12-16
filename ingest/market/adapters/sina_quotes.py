#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抽样校验源：新浪 KLineData（money.finance.sina.com.cn）——仅收盘/成交量/涨跌幅。

实测（2026-12-11，VM 直连，需 Referer: https://finance.sina.com.cn/）：
  GET https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/
      CN_MarketData.getKLineData?symbol=sh600519&scale=240&ma=no&datalen=8
  返回 JSON 数组：{day,open,high,low,close,volume}。

口径铁律（与拍板一致）：
- 新浪 KLineData **无 amount（成交额）字段**，故本源**不参与成交额校验**，amount 恒 NULL，
  禁止用其他源金额冒充；
- volume 原始单位为「股」→ 入库/比对前 round(raw/100, 2) 转「手」，parser 断言；
- 仅参与：收盘相对差 ≤0.5%、成交量(手)相对差 ≤1%、涨跌幅绝对差 ≤0.1pct；
- 不复权。
"""
import json
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

from ..common import fnum, save_raw

ADAPTER = "sina_quotes"
TARGET = "quotes_daily_sample"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
REFERER = "https://finance.sina.com.cn/"
URL = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
       "CN_MarketData.getKLineData")
TIMEOUT = 10
RETRIES = 2
BACKOFF = (1, 3)
MAX_WORKERS = 4


def _prefix(code):
    """600519.SH -> sh600519；000001.SZ -> sz000001；920000.BJ -> bj920000。"""
    num, suf = code.split(".")
    return {"SH": "sh", "SZ": "sz", "BJ": "bj"}[suf] + num


def _one(dbcode):
    """单票取近 datalen 根日线；返回 (dbcode, raw_text)，失败抛异常由上层计数。"""
    sym = _prefix(dbcode)
    q = f"{URL}?symbol={sym}&scale=240&ma=no&datalen=8"
    for attempt in range(RETRIES + 1):
        try:
            req = urllib.request.Request(q, headers={"User-Agent": UA, "Referer": REFERER})
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
            return dbcode, raw
        except (urllib.error.URLError, urllib.error.HTTPError,
                TimeoutError, OSError):
            if attempt == RETRIES:
                raise
            time.sleep(BACKOFF[attempt])


def fetch(symbols, trade_date):
    """并发取多票日线，返回 {'by_code': {dbcode: raw_text}, 'failed': [dbcode,...]}。

    symbols: 数据库代码列表（600519.SH）。失败按缺失计，不阻塞主源入库。
    """
    by_code, failed = {}, []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futs = {ex.submit(_one, c): c for c in symbols}
        for fut in as_completed(futs):
            code = futs[fut]
            try:
                _, raw = fut.result()
                by_code[code] = raw
            except Exception:
                failed.append(code)
    save_raw(ADAPTER, trade_date, "sample",
             json.dumps(by_code, ensure_ascii=False), ext="json")
    return {"by_code": by_code, "failed": failed}


def parse(payload, trade_date):
    """解析为标准化抽样行；volume 股→手断言；amount 恒 NULL。"""
    rows = []
    for code, raw in payload["by_code"].items():
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if not data:
            continue
        last = data[-1]
        close = fnum(last.get("close"))
        raw_vol = fnum(last.get("volume"))
        if close is None or raw_vol is None:
            continue
        # 股 → 手：round(raw/100, 2)；断言结果为非负
        volume_hand = round(raw_vol / 100.0, 2)
        assert volume_hand >= 0, f"sina volume 转手异常 {code}"
        # 涨跌幅：用最后两根收盘推算
        prev_close = fnum(data[-2].get("close")) if len(data) >= 2 else None
        pct = None
        if prev_close and prev_close > 0:
            pct = (close / prev_close - 1) * 100
        rows.append({
            "date": trade_date,
            "code": code,
            "close": close,
            "volume": volume_hand,          # 手
            "amount": None,                 # 新浪无成交额，禁止冒充
            "pct_chg": pct,
            "prev_close": prev_close,
        })
    return rows
