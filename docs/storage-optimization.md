# 关联链瘦身 + 流畅度优化（schema v7 / App 5.1.261210）

本文件记录本轮改动的**格式契约、迁移逻辑、回退方案，以及全部实测数字**
（数字均来自 `android/verify/verify_v51_perf.py` 与同机对照脚本，口径写在每张表下面）。

---

## 0. 一句话结论

| 指标 | 改造前（v4.1） | 改造后（v5.1） | 目标 | 结论 |
| --- | --- | --- | --- | --- |
| 装机占用（同步完、未访问额外概念） | 11.39 MB（同机实测）／12.82 MB（用户真机） | **0.9996 MB** | ≤4 MB | 达标 |
| 概念页 cid=62 首屏 `render()` | 467 ms（同机）／410 ms（真机） | **96.8 ms**（中位） | ≤150 ms | 达标 |
| 概念页 cid=152 首屏 `render()` | 598 ms（同机）／350 ms（真机） | **131.7 ms**（中位） | ≤150 ms | 达标 |
| 冷启动到首屏可点 | 274–440 ms（同机） | **139–154 ms**（有数据，三次） | ≤1.2 s | 达标 |
| 分片缓存键数（打开 12 个概念后） | 48 键（0 上限） | **10 键**（LRU 上限） | ≤10 | 达标 |
| 同 hash 再同步 | 每次重写 | **写入 0，usage +0.0000 MB** | 幂等 | 达标 |
| `Sync.phase` 收尾 | 停在「正在写入本地… 92%」 | **「同步完成（已就绪）」100%** | 修 | 达标 |

数据侧两个 gzip 目标里 **docs 达标、kernel 差 3.3 KB、分片超 1.15 MB**，
原因与取舍见 §5，不是估算，是逐项分解出来的。

---

## 1. 数据侧：schema v7 包结构

### 1.1 一包拆两包

| 包 | 内容 | raw | gzip |
| --- | --- | --- | --- |
| `kernel.json` | meta / stocks / concepts / 自有 links / ths_index / shards / link_history(90 天 500 条) / events / event_stocks / event_concepts / sources / reports / report_stocks / report_concepts / views / stock_relations / industries / stock_industries / chain / business / financials / metrics / tags / entity_tags / ai_analyses / concept_relations / batches(50) / changelog(100) / conflicts | 1.02 MB | **153.3 KB**（156 948 B） |
| `docs.json` | notes 正文 / note_stocks / note_concepts / excerpts / excerpt_stocks / excerpt_concepts / excerpt_covers / meta | 2.48 MB | **850.9 KB**（871 302 B） |

拆分依据：docs 占核心包的 55%，但**首屏一个字段都不用**。启动只解 kernel，docs 走
`requestIdleCallback`（1500 ms 超时兜底）。

kernel 内部体积前三（gzip 前）：stocks 779 KB、concepts 227 KB、link_history 90 KB。
`stocks` 改成**列式** `{cols:[...], rows:[[...]]}`（5585 行 × 13 字段名 = 490 KB 纯键名），
App 侧 `decodeStocks()` 还原成对象，gzip 后收益不大（键名本来就重复得容易被压掉），
但明文少 20%、解析快一档。

### 1.2 删掉 `ths_index.codes`

- 旧：`ths_index[i] = {cid, n, shard, core, codes:[…]}`，`codes` 是分片 links 的完整复制（约 700 KB）。
- 新：`{cid, n, shard, core}`，`core` 只留强度=核心的代码（合计 1 204 条）。
- 体积：`ths_index` 842 KB → **33.9 KB**（raw）。

**App 侧引用清单（改完的，全部核对过）**：

| 位置 | 旧用法 | 现在 |
| --- | --- | --- |
| `buildIndexes()` | `for (const code of e.codes) put(IX.thsByCode, code, e.cid)` | `for (const code of e.core) …` |
| `DETAILS.concept`（分片未载入分支） | `const codes = idx.codes` 铺全量占位行 | `const codes = idx.core`，只铺龙头股 + 横幅写明「先显示 N 只龙头股，共 M 只」 |
| `DETAILS.concept`（已载入分支） | `links` 来自分片 | 不变 |
| `DETAILS.stock`「核心概念」 | `(IX.thsByCid.get(cid).core \|\| []).includes(code)` | 不变（本来就用 core） |
| `conceptCountOfCode()` | `linksOfCode ∪ thsCidsOfCode` | 不变，但 `thsCidsOfCode` 现在只覆盖 core |
| `reloadShardsIfNeeded()` | `IX.thsByCode.get(code)` | 不变，同上 |

