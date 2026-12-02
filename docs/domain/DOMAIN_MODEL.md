# 财富领域模型

> 配套：[`../prd/V1_PRD.md`](../prd/V1_PRD.md)、[`../database/SQLITE_SCHEMA.md`](../database/SQLITE_SCHEMA.md)。
> 本文描述**领域对象与规则**，不是数据库表定义。

## 1. 分层地图

```
core/            通用值对象：Money、Currency、日期、错误、溯源
domains/
  wealth/        财富主体、资产负债表、净资产、历史快照
  accounts/      账户
  assets/        资产定义、分类、归属
  holdings/      持仓投影
  transactions/  交易
  liabilities/   负债与还款
  valuation/     估值
  cashflow/      现金流
engines/
  wealth/        净资产计算引擎（纯函数）
  currency/      汇率换算引擎
```

## 2. 核心值对象

### 2.1 Money

```python
from dataclasses import dataclass
from decimal import Decimal

@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str          # ISO 4217
```

规则：
- 金额必须 `Decimal`，禁止 float。
- 币种必须显式，禁止"无币种金额"。
- **禁止隐式跨币种运算**：两个不同币种的 Money 相加/相减 → 抛 `CurrencyMismatchError`。
- 跨币种必须显式调用 `CurrencyConverter.convert(money, target, as_of)`。
- 舍入规则集中定义（建议：中间计算不舍入，边界处按币种规则舍入到 2 位；全收益/净值类另用 6 位）。

### 2.2 Currency

```python
class Currency:
    code: str            # "CNY"
    minor_units: int     # 2
```

汇率不是 Currency 的一部分，而是**某个时点的值**（见 `FxRate`），因为汇率本身有时间维度。

### 2.3 日期与双时间轴

任何"事实型"记录都有两个时间：

| 字段 | 含义 |
|---|---|
| `valid_at` | 现实世界里这件事对应的时间点 |
| `recorded_at` | 系统获知这件事的时间 |

由此产生两种历史视图：

- **Actual Historical View**：只用 `recorded_at <= 查询时点` 的记录 → 回答"当时真的能算出什么"。
- **Restated Historical View**：允许用后来补录/修正的记录重算 → 回答"现在回头看应该是什么样"。

V1.0 先实现 Actual 的基础能力，字段从一开始就留。

## 3. 领域对象

### 3.1 Household

财富归属主体与全局设置。

```python
@dataclass
class Household:
    id: str
    name: str
    base_currency: str
    timezone: str
    valuation_date: date          # 当前分析日期
```

规则：
- 本位币创建后可改，但**必须重算历史视图**；改本位币不改原始资产金额。
- V1.0 只有一个 household，但模型保留 `household_id` 以便将来扩展。

### 3.2 Account

```python
@dataclass
class Account:
    id: str
    household_id: str
    name: str
    account_type: str      # bank | brokerage | real_estate | other
    institution: str | None
    currency: str
    status: str            # ACTIVE | ARCHIVED
```

规则：
- 账户**归档不删除**历史交易与历史估值。
- 账户与资产必须属于**同一个 household**（复合外键或事务校验）。

### 3.3 AssetCategory

可配置的两级分类：`{id, parent_id, code, name, asset_class, is_active}`。

### 3.4 FinancialInstrument

**金融产品定义**与**个人持有**分离（规格书 §14.1 的修正建议，采纳）。

```python
@dataclass
class FinancialInstrument:
    id: str
    symbol: str
    market: str             # cn | hk | us
    currency: str
    quote_source: str | None
```

- 一个沪深300ETF 可以被多个账户持有 → `Instrument` 一条，`Holding` 多条。
- 房地产没有 instrument，直接是 `Asset`。

### 3.5 Asset

```python
@dataclass
class Asset:
    id: str
    household_id: str
    account_id: str | None
    category_id: str
    instrument_id: str | None      # 金融资产指向 FinancialInstrument
    name: str
    asset_type: str
    subtype: str | None
    currency: str
    acquisition_date: date | None
    valuation_method: str          # MANUAL | MARKET | MODEL
    market_symbol: str | None
    ownership_ratio: Decimal       # 默认 1
    status: str                    # ACTIVE | ARCHIVED
```

