#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""发布链路：把「导出 → 上传 → 回填 → 校验」做成带硬门槛的一条流程。

为什么要有这道门槛（v9.6 事故）：曾经只把 kernel 传上去、docs 与 47 片没传或
URL 没回填，App 同步后 docsOk=false / 47 片全失败 / 研报全失效——半发布状态比
不发布更糟。所以本脚本把「kernel 上传前先自检 docs + 全部分片 URL 可达」写成
不可跳过的前置步骤：precheck 不过，finalize 直接 exit 3，不写 kernel、不算 hash。

用法（ROOT = stockdb）：
    # 1) 传完 docs 与 47 片后，先自检（不写任何文件）
    python3 tools/publish_package.py precheck sync/mobile/urls_<ver>.json \
        --docs https://.../docs.json.gz

    # 2) 自检通过 → 回填分片 URL + docs_url + 重算 hash + 生成离线包
    python3 tools/publish_package.py finalize sync/mobile/urls_<ver>.json \
        --docs https://.../docs.json.gz

    # 3) 传完 kernel 后，做一次「真实拉取」终检（含 reportsActive>0）
    python3 tools/publish_package.py postcheck --kernel https://.../kernel.json.gz

退出码：0 通过 / 3 校验失败（并逐条打印失败原因）。
硬门槛（任一不满足即中止）：
  - 每个 URL HTTP 200，且不是 HTML 错误页
  - gzip 能解开、JSON 能解析、分片 kind=shard / docs kind=docs
  - 远程解压后字节数 ≥ 本地同文件的 85%（挡 989 字节空壳与被截断的包）
  - 分片 id 与文件名一致、cids/counts 条数与本地一致
  - docs 的 meta.notes/reports/excerpts 与本地一致，正文长度等于 kernel.meta.docs_size
