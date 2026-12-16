# 发财数据助手 · 版本记录

## v9.15.261216 · 修复同步按钮无反馈与移动网络清单不可达（versionCode 52 · 数据 hash 不变 `2fa486ac4992`）

- **设置页同步按钮改为直接启动同步**：点右侧「立即同步」不再只打开弹窗，而是立刻启动同步并弹出「已开始同步」提示；想改链接 / 网络自检仍点「数据同步」整行打开弹窗。弹窗内主按钮同步改名「立即同步」。
- **启动反馈加固**：`startSync()` 增加启动异常兜底与 `toast` 可见反馈；`renderSafe()` 避免与输入态重排冲突；同步失败仍弹结果层并保持本地数据不变。
- **版本清单镜像真正启用**：`resolveSyncEntry()` 在主入口不可达时按 `SYNC_MANIFEST_MIRRORS` 顺序切换备用通道（每次 6 秒超时），修复此前只请求 jsDelivr、移动网络受阻时长时间无进展的问题。已用 Chromium 拦截 `cdn.jsdelivr.net` 实测可自动切镜像并同步到 `2fa486ac4992`。
- **弹层触摸修复**：`.sheet-mask` 在 `show` 前 `pointer-events: none`、弹层自身可点，避免入场动画期间点击被遮罩吞掉。
- **旧自定义地址清理**：升级时若本地 `syncUrl` 属于历史 `LEGACY_SYNC`，即使旧版标记过自定义也重置回默认清单入口。
- **版本与校验**：`APP_VERSION = 9.15.261216`，versionCode 52；回归脚本版本期望同步；`verify_v914_hardening.py` 25/25；Chromium 实测设置页「立即同步」直连完成，全流程无 pageerror。

## 2026-12-16 数据发布 · 12/15 复盘入库（hash `2fa486ac4992` · schema 23 · versionName 9.14.261215，不重打 APK）

- **资料入库**：用户提供的《【12月15日复盘】》全文 28,848 字符逐字入库（`ingest/raw/2026-12-15_复盘.md`），nid=**32**、sources sid=**8473**，fingerprint `ae37837640631f05f267`（库内无重复）；类型 `复盘`、`rumor`、`confidence 0.5`、`pending`。
- **摘录与实体**：摘录 **199 段**，`content[start:end] == text` 全部自校验通过；命中库内股票 **208 只**、概念 **31 个**，`note_stocks=208` / `note_concepts=31`；未写 `stock_concepts`、未改 `rec_*`。
- **构建脚本**：`ingest/build_2026-12-15_fupan.py`（口径沿用 12/14-15 两篇入库脚本）。
- **统一 DQ**：`tools/fin_supp/dq_unified.py --date 2026-12-15` → **BLOCK 0** · WARN 11 · 29 条，退出码 0；结果写 `audit_rec/DQ_unified_2026-12-15.json`。
- **数据发布**：`export_mobile.py` → 新 hash **`2fa486ac4992`**；docs `https://aka.doubaocdn.com/s/yVwRGED2iO`、47 分片清单 `sync/mobile/urls_1216_v114.json`、kernel `https://aka.doubaocdn.com/s/5yxh2IQz6e`（6,707,220 B）、离线包 `https://aka.doubaocdn.com/s/4ofKVoDXWT`（16.34 MB）；precheck 48/48 → finalize 47/47 → postcheck 48/48（reports_active=1053）。
- **清单**：`sync/mobile/manifest.json` 覆盖 GitHub `liu06181993/stockdb-manifest`（commit `c3aeb8376262d26cfaf164beb229e86d7ea3396d`），已 purge jsDelivr；cdn 实测返回 `2fa486ac4992`、47 个 `shard_sha256` 与新 kernel/docs/offline 地址。
- **网端核验**：干净 Chromium 从固定清单真同步 → hash `2fa486ac4992`、资料 **32** 篇（含 nid 32）、研报 1053、机会推荐 2026-12-15 共 29 条、47 片全成功/0 失败、机会页无批次条、银行股息分析入口仍在第一块、无 pageerror。
- **无需重打 APK**：v9.11 起同步入口固定为版本清单；本次仅更新数据和清单，App 版本仍 **v9.14.261215 / versionCode 51**，手机端点同步即可落到新 hash。

## v9.14.261215 · 源码复核 14 项修复（versionCode 51 · schema 23 · 数据 hash `cd6eb859f8fb`）

> 依据《发财数据助手 v9.13.261215 源码复核与修复建议报告》逐项修复，目标是「同步写盘不再出现半新半旧、坏包不覆盖旧版、数据口径不透支未来」。

- **同步落盘版本化（复核第 1 项）**：`app.js` 改为 `bundle:<release_id>:kernel / docs`、`bundle:active / bundle:previous`、`shard8:<release_id>:<sid>`。先写新 release 命名空间并回读校验，再在同一 IndexedDB 事务里更新 previous/active；启动只认 active，损坏自动回退 previous 并把指针切回；旧 `k7/d7` 首次启动自动迁移。旧 `shard7:*` 一并清理。
- **逐文件 SHA-256 校验（复核第 2 项）**：`export_mobile.py` 写 `kernel.meta.docs_sha256 / meta.hashes='sha256' / shards[sid].sha256`；`publish_manifest.py` 清单增 `kernel_sha256 / docs_sha256 / sha256_scope / shard_sha256` 并核对 kernel.meta.hash 与发布记录一致；App 下载 kernel/docs/每个分片后先算 sha256（WebCrypto 优先，不可用时纯 JS 兜底），校验失败拒绝解析/写盘，active 不被覆盖。
- **银行月 K 不再被 NULL 覆盖（复核第 3 项）**：`ingest/market/bank_div.py` UPSERT 改 `COALESCE(excluded.*, bank_monthly.*)`；两源都失败的银行整家跳过；单源缺失保留旧值并在日志中列出。
- **股息率不使用未来行情（复核第 4 项）**：`tools/fin_supp/dividend.py` 股价查询限定 `date <= as_of`，新增 `dividend_ttm.price_date`（schema 23 迁移 `db/schema/023_dividend_price_date.sql`）并在 note 标注行情滞后天数；Android 资产 `schema_manifest.json` 已同步到 v23（`sync-manifest` 校验字节一致）。
- **股息快照按股票取最新（复核第 5 项）**：`export_mobile.py` 的`dividend_ttm`改为每只股票取 `MAX(as_of)` 且不晚于导出截止日，逐只导出 `as_of_by_code` / `dy_as_of`。
- **0.0 不再当缺失（复核第 6 项）**：`dy_now`、`pe_now` 判空改为 `is not None`。
- **迁移前预检查（复核第 7 项）**：`tools/db_migrate.py` 在备份/写入前检查所有待执行 step 文件存在，缺任一即以非 0 退出且不改库；本次已核实 v15 七个 SQL 实际存在于 `phase3b/sql/`，问题源于旧打包脚本漏包。
- **恢复脚本加固（复核第 8 项）**：`tools/restore.sh` 在临时恢复库上校验 integrity_check / foreign_key_check / 关键表，任一异常立即非零退出且不覆盖现库；通过后备份现库、写临时文件再原子 `mv` 替换，恢复后再校验才报完成。
- **IndexedDB 事务与分片落盘（复核第 9、10、11 项）**：`Store.set/del` 等待 `tx.oncomplete` 并处理 error/abort，新增 `Store.setMany`；`syncAllShards` / 离线导入检查 `persistShardCache` 返回值，落盘失败计为失败并中止导入；分片键绑定 release_id。
- **工程交付（复核第 12、13 项）**：新增 `tools/package_source.py`（整目录纳入 + 排除构建产物/隐私，打包后自检 MainActivity.java 与 phase3b SQL），生成 `发财数据助手_源码_v9.14.261215.zip`（1.63 MB，280 文件，不再含 `local.properties`）；已用本机 Gradle 生成 `android/gradlew`、`gradle/wrapper/*`（未联网验证 gradle-wrapper 首次下载）；release 未配置正式签名时仍回退 debug 签名，保留构建警告，未伪造 keystore。
- **视口（复核第 14 项）**：`index.html` viewport 去掉 `maximum-scale=1, user-scalable=no`，保留 `width=device-width, initial-scale=1, viewport-fit=cover`。
- **数据与发布**：重跑导出 → hash **`cd6eb859f8fb`**；docs `https://aka.doubaocdn.com/s/QLDlotiCzl`、47 分片复用（sha256 逐片写入）、kernel `https://aka.doubaocdn.com/s/cU5IrVa54q`、离线包 `https://aka.doubaocdn.com/s/cJTLxKRluL`；precheck 48/48、postcheck 48/48（reports_active=1053）；GitHub 清单已更新（含 kernel_sha256/docs_sha256/shard_sha256，version_name 9.14.261215，min_version_code 51）并 purge jsDelivr，实测 cdn 返回新 hash。`FALLBACK_KERNEL_URL`、`DEFAULT_OFFLINE` 已换新地址。
- **校验**：新增 `android/verify/verify_v914_hardening.py` **25/25**（版本/视口/源码断言、版本化键与 active 指针、docs sha 不符拒绝写盘、清单 kernel_sha 不符拒绝写盘、分片 sha 不符不落盘且计失败、active 损坏回退 previous、旧 k7/d7 迁移）；既有回归同步版本期望后全部通过：v913 16/16、v912 39/39、v911 19/19、v910 13/13、v99 9/9、v95 21/21、线上 live 12/12；另实测恢复脚本对缺表备份非零退出且现库未变、迁移预检查缺 SQL 时在写入前失败（schema_version 保持 22→未动）。主库由 v22 迁到 v23，迁移前备份已按约定清理。
- **真机核验（2026-12-16，手机 PLJ110 已连 adb）**：vc49 → vc51 覆盖安装成功（`adb install -r`，versionCode 51 / versionName 9.14.261215）。
  - 升级迁移：启动即把 vc49 的 `k7/d7` 搬进 `bundle:7a025c4eeedf:kernel/docs`，`bundle:active` 指向 `7a025c4eeedf`，首屏 2.1 s。
  - 真实同步：经版本清单同步到 **`cd6eb859f8fb`**，kernel/docs/47 分片全部通过 sha256（`shardsOk=47 / shardsFailed=0`，`cacheFailed=0`），`shard8:<rid>:*` 47 条、旧 `k7/d7/shard7:*` 清零；再点一次同步按同 hash 跳过（`skipped=true`，未重复写入）。
  - 回滚实测：人为删掉 `bundle:cd6eb859f8fb:kernel` 后重启，App 自动回退到 `bundle:previous`（`7a025c4eeedf`），`bundle:active` 带 `rolled_back_from=cd6eb859f8fb`，页面正常；随后重新同步恢复回 `cd6eb859f8fb`。
  - 界面：机会页无批次切换卡片（`.chips=0`、无历史批次标签），银行股息分析入口卡仍是第一块；点进去 42 行银行、44 个 SVG、6 项概览指标齐全；`meta viewport` 已无 `maximum-scale / user-scalable`。
  - 本机占用：IndexedDB usage 约 26.7 MB（主库 6.47 MB + 正文 1.73 MB + 分片 7.47 MB）。
- **未完成 / 已知限制**：release 正式签名未配置（缺 keystore.properties，回退 debug 签名）；Gradle wrapper 首次联网下载未实测；`publish_package.py` 发布端可选 sha 复核未做（清单侧已核对）；真机上无法拦截网络做「sha 不符拒绝写入」的破坏性用例（该路径由 Chromium 回归 `verify_v914_hardening.py` 覆盖）。截图 `android/verify/shots_v914/`（仅桌面回归产生）。

## v9.13.261215 · 机会页去掉批次切换卡片，只显示最新批次（versionCode 50 · 数据不变 · schema 22）

> 用户截图反馈：机会页那排「2026-12-15 v1 / 2026-12-14 v1 / 2026-12-11 v8」批次切换卡片全部去掉，机会只显示最新版本。

- **改动（`app.js` 的 `VIEWS.rec`）**：
  - 删除 `.chips` 批次切换条（原来 `runs.length > 1` 时渲染，每张卡可切到历史批次）。
  - 不再读 `State.filters.rec.runId`，页面固定显示 `meta.latest_run_id` 对应的最新批次；本机残留的旧 `runId` 也不再生效。
  - 删除「该批次明细未随本次同步下发」空态分支——历史批次明细本来就不随同步包下发，切过去只有空态。
  - 银行股息入口卡（仍是第一块）、结论卡、市场环境、今日重点产业趋势、推荐/观察/风险、数据质量、跟踪、底部「批次信息与免责声明」折叠块全部原位不动。
- **数据未动**：hash 仍 **`7a025c4eeedf`**，未重导、未重传 kernel / docs / 47 分片 / 离线包；固定清单 `manifest.json` 不变（App 同步逻辑不读清单里的 `version_name` / `min_version_code`）。
- **版本**：`APP_VERSION = '9.13.261215'`，`versionCode 50`；回归脚本里的版本期望已同步。
- **校验**：新增 `android/verify/verify_v913_latest_only.py` **16/16**（夹具含 2 个批次：页面无 `.chips`、文本无历史批次标签、残留旧 `runId` 仍只显示最新批次、入口卡仍是第一块、结论卡与底部批次信息仍在、副标题为最新批次日期）；`verify_v912_bankdiv` 39/39、`verify_v911_manifest` 19/19、`verify_v910_trend` 13/13、`verify_v99_sync_url` 9/9、`verify_v95` 21/21；线上真实同步 `verify_live_rec.py` **12/12**（新增「机会页已无批次切换卡片」）。截图 `android/verify/shots_v913/`。
- APK vc50：`发财数据助手_v9.13.261215.apk`，402,142 B，`https://aka.doubaocdn.com/s/Oylao5uU05`，sha256 前 16 位 `07f7ce30c95edadd`（已回下载比对一致，apksigner 验签通过）。
- **未完成**：手机未连 adb，vc47 / vc48 / vc49 / vc50 均未装机，真机未核验（电脑端 Chromium 用线上真实数据已实测）。

## v9.12.261215 · 机会页新增「银行股息分析」子页面（versionCode 49 · schema 22 · 数据 hash `7a025c4eeedf`）

> 参考用户上传的「小刘银行股息分析-源码.zip」外观与口径，在机会页最上方加一张窄入口卡，点进去是 42 家 A 股上市银行的股息分析页。只改界面/加数据，**同步入口仍是 v9.11 的固定清单**，以后纯数据日更不再重打 APK。

- **数据层（schema 22）**：迁移 `db/schema/022_bank_div.sql`（迁移前备份 `backup/stock-20261215-230602.db.gz`），新增 `bank_monthly(code, month, qfq_close, raw_close, source_id, fetched_at)` 与 `bank_profile(...)`；`ingest/market/bank_div.py` 抓腾讯月 K（加性前复权，接口偶发 HTTP 501，需重试）并导入简介。
  - `bank_monthly` 42 家 × 240 个月（2007-01 ~ 2026-12）= **6,720 行**，`qfq_close` / `raw_close` 已无 NULL。
  - `bank_profile` 42 条（实际控制人、未来两年净利增速均值、机构目标价、业务亮点、业务风险、资料来源、资料截至）。
  - 现货指标取库内 `quotes_daily`（2026-12-15 close / pct_chg / pe_ttm / total_mv / turnover）与 `dividend_ttm`（as_of 2026-12-11；`dy_status=incomplete` 的 002807.SZ / 601128.SH / 603323.SH 股息率为空，不估算）；**库内没有 PB，页面不展示 PB 并写明原因**。
- **导出层**：`tools/export_mobile.py` 新增 `bank_div_payload(con)`，挂到 `docs["bank_div"]`（约 202 KB，只含 2007-01 之后）；月度 PE、股息率按 `pe_now×raw/raw_now`、`dy_now×raw_now/raw` 估算并在页面标注为估算；前复权价整体平移常数 K 进入正区间。
- **前端（app.js / app.css）**：
  - `APP_VERSION = '9.12.261215'`；`VIEWS.rec` 的 `content` 最前面插入 `bankDivEntryCard()` 窄卡片：「银行股息分析 / 42 家上市银行 · 股息率中位数 4.51%」（无数据时置灰）；`push({..., topScroll: true})` 让下钻页面回到顶部。
  - `DETAILS.bankDiv`：6 个概览指标（家数、平均 PE、股息率中位数/均值、当日涨跌、总市值合计、股息率最高）；纯 SVG 汇总折线图（指标切换：股价/PE/股息率；口径切换：板块均值 / 全部个股；板块筛选：国有大行/股份制/城商行/农商行；归一 100 或原价；区间：全部/近 10 年/近 5 年/近 3 年；pointerdown 显示十字线与浮层）；42 家个股列表（按股息率/市盈率/市值/当日涨跌排序）。
  - `DETAILS.bankItem`：6 个现货指标 + 个股月度走势图 + 首末统计 + 股票简介（查看原始来源走 `openUrl`）+「查看个股详情」。
  - `mergeDocs` 在 `docs.bank_div` 存在时整包替换；回写 `docsPayload()` 带上 `bank_div`。
- **发布**：hash **`7a025c4eeedf`**；docs `https://aka.doubaocdn.com/s/ASUBLHEtNV`（6.42 MB）、47 个分片回填、kernel `https://aka.doubaocdn.com/s/vLtAOD5lOT`（6.70 MB gz）、离线包 `https://aka.doubaocdn.com/s/02rnLCpzTU`（16.28 MB）；precheck 48/48 → finalize → postcheck 48/48（reports_active 1,053）。
- **清单**：GitHub `liu06181993/stockdb-manifest` 的 `manifest.json` 已更新为 `7a025c4eeedf`（version_name 9.12.261215，min_version_code 48，**vc48 仍可正常同步新数据，只是看不到新功能**）；jsDelivr 已 purge，cdn.jsdelivr.net 实测返回新 hash；fastly/gcore 缓存有延迟（最长 12 小时），App 内 6 个镜像会按序重试。
- **App 常量**：`FALLBACK_KERNEL_URL → vLtAOD5lOT`、`DEFAULT_OFFLINE → 02rnLCpzTU`；旧 `BeuNwlMUJN` 本就在 `LEGACY_SYNC`。
- **校验**：新增 `verify_v912_bankdiv.py` **39/39**（fixtures + 线上 docs 实测：老包置灰、入口卡 56px 且为第一块、5 条板块均值线、全部个股 42 条、城商行 17 条、近 3 年 37 个月、百分比刻度、点按浮层、进入个股页 scrollTop=0）；`verify_v911_manifest` 19/19、`verify_v910_trend` 13/13、`verify_v99_sync_url` 9/9、`verify_v95` 21/21；线上真实同步 `verify_live_rec.py` **11/11**（同步到 `7a025c4eeedf`，机会页第一块是银行入口卡，点开后 42 行、汇总图与 6 指标齐全）。截图 `android/verify/shots_v912/`。
- APK vc49：`发财数据助手_v9.12.261215.apk`，268,563 B，`https://aka.doubaocdn.com/s/ccIdUdweBC`，sha256 前 16 位 `fa548cd8a76b426d`。
- **未完成 / 已知限制**：`adb devices` 为空，vc47/vc48/vc49 均未装机，真机点开银行股息页未核验（电脑端 Chromium 已实测）；PB 未入库；3 家银行股息率缺失（不估算）；月度 PE/股息率为估算值（页面已标注）。

## v9.11.261215 · 同步入口改为固定版本清单（versionCode 48 · 数据日不变 · schema 21）

> 起因：纯数据日更也要重打 APK——因为 kernel 短链每天变、写死在 `app.js` 的 `DEFAULT_SYNC` 里。本版把「数据地址」与「App」解耦。

- **固定清单入口**：`https://cdn.jsdelivr.net/gh/liu06181993/stockdb-manifest@main/manifest.json`（GitHub 公开仓库 `liu06181993/stockdb-manifest` 的 `manifest.json`，jsDelivr 加速）。清单字段：`hash / data_date / kernel_url / offline_url / docs_url / kernel_bytes / counts / min_version_code / version_name`。
- **App 侧**（`app.js`）：
  - `DEFAULT_SYNC` = `SYNC_MANIFEST_URL`；`SYNC_MANIFEST_MIRRORS` 6 个镜像：cdn.jsdelivr / fastly.jsdelivr / gcore.jsdelivr / gh-proxy.com / ghfast.top / raw.githubusercontent。
  - `resolveSyncEntry()`：先取入口 JSON，含 `kernel_url` 且无 `meta` 即按清单下载清单指向的 kernel；否则按旧的 kernel 直链处理（向后兼容）。
  - 兜底：只有内置入口才兜底——本机 `lastKernelUrl` → 随包 `FALLBACK_KERNEL_URL`（`gDUPe23cRL`）；用户自定义地址失败直接报错，不悄悄换地址。
  - 成功后 `settings.syncUrl` 保持清单地址不回写 kernel；新增 `lastKernelUrl / lastManifestAt / lastOfflineUrl / lastDataDate`。同步结果弹层新增「同步入口」一行（版本清单 / 兜底地址 / 自定义直链）。
  - vc47 存下的 `gDUPe23cRL` 已并入 `LEGACY_SYNC`，旧安装升级后自动改为清单入口。
  - 同步弹窗文案：链接改为「默认固定入口，无需更换」。
- **发布侧**：新增 `tools/publish_manifest.py`（读 `publish_<hash>.json` 生成 `sync/mobile/manifest.json`，`--purge` 调 jsDelivr 清缓存；`--push` 需 `GITHUB_TOKEN`，当前环境无令牌 → 用 GitHub MCP `create_or_update_file` 覆盖仓库里的 `manifest.json`）。以后每日发布在 postcheck 之后多一步「更新清单」，**不再重打 APK**。
- **校验**：新增 `android/verify/verify_v911_manifest.py` **19/19**（常量/默认入口/vc47 迁移/真实走清单同步到 `c6a4a6125845`/清单全不可达时兜底/自定义地址失败不兜底）；`verify_v99_sync_url` 9/9、`verify_v95` 21/21、`verify_v910_trend` 13/13、`verify_live_rec` 9/9；前端无 pageerror。
- APK vc48：`发财数据助手_v9.11.261215.apk`，380,175 B，`https://aka.doubaocdn.com/s/zHN3WZDRpO`，sha256 前 16 位 `ea6b8166d9610fce`。
- **未完成**：本机 `adb devices` 为空（手机当前未连到笔记本），vc48 尚未装机、真机点同步核验未做；vc47 也仍处未装机状态。待手机连上后装 vc48 一次即可（旧包 vc47 的旧地址同样能同步到当天数据，只是不会自动跟随后续日更）。

## 2026-12-15 机会推荐 v1（versionCode 47 · run 10 / batch 56 · hash c6a4a6125845 · schema 21）

> 定时任务「每日机会推荐」首轮跑在 12-15。上游「每日复盘自动更新」写的是另一个 App，本库当日无新增，故先自行补齐上游再跑（不拿旧数据充当日结论）。

- 上游补齐（全部真实抓取，失败项如实记）：
  - 行情 `ingest/market/pull.py --date 2026-12-15`：个股 **5,583**、宽基 **8**、龙虎榜 **83**；个股双源冲突 0，指数冲突 2（已记 DQ）；市值 5,583 只齐全。
  - 研报 `collect_eastmoney.py --begin/--end 2026-12-15`：接口 52 篇全保留，入库 52 篇（reports 1,001 → **1,053**），覆盖 14 只股票、预测 42 行。
  - 概念关联 `associate_concepts.py --only-pending`：新增 92 条，`report_concepts` 399 条，抽 5 条回查 title 片段 0 不符。
