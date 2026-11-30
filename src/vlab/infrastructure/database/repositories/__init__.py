# -*- coding: utf-8 -*-
"""仓储层 / Repositories.

这一层是**唯一**允许写 SQL 的地方。领域层只认领域对象，不知道表的存在。
"""
from __future__ import annotations

from .base import BaseRepository
from .ledger import (
    AccountRepository,
    AssetRepository,
    CategoryRepository,
    HoldingRepository,
    HouseholdRepository,
    InstrumentRepository,
    LiabilityRepository,
    LiabilitySnapshotRepository,
)
from .market import (
    DataSourceRepository,
    FxRateRepository,
    MarketQuoteRepository,
    ValuationRepository,
)
from .records import (
    AuditEventRepository,
    ImportBatchRepository,
    ImportRowRepository,
    SettingsRepository,
    WealthSnapshotRepository,
)
from .transactions import CashFlowRepository, TransactionRepository

__all__ = [
    "BaseRepository",
    "AccountRepository",
    "AssetRepository",
    "AuditEventRepository",
    "CashFlowRepository",
    "CategoryRepository",
    "DataSourceRepository",
    "FxRateRepository",
    "HoldingRepository",
    "HouseholdRepository",
    "ImportBatchRepository",
    "ImportRowRepository",
    "InstrumentRepository",
    "LiabilityRepository",
    "LiabilitySnapshotRepository",
    "MarketQuoteRepository",
    "SettingsRepository",
    "TransactionRepository",
    "ValuationRepository",
    "WealthSnapshotRepository",
]
