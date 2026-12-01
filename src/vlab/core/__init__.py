# -*- coding: utf-8 -*-
"""vlab 通用值对象 / Shared value objects.

这一层**不依赖任何 IO**：不碰数据库、不碰网络、不碰文件系统。
所有金额、币种、日期、来源标记都在这里定义，
领域模型与计算引擎都基于它，保证"同一件事只有一个定义"。
"""
from __future__ import annotations

from .account import AccountState
from .currency import (
    Currency,
    CurrencyConverter,
    FxRate,
    InMemoryFxTable,
    QUALITY_OK,
    QUALITY_STALE,
    QUALITY_SUSPECT,
    normalize_currency,
)
from .decision import (
    DECISION_ACTIONS,
    DECISION_HOLD,
    DECISION_LIQUIDATE,
    DECISION_REBALANCE,
    StrategyDecision,
    to_decision,
)
from .dates import (
    DAYS_PER_YEAR,
    TRADING_DAYS_PER_YEAR,
    add_months,
    add_years,
    days_between,
    format_date,
    parse_date,
    parse_timestamp,
    year_fraction,
)
from .errors import (
    CurrencyMismatchError,
    DuplicateRecordError,
    ImportValidationError,
    ImmutabilityError,
    MissingDataError,
    ValidationError,
    VlabError,
)
from .money import Money
from .provenance import (
    PROVENANCE_ACTUAL,
    PROVENANCE_ALL,
    PROVENANCE_IMPORTED,
    PROVENANCE_PROXY,
    PROVENANCE_SYNTHETIC,
    PROVENANCE_USER_ENTERED,
    QUALITY_ALL,
    QUALITY_QUARANTINED,
)
from .quality import (
    IMPOSSIBLE_MOVE,
    QualityReport,
    RowQuality,
    assess_rows,
    has_valid_price,
    price_to_decimal,
    untrusted_cut,
    usable_rows,
)
from .validation import (
    BLOCKING_KINDS,
    HANDLED_KINDS,
    Issue,
    check_matrix,
    check_rows,
    check_series,
    validate_matrix,
    validate_rows,
    validate_series,
)
from . import risk_profile

__all__ = [
    "Money",
    "AccountState",
    "Currency",
    "CurrencyConverter",
    "FxRate",
    "InMemoryFxTable",
    "normalize_currency",
    "QUALITY_OK",
    "QUALITY_STALE",
    "QUALITY_SUSPECT",
    "QUALITY_QUARANTINED",
    "QUALITY_ALL",
    "PROVENANCE_ACTUAL",
    "PROVENANCE_PROXY",
    "PROVENANCE_SYNTHETIC",
    "PROVENANCE_USER_ENTERED",
    "PROVENANCE_IMPORTED",
    "PROVENANCE_ALL",
    "IMPOSSIBLE_MOVE",
    "QualityReport",
    "RowQuality",
    "assess_rows",
    "has_valid_price",
    "price_to_decimal",
    "risk_profile",
    "untrusted_cut",
    "usable_rows",
    "parse_date",
    "parse_timestamp",
    "format_date",
    "days_between",
    "add_years",
    "add_months",
    "year_fraction",
    "DAYS_PER_YEAR",
    "TRADING_DAYS_PER_YEAR",
    "VlabError",
    "ValidationError",
    "CurrencyMismatchError",
    "MissingDataError",
    "DuplicateRecordError",
    "ImportValidationError",
    "ImmutabilityError",
    "Issue",
    "BLOCKING_KINDS",
    "HANDLED_KINDS",
    "check_matrix",
    "check_rows",
    "check_series",
    "validate_matrix",
    "validate_rows",
    "validate_series",
    "StrategyDecision",
    "to_decision",
    "DECISION_HOLD",
    "DECISION_REBALANCE",
    "DECISION_LIQUIDATE",
    "DECISION_ACTIONS",
]
