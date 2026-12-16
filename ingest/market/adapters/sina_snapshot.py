#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""独立第二源：新浪行情快照 hq.sinajs.cn —— 个股快照（SH/SZ/BJ）。

接口实测（2026-12-13，VM 直连，必须带 Referer: https://finance.sina.com.cn）：
  GET https://hq.sinajs.cn/list=sh600519,sz000001,bj920000
  GBK 编码，每行形如：
    var hq_str_sh600519="贵州茅台,1538.680,1525.520,1542.000,1550.000,1510.600,
      1541.990,1542.000,4968462,7631113358.000,...,2026-12-11,15:34:59,00,...";
字段位（已逐条核对 600519/000001/300308/920000，以实际返回为准）：
  0=名称  1=open(今开)  2=prev_close(昨收)  3=close(现价/收盘)  4=high(最高)
  5=low(最低)  8=volume(股)  9=amount(元)  30=date(YYYY-MM-DD)  31=time(HH:MM:SS)

口径铁律：
- volume 原始单位「股」→ 库内「手」= round(股/100, 2)；amount 已是「元」，与库内一致；
- 日期校验：批次内任一非空行情行的 f[30] != trade_date → 整批丢弃并记录，不许硬塞；
- 单批 ≤500 只，批间 sleep 0.3s；网络失败重试 3 次并退避，最终失败批次如实记录；
- 本适配器只出标准化行，不写库、不定 verified、不与主源合并。
"""
import time
import urllib.request
import urllib.error
from pathlib import Path

from ..common import fnum, save_raw

ADAPTER = "sina_snapshot"
TARGET = "quotes_daily"
BATCH = 500
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
REFERER = "https://finance.sina.com.cn"
URL = "https://hq.sinajs.cn/list="
TIMEOUT = 20
RETRIES = 3                 # 含首次共 3 轮，失败批次如实记录
BACKOFF = (1.0, 2.0, 4.0)   # 指数退避
BATCH_SLEEP = 0.3           # 批间固定间隔

# 适配器对外暴露的六个可核验字段（与 quality.assess 的 FIELDS 对齐）
COMPARE_FIELDS = ("open", "high", "low", "close", "volume", "amount")


def _prefix(code):
    """600519.SH -> sh600519；000001.SZ -> sz000001；920000.BJ -> bj920000。"""
    num, suf = code.split(".")
    return {"SH": "sh", "SZ": "sz", "BJ": "bj"}[suf] + num


def _decode(raw_bytes):
    """新浪 GBK 编码；坏字替换，不抛。"""
    return raw_bytes.decode("gbk", errors="replace")


def _parse_line(line, trade_date):
    """解析单行 var hq_str_xxx="...";。

    返回 (dbcode, row)；空行（停牌/无数据）、字段不足、日期不符返回 None。
    row: {code,name,open,high,low,close,prev_close,volume(手),amount(元),
          pct_chg,date,time}。
    """
    line = line.strip()
    if not line or "=" not in line:
        return None
    head, _, body = line.partition("=")
    sym = head.strip().split("_")[-1]               # sh600519
    body = body.strip().strip(";").strip('"')
    if not body:
        return None                                 # 停牌/无行情：空串
    f = body.split(",")
    if len(f) < 32:
        return None
    # 代码反解：sh600519 -> 600519.SH
    num = sym[2:]
    suf = {"sh": "SH", "sz": "SZ", "bj": "BJ"}[sym[:2]]
    dbcode = f"{num}.{suf}"

    date_s, time_s = f[30].strip(), f[31].strip()
    if date_s != trade_date:
        return None                                 # 日期不符：行级兜底，批次级先拦

    open_, prev_close, close = fnum(f[1]), fnum(f[2]), fnum(f[3])
    high, low = fnum(f[4]), fnum(f[5])
    if close is None:
        return None
    # 停牌/无报价占位：SZ 停牌股新浪把 open/close/high/low 全填 0.000、量额为 0。
    # 0 不是真实报价，按「缺失」处理，禁止拿 0 顶替 close 进第二源比对。
    if close == 0.0:
        return None
    raw_vol = fnum(f[8])
    amount = fnum(f[9])
    # 股 → 手：round(股/100, 2)；缺量记 None，不用 0 顶替
    volume_hand = round(raw_vol / 100.0, 2) if raw_vol is not None else None
    pct_chg = None
    if prev_close and prev_close > 0:
        pct_chg = round((close / prev_close - 1) * 100, 4)
    return dbcode, {
        "code": dbcode,
        "name": f[0],
        "open": open_,
        "high": high,
        "low": low,
        "close": close,
        "prev_close": prev_close,
        "volume": volume_hand,                      # 手
        "amount": amount,                           # 元
        "pct_chg": pct_chg,
        "date": date_s,
        "time": time_s,
    }


def batch_dates(raw_text, trade_date):
    """批次日期校验：返回 (ok, seen_dates, n_lines, n_empty, reason)。

    批次内任一非空行情行的 f[30] != trade_date → ok=False（整批丢弃，由调用方记录）。
    """
    seen, n_lines, n_empty = set(), 0, 0
    for line in raw_text.splitlines():
        line = line.strip()
        if not line or "=" not in line:
            continue
        _, _, body = line.partition("=")
        body = body.strip().strip(";").strip('"')
        if not body:
            n_empty += 1
            continue
        f = body.split(",")
        if len(f) < 32:
            continue
        n_lines += 1
        seen.add(f[30].strip())
    if n_lines == 0:
        return False, seen, n_lines, n_empty, "批次无有效行情行（空/403/全停牌）"
    bad = seen - {trade_date}
    if bad:
        return False, seen, n_lines, n_empty, f"日期不符：响应日期 {sorted(bad)} != 目标 {trade_date}"
    return True, seen, n_lines, n_empty, None


def fetch(trade_date, universe=None, raw_dir=None, batch_size=BATCH):
    """拉取全量个股快照。

    universe: [(code, name, market), ...]（SH/SZ/BJ）。
    raw_dir : 给定则把每批原始文本写到 <raw_dir>/batch_XXX.txt；
              否则走 common.save_raw 落到 ingest/raw/market/<date>/sina_snapshot/。

    返回 {"batches": [(page, raw_text)], "universe": universe,
          "failed_batches": [...], "rejected_batches": [...], "n_ok": N}。
    网络失败重试 RETRIES 轮并退避，最终失败如实进 failed_batches，不阻塞其余批次。
    """
    assert universe, "sina_snapshot.fetch 需要注入股票池 universe"
    groups = [universe[i:i + batch_size] for i in range(0, len(universe), batch_size)]
    batches, failed_batches, rejected_batches = [], [], []
    for idx, grp in enumerate(groups, 1):
        q = ",".join(_prefix(c) for c, _n, _m in grp)
        url = URL + q
        raw_text, ok = None, False
        for attempt in range(1, RETRIES + 1):
            try:
                req = urllib.request.Request(
                    url, headers={"User-Agent": UA, "Referer": REFERER})
                with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                    raw_text = _decode(resp.read())
                ok = True
                break
            except (urllib.error.URLError, urllib.error.HTTPError,
                    TimeoutError, OSError) as e:
                if attempt == RETRIES:
                    failed_batches.append(
                        f"batch_{idx:03d}: 网络失败 {type(e).__name__}: {e}")
                    break
                time.sleep(BACKOFF[attempt - 1])
        if not ok:
            time.sleep(BATCH_SLEEP)
            continue

        # 批次级日期校验：不符整批丢弃并记录，不许硬塞
        ok_date, seen, n_lines, n_empty, reason = batch_dates(raw_text, trade_date)
        if not ok_date:
            rejected_batches.append(
                f"batch_{idx:03d}: {reason}（有效行 {n_lines}，空行 {n_empty}）")
            time.sleep(BATCH_SLEEP)
            continue

        page = f"batch_{idx:03d}"
        if raw_dir:
            Path(raw_dir).mkdir(parents=True, exist_ok=True)
            (Path(raw_dir) / f"{page}.txt").write_text(
                raw_text, encoding="utf-8")
        else:
            save_raw(ADAPTER, trade_date, page, raw_text, ext="txt")
        batches.append((page, raw_text))
        time.sleep(BATCH_SLEEP)

    return {"batches": batches, "universe": universe,
            "failed_batches": failed_batches,
            "rejected_batches": rejected_batches,
            "n_ok": len(batches)}


def parse(payload, trade_date):
    """解析为标准化行；股→手；日期不符行兜底丢弃。返回 (rows, line_rejected)。"""
    rows, line_rejected = [], 0
    for _page, text in payload["batches"]:
        for line in text.splitlines():
            got = _parse_line(line, trade_date)
            if got is None:
                # 空行（停牌）不计入 line_rejected；只记真的日期不符/坏行
                if line.strip() and "=" in line:
                    _, _, body = line.partition("=")
                    body = body.strip().strip(";").strip('"')
                    if body and len(body.split(",")) >= 32:
                        line_rejected += 1
                continue
            _dbcode, row = got
            rows.append(row)
    return rows, line_rejected


def build_second(rows, source_id, source_name):
    """把标准化行转成 quality.assess 需要的 second 字典：
    {code: {field: (value, source_id, source_name)}}，仅六个可核验字段。
    """
    second = {}
    for r in rows:
        cell = {}
        for f in COMPARE_FIELDS:
            v = r.get(f)
            if v is None:
                continue
            cell[f] = (v, source_id, source_name)
        if cell:
            second[r["code"]] = cell
    return second
