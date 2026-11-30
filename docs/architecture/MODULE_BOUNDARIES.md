# 模块边界与依赖规则

> 配套：[`SYSTEM_ARCHITECTURE.md`](SYSTEM_ARCHITECTURE.md)。本文是**可执行的边界清单**，
> 每条规则都对应一个可以写成测试的断言。

## 1. 六条硬禁止

| # | 规则 | 为什么 | 怎么守 |
|---|---|---|---|
| B1 | Domain 层不得 `import sqlite3` | 领域规则不该被存储技术绑死 | 静态检查：对 `src/vlab/domains/`、`src/vlab/core/` 扫描 import |
| B2 | Domain 层不得发起网络请求 | 同一份金额规则必须能离线重放 | 静态检查：禁 `urllib`/`requests`/`socket`/`http` |
| B3 | 计算引擎（`engines/`）不得直接访问数据库 | 计算必须可复算、可对拍 | 静态检查 + 引擎签名不接收连接对象 |
| B4 | Web 路由不得直接执行 SQL | 业务逻辑不能散在路由里 | 静态检查：`interfaces/web/routes/` 禁 `sqlite3` |
| B5 | 前端不得直接访问外部行情供应商 | 财务数据不外泄；也避免密钥进浏览器 | 前端源码里不得出现 `query1.finance.yahoo` / `gtimg` / `stock.finance.sina` 等域名 |
| B6 | `investment/` 不得依赖 `domains/` 的 UI 或 Web 接口 | 投资研究线必须能独立演进 | 静态检查：`src/vlab/investment/`（迁移后）不 import `interfaces` |

补充（来自规格书，容易被忽略）：

- B7 `infrastructure/` **不得**被 `domains/` 反向依赖（只能实现领域定义的接口）。
- B8 `application/` 可以依赖 domain + infrastructure 的**接口**，但不得直接写 SQL。

## 2. 层间允许的依赖

| 消费者 ↓ / 提供者 → | core | domains | engines | application | infrastructure | interfaces | investment |
|---|---|---|---|---|---|---|---|
| core | — | ✗ | ✗ | ✗ | ✗ | ✗ | ✗ |
| domains | ✓ | — | ✗ | ✗ | ✗ | ✗ | ✗ |
| engines | ✓ | ✓ | — | ✗ | ✗ | ✗ | ✗ |
| application | ✓ | ✓ | ✓ | — | ✓(接口) | ✗ | ✗ |
| infrastructure | ✓ | ✓(接口) | ✗ | ✗ | — | ✗ | ✗ |
| interfaces | ✓ | ✗ | ✓ | ✓ | ✓(实现) | — | ✗ |
| investment | ✓ | ✗ | ✗ | ✗ | ✗ | ✗ | — |

`investment` 与 `domains` 之间**无箭头**：两条线共享 `core`（Money/日期/溯源），互不引用。

## 3. 领域边界

| 域 | 职责 | V1.0 深度 | 明确不做 |
|---|---|---|---|
| Wealth | 财富主体、资产负债表、净资产、历史快照 | 核心 | — |
| Account | 银行/证券/房产等账户 | 核心 | — |
| Asset | 资产定义、分类、归属 | 核心 | — |
| Holding | 持仓数量与权益（**投影**，可由交易重建） | 核心 | — |
| Transaction | 交易与资产变动 | 核心 | 交易执行 |
| Liability | 负债与还款 | 核心 | 复杂贷款全生命周期模拟 |
| CashFlow | 收入、支出、资金流水 | 基础 | — |
| Valuation | 资产估值（历史记录） | 核心 | 自动投资建议 |
| MarketData | 行情与汇率、质量与来源 | 核心 | 全球房产数据抓取 |
| Import | CSV 导入与校验 | 核心 | — |
| Analytics | 净资产、配置、变化分析 | 核心 | 财富预测 |
| Investment | 组合研究与回测（现有） | 兼容保留 | — |
| RealEstate | 房产属性与估值 | 基础档案 | 全球房产自动抓取 |

