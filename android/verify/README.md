# 「资料原文摘录」端到端验证（android/verify/）

本目录是契约 `excerpts_contract.md` 第 5 节的验证工作包：合成夹具 + Playwright 端到端断言 + 报告截图。
**只在本目录写文件**；不修改 `app.js` / `app.css` / `index.html` / `build.gradle`，也不写回 `sync/`。

## 文件清单

| 文件 | 作用 |
| --- | --- |
| `make_fixture.py` | 读 `sync/mobile/core.json`（只读），在内存注入 `excerpts` / `excerpt_stocks` / `excerpt_concepts` 三个边界覆盖数组，产出下面两个文件 |
| `fixture.json` | 合成快照，可直接写入页面 IndexedDB（库名 `stockdb`，objectStore `kv`，key `snapshot`） |
| `expected.json` | 期望值清单：每篇资料应有几条摘录、每只股票/概念被几条摘录提及、丢弃脏记录数、限量口径 |
| `verify_excerpts.py` | Playwright 验证脚本（合成模式 / `--real` 真实数据模式） |
| `report_synthetic.json` | 合成模式最近一次报告 |
| `report_real.json` | 真实数据模式最近一次报告 |
| `report.json` | 最近一次运行的报告副本（与上面二者之一相同） |
| `real_core.json` | `--real` 模式下载解压后的真实核心包缓存（4.38MB） |
| `shots/` | 运行截图 |

## 依赖

- Python 3.12；`playwright 1.64.1`（已装）。
- 浏览器：脚本自动探测 `PW_EXECUTABLE` 环境变量 → `/usr/local/bin/chromium` → `/usr/bin/chromium*` → `chrome channel`。
  本机探测结果：`/usr/local/bin/chromium`（Chromium 146.0.7680.31）可直接启动，无需额外下载。
- 无需 gradle 构建；本地起 `http.server` 静态托管 `android/app/src/main/assets/www`。

## 跑法

```bash
cd android/verify

# 1.（可选）重新生成合成夹具；fixture.json / expected.json 已随包提供，改 core.json 后重跑
python3 make_fixture.py

# 2. 合成夹具断言
python3 verify_excerpts.py

# 3. 真实核心包断言（首次下载 gzip 并按文件头 1f 8b 解压，之后读 real_core.json 缓存）
python3 verify_excerpts.py --real
```

退出码：harness 正常返回 0；harness 故障（页面起不来、IDB 不可写、快照未载入）返回 2。
功能断言失败**不**阻断退出，报告里按 `category` 区分 `harness` 与 `feature`。

## 断言口径

定位只依赖契约 §4.1 的 data 属性与可见文案，不依赖 class 名：

- `[data-exc="note-section"][data-nid="..."]`：资料详情摘录区块
- `[data-exc="entity-section"][data-code|data-cid="..."]`：股票/概念详情摘录区块
- `[data-exc="excerpt-row"]`：单条摘录行
- `[data-exc="mention-chip"][data-kind="stock|concept"]`：资料提及 chip
- `[data-exc="excerpt-sheet"]`：摘录弹层
- `[data-exc="expand"]`：展开全部按钮
- 文案必须出现「资料原文摘录」「资料提及」

限量口径（展示层约定）：默认渲染前 20 条；超出时出现 `data-exc="expand"`。
断言先数可见 `excerpt-row` == `min(期望, 20)`；存在 expand 则点击后条数 == 期望。

### 合成夹具边界覆盖

缺 text/kind/seq 字段；nid 为空/非数字/指向未知资料；id 缺失兜底；seq 缺失与重复；
未知 kind 原样显示；超长文本；HTML 标签与引号字符（转义）；char 位置 null 或非数字；
孤立 xid 引用；重复提及去重；同一资料多条摘录；≥2 篇资料有摘录；≥3 只股票、3 个概念被提及；
一篇 25 条摘录的资料 + 一只股票/一个概念被 28 条提及（覆盖 20 条限量与展开路径）。

合成模式期望值（见 `expected.json`）：

- 资料：16 → 3，15 → 2，14 → 2，12 → 25，13 → 0（对照）
- 股票：300308.SZ 中际旭创 → 28，000001.SZ 平安银行 → 2，688205.SH 德科立 → 2
- 概念：22 3.2T可插拔光模块 → 28，26 800G光模块 → 2，35 ASIC → 2
- 丢弃：摘录 3 条，提及行 4 条

### `--real` 模式断言

下载真实核心包（hash `01e5cc7b70dc`；摘录 2311 / 股票提及 3596 / 概念提及 1855），
打开摘录最多的资料 nid=2（376 条）：默认只渲染 20 条，点击展开后渲染全部 376 条；
记录资料打开与展开耗时（毫秒）到报告 `real.timings_ms`；并检查全页无 null/undefined/NaN、无 console error / pageerror。

## 模块尚未接入时的行为

`excerpts-data.js` / `excerpts-ui.js` 缺席时：页面正常加载、无 console error；
`EXC` / `EXCUI` 为 undefined，`excSection` 返回 null，所有摘录类 section/chip 断言失败，
报告中标为 `feature` 失败（不是 harness 故障）；harness 三条断言（页面可达、IDB 可写、快照载入）仍应通过。

## 本次运行结果（2026-12-09）

- 浏览器：`executable_path=/usr/local/bin/chromium`，启动成功。
- 合成模式：harness 正常；功能断言 23 通过 / 0 失败（资料 16/12、股票 300308.SZ、概念 22 的限量与展开、chip 跳转、摘录弹层、对照资料、文本无泄漏、无 console 错误全部通过）。
- 真实模式：harness 正常；功能断言 8 通过 / 0 失败；nid=2 默认 20 条、展开 376 条；
  耗时 `note_open ≈ 566ms`，`expand ≈ 511ms`（机器相关，仅作基线记录）。
