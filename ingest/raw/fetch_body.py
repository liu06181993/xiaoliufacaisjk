#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""phase3b · 正文补抓（body_fetch）

为已入库的 raw_items 补抓正文：只读主库、不改写 raw_items 任何字段，
原始响应与抽取正文全部落到 ingest/raw/bodies/，审计结果写到
phase3b/body_fetch/bodies.jsonl。

按域名分派：
  - www.gov.cn（policy）：HTML 正文抽取，优先 .pages_content，
    兜底 .TRS_Editor，再兜底通用最大文本块启发式；脚本/样式/导航剔除。
  - static.cninfo.com.cn（announcement）：下载 PDF，pymupdf 提取文本；
    扫描件无文本层 → status=no_text_layer（不 OCR、不臆造）。
  - data.eastmoney.com（research_note）：JS 反爬 / 验证页 / 纯前端壳 →
    status=access_restricted（不绕过、不伪造）。
  - 其他域名：通用最大文本块抽取。

状态白名单：ok | empty | no_text_layer | access_restricted | http_error | blocked | failed
失败一律如实记，不许写成 ok。

断点续跑：已有 .txt 且 sha256 与 bodies.jsonl 记录一致则跳过；
--max-seconds N 到点停止派发新任务（在飞任务收尾后退出），下次直接续跑。

用法：
  python3 ingest/raw/fetch_body.py                 # 全量（断点续跑）
  python3 ingest/raw/fetch_body.py --max-seconds 600 --resume
  python3 ingest/raw/fetch_body.py --report-only   # 仅重生成 coverage_report.md
