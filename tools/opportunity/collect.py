#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""机会推荐 · 数据采集层（只采集与源探测，不写库、不改 App、不改 config/）。

用法：
    python3 tools/opportunity/collect.py --date 2026-12-11 --out ingest/research/2026-12-11
    python3 tools/opportunity/collect.py --date 2026-12-11 --dry-run
    python3 tools/opportunity/collect.py --date 2026-12-11 --codes 600519,000001,300750
    python3 tools/opportunity/collect.py --date 2026-12-11 --codes-file codes.txt
    python3 tools/opportunity/collect.py --only policy,news

铁律：抓不到就写空数组 / null 字段，并在 probe.json 与 collect_log.json 里写明原因，
绝不编造任何数据。每个 host 最小请求间隔 ≥1.0s（GitHub ≥6s），同 host 并发 ≤1，
全局并发 ≤3；429/403/5xx/超时按 1s/2s/4s 指数退避，最多重试 3 次。
"""
import argparse
import datetime as dt
import gzip
import json
import sqlite3
import os
import pathlib
import re
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

ROOT = pathlib.Path(__file__).resolve().parent.parent.parent

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

# ---------------------------------------------------------------------------
# 限速 / 退避基础设施
# ---------------------------------------------------------------------------
_HOST_GAP = {"api.github.com": 6.0}          # GitHub 未认证 10 次/分钟，间隔拉大
_DEFAULT_GAP = 1.0
_HOST_LOCKS = {}
_HOST_LOCKS_GUARD = threading.Lock()
_LAST_REQ = {}

# 退避序列：第 1/2/3 次重试前等待 1s/2s/4s
_BACKOFF = [1.0, 2.0, 4.0]
_MAX_RETRIES = 3
_TIMEOUT = 20


def _host_lock(host):
    with _HOST_LOCKS_GUARD:
        if host not in _HOST_LOCKS:
            _HOST_LOCKS[host] = threading.Lock()
        return _HOST_LOCKS[host]


def _throttle(host):
    """在 host 锁内调用：保证同 host 串行 + 最小间隔。"""
    gap = _HOST_GAP.get(host, _DEFAULT_GAP)
    now = time.time()
    last = _LAST_REQ.get(host, 0.0)
    wait = gap - (now - last)
    if wait > 0:
        time.sleep(wait)
    _LAST_REQ[host] = time.time()


def _host_of(url):
    m = re.match(r"https?://([^/]+)", url)
    return m.group(1) if m else url


def _now_iso():
    return dt.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")


def http_call(method, url, name, probe_list, headers=None, data=None,
              params=None, timeout=_TIMEOUT):
    """带限速 + 指数退避的请求。返回 (resp, error, retries, probe_entry)。

    probe_list 为本次运行的探测记录列表，每次尝试（含失败）都登记。
    """
    host = _host_of(url)
    lock = _host_lock(host)
    last_err = None
    for attempt in range(_MAX_RETRIES + 1):
        with lock:
            _throttle(host)
            t0 = time.time()
            try:
                s = requests.Session()
                s.headers.update({"User-Agent": UA})
                r = s.request(method, url, headers=headers or {}, data=data,
                               params=params, timeout=timeout,
                               allow_redirects=True)
                el = (time.time() - t0) * 1000.0
                code = r.status_code
                if code in (429, 403) or 500 <= code < 600:
                    raise requests.HTTPError("HTTP %d" % code)
                entry = {
                    "name": name, "url": url, "method": method,
                    "status": "ok" if r.content else "degraded",
                    "http_code": code, "bytes": len(r.content),
                    "latency_ms": round(el), "note": "",
                    "checked_at": _now_iso(),
                }
                probe_list.append(entry)
                return r, None, attempt, entry
            except Exception as e:  # 网络错误 / 超时 / 429 / 403 / 5xx
                el = (time.time() - t0) * 1000.0
                last_err = "%s: %s" % (type(e).__name__, e)
                code = getattr(getattr(e, "response", None), "status_code", None)
                entry = {
                    "name": name, "url": url, "method": method,
                    "status": "down", "http_code": code, "bytes": 0,
                    "latency_ms": round(el), "note": "attempt %d: %s" % (attempt + 1, last_err),
                    "checked_at": _now_iso(),
                }
                probe_list.append(entry)
                if attempt < _MAX_RETRIES:
                    time.sleep(_BACKOFF[attempt])
    return None, last_err, _MAX_RETRIES, None


# ---------------------------------------------------------------------------
# 通用小工具
# ---------------------------------------------------------------------------
def strip_tags(s):
    if s is None:
        return ""
    s = re.sub(r"<[^>]+>", "", str(s))
    return re.sub(r"\s+", " ", s).replace("\xa0", " ").strip()


def to_float(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def to_int(v):
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return None


# ---------------------------------------------------------------------------
# 1) policy.json —— 国务院最新政策（中国政府网）
# ---------------------------------------------------------------------------
def collect_policy(run_date, probe_list):
    """保留全部条目（不按日期筛），由下游按日期筛。"""
    url = "https://www.gov.cn/zhengce/zuixin/ZUIXINZHENGCE.json"
    r, err, retries, _ = http_call("GET", url, "gov_policy", probe_list)
    if err:
        return [], err, retries
    try:
        arr = r.json()
    except Exception as e:
        return [], "json parse failed: %s: %s" % (type(e).__name__, e), retries
    out = []
    for it in arr or []:
        out.append({
            "title": strip_tags(it.get("TITLE")),
            "url": it.get("URL") or None,
            "publisher": "中国政府网",
            "publish_date": (it.get("DOCRELPUBTIME") or "")[:10] or None,
            "sub_title": strip_tags(it.get("SUB_TITLE")),
        })
    return out, None, retries


# ---------------------------------------------------------------------------
# 2) announcements.json —— 巨潮公告（POST，按目标日过滤，最多 5 页）
# ---------------------------------------------------------------------------
def collect_announcements(run_date, probe_list):
    base = "http://www.cninfo.com.cn/new/hisAnnouncement/query"
    headers = {
        "Referer": "http://www.cninfo.com.cn/new/commonUrl?url=disclosure/list/notice",
        "X-Requested-With": "XMLHttpRequest",
        "Content-Type": "application/x-www-form-urlencoded",
    }
    out = []
    seen = set()
    retries_total = 0
    last_err = None
    for page in range(1, 6):
        form = {
            "pageNum": str(page), "pageSize": "30", "tabName": "fulltext",
            "seDate": "%s~%s" % (run_date, run_date),
            "sortName": "time", "sortType": "desc", "isHLtitle": "true",
        }
        r, err, retries, _ = http_call("POST", base, "cninfo_announce_p%d" % page,
                                       probe_list, headers=headers, data=form)
        retries_total += retries
        if err:
            last_err = err
            break
        try:
            j = r.json()
        except Exception as e:
            last_err = "json parse failed p%d: %s: %s" % (page, type(e).__name__, e)
            break
        anns = j.get("announcements") or []
        if not anns:
            break
        page_had_target = False
        for a in anns:
            aid = a.get("announcementId")
            if aid and aid in seen:
                continue
            ts = a.get("announcementTime")
            pub_date = None
            if ts:
                try:
                    pub_date = dt.datetime.fromtimestamp(int(ts) / 1000).strftime("%Y-%m-%d")
                except Exception:
                    pub_date = None
            if pub_date and pub_date != run_date:
                continue  # 服务端 seDate 可能有边界，客户端再筛一道
            page_had_target = True
            seen.add(aid)
            adj = a.get("adjunctUrl")
            url = ("http://static.cninfo.com.cn/%s" % adj) if adj else None
            out.append({
                "code": a.get("secCode"),
                "name": strip_tags(a.get("secName")),
                "title": strip_tags(a.get("announcementTitle")),
                "url": url,
                "publish_date": pub_date,
                "column": a.get("pageColumn"),
            })
        if not j.get("hasMore"):
            break
        if not page_had_target:
            break
    if not out and last_err:
        return [], last_err, retries_total
    return out, last_err, retries_total


# ---------------------------------------------------------------------------
# 3) news.json —— 东方财富快讯(101/102) + 新浪 7x24
# ---------------------------------------------------------------------------
def _strip_ajax_var(text):
    m = re.search(r"var\s+ajaxResult\s*=\s*(\{.*\})\s*;?\s*$", text, re.S)
    return m.group(1) if m else None


def collect_news(run_date, probe_list):
    out = []
    seen = set()
    retries_total = 0
    errors = []

    # 东方财富快讯 101 / 102
    for tag, pub in (("102", "东方财富快讯"), ("101", "东方财富快讯")):
        url = ("https://newsapi.eastmoney.com/kuaixun/v1/"
               "getlist_%s_ajaxResult_50_1_.html" % tag)
        r, err, retries, _ = http_call("GET", url, "em_kuaixun_%s" % tag,
                                       probe_list,
                                       headers={"Referer": "https://kuaixun.eastmoney.com/"})
        retries_total += retries
        if err:
            errors.append("em_kuaixun_%s: %s" % (tag, err))
            continue
        raw = _strip_ajax_var(r.content.decode(r.apparent_encoding or "utf-8", "ignore"))
        if not raw:
            errors.append("em_kuaixun_%s: shell strip failed" % tag)
            continue
        try:
            j = json.loads(raw)
        except Exception as e:
            errors.append("em_kuaixun_%s: json parse %s: %s" % (tag, type(e).__name__, e))
            continue
        for it in j.get("LivesList") or []:
            show = (it.get("showtime") or "")[:16]
            if not show.startswith(run_date):
                continue
            key = it.get("url_w") or it.get("title")
            if key in seen:
                continue
            seen.add(key)
            out.append({
                "title": strip_tags(it.get("title")),
                "url": it.get("url_w") or it.get("url_unique") or None,
                "publisher": pub,
                "publish_date": show or None,
                "excerpt": strip_tags(it.get("digest")),
            })

    # 新浪 7x24
    url = ("https://zhibo.sina.com.cn/api/zhibo/feed?"
           "page=1&page_size=50&zhibo_id=152")
    r, err, retries, _ = http_call("GET", url, "sina_7x24", probe_list,
                                   headers={"Referer": "https://finance.sina.com.cn/"})
    retries_total += retries
    if err:
        errors.append("sina_7x24: %s" % err)
    else:
        try:
            j = r.json()
            feed = (((j.get("result") or {}).get("data") or {}).get("feed") or {})
            for it in feed.get("list") or []:
                ct = (it.get("create_time") or "")[:16]
                if not ct.startswith(run_date):
                    continue
                text = strip_tags(it.get("rich_text"))
                key = it.get("docurl") or text
                if key in seen:
                    continue
                seen.add(key)
                out.append({
                    "title": text,
                    "url": it.get("docurl") or None,
                    "publisher": "新浪财经7x24",
                    "publish_date": ct or None,
                    "excerpt": text,
                })
        except Exception as e:
            errors.append("sina_7x24: json parse %s: %s" % (type(e).__name__, e))

    err = "; ".join(errors) if errors else None
    return out, err, retries_total


# ---------------------------------------------------------------------------
# 4) reports.json —— 东财研报列表（qType=0 行业研报翻页，qType=1 个股 1 页）
# ---------------------------------------------------------------------------
def _map_report(it, qtype):
    info_code = it.get("infoCode") or None
    return {
        "title": strip_tags(it.get("title")),
        "org": it.get("orgSName") or None,
        "stock_code": it.get("stockCode") or None,
        "stock_name": it.get("stockName") or None,
        "publish_date": (it.get("publishDate") or "")[:10] or None,
        "info_code": info_code,
        "url": ("https://data.eastmoney.com/report/info/%s.html" % info_code) if info_code else None,
        "rating": it.get("emRatingName") or it.get("sRatingName") or None,
        "report_type": it.get("reportType"),
    }


def collect_reports(run_date, probe_list):
    out = []
    seen = set()
    retries_total = 0
    errors = []

    # qType=0 行业研报：最多 3 页
    for page in range(1, 4):
        url = ("https://reportapi.eastmoney.com/report/list?"
               "pageNo=%d&pageSize=100&beginTime=%s&endTime=%s&qType=0"
               % (page, run_date, run_date))
        r, err, retries, _ = http_call("GET", url, "em_report_q0_p%d" % page,
                                       probe_list,
                                       headers={"Referer": "https://data.eastmoney.com/"})
        retries_total += retries
        if err:
            errors.append("qType0 p%d: %s" % (page, err))
            break
        try:
            j = r.json()
        except Exception as e:
            errors.append("qType0 p%d json: %s: %s" % (page, type(e).__name__, e))
            break
        data = j.get("data") or []
        if not data:
            break
        for it in data:
            if (it.get("publishDate") or "")[:10] != run_date:
                continue
            ic = it.get("infoCode")
            if ic in seen:
                continue
            seen.add(ic)
            out.append(_map_report(it, 0))
        if page >= int(j.get("TotalPage") or 1):
            break

    # qType=1 个股研报：1 页
    url = ("https://reportapi.eastmoney.com/report/list?"
           "pageNo=1&pageSize=100&beginTime=%s&endTime=%s&qType=1" % (run_date, run_date))
    r, err, retries, _ = http_call("GET", url, "em_report_q1_p1", probe_list,
                                   headers={"Referer": "https://data.eastmoney.com/"})
    retries_total += retries
    if err:
        errors.append("qType1: %s" % err)
    else:
        try:
            j = r.json()
            for it in j.get("data") or []:
                if (it.get("publishDate") or "")[:10] != run_date:
                    continue
                ic = it.get("infoCode")
                if ic in seen:
                    continue
                seen.add(ic)
                out.append(_map_report(it, 1))
        except Exception as e:
            errors.append("qType1 json: %s: %s" % (type(e).__name__, e))

    err = "; ".join(errors) if errors else None
    return out, err, retries_total


# ---------------------------------------------------------------------------
# 5) opensource.json —— GitHub 搜索（5 个查询，每查询 1 页，≥6s 间隔）
# ---------------------------------------------------------------------------
GH_QUERIES = [
    ("ai-infra", "AI infrastructure pushed:>%s"),
    ("semiconductor", "semiconductor pushed:>%s"),
    ("robotics", "robotics pushed:>%s"),
    ("storage", "storage database pushed:>%s"),
    ("power-energy", "power grid energy pushed:>%s"),
]

# pushed:> 若直接用目标日（当天）几乎没有新推送，取目标日前 14 天作为“近期活跃”窗口。
GH_LOOKBACK_DAYS = 14


def collect_opensource(run_date, probe_list):
    out = []
    seen = set()
    retries_total = 0
    errors = []
    try:
        lookback = (dt.date.fromisoformat(run_date) -
                    dt.timedelta(days=GH_LOOKBACK_DAYS)).isoformat()
    except ValueError:
        lookback = run_date
    for label, qtpl in GH_QUERIES:
        q = qtpl % lookback
        params = {"q": q, "sort": "stars", "order": "desc", "per_page": 10}
        r, err, retries, _ = http_call("GET", "https://api.github.com/search/repositories",
                                       "gh_search_%s" % label, probe_list,
                                       headers={"Accept": "application/vnd.github+json"},
                                       params=params)
        retries_total += retries
        if err:
            errors.append("gh_%s: %s" % (label, err))
            continue
        try:
            j = r.json()
        except Exception as e:
            errors.append("gh_%s json: %s: %s" % (label, type(e).__name__, e))
            continue
        if "items" not in j:
            errors.append("gh_%s: %s" % (label, j.get("message") or "no items"))
            continue
        for it in j.get("items") or []:
            full = it.get("full_name")
            if full in seen:
                continue
            seen.add(full)
            out.append({
                "repo": full,
                "url": it.get("html_url"),
                "stars": it.get("stargazers_count"),
                "forks": it.get("forks_count"),
                "language": it.get("language"),
                "description": it.get("description"),
                "topics": it.get("topics") or [],
                "pushed_at": it.get("pushed_at"),
                "created_at": it.get("created_at"),
                "query": q,
            })
    err = "; ".join(errors) if errors else None
    return out, err, retries_total


# ---------------------------------------------------------------------------
# 6) company_profile.json —— 东财 F10 公司概况 + 主营构成（仅传入的候选代码）
# ---------------------------------------------------------------------------
def _market_prefix(code):
    if code.startswith(("600", "601", "603", "605", "688", "689", "900")):
        return "SH"
    if code.startswith(("000", "001", "002", "003", "300", "301", "200")):
        return "SZ"
    if code.startswith(("430", "830", "831", "832", "833", "834", "835",
                        "836", "837", "838", "839", "870", "871", "872",
                        "873", "920", "921")):
        return "BJ"
    return None


def _decode_business_analysis(r):
    raw = r.content
    if raw[:2] == b"\x1f\x8b":  # 显式 gzip 兜底（requests 通常已自动解压）
        raw = gzip.decompress(raw)
    return json.loads(raw.decode("utf-8", "ignore"))


def collect_company_profile(run_date, probe_list, codes):
    result = {}
    retries_total = 0
    errors = []
    if not codes:
        return result, None, retries_total  # 未给代码：空对象，不算失败

    for code in codes:
        code = code.strip()
        if not code or not re.fullmatch(r"\d{6}", code):
            result[code or "?"] = {"error": "invalid code format (need 6 digits)"}
            continue
        prefix = _market_prefix(code)
        entry = {
            "name": None, "industry_em": None, "business_scope": None,
            "main_business": None, "products": [], "revenue_breakdown": [],
            "source_url": None, "fetched_at": _now_iso(),
        }
        if prefix is None:
            entry["error"] = "cannot infer market prefix for %s" % code
            result[code] = entry
            continue

        survey_url = ("https://emweb.securities.eastmoney.com/PC_HSF10/"
                      "CompanySurvey/PageAjax?code=%s%s" % (prefix, code))
        r, err, retries, _ = http_call("GET", survey_url, "f10_survey_%s" % code,
                                       probe_list,
                                       headers={"Referer": "https://emweb.securities.eastmoney.com/"})
        retries_total += retries
        entry["source_url"] = survey_url
        jbzl = None
        if err:
            entry["error"] = "CompanySurvey: %s" % err
            errors.append("%s survey: %s" % (code, err))
        else:
            try:
                j = r.json()
                jbzl = (j.get("jbzl") or [{}])[0]
                entry["name"] = jbzl.get("SECURITY_NAME_ABBR")
                entry["industry_em"] = jbzl.get("EM2016")
                entry["business_scope"] = jbzl.get("BUSINESS_SCOPE")
            except Exception as e:
                entry["error"] = "CompanySurvey parse: %s: %s" % (type(e).__name__, e)
                errors.append("%s survey parse: %s" % (code, e))

        biz_url = ("https://emweb.securities.eastmoney.com/PC_HSF10/"
                   "BusinessAnalysis/PageAjax?code=%s%s" % (prefix, code))
        r2, err2, retries2, _ = http_call("GET", biz_url, "f10_biz_%s" % code,
                                          probe_list,
                                          headers={"Referer": "https://emweb.securities.eastmoney.com/"})
        retries_total += retries2
        if err2:
            entry["error"] = (entry.get("error") or "") + ("; BusinessAnalysis: %s" % err2)
            errors.append("%s biz: %s" % (code, err2))
        else:
            try:
                bj = _decode_business_analysis(r2)
                zyfw = (bj.get("zyfw") or [{}])[0]
                if not entry["business_scope"]:
                    entry["business_scope"] = zyfw.get("BUSINESS_SCOPE")
                jyps = (bj.get("jyps") or [{}])[0]
                entry["main_business"] = jyps.get("BUSINESS_REVIEW")
                zygcfx = bj.get("zygcfx") or []
                # 取最新报告期
                dates = sorted({x.get("REPORT_DATE") or "" for x in zygcfx}, reverse=True)
                if dates:
                    latest = dates[0]
                    for x in zygcfx:
                        if x.get("REPORT_DATE") != latest:
                            continue
                        if str(x.get("MAINOP_TYPE")) == "2":  # 产品
                            entry["products"].append(x.get("ITEM_NAME"))
                        entry["revenue_breakdown"].append({
                            "item": x.get("ITEM_NAME"),
                            "revenue": to_int(x.get("MAIN_BUSINESS_INCOME")),
                            "ratio": to_float(x.get("MBI_RATIO")),
                            "period": (latest or "")[:10] or None,
                        })
            except Exception as e:
                entry["error"] = (entry.get("error") or "") + ("; BusinessAnalysis parse: %s: %s" % (type(e).__name__, e))
                errors.append("%s biz parse: %s" % (code, e))

        result[code] = entry

    err = "; ".join(errors) if errors else None
    return result, err, retries_total


# ---------------------------------------------------------------------------
# 7) index_history.json —— 新浪指数日线（120 根）
# ---------------------------------------------------------------------------
INDEX_SYMBOLS = ["sh000001", "sz399001", "sz399006", "sh000688",
                 "sh000300", "sh000905", "sh000852", "bj899050"]


def collect_index_history(run_date, probe_list):
    out = {}
    retries_total = 0
    errors = []
    for sym in INDEX_SYMBOLS:
        url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
               "CN_MarketData.getKLineData?symbol=%s&scale=240&ma=no&datalen=120" % sym)
        r, err, retries, _ = http_call("GET", url, "sina_kline_%s" % sym, probe_list,
                                       headers={"Referer": "https://finance.sina.com.cn/"})
        retries_total += retries
        if err:
            errors.append("%s: %s" % (sym, err))
            continue
        try:
            bars = r.json()
        except Exception as e:
            errors.append("%s json: %s: %s" % (sym, type(e).__name__, e))
            continue
        rows = []
        for b in bars or []:
            rows.append({
                "date": b.get("day"),
                "open": to_float(b.get("open")),
                "high": to_float(b.get("high")),
                "low": to_float(b.get("low")),
                "close": to_float(b.get("close")),
                "volume": to_int(b.get("volume")),
            })
        out[sym] = rows
    err = "; ".join(errors) if errors else None
    return out, err, retries_total


# ---------------------------------------------------------------------------
# 落盘（原子写）+ 断点续跑
# ---------------------------------------------------------------------------
def atomic_write_json(path, obj):
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def _merge_probe(path, new_list):
    """v9.7（审计 D1）：同一 run_date 内会有两次采集（全量 + only=company_profile），
    原先直接覆盖 probe.json，导致只剩最后一次（全 f10）的探活证据。改为按 (name,url) 合并保留。"""
    old = []
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8")) or []
        except Exception:
            old = []
    merged = {}
    for r in list(old) + list(new_list):
        if isinstance(r, dict):
            merged[(r.get("name"), r.get("url"), r.get("method"))] = r
    return list(merged.values())


def _merge_log(path, new_log):
    """同上：collect_log 的 items 按 item 名合并，保留两次采集各自的计数与耗时。"""
    old = {}
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8")) or {}
        except Exception:
            old = {}
    items = {}
    for r in (old.get("items") or []):
        items[r.get("item")] = r
    for r in (new_log.get("items") or []):
        items[r.get("item")] = r
    order = list(ITEMS)
    merged = dict(old)
    merged.update({k: v for k, v in new_log.items() if k != "items"})
    merged["items"] = sorted(
        [r for r in items.values() if r],
        key=lambda r: order.index(r.get("item")) if r.get("item") in order else 99)
    return merged


def resume_skip(path):
    try:
        if path.exists() and path.stat().st_size > 0:
            json.loads(path.read_text(encoding="utf-8"))
            return True
    except Exception:
        return False
    return False


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------
ITEMS = {
    "policy": ("policy.json", collect_policy),
    "announcements": ("announcements.json", collect_announcements),
    "news": ("news.json", collect_news),
    "reports": ("reports.json", collect_reports),
    "opensource": ("opensource.json", collect_opensource),
    "company_profile": ("company_profile.json", collect_company_profile),
    "index_history": ("index_history.json", collect_index_history),
}


def load_codes(args):
    codes = []
    if args.codes:
        codes += [c.strip() for c in args.codes.split(",") if c.strip()]
    if args.codes_file:
        p = pathlib.Path(args.codes_file)
        if p.exists():
            for line in p.read_text(encoding="utf-8").splitlines():
                line = line.split("#")[0].strip()
                if line:
                    codes.append(line)
    # 去重保序
    seen = set()
    out = []
    for c in codes:
        if c not in seen:
            seen.add(c)
            out.append(c)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="机会推荐数据采集层（只采集，不写库）")
    ap.add_argument("--date", required=True, help="目标日 YYYY-MM-DD")
    ap.add_argument("--out", default=None, help="输出目录，默认 ingest/research/<date>")
    ap.add_argument("--only", default=None, help="只跑指定采集项，逗号分隔")
    ap.add_argument("--dry-run", action="store_true", help="只探测不落盘（不写数据文件）")
    ap.add_argument("--resume", dest="resume", action="store_true", default=True)
    ap.add_argument("--no-resume", dest="resume", action="store_false")
    ap.add_argument("--codes", default=None, help="6 位代码逗号分隔，供 company_profile")
    ap.add_argument("--codes-file", default=None, help="每行一个 6 位代码的文本")
    args = ap.parse_args(argv)

    # 校验日期（严格 YYYY-MM-DD，拒绝 20261211 这类紧凑写法）
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date):
        print("ERROR: --date 必须是 YYYY-MM-DD", file=sys.stderr)
        return 2
    try:
        dt.date.fromisoformat(args.date)
    except ValueError:
        print("ERROR: --date 不是合法日期：%s" % args.date, file=sys.stderr)
        return 2

    out_dir = pathlib.Path(args.out) if args.out else ROOT / "ingest" / "research" / args.date
    out_dir.mkdir(parents=True, exist_ok=True)

    selected = list(ITEMS.keys())
    if args.only:
        wanted = [x.strip() for x in args.only.split(",") if x.strip()]
        unknown = [x for x in wanted if x not in ITEMS]
        if unknown:
            print("ERROR: 未知采集项 %s（可选：%s）" % (unknown, ", ".join(ITEMS)), file=sys.stderr)
            return 2
        selected = wanted

    codes = load_codes(args)
    probe_list = []
    log_items = []
    started_at = _now_iso()

    def run_item(name):
        fname, fn = ITEMS[name]
        fpath = out_dir / fname
        record = {"item": name, "requested": True, "ok": False, "failed": False,
                  "retries": 0, "error": None, "finished_at": None,
                  "file": str(fpath), "count": 0, "skipped": False}
        # 断点续跑
        if args.resume and not args.dry_run and resume_skip(fpath):
            try:
                record["count"] = len(json.loads(fpath.read_text(encoding="utf-8")))
            except Exception:
                pass
            record["skipped"] = True
            record["ok"] = True
            record["finished_at"] = _now_iso()
            return record
        try:
            if name == "company_profile":
                data, err, retries = fn(args.date, probe_list, codes)
            else:
                data, err, retries = fn(args.date, probe_list)
        except Exception as e:
            data, err, retries = None, "%s: %s" % (type(e).__name__, e), 0
            record["failed"] = True
        record["retries"] = retries or 0
        record["error"] = err
        record["finished_at"] = _now_iso()
        if err and (data is None or (isinstance(data, list) and len(data) == 0)):
            record["failed"] = True
            record["ok"] = False
        else:
            record["ok"] = True
            record["failed"] = bool(err)  # 部分成功记 degraded：ok 但 error 非空
        record["count"] = len(data) if hasattr(data, "__len__") else 0
        if not args.dry_run and not record["skipped"]:
            atomic_write_json(fpath, data if data is not None else
                              ({} if name == "company_profile" else []))
        return record

    # 全局并发 ≤3，同 host 由锁串行
    with ThreadPoolExecutor(max_workers=3) as ex:
        futs = {ex.submit(run_item, n): n for n in selected}
        for fut in as_completed(futs):
            rec = fut.result()
            log_items.append(rec)

    log_items.sort(key=lambda r: list(ITEMS).index(r["item"]))
    finished_at = _now_iso()
    collect_log = {
        "run_date": args.date,
        "started_at": started_at,
        "finished_at": finished_at,
        "dry_run": args.dry_run,
        "out_dir": str(out_dir),
        "codes": codes,
        "items": log_items,
    }

    any_run = any(not r["skipped"] for r in log_items)
    # dry-run 只探测不落盘：不写任何文件（含 probe/collect_log），可达性打印到 stdout。
    # 全量断点续跑（全部跳过）时也保留已有 probe/collect_log，不写空白覆盖。
    if not args.dry_run and (any_run or not (out_dir / "collect_log.json").exists()):
        atomic_write_json(out_dir / "probe.json",
                          _merge_probe(out_dir / "probe.json", probe_list))
        atomic_write_json(out_dir / "collect_log.json",
                          _merge_log(out_dir / "collect_log.json", collect_log))

    # 汇总打印
    print("=" * 60)
    print("采集完成（dry_run=%s） 日期=%s 输出=%s" % (args.dry_run, args.date, out_dir))
    unfinished = []
    for rec in log_items:
        flag = "OK" if rec["ok"] and not rec["error"] else (
            "DEGRADED" if rec["ok"] else "FAIL")
        skip = " [skipped-resume]" if rec["skipped"] else ""
        print("  %-16s %-9s count=%-6d retries=%d%s" %
              (rec["item"], flag, rec["count"], rec["retries"], skip))
        if rec["error"]:
            print("      └─ %s" % rec["error"])
        if not rec["ok"]:
            unfinished.append(rec["item"])
    # 原始资料层：采集成功即写原文（policy / announcement / report），解析失败也不丢
    if not args.dry_run:
        try:
            import sys as _s
            _s.path.insert(0, str(ROOT))
            from ingest.raw import store as _raw
            _con = sqlite3.connect(str(Config.DB if hasattr(Config, "DB") else (ROOT / "db" / "stock.db")),
                                   isolation_level=None)
            _st = _raw.backfill_dir(_con, out_dir, batch_id="collect-%s" % args.date)
            _con.close()
            print("raw_items 落库（原文层）：%s" % json.dumps(
                {k: {kk: v[kk] for kk in ("inserted", "skipped", "failed")} for k, v in _st.items()},
                ensure_ascii=False))
        except Exception as e:                                        # noqa: BLE001
            print("raw_items 落库失败（不影响本次采集结果落盘）：%s" % e)

    # probe status 分布
    dist = {}
    for p in probe_list:
        dist[p["status"]] = dist.get(p["status"], 0) + 1
    print("probe status 分布: %s" % json.dumps(dist, ensure_ascii=False))
    if args.dry_run:
        print("--- dry-run 逐源探测明细（不落盘）---")
        for p in probe_list:
            print("  [%s] %s %s http=%s bytes=%s latency=%sms %s" %
                  (p["status"], p["method"], p["name"], p["http_code"],
                   p["bytes"], p["latency_ms"], p["note"]))
    print("未完成项: %s" % ("、".join(unfinished) if unfinished else "无"))
    return 0 if not unfinished else 1


if __name__ == "__main__":
    raise SystemExit(main())
