# 时效资料模型（v6.1.261210 起）

面向「只在几天内有效」的资料（当前唯一用例：A 股避雷针）。设计目标：**过期即消失**，不是灰掉、不是折叠，
而是从内存与本地库（IndexedDB）里真正删掉；而且同步 / 离线包再导入同一份数据也不会把它带回来。

## 一、两层时间，永不混用

| 字段 | 所在表 | 含义 | 例（2026-12-10 避雷针） |
| --- | --- | --- | --- |
| `event_date` | `alerts` | 事件本身发生的日期 | 解禁 2026-12-10（百奥赛图、沈阳机床）、2026-12-14（丰茂股份、永达股份、宁科生物）；风险监控 / 严重异动 2026-12-10 |
| `expire_at` | `notes` / `alerts` | 这篇资料（及其条目）在本机还能停留到什么时候 | 全部 `2026-12-17T00:00:00+08:00` |

`event_date` 只用于排序与「还剩 N 天」倒计时；`expire_at` 只用于过期剔除。两者互不推导——
解禁 12/14 的条目和 12/10 的条目一样，都在 12/17 00:00 一起消失。

## 二、常量

```
ALERT_TTL_DAYS = 7        # ingest/build_2026-12-10_yanxuan.py、tools/export_mobile.py
expire_at      = 发布日 00:00 + ALERT_TTL_DAYS 天
```

同一个常量随包下发，App 不写死：

- `kernel.meta.ttl_days = 7`
- `docs.meta.ttl_days = 7`、`docs.meta.alerts = 19`
- App：`ttlDays()` 读 `DB.meta.ttl_days`，缺失或非法时回退 `TTL.days = 7`

## 三、数据侧

`notes` 增列 `expire_at TEXT`（ISO 8601 带时区，**可为空**：空 = 永久资料，永不判过期）。

```sql
CREATE TABLE alerts (
  id INTEGER PRIMARY KEY,
  note_id INTEGER NOT NULL REFERENCES notes(id),
  kind TEXT NOT NULL,          -- 解禁 / 风险监控 / 严重异动
  level TEXT NOT NULL,         -- 高 / 中 / 低
  code TEXT,                   -- 库内现名对应的代码（未上市主体留空，只保留文字）
  name TEXT NOT NULL,
  label TEXT,                  -- 一行结论（如「45.28% / 145.7 亿」）
  detail TEXT,                 -- 补充说明
  event_date TEXT NOT NULL,    -- 事件日
  expire_at TEXT NOT NULL,     -- 失效时间（与 event_date 分开）
  source_id INTEGER,
  fingerprint TEXT UNIQUE,
  created_at TEXT,
  UNIQUE (note_id, kind, code, event_date)
);
CREATE INDEX idx_alerts_note   ON alerts(note_id);
CREATE INDEX idx_alerts_event  ON alerts(event_date);
CREATE INDEX idx_alerts_expire ON alerts(expire_at);
```

导出契约（`tools/export_mobile.py`）：`docs.alerts` 数组 + `docs.meta.alerts/ttl_days` + `kernel.meta.ttl_days` +
`kernel.meta.counts.alerts`；老库没有 `alerts` 表时导出 `[]`，不报错。

### 分级口径（本轮落库规则，后续同类资料复用）

- 解禁：占总股本 ≥50% → 高；25–50% → 中；<25% → 低。
- 风险监控：`*ST` 面值退市 / 债务逾期诉讼 → 高；公司澄清类（否认题材）→ 中；题材级风险 → 中；营收占比极小 → 低。
- 严重异动：10 日偏离值 ≥90% → 高；70–90 → 中。

## 四、App 侧行为（`app.js` 的 TTL 模块）

判据只有一个：`isStale(x) = expire_at 存在且 <= now`。

1. **过滤**：`getNote()`（详情入口）、`timelineOf()`（时间线 / 搜索）、`mergeDocs()`（导入）、统计计数，全部走 `isStale`。
2. **剔除**（`purgeStale()`）：启动（docs 落地后）、`visibilitychange` 回前台、每次同步收尾各扫一次。
   命中就删 `notes` / `note_stocks` / `note_concepts` / `excerpts` / `excerpt_stocks` / `excerpt_concepts` / `alerts`，
   重建索引与 `EXC` 摘录视图，然后**重写 `d7`**（盘上那份带过期条目的副本至此才真删），最后 `toast` 一次
   「N 项时效资料已到期，已移除」。N = 资料数 + 条目数（本轮实测 1 + 19 = 20）。
3. **不复活**：`mergeDocs()` 在入内存前就过滤 note / alert / excerpt，同步或离线包再导入同一份过期数据也进不来；
   导入时被拦掉的条数记在 `TTL.dropped`，用于「d7 里还留着，必须重写」的判定与一次性提示。
4. **解禁视图**：设置页「时效提醒」→ 按 `kind` 分组（解禁 / 风险监控 / 严重异动），解禁按 `event_date` 升序，
   标题旁标「还剩 N 天 / 今日解禁 / 已解禁」；资料详情页内嵌「时效条目」区块。
5. **设置页说明**：`时效资料（避雷针）发布 7 天后自动移除，原文不在本地留存`。
6. **迁移**：老包无 `expire_at`、无 `alerts` → 全部视为永久资料，不提示、不删除。

## 五、验收（`android/verify/verify_ttl.py`，12/12 通过）

| 断言 | 结果 |
| --- | --- |
| T1 TTL 常量 7 天（kernel / docs.meta / 页面） | PASS |
| T2 未过期可见（内存 / 时间线 / 代码索引 / 详情时效块 / 内嵌条目） | PASS |
| T2b 19 条 alerts 全部在有效期内 | PASS |
| T3 解禁按 event_date 排序（百奥赛图、沈阳机床 → 丰茂、永达、宁科）+ 倒计时 | PASS |
| T4 过期不可见（内存 / getNote / 时间线 / 代码索引 / 摘录 / 条目页空态） | PASS |
| T5 过期被删（d7 重写：notes 23→22、alerts 19→0、该 note 摘录 0、摘录总数 2785→2766） | PASS |
| T6 toast 只弹一次「20 项时效资料已到期，已移除」 | PASS |
| T7 同步不复活（过期包重现灌入 + mergeDocs 合成过期条目都被拦） | PASS |
| T8 老包（无 expire_at / 无 alerts）不误删、不提示 | PASS |
| T9 恢复 2026-12-17 后 note 与 19 条 alerts 全部回来 | PASS |
| F1 notes 23 / excerpts 2785 / alerts 19 / links 63352+14 | PASS |
| F2 全程无 console error / pageerror | PASS |
