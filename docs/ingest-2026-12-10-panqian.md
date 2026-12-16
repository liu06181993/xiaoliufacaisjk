# 12/10 盘前资料入库与数据日更（v5.1.261210 / versionCode 19）

数据日：**2026-12-10**。资料：`ingest/raw/2026-12-10_盘前热点事件与昨日复盘.md`
（用户上传纯文本，62 464 B / 23 382 字符 / 688 行；不是 HTML，未伪造 HTML 或 URL）。

---

## 1. 入库口径与结果

| 项 | 值 |
|---|---|
| notes | 20 → **21**（`id=21`，`date=2026-12-10`，`type=盘前纪要`，`importance=4`） |
| 标题 | `2026/12/10 (早) 盘前热点事件与昨日复盘` |
| 摘要 | 首字**「【AI 摘要·未核验】」**，逐段列明五大块 |
| 证据级别 | `evidence_level=rumor`、`confidence=0.5`（沿用既有口径）、`review_status=pending` |
| sources | `id=5616`，`kind=用户上传`、`publisher=未标注`、`credibility=C`、**`url=NULL`（不编造）**、`locator=2026-12-10_盘前热点事件与昨日复盘.md` |
| 判重 | `notes.fingerprint = sha256(正文) 前 20 位` = `9303b95152f07c776ade`；`sources.fingerprint` 用 `sha256("src|"+正文)` 前 20 位 |
| excerpts | 2 594 → **2 748**（**+154 段**，逐字照录，`content[start:end] == text` 自校验 154/154） |
| note_stocks | **242 只**（334 条提及） |
| note_concepts | **44 个**（137 条提及） |
| conflicts | **0 条新增**（见 §4：两条都判为进展补充） |

摘录在资料内的分布：开篇（昨日热点 + 行业要闻）10 段、昨夜发酵 19 段、个股新增概念 9 段、
重要财经信息·热点聚焦 16 段、昨日强势板块·复盘与个股纪要 100 段。

## 2. 实体识别：只用库内精确名 + 两条代码反查对照

- 词典就是库内 **5 585 只股票 + 432 概念**，规则沿用 `tools/extract_excerpts.py`：
  `norm_name`（去空白、全角转半角）、`strong_context`（条目位/公司后缀/并列枚举）、
  `AMBIGUOUS` 与地名设施型名必须强语境、ASCII 词边界。
- 文本里两只库内查不到，按 002739 / 688201 **反查库内现名**后建立显式别名（只用于「资料提及」，不写 `stock_concepts`）：

| 文本名 | 代码 | 库内现名 | 依据 |
|---|---|---|---|
| 万达电影 | 002739.SZ | **儒意电影** | 按 002739 反查，库内该代码现名为「儒意电影」（更名） |
| 信安世纪 | 688201.SH | **ST信安** | 按 688201 反查，库内该代码现名为「ST信安」（被实施风险警示） |

- 两条附加规则（本轮新增，已写进 `ingest/build_2026-12-10_panqian.py` 注释）：
  1. **段首独立名称行当小标题**：`综艺股份`、`均胜电子：`、`宁波东力`、`中国长城`、`海光信息`、`量子科技`、`智能电网`、
     `光刻机：奥普光电` 这类 4–6 字短行会被 `MIN_LEN=18` 丢掉，但它们下面那段正是讲这只票/这个概念；
     判定条件很硬——整行去掉命中实体与分隔符后必须什么都不剩，才算标题（共 9 行归并）。
  2. **短但带内容的枚举行照录**：`1、华为昇腾（苏州科达、慧博云通）`、`其他相关公司：飞荣达、朗信电气等`
     这类 ≥8 字且含分隔符的短行直接作为摘录（共 15 行），否则「个股新增概念精选」8 条会整块丢失。

## 3. 老数据零改动（硬校验）

- 入库前对 `excerpts`（id 升序、含 offsets/text）做 sha256：`d45861633b12f538…`；入库后对 `nid<=20` 重算：**同一哈希、同 2 594 条**。
- `note_stocks` / `note_concepts` 里 `nid<=20` 的行与入库前逐行相等（3 073 / 596 条）。
- 导出后 `docs.json` 里 `nid<=20` 的摘录与上一版包逐字段比对（id / nid / seq / char_start / char_end / text）：**完全一致**。
- `stock_concepts` 一条未动；`Http.java`、`adjustResize + height:100%` 未动；UI 文案未加 emoji（原文里的 1️⃣2️⃣ 一字不改保留）。

## 4. 与旧资料的进展关系（不写 conflicts 的理由）

| 旧资料 | 旧表述 | 本篇表述 | 判定 |
|---|---|---|---|
| note 18（12/9 NDAA/英伟达） | Scott 已完成最后签字、三项纳入 NDAA；协商文本**预计** 12/8–11 公开；12/15–18 投票；总统签署 | 众议院**已公布** FY2027 NDAA 最新文本，MATCH / Chip Security Act / BLADE Act 纳入；**仍处立法推进阶段**，需国会表决+总统签署。12/9 复盘补：预计 12/10–11 众议院全院表决、12 月中旬参议院表决、圣诞前签署 | **进展补充**（「计划公开」→「文本已公布」），非互斥 → 只记 changelog |
| note 19（12/9 晚） | 预期：12 月加息 25bp 无悬念，2027 点阵图中位数加 2 次 | 落地：加息 25bp 至 4.00%–4.25%，预测中值显示 2027 年再加 50bp（=2 次） | **预期→兑现**，非互斥 → 只记 changelog |