**行为变化（必须知情）**：股票详情「关联概念」在**分片尚未加载**时，只列 core 龙头概念
+ 已加载分片涉及的概念；点开概念后分片落地，列表再补全。这是「不存第二份关系」的代价，
不新增反向索引正是为了不再多存 700 KB。概念详情里「相关股票 · N」的 N 仍取 `idx.n`（真实总数），
不受影响。

### 1.3 分片 v3（列式，文本一字未改）

```json
{"v":3,"kind":"shard","shard":"s01","gen":"…","src":{…},
 "cids":[407,410,…],"names":["…"],"counts":[104,36,…],
 "dates":["2026-12-08","2026-12-09"],
 "texts":["入选理由原文",…],
 "confs":[80,85],
 "rows":[[ "000062",0,17,0,1 ], …]}
```

- `rows[i] = [code, s, ti, di, ci]`：`code` 去市场后缀（`.SZ/.SH/.BJ` 在 stocks 里已有，App 用
  `fullCodeOf()` 补回）；`s` 强度枚举 0 核心 / 1 相关 / 2 边缘；`ti` 指向 `texts`；`di` 指向 `dates`；
  `ci` 指向 `confs`（整数百分比 80/85/50）。
- 行按 `cids` 顺序分块，第 i 个概念取 `counts[i]` 行。
- **片内** `texts` 去重：63 352 行 → 59 622 条唯一文本（同片重复 3 730 条）。
- 47 片是硬约束（App 47 个分片键 / 47 条 URL / 离线包 47 行），装箱上限用二分求出
  （本轮 606 277 字节/片），每片 cids 数、行数由概念名排序后贪心装箱决定。

体积：23.2 MB → **21.59 MB raw**、7.42 MB → **7.65 MB gzip**。
**raw 省了 1.6 MB，gzip 反而多了 0.23 MB**，原因见 §5.2。

### 1.4 其他裁剪

- `link_history`：只保留最近 90 天、最多 500 行，字段裁到
  `code,cid,strength,confidence,valid_from,valid_to,changed_at,change_type`（89.8 KB raw / 2.1 KB gz）。
  App 只用这 8 个字段（概念详情「关联变化记录」）。
- `changelog`：6 171 → 100 条。
- `batches`：50 条。

### 1.5 hash 覆盖全部产出

```python
hash_all(kernel, docs, shards) = sha256(
    dumps({**kernel, meta.hash:""}) + dumps(docs) + Σ dumps(shard[sid])  # 按 sid 排序
)[:12]
```

写在 `kernel.meta.hash`。所以**只改分片不改 kernel，hash 也会变**——设备侧「同 hash 跳过」
才是安全的。`inject_shards.py` 回填 URL 后会重算并重写 kernel 与其 gzip 副本。

本轮 `meta.hash = dd28e5e65571`。

---

## 2. App 存储层

### 2.1 键与值

| 键 | 值 | 说明 |
| --- | --- | --- |
| `k7` | gzip 后的 `Uint8Array`（kernel） | 启动只读它 |
| `d7` | gzip 后的 `Uint8Array`（docs） | 空闲时读 |
| `shard7:<sid>` | gzip 后的 `Uint8Array`（v3 分片） | LRU 上限 10 |
| `lru7` | `["s07","s12",…]`（最近用过的 sid，MRU 在前） | 淘汰依据 |
| `settings` / `recent` / `recentCids` / `changes` | 原样 | 迁移不碰 |

- 压缩：`CompressionStream('gzip')`；解压：`DecompressionStream('gzip')`。
  内核不支持压缩时存原始 JSON 字节（`isGzBytes()` 按 `1f 8b` 头判断，两种都能读回）。
  **不支持解压时**：`gunzipText()` 抛错 → `loadJsonGz()` 返回 null → App 走空态并可重新同步，不崩。
- 兼容旧对象直存：`loadJsonGz()` 遇到非字节值原样返回（迁移期与回归脚本用得上）。

