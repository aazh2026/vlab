# 汇率换算规范

> 状态：Phase 4c **已实现**（回测侧：多币种对表 + 显式币种 + 缺失显式报告）。
> 账本侧（`fx_rates` 表、逐笔换算记录）仍待 Phase 5 的财富计算引擎落地。

## 1. 目标

让每一笔资产、负债、现金流在**本位币**下可加总，且**换算过程可追溯、可复算、缺失可见**。

## 2. 现状与差距（实测）

| Phase 0 时看到的情况 | 位置（当时） | 现在的落点 |
|---|---|---|
| 只有 USD→CNY 一对 | `data/fx_usdcny.json` | ✅ `engine.load_fx_table()` 读出缓存里**全部**货币对（文件名即货币对） |
| 币种靠代码前缀 `"us"` 推断 | `engine.py:189` `FX_PREFIXES = ("us",)` | ✅ `engine.ASSET_CURRENCY` **显式声明**；前缀只作导入建议，运行时不再据此决定币种 |
| 汇率前向填充 | `engine.py:243-256` `_fx_series` | ✅ `core.currency.InMemoryFxTable.lookup()`：前值填充，但**每条汇率带自己的日期**（`rate_date`），超过 `STALE_AFTER_DAYS` 标 `STALE` |
| **汇率缺失时静默不换算** | `engine.py:473` `conv.append((d, px * rate) if rate else (d, px))` | ✅ `engine.convert_to_base_currency()`：**没有汇率的日子不进序列**，并被计数、被报告 |
| 汇率为 0 被当成缺失 | 同上（`if rate` 真值判断） | ✅ 0 是**坏数据**：读文件时跳过并计数，`FxRate` 领域模型自己也拒 |
| 只有一套元数据 | `data/fx_usdcny_meta.json` | ✅ 每个货币对一份 `fx_<base><quote>_meta.json`，来源与点数随对报告 |

**当前状态一句话**：汇率是"一张按日期取值的表"，取不到就是取不到（`None`），
坏数据与缺失分开说，缺了多少天由报告讲明白。

## 3. V1.0 的模型

### 3.1 汇率是"某时点的值"，不是币种的属性

```python
@dataclass(frozen=True)
class FxRate:
    base_currency: str      # 原币
    quote_currency: str     # 目标币
    rate_date: date
    rate: Decimal
    source_id: str
    quality_status: str     # OK | STALE | SUSPECT
    retrieved_at: datetime
```

存储在 `fx_rates(base_currency, quote_currency, rate_date, rate, source_id, quality_status, retrieved_at)`。

### 3.2 显式币种

- `assets.currency`、`holdings.currency`、`transactions.currency`、`cash_flows.currency`、
  `liabilities.currency` 全部是 ISO 4217 三字码，**NOT NULL + CHECK**。
- **代码前缀推断只作为导入时的默认值建议**，不作为运行时依据。
- 任何金额没有币种 → 拒绝入库（不是一个"默认币种"）。

### 3.3 汇率对来自行情源

继续复用现有两个源：

| 源 | 用途 | 现状 |
|---|---|---|
| Frankfurter / ECB 参考汇率 | 主源 | 工作日频率；周末/假日沿用上一日（`datasource.py:191-195` 已注明） |
| Yahoo `CNY=X`（离岸） | 兜底 | 4 次尝试 + 429 退避（`datasource.py:233-242`） |

新增货币对时按需扩展取数；**每个汇率行都带 `source_id` 与 `retrieved_at`**。

## 4. 取汇率的规则

给定原币 `c`、目标币 `b`、日期 `t`：

```
1. 若 c == b → rate = 1，rate_date = t，source = "identity"
2. 查 fx_rates 中 (c, b) 且 rate_date <= t 的最近一条
3. 若无直接对 → 尝试三角兑换（经 USD 或本位币），取 2 跳路径，记录 path
4. 仍无 → 返回 None（**不返回 0，不返回 1**）
```

**取到的汇率必须携带它自己的 `rate_date`**，因为它可能不是 `t` 当天的价。

### 4.1 三角兑换

```
rate(c → b) = rate(c → u) × rate(u → b)
```

- 中间币固定选 USD 或本位币（可配置）。
- 三角兑换得到的汇率 `quality_status` 至少是 `STALE` 提示，并在快照里记录 `fx_path`。

