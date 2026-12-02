# ER 图（vlab V1.0 财富域）

> 配套：[`SQLITE_SCHEMA.md`](SQLITE_SCHEMA.md)。状态：Phase 0 设计基线，尚未实现。

## 1. 关系图

```mermaid
erDiagram
    HOUSEHOLDS ||--o{ ACCOUNTS : owns
    HOUSEHOLDS ||--o{ ASSETS : owns
    HOUSEHOLDS ||--o{ TRANSACTIONS : records
    HOUSEHOLDS ||--o{ CASH_FLOWS : records
    HOUSEHOLDS ||--o{ LIABILITIES : owns
    HOUSEHOLDS ||--o{ WEALTH_SNAPSHOTS : produces

    ACCOUNTS ||--o{ ASSETS : holds
    ACCOUNTS ||--o{ HOLDINGS : holds
    ASSET_CATEGORIES ||--o{ ASSETS : classifies
    ASSET_CATEGORIES ||--o{ ASSET_CATEGORIES : parent_of
    INSTRUMENTS ||--o{ ASSETS : underlies
    ASSETS ||--o{ HOLDINGS : held_as
    ASSETS ||--o{ TRANSACTIONS : changes_by
    ASSETS ||--o{ VALUATIONS : valued_by
    ASSETS ||--o{ CASH_FLOWS : generates

    LIABILITIES ||--o{ LIABILITY_SNAPSHOTS : balances_in
    INSTRUMENTS ||--o{ MARKET_QUOTES : priced_by
    DATA_SOURCES ||--o{ MARKET_QUOTES : provides
    DATA_SOURCES ||--o{ FX_RATES : provides
    DATA_SOURCES ||--o{ VALUATIONS : provides

    IMPORT_BATCHES ||--o{ IMPORT_ROWS : contains
    TRANSACTIONS ||--o| TRANSACTIONS : reverses

    HOUSEHOLDS {
        text id PK
        text name
        text base_currency
        text timezone
        text valuation_date
    }
    ACCOUNTS {
        text id PK
        text household_id FK
        text account_type
        text currency
        text status
    }
    ASSETS {
        text id PK
        text household_id FK
        text account_id FK
        text category_id FK
        text instrument_id FK
        text asset_type
        text currency
        text valuation_method
        text ownership_ratio
        text status
    }
    INSTRUMENTS {
        text id PK
        text symbol
        text market
        text currency
    }
    HOLDINGS {
        text id PK
        text asset_id FK
        text account_id FK
        text quantity
        text average_cost
        text as_of_date
    }
    TRANSACTIONS {
        text id PK
        text asset_id FK
        text transaction_type
        text transaction_date
        text valid_at
        text quantity
        text unit_price
        text amount
        text currency
        text fee
        text status
    }
    CASH_FLOWS {
        text id PK
        text asset_id FK
        text flow_type
        text flow_date
        text amount
        text currency
        text source_type
    }
    LIABILITIES {
        text id PK
        text household_id FK
        text liability_type
        text original_principal
        text ownership_ratio
        text interest_rate
        text repayment_method
    }
    LIABILITY_SNAPSHOTS {
        text id PK
        text liability_id FK
        text as_of_date
        text outstanding_principal
        text source
    }
    VALUATIONS {
        text id PK
        text asset_id FK
        text valuation_date
        text amount
        text currency
        text method
        text source_id FK
        text quality_status
    }
    MARKET_QUOTES {
        text id PK
        text instrument_id FK
        text source_id FK
        text quote_date
        text price
        text provenance
        text quality_status
    }
    FX_RATES {
        text id PK
        text base_currency
        text quote_currency
        text rate_date
        text rate
        text source_id FK
    }
    WEALTH_SNAPSHOTS {
        text id PK
        text household_id FK
        text as_of_date
        text base_currency
        text total_assets
        text total_liabilities
        text net_worth
        text data_revision
        text calculation_version
    }
    IMPORT_BATCHES {
        text id PK
        text file_name
        text import_type
        text status
    }
    IMPORT_ROWS {
        text id PK
        text batch_id FK
        text row_number
        text status
    }
    AUDIT_EVENTS {
        text id PK
        text entity_type
        text entity_id
        text action
    }
```

## 2. 读图要点

1. **`ASSETS` 是聚合中心**：它连着账户、分类、标的、持仓、交易、估值、现金流。
2. **`HOLDINGS` 是投影**，箭头方向是"资产 → 持仓"，但数据来源是 `TRANSACTIONS`（反向重建）。
3. **`INSTRUMENTS` 与 `ASSETS` 分离**：一个 ETF 的行情定义只有一条，个人持仓可以有多条。
4. **`LIABILITIES` 旁边挂 `LIABILITY_SNAPSHOTS`**：历史余额不覆盖当前本金。
5. **`MARKET_QUOTES` 带 `provenance`**：实际 / 代理 / 合成 / 用户录入 / 导入，逐行可追。
6. **`WEALTH_SNAPSHOTS` 挂 `data_revision` + `calculation_version`**：快照可复算。
7. **`TRANSACTIONS` 自引用 `reverses_id`**：冲正而不是物理删除。

## 3. 三条不变量在图上的位置

| 不变量 | 涉及表 |
|---|---|
| 账户与资产同一 household | `ASSETS.household_id` + `ASSETS.account_id` → `ACCOUNTS`（复合外键） |
| 交易只产生一次现金变动 | `CASH_FLOWS.source_reference` 唯一索引（`source_type='transaction'`） |
| 持仓可由流水重建 | `HOLDINGS` ← `TRANSACTIONS`（重建命令 + 一致性检测） |
