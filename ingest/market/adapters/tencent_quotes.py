#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""主源：腾讯行情 qt.gtimg.cn —— 个股快照（SH/SZ/BJ）。

接口实测（2026-12-10 夜，VM 直连，无需 Referer / 代理）：
  GET https://qt.gtimg.cn/q=sh600000,sz000001,bj920000
  GBK 编码，按 ~ 分割。字段位（已逐条核对）：
    1=名称  3=现价  4=昨收  5=今开  6=成交量(手)
    30=时间戳  31=涨跌额  32=涨跌幅%  33=最高  34=最低
    37=成交额(万元 → 元需 ×10000)  38=换手率%  39=市盈率(TTM)

批量 60 只/请求。缺失一律 NULL，金额换算为「元」，成交量「手」。
"""
import time
import urllib.request
import urllib.error

from ..common import fnum, save_raw

ADAPTER = "tencent_quotes"
TARGET = "quotes_daily"
BATCH = 60
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"


def _amount_yuan(f):
    """从 ~ 分割字段取成交额（元）：优先 f[35] 三元组第三段（精确元），
    回退 f[37]（万元）×10000。"""
    if len(f) > 35:
        parts = f[35].split("/")
        if len(parts) >= 3:
            v = fnum(parts[2])
            if v is not None:
                return v
    return (fnum(f[37]) or 0.0) * 10000.0


def _prefix(code_with_suffix):
    """600000.SH -> sh600000；000001.SZ -> sz000001；920000.BJ -> bj920000。"""
    num, suf = code_with_suffix.split(".")
    return {"SH": "sh", "SZ": "sz", "BJ": "bj"}[suf] + num


def _settlement_ok(raw_text, trade_date):
    """结算断言：取首个行情行 v[30]（YYYYMMDDHHMMSS），须 == 目标交易日 且 时间 >=15:00:00。

    返回 (ok, v30, reason)。未结算/无行 -> ok=False。
    """
    want = trade_date.replace("-", "")
    for line in raw_text.splitlines():
        line = line.strip()
        if "~" not in line or "=" not in line:
            continue
        body = line.split("=", 1)[1].strip().strip(";").strip('"')
        f = body.split("~")
        if len(f) <= 30:
            continue
        v30 = f[30].strip()
        if len(v30) >= 14 and v30[:8] == want and v30[8:] >= "150000":
            return True, v30, None
        return False, v30, f"未结算：v[30]={v30}"
    return False, None, "无有效行情行"


def fetch(trade_date, universe=None):
    """拉取全部个股快照。universe: [(code, name, market), ...]。

    返回 {'batches':[(page_name, raw_text)], 'universe':universe}，
    每批原始文本同时落盘 raw/market/<date>/tencent_quotes/。
    """
    assert universe, "tencent_quotes.fetch 需要注入股票池 universe"
    groups = [universe[i:i + BATCH] for i in range(0, len(universe), BATCH)]
    batches = []
    failed_batches = []
    for idx, grp in enumerate(groups, 1):
        q = ",".join(_prefix(c) for c, _n, _m in grp)
        url = "https://qt.gtimg.cn/q=" + q
        raw_text = None
        settled = False
        # HTTP 取数 + 结算断言；未结算重试 2 次（间隔 3s），仍不满足整批不入库
        for attempt in (1, 2, 3):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": UA})
                with urllib.request.urlopen(req, timeout=20) as resp:
                    raw_text = resp.read().decode("gbk", errors="replace")
            except (urllib.error.URLError, urllib.error.HTTPError,
                    TimeoutError, OSError) as e:
                if attempt == 3:
                    failed_batches.append(f"batch_{idx:03d}: 网络失败 {e}")
                    break
                time.sleep(1.5 * attempt)
                continue
            ok_set, v30, _reason = _settlement_ok(raw_text, trade_date)
            if ok_set:
                settled = True
                break
            # 未结算：再试，最多到第 3 轮
            if attempt == 3:
                failed_batches.append(f"batch_{idx:03d} 未结算：v[30]={v30}")
                break
            time.sleep(3)
        if settled:
            page = f"batch_{idx:03d}"
            save_raw(ADAPTER, trade_date, page, raw_text, ext="txt")
            batches.append((page, raw_text))
        time.sleep(0.15)
    return {"batches": batches, "universe": universe, "failed_batches": failed_batches}


def parse(payload, trade_date):
    """解析为标准化行（不含 source_id / verified，由调度层补）。"""
    num2code = {c.split(".")[0]: c for c, _n, _m in payload["universe"]}
    rows = []
    for _page, text in payload["batches"]:
        for line in text.splitlines():
            line = line.strip()
            if not line or "=" not in line:
                continue
            body = line.split("=", 1)[1].strip().strip(";").strip('"')
            f = body.split("~")
            if len(f) < 40:
                continue
            close = fnum(f[3])
            if close is None:
                continue
            code = num2code.get(f[2])
            if code is None:
                continue
            rows.append({
                "date": trade_date,
                "code": code,
                "name": f[1],
                "open": fnum(f[5]),
                "high": fnum(f[33]),
                "low": fnum(f[34]),
                "close": close,
                "prev_close": fnum(f[4]),
                # 成交量统一存「手」：688/689 科创板字段6单位为股，需 ÷100 转手；
                # 其余板块字段6本身即手。
                "volume": (fnum(f[6]) or 0.0) / 100.0 if f[2].startswith(("688", "689"))
                          else fnum(f[6]),
                # 金额优先取 f[35]「收盘/量/额(元)」三元组的精确元值；
                # 缺失再回退 f[37] 万元 ×10000。
                "amount": _amount_yuan(f),
                "turnover": fnum(f[38]),
                "pct_chg": fnum(f[32]),
                "pe_ttm": fnum(f[39]),
                "dividend_yield": None,                      # 腾讯无股息率口径，置 NULL
                # v[44]=流通市值(亿) v[45]=总市值(亿) → ×1e8 转元；拿不到全 NULL
                "float_mv": (fnum(f[44]) or 0.0) * 1e8 if fnum(f[44]) is not None else None,
                "total_mv": (fnum(f[45]) or 0.0) * 1e8 if fnum(f[45]) is not None else None,
                "mv_source": "tencent" if (fnum(f[44]) is not None or fnum(f[45]) is not None) else None,
                "ts": f[30],
            })
    return rows


def save(rows, con, source_id):
    """UPSERT 已校验行，返回 (inserted, failed)。重复 (date,code) 覆盖更新、不翻倍。"""
    inserted = 0
    failed = 0
    for r in rows:
        try:
            con.execute(
                "INSERT INTO quotes_daily(date,code,open,high,low,close,volume,amount,"
                "turnover,pct_chg,pe_ttm,dividend_yield,total_mv,float_mv,mv_source,"
                "source_id,fetched_at,verified) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT(date,code) DO UPDATE SET open=excluded.open,high=excluded.high,"
                "low=excluded.low,close=excluded.close,volume=excluded.volume,amount=excluded.amount,"
                "turnover=excluded.turnover,pct_chg=excluded.pct_chg,pe_ttm=excluded.pe_ttm,"
                "dividend_yield=excluded.dividend_yield,total_mv=excluded.total_mv,"
                "float_mv=excluded.float_mv,mv_source=excluded.mv_source,"
                "source_id=excluded.source_id,"
                "fetched_at=excluded.fetched_at,verified=excluded.verified",
                (r["date"], r["code"], r["open"], r["high"], r["low"], r["close"],
                 r["volume"], r["amount"], r["turnover"], r["pct_chg"], r["pe_ttm"],
                 r["dividend_yield"], r.get("total_mv"), r.get("float_mv"),
                 r.get("mv_source"), source_id, r["fetched_at"], r["verified"]),
            )
            inserted += 1
        except Exception:
            failed += 1
    con.commit()
    return inserted, failed
