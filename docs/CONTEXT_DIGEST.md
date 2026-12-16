# 发财数据助手 · 当前状态摘要（Context Digest）

> 一句话：安卓端「AI 股票研究知识库」，数据源为同花顺概念板块（概念→成分股→入选理由全量）＋ hi189/用户上传资料原文摘录
> ＋ 每日研报元数据 ＋ 每日行情快照与龙虎榜，深色 iOS 简约风、界面禁 emoji。
> 本文件是重新开工的唯一入口：先读这里，再读代码，不要凭记忆。

更新时间：2026-12-15（v9.13.261215 / versionCode 50 · schema 22 · 数据 2026-12-15 v1 机会推荐，hash `7a025c4eeedf`）

---

## 1. 当前版本与产物

| 项 | 值 |
| --- | --- |
| 版本 | `9.13.261215` / versionCode **50**（第一位=功能更新、第二位=bug 修复、第三位=yymmdd；数据日更只递增 versionCode） |
| APK | vc50 / 9.13.261215，402,142 B，`https://aka.doubaocdn.com/s/Oylao5uU05`；schema_manifest 22（vc47~vc50 均未装机：手机未连 adb） |
| 数据 hash | **`7a025c4eeedf`**（kernel 去 hash + docs + 47 分片整体计算；含 `docs.bank_div` 银行股息分析段） |
| 版本清单（固定入口） | `https://cdn.jsdelivr.net/gh/liu06181993/stockdb-manifest@main/manifest.json`（源：GitHub `liu06181993/stockdb-manifest` 的 `manifest.json`）＝ `DEFAULT_SYNC`；每次同步先读它再取 kernel |
| kernel | `https://aka.doubaocdn.com/s/vLtAOD5lOT`（6.70 MB gz / 80.27 MB 明文；写在清单 `kernel_url`，同时是随包兜底 `FALLBACK_KERNEL_URL`） |
| docs | `https://aka.doubaocdn.com/s/ASUBLHEtNV`（6.42 MB，47 片） |
| 离线全量包 | `https://aka.doubaocdn.com/s/02rnLCpzTU`（16.28 MB；清单 `offline_url` + 内置 `DEFAULT_OFFLINE`） |
| 同步地址 | 默认＝固定清单入口（`SYNC_MANIFEST_URL`，6 镜像兜底）；未手工改过（无 `syncUrlCustom`）就跟随；数据日更只更新 GitHub 上的 `manifest.json` 并 `publish_manifest.py --purge`，**不再重打 APK** |
| 库 | `db/stock.db` schema **22**（新增 `bank_monthly` 6,720 行 / `bank_profile` 42 条）；历史行情独立 `db/history.db` |
| 评分 | `scoring_version v4` / `config_hash cc3c57c7bb41`；A 六维权重为唯一正式基准，B/C 仅 experiment |
| 数据批次 | 2026-12-15 **v1**（run 10 / batch 56；推荐 2 / 观察 15 / 风险 12） |
| DQ | BLOCK 0 · WARN 8 · 26 条；台账 22 条全部「待评估」 |
| 行情质量 | 2026-12-11 双源核验 verified 33,478 / 33,498 字段（99.94%），conflict 0（新浪 8201 + 腾讯 5619） |
| 股息率 | 已实施分红 4,927 笔；TTM ok 3,361 / no_dividend 1,847（0.00%）/ incomplete 375（NULL）；只展示不计分 |
| 原文正文 | raw_items 1,290 条 → 正文 ok 1,261（6,789,795 字符），access_restricted 28，no_text_layer 1 |
| 回测 v2 | 36 个月三阶段：全区间 IC −0.0459 / 平均 +0.18% / 超额 −0.74%（价格量能子策略，不代表六维评分） |

版本号规则（用户锁定）：第一位=功能更新+1，第二位=bug 修复+1，第三位=`yymmdd`。数据日更不改版本名，只递增 versionCode。

**v9.8 关键文件**：`tools/market/second_source.py`、`ingest/market/adapters/sina_snapshot.py`、
`ingest/raw/fetch_body.py`、`ingest/raw/import_bodies.py`、`tools/fin_supp/dividend_collect.py`、
`tools/history_fetch.py`、`tools/opportunity/backtest_v2.py`、`config/config_registry.json`；
发布/口径见 `docs/v9.6_发布流程.md` 第 9 节，逐条变更见 `CHANGELOG.md` v9.8 段。