- 前置自检（readiness）7/7 通过：quotes/index 当日、研报 0 天、资料 0 天、事件 5 天（容忍 7）、bar_cache 落后 1 天（容忍 1）。
- 流水线 `run_daily.py --date 2026-12-15`：市场状态**震荡 · 风险高**、广度 0.40（涨 2,145 / 跌 3,260）、成交额 **13,604.2 亿**；趋势 6 条；**推荐 2**（合百集团 000417.SZ 74.6、学大教育 000526.SZ 70.8，置信度均 0.85）、观察 15、风险 12、淘汰 102；证据 78（A 级 14 / B 级 64）；`rec_tracking` 新增 1,000 行。
- 发布：hash **`c6a4a6125845`**，docs `9wfP5AInpz`、47 片全回填、kernel `gDUPe23cRL`（6,704,311 B gz）、离线包 `BeuNwlMUJN`（16.23 MB）；precheck 48/48 → finalize → postcheck 48/48（reports_active 1,053）。
- 前端：`DEFAULT_SYNC` → `gDUPe23cRL`、`DEFAULT_OFFLINE` → `BeuNwlMUJN`，versionCode 47（versionName 仍 9.10.261215，数据日更只递增 versionCode）。APK `https://aka.doubaocdn.com/s/UMavm8uzvs`（255,107 B）。
- 校验：单测 test_v96 24 / test_v3_params 16 / test_v3_boundaries 18 / test_backtest_v2 15 全 OK；verify_v95 21/21、verify_v910_trend 13/13、verify_v99_sync_url 9/9。
- 新增 `android/verify/verify_live_rec.py`（线上真实同步核验）：干净环境从 `DEFAULT_SYNC` 同步到 `c6a4a6125845`、资料 31 / 研报 1,053、机会页显示「2026-12-15 收盘 · 2 推荐 · 15 观察 · 12 风险」、可点开合百集团详情，**9/9**。
- **未完成**：手机 USB 本轮中途断开（`adb devices` 空），vc47 未装机；真机那一跳待重新连上后补 `adb install -r` + 点开推荐条目截图。
- 已知短板（非新增）：研报仅标题级、股息率 0/5,583 为空、行业三级缺失、bar_cache 落后 1 个交易日（20 日涨幅/回撤/波动率按 12-14 计算，当日成交额/换手/估值用 12-15 快照），均已写进日报第八节。

## v9.10.261215 · 趋势卡片可点开（versionCode 46 · 数据日不变 · schema 21）

> 修 bug，不动数据：hash 仍 `425204b347b5`，未重导、未重发 kernel/docs/分片。

- **现象**：机会页「今日重点产业趋势」六行全部点不开（`recTrendsSection` 的 `row({...})` 没传 `onClick`，行是纯 `div`，没有箭头也没有响应）。
- **修复**：趋势行加 `onClick → push({type:'recTrend', id})`（老包无 id 时按 `i<下标>` 兜底）；新增 `DETAILS.recTrend` 详情页：趋势概况（证据条数 / 来源构成 / 影响路径 / 持续性 / 统计窗口 / 证据类型）+ 关联概念（可继续下钻概念详情）+ 概念的库内数据（成分股 / 关联研报 / 资料提及 / 库内事件）+ 口径说明（证据条数不是上涨概率）。概念不在本机时显式写「本机尚未加载该概念」且不可点，不静默失败。
- 新增回归 `android/verify/verify_v910_trend.py`（用 fixtures_rec 小夹具，免下全量包）：趋势行可点 / 进详情 / 字段齐全 / 下钻概念 / 返回后可再点，**13/13**。
- 回归：verify_v95 21/21、verify_rec_v97 56/56、verify_publish_v96 45/45、verify_v99_sync_url 9/9。
- APK vc46：255,107 B，`https://aka.doubaocdn.com/s/aQLfeRMVAb`。
- 真机核验（PLJ110）：装 vc46 后版本 9.10.261215、数据 `425204b347b5` 不变、趋势 6 条；`input tap` 点「具身智能」→ 进趋势详情（63 条证据 / 券商研报 60 篇+快讯 2 条+事件 1 条 / 近 17 天 / 券商研报、产业快讯、库内事件 / 概念 61 成分 3 只 / 研报 54 篇 / 资料 16 条 / 事件 1 条）；再点关联概念行 → 概念详情「具身智能」，下钻通。

## v9.9.261215 · 三处缺陷修复（versionCode 45 · 数据日不变 2026-12-14/15 · schema 21）

> 只修 bug，不动数据：hash 仍 `425204b347b5`，未重导、未重发 kernel/docs/分片。

- **换版后不同步**：根因是启动迁移靠 `LEGACY_SYNC` 白名单，近期 kernel 漏加即沿用旧地址（手机上停在 vc42 的 `3wavOUvmA5`）。改为「未手工改过（无 `syncUrlCustom`）且存的地址 ≠ `DEFAULT_SYNC` 且不在 `LEGACY_SYNC` → 切到 `DEFAULT_SYNC`」，同步弹窗提交时写 `syncUrlCustom` 并持久化；`LEGACY_SYNC` 补 8 条历史地址。
- **同步弹窗「用时」异常**：上一轮报的 1797300089 秒是我用 CDP 直调 `runSync()` 绕过 `startSync()`、`Sync.t0` 仍为 0 所致，非用户路径 bug；已加 `Sync.t0 || Date.now()` 兜底，直调也不会溢出。
- **`tools/backup.sh` 导出报 `duplicate column name: expire_at`**：`tools/stockdb.py` 的 `cmd_export` 无条件 `init_db`，schema.sql 含 `ALTER TABLE`，对已有库重复执行即冲突。改为先查 `sqlite_master`，仅空库建表。`bash tools/backup.sh /tmp/bk_test 1` 通过（integrity ok）。
- 新增回归 `android/verify/verify_v99_sync_url.py`：旧内置地址自动跟随 / 自定义地址保留 / 填回内置地址清标记 / 重载仍指向当前包，9/9。
- 回归：verify_v95 21/21、verify_rec_v97 56/56、verify_publish_v96 45/45（期望值改 9.9.261215）。
- APK vc45：253,863 B，`https://aka.doubaocdn.com/s/18QqSpIajb`。
- 真机核验（PLJ110）：写入旧地址 `xhdxIS7maI` 后重启，自动变 `bmZnOtD0uY`；走 UI `startSync` 同步完成「用时 30 秒」、数据版本 `425204b347b5`、47 片全在；`Sync.t0=0` 直调 `runSync` 用时 1 秒（不再溢出）。

## v9.8.261214 · 12/14 复盘 + 12/15 盘前入库（versionCode 44 · 数据日 2026-12-14/15 · schema 21）

- 两篇同批入库，逐篇独立 notes 行：nid=**30**（复盘，22,117 字符，fp `6255bd17c92cae196e3a`）、nid=**31**（12/15 盘前，29,500 字符，fp `86b71e8a8d4b462a30c3`）；sources sid 8392/8393。
- 摘录 **140 + 228 = 368 段**，`content[start:end]==text` 自校验 0 失败；实体 股票 183/285、概念 35/58，代码与 cid 全部存在。
- 类型：`复盘`（首个该类型）/ `盘前纪要`；均 `rumor` + `confidence 0.5` + `pending`；未写 `stock_concepts`、未碰 `rec_*`。
- 构建脚本：`ingest/build_2026-12-14_15_two.py`（支持逐篇 date，口径未变）。
- 发布：hash **`425204b347b5`**，kernel `bmZnOtD0uY`（6,694,126 B gz）、docs `RvLe6VbKSn`、离线包 `QcySpwIE3a`（16.20 MB）；precheck 48/48 → finalize → postcheck 48/48（reports_active 1,001）。
- APK vc44：253,371 B，sha256 `7a4813bc1847…`。
- 校验：test_v96 / test_v3_params / test_v3_boundaries / test_backtest_v2 全 OK；verify_rec_v97 56/56、verify_v95 21/21、verify_publish_v96 45/45。
- 测试维护：`verify_publish_v96.py` 最新四篇资料期望改为 31/30/29/28，标题断言改为更稳的「盘前热点事件」；`verify_v95.py` 的 DEFAULT_SYNC 期望值改为 `bmZnOtD0uY`。

## v9.8.261214 · 12/14 盘前资料入库（versionCode 43 · 数据日 2026-12-14 · schema 21）

> 用户上传《盘前热点事件》（2026-12-14）全文入库，只做资料层，不动推荐结论。

- 原文 48,935 字符逐字入库，fingerprint `c11c58baf3b89ba387d5`（库内无重复）；nid=**29**、sources sid=8391。
- 摘录 **314 段**，`content[start:end]==text` 自校验 0 失败；实体 股票 **425** / 概念 **55**（`note_stocks` 425、`note_concepts` 55，代码与 cid 全部存在）。
- 类型 `盘前纪要` · `rumor` · `confidence 0.5` · `pending`；未写 `stock_concepts`、未进 `rec_*`，v1 推荐结论与评分一字未动。
- 构建脚本：`ingest/build_2026-12-14_panqian.py`（口径沿用 12-12 那版，未改阈值）。
- 发布：hash **`215e64d1441b`**，kernel `UMthVs0oZK`（6,692,724 B gz）、docs `SMKG2x50f2`、离线包 `xhdxIS7maI`（16.09 MB）；precheck 48/48 → finalize → postcheck 48/48（reports_active 1,001）。
- APK vc43：253,363 B，sha256 `bca43b559ae4…`，`https://aka.doubaocdn.com/s/4d3VcHuNjp`。
- 校验：test_v96 24/24、test_v3_params 16/16、test_v3_boundaries 18/18、test_backtest_v2 15/15、verify_rec_v97 56/56、verify_v95 21/21、verify_publish_v96 45/45。
- 测试维护（非放宽标准）：`verify_publish_v96.py` 的「最新四篇资料 id」更新为 29/28/27/26、标题子串改为「盘前热点事件与研报观点汇总」；`verify_v95.py` 的 DEFAULT_SYNC 期望值更新为 `UMthVs0oZK`。

## v9.8.261214 · 每日机会推荐首轮实跑（2026-12-14 · versionCode 42 · 数据日 2026-12-14 v1 · schema 21）

> 定时任务「每日机会推荐」首轮实跑。上游未就绪时先补齐了三样数据，再跑流水线、发布、装机。

- 行情：`ingest/market/pull.py --date 2026-12-14`，个股 5,583 条、宽基指数 8 条、龙虎榜 72 条；主源 5,583 / 副源 4,625 交叉一致，冲突 0。
- 研报：`collect_eastmoney.py` 取 12-11~12-14 共 195 篇，`ingest_reports.py` 入库后 reports 1,001 篇（active 1,001）。
- 日线缓存：`bar_cache` 全量重建 5,968 条；同花顺 last.js 对 1,265 只滞后，其中 159 只用年度文件补、1,102 只用当日已双源核验的 quotes_daily 补（收盘价与 pct_chg 反推的前收做连续性校验，0 例不匹配）；仍余 4 只为停牌。
- 流水线：`run_daily.py --date 2026-12-14` → run_id 9 / batch 50，推荐 2（合百集团 74.6、学大教育 70.7）、观察 15、风险 12、淘汰 95，证据 75 条；跟踪新增 1,000 行（累计 2,090）。
- 发布：hash `268f3e7ac903`，kernel `3wavOUvmA5`、docs `W4O1uuBXil`、离线包 `bFLneelsVF`；precheck 48/48 → finalize → postcheck 48/48（reports_active 1,001）。
- 校验：test_v96 24/24、test_v3_params 16/16、test_v3_boundaries 18/18、backtest_v2 15/15、verify_rec_v97 56/56、verify_publish_v96 45/45、verify_v95 21/21。
- 测试维护（非放宽标准）：`verify_publish_v96.py` 的「0 条证据」断言原为子串匹配，会被「20 条证据 / 10 条证据」误判，改为带边界正则；`verify_v95.py` 的 DEFAULT_SYNC 期望值从上一轮 kernel 更新为 `3wavOUvmA5`。

## v9.7.261213 · 四批交付（2026-12-13 · versionCode 39 · 数据日 2026-12-11 v7 · schema 18）

> 按《未完成事项解决方案与实施建议》四批推进：P0 可靠性 → P1 原始层 → P1/P2 评分与跟踪 → P2 产品与质量。
> 本轮新增**统一迁移入口**、行情五态、原始资料层、A/B/C 权重实验、DQ 逐项台账、板块趋势观察区、股息率自算。

### 一、P0 可靠性

- **统一迁移入口** `tools/db_migrate.py`（DatabaseMigrationRunner）+ 唯一版本定义 `db/schema/manifest.json`：
  空库从 0 依次建 v14 基线（71 表 / 101 索引 / 12 触发器，由 schema14 备份 dump）→ v15（阶段三 7 步）
  → v16（行情五态）→ v17（原始层 13 列）→ v18（DQ 台账 + 股息表）。旧库只跑缺失版本，每步幂等。
  迁移前自动备份、失败整版本回滚 + 从备份恢复 + 台账记 failed（退出码 3），日志双写
  `schema_migrations` 与 `logs/migrate_*.log`。`opportunity/db.py::migrate()` 已改为**只调这个入口**，
  不再自己加列/自己改 schema_version（旧「两条建库路径」已消除）。
- **Android 共用同一套定义**：`manifest.json` 原样同步为 `android/app/src/main/assets/schema_manifest.json`，
  `db_migrate.py verify-manifest` 做语义一致校验；导出包带 `rec.meta.db_schema_version` 与
  `db_schema_manifest_hash`，App 在「批次信息」里展示（当前 v18 / `f8ba3263a468`）。
- 验收（`phase3b/tests/test_migration_runner.py`，14/14）：空库 9 张新表齐备且结构与主库逐项一致（82 表/131 索引/15 触发器）；
  14→15 用真实有数据备份升级、逐表行数零丢失；重复执行 0 改动；人为坏 SQL → exit 3、版本不前进、改动回滚、库可恢复。
- **行情字段级质量**（schema 16）：`quote_quality`（date/code/field 粒度）+ `quotes_daily` 五列
  （quality_status / quality_fields_json / verified_source_id / verified_at / quality_note）+ `quote_quality_watch`。
  五态 single_source / verified / conflict / missing / stale；容差按字段（价 0.1%、量额 0.5%、换手 1%、涨跌幅 0.2pp）；
  **单源永不标 verified**、同 publisher/镜像域名不算第二源、冲突不取平均（两值都留）。
  实测 2026-12-11：5,583 只 × 6 字段 = 33,498 行，单源 33,493、缺失 5、verified **0**（第二源确实没有），观察 1/5 日。
- **单源行情的评分边界**：新增 `config/quality.json`（不进 scoring.json，避免改权重口径）——关键字段单源时
  置信度 −0.02 并打 `quote_single_source` flag；v7 批次 13 条个股 0.75→0.73，**状态无一变化**（证明只降置信度不改结论）。

### 二、P1 原始资料层（schema 17）

- `raw_items` 补齐 13 列：source_name/source_type/source_url/published_at/content_hash/raw_content/content_type/
  parse_status/parse_error/dedup_key/related_stock_codes/related_industry/topic_tags；`dedup_key` 唯一索引；
  `trg_raw_items_no_overwrite` 触发器——**原文只增不改**，任何「用清洗结果覆盖原文」的 UPDATE 会被 SQLite 拒绝。
- 写入器 `ingest/raw/store.py`（采集结束自动调用，也可 CLI 回填）：成功即写、解析失败也留原文并记原因、
  `content_hash`/`dedup_key` 去重、`batch_id` 外键指向 `batches`。本轮回填政策 1,119 / 公告 143 / 研报 28 = **1,290 条**，
  重跑 1,290 条全部 skipped（去重生效）。研报 kind 映射为 CHECK 允许的 `research_note`（source_type 仍记 report）。
- 单测 4/4：去重、原文不可覆盖、解析失败留痕、追溯字段齐全。

### 三、P1/P2 评分与跟踪

- **权重原样导出**（`config/experiments/weights_A_baseline.json`）：industry_trend 0.26 / policy_catalyst 0.16 /
  company_linkage 0.22 / price_volume 0.14 / capital_attention 0.08 / valuation_risk 0.14（合计 1.00）。
  正式配置**未改动**，`weights_status` 仍「待用户确认」。
- **B/C 实验配置**（`config/experiments/scoring_B.json` / `scoring_C.json`，`experiment:true`，未生效）+ 回测
  `tools/opportunity/backtest.py`：同一区间（2026-04-01~2026-10-31，财务最早披露日之后）、同一股票池（5,798 只）、
  同一 as-of 截止规则，8 个调仓期 × 30 只 = 240 笔。结果：A 命中 37.5% / 均收益 −4.33% / 超额 −7.49% / IC 0.0015 / MDD −51.2%；
  B 37.1% / −4.23% / −7.03% / IC −0.049 / MDD −49.0%；C 35.0% / −6.27% / −10.05% / IC 0.029 / MDD −59.0%。
  **结论：差异在噪声内、且只有单一市场阶段与 8 期样本，不构成替换正式权重的依据**；估值分位/行业趋势/政策催化
  无历史快照，未参与（回测里写明，不用近似结果冒充六维结论）。
- **边界测试** `tools/opportunity/tests/test_v3_boundaries.py`（18/18）：反向证据 0/1/4 达上限/5 超上限；
  证据年龄 21 天/恰好 30 天/31 天/71 天（>2 倍窗口才按缺失）；连续下跌 1/2/3 日与 −4.9%/−5.0%/−5.1%
  （严格 >5% 才判候选）；来源 0/1/2、有无 A/B、板块行业级证据有无。**未改 v3 语义，只证实现与规则一致**。
- **跟踪快照与口径**：`rec_tracking` 5 周期 + `bench_code/bench_ret/excess_ret`；`rec_review` 按周期聚合（本轮 30 行，
  v6/v7 均「未到期 28 条」，不因未到期判定模块失效）。停牌/缺行情记「缺行情」，除权用后复权价，涨跌停不剔除只标注。

### 四、P2 质量治理与产品呈现（schema 18）

- **DQ 逐项台账** `dq_findings`：finding_id（area+描述指纹）/表字段/影响行数/首末发现/描述/影响结论/级别/根因/
  处理方案/责任模块/验收标准/状态。本轮 26 条明细落 **20 条台账**（11 WARN + 9 INFO；BLOCK 0），
  默认状态「接受风险」并写明解释，不以 WARN=0 为目标。
- **板块趋势观察区**：正式门槛不动（仍只认政策级行业证据，板块推荐 0 条）；新增独立观察区，用**真实申万行业指数**
  展示近 5/20 日涨幅与成分股 5 日上涨占比（155 个行业，导出前 12），标题固定「板块趋势观察（观察项，不构成正式推荐）」，
  成交变化因申万指数源无 amount 字段留空（不估算）。
- **股息率独立计算**（`dividend_events` / `dividend_ttm` + `tools/fin_supp/dividend.py`）：只计 12 个月内**已实施**
  现金分红（税前、每股口径），送转/拆并股/特别分红在 note 说明，不完整 `complete=0` 且 yield 必须 NULL。
  现状：库内 0 条已实施分红事件 → 覆盖 0/5,585 → 全部 NULL，不纳入评分。
- **App 展示**：批次信息新增「数据结构 v18（manifest hash）」「数据新鲜度（行情截至/截止时间/落地状态）」
  「行情质量（单源/双源/冲突/缺失/过期 + 观察 N/5 日）」「与上一版差异（同一天 v6→v7 条目与评分版本，跨版本不比分数）」。

### 五、本轮发布与验收

- 导出 `hash 6c7e037adcff` → 上传 48 文件 → `precheck 48/48` → `finalize` 回填 **`fa2163e35840`** → 上传 kernel →
  `postcheck`（线上 48/48、reports_active=806）。
- kernel `https://aka.doubaocdn.com/s/2LPkUl8Ygu`、离线包 `https://aka.doubaocdn.com/s/mq2W34p2uF`（15.87 MB）、
  docs `https://aka.doubaocdn.com/s/OijgYNoSFw`。
- APK：`发财数据助手_v9.7.261213.apk`，versionCode **39**，250,075 字节，
  sha256 `c664fe44518d8a6fff2fbc51800e3eccf43fe01cd8b1c844d669049b56b55f74`。
- 回归：`test_v96` 24/24、`test_v3_params` 16/16、`test_v3_boundaries` 18/18、raw 4/4、quality 6/6、
  migration 14/14、`verify_rec_v97` 56/56、`verify_publish_v96` **45/45**、`phase3b/verify.py post` 全过（含 foreign_key_check）。
- DQ：**BLOCK 0 · WARN 11 · 26 条**（新增行情质量 WARN 与股息率 INFO）。

### 六、仍未完成 / 未核验

1. `quotes_daily.verified` 仍 0：第二独立行情源未接入；观察窗口 1/5 日，需连续 5 个交易日才能形成判断。
2. `raw_items` 正文未抓：政策/研报只采到标题+链接（parse_status=raw_only），正文抓取待扩展；原文层已能承接。
3. 权重实验仅 8 期、单一市场阶段，且估值/行业/催化无历史快照 → 不能据此改正式权重（B/C 保持 experiment）。
4. 股息率覆盖 0%：缺已实施分红事件源；表与算法就绪，补齐数据即可算。
5. `raw_items` 批次外键曾用文本导致 1,290 条 FK 违规，已改为 batches 行并修复（数据已 clean）。
6. v7 首跑维度分行缺失（只有 counter_penalty），已补 157 行并修 `write_items` 后续自动写维度行。

## v9.7.261213 · 阶段三（2026-12-13 · 版本 9.7.261213 / versionCode 38 · 数据日 2026-12-11 v6）

> 本轮是「阶段三实施计划 v2.1」B0→B6 的落地批次：库结构升 schema 15、三个 P0 修完、四项参数升 v3，
> 并**首次把 v6 批次导出发布**（此前 App 仍显示 v5）。数据包 kernel hash `1fab591cbbef`。

### 一、库结构 schema 14 → 15（80 表）

- 迁移包 `phase3b/`（`01_rec_extend` 54 条 / `02_new_tables` 13 / `03_raw_layer` 16 / `06_relations` 15 /
  `04_backfill` 15 / `05_triggers` 6 / `07_meta` 4 / `99_rollback` 89），在副本跑通
  baseline→apply→verify→rollback→verify（回滚后表/列/索引/触发器与基线逐项一致）后才动主库。
- 主库两侧热备份：迁移前 `backup/stock-20261213-105935-pre-p3b-migrate.db`（schema 14，
  sha256 `7564103b1257…`）、迁移后 `backup/stock-20261213-112500-post-p3b-migrate.db`（schema 15，
  sha256 `605ce4f7f33e…`）、v3 批次后 `backup/stock-20261213-132000-post-v3.db`（sha256 `b80cd0c9b8fc…`）。
- 新增表：`rec_review`（复盘汇总）、`rec_tracking` 扩展列、`index_history`（行业/宽基指数历史，本轮落 960 行）、
  `raw_items`（原始采集层，本轮仍 0 行，等真实采集）、`rec_factors` 维度行口径修正。
