#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把分片上传后的 URL 写回 kernel 包，并重算覆盖全部产出的 hash。

用法：
  python3 tools/inject_shards.py urls.json
  urls.json: {"s01.json": "https://...", ...} 或 [{"name": "s01.json", "url": "..."}, ...]

v7 改动：hash 不再只看 kernel 本体，而是对 kernel(去掉 hash 字段) + docs + 47 个分片
内容一起算，所以「只改分片不改 kernel」hash 也会变，设备侧同 hash 跳过才安全。
"""
import json
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import export_mobile as em  # noqa: E402


def main():
    if len(sys.argv) < 2:
        print("用法：python3 tools/inject_shards.py urls.json [docs_url]")
        return 1
    raw = json.loads(pathlib.Path(sys.argv[1]).read_text("utf-8"))
    mapping = {x["name"]: x["url"] for x in raw} if isinstance(raw, list) else raw

    kernel = json.loads((em.OUT / "kernel.json").read_text("utf-8"))
    docs = json.loads((em.OUT / "docs.json").read_text("utf-8"))
    shards = kernel.get("shards") or {}
    hit = 0
    for sid, meta in shards.items():
        url = mapping.get(f"{sid}.json") or mapping.get(sid)
        if url:
            meta["url"] = url
            hit += 1
    docs_url = sys.argv[2].strip() if len(sys.argv) > 2 else ""
    if docs_url:
        kernel["meta"]["docs_url"] = docs_url
    missing = [sid for sid, m in shards.items() if not m.get("url")]
    kernel["meta"]["counts"]["shards_ready"] = hit
    kernel["meta"]["counts"]["shards_missing"] = len(missing)

    payloads = {sid: json.loads((em.SHARDS / f"{sid}.json").read_text("utf-8"))
                for sid in shards}
    h = em.write_packages(kernel, docs, payloads)
    print("分片 %d，回填 %d，缺 %d，kernel %.2f MB（gz %.2f MB），hash %s"
          % (len(shards), hit, len(missing),
             (em.OUT / "kernel.json").stat().st_size / 1e6,
             (em.OUT / "upload" / "kernel.json.gz").stat().st_size / 1e6, h))
    if missing:
        print("缺 URL 的分片：", ", ".join(missing[:10]), "…" if len(missing) > 10 else "")
    return 0 if not missing else 2


if __name__ == "__main__":
    raise SystemExit(main())