## 2. 目录地图（vm：`/home/user/Doubao/chats/38459202879031810/stockdb`）

| 路径 | 作用 | 是否入库 |
| --- | --- | --- |
| `db/stock.db` | 主库，schema **v11**（约 85 MB） | 否（已在 .gitignore） |
| `tools/` | 入库/导出/校验工具链（Python） | 是 |
| `tools/schema.sql` | 表结构真源 | 是 |
| `android/app/src/main/assets/www/` | 前端全部代码（`app.js` / `app.css` / `excerpts-ui.js`） | 是 |
| `android/app/src/main/java/.../Http.java` | 原生桥，**禁改** | 是 |
| `android/verify/` | 回归脚本 + `report_*.json`（截图目录已清理） | 脚本入库，产物不入库 |
| `ingest/raw/` | 原始资料（hi189 HTML、用户上传 md） | 原始资料保留在本地 |
| `ingest/market/` | 行情/龙虎榜采集套件（`pull.py` + adapters + validate） | 是 |
| `tools/report_agent/` | 研报采集/校验/入库/每日流水线 | 是 |
| `sync/mobile/` | 导出产物（kernel/docs/offline/shards/urls） | 否 |
| `docs/` | 架构、存储优化、本摘要 | 是 |
| `CHANGELOG.md` | 从 v1.1 到 v6.1 的完整变更史 | 是 |

## 3. 数据库现状（真库计数，2026-12-10）

| 表 | 行数 | 说明 |
| --- | --- | --- |
| `stocks` | 5,585 | 全部 A 股，唯一键 code |
| `concepts` | 432 | 同花顺概念 |
| `stock_concepts` | 63,366 | 概念↔股票↔入选理由，唯一 `(code,cid)`，basis 约 7.16M 字 |
| `notes` | 23 | 资料；`expire_at` 可空 |
| `excerpts` | 2,785 | 原文摘录，`fingerprint` 唯一，偏移按 UTF-16 |
| `alerts` | 19 | 时效条目（解禁 5 / 风险监控 8 / 严重异动 6） |
| `sources` | 5,614 | 来源，url 可空（用户上传不编 URL） |
| `events` | 35 | 事件 |
| `conflicts` | 5 | 2 条 MATCH 法案口径（已 resolved）+ 3 条指数三源判定留痕（399006.SZ 成交额双源差 1.04%、399001.SZ 与 399006.SZ 的 `three_way_outlier`，均 open） |
| `reports` / `report_*` | 806 / 143 / 423 / 1 | 正式库已入库：`reports` 806（2026-11-27~12-10，114 家机构）、`report_stocks` 143（132 只 distinct）、`report_forecasts` 423（全部 `metric_status='partial'`）、`report_revisions` 1 |
| `quotes_daily` | 5,582 | 2026-12-10 快照；verified=1 共 4,925，单源 657 |
| `index_daily` | **8** | 2026-12-10，全部 `verified=1`；创业板指 399006.SZ 以「搜狐 + 深交所」一致对入库（source_id 5622，腾讯为离群源写 `conflicts`） |
| `lhb` | 71 | 2026-12-10 龙虎榜，买卖前五席位 JSON 完整 |
| `crawler_runs` | 9 | 每 source 一行 + 新浪 403 失败证据；`deleted` 记覆盖式删行数 |

关键列：
- `notes(id,date,type,title,content,summary,source_id,source_name,url,importance,batch_id,fingerprint,evidence_level,confidence,review_status,expire_at,...)`
- `alerts(id,note_id,kind,level,code,name,label,detail,event_date,expire_at,source_id,fingerprint,created_at)`，`kind ∈ {解禁,风险监控,严重异动}`，唯一 `(note_id,kind,code,event_date)`
- `excerpts(id,nid,seq,text,char_start,char_end,kind,fingerprint,...)`；`excerpt_stocks(xid,code)`、`excerpt_concepts(xid,cid)`

## 4. 不变量（改任何东西前后都要核）