- `rec_items` 加 `industry_code`/`industry_level`；`industries.code` 建唯一索引 `ux_industries_code`（不重建表，
  避免牵动 `stock_industries.iid`/`rec_items.industry_id`/`user_watchlist.industry_id`）。

### 二、三个 P0

1. **P0-1 快照裁剪不再整表清除**：`ingest/market/pull.py` 的 `DELETE FROM index_daily WHERE date<>?`
   改为 `trim_snapshot()` 按代码分段删（`SQLITE_MAX_VARS=900` 分块），并加 `PROTECT_INDEX_HISTORY`
   守卫——申万 `801%.SI` / 同花顺 `881%.THS` 计数前后必须相等，否则整事务 ROLLBACK 抛错。
   四场景验收（`phase3b/p0_1_trim_check.py`）：同日删 0、次日只删 7 行宽基（20,287→20,280）、
   空 codes 删 0、误传 `801081.SI` 触发保护并回滚（报错含「受保护的历史行数从 20280 变成 20150」）。
2. **P0-2 板块外键改 industry_code + 文案纠错**：不再靠 `industries.id`，按 `code`（801054/801081）解析；
   16 条 sector 回填 0 歧义，重建模拟（id 全 +500）验证 code 解析 16/16、id 解析 0/16。
   `build.py` 三处「合成指数」改为「行业指数 {index_code}」，`synthetic_index` 置 False 并记
   `index_code/index_source`；`ingest.write_items` 增写 stock_code/concept_id/industry_id/industry_code/
   industry_level/grade/horizon_days/score_version。
3. **P0-3 追踪四道门**：`tools/opportunity/tracking.py` 重写——同日重算幂等（终态「兑现/未兑现/失效」不改写，
   只有「未到期/缺行情」可升级）、个股走 `bar_cache(qfq)→quotes_daily`、板块走真实申万指数
   （`industry_code→industry_index_map→index_daily`）、`persist_index_history()` 落 `index_history`、
   基准先读库后退内存、`bench_code/bench_ret/excess_ret` 入行、`HORIZONS=(1,5,10,20,60)`。

### 三、四项参数 v3（scoring_version v2 → v3，config_hash `6cc3198bc803` → `1718253dcb9b`）

- `counter_penalty`：每条 A/B 级反向证据 −3.0（封顶 −12.0）；置信度 −0.04（封顶 −0.16，下限 0.20）；C/D 只记不计。
- `multi_source_gate`：≥2 个独立来源且 ≥1 个 A/B 级；**板块另需 `scope=industry` 证据 ≥1 条**
  （`sector_direct_evidence.kinds` 维持只认政策，未放宽）。
- `stale_decay`：证据超窗口后线性衰减到 0.5，超 1 倍窗口按缺失计。
- `logic_broken`：跌破 5% 或连续 3 日下跌才判逻辑失效候选（不再一根阴线就判死）。
- 其余 `dimensions`/`bands`/`gates`/`confidence`/`data_windows` 与 v2 逐字节相同；`weights_status` 仍为
  「待用户确认」——本轮确认的是**参数口径**，不是权重。旧配置归档 `backup/scoring_v2_20261213.json`。

### 四、板块推荐位长期为空的判定口径（用户已确认接受，门槛不调整）

- 门槛：`multi_source_gate.sector_direct_evidence.kinds=[policy]`——只认行业级直接证据（政策/规划类）。
- v6 实测：15 个板块条目，行业级证据命中 **0 条**；7 个板块仅有成分股归属证据（`scope=constituent`）、
  8 个板块无任何支持证据。因此板块推荐 **0 条**，且历史上也不会因为放宽门槛而变化。
- 如实写明、不凑数：**不放宽门槛、不用成分股等权证据、不用合成指数**（`research.sector_price_stats()`
  调用即抛 RuntimeError，已退役）。页面在机会页新增「板块推荐位（0 条）」组与结论卡一行，
  写明「门槛只认行业级直接证据（政策命中 0 条）· N 个板块仅有成分股归属证据 · M 个无支持证据」；
  统一 DQ 同步输出 `WARN [板块口径]` 一条，附证据 SQL。落地字段：`docs.rec.meta.sector_gate`。

### 五、B2/B3/B4 数据侧

- **B2 来源回填**：`index_daily.source_id` 20,280 行全部补齐（申万 20,150 / 同花顺 130）、
  `company_business.source_id` 42,542 行补齐；`bar_cache.bars_as_of` 0 空值。
  `quotes_daily.verified` 仍为 0——无第二可核验源（新浪 403、腾讯 WAF、东财 push2 被拦），
  DQ 已明示「单源未交叉核验」，不伪造成已核验。
- **B3 复盘**：新增 `tools/opportunity/review.py`，按 `周期 × 品种` 聚合 `rec_tracking` 写 `rec_review`
  （UNIQUE(run_id,horizon_days)，幂等 upsert），本轮为 6 个批次 × 5 周期共 30 行；v6 五周期均为
  「走满 0 条、未到期 28 条」，conclusion 如实写「不做任何推断」。
- **B4 计分**：`rec_factors` 维度行 + `counter_penalty` 行（17 条合计 −57.0）已可复算，
  `verify.py --stage post` 的 factors_recompute 全过；多源门槛与反方计分在主库生效。

### 六、发布与验收（本轮）

- 五步链路全走：`export_mobile`（hash `d4c02db1dc5c`，docs 4.96 MB / 47 片 / 研报 806）→ 上传 48 文件 →
  `precheck 48/48` → `finalize`（回填后 hash **`1fab591cbbef`**）→ 上传 kernel → `postcheck`
  （`线上文件 48/48`、`reports_active=806`）。
- kernel `https://aka.doubaocdn.com/s/iWLUvwfbHC`；离线全量包 `https://aka.doubaocdn.com/s/pFNZfbOa3m`（15.80 MB）。
- 回归：`test_v96` 24/24、`test_v3_params` 16/16、`verify_rec_v97` 56/56、`verify_publish_v96` **43/43**
  （新增「板块推荐位为空的原因写在页面上」两条断言）。
- 统一 DQ：**BLOCK 0 · WARN 10 · 24 条 findings**（板块口径 WARN 已含在内）。
- APK：`发财数据助手_v9.7.261213.apk`，versionCode **38**，versionName 9.7.261213，
  247,962 字节，sha256 `120ee22389038332e12cd13e5e63cc176311a91a1ca242e34f50bdc2b7b422fd`。
- 构建环境备注：Android Gradle Plugin 需 JDK 17，本机原只有 JDK 11，已装 Temurin 17.0.21.1 到
  `tools_jdk/` 后 `gradle --offline assembleDebug` 成功。

### 七、仍未完成 / 未核验

- `quotes_daily.verified=0`（缺第二行情源）；`raw_items` 0 行（原始层写入路径已就绪，等真实采集）。
- 5 个周期均无走满数据（T+5 最早 2026-12-18、T+20 2027-01-08、T+60 2027-03-05），胜率/超额/IC 仍为空。
- `confidence` 下限 0.20 目前只对有反向证据的条目生效；过期衰减本批 0 触发（无超期数据）。
- 新装 App 若需 9 张新表的 DDL，必须跑 `phase3b/sql/02_new_tables.sql`（`opportunity/db.py` 只补了列）。

## v9.7.261213（2026-12-13 发布 · 数据日 2026-12-11 v5 · 数据补充版）

- **评分口径 v2（scoring_version v1-draft → v2，config_hash 255caa0eae14 → 6cc3198bc803）**：
  `industry_trend.sub` 4→7 项、`valuation_risk.sub` 4→7 项、`valuation_risk.sub_concept` 3→4 项；
  新增子指标时原有权重按同比例缩小，缺新数据的条目维度分与旧版一致，但**跨版本总分不可直接比较**。
  `run_daily.py` 新增口径守卫：config_hash 变了而 scoring_version 没变直接硬失败，禁止静默改分。
- **估值清洗**：`quotes_daily` 加 `pe_ttm_raw`（原值永不覆盖）+ `pe_flag`；亏损 1727 只 pe_ttm 置 NULL、
  PE>300 共 209 只标 outlier 不参与分位、ok 3647 只。`dividend_yield` 维持全空（无权威 TTM 源，见下）。
- **财务六指标**：`financials` 入库 133,273 行 / 5,583 只，6 指标 × 4 报告期；公告日晚于数据截止日 0 条；
  fingerprint 唯一。评分只取 `disclose_date ≤ 数据截止日` 的最新一期（防未来函数）。
- **主营构成**：`company_business` 42,542 行 / 4,546 只（81.40%），主营 37,999 + 经营范围 4,543。
  东财 MBI_RATIO 逾界源值原样保留、不裁剪（该列不参与评分）。
- **行业分类重建为申万两级（口径 3 · B 方案）**：`industries` 31 个一级 + 124 个二级、无三级；
  父级判定用申万官方 `component_stocks` 成分集包含关系（124/124 包含率 1.000，个股 L1 归属与其 L2 父级
  5,202 一致 / 0 冲突），非前缀推断、未臆造。`stock_industries` 以二级为叶子重建 5,202 条
  （申万 2021 分类未覆盖北交所 358 只 + 其余 23 只，按市场 BJ=358 / SZ=12 / SH=11）；
  东财旧 128 节点与 5,583 条映射完整保留在 `industries_legacy_em` / `stock_industries_legacy_em`。
- **行业板块改用真实行业指数（口径 2）**：接入申万宏源研究官方行业指数日线（155 个节点全覆盖，
  `index_daily` 新增 20,150 行、末根 2026-12-11）。成分股等权**合成**指数 `sector_price_stats()` 已退役为
  硬失败，任何调用直接抛错，合成口径不得再进入推荐结果。
- **行业公告证据收紧**：只认实质性公告（增持/回购/中标/重大合同/收购/获批等），
  担保进展/变更会计师/董事会决议等例行公告不再充当支持证据；行业 `announcement_hits` 为 0 记缺失而非 0 分。
- **ROE 负净资产守卫**：同期归母净利润 ≤ 0 时 ROE 一律记 0 分——净资产为负会让 ROE 变成很大的正数
  （日海智能 2025FY 480%、兴源环境 1,007%，两者净利润均为负），按面值打满等于把资不抵债当成好公司。
- **口径 1 股息率**：放宽到非东财源后仍无「权威 + 全量 + 当前 TTM」的源，维持留空不估算。
  实测排除：同花顺 F10「税前分红率」（单期分红÷除权日收盘价，非 TTM）、雪球「股息率(TTM)」（EO_Bot JS 挑战，
  覆盖率未核验）、巨潮/新浪/腾讯/乐咕/网易/中证/沪深交易所/申万 swsindex（详见 `audit_rec/R1_股息率源实测.md`）。
- **统一 DQ**：`tools/fin_supp/dq_unified.py` 一次跑出跨表一致性/覆盖率/异常值/口径自校验，
  本轮 **BLOCK 0 · WARN 10 · 共 24 条**（JSON：`audit_rec/DQ_unified_20261211.json`）。
- **机会推荐结果**：推荐 3（概念 0 / 板块 2 / 个股 1）· 观察 15 · 风险 12；
  板块推荐 小金属 73.5（801054.SI）、半导体 71.7（801081.SI），均由真实行业指数驱动。
- 版本 9.7.261213 / versionCode 37；包 hash `47e1f4393bfb`；APK sha256 前 12 位 `80a960acd9f7`。

## v9.7.261211（2026-12-12 发布 · 数据日 2026-12-11 v4）

功能位 6 → 7：机会推荐页重构 + 一轮「数据来源 / 计算逻辑 / 数据质量」审计后的修正。
`versionName 9.6.261211 → 9.7.261211`、`versionCode 35 → 36`、数据 hash `2c19e3c7f2bb`
（kernel `Wpg7V0oY1j`、docs `76hSUVdCml`、离线包 `mDh1EFsLvZ`、APK `JPd0IFXZ53`）。

### 一、机会页版式（用户三条明确要求 + 两处折叠）

| 要求 | 落地 |
| --- | --- |
| 删掉页面最顶部「评分不是上涨概率…」免责声明 | 顶部 banner 删除；原文移入页面最底部「批次信息与免责声明」折叠区 |
| 批次信息挪到最底部、默认折叠 | `recBatchInfoGroup` 沉底，摘要行 `v4 · v1-draft · 待用户确认` |
| 市场环境位置不变、默认折叠 | 原位 `fold`，摘要 `震荡 · 风险高 · 2026-12-11 收盘`，点开才渲染正文 |
| 数据质量报告默认折叠 | 同上，摘要 `2026-12-11 收盘 · 缺口 4 项` |
| 页面顺序 | 结论卡 → 市场环境 → 产业趋势 → 推荐 → 观察 → 风险 → 数据质量 → 历史跟踪 → 批次信息 |

折叠只切 DOM、不整页重绘（滚动位置不跳）；展开状态存 `State.settings.recFold`。空的推荐节不再连排三块空态。

### 二、审计后改的数据口径（三份报告见 audit_rec/）

1. **推荐门槛不再被「缺反方证据」一刀切**（P0）：`gates()` 去掉 `require_counter_evidence` 硬门，缺反方证据改为
   `review_status=pending` 软标记 → 本批 83.2/77.1/71.9 三条不再被误杀，`待确认` 徽标提示人工复核。
2. **评分窗口与文案对齐**：`report_coverage` / `report_density` 改用 30 天研报表（原先共用 90 天却写「近 30 天」），
   研报覆盖加 `role='primary_coverage'` 过滤。
3. **财报同比按财年对齐**：`score_revision` 不再把跨年 EPS 阶梯当上调。
4. **ST 涨跌停 5% 阈值**：`research.py` 涨跌停统计按 5% 计入 ST，涨停 61→67、跌停 11→14。
5. **市场环境给出触发依据**：`state_note` / `risk_note`（震荡来自沪深300 20 日、风险高来自跌停数）。
6. **数据质量报告重构成可核对的字段**：数据截止 / 行情时效 / 覆盖样本 / 资料新鲜度 / 覆盖范围 / 证据可信度 /
   单节上限 / 缺口与异常 / 按上限截断 / 维度缺失范围 / 未核验项 / 已知限制；另加「采集源最新一条」三行
   （政策最新 2026-12-02 滞后 9 天、公告与快讯为当日口径）——原先「超限截断 12 条」不可复现的说法已删除。
7. **证据链补留痕**：快讯/库内事件参与打分的一并写进证据链（原先只有研报/政策/公告有），概念词去重
   （不再出现「人形机器人、人形机器人」），主营构成/经营范围按实际命中位置分别表述。
8. **采集探活记录改为合并写**：同日二次采集（公司概况）不再覆盖第一阶段的 probe/collect_log。
9. **同步包只下发最新批次条目**：同日多次生成会出现 v1/v2 叠在页面上（26 条变 52 条），现按日取最新版本，
   证据/跟踪同步只下发该批。

### 三、验证

`android/verify/verify_rec_v97.py` 56/56 · `verify_publish_v96.py`（打线上 kernel）41/41 ·
`tools/opportunity/tests/test_v96.py` 24/24 · `publish_package.py precheck/postcheck` 48/48。



版本号规则（用户约定）：

- 功能更新：第一位 +1（v1.1.261208）
- bug 修复：第二位 +1（v0.2.261208）
- 数据库更新：第三位改为当前日期（v0.1.261208）
- 日期位为 `yymmdd`，26 表示 2026 年（12 月 8 日 → 261208）

## v9.4.261211（2026-12-11）

bug 位 3 → 4：概念页 40 个概念「0 只成分」的根因修复（数据为主，附带一处文案口径修正）。
`versionName 9.3.261211 → 9.4.261211`、`versionCode 27 → 28`。纯数据更新不改功能。

### 一、根因（三类，均已用 SQL + 原文核对）

1. **12-08 研报批次只抽了概念、没抽成分**：concepts.source_id 12–25 共 42 个概念，其中 37 个成分为 0，
   而原文里明确点名了个股（例：`ingest/raw/7321.txt`「12月电子布迎新一轮提价…推荐【中国巨石】建议关注【国际复材】、【中材科技】、【宏和科技】」，概念 56「电子布」当时 0 条）。
2. **12-11 的 F10 补抓解析器只认 `td.gnName`**，「新兴概念 / 其他概念」两组整组丢弃（`td.gnStockList` / `tag="其他概念-xxx"`），
   id 446–522 等 60 余个板块成分只剩 1–3 只（例：元器件 board_code=300417 实为 61 只，库里只有 2 只）。
3. **沪股通 / 深股通 / 融资融券三个整板 12-09 抓取失败**，ext.stock_count=0；同花顺对未登录访问只开放每板块前 5 页（50 只），翻页即 302 → /account/login。

### 二、修复动作（全部可回溯：batches 28–31 + changelog + stock_concept_history 9203 条）

| # | 动作 | 结果 |
| --- | --- | --- |
| 1 | 同花顺板块页整板重抓（≤5 页即完整的 44 个板块） | +953 条 |
| 2 | 同花顺 F10 概念题材页反向重抓（三组解析，2127 只股票） | +684 条 |
| 3 | 东财沪深港通/两融标的名单（含有效期过滤） | 沪股通 1651、深股通 1895、融资融券 3896，共 +7442 |
| 4 | 研报/纪要正文点名个股抽取（42 个概念，basis 逐条 grep 原文校验） | +124 条（20 个概念），evidence=rumor / 0.5 |
| 5 | 重复概念合并（引用迁移 + 别名 + 可回溯删除） | 液冷→液冷服务器、MLCC→MLCC概念、固态锂电池→固态电池、后量子加密→PQC，概念 509→505 |
| 6 | 无成分概念的处置（不编造） | 16 个纯技术/政策主题（TPU、HBM、CXL、东南亚数据中心、算力出口管制…）标「关联不足」，并挂 16 条相关概念供跳转 |
| 7 | ext.stock_count 与实际成分对齐 | 136 个概念 |

关联总量 **63,530 → 72,718 条（+9,188）**；成分为 0 的概念 **40 → 16**。

### 三、口径与文案

- 概念列表：成分数为 0 的概念不再显示「0 只」，改为「关联不足」（用户口径：不可信就不填充、宁可标关联不足）。
- 新增成分证据等级：同花顺板块页 / F10 / 东财名单 = `fact`、confidence 0.8；研报正文点名 = `rumor`、0.5，basis 为原文逐字片段。
- 4 条合并只迁移引用、不覆盖目标板块的 ext（clid / board_code / leaders 原样保留）。

### 四、验证与产物

- `verify_v94.py`（VM Chromium 390×844，真 IndexedDB + 真全量包）：**13/13 通过**，`hash df4be0c8ec31`，
  47 片全部落盘，概念 505，无 console error。抽检：电子布 4 只、MLCC概念 39 只、元器件 42 只、东南亚数据中心「关联不足」。
- 产物：APK `发财数据助手_v9.4.261211.apk`（230,930 B）`https://aka.doubaocdn.com/s/MPRgjf9K5w`；
  kernel `https://aka.doubaocdn.com/s/yPTeDvZG5S`；docs `https://aka.doubaocdn.com/s/gJUnG9weLK`；
  离线全量包 `https://aka.doubaocdn.com/s/oDjBVRvrRj`；47 片 URL `sync/mobile/urls_1211_v94.json`。

### 五、已知缺口（未填充，如实记录）

- 13 个板块（轨道交通 80/141、中医药 74/141、医保目录 73/131、抗癌 53/81、体外诊断 41/71 等）成分仍不完整：
  同花顺匿名访问只给前 5 页，F10 反向抓取在中途被限流（403）。续跑脚本 `/tmp/ths_full2.py`（断点续抓，幂等补数）。
- 317 个同花顺 F10 概念名不在库内（工业机器人、电力改革、磷酸铁锂…），本轮**未新增概念**，只记日志。
- 审计另记：383 个同花顺概念无 definition、quotes_daily 仅单日快照、industries 空表等（`/tmp/audit_d.md`）。

## v9.3.261211（2026-12-11）

功能位 2 → 3：概念内容改为随同步全量落地（取消「点开概念才下载」）、核心股去掉 `#n` 序号、个股行情与基本面卡片改为紧凑网格。
`versionName 9.2.261211 → 9.3.261211`、`versionCode 26 → 27`。

### 一、概念内容随同步一次落地（用户口径：一个库、一个入口、一次更新）

- 同步流程新增 `syncAllShards()`：kernel 校验 → docs 下载 → 提交生效版本 → 47 片概念内容 4 路并发全部下载并逐片落盘（`shard7:<sid>`）。
  进度分四段：主包 2–55%、正文包 55–82%、概念内容 86–98%、写入 84%（提交在概念内容之前，失败也不破坏已提交版本）。
- 幂等守卫改为「三件齐备才算最新」：同 hash **且** docs 同版本 **且** 47 片缓存齐 才跳过；缺片会重跑一次补齐。
- 提交后先 `clearShardCache()` 再全量下载，彻底消除「换了数据版本还读上一版入选理由」的隐患（之前 `clearShardCache` 从未被调用）。
- 文案：同步结果弹层「概念分片 47 个，点开时按需下载」→「概念内容 47 片已全部下载到本机」；概念页兜底文案同步改写。
- 单次同步流量从 ≈3.3MB 增加到 ≈7.4MB（gz），换来打开任意概念 0 请求。

### 二、概念详情不再显示 `#n`

- 「趋势核心」分组标题改为「趋势核心 · 10 只（按区间涨幅排序）」，行标题只留「名称 + 代码」。
- 个股页顶部「核心 #1 / #2 / #3」徽标改为「核心」，排名改在「行情可核」弹层的「排名 · 第 N 名」。

### 三、行情与基本面卡片收紧

- 新增 `.fact-grid`（两列）/`.fact-grid.three`（三列）紧凑网格，替代原来一行一值的 `infoRow` 长条。
- 基本面：代码/市场/行业/上市日期/状态/所属概念 六格，去掉与标题重复的「名称」；简介最多三行。高度由 ≈300px 降到 166px。
- 行情：开/高/低、成交量、成交额、总市值、流通市值、股息率、PB 共九格三列，高度由约 4 行 300px 降到 168px。

### 验证

- `verify_v93.py`（VM，Chromium 390×844）：一次强制同步 47 片请求全命中，`shardsOk 47 / failed 0`，`links 63530`；「趋势核心 · 10 只（按区间涨幅排序）」且行标题无 `#`；`.fact-grid` 6 格 / `.fact-grid.three` 9 格，无 console error。
- 真机 PLJ110：v9.3.261211（27）安装启动正常，消费电子概念详情、利通电子个股页截图核对通过。

## v9.2.261211（2026-12-11）

功能位 8 → 9、bug 位 1 → 2（**用户指定合并发一版**：核心标记换规则 + 删离线缓存开关 + 单一入口 + 三条 UI 改动一起出包，
不分两次发版）。`versionName 8.1.261211 → 9.2.261211`、`versionCode 25 → 26`。

### 一、核心标记换规则：`trend_top`（允许回溯历史区间）

旧口径只认「当前区间」，12 月初全市场普遍跌破 MA20，20 个概念全部 `gain_below_20`、0 核心，已废弃。
新口径按用户 2026-12-11 第二次定稿写死，脚本 `tools/core_rule.py` 整篇重写（v1 留档 `tools/core_rule_v1.py.bak`）：

