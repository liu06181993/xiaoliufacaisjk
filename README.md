# 发财数据助手

**本地优先的 A 股个人投研工具：Android 客户端 + Python / SQLite 数据管线。**

覆盖概念题材、股票行情与估值、研报与复盘资料、每日机会推荐、银行股息分析。App 把数据保存在手机本地（IndexedDB），通过固定版本清单按需同步；不依赖账号体系，也不是行情交易软件。

[![Platform](https://img.shields.io/badge/Android-7.0%2B-3DDC84?logo=android&logoColor=white)](#快速开始)
[![Version](https://img.shields.io/badge/version-v9.15.261216-blue)](CHANGELOG.md)
[![License](https://img.shields.io/badge/license-MIT-green)](LICENSE)

## 主要功能

- **概念板块**：全市场概念与成分股，支持龙头股筛选、入选理由与来源回溯；概念分片按需下载，不占首屏流量。
- **股票研究**：指数概览与行情明细、个股估值与财务、公司业务、龙虎榜、概念关联、资料与时间线、机构研报观点和摘录。
- **资料库**：盘前纪要、每日复盘、调研纪要、研报等原文入库；自动提取摘录与实体关联，支持全文搜索与时效到期自动移除。
- **机会推荐**：规则化评分流水线，区分「推荐 / 观察 / 风险」，给出评分明细、支持与反对证据、数据质量说明和追踪记录；只展示最新批次。
- **银行股息分析**：42 家 A 股上市银行的股息率中位数、分银行明细、近三年股息率走势与月度行情。
- **可靠同步**：版本化本地存储、SHA-256 全链路校验、先写新版本再原子切换、损坏自动回退上一版本、支持离线全量包导入。

![系统架构](docs/img/architecture.svg)

## 快速开始

### 1. 下载安装

- **Android APK（v9.15.261216，versionCode 52，约 268 KB，Android 7.0+）**：
  [GitHub Releases 下载页](https://github.com/liu06181993/xiaoliufacaisjk/releases/tag/v9.15.261216)（文件：`xiaoliufacaisjk-v9.15.261216.apk`）
- SHA-256：`c133dc25c4185e8e4284499e714e90a29a4d88e2436ec01f81ae13648f939179`

> 当前发布的 APK 使用 debug 签名，便于个人安装体验；正式分发请使用自己的 keystore 重新签名 `assembleRelease`。

允许浏览器/文件管理器「安装未知来源应用」后安装即可。首次打开是空库，需要同步一次数据。

### 2. 同步数据

1. 底部进入 **设置 → 数据同步 → 立即同步**；也可以直接点设置页「数据同步」右侧的「立即同步」。
2. 同步入口已固定为版本清单：`https://cdn.jsdelivr.net/gh/liu06181993/stockdb-manifest@main/manifest.json`，无需手工更换链接。
3. 等待同步完成即可使用；提示「已是最新」说明当前已是该数据版本。

如果网络访问 jsDelivr 不畅，可下载离线全量包后在 **设置 → 导入数据文件** 中选择：

- 离线包（full.ndjson.gz，约 16 MB）：<https://aka.doubaocdn.com/s/4ofKVoDXWT>

同步与导入都有 SHA-256 校验：损坏的包不会覆盖手机上已有的数据版本。

### 3. 数据与更新方式

- 数据更新与 App 发版**解耦**：清单指向新的 kernel/docs/分片/离线包后，旧版 App 点同步即可获取新数据，无需重装 APK。
- 最新数据日：`2026-12-15`，发布标识：`2fa486ac4992`（股票 5,585 只、概念 505 个、研报 1,053 篇、资料 32 篇）。
- 当前数据为离线快照，不是实时行情；交易时间请以交易所和券商软件为准。

## 从源码构建

环境要求：

- JDK 17
- Android SDK Platform 34、Build-Tools 34
- Gradle 8.7（仓库的 `gradlew` 首次运行会自动恢复 wrapper jar；也可使用系统安装的 Gradle 8.7）
- Python 3.10+（仅数据脚本需要；建议 `akshare`、`playwright` 等按具体脚本安装）

```bash
cd android
export JAVA_HOME=/path/to/jdk-17
export ANDROID_HOME=/path/to/android-sdk
./gradlew assembleDebug
```

Windows 使用 `gradlew.bat assembleDebug`。产物位于 `android/app/build/outputs/apk/debug/`。

> 说明：`android/gradle/wrapper/gradle-wrapper.jar` 以 `gradle-wrapper.jar.b64` 文本形式保存，`gradlew` / `gradlew.bat` 会在首次运行时自动还原，避免仓库提交二进制文件；Android 启动图标也全部使用矢量资源。已在干净源码副本上实际执行 `assembleDebug` 验证通过。

## 数据管线（进阶）

仓库只包含源代码、脚本、配置和文档；数据库（`db/stock.db`）、导出包（`sync/`）、备份（`backup/`）和构建产物不入库，可按需在本地重新生成。

```bash
# 1) 从空库建到最新 schema
python3 tools/db_migrate.py up --db db/stock.db --fresh

# 2) 采集/入库（示例：行情、研报、资料）
python3 ingest/market/pull.py --date YYYY-MM-DD
python3 tools/report_agent/collect_eastmoney.py --begin YYYY-MM-DD --end YYYY-MM-DD --out /tmp/reports.json

# 3) 跑机会推荐日批
python3 tools/opportunity/run_daily.py --date YYYY-MM-DD

# 4) 导出移动端数据并发布
python3 tools/export_mobile.py
python3 tools/publish_package.py precheck sync/mobile/urls_<日期>_<版本>.json --docs <docs_url>
python3 tools/publish_package.py finalize sync/mobile/urls_<日期>_<版本>.json --docs <docs_url>
python3 tools/publish_package.py postcheck --kernel <kernel_url> --min-reports 800
python3 tools/publish_manifest.py --publish sync/mobile/publish_<hash>.json \
  --kernel <kernel_url> --offline <offline_url> --docs <docs_url> \
  --version-name 9.15.261216 --purge
```

详细流程、字段和硬性门槛见：

- [App 使用说明](docs/App使用说明.md)
- [架构设计文档](docs/01_架构设计文档.md)
- [数据发布流程](docs/v9.6_发布流程.md)
- [版本记录](CHANGELOG.md)

## 目录结构

```text
.
├── android/                 Android 工程（WebView + 原生桥 + 前端资源）
│   ├── app/src/main/assets/www/   前端页面、样式与逻辑
│   ├── app/src/main/java/         原生桥与 HTTP 封装
│   └── verify/                    Playwright / Chromium 回归测试
├── ingest/                  行情、银行股息、资料入库脚本与原始资料样例
├── tools/                   数据层、导出、发布、机会推荐、研报与修复工具
├── db/schema/               数据库迁移 SQL 与版本清单
├── phase3b/sql/             阶段三迁移与触发器 SQL
├── config/                  评分与质量配置
├── docs/                    架构、数据契约、使用说明与图示
├── CHANGELOG.md             版本与发布记录
└── LICENSE                  MIT License
```

## 数据来源与免责声明

- 数据来自公开渠道的披露与整理，包括同花顺概念资料、腾讯/搜狐/深交所行情接口、东方财富研报与龙虎榜、巨潮/新浪等公开信息，以及用户整理入库的复盘/盘前资料。
- 本项目仅用于个人学习、研究与信息整理，**不构成任何投资建议**。评分、机会推荐、银行股息分析均为规则化整理结果，不代表未来收益；据此操作风险自担。
- 数据可能存在延迟、缺失或口径差异，页面会标明数据日、来源与缺失原因；请以交易所、上市公司公告及券商行情为准。
- 第三方数据与内容的权利归原权利人所有；本项目不授予第三方数据的再分发权利。如认为内容侵犯权益，请通过 GitHub Issues 联系处理。
- 软件按「现状」提供，不提供任何明示或默示担保；详见 [LICENSE](LICENSE)。