**Asset 表示资产是什么。** 数量在 Holding，金额在 Valuation。

### 3.6 Holding

```python
@dataclass
class Holding:
    id: str
    asset_id: str
    account_id: str
    quantity: Decimal
    average_cost: Decimal | None
    currency: str
    as_of_date: date
```

**关键规则**：`holdings` 是**投影表**，可由交易流水重建。
必须提供"从交易重建持仓"的命令，并能检测"投影 vs 流水"的不一致。
Holding 不得成为独立于交易流水、无法对账的第二套事实来源。

### 3.7 Transaction

```python
@dataclass
class Transaction:
    id: str
    household_id: str
    asset_id: str
    account_id: str | None
    transaction_type: str      # BUY SELL DEPOSIT WITHDRAW DIVIDEND INTEREST FEE SPLIT TRANSFER ADJUSTMENT
    transaction_date: date
    quantity: Decimal | None
    unit_price: Decimal | None
    amount: Decimal
    currency: str
    fee: Decimal
    status: str                # POSTED | REVERSED
    external_reference: str | None
    notes: str | None
```

规则：
- 数量变化由交易驱动。
- 现金变动由交易产生对应的 `cash_flow`（**一次记账**）。
- **禁止物理删除**；错误用冲正（`ADJUSTMENT` 冲正 + `status=REVERSED`）或撤销。
- `TRANSFER` 是**双向关联交易**：家庭总资产不变，不得记成一收一支出两个独立事件。

### 3.8 Liability

```python
@dataclass
class Liability:
    id: str
    household_id: str
    account_id: str | None
    name: str
    liability_type: str        # mortgage | personal_loan | other
    currency: str
    original_principal: Decimal
    interest_rate: Decimal | None
    repayment_method: str | None    # annuity | linear | manual
    start_date: date | None
    maturity_date: date | None
    status: str
    ownership_ratio: Decimal      # 持有比例，默认 1（联名负债只算你那一部分）
```

还款方式（与现有 `property.py:250-286` 的等额本息实现同源）：

```
月供 M = P · r(1+r)^n / ((1+r)^n − 1),  r = annual_rate / 12
每月拆分：MonthlyPayment = PrincipalPayment + InterestPayment
```

**历史余额走 `liability_snapshots`**，不覆盖 `outstanding_principal`。

**持有比例（Phase 7 加入）**：`ownership_ratio` 与资产侧的 `Asset.ownership_ratio`
同义 —— 联名房贷只按你的那一份计入净资产（引擎侧 `LiabilityBalance` 本来就有这个字段，
以前只是领域模型没有，值一直停在 1）。默认 1，校验要求 > 0。

**这个字段加在 dataclass 字段的末尾**，是有意的：插在中间会把后面所有字段的
**位置参数**顺序挪一位 —— `Liability(..., 0.049)` 本意是利率，会被当成份额，
而 0.049 > 0，校验还过得去，净资产就悄悄错了。

### 3.9 LiabilitySnapshot

```python
@dataclass
class LiabilitySnapshot:
    id: str
    liability_id: str
    as_of_date: date
    outstanding_principal: Decimal
    currency: str
    source: str        # scheduled | actual | manual
    recorded_at: datetime
```

`source` 区分"计划还款推演"与"实际发生的还款/手工核对" —— V1.0 必须能分开。

### 3.10 Valuation

```python
@dataclass
class Valuation:
    id: str
    asset_id: str
    valuation_date: date       # valid_at
    amount: Decimal
    currency: str
    method: str                # MANUAL | MARKET | MODEL
    source_id: str | None
    quality_status: str        # FRESH | STALE | MISSING | SUSPECT
    confidence: Decimal | None
    recorded_at: datetime
    evidence_refs: list[str]
```

规则见 PRD F06 的 7 条。核心：**估值选择策略可配置**（默认：用户指定 → 用户认可来源 → 其他行情 → 模型）。

### 3.11 MarketQuote / FxRate / DataSource