"""
import argparse
import concurrent.futures as cf
import hashlib
import json
import os
import re
import sys
import threading
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

import requests  # noqa: E402
from bs4 import BeautifulSoup  # noqa: E402
import pymupdf  # noqa: E402

ITEMS_JSON = ROOT / "phase3b" / "body_fetch" / "items.json"
BODIES_DIR = ROOT / "ingest" / "raw" / "bodies"
OUT_JSONL = ROOT / "phase3b" / "body_fetch" / "bodies.jsonl"
REPORT_MD = ROOT / "phase3b" / "body_fetch" / "coverage_report.md"

MAX_RAW_BYTES = 2 * 1024 * 1024          # 单文件 2MB 截断
TIMEOUT = 25                              # 单请求 25s
RETRIES = 2                               # 失败重试 2 次（共 3 次尝试）
BACKOFF_BASE = 1.5                        # 指数退避基数（秒）
TOTAL_MAX_WORKERS = 8

# 每域名：并发上限 + 请求最小间隔（秒）
DOMAIN_POLICY = {
    "gov": {"max_workers": 4, "interval": 0.2},
    "cninfo": {"max_workers": 4, "interval": 0.0},
    "eastmoney": {"max_workers": 2, "interval": 0.0},
    "other": {"max_workers": 2, "interval": 0.0},
}

STATUSES = {"ok", "empty", "no_text_layer", "access_restricted",
            "http_error", "blocked", "failed"}

# 反爬 / 验证页特征（命中即 access_restricted，不绕过）
BLOCK_MARKERS = [
    "captcha", "安全验证", "滑动验证", "滑块验证", "访问受限", "环境异常",
    "请输入验证码", "人机验证", "人机校验", "反爬虫",
    "403 Forbidden", "请求过于频繁", "访问被拒绝",
]
# 页面壳（无服务端正文）判定：正文少于该字符视为空壳
MIN_BODY_CHARS = 20                       # 少于此视为 empty

HEADERS = {
    "User-Agent": ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept-Language": "zh-CN,zh;q=0.9",
}


# ---------------------------------------------------------------- 纯函数（可单测）

def classify_host(url: str) -> str:
    """按 source_url 分派：gov / cninfo / eastmoney / other。"""
    m = re.match(r"https?://([^/]+)", url or "")
    host = (m.group(1) if m else "").lower()
    if host.endswith("gov.cn"):
        return "gov"
    if host.endswith("cninfo.com.cn"):
        return "cninfo"
    if host.endswith("eastmoney.com"):
        return "eastmoney"
    return "other"


def is_access_restricted(html: str) -> bool:
    """检测 JS 反爬 / 验证码 / 验证页特征。命中即受限，不绕过。"""
    if not html:
        return False
    low = html[:200000].lower()
    return any(mk.lower() in low for mk in BLOCK_MARKERS)


def _drop_noise(soup: BeautifulSoup) -> None:
    for tag in soup(["script", "style", "noscript", "nav", "header",
                     "footer", "aside", "iframe"]):
        tag.decompose()


def _block_text(node) -> str:
    """取节点文本，段落间换行，折叠多余空行。"""
    raw = node.get_text("\n")
    lines = [ln.strip() for ln in raw.splitlines()]
    lines = [ln for ln in lines if ln]
    return "\n".join(lines).strip()


def largest_block_text(soup: BeautifulSoup) -> str:
    """通用启发式：选纯文本最长的块容器作为正文（老页面兜底）。"""
    best = ""
    for node in soup.find_all(["div", "article", "section", "td", "p"]):
        # 跳过明显的导航/列表容器
        cls = " ".join(node.get("class", []) or []) if node.has_attr("class") else ""
        if re.search(r"nav|menu|footer|header|sidebar|comment|relate", cls, re.I):
            continue
        txt = _block_text(node)
        if len(txt) > len(best):
            best = txt
    return best


def extract_gov_body(html: str) -> str:
    """gov.cn 正文：.pages_content → .TRS_Editor → 最大文本块。"""
    soup = BeautifulSoup(html, "html.parser")
    _drop_noise(soup)
    for selector in (".pages_content", ".TRS_Editor"):
        node = soup.select_one(selector)
        if node:
            txt = _block_text(node)
            if len(txt) >= MIN_BODY_CHARS:
                return txt
    return largest_block_text(soup)


def generic_extract(html: str) -> str:
    """其他域名通用抽取：标题块 + 最大文本块。"""
    soup = BeautifulSoup(html, "html.parser")
    _drop_noise(soup)
    return largest_block_text(soup)


def extract_pdf_text(data: bytes):
    """pymupdf 提取 PDF 文本。返回 (text, status)。

    status=None 表示正常（text 可能为空，由调用方判 empty）；
    无文本层（扫描件）返回 status='no_text_layer'。
    """
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as e:  # 损坏 / 非 PDF
        return "", "failed:%s" % type(e).__name__
    parts = []
    with doc:
        for page in doc:
            parts.append(page.get_text())
    text = "".join(parts).strip()
    if not text:
        return "", "no_text_layer"
    return text, None


def should_skip(record: dict, txt_path: Path) -> bool:
    """断点跳过：已有记录、状态终态、txt 存在且 sha256 一致。"""
    if not record or record.get("status") not in STATUSES:
        return False
    if not txt_path.exists():
        return False
    actual = sha256_file(txt_path)
    return actual == record.get("sha256")


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ---------------------------------------------------------------- 限速 / 抓取

class DomainLimiter:
    """每域名并发信号量 + 最小请求间隔。"""

    def __init__(self, max_workers: int, interval: float):
        self.sem = threading.Semaphore(max_workers)
        self.interval = interval
        self._lock = threading.Lock()
        self._last = 0.0

    def acquire(self):
        self.sem.acquire()
        with self._lock:
            now = time.monotonic()
            wait = self._last + self.interval - now
            if wait > 0:
                time.sleep(wait)
            self._last = time.monotonic()

    def release(self):
        self.sem.release()


def get_with_retry(session: requests.Session, url: str):
    """带退避重试的 GET。返回 (resp, err, http_code)。

    err 为 None 表示成功（含非 2xx，由调用方按状态码分类）；
    网络层异常耗尽重试 → err='blocked'；其他异常 → err='failed'。
    """
    last_exc = None
    for attempt in range(RETRIES + 1):
        try:
            resp = session.get(url, timeout=TIMEOUT, headers=HEADERS,
                               allow_redirects=True)
            return resp, None, resp.status_code
        except (requests.ConnectionError, requests.Timeout,
                requests.exceptions.ChunkedEncodingError) as e:
            last_exc = e
            err = "blocked"
        except requests.RequestException as e:
            last_exc = e
            err = "failed"
        if attempt < RETRIES:
            time.sleep(BACKOFF_BASE * (attempt + 1))
    return None, err, None


# ---------------------------------------------------------------- 单条处理

def _decode(resp: requests.Response) -> str:
    if not resp.encoding or resp.encoding.lower() == "iso-8859-1":
        resp.encoding = resp.apparent_encoding or "utf-8"
    try:
        return resp.content.decode(resp.encoding, errors="replace")
    except LookupError:
        return resp.content.decode("utf-8", errors="replace")


def _save_raw(raw_id: int, host: str, content: bytes) -> dict:
    """落原始响应（2MB 截断，记录 truncated）。返回 {raw_path, truncated}。"""
    BODIES_DIR.mkdir(parents=True, exist_ok=True)
    ext = "pdf" if host == "cninfo" else "html"
    truncated = 0
    if len(content) > MAX_RAW_BYTES:
        content = content[:MAX_RAW_BYTES]
        truncated = 1
    path = BODIES_DIR / ("%d.%s" % (raw_id, ext))
    path.write_bytes(content)
    return {"raw_path": str(path.relative_to(ROOT)), "truncated": truncated}


def _save_text(raw_id: int, text: str) -> dict:
    BODIES_DIR.mkdir(parents=True, exist_ok=True)
    path = BODIES_DIR / ("%d.txt" % raw_id)
    data = text.encode("utf-8")
    path.write_bytes(data)
    return {"txt_path": str(path.relative_to(ROOT)),
            "chars": len(text),
            "sha256": hashlib.sha256(data).hexdigest()}


def process_item(item: dict, session: requests.Session,
                 limiter: DomainLimiter, total_sem: threading.Semaphore) -> dict:
    raw_id = item["id"]
    kind = item["kind"]
    url = item["source_url"]
    host = classify_host(url)
    base = {"raw_id": raw_id, "kind": kind, "http_code": None, "chars": 0,
            "sha256": None, "txt_path": None, "error": None,
            "fetched_at": datetime.now().isoformat(timespec="seconds")}

    total_sem.acquire()
    limiter.acquire()
    try:
        resp, err, code = get_with_retry(session, url)
    finally:
        limiter.release()
        total_sem.release()

    if err:  # 网络层耗尽重试
        base.update({"status": err, "error": "network: %s" % err})
        return base

    base["http_code"] = code
    if code and code >= 400:
        base.update({"status": "http_error",
                     "error": "HTTP %s" % code})
        return base

    body = resp.content or b""
    saved = _save_raw(raw_id, host, body)
    base.update({k: v for k, v in saved.items() if k in ("raw_path", "truncated")})

    try:
        if host == "cninfo":
            if not body.startswith(b"%PDF"):
                if is_access_restricted(_decode(resp)):
                    base.update({"status": "access_restricted",
                                 "error": "interstitial/verify page (non-PDF)"})
                else:
                    base.update({"status": "failed",
                                 "error": "unexpected non-PDF response"})
                return base
            text, pstatus = extract_pdf_text(body)
            if pstatus == "no_text_layer":
                base.update({"status": "no_text_layer",
                             "error": "scanned PDF without text layer; no OCR"})
                return base
            if pstatus and pstatus.startswith("failed:"):
                base.update({"status": "failed", "error": "pdf parse " + pstatus})
                return base
            if len(text) < MIN_BODY_CHARS:
                base.update({"status": "empty", "error": "extracted text too short"})
                return base
            base.update({**_save_text(raw_id, text), "status": "ok"})
            return base

        html = _decode(resp)
        if host == "eastmoney":
            # 不绕过：研报正文由前端 JS 经私有接口渲染，
            # 不调用该接口、不伪造正文，一律 access_restricted（原始响应留档审计）。
            base.update({"status": "access_restricted",
                         "error": "JS-rendered report page; not fetched via private API to avoid bypass"})
            return base
        if is_access_restricted(html):
            base.update({"status": "access_restricted",
                         "error": "anti-bot/verify page detected"})
            return base
        text = extract_gov_body(html) if host == "gov" else generic_extract(html)
        if len(text) < MIN_BODY_CHARS:
            base.update({"status": "empty", "error": "no body text extracted"})
            return base
        base.update({**_save_text(raw_id, text), "status": "ok"})
        return base
    except Exception as e:  # 解析异常留痕，不冒充成功
        base.update({"status": "failed", "error": "%s: %s" % (type(e).__name__, e)})
        return base


# ---------------------------------------------------------------- 编排

def load_items() -> list:
    return json.loads(ITEMS_JSON.read_text(encoding="utf-8"))


def load_existing() -> dict:
    out = {}
    if OUT_JSONL.exists():
        for ln in OUT_JSONL.read_text(encoding="utf-8").splitlines():
            ln = ln.strip()
            if not ln:
                continue
            try:
                rec = json.loads(ln)
            except json.JSONDecodeError:
                continue
            out[rec["raw_id"]] = rec
    return out


def write_jsonl(records: dict) -> None:
    tmp = OUT_JSONL.with_suffix(".jsonl.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        for rid in sorted(records, key=lambda x: int(x)):
            f.write(json.dumps(records[rid], ensure_ascii=False, sort_keys=True) + "\n")
    os.replace(tmp, OUT_JSONL)


def run(items: list, existing: dict, max_seconds: float | None,
        workers: int = TOTAL_MAX_WORKERS, limit: int | None = None) -> dict:
    BODIES_DIR.mkdir(parents=True, exist_ok=True)
    session = requests.Session()
    limiters = {h: DomainLimiter(**DOMAIN_POLICY[h]) for h in DOMAIN_POLICY}
    total_sem = threading.Semaphore(workers)

    pending = []
    skipped = 0
    for it in items:
        rid = it["id"]
        rec = existing.get(rid)
        txt_path = BODIES_DIR / ("%d.txt" % rid)
        if should_skip(rec, txt_path):
            skipped += 1
            continue
        pending.append(it)
    if limit:
        pending = pending[:limit]

    started = time.monotonic()
    done = 0
    stop = False
    results = dict(existing)

    with cf.ThreadPoolExecutor(max_workers=workers) as ex:
        futures = {}
        for it in pending:
            if max_seconds and (time.monotonic() - started) > max_seconds:
                stop = True
                break
            host = classify_host(it["source_url"])
            futures[ex.submit(process_item, it, session,
                              limiters[host], total_sem)] = it
        for fut in cf.as_completed(futures):
            res = fut.result()
            results[res["raw_id"]] = res
            done += 1
            if done % 50 == 0:
                write_jsonl(results)
                elapsed = time.monotonic() - started
                print("[progress] %d done, %.0fs elapsed" % (done, elapsed),
                      flush=True)

    write_jsonl(results)
    return {"total": len(items), "skipped": skipped, "fetched": done,
            "stopped_by_time": stop, "elapsed": time.monotonic() - started}


# ---------------------------------------------------------------- 报告

def _pct(n: int, total: int) -> str:
    return "%.1f%%" % (100.0 * n / total) if total else "—"


def _percentile(vals: list, p: float) -> int:
    if not vals:
        return 0
    s = sorted(vals)
    k = min(len(s) - 1, int(round((p / 100.0) * (len(s) - 1))))
    return s[k]


def build_report(records: dict, items: list) -> str:
    by_kind = {}
    ok_chars = {"policy": [], "announcement": [], "research_note": []}
    ok_samples = []
    for it in items:
        rec = records.get(it["id"])
        if not rec:
            continue
        k = it["kind"]
        row = by_kind.setdefault(k, {"total": 0})
        row["total"] += 1
        row[rec["status"]] = row.get(rec["status"], 0) + 1
        if rec["status"] == "ok":
            n = rec.get("chars") or 0
            ok_chars[k].append(n)
            ok_samples.append((it, rec, n))

    lines = []
    lines.append("# phase3b 正文补抓覆盖率报告（body_fetch）\n")
    lines.append("> 正文只用于阅读与证据追溯，不改写原文、不据此新增评分。\n")
    ts = datetime.now().isoformat(timespec="seconds")
    lines.append("生成时间：%s；条目总数：%d。\n" % (ts, len(items)))

    status_order = ["ok", "empty", "no_text_layer", "access_restricted",
                    "http_error", "blocked", "failed"]
    lines.append("## 一、按 kind 的状态分布\n")
    lines.append("| kind | 总数 | " + " | ".join(status_order) + " |")
    lines.append("|---|---|" + "---|" * len(status_order))
    grand_total = 0
    grand = {s: 0 for s in status_order}
    grand_ok_chars = []
    for k in ("policy", "announcement", "research_note"):
        row = by_kind.get(k, {"total": 0})
        grand_total += row["total"]
        cells = []
        for s in status_order:
            n = row.get(s, 0)
            grand[s] += n
            cells.append("%d（%s）" % (n, _pct(n, row["total"])))
        lines.append("| %s | %d | %s |" % (k, row["total"], " | ".join(cells)))
        grand_ok_chars.extend(ok_chars[k])
    cells = []
    for s in status_order:
        cells.append("%d（%s）" % (grand[s], _pct(grand[s], grand_total)))
    lines.append("| **合计** | **%d** | %s |" % (grand_total, " | ".join(cells)))

    lines.append("\n## 二、正文字符数分布（仅 ok）\n")
    lines.append("| kind | ok 数 | 总字符数 | P50 | P90 |")
    lines.append("|---|---|---|---|---|")
    for k in ("policy", "announcement", "research_note"):
        vals = ok_chars[k]
        total_chars = sum(vals)
        lines.append("| %s | %d | %d | %d | %d |" % (
            k, len(vals), total_chars, _percentile(vals, 50),
            _percentile(vals, 90)))
    lines.append("| **合计** | %d | %d | %d | %d |" % (
        len(grand_ok_chars), sum(grand_ok_chars),
        _percentile(grand_ok_chars, 50), _percentile(grand_ok_chars, 90)))

    # 失败 top 原因
    lines.append("\n## 三、失败 top 原因\n")
    err_counter = {}
    for rec in records.values():
        if rec["status"] in ("ok", "empty"):
            continue
        key = "%s: %s" % (rec["status"], (rec.get("error") or "")[:80])
        err_counter[key] = err_counter.get(key, 0) + 1
    if err_counter:
        lines.append("| 原因 | 条数 |")
        lines.append("|---|---|")
        for k, n in sorted(err_counter.items(), key=lambda x: -x[1])[:10]:
            lines.append("| %s | %d |" % (k.replace("|", "/"), n))
    else:
        lines.append("无失败条目。")

    # 抽样 10 条人工可核对
    lines.append("\n## 四、抽样 10 条（id + 标题 + 正文首 120 字）\n")
    sample = []
    # 按 kind 分层均匀抽取，不足 10 条再从其余 ok 条目补齐
    per_kind = {"policy": 5, "announcement": 5, "research_note": 0}
    buckets = {k: [] for k in per_kind}
    rest = []
    for it, rec, n in ok_samples:
        if it["kind"] in buckets:
            buckets[it["kind"]].append((it, rec))
        else:
            rest.append((it, rec))
    for k, want in per_kind.items():
        b = buckets[k]
        if not b:
            continue
        step = max(1, len(b) // want)
        sample.extend(b[::step][:want])
    for extra in rest:
        if len(sample) >= 10:
            break
        sample.append(extra)
    sample = sample[:10]
    lines.append("| raw_id | kind | 标题 | 正文首120字 |")
    lines.append("|---|---|---|---|")
    for it, rec in sample:
        txt = (Path(ROOT / rec["txt_path"]).read_text(encoding="utf-8")
               if rec.get("txt_path") and (ROOT / rec["txt_path"]).exists() else "")
        head = txt[:120].replace("\n", " ").replace("|", "/")
        lines.append("| %d | %s | %s | %s |" % (
            it["id"], it["kind"], it["title"][:40].replace("|", "/"), head))

    lines.append("\n## 五、使用边界\n")
    lines.append("本文档与 bodies.jsonl 中的正文只用于阅读与证据追溯，"
                 "不改写原文、不据此新增评分；raw_items 原文标题/URL/哈希未被修改。\n")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="phase3b 正文补抓")
    ap.add_argument("--items", default=str(ITEMS_JSON))
    ap.add_argument("--max-seconds", type=float, default=None,
                    help="到点停止派发新任务，便于分段前台执行")
    ap.add_argument("--resume", action="store_true",
                    help="断点续跑（默认即开启，仅作显式声明）")
    ap.add_argument("--limit", type=int, default=None, help="仅处理前 N 条（调试）")
    ap.add_argument("--workers", type=int, default=TOTAL_MAX_WORKERS)
    ap.add_argument("--report-only", action="store_true",
                    help="不抓取，仅依据现有 bodies.jsonl 重生成报告")
    args = ap.parse_args(argv)

    items = json.loads(Path(args.items).read_text(encoding="utf-8"))
    existing = load_existing()

    if not args.report_only:
        summary = run(items, existing, args.max_seconds,
                      workers=args.workers, limit=args.limit)
        print(json.dumps(summary, ensure_ascii=False), flush=True)

    records = load_existing()
    REPORT_MD.write_text(build_report(records, items), encoding="utf-8")
    print("report ->", REPORT_MD, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
