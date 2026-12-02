# SQLite Schema（vlab V1.0 财富域）

> 配套：[`../domain/DOMAIN_MODEL.md`](../domain/DOMAIN_MODEL.md)、[`ER_DIAGRAM.md`](ER_DIAGRAM.md)。
> 状态：**Phase 2 已实现** —— `src/vlab/infrastructure/database/`（连接工厂、迁移、仓储）
> 与 `src/vlab/infrastructure/backup.py`（备份/恢复）已落地，
> 由 `tests/test_persistence.py` 钉住。本文件是**实现的对照文档**：
> 表结构以 `migrations.py` 为准，本文与之不一致的地方**以代码为准并修本文**。

## 0. 设计原则

1. **金额不用 REAL。** SQLite 没有原生 Decimal，金额一律存**十进制字符串（TEXT）**，Python 侧用 `Decimal` 解析。
   禁止通过 `REAL` 隐式转换金额（会引入二进制浮点误差）。
2. **每次连接都开外键。** `PRAGMA foreign_keys = ON` 必须写在**连接工厂**里，
   不能只在初始化脚本里开一次 —— 否则其他连接会静默失去外键保护。
3. **迁移可重复。** `schema_migrations` 表记录已应用的版本；迁移脚本幂等。
4. **JSON 只用于灵活元数据与原始导入负载**，不作为关系型业务实体的替代。
5. **双时间轴**：`valid_at` + `recorded_at` 成对出现（估值、交易、汇率）。
6. **删除用状态位，不用物理 DELETE**：资产/账户用 `status`，交易用 `status=REVERSED` + 冲正记录。
7. **质量状态只有一套词表**：`OK / STALE / SUSPECT / QUARANTINED`
   （`vlab.core.provenance.QUALITY_ALL`）。设计稿初版写的是
   `FRESH / STALE / SUSPECT / MANUAL_OK` —— 实现时统一成前者，理由：
   * `MANUAL_OK` 不是质量，是**估值方式**（`valuations.method = 'MANUAL'`）；
     把方法混进质量字段，同一条估值会被两套词表分别解释。
   * `FRESH` 描述新鲜度，`STALE` 也描述新鲜度 —— 同一个维度两个名字，
     迟早有人只用一个。
   * 少了 `QUARANTINED`：坏数据需要能"隔离但保留"，不能只能删或只能标可疑。

## 1. 连接与 PRAGMA

```python
def connect(path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(path, isolation_level=None)   # 手动控制事务
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")             # 每次连接
    conn.execute("PRAGMA journal_mode = WAL")
    conn.execute("PRAGMA synchronous = NORMAL")
    conn.execute("PRAGMA busy_timeout = 5000")
    return conn
```

`isolation_level=None` → 显式 `BEGIN`/`COMMIT`/`ROLLBACK`，事务边界由 Application Service 决定。

## 2. 迁移表

```sql
CREATE TABLE schema_migrations (
    version     INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    applied_at  TEXT NOT NULL
);
```

## 3. 主体与账户

```sql
CREATE TABLE households (
    id              TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    base_currency   TEXT NOT NULL CHECK (length(base_currency) = 3),
    timezone        TEXT NOT NULL DEFAULT 'Asia/Shanghai',
    valuation_date  TEXT,
    created_at      TEXT NOT NULL,
    updated_at      TEXT NOT NULL
);

CREATE TABLE accounts (
    id            TEXT PRIMARY KEY,
    household_id  TEXT NOT NULL,
    name          TEXT NOT NULL,
    account_type  TEXT NOT NULL CHECK (account_type IN
                    ('bank','brokerage','real_estate','credit','cash','other')),
    institution   TEXT,
    currency      TEXT NOT NULL CHECK (length(currency) = 3),
    status        TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ARCHIVED')),
    created_at    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    FOREIGN KEY (household_id) REFERENCES households(id)
);
```

## 4. 分类、标的、资产