1. `links = 63,352 同花顺 + 14 自有`，`(code,cid)` 无重复。
2. 老摘录偏移零改动：任何新增资料后，`nid<=20` 的 2,594 条 `(nid,seq,text,char_start,char_end)` 必须逐字段不变（sha256 对比）。
3. 摘录偏移按 UTF-16 码元；新增后必须自校验 `content[char_start:char_end] == text` 100% 通过。
4. 判重口径：`excerpts.fingerprint` 唯一、`stock_concepts(code,cid)` 唯一、`notes` 按 `fingerprint`（url 可空）、`sources` 按 url/fingerprint。
5. 数据包 hash 覆盖 kernel/docs/全部分片；同 hash 再同步必须 `skipped=true`、写入 0、用量增量为 0。
6. 时效：`now > expire_at` 的 note/alert 在任何界面都不可见，并要从 IDB 剔除；同步再导入不得复活。
7. **行情是快照**：`quotes_daily / index_daily / lhb` 只允许存在一个交易日（`COUNT(DISTINCT date)=1`），
   每轮采集后删旧日；研报属资料，照常留历史。缺失值一律 NULL，禁止 0 顶替 / 前值填充 / 自算冒充权威。
8. 行情双源校验阈值：收盘价 0.5%、成交额 1%、涨跌幅 0.1pct；超阈值整条不入库并写 `conflicts`。
7. 原文不改写（含 1️⃣ 这类符号）；不编 URL；不凭印象把名字映射成代码；UI 文案禁 emoji。
8. 禁改 `Http.java`、禁动 `adjustResize + height:100%` 布局链。

## 5. 这一版（v8.1）新增的能力

- **取消独立「行情」页**：底部导航去掉「行情」Tab（现为 5 个：概念 / 股票 / 资料 / 搜索 / 设置），
  `VIEWS.market`、`I.market`、路由与 tab 监听整块删除，不留 `display:none` 死代码。
- **指数概览并入股票页顶部**：`indexStrip()` 作为股票页 `content` 第一个子元素，标题「指数 · 2026-12-10」，
  两列紧凑卡片（`.idx-grid` / `.idx-cell`），点开走弹层 `indexSheet()`（宿主 `#sheetHost`，不新开页面）；
  可折叠、折叠状态写 `settings.idxCollapsed` 落盘；无数据时整块不出现；按实际条数渲染，不凑格。
  展开高度 285px（首屏 915px，限 305px）。
- **个股详情行情块不动**（per-stock）；数据侧未动，hash 仍 `38bcbed69456`，只重打包 APK（versionCode 25）。
- 回归：`verify_v81.py` 12/12、`verify_v62.py` 17/17、`verify_realpkg.py` 13/13、`verify_ttl.py` 12/12；
  `perf_stocks.py` 首屏 v7.1 18.3ms/2502 节点 → v8.1 18.6ms/2542 节点，未劣化。

## 5c. 这一版（v9.2）新增 / 变化

- **核心标记换规则 `trend_top`**：连续上涨区间（收盘 ≥ MA20 的 maximal run）涨幅 > 20% 为合格，优先进行中、
  否则回溯 3 年内最近一个合格区间；排名窗口 = 区间 start~end；档位 前10 / 前5 / 前3。
  落库字段 `concepts.rally_*`、`stock_concepts.core_rank|core_rule|rally_p0|rally_p1`、`core_runs`。
  全量：387 个可判定概念 → `trend_top` **354** 个（进行中 0 / 历史 354），核心 **2,384** 条，
  与旧「同花顺龙头」重合 113/1,094；旧 `strength='核心'` 1,204 条一条未动（降级为次标签 `ths_leader`）。
  报告 `ingest/raw/core/2026-12-11/REPORT.md`。
- **取数改缓存**：`tools/bars_cache.py` 把 5,583 只个股 + 385 个板块指数三年日线写进 `db/stock.db.bar_cache`
  （5,968 条，386 秒建成）；`CORE_CACHE_ONLY=1` 下 `core_rule.py` 完全不联网，全量 509 概念纯本地 3 秒算完，
  跑两次结果一致。每概念即时落 `items_all.jsonl`，可 `--resume` 续跑。
- **删「离线缓存全部概念」开关**：默认全量落盘 47 片（3 并发后台补、失败重试、不阻塞首屏），旧 `settings.offlineAll` 抹掉。
- **一个数据库 / 一个入口**：设置页数据组只剩「数据同步」，本地文件导入降为同弹层的次要动作。
- **三条 UI**：关于页「库内概览」默认折叠 + 新增「数据库占用」（estimate + 逐键累加，主库/分片/其他=合计）；
  股票页指数区挪到搜索框下、默认上证+深证成指两格（展开全部 8 个、状态记住、折叠态 85px）；
  个股详情 tab 条改为 `position: sticky` 贴真实滚动祖先 `.scroll`（不再用 JS fixed，父级 transform 不影响 sticky）。
