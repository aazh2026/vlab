# -*- coding: utf-8 -*-
"""Schema 迁移 / Schema migrations.

规矩
----
1. **迁移只增不改。** 已经应用过的版本不允许改内容 —— 要改就写新版本。
2. **迁移必须幂等。** 同一个库跑两次，第二次什么都不做（版本号已记录）。
3. **每个迁移是一个事务。** 要么整版应用，要么什么都没有。
4. **金额永远是 TEXT。** ``CHECK (CAST(x AS REAL) ...)`` 里的 REAL 只用于
   **比较**，不用于存储（见 ``docs/database/SQLITE_SCHEMA.md`` §13）。
5. **需要看库状态才能决定的步骤写成 ``f(conn)``。** 有些事情 SQL 表达不了
   （"这列在不在？在就不 ADD"），这类步骤在同一个事务里跑。

版本表::

    schema_migrations(version INTEGER PRIMARY KEY, name TEXT, applied_at TEXT)
"""
from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from typing import Any, Callable, List, Sequence, Tuple, Union

__all__ = ["MIGRATIONS", "migrate", "applied_versions", "current_version"]

#: 一条迁移语句可以是：
#: - ``str``：纯 SQL；
#: - ``(sql, params)``：带参数；
#: - 可调用对象 ``f(conn)``：需要看一眼库的状态再决定（第一条 ``ALTER TABLE``
#:   迁移就是这么写的 —— SQLite 没有 ``ADD COLUMN IF NOT EXISTS``）。
Statement = Union[str, Tuple[str, Sequence[Any]], Callable[[sqlite3.Connection], None]]
Migration = Tuple[int, str, Sequence[Statement]]

#: 默认资产分类（迁移 002 播种）。分类是**可配置**的，这里只是给个起点。
_DEFAULT_CATEGORY_ROWS = (
    ("cat_cash", None, "cash", "现金及存款", "cash"),
    ("cat_equity", None, "equity", "股票", "equity"),
    ("cat_fund", None, "fund", "基金与 ETF", "fund"),
    ("cat_bond", None, "bond", "债券", "fixed_income"),
    ("cat_metal", None, "metal", "贵金属", "precious_metal"),
    ("cat_property", None, "property", "房地产", "real_estate"),
    ("cat_other", None, "other", "其他资产", "other"),
)

_SEED_CATEGORY_SQL = (
    "INSERT OR IGNORE INTO asset_categories"
    " (id, parent_id, code, name, asset_class, is_active)"
    " VALUES (?, ?, ?, ?, ?, 1)"
)

#: 带参数的语句写成 ``(sql, params)``，纯 SQL 写成字符串。
_SEED_CATEGORIES = tuple((_SEED_CATEGORY_SQL, row) for row in _DEFAULT_CATEGORY_ROWS)


def _add_liability_ownership_ratio(conn: sqlite3.Connection) -> None:
    """给 ``liabilities`` 表补上 ``ownership_ratio`` 列。

    这是仓库里**第一条** ``ALTER TABLE`` 迁移，所以要自己保证幂等：
    SQLite 没有 ``ADD COLUMN IF NOT EXISTS``，只能先看列在不在。
    """
    columns = {
        row[1] for row in conn.execute("PRAGMA table_info(liabilities)")
    }
    if "ownership_ratio" in columns:
        return
    conn.execute(
        "ALTER TABLE liabilities ADD COLUMN ownership_ratio TEXT NOT NULL"
        " DEFAULT '1' CHECK (CAST(ownership_ratio AS REAL) > 0)"
    )