```sql
CREATE TABLE asset_categories (
    id          TEXT PRIMARY KEY,
    parent_id   TEXT,
    code        TEXT NOT NULL UNIQUE,
    name        TEXT NOT NULL,
    asset_class TEXT NOT NULL,
    is_active   INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
    FOREIGN KEY (parent_id) REFERENCES asset_categories(id)
);

-- 金融产品定义（与个人持有分离：一个 ETF 可被多个账户持有）
CREATE TABLE instruments (
    id           TEXT PRIMARY KEY,
    symbol       TEXT NOT NULL,
    market       TEXT NOT NULL CHECK (market IN ('cn','hk','us')),
    currency     TEXT NOT NULL CHECK (length(currency) = 3),
    quote_source TEXT,
    UNIQUE (market, symbol)
);

CREATE TABLE assets (
    id                TEXT PRIMARY KEY,
    household_id      TEXT NOT NULL,
    account_id        TEXT,
    category_id       TEXT,
    instrument_id     TEXT,
    name              TEXT NOT NULL,
    asset_type        TEXT NOT NULL,
    subtype           TEXT,
    currency          TEXT NOT NULL CHECK (length(currency) = 3),
    acquisition_date  TEXT,
    valuation_method  TEXT NOT NULL CHECK (valuation_method IN ('MANUAL','MARKET','MODEL')),
    market_symbol     TEXT,
    ownership_ratio   TEXT NOT NULL DEFAULT '1' CHECK (CAST(ownership_ratio AS REAL) > 0),
    status            TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ARCHIVED')),
    description       TEXT,
    created_at        TEXT NOT NULL,
    updated_at        TEXT NOT NULL,
    FOREIGN KEY (household_id) REFERENCES households(id),
    FOREIGN KEY (category_id)  REFERENCES asset_categories(id),
    FOREIGN KEY (instrument_id) REFERENCES instruments(id),
    -- 与 account_id 绑定（见下）：资产与账户必须同 household
    FOREIGN KEY (household_id, account_id) REFERENCES accounts(household_id, id)
);
```

`category_id` 可空：现金、应收这类还没归类的条目也要能先记下来 ——
"必须先归类才能录入"会让人干脆不录。分类缺失在报表里显示为"未归类"，不阻塞记账。

**一致性约束**：`assets.household_id` 必须与其 `account_id` 所属的 household 一致。
SQLite 的简单外键无法表达这一点 → 用**复合外键**：

```sql
-- accounts 增加唯一键
CREATE UNIQUE INDEX idx_accounts_household_id ON accounts(household_id, id);
-- assets 用复合外键绑定
FOREIGN KEY (household_id, account_id) REFERENCES accounts(household_id, id)
```

同理，`holdings` 与 `transactions` 也绑定 `(household_id, asset_id)`。

## 5. 持仓（投影）

```sql
CREATE TABLE holdings (
    id            TEXT PRIMARY KEY,
    household_id  TEXT NOT NULL,
    asset_id      TEXT NOT NULL,
    account_id    TEXT NOT NULL,
    quantity      TEXT NOT NULL,
    average_cost  TEXT,
    currency      TEXT NOT NULL CHECK (length(currency) = 3),
    as_of_date    TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    UNIQUE (asset_id, account_id),
    FOREIGN KEY (household_id, asset_id) REFERENCES assets(household_id, id),
    FOREIGN KEY (account_id)          REFERENCES accounts(id)
);
```

**这是投影表**，由 `transactions` 重建。必须提供重建命令与一致性检测。

## 6. 交易与现金流