## 5. 缺失的处理（核心）

### 5.1 绝不做的事

- 不用 1 代替缺失汇率（那是"假设币种相同"）。
- 不用 0 代替缺失汇率。
- 不把未换算的外币金额静默并入本位币合计。

### 5.2 正确的做法

| 场景 | 处理 | 呈现 |
|---|---|---|
| 估值日无汇率且无更早的 | 该项**不计入**合计 | 列入 `unvalued_assets`，原因 `missing_fx` |
| 汇率陈旧（超过 `STALE_AFTER`） | 用最后已知汇率计算 | 标注 `STALE` + 显示 `rate_date` 与滞后天数 |
| 汇率质量可疑（异常跳变） | 标记 `SUSPECT`，仍计算但告警 | 数据质量面板列出 |
| 汇率来源不可用（网络失败） | 沿用缓存，并更新 `retrieved_at` 不动 | 报告显示"来源未刷新" |

`STALE_AFTER` 建议：主要货币对 7 天，周末/长假顺延。阈值可配置（放 `app_settings`）。

## 6. 换算发生在哪一层

**只发生在计算引擎里**（`engines/currency`），不在领域对象里、不在 UI 里。

- 领域对象保存**本币金额 + 币种**。
- 计算引擎按估值日取汇率并换算，结果带上 `fx_rate` / `fx_rate_date` / `fx_source_id`。
- 快照里**存本位币合计 + 逐项本币与汇率**，可反算。

这保证"换一个本位币"只需要重算，不需要改历史数据。

## 7. 汇率影响必须被量化

现有项目已经有这个思路：`report["fx_check"]` 跑两遍回测（换汇 / 不换汇）并报告 CAGR 差。
V1.0 沿用并扩展：

| 检查 | 内容 |
|---|---|
| 汇率影响 | 换汇 / 不换汇的净资产差 |
| 汇率新鲜度 | 各货币对最后更新日期与滞后天数 |
| 三角兑换路径 | 哪些资产走了三角路径，路径是什么 |
| 缺失清单 | 哪些资产/负债在当前估值日无法换算 |

## 8. 数据质量披露

每一项自动估值在 UI 与 API 上都要能回答：

- 用的是哪一天的汇率？
- 哪个来源？
- 是直接对还是三角兑换？
- 滞后几天？

现有前端已有数据质量面板与 pass/warn/fail 三态（`report.py:888-918` 一带），
V1.0 复用同一套呈现方式，不另起一套。

## 9. 测试清单

| # | 情形 | 期望 | Phase 4c 状态 |
|---|---|---|---|
| X1 | 同币种 | `rate == 1`，不查表 | ✅ `test_the_same_currency_is_one` |
| X2 | 直接对存在 | 取到，携带 `rate_date` | ✅ `test_a_direct_pair_is_looked_up_by_date` |
| X3 | 只有更早的汇率 | 取到最近一条，标 `STALE` | ✅ `test_a_stale_rate_is_flagged_but_still_returned` |
| X4 | 完全无汇率 | 返回 `None`；**不产生 0 或 1** | ✅ `test_a_missing_rate_is_none_not_zero_and_not_one` |
| X5 | 三角兑换 | 结果正确，`fx_path` 被记录 | ✅ `test_a_cross_rate_goes_through_the_intermediate` |
| X6 | 汇率跳变异常 | 标 `SUSPECT` 并告警 | ⬜ 未做（需要"跳变异常"的判定规则） |
| X7 | 缺失汇率的资产 | 列入 `unvalued_assets`，**不进入合计** | ⬜ 账本侧未做（回测侧已做：不进净值曲线，见 `test_a_day_without_a_rate_has_no_base_price`） |
| X8 | 汇率源为 0 的行 | 视为**坏数据**，不得被当作"有效汇率" | ✅ `test_a_zero_rate_is_bad_data_not_a_missing_rate` 与 `test_a_zero_rate_is_rejected_by_the_model` |
| X9 | 换本位币重算 | 原始金额不变，历史按新本位币重算 | ⬜ 属 Phase 5 财富计算引擎 |
| X10 | 汇率元数据 | 每条汇率都有 `source_id` 与 `retrieved_at` | ✅ 读缓存时随对带出（`load_fx_meta`）；`retrieved_at` 由抓取侧写入 |