两条补充都写进 `changelog`（`entity_type=note`，`entity_id=18/19`，`action=update`，`reason` 写明「进展补充/预期兑现，非互斥，不建 conflicts」）。

## 5. 产出与 hash

| 产物 | 大小 | 短链 |
|---|---|---|
| kernel（hash `57912c7003d4`，`docs_url` 已回填） | 1.02 MB raw / 157.2 KB gz | `https://aka.doubaocdn.com/s/4uhc9d37NY` |
| docs（notes 21 / excerpts 2 748 / covers 2） | 2.62 MB raw / 920.8 KB gz | `https://aka.doubaocdn.com/s/c9gs2dD0K2` |
| offline 全量包（kernel+docs+47 片） | 8.74 MB | `https://aka.doubaocdn.com/s/SIkTF2uv2Z` |
| 47 分片 | 21.59 MB / 7.65 MB gz | 内容未变，沿用 `sync/mobile/urls_1210.json` 里 12/10 首版链接 |
| xlsx | 13.73 MB（63 352 行明细） | `excel/同花顺概念成分股_2026-12-10.xlsx` |
| APK | 194 750 B，MD5 `bf14fc65a2e1cc4edef2127d31a54a44`，versionCode 19 | `https://aka.doubaocdn.com/s/ifVcWaqeF8` |

`hash_all` 覆盖 kernel（去 hash 字段）+ docs + 47 分片，`inject_shards.py` 回填 URL 后重算：
`dd28e5e65571 → 57912c7003d4`。

**顺带修掉一处可复现性缺陷**：导出时 `gen` / `generated_at` 原来写 `time.strftime`、gzip 原来带当前 mtime，
同一份库重导一次 hash 就飘、分片字节也变。现在 `gen` 取「库内最新 `updated_at`」（当前 `2026-12-10 21:08:11`）、
gzip 统一 `mtime=0`：连续两次导出 **hash 相同、分片与 docs 的 md5 相同**（已实测两次）。

## 6. 回归（11 个脚本，290 条断言，0 失败）

| 脚本 | 结果 | 脚本 | 结果 |
|---|---|---|---|
| verify_ux_v33 | 40/40 | verify_guard_v38 | 16/16 |
| verify_sync_v34 | 31/31 | verify_priority_v41 | 13/13 |
| verify_focus_v35 | 17/17 | subinput/verify_input_v36 | 46/46 |
| verify_keyboard_v36 | 18/18 | subime/verify_ime_v36 | 37/37 |
| verify_clearbtn_v37 | 33/33 | regress_v36/verify_chain_v36 | 24/24 |
| verify_v51_perf | 15/15 | verify_migration_v51 | 本轮跳过（`/tmp` 里 v4.1 旧包备份已被清理；迁移代码未改，上一轮 6/6 绿） |

脚本随数据更新的断言：`verify_priority_v41` 的 P2/P3（时间线首条改为 12/10 早 note 21；同日倒序 21→20→19→18→17）；
各脚本里 hash/URL/摘录数常量改为 `57912c7003d4` / 新短链 / 2 748。

实测（12/10 终版，Chromium 412×915 DPR2）：装机占用 **1.0483 MB / 4 键**（日更前 0.9996 MB）；
cid=62 render **77.0 ms**、cid=152 **108.3 ms**；冷启动到首屏 **68–152 ms**；同 hash 再同步 usage 增量 **0.0000 MB**；
links 63 352+14、excerpts 2 748、notes 21、偏移 2 748/2 748 全对。

## 7. 复现

```bash
cd /home/user/Doubao/chats/38459202879031810/stockdb
python3 ingest/build_2026-12-10_panqian.py --dry-run   # 只看统计，不写库
python3 ingest/build_2026-12-10_panqian.py             # 写库（同指纹自动跳过，幂等）
python3 tools/export_mobile.py                         # kernel/docs/47 片（gen 确定 → hash 稳定）
python3 tools/inject_shards.py sync/mobile/urls_1210.json <docs_url>
python3 tools/export_offline_pack.py
python3 tools/export_excel.py
```

## 8. 待人工确认

1. `BLADE Act`：note 18 里第三项记的是「AI Overwatch 法案」，本篇写「BLADE Act」。若为同一法案改名/替换，需要人工确认后统一命名（本轮不擅自改旧资料、也不改原文）。
2. `万达电影 → 002739.SZ（儒意电影）`、`信安世纪 → 688201.SH（ST信安）`：按代码反查确认，若你认为应保留旧名写法，请指出，我改的是「别名表」而不是库内 `stocks.name`。
3. 未识别（库内确实没有，均**未**凭印象映射）：布鲁可、安徽建工、泓毅股份、优邦科技、华昇迈／华晟迈（原文两种写法，同一实体）、
   银河通用、智元、超聚变、宝德、问天量子、神州龙芯、飞腾、酷尔芯、中科摩通、长坂科技（后 9 个多为未上市或子公司）。
4. 文中「獐子岛华、天酒店」是原文的连写/错字（应为獐子岛、华天酒店），照录未改，因此 `獐子岛` 未按强语境入摘录（宁缺毋滥）。