```sql
CREATE TABLE transactions (
    id                  TEXT PRIMARY KEY,
    household_id        TEXT NOT NULL,
    asset_id            TEXT NOT NULL,
    account_id          TEXT,
    transaction_type    TEXT NOT NULL CHECK (transaction_type IN
                        ('BUY','SELL','DEPOSIT','WITHDRAW','DIVIDEND','INTEREST',
                         'FEE','SPLIT','TRANSFER','ADJUSTMENT')),
    transaction_date    TEXT NOT NULL CHECK (date(transaction_date) IS NOT NULL),
    valid_at            TEXT NOT NULL CHECK (date(valid_at) IS NOT NULL),  -- 现实世界时间
    quantity            TEXT,
    unit_price          TEXT,
    amount              TEXT NOT NULL,          -- 十进制字符串
    currency            TEXT NOT NULL CHECK (length(currency) = 3),
    fee                 TEXT NOT NULL DEFAULT '0',
    fx_rate             TEXT,
    fx_rate_date        TEXT,
    external_reference  TEXT,
    status              TEXT NOT NULL DEFAULT 'POSTED'
                        CHECK (status IN ('POSTED','REVERSED','VOID')),
    reverses_id         TEXT,                   -- 冲正指向原交易
    split_ratio         TEXT,                   -- 拆股比例（1:2 记 '2'）
    notes               TEXT,
    created_at          TEXT NOT NULL,
    FOREIGN KEY (household_id, asset_id) REFERENCES assets(household_id, id),
    FOREIGN KEY (account_id)                  REFERENCES accounts(id),
    FOREIGN KEY (reverses_id)                 REFERENCES transactions(id),
    CHECK (reverses_id IS NULL OR reverses_id <> id)
);

CREATE TABLE cash_flows (
    id                TEXT PRIMARY KEY,
    household_id      TEXT NOT NULL,
    asset_id          TEXT,
    account_id        TEXT,
    flow_type         TEXT NOT NULL CHECK (flow_type IN
                      ('INCOME','EXPENSE','DIVIDEND','INTEREST','RENT',
                       'TRANSFER','FEE','TAX','ADJUSTMENT')),
    flow_date         TEXT NOT NULL CHECK (date(flow_date) IS NOT NULL),
    valid_at          TEXT NOT NULL CHECK (date(valid_at) IS NOT NULL),
    amount            TEXT NOT NULL,
    currency          TEXT NOT NULL CHECK (length(currency) = 3),
    source_type       TEXT NOT NULL CHECK (source_type IN
                      ('manual','transaction','import','derived')),
    source_reference  TEXT,
    recorded_at       TEXT NOT NULL,
    notes             TEXT,
    FOREIGN KEY (household_id) REFERENCES households(id),
    FOREIGN KEY (household_id, asset_id) REFERENCES assets(household_id, id)
);

-- 交易 → 现金流的去重闸：同一交易只允许产生一条现金流水
CREATE UNIQUE INDEX idx_cashflow_txn_unique
    ON cash_flows(source_reference)
    WHERE source_type = 'transaction';
```

## 7. 负债

> `ownership_ratio`（持有比例）由 **迁移 3** `add_liability_ownership_ratio` 加入：
> 联名房贷只算你那一部分。SQLite 没有 `ADD COLUMN IF NOT EXISTS`，
> 所以迁移里先用 `PRAGMA table_info(liabilities)` 判列在不在，再 `ALTER TABLE`。
> 存量行取默认值 `'1'`（= 100%，与旧行为一致）。

```sql
CREATE TABLE liabilities (
    id                  TEXT PRIMARY KEY,
    household_id        TEXT NOT NULL,
    account_id          TEXT,
    name                TEXT NOT NULL,
    liability_type      TEXT NOT NULL CHECK (liability_type IN
                        ('mortgage','personal_loan','other')),
    currency            TEXT NOT NULL CHECK (length(currency) = 3),
    original_principal  TEXT NOT NULL,
    outstanding_principal TEXT NOT NULL,     -- 当前剩余本金
    ownership_ratio     TEXT NOT NULL DEFAULT '1'
                        CHECK (CAST(ownership_ratio AS REAL) > 0),  -- 持有比例
    interest_rate       TEXT CHECK (interest_rate IS NULL OR
                        (CAST(interest_rate AS REAL) >= 0 AND CAST(interest_rate AS REAL) < 1)),
    repayment_method    TEXT CHECK (repayment_method IS NULL OR
                        repayment_method IN ('annuity','linear','manual')),
    start_date          TEXT,
    maturity_date       TEXT,
    status              TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','PAID_OFF','ARCHIVED')),
    created_at          TEXT NOT NULL,
    updated_at          TEXT NOT NULL,
    CHECK (CAST(outstanding_principal AS REAL) <= CAST(original_principal AS REAL)),
    FOREIGN KEY (household_id) REFERENCES households(id),
    FOREIGN KEY (account_id)   REFERENCES accounts(id)
);

CREATE TABLE liability_snapshots (
    id                    TEXT PRIMARY KEY,
    liability_id          TEXT NOT NULL,
    as_of_date            TEXT NOT NULL,
    outstanding_principal TEXT NOT NULL,
    currency              TEXT NOT NULL CHECK (length(currency) = 3),
    source                TEXT NOT NULL CHECK (source IN ('scheduled','actual','manual')),
    recorded_at           TEXT NOT NULL,
    FOREIGN KEY (liability_id) REFERENCES liabilities(id)
);
```