- 「一次上涨区间」= 从 `close ≥ MA20` 的起点（前一日 `close < MA20`）到下一个 `close < MA20` 的前一日的一段 maximal run；
  区间涨幅 `close_end/close_start - 1 > 20%` 才合格。
- 优先「仍在进行中且合格」的区间（`end` = 最新交易日）；当前区间不合格或处于跌破状态则**向前回溯**，取最近一个合格区间，
  回溯上限 3 年，找不到记 `none_no_rally_3y`。
- **排名窗口 = 区间 start~end**（不是 start~今天）；档位按有效成分股数：>100 取前 10、50<n≤100 取前 5、n≤50 取前 3。
- 剔除：区间终点缺 `close_end`（停牌不外推）、覆盖 < 80%、OHLC 自相矛盾或单日 |涨跌| > 50%；ST 不剔除。
  复权优先前复权 `/01/`，回退不复权时用东财 `RPT_SHAREBONUS_DET` 判除权，命中标 `adj_needed` 剔除。
- 落库新增 `concepts.rally_start/rally_end/rally_gain/rally_days/rally_active/rally_ended_days_ago/rally_ma20_ok/core_computed_at`
  与 `stock_concepts.core_rank/core_rule/rally_gain/rally_start/rally_end/adj_needed/rally_p0/rally_p1`（`rally_p0/p1` = 区间起止收盘价，
  给 App「行情可核」用，不联网可核）。旧 `strength='核心'`（同花顺龙头 1,193 + Hi189 纪要 11）**一条不动**，降级为次标签 `ths_leader`。
- 11 条 Hi189 纪要（`source_id=12`，rumor/0.5）只做「纪要观点」次标签，**不进核心计数、不进 `core_rank`**。
- 本轮全量：`387` 个有板块指数的概念参与计算，`trend_top` 354 个，核心 2,384 条
  （进行中 0 / 历史 354 / 无 155），与旧「同花顺龙头」重合 113 条。
  明细与剔除统计见 `ingest/raw/core/2026-12-11/REPORT.md`。

### 二、删掉「离线缓存全部概念」开关，改为默认全量落盘

判定为错误设计（用户原话：本来该默认全缓存）。整行 UI、弹层、`settings.offlineAll`、`enforceLru()`、`V7.LRU_MAX`、
`lruTouch` 淘汰、`preloadShards` 的 3 片上限全部删除；启动后后台 3 并发补齐**全部 47 片**，失败重试、不阻塞首屏；
旧 `offlineAll=false` 一律按 true 处理并在 boot 时 `delete` 该字段。设置页「概念分片缓存 5/47」行同时删除。

### 三、一个数据库、一个更新入口

- 数据全在 `db/stock.db`，导出只产**一个版本 / 一个 hash**（kernel 去 hash + docs + 47 片整体计算）；
  `meta.counts` 补齐 `links / events / batch_date / snapshot / trend_concepts / trend_core_rows`。
- 设置页数据组只留**「数据同步」一个入口**（版本 / 时间 / 计数 + 一个同步按钮），删掉并列的「导入数据文件」行；
  本地文件导入降级为同步弹层里的次要动作「改用本地文件导入」，并写明「一个版本覆盖全部内容，不需要第二个入口」。

### 四、三条 UI 改动

1. **关于页「库内概览」默认折叠 + 新增「数据库占用」**：折叠态只有一行「库内概览 / 点击展开：计数与本地占用」，
   状态记 `settings.aboutCollapsed`；展开后是计数网格 + 「数据库占用」行：
   `X.XX MB（主库 a · 分片 b · 其他 c）`，取数用 `navigator.storage.estimate()` 拿总量、再逐键累加已落盘
   `k7/d7/shard7:*` 得主库与分片，算不出的项显示「—」，**不编数字**；行内「重新计算」按需重算，不每次进页面全量扫。
2. **股票页指数区移到搜索框下面**：顺序改成 标题 → 搜索框 → 指数区 → 市场筛选 → 排序 → 列表。
   默认只显示 **上证指数 + 深证成指** 两格（按名字匹配，缺则按原顺序补，**不凑格**），其余折叠；
   折叠行右侧「展开全部 N 个」，展开后 2 列网格，再点「收起」；状态记 `settings.idxExpanded`；折叠态高度 85px（≤ 100px）。
3. **个股详情 tab 条吸顶**：滚动容器是 `#detailPane .scroll` 而非 `body`，`position: sticky` 在带 transform 的
   `.pane-detail` 里会失效，改成 JS 量高（`pinSegbar`）贴在导航栏下沿：`top = 面板顶 + 导航栏高`，同步 left/width，
   下方插入等高 `.seg-spacer` 占位；未固定时复位；切 tab 无跳动、无双吸顶；深色模式吸顶条有背景 + 细分隔线（`backdrop-filter`）。

### 五、补数（同花顺 `gnStockList` 漏失）

`tools/ths_crawl2.py` 修 `parse()`（原只认 `<td class="gnName">`，漏了 `<td  class="gnStockList">`），
抓库内 0–2 概念股 294 只，成功 289（002936 / 300984 / 301088 / 605166 / 688129 页面明确无内容）。
`tools/ths_ingest_supp.py` 写库：新增关联 164 条（10 条补进既有概念、77 条落到 77 个新建概念）、
新建概念 77 个（板块码 30xxxx，**无板块指数 → `core_rule='none'`，永不参与 trend_top**）、
新增独立来源 289 条；`UNIQUE(code,cid)` + `INSERT OR IGNORE`，未覆盖既有 63,366 条。
结果：概念 432 → **509**，有效关联 63,366 → **63,530**，平均每股概念数 11.35 → 11.38。

### 六、验收

`android/verify/verify_v92.py`（真 Chromium + 真 IndexedDB + 真全量包，412×915 dsf=2），结果见 `report_v92.json`，
截图在 `android/verify/shots_v92/`：设置页、库内概览展开（含数据库占用）、同步弹层、概念详情趋势核心、行情可核弹层、
股票页指数折叠 2 格 / 展开 8 格、个股 tab 吸顶（顶部 / 中部 / 底部 / 深色）。

## v8.1.261211（2026-12-11）

功能更新（第一位 +1）：**取消独立「行情」页，指数概览并入「股票」页顶部**。
`versionName 7.1.261211 → 8.1.261211`、`versionCode 24 → 25`；**数据侧未动**（DB 未改，hash 仍 `38bcbed69456`，
kernel / docs / 离线包 / 47 片 URL 全部沿用 v7.1 定稿，只重新打包了 APK）。

### 一、行情页整块删除（不留死代码）

- 底部导航去掉「行情」Tab：`TABS` 里 `{ id: 'market', label: '行情', icon: 'market' }` 删除，
  图标表 `I.market` 一并删除。现在是 **5 个 Tab：概念 / 股票 / 资料 / 搜索 / 设置**。
- 整块 `VIEWS.market`（指数概览 + 全市场涨跌家数 + 当日龙虎榜列表，共 2319 字符）删除，
  不是 `display:none` 隐藏；视图函数、路由入口、tab 监听、相关 CSS 全部清掉。
- 删后静态检查：`VIEWS.market` / `id: 'market'` / `label: '行情'` / `market: '<svg` 残留均为 0；
  `node --check` 通过；与 v7.1 基线逐标识符比对，**没有新增孤儿函数**（`yiText` / `moneyText` /
  `lhbOfCode` / `lhbSheet` 仍被个股详情页使用，保留）。
- 回归脚本同步改造：`verify_v62.py` T12 由 `go('market')` 改为校验股票页指数区；
  `verify_realpkg.py` 由「行情页渲染」改为 5 项（导航 5 Tab / 指数区第一分组且条数=包内条数 /
  指数区高度 ≤ 首屏 1/3 / 指数弹层 / 折叠落盘），总数 9 → 13。

### 二、指数概览移到股票页顶部

- 新增 `indexStrip()`：股票页 `content` 的**第一个子元素**，标题「指数 · 2026-12-10」，
  右上「折叠 / 展开」按钮；展开时两列卡片（`.idx-grid` / `.idx-cell`），名称一行不截断、
  点位与涨跌幅第二行两端对齐。
- 新增 `indexSheet(x)`：点卡片走弹层（`sheet({plain:true, submitLabel:'关闭', hideCancel:true})`，
  宿主 `#sheetHost`），展示日期 / 代码 / 开高低 / 收盘 / 涨跌幅 / 成交量（手）/ 成交额（元→亿），**不新开页面**（`State.stack` 仍为 0）。
- **按实际条数渲染**：无指数数据时 `indexStrip()` 返回 `null`，整块不出现、不留空档；
  有几条渲染几条，不凑格、不补空格。
- 可折叠且**状态记住**：折叠写 `State.settings.idxCollapsed` → `Store.set('settings', …)`，重载后保持。
- 首屏占比：展开 285px / 首屏 915px（限 305px）；折叠后只剩 26px 组标题。
  搜索框、市场筛选、排序、股票列表全部在指数区下方。

### 三、个股详情页行情块不动

收盘 / 涨跌幅 / 换手率 / PE(TTM) + 开高低 / 成交量·成交额 / 总市值·流通市值 / 股息率·PB 保持原样（per-stock）。
浦发银行 600000.SH 实测：10.27 / -0.48% / 0.17% / 6.61，561,570 手 / 5.77 亿，3420.51 亿 / 3420.51 亿，股息率「—」。

### 四、验收

- `verify_v81.py`（新建，V1~V10 + 无脚本/控制台错误）**12/12**；
  `verify_v62.py` **17/17**、`verify_realpkg.py` **13/13**、`verify_ttl.py` **12/12**。
- 首屏耗时 `perf_stocks.py`（同真包同视口各 12 轮）：v7.1 基线 median 18.3ms / p90 19.5ms / 2502 节点
  → v8.1 median 18.6ms / p90 19.5ms / 2542 节点，**未劣化**（+0.3ms，+40 节点）。
- 截图：`android/verify/shots_v81/{stocks_expanded,stocks_collapsed,index_sheet,stock_detail,tabbar,dark}.png`。
- APK：`发财数据助手_v8.1.261211.apk`（224,930 B，MD5 `082269800628f9272e7359b2a96a235a`，
  versionCode 25，debug 签名与 6.2/7.1 同一证书，`apksigner verify` 通过）→ `https://aka.doubaocdn.com/s/4PzkWMWpIf`。
- 回归报告：`docs/v8.1_回归报告.md`；截图：`android/verify/shots_v81/`。

### 五、口径说明（与任务描述不一致的两处事实）

- 任务写「4 个 Tab 变 3 个：概念/股票/资料/设置」，实际去掉「行情」后是 **5 个 Tab**
  （`TABS` 里原本还有「搜索」）。按「按现有顺序去一」执行，只删行情。
- 任务写「指数数据只有 7 条（创业板指因双源 1.04% 差异被拦）」，实际 `index_daily` 与包内均为
  **8 条且全 verified=1**：创业板指 399006.SZ 已以「搜狐 + 深交所」一致对入库（source_id 5622，
  腾讯为离群源写入 `conflicts` id=7 `three_way_outlier`）。因此指数区按实际条数渲染为 8 格（两列 4 行），不存在空格。

## v7.1.261211（2026-12-11）

功能更新（第一位 +1）：**UI 精简 + 关于页免责声明**。
`versionName 6.2.261210 → 7.1.261211`、`versionCode 21 → 22`（21 已被 6.2 占用，同号会导致覆盖安装失败）；
数据包重建（hash `9ec5dc2e005d → 0f7057062541`，指数 8 条含创业板指、研报 806 篇）。

### 一、搜索页

- **删掉「快速入口」整组**（按概念查股票 / 按股票查全部信息 / 按事件与时间查历史）：行数据、组标题与各自的 onClick
  一起删除，没有 `display:none` 死代码；无历史时改显「暂无最近搜索」占位，三种状态都不留空档。
- **最近搜索最多 9 条**：`pushRecent()` 去重、新词置顶、`slice(0, 9)`，写回存储；组标题显示条数。
- **一键清空**：组标题右侧「清空」→ 二次确认「确认清空全部搜索记录？」→ 内存数组与内存引用一起清掉、写回 `[]`、
  立即回空态并 toast。`askConfirm()` 是新加的通用二次确认（返回 Promise，取消/关闭都算 false）。

### 二、小字清理（31 处）

判据：不写这行用户会不会用错？不会就删。逐屏结果与保留清单见 `docs/v7.1_UI精简清单.md`。
删的是副标题（搜索/设置/资料）、设置页底部 banner、分片缓存与离线缓存的两段解释、同步弹层的「兜底方案」、
「直接下载并导入」说明、网络自检说明、14 处空态引导话术、时效提醒的排序说明。
保留的是时效 7 天移除说明、导入/同步完整性提示、待核验「—」说明、龙虎榜空态说明、错误提示、免责声明。

### 三、关于页免责声明

设置 → 关于 新增「免责声明」分组（四句）：公开渠道来源 / 仅供参考不构成投资建议 / 以原始来源为准 /
侵权联系邮箱 **475441788@qq.com** 删除。邮箱是真 `mailto:` 链接；`MainActivity.shouldOverrideUrlLoading`
由「只放行 http/https」改为「http/https + mailto」，其余 scheme 仍拦截，`android_asset` 继续交给 WebView。

### 四、验收

- `verify_v62.py` 17/17 通过（T7b/T7c 在内）。
- 截图：`android/verify/shots_v71/{search_empty,search_recent9,search_clear_confirm,about}.png`；
  逐屏巡检 `android/verify/shots_sweep.py` → `shots_v71/sweep/`（空卡片 0、页面尾部无异常）。
- `verify_realpkg.py` 9/9（真包 hash `349e9dfd70be`，指数 8 / 龙虎榜 71 / 研报 806，浦发 10.27 · 3420.51 亿）。
- APK：`https://aka.doubaocdn.com/s/PB2kXXQA3r`（224,682 B，MD5 `7d2894f9df756cef535cb8000407287b`，versionCode 24）。
- 数据包：kernel `https://aka.doubaocdn.com/s/srHdQg4uJG`、docs `https://aka.doubaocdn.com/s/SPjvfsd83d`、
  离线包 `https://aka.doubaocdn.com/s/fRYh2cKj13`，47 片全量重传（`sync/mobile/urls_1211_v71.json`），hash `38bcbed69456`。

### 五、随包发布的研报结构化（同批）

- `report_forecasts` **423 行全部 `metric_status='partial'`**：`eps`（元/股）+ `pe` 来自东财接口
  `predictThisYear|NextYear|NextTwoYear`，`revenue/net_profit` 为 null（接口不给），
  `locators` 指向接口字段；`fiscal_year` 按发布年当年/次年/第三年标 `2026E/2027E/2028E`。
- 143 篇有主覆盖代码的研报补了 `summary_ai`（智能体归纳，界面标「AI 摘要」）、`org_facts`（原文事实）、`evidence`（定位）。
- PDF 正文精抽试点 30 篇**未写库**：各券商表格版式差异大，行对齐会把当期实绩当预测，宁缺不错；
  人工核对 4 篇（太平洋/国信/华安/中邮）接口 EPS·PE 与 PDF 表一致。
- 导出侧新增两条清洗：`summary_ai` 剥掉原文带出的 `">` 残渣；`ai_inference` 为空占位（`{}`/`[]`）时不带出，
  详情页不再出现空的「推断（非原文）」块。

## v6.2.261210（2026-12-10）

功能更新（第一位 +1）：**接上「每日研报 + 每日行情快照」两条数据链，并把审查报告里的 P1/P2 缺陷修完**。
`versionCode 20 → 21`，数据包重建（hash `b6f414ce5031 → 9ec5dc2e005d`）。

### 一、审查报告的修复（P1）

- **启动回放本地改动**：`boot()` 在 `setData` 后调用 `replayLocalOps()`，`mergeDocs()` 末尾再回放一次（幂等），
  boot 前没同步出去的 delete / verify / 编辑不再凭空消失。
- **op 分派**：`applyOp` 按 `op.op` 真正分派 `applyDelete / applyVerify / upsertReport / …`（表白名单 `OP_TABLES`），
  未知表、未知 op、记录不存在都**明确失败**；删除会清关联，不留空壳。
- **手动导入原子化 + 预览**：`scanImportPackage` 只校验不落盘 → 预览弹层（新增/更新/重复/涉及股票概念/待复核）
  → `applySnapshotPackage` 才写；ops 包整套校验（代码格式、URL 协议、表名、库内是否存在、批内 id 唯一），
  一条不合格则整包拒绝；写入失败回滚。
- **同步事务（staging）**：下载 → `validateKernel/validateDocs` → 暂存 → 应用 → 提交（docs → kernel → active 指针），
  kernel 写失败会删掉刚写的新 docs 防止错配；失败 `stageClear + reloadFromDisk` 回滚，横幅/toast/结果弹层三处报原因。
- **同 hash 判据**：`sameHashState` 增加 `docsReadyLocal()`（d7 存在 + 能解压 + 与 kernel 计数一致），
  同 hash 但正文包缺失时不再误报「已是最新」。
- **本地存储**：localStorage 回退通道用 `__sdb_bytes__` + base64 包装（原来 `JSON.stringify(Uint8Array)` 变对象，
  gzip 数据读不回），超过 1.5M 字符明确失败提示。
- **原生**：`fetchToFile` 写 `.part` + 64MB 上限 + `Content-Length` 比对 + gzip 截断检测 + rename 原子化；
  probe 端口按 scheme/显式端口；`openUrl` 仅放行 http/https；release 缺 keystore 时回退 debug 并打印警告。

### 二、P2

- 时间统一 UTC 存储（`nowStr` 带 `Z`）+ 北京时间展示（Intl），读 v6.1 无 `Z` 老记录按 UTC 解释不偏移；纯日期原样返回。
- `row()` 动态值进 `innerHTML` 前消毒（只放行 span/mark/i/b/em/strong/br/small 且只留 class）。
- 删除 `fetchText` 末尾不可达分支；设置页拆开 `lastMasterSyncAt / lastDocsAt / lastReportImportAt`；
  `sheet()` 支持 async 提交（await 期间禁用按钮）与 `onCancel`（供导入预览用）。

### 三、研报链路（schema v9，随 docs 下发）

- reports 增 `published_at/collected_at/report_type/analysts/rating_from/target_price_from/key_points/risks/
  currency/access_level/parse_status/source_type/content_hash/status`；`report_stocks` 增 `role/evidence`，
  `report_concepts` 增 `role`；新表 `report_forecasts`、`report_revisions`。迁移脚本 `tools/migrate_reports_v9.py`（可重入）。
- 研报**不进 kernel**，改为随 **docs** 包下发（`reports / report_stocks / report_concepts / report_forecasts /
  report_revisions`），kernel.meta.counts 增加 `reports / reports_active / report_stocks / …`；
  `write_packages()` 先算 docs 文本、写 `kernel.meta.docs_size`（UTF-16 码元 = JS String.length）再算 hash。
- 个股页「机构观点」只放 `role=primary`，「相关提及」放 `material`；详情页展示分析师、报告类型、评级与目标价变化、
  发布/采集时间、全文范围、解析状态、内容指纹、核心逻辑、风险、盈利预测表；撤回篇标「已撤回」且不再出现在默认列表。

### 四、每日行情快照 + 龙虎榜（schema v10/v11）

- 新表 `index_daily / quotes_daily / lhb / crawler_runs`；`quotes_daily` 另有 `total_mv / float_mv / mv_source`
  （市值单位元，腾讯 `v[44]/v[45]` 亿元 ×1e8），`crawler_runs` 有 `deleted`（覆盖式写入删掉的旧交易日行数）。
- 采集套件 `ingest/market/`：`pull.py --date/--only/--dry-run` + 每源一个 adapter（`tencent_quotes`、`sohu_quotes`、
  `tencent_index`、`sohu_index`、`eastmoney_lhb`）+ `validate.py`（交叉校验）+ `crawler_runs` 运行日志。
- **本版口径**：行情/指数/龙虎榜是快照，库里只留**最新一个交易日**，每日整体覆盖；研报照常留历史。
- 本版实际数据（2026-12-10）：`quotes_daily` **5,582** 条（verified=1 共 4,925）、`index_daily` **7** 条、
  `lhb` **71** 条；市值非空 5,582 条（`mv_source=tencent`），`dividend_yield` 全部 NULL（无权威源）。
- App：新增「行情」页（指数、涨跌家数、当日龙虎榜）+ 个股「当日行情块」（收盘/涨跌幅/换手/PE + 开高低/量额/
  总市值·流通市值/股息率·PB）+「龙虎榜 · N 次」弹层（买/卖前五营业部，null 显示「该席位明细未获取」、[] 显示「源头确认为空」）。

### 五、包体与校验

- kernel 1.02 MB / 158.9 KB gz；docs **3.37 MB / 1.13 MB gz**（其中 market 段 710 KB raw / **222.5 KB gz**，
  5,582 只 × 14 字段列式）；分片 47 个 21.59 MB raw / 7.65 MB gz；离线全量包 **8.97 MB**。
- hash `9ec5dc2e005d`；`kernel.meta.docs_size = 2165708`；`docs.market.meta.quote_date = 2026-12-10`。
- 验收：`android/verify/verify_v62.py` **15/15**（含市值字段、快照覆盖两项新增）、
  `android/verify/verify_realpkg.py` **9/9**（真包 5,582/7/71 全渲染）、`verify_ttl.py` **12/12**（v6.1 回归）。

### 六、失败与不采信（实测留证）

- 新浪 `hq.sinajs.cn` 带 Referer 仍 403；同花顺 `basic.10jqka.com.cn` 与板块 ajax 403；BaoStock 错误码 10001011（黑名单）；
  `push2/push2his.eastmoney.com` 限流/空响应（efinance 的行情、K线、营业部明细全落在这两个域，因此不可用）。
- 创业板指 `399006.SZ` 成交额：腾讯 3,968.84 亿 vs 搜狐 401.02 亿，相对差 1.04% > 1% 阈值 → **整条不入库**，
  已写 `conflicts`（open），故本轮 `index_daily` 只有 7 条。
- 个股 657 条为单源（`verified=0`）：北交所 357 只（搜狐无北交所）+ 搜狐 3 个批次 HTTP 500 未取到；
  龙虎榜 71 条均为单源（东财 datacenter 唯一可用源）。

## v6.1.261210（2026-12-10）

功能更新（第一位 +1）：**时效资料做成一等功能**——避雷针这类只在几天内有效的资料，发布 **7 天**后自动过期，
过期条目从内存与 IndexedDB 里**真正剔除**（不是隐藏），同步再导入同一份包也不会复活；解禁条目按事件日排序并
显示「还剩 N 天 / 今日解禁 / 已解禁」。同时把 12/10 用户上传的两张图（A股避雷针、研选研报）按条目入库。
`versionCode 19 → 20`，数据包重建（hash `57912c7003d4 → b6f414ce5031`）。

### 一、数据：+2 篇资料、+37 段摘录、+19 条时效条目

- **notes 21 → 23**（均在 2026-12-10）：
  - note 22 `2026/12/10 A股避雷针（解禁/风险监控/严重异动）`：证据级别 `rumor`、confidence `0.4`、摘要标「【AI 摘要·未核验】」，
    `expire_at = 2026-12-17T00:00:00+08:00`（发布日 +7 天）；来源 `用户上传 / 未标注 / 可信度 C / url 留空 / locator=attachment_1796908535_0`。
    正文 1 146 字、19 段摘录（一条一段，表格两列以「：」连接，不拆断句）；命中 16 只股票、5 个概念。
  - note 23 `2026/12/10 研选·研报数据（昇腾950DT落地/A股中国铀业）`：confidence `0.5`、永久资料（`expire_at` 为 NULL）；
    正文 1 793 字、18 段摘录；命中 5 只股票、3 个概念。图上两处「一手拼课QQ群 1019669897」广告水印已剔除，不进正文、不进摘录。