```python
@dataclass
class MarketQuote:
    id: str
    instrument_id: str
    source_id: str
    quote_date: date
    price: Decimal
    currency: str
    price_type: str            # close | adjusted_close | nav
    quality_status: str
    provenance: str            # actual | proxy | synthetic | user_entered | imported
    retrieved_at: datetime
```

```python
@dataclass
class FxRate:
    base_currency: str
    quote_currency: str
    rate_date: date
    rate: Decimal
    source_id: str
    quality_status: str
    retrieved_at: datetime
```

`DataSource` = 供应商定义（name、provider_type、是否启用、说明）。

### 3.12 CashFlow

```python
@dataclass
class CashFlow:
    id: str
    household_id: str
    asset_id: str | None
    flow_type: str      # INCOME | EXPENSE | DIVIDEND | INTEREST | RENT | TRANSFER | FEE | TAX
    flow_date: date
    amount: Decimal
    currency: str
    source_type: str    # manual | transaction | import | derived
    source_reference: str | None
    recorded_at: datetime
```

**去重纪律**：银行账户余额、资产估值、现金流水三者**不得重复计入净资产**。
若某账户已用"完整流水"维护，则其现金余额由流水推导，不再单独计入。

**符号约定（Phase 3 定稿）**：`amount` **带符号** —— 正数是流入家庭、负数是流出。
`flow_type` 说明这笔钱**是什么性质**（收入 / 支出 / 分红 / 利息 / 手续费），
`amount` 的符号说明**方向**。两者不是一回事：分红是 `DIVIDEND`，但也可以是负的
（分红再投资时钱又交出去）。一句话：**`flow_type` 回答"这是什么"，符号回答"往哪边"**。

- 一笔交易最多产生一条现金流水（数据库里有部分唯一索引兜底）。
- 交易 → 流水的映射：买入 = `EXPENSE`、卖出 = `INCOME`、入金 = `INCOME`、
  出金 = `EXPENSE`、分红 = `DIVIDEND`、利息 = `INTEREST`、手续费 = `FEE`。
- **转账与拆股不产生现金流水**：转账是账户之间搬钱，家庭现金净额为零；
  拆股只改数量，不涉及现金。硬塞一条流水进去只会让"家庭现金"算错。
- 冲正会补一条**反向**流水（金额取反），所以流水表与交易表永远对得上。

### 3.13 WealthSnapshot

```python
@dataclass
class WealthSnapshot:
    id: str
    household_id: str
    as_of_date: date
    base_currency: str
    total_assets: Decimal
    total_liabilities: Decimal
    net_worth: Decimal
    data_revision: str          # 输入数据版本
    calculation_version: str    # 计算口径版本
    calculated_at: datetime
```

- 快照是**计算结果**，不是原始业务数据。
- 同一 `(household_id, as_of_date, data_revision)` 唯一。
- 历史快照必须能被当时的输入重新验证（可复算）。

### 3.14 ImportBatch / ImportRow / AuditEvent

```python
@dataclass
class ImportBatch:
    id: str
    file_name: str
    import_type: str
    status: str          # staged | validated | committed | failed
    total_rows: int
    success_rows: int
    error_rows: int
    skipped_rows: int
    created_at: datetime
    committed_at: datetime | None
```

```python
@dataclass
class ImportRow:
    id: str
    batch_id: str
    row_number: int
    raw_data: str
    normalized_data: str | None
    status: str          # pending | valid | invalid | duplicate | imported
    error_message: str | None
```

```python
@dataclass
class AuditEvent:
    id: str
    entity_type: str
    entity_id: str
    action: str
    before_data: str | None
    after_data: str | None
    occurred_at: datetime
    reason: str | None
```

导入、手工修改、自动行情更新都要写审计，且统一带"变更来源标识"。

## 4. 领域规则（可直接写成测试的不变量）

