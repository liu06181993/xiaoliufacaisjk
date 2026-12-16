# 概念成分修复脚本（2026-12-11 / v9.4）

这批脚本就是 v9.4 那次「概念 0 只成分」修复的实际执行体，按顺序跑即可复现。
全部幂等：`INSERT OR IGNORE`，已有「股票×概念」关联一律不动；只补缺失、只对齐计数。

## 执行顺序

```bash
cd /home/user/Doubao/chats/38459202879031810/stockdb

# 0) 备份（每次写库前必做）
cp db/stock.db backup/stock_$(date +%F)_pre_concept_fix.db

# 1) 补成分：同花顺板块页整板（≤5 页即完整）+ F10 全量重抓结果 + 东财沪深港通/两融标的
python3 tools/concept_fix_1211/apply_1_boards.py --dry     # 先试算
python3 tools/concept_fix_1211/apply_1_boards.py           # 写库（batches + history）

# 2) 研报正文点名个股（读 /tmp/extract_b.json）
python3 tools/concept_fix_1211/apply_2_text.py --dry
python3 tools/concept_fix_1211/apply_2_text.py

# 3) 重复概念合并（液冷→液冷服务器、MLCC→MLCC概念、固态锂电池→固态电池、后量子加密→PQC）
python3 tools/concept_fix_1211/apply_3_merge.py --dry
python3 tools/concept_fix_1211/apply_3_merge.py

# 4) 无成分概念挂相关概念 + ext.stock_count 对齐
python3 tools/concept_fix_1211/apply_4_rel_meta.py
```

## 依赖的文件（输入）

| 文件 | 内容 | 怎么来的 |
| --- | --- | --- |
| `/tmp/boards_fix.json` | 467 个带 board_code 概念的分页探测与整板抓取结果 | `python3 /tmp/boards_fix.py`（一次性脚本，见 CHANGELOG v9.4） |
| `ingest/ths/concepts_full.jsonl` | F10 三组解析结果（每行一只股票） | `python3 tools/concept_fix_1211/ths_full_crawl.py 5 0.5` |
| `/tmp/em_boards.json` | 东财 沪股通/深股通/融资融券 标的全量 | 见《数据库说明》2.3 的 curl 命令 |
| `/tmp/extract_b.json` | 42 个研报概念的被点名个股 + 原文 basis | 文本抽取（basis 逐条 grep 原文校验） |

## 补抓（被限流时续跑）

```bash
# F10 全量反向抓取：断点续抓，写入 ingest/ths/concepts_full.jsonl
python3 tools/concept_fix_1211/ths_full_crawl.py 5 0.5

# 板块页 partial/fail 补抓（>5 页会撞登录墙，只能拿到前 50 只）
python3 tools/concept_fix_1211/retry_boards.py
```

## 注意

- `apply_1_boards.py` 里的 44 个「≤5 页板块」是**完整**名单；>5 页的板块因同花顺匿名只给前 5 页，只能补到 50 只，属已知缺口。
- 合并脚本会删除 from 概念行，删前把 note/event/excerpt/report/stock/relation 引用全部迁到 to，并在 `changelog` 写 `action=delete` 记录，可从 `backup/` 回滚。
