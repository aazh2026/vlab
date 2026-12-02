# 净资产计算规范

> 状态：**Phase 5d 已实现**（确定性引擎见 `src/vlab/domains/wealth/valuation.py`，
> 口径版本 `wealth-1`；装配与快照见 `src/vlab/application/wealth.py`；
> Golden Test 见 `tests/test_wealth_engine.py`）。

## 1. 计算目标

给定一个**估值日** `t` 和一个**数据修订版本** `data_revision`，产出可复算的：

- 总资产 `TotalAssets(t)`
- 总负债 `TotalLiabilities(t)`
- 净资产 `NetWorth(t)`
- 以及逐项分解（每一项资产、每一项负债、币种、来源、时间、汇率）

## 2. 主公式

```
NetWorth(t) = TotalAssets(t) − TotalLiabilities(t)

TotalAssets(t)     = Σ_i  Value_i(t) × Ownership_i × FX_i(t)
TotalLiabilities(t) = Σ_j  Balance_j(t) × Ownership_j × FX_j(t)
```

其中：

- `Value_i(t)`：资产 i 在 t 的**本币估值**（来自估值策略选出的那条 valuation）
- `Ownership_i`：资产 i 的持有比例（默认 1）
- `FX_i(t)`：资产币种 → 本位币在 t 的汇率
- `Balance_j(t)`：负债 j 在 t 的**本币余额**（来自 `liability_snapshots`）
- `Ownership_j`：负债 j 的持有比例（默认 1）—— **Phase 7 起真的参与计算**：
  联名房贷只算你那一部分（以前领域模型没有这个字段，值恒为 1，等于按 100% 入账）

**本币 = 本位币时 `FX = 1`**，不查汇率表。

## 3. 历史净资产的计算顺序

```
Historical Wealth Calculation
  |
  +-- Select as-of date t
  |
  +-- Reconstruct asset quantities      ← 从 transactions 重建（不用当前持仓）
  +-- Select valid valuation            ← 估值策略选出 t 时点那条
  +-- Select valid liability balance    ← liability_snapshots 中 as_of_date <= t 的最近一条
  +-- Select historical FX rate         ← t 时点可得的那条
  |
  +-- Convert to base currency
  +-- Calculate total assets / liabilities / net worth
```

**三条禁止**：

1. 不得用当前持仓数量算历史资产价值。
2. 不得把当前价格当历史价格。
3. 不得把缺失估值/汇率填 0。

## 4. 估值选择策略

同一资产同一天可能有多条估值（人工 + 行情 + 模型）。选择规则**可配置**，默认顺序：

| 优先级 | 条件 | 说明 |
|---|---|---|
| 1 | 用户明确指定的有效估值（`method='MANUAL'` 且未过期） | 人工优先，自动估值不得覆盖 |
| 2 | 用户认可的数据源估值（`method='MARKET'` 且 `quality_status='OK'`） | 有 `source` 与 `fetched_at` |
| 3 | 其他自动行情估值 | 同一 instrument 的其他来源 |
| 4 | 模型估值（`method='MODEL'`） | 兜底 |

实现为策略对象（`ValuationSelector`），不是散落的 `if`。
策略输出必须同时给出**为什么选这条**（`reason`），以便 UI 解释"这个数字从哪来"。

## 5. 缺失与陈旧的语义

| 情况 | 处理 | 在结果中的呈现 |
|---|---|---|
| 无估值 | 该资产**不计入** TotalAssets，但列入 `unvalued_assets` | 资产负债表上单列「待估值」，不显示为 0 |
| 行情陈旧（超过阈值） | 用最后已知价计算，但 `quality_status='STALE'` | 显示"数据已过期 N 天"警告 |
| 汇率缺失 | 该项**标记未完成估值** | 列入 `unvalued_assets`，原因 = `missing_fx` |
| 汇率陈旧 | 用最后已知汇率，`fx_rate_date` 记录真实日期 | 显示汇率日期 |

**关键**：缺失项不参与合计，但**必须出现在快照里**（`wealth_snapshots.unvalued_assets`）。
否则"总额看起来对"会掩盖"其实少算了一项"。

## 6. 双时间轴与两种视图

| 视图 | 过滤条件 | 回答的问题 |
|---|---|---|
| Actual Historical View | `recorded_at <= 查询时点` | 当时真的能算出什么 |
| Restated Historical View | 不限制 `recorded_at` | 现在回头看应该是什么样 |

V1.0 实现 Actual 基础能力；两种视图共用同一套计算函数，只是传入不同的过滤条件。

## 7. 变化归因

财富变化必须拆成两类来源，否则"我赚了 10 万"这句话没有意义：