- **excerpts 2 748 → 2 785**（+37），偏移逐条自校验；**老 2 748 条一条未动**（sha256 `ca8d401bc4b490fe` 与入库前一致）。
- **alerts 新增 19 条**：解禁 5 / 风险监控 8 / 严重异动 6。每条的 `expire_at` 与 `event_date` **分开存**：
  解禁事件日 2026-12-10（百奥赛图 45.28% / 145.7 亿、沈阳机床 14.37% / 21.8 亿）与 2026-12-14（丰茂股份 65.55% / 20.9 亿、
  永达股份 52.50% / 14.0 亿、宁科生物 32.54% / 13.5 亿），风险与异动事件日均为 2026-12-10；全部条目失效时间 2026-12-17 00:00。
- 代码核对：图内 21 个代码全部在库且名称一致（沿用「股票名按库内现名保留」口径，如 `信安世纪 → ST信安 688201.SH`）；
  图二「相关公司：章平股份 -1.54%」库内无对应标的（仅 002378 章源钨业），按宁缺毋滥**未映射**，只保留文字。
- **links 63 352 + 自建 14 不变**；sources 31 → 32。

### 二、时效模型（本版重点）

- `notes` 增列 `expire_at`（ISO 时间，可空；空 = 永久资料）；新表 `alerts(id, note_id, kind, level, code, name, label,
  detail, event_date, expire_at, source_id, fingerprint, created_at)`，`kind ∈ {解禁, 风险监控, 严重异动}`、`level ∈ {高, 中, 低}`，
  唯一键 `(note_id, kind, code, event_date)`，`fingerprint` 全局唯一。三个索引：note / event / expire。
- 常量 **`ALERT_TTL_DAYS = 7`** 写在 `ingest/build_2026-12-10_yanxuan.py` 与 `tools/export_mobile.py`，随包下发
  `kernel.meta.ttl_days = 7`、`docs.meta.ttl_days = 7`、`docs.meta.alerts = 19`；App 侧 `ttlDays()` 以包内值为准，缺省 7。
- 分级规则（数据侧落库口径，供后续同类资料复用）：
  - 解禁：占比 ≥50% 高 / 25–50% 中 / <25% 低；
  - 风险监控：`*ST` 面值或债务类 高；公司澄清类 中；题材级 中；营收占比极小 低；
  - 严重异动：10 日偏离 ≥90% 高 / 70–90 中。
- 迁移容忍：老包无 `expire_at` / 无 `alerts` → 一律视为永久资料，不提示、不删除。

### 三、App 行为

- **过滤**：列表 / 时间线 / 搜索 / 详情 / 统计里，`now > expire_at` 的 note 与 alert 一律不返回（`isStale()` 单点判据，
  `getNote()`、`timelineOf()`、`mergeDocs()` 全部走它）。
- **剔除**：启动（docs 落地后）、`visibilitychange` 回前台、每次同步收尾各扫一次；命中就从内存删 note / note_stocks /
  note_concepts / excerpts / excerpt_stocks / excerpt_concepts / alerts，重建索引与摘录视图，并**重写 d7**（盘上那份带过期条目的
  副本才算真删掉），toast 一次「N 项时效资料已到期，已移除」。
- **不复活**：`mergeDocs()` 在入内存前就过滤，同步 / 离线包再导入同一份过期数据也进不来。
- **解禁视图**：设置页「时效提醒」→ 按 `kind` 分组，解禁按 `event_date` 升序（12/10 在前、12/14 在后），标题旁标
  「还剩 N 天 / 今日解禁 / 已解禁」；资料详情页内嵌「时效条目」区块，并注明「本资料发布 7 天后自动移除，原文本地不留存」。
- 设置页固定说明一行：`时效资料（避雷针）发布 7 天后自动移除，原文不在本地留存`。

### 四、包体与校验

- kernel 1.02 MB / 159.1 KB gz（hash `b6f414ce5031`、`ttl_days=7`、`counts.alerts=19`）；docs 2.65 MB / 0.93 MB gz；
  47 片 21.59 MB / 7.65 MB gz；offline 8.75 MB；xlsx 13.74 MB（63 352 行）。
- 三条地址：kernel `https://aka.doubaocdn.com/s/qrnT9wEcpZ`、docs `https://aka.doubaocdn.com/s/nNLPu8ShYa`、
  offline `https://aka.doubaocdn.com/s/FLzLueQVHo`。上一版 kernel / offline 地址已进 `LEGACY_SYNC`。
- APK `6.1.261210`（versionCode 20）。

### 五、冲突与进展核对

- 美联储：note 19/21「加息 25bp 落地、2027 中位数加 2 次」vs 本篇「4.00%–4.25%、2027 再加 50bp」→ **同向细化**，只记 changelog。
- NDAA / MATCH：本篇只有外交部反对表态，与 note 18 的立法进度不冲突。
- 电科网安（002268）同时出现在「昨日热点（量子）」与「风险监控 / 严重异动」→ **同一事实的两面**（题材热 + 公司澄清 + 异动），
  两处各自保留来源，不互相覆盖。

## v5.1.261210（2026-12-10）

功能更新（第一位 +1）：关联链瘦身 + 流畅度优化。数据侧升到 schema v7（kernel/docs 分包、删 `ths_index.codes`、
分片列式 v3、hash 覆盖全部产出），App 侧改 gzip 字节存储 + `DecompressionStream` + LRU + 迁移引导，
交互侧做分块渲染与搜索防抖，并修掉 `Sync.phase` 成功分支停在「正在写入本地… 92%」的收尾 bug。
**v5.1 这轮优化本身没有动数据规模与原文**；随后的 12/10 数据日更见下一节。

### 〇、12/10 数据日更（versionCode 19，versionName 仍 5.1.261210）
数据更新不改版本名、只提 versionCode：`18 → 19`。

- **+1 篇资料**：`2026/12/10 (早) 盘前热点事件与昨日复盘`（用户上传纯文本 23 382 字符，`notes` 20 → **21**），
  `source` 走「用户上传 / 未标注 / 可信度 C / **url 留空**（不编造）/ locator=文件名」，判重改用 `notes.fingerprint`
  （内容 sha256 前 20 位 `9303b95152f07c776ade`）。
- **摘录 +154 段**（2 594 → **2 748**），全部逐字照录、偏移自校验 154/154；**老 2 594 条一条未动**
  （导出后逐字段比对：id / nid / seq / char_start / char_end / text 完全一致）。
- 实体：精确名匹配命中 **242 只股票**（334 条提及）、**44 个概念**（137 条提及）；两条代码反查确认的别名
  `万达电影 → 002739.SZ（库内现名 儒意电影）`、`信安世纪 → 688201.SH（库内现名 ST信安）`。
- 与 note 18（12/9 NDAA 立法进展）、note 19（12/9 晚 FOMC 预期）比对：均判为**进展补充**（签字/计划 → 文本公布；
  预期加息 → 落地加息 25bp），**不写 conflicts**，只记 changelog。
- **hash 变化**：`dd28e5e65571 → 57912c7003d4`（docs 与 kernel 都变，47 片内容未变）。
  顺带把导出时间戳改成「库内最新 updated_at」+ gzip `mtime=0`，同一份库重导现在产出**逐字节一致**的包
  （上一版每次重导 hash 都会飘，分片字节也会变）。
- 包体：kernel 1.02 MB / **157.2 KB gz**；docs 2.62 MB / **920.8 KB gz**；47 片 21.59 MB / 7.65 MB gz；
  offline 8.74 MB；xlsx `同花顺概念成分股_2026-12-10.xlsx`。
- 回归：11 个脚本 **290 条断言全绿**（275 回归 + 15 性能）；`verify_priority_v41.py` 的两条时间线断言
  随新资料更新（首条 12/10 早、同日倒序 21→20→19→18→17）。

### 一、数据（schema v7）
- 核心包拆两包：`kernel.json` 1.02 MB raw / **153.3 KB gz**（启动必需）；`docs.json` 2.48 MB raw / **850.9 KB gz**
  （notes 正文 + excerpts + 四张关联表，空闲再解）。旧单包 `core.json` 不再产出并已清除。
- 删 `ths_index.codes`（分片 links 的完整复制）：`ths_index` 842 KB → **33.9 KB**，只留 `{cid,n,shard,core}`。
  App 侧 6 处引用全部改成 core，并在 `docs/storage-optimization.md` 给出引用清单与行为变化
  （分片未加载时，股票页「关联概念」只覆盖 core 龙头概念）。
- 分片 v3 列式：`date` 提到片头 `dates[]`、`basis` 片内去重成 `texts[]`（63 352 行 → 59 622 条唯一）、
  强度存 0/1/2、confidence 存整数百分比、代码去市场后缀（App 用 stocks 补回）。
  47 片 raw 23.2 → **21.59 MB**、gz 7.42 → **7.65 MB**（gzip 未达 6.5 MB 的分解见文档 §5.2：
  basis 单列 UTF-8 20.10 MB、deflate 后 7.21 MB 已是下限）。
- `link_history` 只留 90 天 500 行（字段裁到 App 实际用的 8 个），`changelog` 6 171 → 100 条，`batches` 50 条。
- `meta.hash` 改为对 **kernel(去 hash) + docs + 47 分片** 一起 sha256，只改分片 hash 也会变；
  `inject_shards.py` 回填 URL 后重算重写。本轮 `hash = dd28e5e65571`。
- 摘录偏移按 UTF-16 码元重算并自校验：**2 594 / 2 594** 段 `slice(char_start, char_end)` 与原文完全一致
  （其中 1 842 段做了码点→码元换算）。

### 二、App 存储层
- IDB 改为存 **gzip 后的 Uint8Array**：`k7`（kernel）/`d7`（docs）/`shard7:<sid>`/`lru7`；
  启动用 `DecompressionStream('gzip')`，内核不支持压缩时存原始 JSON 字节，不支持解压时给空态可重同步，不崩。
- 启动顺序：解 kernel → 立即首屏 → `requestIdleCallback` 再解 docs；**取消 `preloadShards()` 全 47 片预载**，
  改成只预热最近打开的 3 个概念（`recentCids`）。
- 分片缓存改 LRU 上限 10 片（约 1.63 MB），超出淘汰最久未用；设置页新增
  「离线缓存全部概念（约 +7.6MB）」开关，默认关，文案写明代价；关闭时点「只保留最近 10 片」立即 `enforceLru()`。
- 迁移：识别无 `k7` 但有旧 `snapshot` 的 v4.1 包 → 先用起来 → 弹一次 onboarding 说明（`v7Notice` 记忆）→
  首次同步整包替换时清掉 `snapshot`、`shard:*`、`shard_cache`，**不动 settings/recent/recentCids/changes 与用户编辑**。
- 幂等守卫：同 hash 直接跳过写入（v7 分片是 LRU，缓存片数不再代表完整性，旧判据会让每次同步都重写）。
- 修 `Sync.phase`：成功分支补 `Sync.phase='同步完成（已就绪）'`、`Sync.progress=1`。

### 三、交互流畅
- 概念/股票详情与概念列表改**分块渲染**：首屏 80 行，`IntersectionObserver`（root=最近的 `.scroll`，
  rootMargin 600px）滚到附近追加 60 行；行元素**懒建**（不再「先建 1471 行再藏」）。
  cid=152 detailPane 节点 3 263 → 1 423，cid=62 3 510 → 1 670。
- 入选理由默认 3 行折叠，点「展开」铺全文（捕获阶段拦截，不触发行跳转；键盘 Enter/Space 同理）。
- 搜索输入 100–120ms 防抖（取 110ms），清空与回车立即生效；已核对搜索**不扫 63k links**
  （概念 432 / 股票 5 585 / 资料 21+35，均为索引查表），故未改检索结构。
- `onViewportResize` 的「只在宽度变化重绘、编辑中不重绘」逻辑保留未动。

### 四、实测（见 `docs/storage-optimization.md` §4）
- 装机占用 11.39 MB（同机 v4.1）／12.82 MB（真机）→ **1.0483 MB**（12/10 数据日更后，多一篇资料 +154 段摘录；
  日更前 0.9996 MB）；打开 12 个概念后 3.16 MB、`shard7:*` 恰 10 键。
- cid=62 `render()` 467 ms → **77.0 ms**；cid=152 598 ms → **108.3 ms**（12/10 终版连跑 5 次中位，
  多轮区间 63.3–84.6 / 87.4–150.6，随机器负载浮动；真机基线 410 / 350）。
- 冷启动到首屏可点 **68–152 ms**（本轮三次 151.6 / 71.3 / 68.3；`__bootMs` 76.4）；
  同 hash 再同步 usage 增量 **0.0000 MB**。
- 数据一致性：links 63 352 + 14 = 63 366、excerpts **2 748**、notes **21**、偏移 2 748/2 748（老 2 594 条逐字段未变）。

### 五、交付
- APK：`dist/发财数据助手_v5.1.261210.apk`，**194 750 B，MD5 `bf14fc65a2e1cc4edef2127d31a54a44`**，versionCode 19 / versionName 5.1.261210，
  下载 `https://aka.doubaocdn.com/s/ifVcWaqeF8`（包内 `assets/www/app.js` MD5 `eb7640c8…` 与工程内文件逐字节一致）。
- kernel `4uhc9d37NY`／docs `c9gs2dD0K2`／offline `SIkTF2uv2Z`（hash `57912c7003d4`）／47 片见 `sync/mobile/urls_1210.json`（内容未变，沿用 12/10 首版链接）。
- 新增 `android/verify/verify_v51_perf.py`（15 项全绿）、`verify_migration_v51.py`（6 项全绿）。
- 回归 10 个脚本全部改到 v7 契约并重跑：**275 条断言 275 通过**（ux 40、sync 31、focus 17、keyboard 18、
  clearbtn 33、guard 16、priority 13、subinput 46、subime 37、chain 24）。
  - 脚本按 v7 改的 3 条断言：①离线包 47 片「全部落盘」→「全部进内存、落盘按 LRU ≤10」；
    ②同步后「47 片预载就绪」→「kernel 就绪 + 不预载（≤3 片）」，分片改由点开概念按需载入并落盘；
    ③同 hash 离线包再导入 → 断言「整包跳过、用量不涨」，真正导入用 `force:true`。
  - guard G6 原「删缓存后同 hash 触发补齐」在 v7 不再成立，改为断言「同 hash 仍跳过 + 冷启动后点开概念按需下载该片」。
- 另修两处真实回归（均由回归脚本抓出，非脚本适配）：
  ①文档级捕获监听原先用 `.basis-toggle`，把股票详情里带 `data-basis-toggle` 的「理由」面板按钮一起拦了；
     现给列表行内联按钮加专属类 **`.basis-inline-toggle`**，监听只认这个类，面板按钮不受影响（`verify_v51_perf.py` S8 复验：折叠 h=57 → 展开后铺全文）。
  ②`ensureShard` 命中本地缓存时漏记 LRU，补 `lruTouch(sid)`，否则常用的片会被当成「久未使用」淘汰。
- 全量验收：11 个脚本 **290 条断言全通过**（10 个回归 275 条 + `verify_v51_perf.py` 15 条；
  `verify_migration_v51.py` 因 `/tmp` 里 v4.1 旧包备份已被清理，本轮跳过、迁移代码未改，上一轮 6/6 绿），
  实测指标见下节。

## v4.1.261209（2026-12-09）

功能更新（第一位 +1）：入库 hi189 2026-12-09 四篇新资料，并把「新资料优先」落到时间线、摘录列表与冲突标记上；v3.8 的导入幂等守卫合并进本版一并发版，不再单独发布 v3.8。

### 一、数据：notes 16 → 20
- 新增 4 篇（date 取页面 JSON-LD 本地日期，url 一律 `https://hi189.com/<id>.html`，不带 `?amp=1`）：
  - 7329 南亚CCL 调研（调研，4159 字，2026-12-09 08:35）
  - 7331 英伟达监管压力升级与美对华芯片管制法案立法进展分析（研报，3103 字，08:38）
  - 7333 2026/12/9 -(早) 机构研究总结和市场消息汇总解读（研报，31726 字，08:48）
  - 7335 2026/12/9 (晚) 机构研究总结和市场消息汇总解读（研报，16907 字，20:34）
- 四篇均 `evidence_level=rumor`（二手汇总/纪要，与既有 16 篇一致）、`confidence=0.5`、`source_name` 沿用 `Hi189（调研）/Hi189（研报）`，`sources` 表同步写入（publisher=Hi189、credibility=C、publish_date=2026-12-09），fingerprint 去重、无重复 url。
- 入库前清掉正文开头的相对时间残留（7331「35 分前」、7335「2 分前」）、重复标题行与页脚「类别:股票期货」。
- 摘录重算（`tools/extract_excerpts.py` 全量重建）：**excerpts 2314 → 2594**（7329 +7、7331 +2、7333 +185、7335 +86）；`excerpt_stocks` 3723 → 4290（涉及股票 1312 → 1415 只）；`excerpt_concepts` 1855 → 2042（概念 156 → 160 个）。
- **老 2314 条一个字节没动**：与入库前快照逐条比对 `(nid, seq, text, char_start, char_end, kind)` 全等；20 篇笔记正文与新入库前一致。

### 二、冲突处理（逐条对撞，不许推测）
- 新 4 篇 vs 老 16 篇，按「同一实体 + 同一字段」比对：概念定义/入选理由（20 个有定义且被新篇提到的概念）、事件结论与时间（全部 35 条 events）、股票所属行业（新旧共有的 291 只）、关键数字口径（份额/产能/价格/出货量/日期/概率）。
- **检出冲突 2 条**（同一字段、两条旧表述分别被同一条新资料覆盖，故按旧表述登记两行），均 `status='resolved'`、`resolution='new_overrides'`：
  1. `note / 13 / MATCH 法案是否随 NDAA 推进`：旧「决定MATCH法案能否成功保留在法案文本中。若保留，然后12月中旬进入两院表决」→ 新「现任参议院银行委员会主席 Scott 已完成最后签字，确定将三项法案纳入 2026 年国防授权法案（NDAA）」（source_b=18）。
  2. `note / 16 / MATCH 法案是否随 NDAA 推进`：旧「MATCH法案延后预期升温」→ 新「2026 年 NDAA 包含三项涉华科技法案，预计 12 月 15-18 日投票」（source_b=18）。
  - value_a / value_b 均为两侧资料原文的逐字连续子串（脚本内 `in content` 断言，任一侧不成立整条不写）。
  - 被覆盖记录同步改口径：note 13 / note 16 的 `summary` 追加「2026-12-09 更新：MATCH 法案已确定纳入 2026 年 NDAA，原口径作废，以 12/9 早…为准」；资料正文 `content` 一律不动（原文不可改写）。`changelog` 两条 `correct/summary` 留 old → new（长文本按 `_logv` 截断 200 字）。
- **无冲突**：20 个概念定义口径全部一致；35 条事件里新篇只重述了 2 条（特斯拉×SpaceX 终止合并、川航 20 架 C919 高原型）且与旧侧同口径；291 只共有股票的 `industry`（国标门类）新资料没有任何反证（新篇讲的是业务线，如覆铜板/铜箔，不是门类归属）。
- **待人工确认（5 项，不改字段、不写 conflicts）**：NDAA 表决时点（旧「7 号前后」/「12 月中旬」 vs 新「12 月 15-18 日」，阶段口径不同）；黄仁勋离任概率（旧为定性「概率越来越大」，新给出 2026 年底 10%-15%、2027Q1 约 30%，旧侧无量化值）；MATCH 维修条款（旧篇未提维修服务，新篇「全面禁止→许可审批」，无法对撞）；英伟达 10-Q（旧篇只说推迟、无天数，新篇「推迟约 5 天至 12 月 9 日」）；中国电信智算超节点（旧「含税报价不高于 257.88 亿元」 vs 新「257 亿元…宝德第一 30% 份额」，报价上限与中标额口径不同）。

### 三、导出
- `export_mobile.py` → `inject_shards.py`（47 片全部回填 URL，缺 0）→ `export_offline_pack.py` → `export_excel.py`。
- 核心包 4.70 MB，`meta.hash = cb9185ba86f9`，`links_own=14 / links_ths=63352 / shards_ready=47 / shards_missing=0`；离线全量包 8.95 MB（1 core + 47 分片）；Excel 13.71 MB、63352 行明细。
- 摘录偏移按 UTF-16 码元口径导出并自校验：**2594 / 2594 段**用 `content.slice(char_start, char_end)` 取回与原文完全一致（100%）。
- 核心包新增 `excerpt_covers`（2 段）：把冲突落到「哪一段摘录被新资料覆盖」，避免整篇资料的所有摘录一起打标。
- `selfcheck.py`（外键检查 0 处异常、关联异常 0 项）、`verify_import_fix.py`（errors 为空，导入后 excerpts=2594 / links=63366 / 缓存 47 片）全绿。

### 四、App 可见变化（克制，不改版式）
- 资料时间线默认只看资料，按发布日期倒序：**首条就是 2026/12/9 晚（7335）**，同日按资料入库顺序倒序（20 → 19 → 18 → 17）；事件/研报切 chip 查看。
- 实体（股票/概念）页摘录列表按所属资料日期倒序，最新资料那几条排最前；同一篇资料内仍按段序。
- 被新资料覆盖过的那段摘录加中性灰描边小字「已由 2026/12/9 研报更新」，点一下跳到覆盖它的新资料（7331）；没有冲突的摘录不加任何标记；界面继续禁用 emoji。
- 导入幂等守卫随本版生效：同 hash 再导入 `navigator.storage.estimate().usage` 增量 **+0.0000 MB**（v3.8 前约 +0.11MB/次），`setData / persistShardCache / applySnapshot` 调用 0 次；强制重导仍需在确认层点「仍然导入」。
- `DEFAULT_SYNC = xrsVzD56PU`、`DEFAULT_OFFLINE = Nbybh2LLgq`；上一版内置的同步/离线两条地址并入 `LEGACY_SYNC`，老安装升级后自动换地址。

### 五、回归（全部实跑）
- `verify_ux_v33.py` 40/40、`verify_sync_v34.py` 27/27（真实网络）、`verify_focus_v35.py` 17/17、`verify_keyboard_v36.py` 18/18、`verify_clearbtn_v37.py` 33/33、`verify_guard_v38.py` 15/15（真实 8.95MB 离线包）、`subinput/verify_input_v36.py` 46/46、`subime/verify_ime_v36.py` 37/37、`regress_v36/verify_chain_v36.py` 24/24。
- 新增 `verify_priority_v41.py` 13/13：时间线首条 7335、同日倒序 20/19/18/17、实体页摘录按资料日期倒序、标记只出现在被覆盖的 2 段、标记文案为「已由 2026/12/9 研报更新」且无 emoji、点标记跳 7331、新资料页无标记、全库标记数 = excerpt_covers 数。
- 版本 `versionName 4.1.261209 / versionCode 17`。

## v3.2.261208（2026-12-09）