"""
import argparse
import concurrent.futures as cf
import gzip
import json
import pathlib
import sys
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "sync" / "mobile"
UP = OUT / "upload"
UA = "Mozilla/5.0 (compatible; stockdb-publish/1.0)"
MIN_RATIO = 0.85
STUB_BYTES = 2048          # 低于此字节一律视为空壳


def utf16_len(s):
    return len(s.encode("utf-16-le")) // 2


def fetch(url, timeout=60, retries=2):
    """返回 (bytes, headers)。失败抛异常。"""
    last = None
    for i in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA,
                                                      "Accept": "*/*",
                                                      "Accept-Encoding": "identity"})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                body = r.read()
                return body, dict(r.headers), r.status
        except urllib.error.HTTPError as e:
            last = "HTTP %s" % e.code
        except Exception as e:                     # noqa: BLE001
            last = "%s: %s" % (type(e).__name__, e)
        if i < retries:
            import time
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(last)


def load_urls(path):
    raw = json.loads(pathlib.Path(path).read_text("utf-8"))
    if isinstance(raw, list):
        return {x["name"]: x["url"] for x in raw}
    return dict(raw)


def check_one(name, url, local_gz, expect_kind, fails, docs_meta=None):
    """校验单个远程文件。返回 (name, ok, detail)。"""
    try:
        body, hdr, code = fetch(url)
    except Exception as e:                         # noqa: BLE001
        fails.append("%s：无法下载（%s）" % (name, e))
        return name, False, "download-fail"
    if code != 200:
        fails.append("%s：HTTP %s" % (name, code))
        return name, False, "http-%s" % code
    if body[:200].lstrip().lower().startswith(b"<!doctype") or b"<html" in body[:400].lower():
        fails.append("%s：返回 HTML 错误页（%d 字节），不是数据包" % (name, len(body)))
        return name, False, "html"
    if len(body) < STUB_BYTES:
        fails.append("%s：只有 %d 字节（< %d），疑似空壳" % (name, len(body), STUB_BYTES))
        return name, False, "stub"
    local_size = local_gz.stat().st_size if local_gz.exists() else 0
    if local_size and len(body) < local_size * MIN_RATIO:
        fails.append("%s：远程 %d 字节 < 本地 %d 字节的 %.0f%%，包不完整"
                     % (name, len(body), local_size, MIN_RATIO * 100))
        return name, False, "short"
    try:
        text = gzip.decompress(body).decode("utf-8")
    except Exception as e:                         # noqa: BLE001
        fails.append("%s：gzip/UTF-8 解码失败（%s），%d 字节" % (name, type(e).__name__, len(body)))
        return name, False, "gzip"
    try:
        obj = json.loads(text)
    except Exception as e:                         # noqa: BLE001
        fails.append("%s：JSON 解析失败（%s），解压后 %d 字符" % (name, e, len(text)))
        return name, False, "json"

    if expect_kind == "shard":
        sid = name.split(".")[0]
        if obj.get("kind") != "shard":
            fails.append("%s：kind=%r，应为 shard" % (name, obj.get("kind")))
            return name, False, "kind"
        if obj.get("shard") != sid:
            fails.append("%s：包内 shard=%r 与文件名 %r 不一致" % (name, obj.get("shard"), sid))
            return name, False, "shard-id"
        loc = None
        lf = OUT / "shards" / ("%s.json" % sid)
        if lf.exists():
            try:
                loc = json.loads(lf.read_text("utf-8"))
            except Exception:                      # noqa: BLE001
                loc = None
        if loc:
            for k in ("cids", "names", "counts"):
                a, b = len(loc.get(k) or []), len(obj.get(k) or [])
                if a != b:
                    fails.append("%s：%s 条数 %d ≠ 本地 %d" % (name, k, b, a))
                    return name, False, "len-%s" % k
            if not obj.get("texts") and loc.get("texts"):
                fails.append("%s：texts 为空，本地有 %d 条内容" % (name, len(loc["texts"])))
                return name, False, "texts"
        return name, True, "%d 概念 / %d 字节" % (len(obj.get("cids") or []), len(body))

    if expect_kind == "docs":
        if obj.get("kind") != "docs":
            fails.append("%s：kind=%r，应为 docs" % (name, obj.get("kind")))
            return name, False, "kind"
        m = obj.get("meta") or {}
        for k in ("notes", "reports", "excerpts"):
            if docs_meta and k in docs_meta and m.get(k) != docs_meta[k]:
                fails.append("%s：docs.meta.%s=%r ≠ 本地 %r（docs 与库不同版本）"
                             % (name, k, m.get(k), docs_meta[k]))
                return name, False, "meta-%s" % k
        want = docs_meta.get("docs_size") if docs_meta else None
        got = utf16_len(text)
        if want and got != want:
            fails.append("%s：正文 %d 字符（UTF-16）≠ kernel 声明的 %d，App 会判「资料正文包不完整」"
                         % (name, got, want))
            return name, False, "size"
        return name, True, "%d 篇研报 / %d 字符 / %d 字节" % (
            len(obj.get("reports") or []), got, len(body))

    return name, True, "%d 字节" % len(body)


def cmd_precheck(args):
    urls = load_urls(args.urls)
    kernel = json.loads((OUT / "kernel.json").read_text("utf-8"))
    counts = kernel["meta"]["counts"]
    docs_meta = dict(kernel["meta"].get("counts") or {})
    docs_meta["docs_size"] = kernel["meta"].get("docs_size")

    shard_names = sorted(urls.keys())
    need = [("s%02d.json" % i) for i in range(1, 48)]
    missing = [n for n in need if n not in urls]
    extra = [n for n in shard_names if n not in need]
    fails = []
    if missing:
        fails.append("缺少分片 URL：%s" % "、".join(missing))
    if extra:
        fails.append("多余的分片项（不是 s01–s47）：%s" % "、".join(extra))
    if not args.docs:
        fails.append("未提供 --docs（kernel.meta.docs_url 为空时 App 不下载正文包，研报页全空）")

    rows = []
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(check_one, n, urls[n], UP / "shards" / n, "shard", fails)
                for n in need if n in urls]
        if args.docs:
            futs.append(ex.submit(check_one, "docs.json.gz", args.docs,
                                  UP / "docs.json.gz", "docs", fails,
                                  docs_meta if args.docs else None))
        for f in cf.as_completed(futs):
            rows.append(f.result())

    ok_n = sum(1 for _, ok, _ in rows if ok)
    print("precheck：%d/%d 通过（分片 %d + docs %d）"
          % (ok_n, len(rows), sum(1 for r in rows if r[0] != "docs.json.gz"), 1))
    if fails:
        print("\n未通过 %d 项：" % len(fails))
        for x in fails:
            print("  - " + x)
        print("\n已中止：docs 或分片不完整，不写 kernel、不重算 hash、不得上传 kernel。")
        return 3
    print("  全部分片与 docs 均可 200 拉取、可解压、可解析、条数与本地一致。")
    return 0


def cmd_finalize(args):
    """硬门槛 → 回填 URL、写 docs_url、重算 hash → 生成离线包。"""
    rc = cmd_precheck(args)
    if rc != 0:
        return rc

    sys.path.insert(0, str(ROOT / "tools"))
    import export_mobile as em                     # noqa: E402
    import inject_shards as inj                    # noqa: E402

    # inject_shards.main 读 sys.argv
    old = sys.argv
    try:
        sys.argv = [str(ROOT / "tools" / "inject_shards.py"), str(args.urls), args.docs]
        rc2 = inj.main()
    finally:
        sys.argv = old
    if rc2 != 0:
        print("已中止：inject_shards 返回 %s（有分片没回填）" % rc2)
        return 3

    kernel = json.loads((OUT / "kernel.json").read_text("utf-8"))
    c = kernel["meta"]["counts"]
    if not kernel["meta"].get("docs_url"):
        print("已中止：kernel.meta.docs_url 仍为空")
        return 3
    if c.get("shards_ready") != 47 or c.get("shards_missing"):
        print("已中止：shards_ready=%s shards_missing=%s" % (c.get("shards_ready"),
                                                             c.get("shards_missing")))
        return 3

    import subprocess
    p = subprocess.run([sys.executable, str(ROOT / "tools" / "export_offline_pack.py")],
                       capture_output=True, text=True, timeout=1800)
    print("离线包：" + (p.stdout.strip().splitlines()[-1] if p.stdout.strip() else "?"))
    if p.returncode != 0:
        print(p.stderr[-1500:])
        print("已中止：离线包生成失败")
        return 3

    pack = OUT / "offline" / "full.ndjson.gz"
    rec = {
        "at": __import__("datetime").datetime.now().isoformat(timespec="seconds"),
        "hash": kernel["meta"]["hash"],
        "docs_url": kernel["meta"]["docs_url"],
        "shards": 47,
        "counts": {k: c.get(k) for k in ("stocks", "concepts", "reports", "reports_active",
                                          "links", "shards", "rec_items", "rec_run_date")},
        "offline_pack_bytes": pack.stat().st_size if pack.exists() else None,
        "urls_file": str(pathlib.Path(args.urls).resolve()),
    }
    (OUT / ("publish_%s.json" % kernel["meta"]["hash"])).write_text(
        json.dumps(rec, ensure_ascii=False, indent=1), "utf-8")
    print("\n已回填：hash=%s docs_url=%s 分片 47/47" % (kernel["meta"]["hash"],
                                                     kernel["meta"]["docs_url"]))
    print("下一步：上传 upload/kernel.json.gz 后用 postcheck 做真实拉取终检。")
    return 0


def cmd_postcheck(args):
    fails = []
    local_k = json.loads((OUT / "kernel.json").read_text("utf-8"))
    try:
        body, hdr, code = fetch(args.kernel)
    except Exception as e:                         # noqa: BLE001
        print("kernel 无法下载：%s" % e)
        return 3
    if code != 200:
        print("kernel HTTP %s" % code)
        return 3
    raw = gzip.decompress(body).decode("utf-8") if body[:2] == b"\x1f\x8b" else body.decode("utf-8")
    k = json.loads(raw)
    m = k.get("meta") or {}
    c = m.get("counts") or {}
    print("kernel：%d 字节，hash=%s，docs_url=%s" % (len(body), m.get("hash"), m.get("docs_url")))
    if m.get("hash") != local_k["meta"]["hash"]:
        fails.append("线上 kernel hash %r ≠ 本地 %r（上传的不是同一份）"
                     % (m.get("hash"), local_k["meta"]["hash"]))
    if not m.get("docs_url"):
        fails.append("kernel.meta.docs_url 为空 → App 拿不到研报/资料正文（本轮事故的直接原因）")
    if (c.get("shards_ready") or 0) != 47 or c.get("shards_missing"):
        fails.append("shards_ready=%s shards_missing=%s，分片 URL 未回填齐"
                     % (c.get("shards_ready"), c.get("shards_missing")))
    if c.get("reports_active", 0) < args.min_reports:
        fails.append("reports_active=%s < %d（研报在库数不合理）"
                     % (c.get("reports_active"), args.min_reports))

    docs_meta = dict(c)
    docs_meta["docs_size"] = m.get("docs_size")
    urls = {sid: meta.get("url") or "" for sid, meta in (k.get("shards") or {}).items()}
    if len(urls) != 47:
        fails.append("kernel 里分片数 %d ≠ 47" % len(urls))
    rows = []
    with cf.ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(check_one, "%s.json" % sid, u, UP / "shards" / ("%s.json" % sid),
                          "shard", fails) for sid, u in sorted(urls.items()) if u]
        if m.get("docs_url"):
            futs.append(ex.submit(check_one, "docs.json.gz", m["docs_url"],
                                  UP / "docs.json.gz", "docs", fails, docs_meta))
        for f in cf.as_completed(futs):
            rows.append(f.result())
    ok_n = sum(1 for _, ok, _ in rows if ok)
    print("线上文件：%d/%d 通过" % (ok_n, len(rows)))

    if fails:
        print("\n终检未通过 %d 项：" % len(fails))
        for x in fails:
            print("  - " + x)
        print("\n不得写进 App 的 DEFAULT_SYNC。")
        return 3
    print("\n终检通过：docs 可解析、47 片全 200 且与本地一致、reports_active=%s" %
          c.get("reports_active"))
    print("可以把 kernel 地址写进 DEFAULT_SYNC：%s" % args.kernel)
    return 0


def main():
    ap = argparse.ArgumentParser(description="发布链路（带硬门槛）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("precheck")
    a.add_argument("urls")
    a.add_argument("--docs", default="")
    a.set_defaults(fn=cmd_precheck)

    b = sub.add_parser("finalize")
    b.add_argument("urls")
    b.add_argument("--docs", required=True)
    b.set_defaults(fn=cmd_finalize)

    c = sub.add_parser("postcheck")
    c.add_argument("--kernel", required=True)
    c.add_argument("--min-reports", type=int, default=1)
    c.set_defaults(fn=cmd_postcheck)

    args = ap.parse_args()
    return args.fn(args)


if __name__ == "__main__":
    raise SystemExit(main())