## 8. 估值与行情

```sql
CREATE TABLE valuations (
    id              TEXT PRIMARY KEY,
    asset_id        TEXT NOT NULL,
    valuation_date  TEXT NOT NULL CHECK (date(valuation_date) IS NOT NULL),  -- valid_at
    amount          TEXT NOT NULL,
    currency        TEXT NOT NULL CHECK (length(currency) = 3),
    method          TEXT NOT NULL CHECK (method IN ('MANUAL','MARKET','MODEL')),
    source_id       TEXT,
    quality_status  TEXT NOT NULL
                    CHECK (quality_status IN ('OK','STALE','SUSPECT','QUARANTINED')),
    confidence      TEXT,
    fx_rate         TEXT,
    fx_rate_date    TEXT,
    fx_source_id    TEXT,
    evidence_refs   TEXT,       -- JSON：证据（截图/链接/凭证）引用
    recorded_at     TEXT NOT NULL,
    notes           TEXT,
    FOREIGN KEY (asset_id)  REFERENCES assets(id),
    FOREIGN KEY (source_id) REFERENCES data_sources(id)
);
CREATE INDEX idx_valuations_asset_date ON valuations(asset_id, valuation_date);

CREATE TABLE data_sources (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    provider_type TEXT NOT NULL,
    description   TEXT,
    is_enabled    INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0,1)),
    created_at    TEXT NOT NULL
);

CREATE TABLE market_quotes (
    id             TEXT PRIMARY KEY,
    instrument_id  TEXT NOT NULL,
    source_id      TEXT NOT NULL,
    quote_date     TEXT NOT NULL,
    price          TEXT NOT NULL,
    currency       TEXT NOT NULL CHECK (length(currency) = 3),
    price_type     TEXT NOT NULL CHECK (price_type IN ('close','adjusted_close','nav','open','high','low')),
    quality_status TEXT NOT NULL CHECK (quality_status IN ('OK','STALE','SUSPECT','QUARANTINED')),
    provenance     TEXT NOT NULL CHECK (provenance IN
                     ('actual','proxy','synthetic','user_entered','imported')),
    retrieved_at   TEXT NOT NULL,
    FOREIGN KEY (instrument_id) REFERENCES instruments(id),
    FOREIGN KEY (source_id)     REFERENCES data_sources(id),
    UNIQUE (instrument_id, source_id, quote_date, price_type)
);
CREATE INDEX idx_quotes_instrument_date ON market_quotes(instrument_id, quote_date);

CREATE TABLE fx_rates (
    id             TEXT PRIMARY KEY,
    base_currency  TEXT NOT NULL CHECK (length(base_currency) = 3),
    quote_currency TEXT NOT NULL CHECK (length(quote_currency) = 3),
    rate_date      TEXT NOT NULL,
    rate           TEXT NOT NULL,
    source_id      TEXT NOT NULL,
    quality_status TEXT NOT NULL CHECK (quality_status IN ('OK','STALE','SUSPECT')),
    retrieved_at   TEXT NOT NULL,
    FOREIGN KEY (source_id) REFERENCES data_sources(id),
    UNIQUE (base_currency, quote_currency, rate_date, source_id)
);
CREATE INDEX idx_fx_pair_date ON fx_rates(base_currency, quote_currency, rate_date);
```

> **行级 provenance 是 V1.0 对现状的实质修正**：现在 `proxy.py:358` 把代理序列拼进 ETF 后，
> 行级标记就丢了，只剩"按资产"的说明。`price_cache` 迁移后每行都可追。