bug 修复：导入离线包失败、导入后卡顿、概念明细与入选理由无数据。

- 导入改为按内容识别：只按文件头判断是否 gzip，解压后逐行解析。手机下载后文件名被改成「下载_数据包.gz」这类名字也能正确导入；core.json.gz 与 full.ndjson.gz 都走同一入口，不再看扩展名。
- 修掉「Unexpected non-whitespace character after JSON」：之前靠文件名里有没有 ndjson 来选解析方式，改名后整包被当成单条 JSON 解析，第 2 行就报错。
- 分片缓存改为每片一条记录。原来 47 片塞进同一个键、每次整体重写，最大写到 24MB 以上，手机上写失败且被静默吞掉，重启后缓存全空——这是「入选理由无数据」的根因。
- 索引改为增量挂载，批量导入时只在最后建一次，不再逐片全量重建（原来 47 次全量重建造成导入卡顿）。
- 启动不再一次性预载全部分片：首屏立即渲染，分片在后台逐片载入；实测冷启动 335ms，47 片后台载入完成后 63366 条关联全部可用。
- 分片顺序修正：先读本地缓存再走网络，导入过离线包的概念点开即出理由，不再等网络。
- 导入加进度条与结果提示（股票数 / 概念数 / 板块理由数 / 资料摘录数），写缓存失败会明确告知。
- 设置页「概念分片缓存」改为显示本机已缓存的分片数，清理时连旧格式残留一起清掉。

## v3.8.261208（2026-12-09）

改动：导入/同步加「同版本幂等守卫」——同一份数据不再重复整库重写。

- 背景（审计 + 真机实测）：数据层**没有重复**——`stock_concepts` 63366 行 `(code,cid)` 唯一、重复对 0；`excerpts` 2314 行 `fingerprint` 唯一、`(nid,seq)` 重复 0；`excerpt_stocks` 3723/3723、`excerpt_concepts` 1855/1855；分片内 63352 条 `(cid,code)` 互异；App 侧 `setData()` 整体替换、`mergeShard()` 双重去重。但**物理用量线形上涨**：离线包连导 6 次，逻辑数据一次没变（`links=63366`、`dupLinkIds=0`、`dupPairs=0`、`cacheKeys=47`），占用却 11.59 → 12.48 MB，**每导一次约 +0.11MB**，重载页面也不回收。原因是每次导入都把 3MB 快照 + 47 条分片整体重写一遍，IndexedDB（LevelDB）旧版本页不会立刻压缩回收。
- 修法：`importStream()` 读完第 1 行核心包后先做守卫——`head.meta.hash` 与本地 `DB.meta.hash` 相同、且分片缓存数 ≥ 该包分片数（`countShardCache()`）时，**默认不写库**：`toast('本地已是同一版本（hash），已跳过写入；再点一次可强制重写')`、`Sync.phase` 写「已是最新（hash · 47 片），未重复写入」，`Sync.running=false`，不调 `applySnapshot` / `persistShardCache`。
- 强制重导出入口：再点一次同一个导入入口（同一 hash 且 3 分钟内）弹确认层「本地已是同一版本」，正文写明「重新导入会整库重写约 12MB（快照 + 47 个分片），且旧数据页不会立刻回收，物理占用只会变大；仅在数据疑似损坏时使用」，两个按钮「取消」「仍然导入」；只有点「仍然导入」才走原流程。开关是函数参数 `importFromUrl(url, {force:true})` / `importDataFile(file, isGz, {force:true})`，没有全局变量。
- 核心包同步同样处理：hash 相同且 47 片齐全 → 跳过并提示，不重写快照、不清分片缓存；结果弹层标题改为「已是最新，未重复写入」，并说明可用「导入数据文件」二次确认强制重写。
- 设置页「概念分片缓存 → 清理缓存」补说明：清理不会让数据变小；清理后重新导入会一次性重写全部数据（约 12MB），反复「清理 + 重导」只会让物理占用更大。
- 顺带修掉一个老问题：`#fileInput` 在导入一次后被 `remove()`，导致设置页「导入数据文件」和同步弹层「导入已下载的文件」在重启前点不动；改为保留节点、只清 `value`（这样再选同一个文件仍能触发 change，正好作为强制重写入口）。
- 不做的事：不删任何用户数据、不做隐式清分片缓存，跳过永远是显式且有提示的。
- 验收（`android/verify/verify_guard_v38.py`，真实 8.43MB 离线包，15/15）：同 hash 再导一次 `navigator.storage.estimate().usage` 增量 **+0.0000 MB**（改前 +0.11MB），`setData/persistShardCache/applySnapshot` 调用各 **0** 次；连导 3 次增量 `[0, 0, 0]`；异 hash 正常全量导入并生效；`force:true` 能整库重写（`applySnapshot 1 次 / persistShardCache 47 次`）且 `links 63366 / excerpts 2314 / cacheKeys 47` 不变；删掉 5 片缓存后同 hash 不再跳过（补回 47 片）；文件导入路径同样跳过，第二次选择弹确认层。

## v3.7.261208（2026-12-09）

bug 修复：搜索框右侧出现两个清除按钮（自绘的 × 与 WebView 原生 × 叠在一起）。

- 根因：`input[type="search"]` 由 Chromium 自带一个原生清除按钮（`::-webkit-search-cancel-button`，灰圆 ×），而我们自己画了 `.searchbar .clear`，两者并排显示，视觉重复且挤。
- 修法：只加 CSS，在 `app.css` 里对 `input[type="search"]` 的 `::-webkit-search-cancel-button` / `::-webkit-search-decoration`（连同 `-results-button` / `-results-decoration`）统一 `appearance: none; display: none;`，只保留自绘 `.clear`（有内容才显示、点击后清空并保持焦点）。不动 JS、不动 DOM、不动高度链条。
- 覆盖四个输入面：搜索页 `#searchInput`、概念 / 股票 / 资料三个筛选框，逐一验证只剩一个 ×；点 × 后 `value=''`、焦点仍在该输入框、键盘不收起、结果回到快速入口或未过滤列表。
- 回归：双清除按钮专项 33/33、键盘门禁 18/18、输入面专项 46/46、v3.3 UX 40/40、v3.5 聚焦 17/17。

## v3.6.261208（2026-12-09）

bug 修复（P0）：点搜索框弹不出键盘——`resize` 无条件整页重绘把正在输入的输入框换掉了。

- 根因（真机 adb + WebView CDP 实测）：`app.js` 启动段 `window.addEventListener('resize', () => render())`。点输入框 → 得到焦点 → IME 弹出 → `adjustResize` 把窗口高度压到 457 → 触发 `resize` → `render()` 清空 `#listPane` 重建 → 正在输入的 input 被新节点替换 → 失焦 → IME 自动收起 → 高度复原 → 又一次 `resize` → 再重绘。日志里 `focus → render() called → blur → render()` 与 `h:735→457→735` 两次高度变化一一对应，所以输入框永远聚焦不住、键盘永远弹不出来。不是覆盖层拦截，也不是 `preventDefault`。
- 修法一（只改 resize 路径，不动 `render()` 的对外行为）：新增 `onViewportResize()` 取代原来的无条件重绘——宽度变化（横竖屏 / 分屏 / 跨 840px 宽屏阈值）才 `render()`；只有高度变化（软键盘、地址栏、手势条抖动）一律跳过，只记录尺寸；任何 `INPUT/TEXTAREA/SELECT/contenteditable` 处于焦点时，无论宽高都不重绘。`render()` 本身照常可以被程序化调用，不会因为「编辑中」整体返回。
- 修法二（重绘前的兜底，覆盖其它路径在编辑中重绘的情况）：`render()` 增加 `captureFocus()` / `restoreFocus()`——重绘前记录焦点元素的 `id` → `data-*` → 从 `body` 起的子节点索引路径、`value`、`selectionStart/selectionEnd` 与列表/详情滚动位置，重绘后原样还原；`rendering` 标记防重入（重绘过程中被 resize/focus 回调再次触发时直接丢弃，不会递归）。`value` 只在新节点内容为空时补回，避免把程序化改过的 `State` 顶回去。
- 输入面覆盖（本次统一受益，逐项验证）：搜索页 `#searchInput`、概念/股票/资料三个列表页筛选框、弹层表单 `input`/`textarea`、`multiPicker` 搜索输入框；搜索页快速入口「按概念查股票 / 按股票查全部信息」点击后 `render()` + `focus()` 能真正聚焦并弹键盘。
- 布局未改：`adjustResize` + `height:100%` 链条保持原样，没有引入 `100vh`、`adjustNothing` 或额外的 `scrollIntoView` 硬顶（真机实测键盘弹出后搜索框完整可见、四个 tab 压在键盘上方、结果列表可滚）。
- 弹层未改：`render()` 只重建 `#listPane` / `#detailPane`，`#sheetHost` 里的弹层本来就不会被销毁，只做回归确认。
- 回归：键盘/重绘门禁 18/18、v3.5 聚焦 17/17、v3.3 UX 40/40、v3.4 同步 27/27 全绿（摘录高亮、关联展开、时间线 51 行、股票首屏 200 行、设置统计均未回退）。

## v3.5.261208（2026-12-09）

bug 修复：名字带排版空格 / 全角字母的股票与概念，摘录能列出来却完全没有高亮、也不会聚焦到那句话。

- 摘录聚焦的关键词改为「名称等价写法」集合：原名、去空白、全角转半角、去空白+半角都进候选（`万  科Ａ` → `万科A`，`深 赛 格` → `深赛格`，`中国AI 50` → `中国AI50`）。正文写的是规整写法，原来拿库里的原名做字面匹配永远落空——真机实测 `000002.SZ` 4 条摘录、0 个 `mark.exc-hl`，同一页 `000062.SZ`（无空格）11 条摘录 11 个高亮。修后 `000002.SZ` 4 条全部高亮，`000062.SZ` 仍 11 个。
- 聚焦中心改为按候选优先级取首个命中（名称优先、代码其后），命中哪种写法就用它的位置截窗口、用它做高亮，不再固定拿原名。
- 概念侧同一套逻辑：`6D Torus` / `Rubin Ultra` / `中国AI 50` 这类带空格的概念名同样走等价写法匹配。
- 高亮改为「先长词后短词」占位：长词先占区间，与之重叠的短词直接丢弃，避免短词把 `万科A`、`中国AI 50` 切碎。
- 弹层提示文案改为显示正文里实际命中的那种写法（`已高亮本段中与「万科A」相关的表述`），不再把 `万  科Ａ` 直接抛给用户。
- 数据侧未改动：仍是 hash `080790c436bc`、摘录 2314。

## v3.4.261208（2026-12-09）

bug 修复（P0）：同步在真机上永久挂死——`Sync.phase` 卡在「正在连接服务器…」、进度 6%、30 秒后静默失败，数据版本不变、分片一个都下不来。

- 根因（真机 CDP 实测）：WebView 自身的 `fetch` 完全正常（core 200 / 1127730 字节 / 521ms，分片 200 / magic `1f8b`，`DecompressionStream('gzip')` 可用），坏的是原生桥 `fetchToFile`：经 302 跳到 `p6-flow-sign.byteimg.com` 后既不返回也不超时，最后静默失败。因此不再改 `Http.java`，改在 JS 侧换下载实现。
- **同步下载改走 WebView fetch，原生桥只做 8 秒兜底**：新增 `httpBuffer()`（`fetch` + `AbortController`，连接阶段 8 秒上限、拿到响应头后放宽到 20 秒，非 200 直接抛 HTTP 码，超时/网络错误重试，错误串必带 URL）与 `httpText()`（按 `1f 8b` 判 gzip 走 `DecompressionStream`）。core 与 47 个分片全部改走它，原生 `fetchToFile` 仅在 fetch 失败后由 `Promise.race` 以 8 秒硬超时兜底，不再无限挂着。
- 失败必须有可见反馈：`Sync.phase` 写明原因（`同步失败：服务器返回 HTTP 404` / 连接超时 / 网络不可达），横幅 + toast「同步失败：…（可改用离线全量包）」+ 结果弹层三处同时给出，原数据保持不变；`running` 不再静默置 false。离线时 `navigator.onLine === false` 直接判定，0 秒出结论。
- 新增 `preloadShards()`：同步成功、文件导入、地址导入后自动以 3 并发补齐 47 个分片。此前分片只在打开某个概念时才懒加载（且走坏掉的原生桥），导致 core 同步后 `links` 永远 14、设置页「来源」26，用户感知就是「入库了但入选理由还是没有」。修后 `links` 63366、来源 72、387 个题材理由可用。
- 离线全量包支持「直接下载并导入」：`fetch` 流式读 body → 判 gzip → 逐行解析 NDJSON（第 1 行 core、其后分片，每 4 片让出主线程），不再整块 `JSON.parse` 8.8MB。

## v3.3.261208（2026-12-09）

功能更新：股票「关联」就地展开入选理由、股票「摘录」直接给出关于这只股票的那段话；同时修掉真机实测暴露的一批问题。

- 股票 → 关联：每条概念右侧加展开按钮，点开就地显示这只股票在该概念的入选理由原文，不再整行跳到概念详情。
- 股票 → 摘录：每条摘录只截取围绕这只股票的那一段（前 70 字 / 后 110 字，最长 200 字），关键词高亮，省略处有「整段」提示；点「看整段」开弹层，整段高亮并自动滚到第一个高亮处，可直接跳原资料。
- 实体页「资料提及」chip 收敛：当前股票永远排第一并单独描边，其余收起为「另提及 N 只」，点开再展开（实测某条摘录列了 25 只股票，原来直接把卡片撑爆）。
- 设置页「库内概览」统计修正：关联、资料、财务、指标、业务、来源改为按内存集合计数。原来读 `meta.counts` 里不存在的键，真机显示「关联 —、资料 0、来源 25」。
- 股票列表改分批渲染：5585 行不再一次性铺开（实测 67125 个 DOM 节点、渲染 546ms、滚动最差 53ms），首屏 200 行，滚到底追加。

## 数据侧更新（2026-12-09，schema v6）

数据库结构更新，第三位日期位不变（261208）。

- 新增 `excerpts` / `excerpt_stocks` / `excerpt_concepts` 三表：把 16 篇资料正文按段落切开，逐段识别提到的股票与概念，原文片段连同字符位置入库。
- 新增 `tools/extract_excerpts.py`：字面匹配识别，不做语义推断；3 字股票名与通用词、地名设施型名称需条目式位置、公司后缀或代码佐证。
- 结果：摘录 2311 段，股票关联 3596 条（1266 只），概念关联 1855 条（156 个）；`note_stocks` / `note_concepts` 由摘录汇总重算。
- 核心包新增三个数组，体积 3.23MB → 4.38MB；离线全量包重生成（8.84MB）；Excel 新增「资料原文摘录」工作表。
- 摘录偏移改为在 strip 后的正文上计算（`_cut()`），全量校验 `content.slice(char_start,char_end) === text` 成立。
- 实体识别补两个漏网：同花顺股票名带排版空格与全角字母（`万  科Ａ`、`深 赛 格`、`农 产 品` 等 37 只）加归一化别名；`strong_context()` 增加「并列枚举」判定，`其他强势股：万科A、滨江集团…` 这类列举不再被判上下文不足。结果摘录 2311 → 2314 段，股票关联 3596 → 3723（1312 只），万科A 从 0 条摘录变为 4 条。
- 导出的 `char_start/char_end` 统一换算成 UTF-16 码元（`export_mobile.py: utf16_offsets()`）。之前按 Unicode 码点导出，资料正文含 emoji 时段落偏移在 WebView 里整体推后，实测影响 1677 条；换算后按 UTF-16 口径全量校验 2314/2314 一致。
- 重导核心包后补跑 `tools/inject_shards.py` 回填 47 个分片 URL（`shards_ready=47`）；离线全量包用注入后的核心包重建。
- 结构自查：孤儿 0、重复 0、外键异常 0、缺失外键索引 0。

## v2.2.261208（2026-12-09）

bug 修复：手机端同步仍超时。

- 自写 HTTP 客户端原来只做直连 Socket，不走系统代理；浏览器能下载 APK 而 App 内请求失败，多半是网络出口需要代理。新增：直连失败后自动尝试系统 HTTP 代理（https 走 CONNECT 隧道），再失败则回退 `HttpURLConnection`（完全走系统网络栈）。
- 网络自检改为分阶段实时回报：域名解析（单独 10 秒超时）→ 逐地址 TCP 443（最多 3 个，每个 4 秒）→ 完整请求。每完成一步立即刷新弹窗，不再等全部跑完，卡在哪一步一目了然。整体超时从 120 秒放宽到 240 秒。
- 同步连接超时由每地址 8 秒收紧到 6 秒，失败更快暴露具体地址。

## v2.1.261208（2026-12-09 交付）

功能更新：后台同步 + 网络自检 + 离线全量包；同时修复移动数据下的连接超时。

1. 后台同步：点「后台同步」后立即返回，可关闭窗口继续用 App。顶部显示细进度条与阶段（连接服务器 → 下载 → 载入数据 → 写入本地），任何页面都可见；同步期间再次点击会被拦截。
2. 结果弹窗：完成时弹窗给出明细（股票数、概念数、关联数、资料与事件数、分片数、耗时、数据版本）；未完成或出错也会弹窗，给出具体原因与建议，并带「重试」「网络自检」按钮。
3. 连接超时修复（v1.2 之后仍复现）：新增自写 HTTP/1.1 客户端 `Http.java`，IPv4 优先排序、逐个地址尝试、每个地址 8 秒连接超时，失败立刻换下一个；手动跟随 302、支持 chunked 与 gzip，TLS 开启主机名校验。原来的 `HttpURLConnection` 在移动数据下会先连不可达的 IPv6 地址并把超时耗尽，这是「连接超时」的根因。
4. 网络自检：同步页新增按钮，一次性给出域名解析结果（标注 IPv4/IPv6）、各地址 TCP 443 连通性与耗时、完整请求的实际地址与耗时，出问题能直接定位到哪一步。
5. 离线全量包：新增 `full.ndjson.gz`（8.5MB，含核心包 + 47 个分片）。网络不通时把它传到手机，用「设置 → 导入数据文件」选它即可，概念入选理由全部离线可用。App 侧按行流式解析，内存峰值只有一个分片大小。
6. 同步期间分片加载自动让路，结束后若停在某个概念或股票上会自动补拉一次。
7. 验证：自写客户端在电脑端实测核心包（HTTP 200、IPv4、111 毫秒、JSON 完整、中文无截断）与分片均正常；后台同步全流程（进度条、后台可浏览、完成弹窗、失败弹窗、自检弹窗、重复点击保护）0 报错；离线包导入后 47 个分片就绪、1471 条理由在断网状态下可读。
8. 同步地址不变：https://aka.doubaocdn.com/s/S1UxptfrBH 。离线包：https://aka.doubaocdn.com/s/eQAbQU9arR

## v1.2.261208（2026-12-09 交付）

缺陷修复：同步一直显示「请求超时」。

1. 根因：核心包解压后约 2.4MB，原实现把整段字符串经 `evaluateJavascript` 一次性回传 JS。这个体量超出 WebView 的 IPC 限制，调用失败后异常被 `catch (Exception ignored)` 吞掉，JS 侧等不到回调，45 秒后报「请求超时」。与网络环境无关（电脑端独立 Java 测试拉取同一地址是正常的）。
2. 修复：新增大文件通道。原生把内容下载到应用私有目录并解压，只回传一个很短的 JSON（状态码、字节数、耗时、最终主机）；JS 侧用 Base64 分块（每块 192KB）读回后自行拼接，再整体 UTF-8 解码。数据不再经过 JS 桥。
3. 超时放宽：连接 20 秒、读取 60 秒，JS 侧整体 180 秒；偶发网络抖动自动重试两次（间隔 1.5 秒、3 秒），超时类错误不重试。
4. 报错可定位：不再只显示「请求超时」，会给出具体原因，例如「服务器返回 HTTP 404（p26-flow-sign.byteimg.com）」「下载失败：Unable to resolve host」，并在同步页提示备用方案。
5. 备用通道：「导入数据文件」现在支持 `.gz`，同步反复失败时可直接选我发的 `core.json.gz` 导入（浏览器侧自动解压）。
6. 验证：Java 侧端到端实测 3.22MB 文件分 17 块读回，JSON 完整、中文无截断；JS 侧用真实核心包模拟原生接口，同步成功（5585 股 / 432 概念 / 47 分片），临时文件用后即删，错误分支提示正确。
7. 同步地址不变：https://aka.doubaocdn.com/s/S1UxptfrBH （核心包 0.79MB，hash 84511ce1fd67）。

## v1.1.261208（2026-12-09 交付）

> 版本号日期位按 `yymmdd` 口径修正为 261208（26 = 2026 年），此前误写为 251208；功能与数据不变。

功能更新：同花顺概念板块全量数据接入 + 概念分片懒加载。

1. 数据规模：5585 只股票（沪 2319 / 深 2906 / 京 358，另含此前核验的 2 只美股），432 个概念实体（375 个同花顺板块 + 15 个补充概念 + 首批资料概念），63352 条「股票 × 概念」关联，全部带同花顺「概念解析」原文作为入选理由，共约 750 万字；每条关联可回溯到具体股票的概念页 URL。
2. 口径：同花顺标注的龙头股记「核心」（1204 条），其余记「相关」（62162 条）；页面陈述类信息统一记 `fact`，可信度 `B`，不做 AI 推测填充。
3. App：核心包 3.2MB（gzip 0.8MB），只带股票、概念与「概念↔成分股」索引；47 个概念分片（单片 100–250KB，gzip 40–90KB）按需下载并本地缓存，设置页可清理。
4. 概念详情：先用索引秒开成分股名单，分片到货后显示每条入选理由；支持「全部 / 龙头股」筛选、「i」查看依据全文与来源原文链接。
5. 股票详情：未下载分片也能列出该股全部概念板块（宁德时代 16 个），点进概念再拉取理由。
6. 股票列表显示真实概念数（如万科A 13 个、中国宝安 33 个），不再只统计已加载的关联。
7. 网络层：同步包自行 gzip，App 按文件头自动解压；跟随 CDN 302 跳转（实测 Java 侧拉取核心包 2.4MB、分片 226KB 正常）。
8. 导出：`excel/同花顺概念成分股_2026-12-09.xlsx`（13.2MB，63352 行明细 + 概念清单 + 股票清单）。
9. 校验：`tools/selfcheck.py` 关联异常 0、缺失外键索引 0；`stockdb.py policy` 无来源降级 0；真实数据界面验证 0 报错；Java 网络层实测 CDN 302 跳转 + gzip 解压正常。
10. 状态口径：批量导入的 5578 只股票标为「未分类」，只有此前逐条核验过的 7 只（中际旭创、新易盛、天孚通信、光库科技、德科立、Coherent、Lumentum）保留「关注」，避免把「入库」误当成「我已跟踪」。
11. 同步地址（本版内置）：https://aka.doubaocdn.com/s/S1UxptfrBH （核心包 0.79MB，hash 84511ce1fd67，47/47 分片就绪）。

## v0.2.261208（2026-12-08）

bug 修复：