- 验收 `android/verify/verify_v92.py` **26/26**（`report_v92.json`），截图 `android/verify/shots_v92/`。

## 5d. 本版（v9.12）新增：银行股息分析子页面

- **入口**：机会页 `VIEWS.rec` 的 `content` 第一块是窄卡片 `bankDivEntryCard()`（`.bd-entry`，56px，「银行股息分析 / 42 家上市银行 · 股息率中位数 x.xx%」），点开 `push({type:'bankDiv', topScroll:true})`。
- **页面**：`DETAILS.bankDiv`（概览 6 指标 + 纯 SVG 汇总折线图：股价/PE/股息率 × 板块均值/全部个股 × 板块筛选 × 归一 100/原价 × 区间 + 42 家排序列表）；`DETAILS.bankItem`（6 指标 + 个股月线 + 简介）。样式 `.bd-*` 在 `app.css`；数据在 `docs.bank_div`（`DB.bankDiv`）。
- **数据**：`bank_monthly`（腾讯加性前复权月 K，整体平移 K 进入正区间；PE/股息率月度值为估算并标注）、`bank_profile`；现货取 `quotes_daily` 2026-12-15 与 `dividend_ttm`（as_of 2026-12-11，3 家 incomplete 留空）。**没有 PB，不展示**。
- **取数**：`python3 ingest/market/bank_div.py`（腾讯接口偶发 HTTP 501，需重试）；导出 `tools/export_mobile.py` 的 `bank_div_payload(con)`。
- **校验**：`android/verify/verify_v912_bankdiv.py`（39 项）；`verify_live_rec.py`（11 项，真网络走清单同步）。

## 5e. 本版（v9.13）变化：机会页只显示最新批次

- `VIEWS.rec` 去掉了 `.chips` 批次切换卡片（「2026-12-15 v1 / 12-14 v1 / 12-11 v8」），不再读 `State.filters.rec.runId`，固定显示 `meta.latest_run_id`；「该批次明细未随本次同步下发」空态一并删除。其余版块位置不变，银行入口卡仍是第一块。
- 纯界面改动：数据 hash 仍 `7a025c4eeedf`，清单与 kernel/docs/分片/离线包都没动。
- 校验：`android/verify/verify_v913_latest_only.py`（16 项）；`verify_live_rec.py`（12 项）。

## 5b. 上一版（v6.2 / v7.1）新增的能力

- **研报链路**：schema v9 五表 + 研报随 docs 下发（不进 kernel）+ 个股页「机构观点 / 相关提及」分组 + 详情页预测与评级变化。
- **行情快照**：schema v10/v11 四表 + `ingest/market` 采集套件 + 个股当日行情块/龙虎榜弹层（v8.1 起不再有独立「行情」页）；
  `docs.market.meta.quote_date` 标日期，`meta.counts` 带 quotes/index_rows/lhb。
- **v7.1**：搜索页删快捷入口、最近搜索 9 条上限 + 二次确认清空、31 处小字清理、关于页免责声明（`mailto:` 放行）。
- **同步事务化**：staging 暂存 + 校验 + 原子提交，失败回滚不动现有数据；同 hash 且正文包完整才跳过。
- **审查报告 P1/P2 全套修复**：见 `CHANGELOG.md` v6.2 一节。

## 6. 上一版（v6.1）的能力

- **数据格式 v7**：core 拆 `kernel`（约 155 KB gz）+ `docs`（约 910 KB gz）；`ths_index` 去掉重复的 `codes`（省约 700 KB）；分片列式化（date 提到分片头、strength 枚举、confidence 整数、code 去后缀）。
- **存储层**：IDB 存 gzip，`DecompressionStream` 解压；分片 LRU 上限 10 片、只预取最近 3 个；装机占用 **约 1.0 MB**（改造前 12.82 MB），打开 12 个概念后约 3.1 MB。
- **流畅度**：列表分块渲染（首屏 80 行 + 滚动 60），理由 3 行折叠；概念首屏 350–410 ms → **68–145 ms**；冷启动到可点 ≤150 ms。
- **时效资料**：`ALERT_TTL_DAYS=7`，随包下发 `meta.ttl_days`；避雷针 `expire_at=2026-12-17T00:00:00+08:00`；设置页有「时效提醒」总览（解禁按 event_date 升序、标还剩 N 天/今日解禁/已解禁）。
- **新资料优先**：`conflicts.resolution='new_overrides'`，被覆盖摘录带「已由 2026/12/9 研报更新」标记可跳转。