| # | 规则 | 现状依据 |
|---|---|---|
| R1 | `NetWorth = TotalAssets − TotalLiabilities` | 核心公式 |
| R2 | 账户间转账不改变家庭总资产 | TRANSFER 双向 |
| R3 | BUY：现金减少、持仓增加，且现金流水只记一次 | 防重复计账 |
| R4 | SELL：持仓减少、现金增加 | — |
| R5 | 还款：负债本金与现金按同一金额减少 | LiabilitySnapshot |
| R6 | 分红：计入现金与投资收益，不计入本金 | — |
| R7 | 汇率缺失 → 该项标记未完成估值，**不产生 0** | 现有 `engine.py:473` 是反面案例 |
| R8 | 历史估值可复现 | `data_revision` + `calculation_version` |
| R9 | 重复导入不产生重复交易 | 批次 + `external_reference` 去重 |
| R10 | 恢复备份后状态与备份前一致 | 备份/恢复测试 |
| R11 | 房产估值与房贷余额不得重复计入 | 两者分属资产/负债 |
| R12 | 持仓投影必须能由交易流水重建并被核对 | holdings 是投影 |
| R13 | 账户与资产必须属于同一 household | 复合外键/事务校验 |
| R14 | 任何金额必须有币种 | Money |

**Phase 1–3 的落地情况**（不是"全部已实现"，是"哪几条现在有测试钉着"）：

| 规则 | 落地 | 钉它的测试 |
|---|---|---|
| R3 现金流水只记一次 | ✅ Phase 3 | `test_one_transaction_makes_exactly_one_cash_flow`、`test_the_cash_flow_table_agrees_with_the_transactions` |
| R6 分红计入现金不计本金 | ✅ Phase 3 | `test_a_dividend_counts_as_cash_not_principal` |
| R9 重复导入不产生重复交易 | ✅ Phase 3 | `test_importing_the_same_file_twice_does_not_double_count` |
| R12 持仓投影可由流水重建并核对 | ✅ Phase 1/3 | `test_the_projection_can_be_rebuilt_from_the_transactions`、`test_a_mismatch_with_the_statement_is_reported` |
| R13 账户与资产同 household | ✅ Phase 2/3 | 复合外键 + `test_an_asset_needs_its_account_to_be_in_the_same_household` |
| R1 / R2 / R4 / R5 / R7 / R8 / R10 / R11 / R14 | ⬜ 待 Phase 4–7 | 见 [`architecture/MIGRATION_PLAN.md`](../architecture/MIGRATION_PLAN.md) 的阶段划分 |

## 5. 与现有代码的关系

| 现有 | 财富域对应 | 处置 |
|---|---|---|
| `engine.py` 的 `cash` + `pos` | `CashFlow` + `Holding` | **不直接复用**（语义不同：一个是残值，一个是事实） |
| `engine.py` 的 6 字段交易账本 | `Transaction` | 账本字段更全，**不兼容**，各存各的 |
| `engine.py` 现金计息 | 现金账户利息 | 规则可复用（`(1+apy)^(1/244)-1`），但年化基数改为自然日 365 |
| `property.py` 等额本息 + 摊还 | `Liability` 还款计划 | **公式同源**，迁移时以 property.py 为准并加交叉测试 |
| `datasource.py` 行情 | `MarketQuote` + `price_cache` | provider 函数复用，落地方式改 |
| `metrics.py` | `engines/wealth` | 只复用 cagr/maxdd/drawdown 口径；sharpe/sortino 不进财富域 |

## 6. 已知建模难点（留给实现期决策）

1. **持仓历史口径 —— 已定（2026-11-30 用户拍板）**：**只从今天开始记**。
   不支持"导入历史持仓并按买入日重建"，因此 V1.0 **不承诺**平均成本可由流水完整还原；
   导入的持仓 CSV 只作为**当日基线**（"我今天持有 1000 股"），成本字段由用户手工维护。
   省掉的是成本基础追溯与分红再投资两件难事。
2. **现金账户与流水二选一**：账户余额手工维护 vs 完整流水推导，二者不能同时计入。
3. **多币种现金**：外币现金是否单独建账户，避免与现金流水重复。
4. **估值日与交易日**：自然日估值时，非交易日的市价用最后一个已知价（carry forward），
   但房产等低流动性资产**不应**用同样策略（沿用现有 `engine.align` 的前向填充只适用于行情）。