1. 概念详情页「相关股票」下方出现字面量 `null`——原生 `append` 传入了 null，改为条件追加。
2. 资料正文开头混入页面框架文字（重复标题 / 作者 hi189 / 相对时间），提取器新增 `_strip_chrome` 清洗，16 篇资料正文已重新提取并更新入库。
3. 变更日志（changelog）把整篇正文写进 old_value / new_value，导致快照从 1.1MB 涨到 3.1MB；新增 `_logv` 截断（超 200 字只留摘要），并已清理历史超长字段。

数据（第一批资料入库，数据库更新日期位 261208）：

- 16 篇资料全文入库（3 篇专家/调研纪要、1 篇观点、12 篇机构汇总），发布时间取自页面 JSON-LD 精确时间戳。
- 49 个概念（定义均为原文逐字引用）、7 只经同花顺/Wind 核验的股票、25 条股票-概念关联、13 条概念关系、35 条事件。
- 全部资料类记录证据等级为 rumor（来源为二手汇总/专家纪要，未取得一手文件），均带来源与原文地址，待人工核实。
- 抓取失败：7289、7296 两个链接返回 HTTP 404，未入库。

## v0.1.261208（2026-12-08）

- 首个版本：数据库 v5（31 张业务表 + 4 张 FTS5 全文表 + 2 视图 + 12 触发器）、数据层 CLI、REST API、安卓 App（5 标签页 + 详情页 + 深色模式 + 宽屏）、架构文档 12 项交付物与自查报告。
- 首批基础数据因无法确认权威来源，已按用户要求全部清空。

### 七、取数改造（v9.2 补充：全市场日线缓存）

重算不再「每个概念各自去抓成分股」，先建一次全市场缓存再算，结论不变、时间从 2 小时压到 7 分钟：

- 新增 `tools/bars_cache.py`：把 5,583 只个股 + 385 个板块指数的 3 年日线写进 `db/stock.db` 的
  `bar_cache(code, period, src, fetched_at, n, bars)`（`bars` 为紧凑 JSON `[[date,o,h,l,c],…]`，
  个股代码 6 位、板块用 `#clid`）；本次实测 **5,968 条 / 386 秒 / 4 条失败**（失败为 2 只美股票代码
  `COHR`、`LITE` 与 2 个无板块指数 `#886099`、`#886046`，均已如实记缺）。
- `tools/core_rule.py` 改为**缓存优先**：`CORE_CACHE_ONLY=1` 时完全不联网，缺缓存的股票记缺口、
  不联网兜底，保证同输入同输出。实测全量 509 概念 **纯本地计算 3 秒**（12 并发）。
- 每个概念算完立刻追加到 `ingest/raw/core/<date>/items_all.jsonl`（分片模式写 `items_part<i>.jsonl`），
  中途被杀也能 `--resume` 续跑，不再整批重来。
- 复现：`python3 tools/bars_cache.py --all` → `CORE_CACHE_ONLY=1 python3 tools/core_rule.py --workers 12 --no-write`
  → `python3 tools/merge_core_shards.py`。跑两次结果字节一致。

### 八、产物

| 项 | 值 |
| --- | --- |
| APK | `发财数据助手_v9.2.261211.apk`，241,664 B，MD5 `d3606e36b4191656290214724148cea2`，debug 签名（与 6.2/7.1/8.1 同证书），`apksigner verify` 通过 |
| APK 短链 | `https://aka.doubaocdn.com/s/jjnpQudZ2y` |
| 数据 hash | `40a4a013f128`（kernel 去 hash + docs + 47 片整体计算） |
| kernel | `https://aka.doubaocdn.com/s/7yALrbDLIu`（内置为 `DEFAULT_SYNC`） |
| docs | `https://aka.doubaocdn.com/s/YWrQ6mjZVS` |
| 离线全量包 | `https://aka.doubaocdn.com/s/ixJcXF1mX9`（9.30 MB，内置为 `DEFAULT_OFFLINE`） |
| 47 片 URL | `sync/mobile/urls_1211_v92.json` |
| 验收 | `android/verify/verify_v92.py` 26/26，`report_v92.json`，截图 `android/verify/shots_v92/` |
| 核心报告 | `ingest/raw/core/2026-12-11/REPORT.md` |

## v9.4.261211 · 文档与源码交付（补记 2026-12-11）

无功能变更、无数据变更，只补交付物与可复现材料。

- 新增《发财数据助手 · 数据库说明 v9.4》：`https://my.feishu.cn/docx/YhzgdCDOToUYaMxbAyqc9J3InEb`（本地原稿 `db_doc_draft.md`），覆盖库结构 / 取数来源 / 入库规则 / 更新与分发四块及全部脚本命令。
- 本次概念修复的 6 个执行脚本归档到 `tools/concept_fix_1211/`（含 README，按序可复现：apply_1_boards → apply_2_text → apply_3_merge → apply_4_rel_meta，续抓 `ths_full_crawl.py`、`retry_boards.py`）。
- 源码整包：`发财数据助手_v9.4.261211_源码.zip`（251 文件，1,803,440 B）→ `https://aka.doubaocdn.com/s/wv1GMJbJvb`。

## v9.5.261211（2026-12-11）

功能位 4 → 5：按《v9.4 源码审查与改进建议总结》推进研报链路。`versionName 9.4.261211 → 9.5.261211`、`versionCode 28 → 29`。
原则：先核实再改——文档指出的 3 条硬伤全部复现确认后才动手；文档里与现有架构冲突或已实现的条目，写在「对照表」里说明不采纳原因，不硬凑。

### 一、批次1：三处硬伤（都补了回归测试）

1. **预测年份归属**（文档 2.1，属实）：`collect_eastmoney.py` 原来用 `dt.date.today().year` 解释 `predictThisYearEps/Next/NextTwo`，补录历史研报会把 2024 年的预测写成 2026E。
   → 改为 `fiscal_base_year()`：优先研报发布日期年份，缺失退报告日期、再退抓取窗口末日；每条预测写 `fiscal_year_basis`（publish_date/report_date/query_window_end）与 `fiscal_year_status='pending'`（东财未文档化口径，标待核验，不静默写死）。
   现有 423 行历史预测已回填 basis=publish_date / status=pending（batch 32），数值未改；核对「预测年份 − 报告年份」异常行 = 0（因为库内研报全是 2026-11~12 采集，今天年=发布年，问题只在补录时爆发）。
2. **预测 UPSERT 用 NULL 覆盖**（文档 2.2，属实）：`ingest_reports.py` 原来 `revenue=excluded.revenue` 等，稀疏包会把已有值擦成 NULL。
   → 全部改 `COALESCE(excluded.x, report_forecasts.x)`；覆盖时逐字段写 `changelog(entity_type=report_forecast)`；撤销/更正只能走包内新增的 `forecast_clears`（显式标记 → 置 NULL + `metric_status='cleared'` + changelog `invalidate`），不再拿 NULL 当删除指令。
3. **导入包校验偏松**（文档 2.3，属实）：原来日期只过正则（`2026-02-30` 能过），`(item.get("date") or "").strip()` 遇到数字会抛 AttributeError。
   → `validate_pack.py` 重写为严格版：真实日历日、类型先判后 strip、长度/数值范围、URL 主机名、批内 id/content_hash/(机构+标题+日期) 唯一、fiscal_year 形如 `2026E` 且 1990–2100、附件相对路径、包级 schema_version/大小/记录数上限、`--db` 时可查股票与概念外键；错误统一「第 n 条（id=…）字段 路径：原因，实际值」。
   用真实包 813 条回归：0 错误、7 条「同机构同标题同日期的不同 infoCode」按提示处理（券商周报重发，源站行为，不当错误）。

### 二、批次2：研报真正可用（关联从 0 → 307）

- 新增 `tools/report_agent/associate_concepts.py`：只用研报 `title` 原文做命中，记录命中片段、`title[start:end]` 位置、命中词与命中类型；名字 0.92 / 别名 0.88 / 关键词 0.70；命中词被更长汉字词包裹（如「无人驾驶航空器」里的「无人驾驶」）降为 0.60 待确认；标题零命中的研报才用「主覆盖股票的核心概念」反推，0.50 且必为 pending。
- 结果：**307 条**（标题命中 290 / 个股反推 17；approved 128 / pending 179），涉及 221 篇研报；落 `report_concepts`，schema 升到 **v13**（`evidence/locator/matched_term/match_kind/confidence/review_status/created_at`）。抽样 60 条回查 `title[s:e]`，位置与词 **0 失配**。
- 未做正文级关联，因为东财列表接口不带摘要、详情页正文由 JS 加载、`pdf.dfcfw.com` 直连返回 989 字节空壳——**正文源缺失**，如实记入缺口，不用标题冒充正文。
- App：研报详情「相关概念」逐条给命中片段 + 位置 + 置信度 + 「待确认」标记；概念页时间线可反查研报；资料页研报视图新增**券商**与**时间范围（7/30 天）**快筛；搜索仍覆盖标题/机构/分析师/类型/核心观点。

### 三、批次3：性能与宿主（实测，不是拍脑袋）

性能实测（真 Chromium + 真全量包 505 概念/806 研报/9.5MB 离线包，各 4 次取中位数，`android/verify/perf_v95.py`）：

| 场景 | 改前 | 改后 | 节点 |
| --- | --- | --- | --- |
| 资料页「研报」（806 篇） | 159.4 ms | **21.7 ms** | 9,314 → 799 |
| 概念列表（505） | 36.0 ms | 36.0 ms | 896（v8 起已分块） |
| 融资融券详情（3,896 只） | 58.5 ms | 59.6 ms | 2,294（已分块） |
| 搜索过滤（864 条资料） | 4.4 ms | 4.7 ms | — |

- 改的是资料页：首屏 60 行 + 「继续加载」，按日期分组不变；搜索防抖仍是 110ms（已优于文档建议的 150ms 起测值，故未上调）；概念/股票长列表 v8.1 起就是分块，本轮只做实测确认，不重复造。
- 研报反向索引：`IX.repCodesByRid / repCidsByRid / repForecastByRid / repRoleByKey`，详情页不再对 `report_stocks` 整表 filter（当前 143 行，收益 <1ms，属防退化改造，不谎报提速）。
- 导入护栏（JS）：单文件 ≤128MB、行数 ≤30 万、单行 ≤64MB（挡压缩炸弹），超限直接中止并提示。
- Android 宿主（`MainActivity.java`）：外部跳转加**域名白名单**（eastmoney/dfcfw/doubaocdn/feishu/10jqka/hexun/cninfo），非白名单拦下并提示；`file://` 只认 `assets/www/`；`setAllowFileAccessFromFileURLs/UniversalAccess(false)`；JS Bridge 每个特权方法先查 `trustedPage()`（当前页必须是本地 assets/www）；文件选择器限定 json/gz MIME。

### 四、验证与产物

- 单测：`python3 tools/report_agent/tests/test_v95.py` → **28/28**（跨年/年初/闰日样本、稀疏包不覆盖、显式更正、校验器 14 类坏样本）。
- 端到端：`android/verify/verify_v95.py` → **21/21**，截图 `android/verify/shots_v95/{reports_list,report_detail,concept_reports}.png`。
- 性能：`android/verify/report_perf_v95.json`。
- 数据包：kernel `https://aka.doubaocdn.com/s/31vJUCcBpv`（hash **9693f85c3b57**）、docs `https://aka.doubaocdn.com/s/V0eXKwxD9e`、47 片清单 `sync/mobile/urls_1211_v95.json`、离线包 `https://aka.doubaocdn.com/s/lcakyUbB5V`（9.47MB）。
- APK：`android/app/build/outputs/apk/debug/发财数据助手_v9.5.261211.apk`（234,038 B）。
- 库备份：`backup/stock_2026-12-11_pre_v95.db`。

### 五、已知缺口（未做，留作增量）

- 研报正文/摘要缺失（见上），正文级「核心覆盖/实质涉及/顺带提及」三分只能等接入 PDF 或付费源后再做；当前 role 只到 material/incidental。
- 531 篇研报标题里没有任何库内概念词（多为个股点评），未强行补关联。
- `financials/metrics/industries/...` 空表按文档建议放第二阶段，本轮未动。
- OPPO Find X9 真机验证（导入、后台恢复、深色、文件选择、长列表滚动）需实机，本轮只做了 Chromium 移动视口 + 静态代码审查。

## v9.6.261211（2026-12-11）

功能位 5 → 6：新增「机会推荐」（研究 → 入库 → App 展示），并接入每日定时任务（工作日 17:45，晚于 17:00 的「每日复盘自动更新」）。
`versionName 9.5.261211 → 9.6.261211`、`versionCode 29 → 30`；库 schema **13 → 14**。

### 一、单入口与纪律

- 唯一入口：`python3 tools/opportunity/run_daily.py --date YYYY-MM-DD`（省略 `--date` 取北京时间今天）。
  内部顺序：读取配置（只读）→ 库结构检查与迁移 → **前置自检** → 幂等检查 → 采集 → 研究 → 评分 → 入库 → 八节日报 → 历史跟踪 → 导出 → 校验。
- 退出码：`0` 成功 / `2` **未就绪** / `3` 运行失败 / `4` 幂等跳过。失败与未就绪都打印「已完成到第 N 步」。
- **未就绪即停**：`quotes_daily` 与 `index_daily` 必须有目标日数据（≥3000 条 / ≥5 个指数），研报/资料/事件/bar_cache 在容忍天数内；任一不满足就输出原因并 `exit 2`，不产出任何推荐、不用旧数据冒充当日结论。实测：2026-12-11 14:06 上游未更新 → `未就绪：2/7 项未通过`、`exit 2`、rec 表零写入。
- **幂等**：同一 `run_date` 已有完成批次时默认跳过（`exit 4`），重复执行不产生重复推荐、不覆盖历史版本；确需新版本用 `--force-new-version`，旧版本保留并由 `supersedes_id` 关联。
- **权重只读**：脚本内无任何写 `config/scoring.json` 的路径；配置加载时校验六维权重和必须为 1.0（不自动归一），`scoring_version=v1-draft`、`weights_status=待用户确认`。
- 限速与退避：采集器每 host 最小间隔 ≥1.0s（GitHub ≥6s）、同 host 并发 ≤1、全局并发 ≤3，429/403/5xx/超时按 1s/2s/4s 退避最多 3 次；抓不到就写空数组/`null` 并在 `probe.json` + `collect_log.json` 记原因，不编造。

### 二、库结构（schema v14，一个库一个入口）

新增五张表（随 `export_mobile.py` 一起导出，不新增第二个入口）：`rec_runs` / `rec_items` / `rec_evidence` / `rec_tracking` / `source_probes`。
`db/stock.db` 迁移前已备份 `backup/stock_pre_v14.db`。写入一律走 `batches` + `changelog`，条目不可变：新版本插入新行、旧行 `is_current=0`，证据按来源指纹去重。

### 三、评分口径（写进 `config/scoring.json` 的 `_readme`）

1. 维度之间**不重归一**：缺失维度按 0 计入总分，`coverage` 单独记录（避免偷偷挪权重）。
2. 维度内部按「可用子指标权重」归一。
3. 证据型计数（研报/政策/快讯/公告/事件/龙虎榜）为 0 记**缺失**而非 0 分（未检索到 ≠ 利空）。
4. `rally_ended` 只在上涨区间「近期结束」（≤20 个交易日）才算风险。
5. 概念层 constituent_quality/coverage/lhb 改为按**家数**分档（按占比会因核心关联全库仅 1218 条而恒接近 0）。
- 门槛（gate）：权重覆盖 ≥0.7、支持证据 ≥2、事实级证据 ≥1、**必须有反向证据**、不得全为传闻、排除 ST、成分股 ≥5、近 20 日涨幅 ≤35%。任一不过只能进观察/风险名单，并在 reason 写明卡在哪一条。

### 四、采集与数据源（今天实测）

可用：gov.cn `ZUIXINZHENGCE.json`、cninfo `hisAnnouncement`（按日过滤，返回含港股需按 `^(0|3|6|8|92)\d{5}$` 过滤）、`reportapi.eastmoney.com/report/list`、`newsapi.eastmoney.com/kuaixun`、新浪 7x24、`api.github.com`（未认证 10 次/分钟）、东财 F10 `CompanySurvey/BusinessAnalysis`、新浪 `getKLineData`。
已验证死路（不再尝试）：`push2/push2delay.eastmoney.com`、akshare 同花顺成分、`basic.10jqka.com.cn`（1000 次后 403）、`stockpage/f10.10jqka`、`pdf.dfcfw.com`（989 字节空壳）、`cls.cn` v3 anchor（空 data）。
2026-12-11 实采：policy 1119 / announcements 143 / news 127 / reports 28 / opensource 50 / index_history 8 / probe 30 条全 ok。

### 五、验证与产物

- 单测：`python3 tools/opportunity/tests/test_v96.py` → **24/24**（含权重和校验、只读加载、门槛、缺失维度不补齐、不重归一、证据去重、不可变版本、幂等、日报八节、跟踪幂等、导出载荷形状）。
- 全链路实跑（库副本 `/tmp/rec_e2e2.db`，目标日 2026-12-10）：前置自检 7/7 通过 → 命中概念 100 个 → 趋势 6 条 → 概念/板块候选 24 → 个股候选 40 → 入库 27 条 / 证据 100 条 → 日报 8,167 字符 → 幂等复跑 `exit 4`。
  **结果为「推荐 0 条、观察 15、风险 12」**——最高分 83.3（合百集团）因缺少反向证据未过 gate，按纪律落观察名单，属诚实结果而非缺陷。
- 端到端：`android/verify/verify_rec_v96.py` → **44/44**（八节齐全、免责声明、证据链 locator/excerpt/事实推断/可信度、维度展开、缺失维度、空态、无 emoji、无 console error）；`verify_v95.py` 回归 → **21/21**。
- APK：`android/app/build/outputs/apk/debug/发财数据助手_v9.6.261211.apk`（240,814 B，versionCode 30）。
- 文档：`docs/v9.6_数据契约.md`、`docs/v9.6_真机验证清单.md`、日报样例 `docs/daily/机会推荐日报_2026-12-10_v1.md`。

### 六、已决策（用户拍板，本轮不再提议）

1. **531 篇研报标题无库内概念词 → 不扩词表**：保持「关联不足」，不新增同义词表/词表扩充逻辑。
2. **不接 PDF 正文级研报**：研报—概念/股票关联停在标题级 + 个股反推，role 只到 material/incidental；不为正文级关联引入付费源、PDF 解析或新依赖。缺口已写进数据质量报告 `known_gaps`。
3. **真机验证就在已连接设备上做**：adb `3B15AB01P0L00000`（PLJ110，OPPO Find X9 / ColorOS），装机与真机操作由 Main 执行；清单见 `docs/v9.6_真机验证清单.md`（六项：后台回收后 IndexedDB、返回键二次退出、ColorOS 文件选择器 MIME、深色对比度、大列表帧率、9.47MB 离线包导入耗时与内存峰值）。

### 七、已知缺口（未做）

- 行业板块维度数据不足（`financials/industries/company_business/stock_industries` 全空，`stocks.industry` 只有证监会门类、`concepts.category=行业` 仅 4 个）→ 本轮不强行推荐行业板块。
- 公司概况只对候选个股抓取（上限 `max_company_profile_fetch`），未覆盖全市场。
- 数据包（kernel/docs/47 片/离线包）需等 17:45 首次实跑产出 rec 数据后重新导出并上传注入；在此之前 App「机会」页显示空态。
- 飞书《数据库说明》仍停在 schema 13，本轮未同步 v9.6 变更节。

## v9.6.261211 修订（2026-12-11 晚）

线上事故修复：v9.6 首版 APK 内置的 `DEFAULT_SYNC = .../31vJUCcBpv` 变成**残缺包**，真机同步
`docsOk=false`、`shardsOk=0 / shardsFailed=47`、`reportsActive=0`（研报全失效、概念详情全
「内容未随同步落地」）。versionCode **30 → 31**，versionName 不变（只是同一版的数据地址修正）。

### 一、事实与根因

- 该短链现在返回 **5,746,534 字节明文 kernel**，`hash cd815cc41c37`、`docs_url=""`、
  `counts.shards_ready=null`、`shards` 有 47 项但没有 URL——正是**尚未跑 inject_shards 的原始
  `kernel.json`**。原先同一条链是 365,601 字节的 gz 包（`hash 9693f85c3b57`、`docs_url` 正常）。
- 结论（据实测推断）：**同一短链被同名文件重传覆盖**，旧地址不再是原来那份包。App 拿到的是
  「摘要齐全但没有正文与分片地址」的 kernel。
- 同类问题用 `postcheck` 可 100% 拦住：它只看 `docs_url` 是否为空、`shards_ready` 是否 47、
  `reports_active>0` 三项，本次三项全不满足。

### 二、修复（按用户指定顺序）

| 步 | 动作 | 结果 |
| --- | --- | --- |
| 1 | 重新 `export_mobile.py`，全量上传 docs + 47 片（48 个文件） | `precheck 48/48 通过` |
| 2 | `publish_package.py finalize` 回填分片 URL + docs_url + 重算 hash | hash **`7cdd232d5793`**，`shards_ready=47/47` |
| 3 | 上传 kernel + `postcheck` 真实拉取 | `48/48 通过`，`reports_active=806` |
| 4 | 真 Chromium 空库真同步 `verify_publish_v96.py` | **14/14**：`docsOk=true`、47 片全成功、`reportsActive=806`、概念详情无「未随同步」 |
| 5 | 换 `DEFAULT_SYNC`/`DEFAULT_OFFLINE`，旧地址进 `LEGACY_SYNC`，重建 APK | versionCode 31，240,906 B |

- 新 kernel：`https://aka.doubaocdn.com/s/bi5rXUW6l5`（hash `7cdd232d5793`）
- 新 docs：`https://aka.doubaocdn.com/s/SUyUENivI3`（4.59MB / 3,251,416 字符）
- 新离线包：`https://aka.doubaocdn.com/s/fUtLYvf46r`（9.47MB，与线上逐字节一致）
- 旧残缺 kernel 地址已加入 `LEGACY_SYNC`：**本地存过该地址的设备启动后自动切到新地址**，不需要用户手动改。

### 三、新增发布硬门槛（防复发）

- 新增 `tools/publish_package.py`：
  - `precheck`：47 片 + docs 逐个真实下载，校验 HTTP 200 / 非 HTML 错误页 / ≥2KB / 远程不小于
    本地 85% / gzip+JSON 可解 / 分片 id 与文件名一致 / cids·counts 条数与本地一致 / docs.meta
    与库一致 / docs 字符数（UTF-16）等于 `kernel.docs_size`。
  - `finalize`：**先跑 precheck，不过就 exit 3，不写 kernel、不重算 hash**；通过后才回填并生成离线包。
  - `postcheck`：对**线上** kernel 复检 hash、`docs_url`、`shards_ready`、`reports_active`，
    并把 47 片 + docs 再拉一遍。
- 新增 `android/verify/verify_publish_v96.py`：空 IndexedDB 起 App，真下载 kernel+docs+47 片，
  断言 `docsOk`、分片 47/47、`reportsActive` 与包内一致、IndexedDB 缓存 47 键、研报页有行、
  概念详情正文已落地。
- `run_daily.py` 导出后增加本地自检：docs 字符数必须等于 `kernel.docs_size`、分片必须 47 个，
  并打印「发布必须走 publish_package.py」。
- 流程文档：`docs/v9.6_发布流程.md`（0 导出 → 1 传 docs+片 → 2 precheck → 3 finalize →
  4 传 kernel + postcheck + 真同步 → 5 改常量出包），含四条禁止事项。