> **写入方（Phase 4a 已接上）**：`src/vlab/infrastructure/market_data/landing.py` 的
> `QuoteLanding.land()` 是目前**唯一**往 `market_quotes` 写的地方。三条规矩：
>
> 1. **逐行打标**：每行一个 `quality_status`（`OK` / `SUSPECT` / `QUARANTINED`），
>    判定口径在 `src/vlab/core/quality.py`，**全仓只有这一份**。
> 2. **没有价格的行存不进来**：`price` 有 `CHECK (CAST(price AS REAL) > 0)`，
>    领域模型 `MarketQuote` 也拒绝非正价。这类行只进质量报告，
>    报告里写清"多少行没有价格" —— **不静默丢弃，也不假造一个价**。
> 3. **幂等**：行 id 由 `(instrument_id, source_id, quote_date, price_type)` 确定性派生，
>    叠加表上的 `UNIQUE` 复合键，重复落地同一批数据不会产生重复行。
>
> `fx_rates` 的写入方排在 Phase 4c（多币种对表 + 汇率缺失显式报告）。

## 9. 快照与审计

```sql
CREATE TABLE wealth_snapshots (
    id                    TEXT PRIMARY KEY,
    household_id          TEXT NOT NULL,
    as_of_date            TEXT NOT NULL,
    base_currency         TEXT NOT NULL CHECK (length(base_currency) = 3),
    total_assets          TEXT NOT NULL,
    total_liabilities     TEXT NOT NULL,
    net_worth             TEXT NOT NULL,
    unvalued_assets       TEXT NOT NULL DEFAULT '[]',   -- JSON：待估值项清单
    data_revision         TEXT NOT NULL,
    calculation_version   TEXT NOT NULL,
    calculated_at         TEXT NOT NULL,
    UNIQUE (household_id, as_of_date, data_revision),
    FOREIGN KEY (household_id) REFERENCES households(id)
);

CREATE TABLE audit_events (
    id           TEXT PRIMARY KEY,
    entity_type  TEXT NOT NULL,
    entity_id    TEXT NOT NULL,
    action       TEXT NOT NULL,
    before_data  TEXT,
    after_data   TEXT,
    occurred_at  TEXT NOT NULL,
    reason       TEXT
);
CREATE INDEX idx_audit_entity ON audit_events(entity_type, entity_id);
```

`unvalued_assets` 用 JSON 存"哪些资产当时没完成估值" —— 缺失必须在快照里可见，不能只靠合计体现。

## 10. 导入

```sql
CREATE TABLE import_batches (
    id           TEXT PRIMARY KEY,
    file_name    TEXT NOT NULL,
    import_type  TEXT NOT NULL CHECK (import_type IN ('asset','transaction','valuation')),
    status       TEXT NOT NULL CHECK (status IN ('staged','validated','committed','failed','cancelled')),
    total_rows   INTEGER NOT NULL DEFAULT 0,
    success_rows INTEGER NOT NULL DEFAULT 0,
    error_rows   INTEGER NOT NULL DEFAULT 0,
    skipped_rows INTEGER NOT NULL DEFAULT 0,
    created_at   TEXT NOT NULL,
    committed_at TEXT
);

CREATE TABLE import_rows (
    id              TEXT PRIMARY KEY,
    batch_id        TEXT NOT NULL,
    row_number      INTEGER NOT NULL,
    raw_data        TEXT NOT NULL,           -- 原始行（JSON 字符串）
    normalized_data TEXT,                    -- 归一化结果（JSON 字符串）
    status          TEXT NOT NULL CHECK (status IN
                      ('pending','valid','invalid','duplicate','imported','skipped')),
    error_message   TEXT,
    created_at      TEXT NOT NULL,
    UNIQUE (batch_id, row_number),
    FOREIGN KEY (batch_id) REFERENCES import_batches(id)
);
```

## 11. 设置

```sql
CREATE TABLE app_settings (
    key        TEXT PRIMARY KEY,
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
```