## 7. 最近入库的四批资料

| note | 日期 | 标题 | 摘录 | 备注 |
| --- | --- | --- | --- | --- |
| 18 | 2026-12-09 | 英伟达监管压力升级与美对华芯片管制法案立法进展分析 | 2 | 覆盖了 12/7、12/8 的 MATCH 旧口径 |
| 21 | 2026-12-10 | 2026/12/10 (早) 盘前热点事件与昨日复盘 | 154 | 用户上传 md，url 空，fingerprint 判重 |
| 22 | 2026-12-10 | 2026/12/10 A股避雷针（解禁/风险监控/严重异动） | 19 | 时效 7 天，19 条 alerts，命中 16 只股票 |
| 23 | 2026-12-10 | 2026/12/10 研选·研报数据（昇腾950DT落地/A股中国铀业） | 18 | 永久资料；广告水印「一手拼课QQ群」已剔除 |

股票名一律用**库内现名**：万达电影→儒意电影 002739.SZ、信安世纪→ST信安 688201.SH（别名只用于匹配原文）。

## 8. 常用命令

```bash
cd /home/user/Doubao/chats/38459202879031810/stockdb
python3 ingest/market/pull.py --date 2026-12-10        # 采集当日行情+龙虎榜（写入快照、删旧日）
python3 tools/report_agent/collect_eastmoney.py --days 1 --out /tmp/reports.json
python3 tools/report_agent/validate_pack.py /tmp/reports.json
python3 tools/report_agent/ingest_reports.py --input /tmp/reports.json
bash tools/report_agent/daily_pipeline.sh --date 2026-12-10   # 一条命令：market→reports→export→offline
python3 tools/export_mobile.py                          # 导 kernel/docs/shards（确定性输出）
python3 tools/inject_shards.py sync/mobile/urls_1210_v62.json <docs_url>
python3 tools/export_offline_pack.py
python3 android/verify/verify_v62.py                    # v6.2 回归 17 项
python3 android/verify/verify_realpkg.py                # 真包渲染 13 项
python3 android/verify/verify_ttl.py                    # v6.1 时效回归 12 项
cd android/verify && PW_PORT=8641 python3 verify_v81.py  # v8.1 专项回归 12 项
cd android/verify && python3 perf_stocks.py              # 首屏耗时 v7.1 基线对比（BASELINE_APPJS 可覆盖）
# 构建：JAVA_HOME=/home/user/android/jdk-17.0.13+11 /home/user/android/gradle-8.7/bin/gradle -p android assembleDebug --offline
```

真机调试（Windows 侧 `C:\Users\一一\Doubao\chats\2026-12-10\new-chat`）：
`adb devices` → `adb shell cat /proc/net/unix | grep webview_devtools` → `adb forward tcp:9222 localabstract:webview_devtools_remote_<pid>` → `node cdp.mjs --file probe.js`。
注意：App 在后台时 WebView 定时器挂起，CDP 里 `await setTimeout` 会永久挂住；务必先 `am start` 拉前台、`svc power stayon true`。

## 9. 待定问题（用户未表态）

1. 图二「相关公司」写「章平股份 −1.54%」，库内无此名（只有 002378 章源钨业），未做映射——要不要按章源钨业处理？
2. 研报类（note 23）现为永久资料，是否也要 7 天过期？
3. 是否给 App 清单加 `screenOrientation="portrait"` 锁竖屏（避免系统自动旋转触发 resize 重绘）。
4. 全拼搜索缺 `pinyin_full` 字段（`zhongji` 搜不到、`zjxc` 能搜到）。
5. 「数据」「产业链」等空模块（financials/business/industry_chain/views 均为 0 条）是否接真实数据。
6. ~~创业板指 399006.SZ 因双源成交额差 1.04% 未入库~~ **已解决**：补第三源（深交所 `api/market/ssjjhq/getHistoryData`）后
   「搜狐 + 深交所」一致对通过阈值，已入库（source_id 5622，verified=1），腾讯作为离群源写 `conflicts`（`three_way_outlier`，open）。指数现为 8 条。
