#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成「数据版本清单」manifest.json —— App 与每日数据之间的固定入口（v9.11 起）。

此前每天的 kernel / 离线包上传后都会得到新的随机短链，App 只能把地址写死在 app.js 里，
于是「纯数据日更」也必须改一行 JS、重打 APK、再装机。现在改为：

    https://cdn.jsdelivr.net/gh/liu06181993/stockdb-manifest@main/manifest.json   （固定不变，App 内置）

App 每次同步先取这份清单，再按清单里的 kernel_url 下载数据。数据日更只更新清单：
不重新编译 APK，只有改界面/修功能时才发新包。

用法（ROOT = stockdb，在 postcheck 48/48 通过之后执行）：
    python3 tools/publish_manifest.py --publish sync/mobile/publish_c6a4a6125845.json \
        --kernel https://aka.doubaocdn.com/s/gDUPe23cRL \
        --offline https://aka.doubaocdn.com/s/BeuNwlMUJN \
        [--docs https://aka.doubaocdn.com/s/9wfP5AInpz] \
        [--min-version-code 48] [--push]

输出：sync/mobile/manifest.json（本地留档）。--push 时用环境变量 GITHUB_TOKEN 调 GitHub REST
覆盖仓库 liu06181993/stockdb-manifest 的 manifest.json（无令牌则只写本地并提示用 GitHub MCP 推送）。

退出码：0 成功 / 3 校验失败（参数与发布记录不一致）。
"""
import argparse
import base64
import datetime as _dt
import hashlib
import json
import os
import pathlib
import sys
import urllib.request

PURGE_URL = "https://purge.jsdelivr.net/gh/%s/%s@main/%s" % ("liu06181993", "stockdb-manifest", "manifest.json")

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "sync" / "mobile"
GH_OWNER = "liu06181993"
GH_REPO = "stockdb-manifest"
GH_PATH = "manifest.json"


def die(msg):
    print("[manifest] FAIL: " + msg)
    sys.exit(3)


def build(pub_path, kernel, offline, docs, min_vc, version_name):
    p = json.loads(pathlib.Path(pub_path).read_text("utf-8"))
    for k in ("hash", "at"):
        if not p.get(k):
            die("发布记录缺少字段 " + k)
    if not kernel or "/s/" not in kernel:
        die("kernel 地址不合法")
    if offline and "/s/" not in offline:
        die("offline 地址不合法")
    counts = p.get("counts") or {}
    # v9.14：把逐文件校验值写进清单——App 下载 kernel 后先算 sha256 再解析。
    # sha256 一律按「明文 JSON 的 UTF-8 字节」算（.gz 只是同一份明文的压缩，换压缩参数也不影响）。
    kp = OUT / "kernel.json"
    if not kp.exists():
        die("缺少 sync/mobile/kernel.json，先跑导出")
    kbytes = kp.read_bytes()
    kj = json.loads(kbytes.decode("utf-8"))
    km = kj.get("meta") or {}
    if km.get("hash") != p["hash"]:
        die("kernel.json 的 meta.hash=%r 与发布记录 hash=%r 不一致" % (km.get("hash"), p["hash"]))
    m = {
        "schema": 1,
        "app": "stockdb",
        # 清单更新时间用 UTC，App 只展示不参与逻辑
        "updated_at": _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0,tzinfo=None).isoformat() + "Z",
        "data_version_at": p.get("at", ""),
        "data_date": counts.get("rec_run_date") or "",
        "hash": p["hash"],
        "kernel_url": kernel.strip(),
        "offline_url": (offline or "").strip(),
        "docs_url": (docs or p.get("docs_url") or "").strip(),
        "kernel_bytes": (OUT / "upload" / "kernel.json.gz").stat().st_size if (OUT / "upload" / "kernel.json.gz").exists() else None,
        "kernel_sha256": hashlib.sha256(kbytes).hexdigest(),
        "docs_sha256": km.get("docs_sha256") or "",
        "sha256_scope": "plain-json-utf8: kernel.json / docs.json / shards/sNN.json", 
        "offline_pack_bytes": p.get("offline_pack_bytes"),
        "counts": {
            "stocks": counts.get("stocks"),
            "concepts": counts.get("concepts"),
            "reports": counts.get("reports"),
            "reports_active": counts.get("reports_active"),
            "rec_items": counts.get("rec_items"),
        },
        "min_version_code": int(min_vc) if min_vc else 48,
        "version_name": version_name or "",
        "publish_record": pathlib.Path(pub_path).name,
        # 分片逐个 sha256（与 kernel.shards[sid].sha256 同一口径），便于发布审计
        "shard_sha256": {sid: (meta or {}).get("sha256", "") for sid, meta in (kj.get("shards") or {}).items()},
    }
    return m


def push_github(text):
    tok = (os.environ.get("GITHUB_TOKEN") or "").strip()
    if not tok:
        print("[manifest] 未配置 GITHUB_TOKEN，仅写入本地：请用 GitHub MCP create_or_update_file 覆盖 "
              f"{GH_OWNER}/{GH_REPO}/{GH_PATH}")
        return False
    api = f"https://api.github.com/repos/{GH_OWNER}/{GH_REPO}/contents/{GH_PATH}"
    sha = None
    try:
        req = urllib.request.Request(api + "?ref=main", headers={
            "Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json",
            "User-Agent": "stockdb-publish-manifest"})
        with urllib.request.urlopen(req, timeout=20) as r:
            sha = json.loads(r.read().decode("utf-8")).get("sha")
    except Exception:  # noqa: BLE001 文件不存在时没有 sha，直接新建
        sha = None
    body = {"message": "manifest: " + json.loads(text).get("hash", ""), "content": base64.b64encode(text.encode("utf-8")).decode("ascii")}
    if sha:
        body["sha"] = sha
    req = urllib.request.Request(api, data=json.dumps(body).encode("utf-8"), method="PUT", headers={
        "Authorization": "Bearer " + tok, "Accept": "application/vnd.github+json",
        "Content-Type": "application/json", "User-Agent": "stockdb-publish-manifest"})
    with urllib.request.urlopen(req, timeout=30) as r:
        print("[manifest] GitHub 已更新：", r.status)
    return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--publish", required=True, help="sync/mobile/publish_<hash>.json")
    ap.add_argument("--kernel", required=True)
    ap.add_argument("--offline", default="")
    ap.add_argument("--docs", default="")
    ap.add_argument("--min-version-code", default="48")
    ap.add_argument("--version-name", default="")
    ap.add_argument("--push", action="store_true")
    ap.add_argument("--purge", action="store_true", help="调 jsDelivr purge 接口清掉清单缓存（GitHub 更新后执行）")
    a = ap.parse_args()
    m = build(a.publish, a.kernel, a.offline, a.docs, a.min_version_code, a.version_name)
    text = json.dumps(m, ensure_ascii=False, indent=1) + "\n"
    OUT.mkdir(parents=True, exist_ok=True)
    dst = OUT / "manifest.json"
    dst.write_text(text, "utf-8")
    print("[manifest] 写入", dst, "hash", m["hash"], "kernel", m["kernel_url"][-11:])
    if a.push:
        push_github(text)
    if a.purge:
        try:
            with urllib.request.urlopen(PURGE_URL, timeout=20) as r:
                print("[manifest] jsDelivr purge:", r.status, r.read().decode("utf-8")[:120].replace("\n", " "))
        except Exception as e:  # noqa: BLE001
            print("[manifest] jsDelivr purge 失败（缓存最长 12 小时后自行失效）：", e)
    return 0


if __name__ == "__main__":
    sys.exit(main())