```
ΔNetWorth(t1 → t2) = 市场变动 (market effect)
                    + 外部现金流 (cash flow effect)
                    + 汇率变动 (fx effect)
                    + 其他重分类 (reclassification)
```

- **市场变动**：同一持仓数量下，价格/估值的变化。
- **外部现金流**：期间发生的存取、买入卖出、分红、红利。
- **汇率变动**：外币资产的汇率变化贡献（按本位币计价）。
- **重分类**：账户间转移、资产重分类等不影响总资产的事件。

恒等式（必须由测试断言）：

```
NetWorth(t2) − NetWorth(t1) = market + cashflow + fx + reclassification
```

## 8. 金额与精度

- 领域层一律 `Decimal`。
- 中间计算**不舍入**；只在输出边界按币种规则舍入（现金类 2 位，净值/比率 6 位）。
- 汇总顺序固定（按 `asset_id` 排序），保证**同样输入得到同样输出**（可复算的前提）。
- 浮点只允许出现在展示层（JSON 序列化成数字前的最后一次转换）。

## 9. 年化口径

| 场景 | 口径 |
|---|---|
| 财富 CAGR | **自然日 365 天**（`NetWorth(t2)/NetWorth(t1)` 的 `^(365/days) − 1`） |
| 现有回测指标 | 交易日 244 天（`metrics.py:17`） |

两者**不混用**。跨口径比较是错的。

> 现有 `metrics.py:21-23` 的 `_clean` 会**丢弃非正点**。财富域**禁止**这种清洗：
> 净资产序列含 0 或负值时必须原样参与计算，并在结果里说明。

## 10. Golden Test 基准

| 资产 | 数量/金额 | 币种 |
|---|---|---|
| 银行存款 | 500,000 | CNY |
| 美股 ETF | 100 × 100 USD | USD |
| 港股 | 2,000 × 50 HKD | HKD |
| 上海房产 | 8,000,000 | CNY |

负债：房贷 2,000,000 CNY。汇率：USD/CNY 7.0、HKD/CNY 0.9。

```
TotalAssets     = 500,000 + 100×100×7 + 2,000×50×0.9 + 8,000,000 = 8,660,000
TotalLiabilities= 2,000,000
NetWorth        = 6,660,000
```

**测试必须由输入推导，不得硬编码中间结果。** 也不得靠"断言字符串相等"蒙混：
要断言的是 `net_worth == Decimal("6660000")`，而 `total_assets` 必须由明细加总得到。

> **更正（2026-12-01，Phase 5d）**：本节原先写的总资产是 8,870,000、净资产是 6,870,000
> —— **算错了，多了 210,000**（`docs/prd/V1_PRD.md` §7.1
> 同一处错数）。输入没变，是合计算错了：
> 500,000 + 70,000 + 90,000 + 8,000,000 = **8,660,000**。
> **输入是原始数据，合计是推导出来的** → 以输入为准。
> 实现见 `src/vlab/domains/wealth/valuation.py`（`CALCULATION_VERSION = "wealth-1"`），
> Golden Test 见 `tests/test_wealth_engine.py`。

## 11. 必测的边界情形

| # | 情形 | 期望 |
|---|---|---|
| T1 | 本位币资产 | `FX = 1`，不查汇率表 |
| T2 | 汇率缺失 | 列入 `unvalued_assets`，**不产生 0 值条目** |
| T3 | 行情陈旧 | 用最后已知价 + `STALE` 标记 + 天数提示 |
| T4 | 房产无估值 | 同 T2，**不默认当成零** |
| T5 | 负债无余额 | 标记数据缺失（不是 0 负债） |
| T6 | 账户间转账 | 总资产不变 |
| T7 | 买入 | 现金减少 + 持仓增加，净资产不变（除费用） |
| T8 | 分红 | 净资产增加（现金分红）或不变（再投资） |
| T9 | 修改本位币 | 历史净资产按新本位币重算，原始金额不变 |
| T10 | 同一 `data_revision` 重算 | 结果逐字节一致 |
| T11 | 负净资产 | 允许存在，不被 `_clean` 丢弃 |
| T12 | 恢复备份后重算 | 与备份前一致 |

## 12. 可复现性契约

快照必须记录：

- `data_revision`：输入数据的版本标识（建议用账本变更序号 + 行情缓存指纹）。
- `calculation_version`：计算口径版本（代码常量，变更时递增）。
- `calculated_at`：计算时刻。

三者合起来保证：**任何时候都能回答"这个数字是怎么来的、当时算的是什么"**。

这与现有 `report.py:469-471` 的 `generated_at` + `code_fingerprint` 是同一个思路的加强版。
