#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v7「kernel/docs + 列式分片」回归夹具共用模块。

工程根：stockdb/；数据文件已生成，直接读，不重新导出：
  sync/mobile/kernel.json  内核（stocks/concepts/links/ths_index/shards 元数据…）
  sync/mobile/docs.json    资料正文（notes/excerpts/节选关系/excerpt_covers…）
  sync/mobile/shards/s01.json … s47.json  v3 列式分片

IDB 键契约（与 App 启动读取路径一致，见 app.js V7）：
  k7      kernel.json 内容
  d7      docs.json 内容
  shard7:<sid>  分片 payload（sid 取自分片自身的 ``shard`` 字段，如 s01）
  lru7    最近使用的 sid 数组（App 自己维护；测试注入留空数组即可）

值直接存普通 JS 对象：``loadJsonGz`` 对「非字节」原值原样返回，
测试侧无需做 gzip（真机落盘时由 App 自己压）。
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = ROOT.parent.parent / 'sync' / 'mobile'


def load_pkg():
    """返回 {'kernel': dict, 'docs': dict, 'shards': {sid: payload}}。"""
    kernel = json.loads((DATA / 'kernel.json').read_text('utf-8'))
    docs = json.loads((DATA / 'docs.json').read_text('utf-8'))
    shards = {}
    for f in sorted((DATA / 'shards').glob('s*.json')):
        obj = json.loads(f.read_text('utf-8'))
        sid = obj.get('shard') or f.stem
        shards[sid] = obj
    return {'kernel': kernel, 'docs': docs, 'shards': shards}


# 页面内注入函数：payload = load_pkg() 的返回；返回 {writes, keys}
INJECT_JS = """
async (payload) => {
  const db = await new Promise((res, rej) => {
    const r = indexedDB.open('stockdb', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('kv');
    r.onsuccess = () => res(r.result);
    r.onerror = () => rej(r.error);
  });
  const put = (k, v) => new Promise((res) => {
    const t = db.transaction('kv', 'readwrite').objectStore('kv').put(v, k);
    t.onsuccess = () => res(true);
    t.onerror = () => res(false);
  });
  let writes = 0;
  if (await put('k7', payload.kernel)) writes += 1;
  if (await put('d7', payload.docs)) writes += 1;
  for (const [sid, v] of Object.entries(payload.shards || {})) {
    if (await put('shard7:' + sid, v)) writes += 1;
  }
  await put('lru7', []);
  const keys = await new Promise((res) => {
    const q = db.transaction('kv', 'readonly').objectStore('kv').getAllKeys();
    q.onsuccess = () => res(q.result.map(String));
    q.onerror = () => res([]);
  });
  return { writes, keys };
}
"""

# 同步/离线地址（v7 包，hash b6f414ce5031 · 47 片 · notes 23 / excerpts 2785 / alerts 19）
SYNC_URL = 'https://aka.doubaocdn.com/s/qrnT9wEcpZ'
OFFLINE_URL = 'https://aka.doubaocdn.com/s/FLzLueQVHo'
DOCS_URL = 'https://aka.doubaocdn.com/s/nNLPu8ShYa'
WANT_HASH = 'b6f414ce5031'
WANT_EXCERPTS = 2785
WANT_NOTES = 23