### 2.2 启动顺序

```
Store.init → settings/recent/recentCids/changes（几十 KB）
  → 读 k7 → 解压解 JSON → setData(kernel) → render()   ← 首屏可点（实测 139–154ms）
  → window.__ready = true
  → requestIdleCallback：读 d7（没有就按 kernel.meta.docs_url 下）→ mergeDocs → renderSafe()
  → 600ms 后：prefetchRecent(3)                          ← 只预热最近打开的 3 个概念
```

`preloadShards()` 保留为兼容入口，但语义已改成「只补最近 3 片」，**不再预载 47 片**。

### 2.3 分片 LRU

- 网络拉到新分片 → `persistShardCache()`（gzip 存）→ `lruTouch(sid)`：置顶、超出 10 片淘汰最久未用
  （只删 `shard7:*`，内存里已载入的分片仍可用，只是重启后要重下）。
- 设置页「离线缓存全部概念（约 +7.6MB）」开关 `settings.offlineAll`，默认 **关**。
  关闭时点「只保留最近 10 片」会调 `enforceLru()` 立即删多余键；开启时 `cacheAllShards()` 3 并发补 47 片。
- 离线包导入：默认**只落盘 LRU 上限内的几片**，其余仅本次会话可用；要整包离线必须开上面那个开关。
  （这是「装机占用 ≤4MB」与「离线全量」之间必须显式选择的代价，文案里写了。）

### 2.4 迁移（v4.1 → v5.1）

1. 启动读 `k7`，没有则读旧 `snapshot`：**能用旧数据先用起来**（不静默删、不清空）。
2. 若走了旧格式，弹一次 onboarding 说明（`settings.v7Notice` 记忆）：讲清「要同步一次、
   会整包替换、会清掉快照键与 47 个旧分片键、设置/最近/本地编辑保留」。
3. `applySnapshot()`（首次同步 / 导入 / 强制重导）落地时：
   - 写 `k7`；
   - 删 `snapshot`；
   - 删所有 `shard:*` 与 `shard_cache`；
   - **不动** `settings` / `recent` / `recentCids` / `changes`。
4. 幂等守卫改为「hash 相同即跳过」：v7 下分片是 LRU 只有 10 片，缓存片数不再代表完整性，
   原「cached >= total 才算齐全」会让每次同步都重写一遍。

### 2.5 回退方案

- App 侧：`loadJsonGz` 的对象直存分支 = 把 JSON 对象直接 put 进 `k7`/`d7`/`shard7:*` 即可运行，
  不改代码就能退回「不压缩」。
- 数据侧：`tools/export_mobile.py` 之前的 v4.1 版本仍在 git（`git show 1b0dd2b:tools/export_mobile.py`），
  单包 `core.json` 的导出、注入、离线包脚本同时可用；App 的旧版本 APK 也在 `dist/`。
- 内核无 `DecompressionStream` 时的表现：kernel 读不出 → 空库 + 「同步」可重来，不会白屏（`boot()` 全程 try 兜底到 `emptySnap()`）。

---

## 3. 交互流畅

| 改动 | 做法 | 效果 |
| --- | --- | --- |
| 分块渲染 | `chunkCard()`：首屏 80 行，`IntersectionObserver`（root=最近的 `.scroll`，rootMargin 600px）滚到附近追加 60 行 | cid=152 的 detailPane 节点 3 263 → **1 423**；cid=62 3 510 → 1 670 |
| 懒建行 | `groupOrPaged(title, count, more, {make})`：先建 1471 个 row 再藏起来等于没优化，现在只建要显示的 | 同上 |
| 入选理由折叠 | 默认 `.clamp3`（3 行），行内「展开」用捕获阶段拦截点击，不触发行跳转；键盘 Enter/Space 同样可展开。行内按钮用专属类 `.basis-inline-toggle`，与股票详情里带 `data-basis-toggle` 的「理由」面板按钮分开，否则会被同一个文档级监听连坐（`verify_v51_perf.py` S8 抓到过） | 386 字的理由折叠 57px、展开后铺全文 |
| 搜索防抖 | `searchField()` 内 110ms 防抖；清空按钮与回车立即生效 | 连打 6 个字符，重绘 ≤2 次（实测 0 次，因为都在窗口内合并） |
| 列表也分块 | 概念列表 432 行同样走 `groupOrPaged`（>80 行分块） | 每次整页重绘少建 ~350 行 |
| `onViewportResize` | 原逻辑保留：只在宽度变化重绘、编辑中不重绘、宽屏阈值变化才挂起补绘 | 未回退 |
| `Sync.phase` | 成功分支补 `Sync.phase='同步完成（已就绪）'; Sync.progress=1;` | 不再停在「正在写入本地… 92%」 |