跨域协调由 Application Service 负责，域之间不直接互相调用。

## 4. 接口（ports）放在哪

领域层定义**抽象**，基础设施层提供**实现**，注入点在 application 层。

```python
# src/vlab/domains/valuation/ports.py
class MarketDataProvider(Protocol):
    def get_quote(self, symbol: str, as_of: date) -> MarketQuote: ...
    def get_history(self, symbol: str, start_date: date, end_date: date) -> list[MarketBar]: ...

class FxRateProvider(Protocol):
    def rate(self, pair: str, as_of: date) -> FxRate | None: ...
```

```python
# src/vlab/domains/wealth/ports.py
class LedgerRepository(Protocol):
    def accounts(self, household_id: str) -> list[Account]: ...
    def append_transaction(self, tx: Transaction) -> None: ...
    def rebuild_holdings(self, household_id: str) -> None: ...
```

实现落在 `src/vlab/infrastructure/database/repositories/` 与
`src/vlab/infrastructure/market_data/providers/`。

**具体放置可以随项目习惯调整，但依赖方向必须一致。**

## 5. 关键模型不许混的三件事

| 混淆 | 后果 | 规则 |
|---|---|---|
| Asset ↔ Holding | 一个 ETF 在两个账户持有会变成两个资产 | `Asset` = 资产是什么；`Holding` = 拥有多少；`Valuation` = 某时点值多少。**三张表，不合并** |
| FinancialInstrument ↔ Asset | 沪深300ETF 的行情定义与个人持仓混在一起 | 建议 `instruments` 表（symbol/market/currency/quote_source），金融资产经 `instrument_id` 关联行情 |
| Liability ↔ LiabilitySnapshot | 负债历史余额被覆盖 | 余额历史走 `liability_snapshots` 表，不覆盖 `outstanding_principal` |

## 6. 事务边界

| 操作 | 事务范围 | 说明 |
|---|---|---|
| 导入提交 | staging → validate → 单事务写正式表 → 标记批次 | 失败整批回滚，不留半截 |
| 交易录入 | 写 transaction + 更新 holdings 投影 + 写 cash_flows + 审计 | 四张表同一个事务 |
| 行情刷新 | 写 price_cache 行 + 更新 fetched_at | 一行一事务，upsert 语义 |
| 快照生成 | 读账本 → 计算 → 写 wealth_snapshots | 计算在事务外（纯函数），写入在事务内 |
| 备份 | 只读快照 | 禁止在写事务中途备份 |

**Application Service 决定事务边界，Repository 不开事务**（除单方法原子性）。

## 7. 与现有代码的边界处理

现有代码全部是"投资研究线"，且位置全部在 `src/vlab/` 顶层。迁移期的处理：

| 情形 | 规则 |
|---|---|
| 老模块被新财富域需要 | **复制而不是 import**：例如 `engine._sanitize_rows` 的规则被 `domains/marketdata` 重新实现为"打标"语义（规则同、动作异），并在 ADR 里说明 |
| 老模块被新财富域直接复用 | 只允许 `core/`（Money/日期/溯源）与 `datasource` 的 provider 函数 |
| 老模块反过来需要新东西 | 不允许（违反 B6）。若确实需要，把共性下沉到 `core/` |
| 14 处直接子模块导入（`from vlab.engine import …`） | 老模块**不搬家**，导入路径不变，新财富域不依赖这些路径 |

## 8. 新代码进入的检查清单

新增任何模块前回答：

- [ ] 它属于哪一层？依赖方向对吗？
- [ ] 有没有把 SQL / HTTP / 文件 IO 泄漏到 domain 或 engines？
- [ ] 金额是不是 `Decimal` + 显式币种？
- [ ] 有没有把"缺失"当成 0？
- [ ] 有没有把 `valid_at` 与 `recorded_at` 分开？
- [ ] 这个模块的行为能不能用纯输入输出写测试？
- [ ] 现有 286 个测试与 6376 项对拍是否仍然全绿？
