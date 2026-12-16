# 行情采集套件 ingest/market（快照模式，schema v11）

只采集**目标交易日当日快照**，不积累历史；每轮跑完删除其他日期的旧行。
金额统一「元」，成交量统一「手」；缺失一律 NULL，禁止 0 顶替/前值填充。

## 用法

```bash
# 全量（个股 + 指数 + 龙虎榜）
python3 ingest/market/pull.py --date 2026-12-10

# 单组：quotes | index | lhb（可逗号组合）
python3 ingest/market/pull.py --date 2026-12-10 --only quotes
python3 ingest/market/pull.py --date 2026-12-10 --only index,lhb

# 只抓取解析打印，不写库、不写 crawler_runs
python3 ingest/market/pull.py --date 2026-12-10 --dry-run

# 抽样健康校验（默认关；不入库抽样行、不阻塞全量）：每板块 N//5 + 龙虎榜前20 + 8指数
python3 ingest/market/pull.py --date 2026-12-10 --sample 200 --sources sina,sohu

# 自定义 DB
python3 ingest/market/pull.py --date 2026-12-10 --db /path/stock.db
```

## Adapter（一个文件一个源，统一 fetch/parse/save）

| 文件 | 角色 | 目标表 | 说明 |
|---|---|---|---|
| `adapters/tencent_quotes.py` | 个股主源 | quotes_daily | qt.gtimg.cn，60 只/批；v[44]/v[45] 流通/总市值(亿)×1e8 |
| `adapters/sohu_quotes.py` | 个股第二源（交叉校验） | quotes_daily | q.stock.sohu.com/hisHq，100 只/批；仅 SH/SZ，无 BJ |
| `adapters/tencent_index.py` | 指数主源 | index_daily | 8 只宽基：上证/深成/创业板/科创50/沪深300/中证500/中证1000/北证50 |
| `adapters/sohu_index.py` | 指数第二源（交叉校验） | index_daily | 同上 |
| `adapters/szse_index.py` | 指数第三源（三源判定） | index_daily | 深交所 api/market/ssjjhq/getHistoryData，仅深市 399001/399006 |
| `adapters/eastmoney_lhb.py` | 龙虎榜主源（唯一权威源） | lhb | datacenter-web 明细 + 买卖前五席位 |

## 校验阈值

- 个股两源交叉校验（同码）：收盘价相对差 ≤0.5%；成交额相对差 ≤1%；涨跌幅绝对差 ≤0.1pp。
  任一超阈值 → 两源均不入库，差异写 `conflicts` 表（entity_type=quote）。
- 指数三源判定（`validate.cross_check_multi`，通用，不硬编码 399006）：
  1. 同一 (date,code) 收集到的源 ≥2 时做两两比较，阈值同上（收盘 0.5% / 额 1% / 涨跌幅 0.1pp）；
  2. 存在一对通过阈值 → 取**差额最小**的那一对为一致值入库，`verified=1`，`source_id` 记该对中优先级最高成员，
     `crawler_runs`/报告注明是哪两个源一致；
  3. 未入选的第三源写 `conflicts`（entity_type=index，field=three_way_outlier，含三方数值与两两差额，
     resolution 留空待人工），留痕但不阻塞入库；
  4. 三源互不一致（无任何配对通过阈值）→ 整条不入库，写 field=three_way_disagree，报告列三方数值与两两差额；
     **不得为凑条数放宽 1% 成交额阈值。**
- 个体校验：
  1. `|pct_chg - (close/prev_close-1)*100| < 0.05`；
  2. 均价 `amount/(volume*100)` ∈ `[low*0.98, high*1.02]`；
  3. `total_mv >= float_mv`，违反整条不入库。
- 单源覆盖：`verified=0`；两源/三源配对一致：`verified=1`。

## 龙虎榜（lhb）权威口径

**龙虎榜以交易所披露为唯一权威源；多源仅作金额复核，不作准入条件。**