7. 个股 657 条单源（北交所 357 只 + 搜狐 3 批 500）是否补第二源；龙虎榜 71 条目前全单源（东财唯一可用）。
8. 抽样全量（`pull.py --sample 800` 两源）仍因本 VM 对外 HTTPS 间歇 SSL EOF 未跑；本轮只做了 `--sample 200`（新浪 228/228、搜狐 224/228，一致率 100%）。
9. 研报 PDF 正文精抽的营收/归母净利分财年 `parsed` 行仍为 0（需 LLM 表格抽取或人工校对通道）；行业/策略 663 篇仅留元数据。

## 10. 仓库与空间

- 仓库只跟踪**源代码、脚本、文档**；`db/sync/excel/dist/backup/ingest/ths` 已移出版本控制并写入 `.gitignore`，文件仍在本机。
- 本次整理：删除可再生成的审计截图（16 MB）、旧验证快照（9 MB）、旧数据库备份（11 MB）、旧 Excel（13.7 MB）、旧 APK、`/tmp` 临时包（约 127 MB）；`git gc` 后 `.git` 194 MB → 128 MB。
- 项目总体积 451 MB → **331 MB**；其中 `.git` 128 MB 是历史里的旧二进制，如果要进一步瘦身需要重写历史（破坏性，需明确同意）。

## 11. v9.14 状态（2026-12-16）

- schema 23：`dividend_ttm.price_date` 已迁移（迁移前备份已清理，backup/ 只留 12-15 最近一份 .db.gz/.manifest/.snapshot 与 scoring_v2）；Android `schema_manifest.json` 与 `db/schema/manifest.json` 字节一致。
- 数据 hash `cd6eb859f8fb`；kernel `https://aka.doubaocdn.com/s/cU5IrVa54q`、docs `https://aka.doubaocdn.com/s/QLDlotiCzl`、离线包 `https://aka.doubaocdn.com/s/cJTLxKRluL`；清单已带 kernel_sha256/docs_sha256/shard_sha256 并 purge。
- App v9.14.261215 / vc51：版本化 bundle 存储（bundle:<rid>:kernel/docs + active/previous 原子切换 + shard8:<rid>:<sid>）、sha256 全链路校验、IndexedDB tx.oncomplete、分片落盘失败计入失败、视口允许缩放；APK 见 `android/app/build/outputs/apk/debug/发财数据助手_v9.14.261215.apk`。
- 源码打包改用 `tools/package_source.py`（含 .java 与 phase3b/sql，排除 local.properties；产物 `../发财数据助手_源码_v9.14.261215.zip`）。
- 真机（2026-12-16，PLJ110）：vc51 覆盖安装；旧 k7/d7 自动迁移到 bundle:<rid>:*；清单同步到 `cd6eb859f8fb`（47/47 分片 sha256 通过、旧键清零）；同 hash 再同步跳过；删掉 active kernel 后重启自动回退 previous 并可再同步恢复；机会页无批次切换卡、银行入口卡第一块、42 家银行页正常。调试脚本在 Windows 侧 `C:\Users\一一\Doubao\chats\2026-12-16\new-chat`（`cdp_eval.mjs` + `probe_*.js`），用完已清掉手机与本机截图、已移除 adb forward。

## 12. 12/15 复盘入库与数据发布（2026-12-16）

- 新增资料 nid=32《2026-12-15 复盘（缩量 1.35 万亿/人形机器人·半导体·固态电池·JEPA·SpaceX）》，28,848 字符，fingerprint `ae37837640631f05f267`；摘录 199 段，命中股票 208 只、概念 31 个。
- 数据 hash **`2fa486ac4992`**；kernel `https://aka.doubaocdn.com/s/5yxh2IQz6e`、docs `https://aka.doubaocdn.com/s/yVwRGED2iO`、离线包 `https://aka.doubaocdn.com/s/4ofKVoDXWT`；manifest 已推 GitHub 并 purge，cdn 已返回新 hash。
- 纯数据发布，**未重打 APK**；App 仍 v9.14.261215 / vc51，手机点同步即可。