### 四、验证

- `verify_v95.py` 21/21（改的是 `DEFAULT_SYNC` 断言改为新地址）
- `verify_rec_v96.py` 44/44
- `verify_publish_v96.py` 14/14
- 单测 `tests/test_v96.py` 24/24（未受本次改动影响）

## v9.6.261211 数据发布（2026-12-11 15:1x）

发布今日「机会推荐」批次（run_date 2026-12-11 v1，run_id=1，batch_id=34，26 条 / 证据 95 / 跟踪 0）。
versionCode 31 → **32**，versionName 不变。未经 run_daily 重跑、未重新采集，只走发布链路。

### 一、发布结果

| 项 | 值 |
| --- | --- |
| 导出 hash（回填前） | `2aa87afac31c` |
| **最终 hash（回填后，App 认这个）** | **`057d656d556a`** |
| kernel | `https://aka.doubaocdn.com/s/I44yhIhI0P`（378,159 B gz） |
| docs | `https://aka.doubaocdn.com/s/czFqSpt5zZ`（3,301,022 字符） |
| 离线全量包 | `https://aka.doubaocdn.com/s/b2bY5r4jDV`（9,498,100 B，与本地逐字节一致） |
| 分片 | 47/47，`publish_057d656d556a.json` 已记录 |

流程与门槛：`precheck 48/48` → `finalize`（hash 2aa87afac31c → 057d656d556a）→ 上传 kernel →
`postcheck 48/48`（`reports_active=806`）→ `verify_publish_v96.py` **29/29**（真 Chromium 空库真同步：
`docsOk=true`、47 片全成功、IndexedDB 47 键、机会页八节齐全、观察 14/风险 12 可见、条目详情证据链 1,353 字、无 emoji、无 pageerror）。

### 二、顺带修掉的一个显示缺陷（本轮实测发现）

`meta.empty=true`（0 条过门槛）时机会页整页只显示「今日暂无符合标准的推荐」，把同批次的
**观察 14 条 / 风险 12 条 / 数据质量报告**全部藏掉——数据发了却看不见。改为：
- 只有「0 条推荐 **且** 条目为 0」才整页空态；
- 有条目时正常渲染八节，并在批次信息下方用一条 banner 说明「今日 0 条通过推荐门槛；以下为观察 X 条 / 风险 Y 条与数据质量明细」。
- 纯 UI 修复，不改导出数据、不改 hash。

### 三、验证

- `verify_publish_v96.py` 29/29（新增：八节断言、0 推荐时明确说明、可见行数>0、watch/risk 计数一致、机会页无 emoji、条目详情证据链）
- `verify_rec_v96.py` 44/44（空态夹具 0 条目仍走整页空态，未被本次改动破坏）
- `verify_v95.py` 21/21

## v9.6.261211 渲染修复（2026-12-11 15:2x）

真机（PLJ110）复验发现两处显示缺陷。versionCode 32 → **33**，versionName 不变；**数据包不变**
（仍 hash `057d656d556a`、kernel `I44yhIhI0P`），只改前端渲染与字段映射。

### 一、缺陷1：watch/risk 条目被塞进「推荐」小节（严重）

- **现象**：真机机会页「推荐概念」7 条（人工智能 66.0…）、「推荐股票」19 条（合百集团 83.2…），
  观察/风险两节都显示「暂无」；7+19=26 恰好等于全量条目，与「今日 0 条通过推荐门槛」自相矛盾。
- **库内真实分布（已核对，数据没问题）**：
  `watch/concept 7`、`watch/stock 7`、`risk/stock 12`、`recommended 0`；`review_status` 全 pending。
  导出 `docs.rec.items` 与库完全一致（Counter 同上）。**根因在前端，不在导出数据，所以不重导。**
- **根因**：`recItemsSection(rec, kind, title)` 只按 `kind` 过滤，没看 `status`；于是所有 concept
  条目（含 watch）进「推荐概念」，所有 stock 条目（含 watch/risk）进「推荐股票」。
  「待确认」徽标只是 `review_status=pending`，被误当成状态分节。
- **修复**：分节只认 status —— `recommended` 才进推荐三节（且品种还要匹配），`watch`/`risk` 各归各节。
- **同源问题一并修**：详情页徽标原来固定显示 `REC_KIND_LABEL[it.kind]`（观察条目也显示「推荐股票」），
  且「等待条件」用 `it.kind === 'watch'`、「风险原因」用 `it.kind === 'risk'` 判断——kind 永远不等于
  watch/risk，这两个字段从来没显示过。改为 `recItemBadge(it)`（状态优先）与 `it.status === ...`。

### 二、缺陷2：产业趋势证据数恒为 0

- **现象**：6 条趋势都写「0 条证据」，而同一行来源写「研报 57 篇 + 快讯 1 条 + 事件 1 条」。
- **根因**：渲染读 `t.evidence_ids`（导出包里没有这个字段），导出包给的是 `hits`（具身智能 hits=59）。
- **修复**：`t.hits` 优先，老包无 hits 时退回 `evidence_ids.length`。实测显示 59 / 19 / 15 / 23 / 12 / 16 条证据。

### 三、验证（真 Chromium + 线上真同步，不是夹具）

`verify_publish_v96.py` **40/40**，其中分节断言按 DOM 逐组统计：

| 分节 | 行数 | 空态 |
| --- | --- | --- |
| 推荐概念 | 0 | 今日暂无符合标准的推荐概念 |
| 推荐行业板块 | 0 | 今日暂无符合标准的行业板块 |
| 推荐股票 | 0 | 今日暂无符合标准的推荐股票 |
| 观察名单 | **14** | — |
| 风险名单 | **12** | — |
| 数据质量报告 | 8 | — |
| 今日重点产业趋势 | 6 | 证据数 59/19/15/23/12/16，无「0 条证据」 |

详情页另验：watch 条目徽标「观察名单」且含「等待条件」，risk 条目徽标「风险名单」且含「风险原因」。
证据：`android/verify/shots_publish/{publish_rec,publish_rec_detail}.png`、
`android/verify/shots_publish/rec_dom_057d656d556a.txt`（分节行数 + 整页文本）。

回归：`verify_rec_v96.py` **49/49**（夹具已按真实契约重写：status 只有 recommended/watch/risk、
kind 只有 concept/sector/stock，`meta.counts` 改为按 items 实算，并新增「推荐三节只含 recommended」
五条断言）；`verify_v95.py` 21/21。

## v9.6.261211 数据发布（2026-12-11 15:4x，含 nid24–26）

三份用户上传资料（盘前纪要 / 光电芯片调研 / NAND 存储调研）入库后发布。versionCode 33 → **34**，
versionName 不变。**vc33 的机会页分节与趋势证据数修复一并带上**（手机上仍是 vc32，一次装到位）。

### 一、发布结果

| 项 | 值 |
| --- | --- |
| 导出 hash（回填前） | `3941b9e86809` |
| **最终 hash（回填后）** | **`f77b86819dac`** |
| kernel | `https://aka.doubaocdn.com/s/bvnUC7BTfB`（379,988 B gz） |
| docs | `https://aka.doubaocdn.com/s/PfFAh7uyyV`（3,416,172 字符） |
| 离线全量包 | `https://aka.doubaocdn.com/s/TwhaVrKE9H`（9,571,xxx B） |
| 分片 | 47/47，`publish_f77b86819dac.json` |

门槛：`precheck 48/48` → `finalize`（hash 3941b9e86809 → f77b86819dac）→ 上传 kernel →
`postcheck 48/48`（`reports_active=806`）→ `verify_publish_v96.py` **43/43**。

### 二、App 级真同步验收（线上真下载，非夹具）

- `docsOk=true`、47 片全成功、hash `f77b86819dac`
- **notes 26 / excerpts 2,970 / 最新三篇 id 26,25,24 均在库**（新资料真的落地）
- 机会页分节（DOM 逐组统计）：推荐概念 0 / 推荐行业板块 0 / 推荐股票 0（均空态），观察名单 14，风险名单 12，数据质量报告 8，趋势证据数 59/19/15/23/12/16
- watch/risk 详情徽标与「等待条件」「风险原因」正常
- 无 emoji、无 pageerror

### 三、口径记录

NAND 调研只命中 1 个概念（库内词为「存储芯片/闪存专利管制」等字面词，正文写 NAND/eSSD），
按「只做字面匹配、不扩同义词」的既定决策不补关联——预期行为，未改。

### 四、回归

`verify_v95.py` 21/21、`verify_rec_v96.py` 49/49、`verify_publish_v96.py` 43/43。

## v9.6.261211 数据发布 · 第四包（2026-12-11 15:4x，含 nid24–27，vc34 跳过）

第四份资料（nid=27《探测器产业链个股梳理（红外/PD/CIS/X射线）》，type=观点，316 字符，4 段摘录，
7 只股票、2 个概念）入库后重导出。用户决定不装 vc34，一次装 **vc35**（含 vc33 机会页修复 + nid24–27 四篇）。

### 一、发布结果

| 项 | 值 |
| --- | --- |
| 导出 hash（回填前） | `877040a1e6eb` |
| **最终 hash（回填后）** | **`3d16da5c7e3c`** |
| kernel | `https://aka.doubaocdn.com/s/BQtISsVJdO`（380,485 B gz） |
| docs | `https://aka.doubaocdn.com/s/XnZiacGZZk`（3,418,698 字符，47 片） |
| 离线全量包 | `https://aka.doubaocdn.com/s/ZviEhXy0ef`（9,569,849 B，含 nid27，与本地逐字节一致） |
| APK（vc35） | `https://aka.doubaocdn.com/s/ICbKHLwzOd`（241,650 B，线上与本地逐字节一致） |

门槛：`precheck 48/48` → `finalize`（877040a1e6eb → 3d16da5c7e3c）→ 上传 kernel →
`postcheck 48/48`（`reports_active=806`）→ `verify_publish_v96.py` **44/44**。
`app.js`：`DEFAULT_SYNC`=`BQtISsVJdO`、`DEFAULT_OFFLINE`=`ZviEhXy0ef`；
`LEGACY_SYNC` 新增 `bvnUC7BTfB`（f77b86819dac）与 `TwhaVrKE9H`（其离线包），更早的 `I44yhIhI0P` 等保留。
`android/app/build.gradle` versionCode 34 → **35**，versionName 9.6.261211 不变。

### 二、App 级真同步验收（线上真下载）

- `docsOk=true`、47 片全成功、hash `3d16da5c7e3c`
- notes **27** / excerpts **2,974** / 最新四篇 id `27,26,25,24`
- **资料页实取最新一篇**：标题「探测器产业链个股梳理（红外/PD/CIS/X射线）」（nid=27），首屏 27 行（不只看计数）
- 机会页分节（DOM 统计）：推荐 0/0/0（空态）、观察 14、风险 12；watch/risk 详情徽标与「等待条件」「风险原因」正常；趋势证据数取 `t.hits`
- 无 emoji、无 pageerror

### 三、口径记录

1. **nid27 证券简称**：用户原文写「奕瑞电子（688301）」，库内证券简称为「奕瑞科技」；按 688301 反查确认同一家公司，
   只在实体识别里加别名 `奕瑞电子 → 688301.SH`，**未改写用户原文**。
2. **NAND 调研仅命中 1 个概念**：库内概念名为「存储芯片/闪存专利管制」等字面词，正文写 NAND/eSSD/存储颗粒；
   按「只做字面匹配、不做语义推断、不扩同义词」的既定口径不补关联——预期行为，未改。
3. 本轮四篇口径统一 `evidence_level=rumor`、`confidence=0.5`、`review_status=pending`，摘录偏移逐段自校验通过。

### 四、回归

`verify_v95.py` 21/21（`DEFAULT_SYNC` 断言字符串同步改为 `BQtISsVJdO`）、
`verify_rec_v96.py` 49/49、`verify_publish_v96.py` 44/44。

## v9.8.261213 · 五项闭环落地（2026-12-13 · versionCode 40 · 数据日 2026-12-11 v8 · schema 21）

> 接 v9.7 四批交付，落实用户 2026-12-13 的五项决策：①A 权重为唯一正式基准；②B/C 保持 experiment；
> ③优先给已入库 1,290 条补抓正文；④股息率先展示不计分；⑤DQ 台账默认状态改「待评估」；
> 并以 24–36 个月多阶段回测为目标补齐回测 v2。**不接付费行情源**（文档第十节第 1 项已写「不用」）。

### 一、行情第二独立源（P0 收口）

- 新增 `ingest/market/adapters/sina_snapshot.py`（`hq.sinajs.cn`，Referer + GBK，≤500 只/批，0.000 停牌占位按缺失处理，股→手换算）
  与 `tools/market/second_source.py`（全池抓取 + 批次日期校验 + 原始响应留档）、
  `tools/market/apply_second_source.py`（主库幂等单事务应用）。
- provider 链：**新浪独立（source 8201，publisher 新浪财经 / hq.sinajs.cn）→ 腾讯（5619）为主源**；
  gtimg 只作同源回退，回退一律标 `single_source`，永不标 verified。
- 2026-12-11 实测：覆盖 5,583 只中 5,580（3 只 SZ 停牌新浪不报价）；
  **verified 字段 33,478 / 33,498 = 99.94%**（接入前为 0），single_source 15、conflict 0、missing 5、stale 0。
  非 verified 20 条全部来自停牌/零量股，不是数据分歧。
- 副作用（符合预期）：13 条个股不再扣「单源 −0.02」置信度，v8 较 v7 **分数不变、置信度 +0.02、等级不变**。
- 纪律不变：连续观察窗口仍只 1/5 个交易日（本周仅 12-11 一个交易日），页面与 DQ 如实写「观察 1/5 日」。

### 二、原文正文补抓（P1 收口）

- 新增 `ingest/raw/fetch_body.py`（gov.cn `.pages_content` / 巨潮 PDF pymupdf / 东财 JS 反爬标 `access_restricted`，
  按域名限速、断点续跑、单文件 2MB 截断留痕）与 `ingest/raw/import_bodies.py`。
- schema 21 新增 `raw_item_bodies`（raw_id 1:1、状态/HTTP/字符数/sha256/正文/路径，原文只增不改，不动 raw_items 原始字段）。
- 结果：1,290 条 → **ok 1,261（97.75%）**、`access_restricted` 28（东财研报页，未绕过）、`no_text_layer` 1（扫描件 PDF，未 OCR）；
  正文合计 **6,789,795 字符**（policy 5,248,428 / announcement 1,541,367）。
  正文只用于阅读与证据追溯，**不直接进评分**；`raw_items.parse_status` 同步为 parsed/access_restricted/no_text_layer。

### 三、股息率（展示不计分）

- 新增 `tools/fin_supp/dividend_collect.py`（东财 `RPT_SHAREBONUS_DET`，每 10 股派息 ÷10，送转写 note；分页 10 页 count 核对一致）。
- 事件 **4,927 笔**（去重键 code+implement_date+per_share 精确重复 0）；TTM 三态落 `dividend_ttm(data_status/n_events, schema 20)`：
  **ok 3,361 / no_dividend 1,847（记 0.00%）/ incomplete 375（送转未还原，NULL）**，合计 5,583。
  有现金分红覆盖率 3,736/5,583 = 66.92%；yield P50=1.249%、P90=4.117%、最大 18.44%。
- `dividend.py compute` 改为遍历全市场并落三态，确认无分红记 0、不完整留 NULL；
  **不进入 valuation_risk、不进正式评分**，App 个股页展示并标「自算 TTM·展示不计分」。

### 四、权重确认与 DQ 台账

- `config/scoring.json` 升 **v4**（config_hash `cc3c57c7bb41`）：六维权重数值与 v3 完全相同，
  仅把 `weights_status` 改为「已确认：A 为唯一正式基准」；B/C 保持 `experiment=true` 不生效。
  新增 `config/config_registry.json`（版本/哈希/生效区间/确认人/关联回测/回滚版本登记）。
- schema 19 重建 `dq_findings`：状态枚举加入「待评估」且为默认值；存量 22 条全部回填「待评估」，
  「接受风险」必须人工逐条确认（不得默认接受）。
- DQ 复跑：**BLOCK 0 · WARN 8 · 26 条**；行情质量转 OK（双源 33,478 字段 / 冲突 0），
  股息率两条由 WARN 降为 INFO 并写明「评分不接第三方、展示用自算 TTM」。

### 五、回测 v2（24–36 个月多阶段 · 只验证价格量能子策略）

- 新增 `tools/history_fetch.py`（独立 `db/history.db`，过滤 `#index` 与非 6 位代码；push2his 在本环境不可达，
  降级同花顺 qfq / 新浪指数并在报告写明来源，未冒充）与 `tools/opportunity/backtest_v2.py`。
- 覆盖 5,582/5,583 只，日期 2021-03-08~2026-12-11；抽样对照 bar_cache / quotes_daily 各 20/20 零偏差。
- 三阶段 + 全区间（36 个调仓期、1,080 样本）：S1 命中 50.37%/超额 +1.94%/IC 0.1404；
  S2 40.37%/−2.86%/0.0009；S3 37.22%/−1.02%/−0.1057；**全区间 41.30%/+0.18%/−0.74%/IC −0.0459、MDD −48.08%**。
  结论：无稳定截面选股能力，**不据此改正式权重**；财务/估值/政策/行业无历史快照不可回放，报表明示。

### 六、数据与回归

- 批次 **v8**（run_id 8 / batch 47）：推荐 1（概念 0 / 板块 0 / 个股 1）· 观察 15 · 风险 12 · 证据 69；跟踪 140 行。
- schema **21**（新增 raw_item_bodies；manifest 同步 Android 资产）；空库 0→21 与主库 `compare` 结构一致（86 表 / 138 索引 / 16 触发器）；
  `phase3b verify --stage post --allow-main` 全过（含 factors_recompute / foreign_key_check）。
- 单测：test_v96 24/24、test_v3_params 16/16、test_v3_boundaries 18/18、backtest_v2 15/15、
  quality 6/6、second_source 4/4、raw_store 4/4、fetch_body 9/9。

- APK：versionCode **40** / `9.8.261213`，372,399 B，sha256 `51bad556dd2457b744e087bb177adaef36a837e9ebe67a2f20c05897c1ce6edc`，
  `https://aka.doubaocdn.com/s/a0QmlrhwFH`；内置 `DEFAULT_SYNC=qgtPDLut8h`、`DEFAULT_OFFLINE=Iex6tF6gXV`。
- 真机 UI 实测：个股页「股息率*」显示自算 TTM 与「仅展示，不参与评分」说明；离线包导入约 10s 完成（5,585 只 / 5,583 条股息）。

## v9.8.261214 · 12/12 资料入库与两处文案修复（2026-12-14 · versionCode 41 · 数据日 2026-12-11 v8 · schema 21）

> 用户投喂《2026-12-12 盘前热点与研报观点汇总》（昇腾/量子/机器人/化工/消费等），按既有资料管线入库；
> 同时修掉机会页行情质量旧口径与跟踪面板 `(未迁移)` 两处文案。**不改 v8 推荐结论，不把资料当推荐证据。**

### 一、资料入库

- 新增 `ingest/build_2026-12-12_panqian.py`（照 12/11 三份资料的同一口径）：
  notes **nid=28**《2026-12-12 盘前热点与研报观点汇总（昇腾/量子/机器人/化工/消费）》，原文 **15,061 字符逐字入库**，
  `type=盘前纪要`、`evidence_level=rumor`、`confidence=0.5`、`review_status=pending`；指纹 `8f7928a014afec9a91b8`。
- 摘录 **94 段**（7,019 字符覆盖），每段 `content[start:end]==text` 自校验 0 失败；
  实体命中 **股票 196 只 / 概念 23 个**（note_stocks 196、note_concepts 23，代码全部在 stocks 表内）。
- 库内不存在的证券如实未命中、未造代码：仙工智能、卧安机器人、鸣鸣很忙、优必选、微纳星空；
  盛合晶微/频准激光/钶锐锶/宇树科技库内已有（688820/688826/688827/688836），按字面命中。
- 未写 `stock_concepts`、未进 `rec_*`，不参与评分。

### 二、文案与状态机修复

- 机会页「行情观察」改为真实口径：已接入新浪独立第二源，单源 15 / 双源 33,478 / 冲突 0 / 缺 5，连续观察 1/5 个交易日
  （`quote_quality_watch.note` 同步重写，旧文案「第二来源未接入…verified 只能为 0」删除）。
- 「行情抽检」说明改为「抽检一致不等于字段级 verified；verified 只来自独立双源逐字段核验」。
- 跟踪状态机：导出把 `logic_status` 中文/`state` 机器码统一映射（未到期·待观察→due，已完成·已兑现·未兑现→completed 等），
  未识别值给 `unknown`；App 显示「未识别」而非内部键，面板 `by_horizon` 不再出现 `(未迁移)`。
  是否展示收益改为「有收益数就展示」，避免老批次因缺 state 被隐藏。

### 三、发布与回归

- 导出 hash **`58e361ded868`**；precheck 48/48 → finalize → postcheck 48/48（reports_active 806）
- kernel `https://aka.doubaocdn.com/s/cQUDcBUb4i`（6.67 MB gz / 80.12 MB 明文）
- docs `https://aka.doubaocdn.com/s/4rXMuZMq0U`（3,712,963 字符 / 47 片）
- 离线包 `https://aka.doubaocdn.com/s/YXHkcJiL84`（15.93 MB）
- APK versionCode **41** / 9.8.261214，373,232 B，sha256 `c6647389927a…`，
  `https://aka.doubaocdn.com/s/Qwelbm5B94`，debug 证书 `a88bef03…` 校验通过
- 回归：test_v96 24/24、test_v3_params 16/16、test_v3_boundaries 18/18、backtest_v2 15/15、
  quality 6/6、raw_store 4/4、fetch_body 9/9；空库 0→21 `compare` 一致（86 表/138 索引/16 触发器）；
  `phase3b verify --stage post --allow-main` 全过；verify_rec_v97 56/56、verify_publish_v96 45/45、verify_v95 21/21

---

## 10. v9.8.261214 资料入库 + 文案修复（2026-12-14 · versionCode 41）

- 入库：notes **nid=28**（15,061 字符原文照录）、摘录 94 段、股票 196 / 概念 23；指纹 `8f7928a014afec9a91b8`。
  管线脚本 `ingest/build_2026-12-12_panqian.py`；不写 `stock_concepts`、不进 `rec_*`、不改 v8 结论。
- 口径：资料只作阅读与证据追溯；库内没有的证券（仙工智能/卧安机器人/鸣鸣很忙/优必选/微纳星空）如实未命中。
- 修文案：机会页行情质量与抽检说明改为双源真实数字；跟踪状态机统一 `logic_status/state` 映射，
  未识别显示「未识别」，面板不再出现 `(未迁移)`；收益展示改为「有数就展示」。
- 发布：hash `58e361ded868`；kernel `cQUDcBUb4i`；docs `4rXMuZMq0U`；离线包 `YXHkcJiL84`；
  APK vc41 / 9.8.261214 / 373,232 B / sha256 `c6647389927a…` / `IXZotwrJuO`。
- 回归：单元 7 套全过、空库 0→21 compare 一致、phase3b post 全过、v95 21/21、v97 56/56、publish 45/45。