- 东财 datacenter-web 的龙虎榜明细为交易所公开披露的汇总，认定为权威：**单源即入库并展示**。
- 每行 `verified=0` 保留（仅作来源/校验状态留痕），**不作为隐藏或准入条件**；采集与读取链路
  均不按 `verified` 过滤、降级或隐藏 lhb 行（已核查 `eastmoney_lhb.py` 与 `run_lhb`，
  无 `verified` 过滤分支，仅做 pct/均价/市值个体校验，lhb 行缺相应字段时自动跳过）。
- 不引入第二源做准入；如日后加源，仅用于金额复核，不改变单源入库结论。

## 字段与单位口径（写死，parser 内断言）

| 字段 | 单位 | 口径 |
|---|---|---|
| close/open/high/low/prev_close | 元 | 价格保留两位，不复权 |
| volume | 手 | 腾讯 688/689 字段6为股需 ÷100；新浪原始为股 → `round(raw/100,2)`；搜狐即手；其余即手 |
| amount | 元 | 腾讯 f[35] 精确元 / 回退 f[37]万元×1e4；搜狐万元×1e4；**新浪无 amount 字段，恒 NULL，不参与成交额校验** |
| pct_chg | % | 腾讯 f[32]；新浪由末两根收盘推算；搜狐 hq[4] |
| turnover | % | 换手率 |
| total_mv / float_mv | 元 | 腾讯 f[45]/f[44] 亿×1e8；断言 total_mv ≥ float_mv |
| dividend_yield | — | 各源均无 → NULL，不自算 |

- **一律不复权**（采集快照，不做前/后复权）。
- 指数成交额单位为**元**（不是亿元）；指数不做抽样，8 只全查。

### 抽样校验分源口径（拍板 A，分源分别计算）

- **新浪抽样（sina_quotes）**：只比 收盘相对差 ≤0.5%、成交量(手)相对差 ≤1%、涨跌幅绝对差 ≤0.1pct；
  新浪 KLineData 无 amount 字段，故该源**不参与成交额校验**。
- **搜狐抽样（sohu_quotes）**：三字段完整比对 收盘 ≤0.5% / 成交额 ≤1% / 涨跌幅 ≤0.1pct。
- 一致率分别统计 `sina_pass_rate` / `sohu_pass_rate`，**分别判阈值**；任一源不一致率 >0.5%
  （即 fail_rate>0.5%）→ 停批，`crawler_runs.status='failed'` 并写明原因，不合并成一个数掩盖。
- 三家都覆盖的样本，成交额只做「腾讯 vs 搜狐」两源比对，新浪不参与该项（报告注明）。
- 覆盖门槛：某源成功样本 < 计划抽样数 50% → 该源本轮判「不可用」，一致率只按实际成功样本算，
  报告显式标覆盖率不足，**禁止写成「一致率100%」或默认通过**；抽样请求失败按缺失计，
  不阻塞腾讯全量入库，仅在 crawler_runs 记 failed 数。

## 口径备注

- 科创板 688/689 腾讯字段 6 单位为**股**，入库前 ÷100 转「手」；其余板块即手。
- 股息率两源均无 → `dividend_yield=NULL`；不做自算。
- 龙虎榜席位：拿不到明细 `buy_seats_json/sell_seats_json=NULL`（未知）；源头确认空才写 `'[]'`。
- 原始响应留存 `ingest/raw/market/<date>/<adapter>/<page>.json|txt`，不进 sync 包。
- 可重入：同 (date,code) 重跑 UPSERT 覆盖，不翻倍。

## 备查坑（不入生产路径）

- **akshare**：`stock_zh_a_hist` 已改名为 `stock_zh_a_hist_em`（东财封装）；旧名调用会报改名/限流。
- **pytdx 1.72**：直连行情服务器约 25ms，但公共节点无 SLA、二进制协议；
  握手包 0x1899 解析错位，需 `need_setup=False` 手工发 0x1893 绕过；**只作离线核对工具，不作生产源**。
- 不可用源（勿重试）：`hq.sinajs.cn` 403；`web.ifzq.gtimg.cn` WAF 501；`push2/push2his.eastmoney.com` 域名级不可达/限流；
  雪球 v5 需 cookie（400016）；同花顺 `basic.10jqka.com.cn` 403。腾讯只用 `qt.gtimg.cn` 实时快照这一条。