估值优先级策略、数据源启用状态、显示偏好都放这里（**可配置，而不是散落在代码里**）。

## 12. 索引总览

```sql
CREATE INDEX idx_accounts_household      ON accounts(household_id);
CREATE INDEX idx_assets_household        ON assets(household_id);
CREATE INDEX idx_assets_account          ON assets(account_id);
CREATE INDEX idx_transactions_asset      ON transactions(asset_id, transaction_date);
CREATE INDEX idx_transactions_date       ON transactions(transaction_date);
CREATE INDEX idx_holdings_account        ON holdings(account_id);
CREATE INDEX idx_valuations_asset_date   ON valuations(asset_id, valuation_date);
CREATE INDEX idx_quotes_instrument_date  ON market_quotes(instrument_id, quote_date);
CREATE INDEX idx_fx_pair_date            ON fx_rates(base_currency, quote_currency, rate_date);
CREATE INDEX idx_liability_date          ON liability_snapshots(liability_id, as_of_date);
CREATE INDEX idx_snapshots_date          ON wealth_snapshots(household_id, as_of_date);
CREATE INDEX idx_import_rows_batch       ON import_rows(batch_id, status);
CREATE INDEX idx_audit_entity            ON audit_events(entity_type, entity_id);
```

复合外键需要的**唯一索引**（不是普通索引）：

```sql
CREATE UNIQUE INDEX idx_accounts_household_id ON accounts(household_id, id);
CREATE UNIQUE INDEX idx_assets_household_id  ON assets(household_id, id);
```

**部分唯一索引**（去重闸，只在特定条件下生效）：

```sql
-- 同一笔交易只允许产生一条现金流水
CREATE UNIQUE INDEX idx_cashflow_txn_unique
    ON cash_flows(source_reference)
    WHERE source_type = 'transaction';
```

## 13. 需要在实现期补齐的约束

| 约束 | 实现方式 |
|---|---|
| 金额非负 / 数量非负 | `CHECK (CAST(amount AS REAL) >= 0)`（注意：`REAL` 仅用于比较，不用于存储） |
| 数量 > 0 | `CHECK (CAST(quantity AS REAL) > 0)` |
| 利率区间 | `CHECK (interest_rate IS NULL OR (CAST(interest_rate AS REAL) >= 0 AND CAST(interest_rate AS REAL) < 1))` |
| 日期格式 | `CHECK (date(date_col) IS NOT NULL)` |
| 交易冲正不得自指 | `CHECK (reverses_id IS NULL OR reverses_id <> id)` |
| 同一 household 内账户与资产一致 | 复合外键（§4） |
| 交易日期不得早于资产取得日 | 应用层校验 + 审计 |
| `valid_at <= recorded_at` | 应用层校验（DB 层用 CHECK 也能做，但要处理时间格式） |

> **注意**：`CHECK (CAST(x AS REAL) …)` 里的 REAL 只是把文本转成数做**比较**，
> 存储仍然是 TEXT，比较过程不产生持久化误差。这与"用 REAL 存金额"是两件事。

## 14. 备份与恢复

- 备份：SQLite `.backup` API → 目标文件 → 校验可打开。
- 恢复：停服务 → 替换文件 → `PRAGMA integrity_check` → 全表行数与关键合计比对。
- 测试：备份 → 破坏（随机写脏数据）→ 恢复 → 断言与备份前逐表一致（Golden 对拍）。

**已实现**（`src/vlab/infrastructure/backup.py`）：

```python
backup_database(source_path, dest_path)   # 在线一致性快照
restore_database(backup_path, target_path) # 覆盖前先留 <target>.pre-restore 旁挂文件
verify_database(path)                     # integrity_check + 关键表计数
table_counts(path)                        # 各表行数
```

两条不能省的规矩：

1. **用 `Connection.backup()` 而不是复制文件。** 复制文件可能拷到半个事务；
   `backup()` 拿到的是一致性快照。
2. **恢复前留旁挂文件。** 恢复本身不可逆，删掉的是用户的账本 ——
   覆盖前先 `backup_database(target, target + ".pre-restore")`，
   出问题还能退回去。