_INITIAL_SCHEMA = (
    # -- 主体与账户 ---------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS households (
        id              TEXT PRIMARY KEY,
        name            TEXT NOT NULL,
        base_currency   TEXT NOT NULL CHECK (length(base_currency) = 3),
        timezone        TEXT NOT NULL DEFAULT 'Asia/Shanghai',
        valuation_date  TEXT,
        created_at      TEXT NOT NULL,
        updated_at      TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS accounts (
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
    )
    """,
    # 复合外键的父键：accounts(household_id, id) 必须唯一
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_accounts_household_id ON accounts(household_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_accounts_household ON accounts(household_id)",
    # -- 分类、标的、资产 ---------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS asset_categories (
        id          TEXT PRIMARY KEY,
        parent_id   TEXT,
        code        TEXT NOT NULL UNIQUE,
        name        TEXT NOT NULL,
        asset_class TEXT NOT NULL,
        is_active   INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0,1)),
        FOREIGN KEY (parent_id) REFERENCES asset_categories(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS instruments (
        id           TEXT PRIMARY KEY,
        symbol       TEXT NOT NULL,
        market       TEXT NOT NULL CHECK (market IN ('cn','hk','us')),
        currency     TEXT NOT NULL CHECK (length(currency) = 3),
        quote_source TEXT,
        UNIQUE (market, symbol)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS assets (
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
        ownership_ratio   TEXT NOT NULL DEFAULT '1'
                            CHECK (CAST(ownership_ratio AS REAL) > 0),
        status            TEXT NOT NULL DEFAULT 'ACTIVE' CHECK (status IN ('ACTIVE','ARCHIVED')),
        description       TEXT,
        created_at        TEXT NOT NULL,
        updated_at        TEXT NOT NULL,
        FOREIGN KEY (household_id)   REFERENCES households(id),
        FOREIGN KEY (category_id)    REFERENCES asset_categories(id),
        FOREIGN KEY (instrument_id)  REFERENCES instruments(id),
        -- 账户与资产必须属于同一个 household：复合外键兜住
        FOREIGN KEY (household_id, account_id) REFERENCES accounts(household_id, id)
    )
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_assets_household_id ON assets(household_id, id)",
    "CREATE INDEX IF NOT EXISTS idx_assets_household ON assets(household_id)",
    "CREATE INDEX IF NOT EXISTS idx_assets_account ON assets(account_id)",
    # -- 持仓（投影） --------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS holdings (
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
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_holdings_account ON holdings(account_id)",
    # -- 交易与现金流 --------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS transactions (
        id                  TEXT PRIMARY KEY,
        household_id        TEXT NOT NULL,
        asset_id            TEXT NOT NULL,
        account_id          TEXT,
        transaction_type    TEXT NOT NULL CHECK (transaction_type IN
                            ('BUY','SELL','DEPOSIT','WITHDRAW','DIVIDEND','INTEREST',
                             'FEE','SPLIT','TRANSFER','ADJUSTMENT')),
        transaction_date    TEXT NOT NULL CHECK (date(transaction_date) IS NOT NULL),
        valid_at            TEXT NOT NULL CHECK (date(valid_at) IS NOT NULL),
        quantity            TEXT,
        unit_price          TEXT,
        amount              TEXT NOT NULL,
        currency            TEXT NOT NULL CHECK (length(currency) = 3),
        fee                 TEXT NOT NULL DEFAULT '0',
        fx_rate             TEXT,
        fx_rate_date        TEXT,
        external_reference  TEXT,
        status              TEXT NOT NULL DEFAULT 'POSTED'
                            CHECK (status IN ('POSTED','REVERSED','VOID')),
        reverses_id         TEXT,
        split_ratio         TEXT,
        notes               TEXT,
        created_at          TEXT NOT NULL,
        FOREIGN KEY (household_id, asset_id) REFERENCES assets(household_id, id),
        FOREIGN KEY (account_id)                  REFERENCES accounts(id),
        FOREIGN KEY (reverses_id)                 REFERENCES transactions(id),
        CHECK (reverses_id IS NULL OR reverses_id <> id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_transactions_asset ON transactions(asset_id, transaction_date)",
    "CREATE INDEX IF NOT EXISTS idx_transactions_date ON transactions(transaction_date)",
    """
    CREATE TABLE IF NOT EXISTS cash_flows (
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
    )
    """,
    # 交易 → 现金流的去重闸：同一交易只允许产生一条现金流水
    """
    CREATE UNIQUE INDEX IF NOT EXISTS idx_cashflow_txn_unique
        ON cash_flows(source_reference)
        WHERE source_type = 'transaction'
    """,
    # -- 负债 ----------------------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS liabilities (
        id                  TEXT PRIMARY KEY,
        household_id        TEXT NOT NULL,
        account_id          TEXT,
        name                TEXT NOT NULL,
        liability_type      TEXT NOT NULL CHECK (liability_type IN
                            ('mortgage','personal_loan','other')),
        currency            TEXT NOT NULL CHECK (length(currency) = 3),
        original_principal  TEXT NOT NULL,
        outstanding_principal TEXT NOT NULL,
        interest_rate       TEXT CHECK (interest_rate IS NULL OR
                            (CAST(interest_rate AS REAL) >= 0 AND CAST(interest_rate AS REAL) < 1)),
        repayment_method    TEXT CHECK (repayment_method IS NULL OR
                            repayment_method IN ('annuity','linear','manual')),
        start_date          TEXT,
        maturity_date       TEXT,
        status              TEXT NOT NULL DEFAULT 'ACTIVE'
                            CHECK (status IN ('ACTIVE','PAID_OFF','ARCHIVED')),
        created_at          TEXT NOT NULL,
        updated_at          TEXT NOT NULL,
        CHECK (CAST(outstanding_principal AS REAL) <= CAST(original_principal AS REAL)),
        FOREIGN KEY (household_id) REFERENCES households(id),
        FOREIGN KEY (account_id)   REFERENCES accounts(id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS liability_snapshots (
        id                    TEXT PRIMARY KEY,
        liability_id          TEXT NOT NULL,
        as_of_date            TEXT NOT NULL CHECK (date(as_of_date) IS NOT NULL),
        outstanding_principal TEXT NOT NULL,
        currency              TEXT NOT NULL CHECK (length(currency) = 3),
        source                TEXT NOT NULL CHECK (source IN ('scheduled','actual','manual')),
        recorded_at           TEXT NOT NULL,
        FOREIGN KEY (liability_id) REFERENCES liabilities(id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_liability_date ON liability_snapshots(liability_id, as_of_date)",
    # -- 估值、行情、汇率 ----------------------------------------------
    """
    CREATE TABLE IF NOT EXISTS data_sources (
        id            TEXT PRIMARY KEY,
        name          TEXT NOT NULL,
        provider_type TEXT NOT NULL,
        description   TEXT,
        is_enabled    INTEGER NOT NULL DEFAULT 1 CHECK (is_enabled IN (0,1)),
        created_at    TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS valuations (
        id              TEXT PRIMARY KEY,
        asset_id        TEXT NOT NULL,
        valuation_date  TEXT NOT NULL CHECK (date(valuation_date) IS NOT NULL),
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
        evidence_refs   TEXT,
        recorded_at     TEXT NOT NULL,
        notes           TEXT,
        FOREIGN KEY (asset_id)  REFERENCES assets(id),
        FOREIGN KEY (source_id) REFERENCES data_sources(id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_valuations_asset_date ON valuations(asset_id, valuation_date)",
    """
    CREATE TABLE IF NOT EXISTS market_quotes (
        id             TEXT PRIMARY KEY,
        instrument_id  TEXT NOT NULL,
        source_id      TEXT NOT NULL,
        quote_date     TEXT NOT NULL CHECK (date(quote_date) IS NOT NULL),
        price          TEXT NOT NULL CHECK (CAST(price AS REAL) > 0),
        currency       TEXT NOT NULL CHECK (length(currency) = 3),
        price_type     TEXT NOT NULL CHECK (price_type IN
                       ('close','adjusted_close','nav','open','high','low')),
        quality_status TEXT NOT NULL
                       CHECK (quality_status IN ('OK','STALE','SUSPECT','QUARANTINED')),
        provenance     TEXT NOT NULL CHECK (provenance IN
                       ('actual','proxy','synthetic','user_entered','imported')),
        retrieved_at   TEXT NOT NULL,
        FOREIGN KEY (instrument_id) REFERENCES instruments(id),
        FOREIGN KEY (source_id)     REFERENCES data_sources(id),
        UNIQUE (instrument_id, source_id, quote_date, price_type)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_quotes_instrument_date ON market_quotes(instrument_id, quote_date)",
    """
    CREATE TABLE IF NOT EXISTS fx_rates (
        id             TEXT PRIMARY KEY,
        base_currency  TEXT NOT NULL CHECK (length(base_currency) = 3),
        quote_currency TEXT NOT NULL CHECK (length(quote_currency) = 3),
        rate_date      TEXT NOT NULL CHECK (date(rate_date) IS NOT NULL),
        rate           TEXT NOT NULL CHECK (CAST(rate AS REAL) > 0),
        source_id      TEXT NOT NULL,
        quality_status TEXT NOT NULL CHECK (quality_status IN ('OK','STALE','SUSPECT')),
        retrieved_at   TEXT NOT NULL,
        FOREIGN KEY (source_id) REFERENCES data_sources(id),
        UNIQUE (base_currency, quote_currency, rate_date, source_id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_fx_pair_date ON fx_rates(base_currency, quote_currency, rate_date)",
    # -- 快照、审计、导入、设置 -----------------------------------------
    """
    CREATE TABLE IF NOT EXISTS wealth_snapshots (
        id                    TEXT PRIMARY KEY,
        household_id          TEXT NOT NULL,
        as_of_date            TEXT NOT NULL CHECK (date(as_of_date) IS NOT NULL),
        base_currency         TEXT NOT NULL CHECK (length(base_currency) = 3),
        total_assets          TEXT NOT NULL,
        total_liabilities     TEXT NOT NULL,
        net_worth             TEXT NOT NULL,
        unvalued_assets       TEXT NOT NULL DEFAULT '[]',
        data_revision         TEXT NOT NULL,
        calculation_version   TEXT NOT NULL,
        calculated_at         TEXT NOT NULL,
        UNIQUE (household_id, as_of_date, data_revision),
        FOREIGN KEY (household_id) REFERENCES households(id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_snapshots_date ON wealth_snapshots(household_id, as_of_date)",
    """
    CREATE TABLE IF NOT EXISTS audit_events (
        id           TEXT PRIMARY KEY,
        entity_type  TEXT NOT NULL,
        entity_id    TEXT NOT NULL,
        action       TEXT NOT NULL,
        before_data  TEXT,
        after_data   TEXT,
        occurred_at  TEXT NOT NULL,
        reason       TEXT
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_events(entity_type, entity_id)",
    """
    CREATE TABLE IF NOT EXISTS import_batches (
        id           TEXT PRIMARY KEY,
        file_name    TEXT NOT NULL,
        import_type  TEXT NOT NULL CHECK (import_type IN ('asset','transaction','valuation')),
        status       TEXT NOT NULL CHECK (status IN
                       ('staged','validated','committed','failed','cancelled')),
        total_rows   INTEGER NOT NULL DEFAULT 0,
        success_rows INTEGER NOT NULL DEFAULT 0,
        error_rows   INTEGER NOT NULL DEFAULT 0,
        skipped_rows INTEGER NOT NULL DEFAULT 0,
        created_at   TEXT NOT NULL,
        committed_at TEXT
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS import_rows (
        id              TEXT PRIMARY KEY,
        batch_id        TEXT NOT NULL,
        row_number      INTEGER NOT NULL,
        raw_data        TEXT NOT NULL,
        normalized_data TEXT,
        status          TEXT NOT NULL CHECK (status IN
                        ('pending','valid','invalid','duplicate','imported','skipped')),
        error_message   TEXT,
        created_at      TEXT NOT NULL,
        UNIQUE (batch_id, row_number),
        FOREIGN KEY (batch_id) REFERENCES import_batches(id)
    )
    """,
    "CREATE INDEX IF NOT EXISTS idx_import_rows_batch ON import_rows(batch_id, status)",
    """
    CREATE TABLE IF NOT EXISTS app_settings (
        key        TEXT PRIMARY KEY,
        value      TEXT NOT NULL,
        updated_at TEXT NOT NULL
    )
    """,
)


#: 迁移清单。**只增不改**。
MIGRATIONS: Tuple[Migration, ...] = (
    (1, "initial_schema", _INITIAL_SCHEMA),
    (2, "seed_asset_categories", _SEED_CATEGORIES),
    (3, "add_liability_ownership_ratio", (_add_liability_ownership_ratio,)),
)


def applied_versions(conn: sqlite3.Connection) -> List[int]:
    """已经应用的迁移版本号（升序）。"""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations ("
        " version INTEGER PRIMARY KEY,"
        " name TEXT NOT NULL,"
        " applied_at TEXT NOT NULL)"
    )
    rows = conn.execute("SELECT version FROM schema_migrations ORDER BY version").fetchall()
    return [int(r["version"]) for r in rows]


def current_version(conn: sqlite3.Connection) -> int:
    """当前 schema 版本（没有迁移过是 0）。"""
    versions = applied_versions(conn)
    return versions[-1] if versions else 0


def migrate(conn: sqlite3.Connection) -> List[str]:
    """应用尚未应用的迁移，返回本次应用的迁移名列表。

    幂等：已经应用过的版本会被跳过；重复调用返回空列表。
    """
    done = set(applied_versions(conn))
    applied: List[str] = []
    for version, name, statements in MIGRATIONS:
        if version in done:
            continue
        conn.execute("BEGIN IMMEDIATE")
        try:
            for stmt in statements:
                if callable(stmt):
                    stmt(conn)
                elif isinstance(stmt, tuple):
                    sql, params = stmt
                    conn.execute(sql, params)
                else:
                    conn.execute(stmt)
            conn.execute(
                "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, ?)",
                (version, name, datetime.now(timezone.utc).isoformat(timespec="seconds")),
            )
            conn.execute("COMMIT")
        except Exception:
            conn.execute("ROLLBACK")
            raise
        applied.append(name)
    return applied