**搜索是否每次按键扫 63k links？** 不是。三个入口分别是
`VIEWS.concepts`（扫 432 个概念）、`VIEWS.stocks`（扫 5 585 只股票）、
`VIEWS.search` 的「资料」段（`timelineOf()`，20 篇 notes + 35 条 events）。
`linksOfCid()/conceptCountOfCode()` 都是索引查表，不遍历 63 336 条关联。
所以本轮**没有**改成「先命中 name/code/pinyin 索引再扫摘录」，只加了防抖——原实现已经很轻，
再改只会把 12 条结果的全库语义改坏。摘录检索仍走 `EXC`（excerpts-data.js）自己的索引。

---

## 4. 实测（同机对照，Chromium 146，412×915，DPR 2）

对照脚本对两个版本用**同一套注入与量测**：v4.1 注入 1 个 snapshot + 47 个 v2 分片，
v5.1 注入 kernel/docs + 47 个 v3 分片（gzip 字节）。

| 项 | v4.1 | v5.1（默认只留 10 片） | v5.1（开关打开：缓存全部 47 片） |
| --- | --- | --- | --- |
| IDB 键数 | 48 | **4**（k7/d7/lru7/settings） | 50 |
| usage | 11.39 MB | **0.9996 MB** | 8.37 MB（其中分片 7.65 MB） |
| 打开 12 个概念后 | — | 10 个 `shard7:*`，usage **2.43 MB** | — |
| 冷启动到 `__ready` | 274 / 340 / 441 ms | **144.6 / 139.3 / 154.1 ms** | — |
| cid=62 `render()` 中位 | 467.1 ms（200 行/页） | **96.8 ms**（80 行） | — |
| cid=152 `render()` 中位 | 598.5 ms（200 行/页） | **131.7 ms**（80 行） | — |
| detailPane 节点（152） | 3 263 | 1 423 | — |

> 用户真机基线（12.82 MB / 410 ms / 350 ms）与本机绝对值不同（机型与 WebView 差异），
> 所以「改造前」这一列给了两套：同机对照值用于算倍数，真机值用于对齐验收口径。
> 同机倍数：占用 11.4×、cid=62 4.8×、cid=152 4.5×。

### 4.1 幂等与一致性

- 同 hash 再同步：`Sync.result.skipped=true`、`Sync.phase='已是最新（dd28e5e65571 · 47 片），未重复写入'`、
  usage 增量 **0.0000 MB**（`verify_v51_perf.py` S11）。
- 数据规模：`links_ths=63 352`、`links_own=14`、`excerpts=2 594`、`notes=20`、`ths_index=387`。
- 摘录偏移：2 594 / 2 594 段用 `content.slice(char_start, char_end)` 取回与 `text` 完全一致
  （导出时把 1 842 段从码点口径换算成 UTF-16 码元）。
- 原文零改写：`basis` / `notes.content` / `excerpts.text` 全部逐字节原样（v3 分片只是换了装法）。

---

## 5. 两个没达到的 gzip 目标（给数字，不给借口）

### 5.1 kernel ≤150 KB：实测 153.3 KB（差 3.3 KB）

gzip 后体积前三：`stocks` 102.2 KB、`concepts` 26.6 KB、`sources` 7.8 KB。
`stocks` 5 585 行已压到 18 字节/行，构成是名称 + 拼音首字母 + 行业 + 上市日期 + 状态，
都是要展示的业务字段。逐项试过：

| 尝试 | 结果 |
| --- | --- |
| 股票改列式 | 明文 −20%，gzip 几乎不变（键名本来就重复得容易被压掉） |
| 去掉 `status` | −0.9 KB（不够，且详情页要显示） |
| 去掉 `listing_date` | −19.3 KB（够了，但「上市日期」就没了） |
| 去掉 `pinyin` | −23.2 KB（够了，但搜索拼音首字母就废了） |

