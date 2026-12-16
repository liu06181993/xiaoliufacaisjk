#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""导出离线全量包（v7）：kernel + docs + 47 个分片，合成一个 NDJSON。

用途：手机网络访问不到同步域名时，把这个文件传到手机，用
「设置 → 导入数据文件」导入，概念入选理由与资料正文全部离线可用。

格式（gzip 压缩，按行分派，不看行号）：
  第 1 行：kernel.json（kind=kernel：股票 / 概念 / 索引 / 分片清单）
  第 2 行：docs.json（kind=docs：资料正文、摘录、四张关联表）
  其后 47 行：各分片 payload（v3 列式）

App 侧按行流式解析，内存峰值只有一个分片大小。
输出：sync/mobile/offline/full.ndjson.gz
"""
import gzip
import json
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
MOBILE = ROOT / "sync" / "mobile"
OUT_DIR = MOBILE / "offline"


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    kernel = json.loads((MOBILE / "kernel.json").read_text("utf-8"))
    docs = json.loads((MOBILE / "docs.json").read_text("utf-8"))
    shards = kernel.get("shards") or {}
    out = OUT_DIR / "full.ndjson.gz"
    n_shard = 0
    total = 0
    with gzip.open(out, "wt", encoding="utf-8", compresslevel=9) as f:
        for obj in (kernel, docs):
            line = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
            f.write(line + "\n")
            total += len(line)
        for sid in sorted(shards):
            p = MOBILE / "shards" / f"{sid}.json"
            if not p.exists():
                print("缺分片文件：", sid)
                continue
            line = p.read_text("utf-8")
            f.write(line + "\n")
            total += len(line)
            n_shard += 1
    print("离线包：%s" % out)
    print("分片 %d 个，明文 %.2f MB，压缩后 %.2f MB"
          % (n_shard, total / 1e6, out.stat().st_size / 1e6))
    return 0 if n_shard == len(shards) else 2


if __name__ == "__main__":
    raise SystemExit(main())