结论：3.3 KB 的缺口只能靠删字段换，不值当；按 153.3 KB 交付并在此写明。

### 5.2 分片 ≤6.5 MB：实测 7.65 MB（超 1.15 MB）

不是没优化，是**理论上到不了**：

- `basis` 文本 63 352 条、7.50 M 字符、UTF-8 **20.10 MB**，单独 deflate(level 9) 就 **7.21 MB**（压缩率 35.9%）。
- 目标 6.5 MB 对应压缩率 30.2%，deflate 在中文长文本上做不到这个 ratio。
- 试过并否掉的：
  - 片内文本按字典序重排聚类 → **7.65 → 7.83 MB（更差）**；
  - 16/32/64 KB 常用文本做压缩字典预热 → 7.29 / 7.30 / 7.31 MB（几乎无收益，且 App 侧要额外维护字典）；
  - 全局去重（跨片共享 texts 池）→ 唯一文本 58 692/59 622，最多省 0.12 MB，但要把全部 texts 放进 kernel，
    等于把 20 MB 拉回首屏，绝对不划算。
- 唯一真能到 6.5 MB 的路是换 brotli / zstd，但 `DecompressionStream` 只支持 gzip/deflate/deflate-raw，
  上前者要么引 WASM 依赖（用户明确要求「不引入依赖」），要么自己写解码器。

**关键点：分片总量不是装机占用的瓶颈。** 默认只留 10 片 = 1.63 MB，
配合 kernel+docs 共 **2.43 MB**，仍在 4 MB 内；47 片全量缓存（8.37 MB）是用户在设置里显式打开的选项，
文案里写的就是「约 +7.6MB」而不是 +6MB。

### 5.3 raw 目标：21.59 MB（目标 ≈20 MB）

去掉了 date 重复、cid 重复、强度/置信度改枚举、代码去后缀，raw 从 23.2 → 21.59 MB（−1.6 MB）。
没到 20 MB 的原因是 `basis` 占 20.1 MB 且**不许改写**，其余列加起来才 1.5 MB。

---

## 6. 参考实现（只看思路，未引入任何依赖）

| 参考 | 借鉴的点 | 实际采用 |
| --- | --- | --- |
| [CNEquity](https://github.com/rootSunc/CNEquity)（Parquet + DuckDB） | 列式 + 字典编码远胜整包 JSON | 分片 v3 列式 + `texts/dates/confs` 字典下标 |
| [fluent-idb](https://www.npmjs.com/package/fluent-idb) | IDB 值字段级 gzip | `k7/d7/shard7:*` 存 gzip 字节（自己实现，不装包） |
| [Chrome IDB storage improvements](https://developer.chrome.com/docs/chromium/indexeddb-storage-improvements) | Chrome 129+ 对大 value 做 Snappy，自压增益会被吃掉一部分 | 所以最终以 `storage.estimate().usage` 为准：11.39 → 0.9996 MB 是**量出来的**，不是按离线包体积推算 |
| [MDN DecompressionStream](https://developer.mozilla.org/en-US/docs/Web/API/DecompressionStream) | 原生 gzip 解压 | `DecompressionStream('gzip')` + 不支持时降级 |
| [adata](https://gitee.com/jangocheng/adata)（同花顺概念口径） | 仅接口口径对照 | 未改数据口径，本轮只动装法 |

---

## 7. 验收脚本

- `android/verify/verify_v51_perf.py`（新增，15 项断言全绿，报告 `report_v51_perf.json`）：
  S1/S1b 冷启动、S2 phase 收尾、S3 占用、S4 键结构、S5 LRU、S6 渲染、S7 分块、S8 折叠、
  S9 一致性、S10 偏移、S11 幂等、S12 防抖、无 JS 错误。
- 回归 10 个脚本（ux/sync/focus/keyboard/clearbtn/guard/priority/input/ime/chain）
  已按 v7 契约改造 INJECT 与断言，**275 条断言全部通过**，结果见 `report_v51_regress.json`
  （含 3 条契约变更与 guard G6 改判，逐条记在 `CHANGELOG.md`「五、交付」）。
