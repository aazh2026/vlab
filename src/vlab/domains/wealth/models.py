# -*- coding: utf-8 -*-
"""财富主体、资产负债表与快照 / Household, balance sheet and snapshots.

三个对象
--------
* :class:`Household` —— 财富归属主体与全局设置（本位币、时区、估值日）。
* :class:`BalanceSheet` —— 某个时点的资产/负债明细 + 合计 + **待估值清单**。
* :class:`WealthSnapshot` —— 一次计算的结果，带输入版本与计算口径版本。

"待估值清单"是刻意设计的
-------------------------
缺估值时如果只是不计入合计，读者看到的是"总额少了一项"，但不知道少了什么。
所以 :class:`BalanceSheet` 单独留一份 ``unvalued`` 清单，
快照也把它存下来 —— **缺失必须可见**。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from ...core.currency import normalize_currency
from ...core.errors import ValidationError

__all__ = [
    "Household",
    "AssetLine",
    "LiabilityLine",
    "UnvaluedItem",
    "BalanceSheet",
    "WealthSnapshot",
    "REASON_NO_VALUATION",
    "REASON_MISSING_FX",
    "REASON_STALE_QUOTE",
]

REASON_NO_VALUATION = "no_valuation"
REASON_MISSING_FX = "missing_fx"
REASON_STALE_QUOTE = "stale_quote"
REASON_OWNERSHIP = "ownership_ratio"


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("%s 不能为空" % field)
    return value.strip()


@dataclass(frozen=True)
class Household:
    """财富主体。"""

    id: str
    name: str
    base_currency: str
    timezone: str = "Asia/Shanghai"
    valuation_date: Optional[date] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", _require_text(self.id, "household id"))
        object.__setattr__(self, "name", _require_text(self.name, "household 名"))
        object.__setattr__(self, "base_currency", normalize_currency(self.base_currency))
        object.__setattr__(self, "timezone", _require_text(self.timezone, "timezone"))

    def with_base_currency(self, currency: str) -> "Household":
        """改本位币。

        **不改任何原始金额** —— 历史视图用新本位币重算即可（见
        ``docs/methodology/NET_WORTH_CALCULATION.md``）。
        """
        return Household(
            id=self.id,
            name=self.name,
            base_currency=normalize_currency(currency),
            timezone=self.timezone,
            valuation_date=self.valuation_date,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )


@dataclass(frozen=True)
class AssetLine:
    """资产负债表上的一项资产。"""

    asset_id: str
    name: str
    currency: str
    amount: Decimal
    base_amount: Optional[Decimal] = None
    fx_rate: Optional[Decimal] = None
    fx_rate_date: Optional[date] = None
    fx_source_id: Optional[str] = None
    valuation_id: Optional[str] = None
    method: Optional[str] = None
    quality_status: Optional[str] = None
    account_id: Optional[str] = None
    ownership_ratio: Decimal = Decimal(1)

    def __post_init__(self) -> None:
        object.__setattr__(self, "asset_id", _require_text(self.asset_id, "asset_id"))
        object.__setattr__(self, "name", _require_text(self.name, "资产名"))
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        for field in ("amount", "base_amount", "fx_rate", "ownership_ratio"):
            value = getattr(self, field)
            if value is None:
                continue
            if not isinstance(value, Decimal):
                object.__setattr__(self, field, Decimal(str(value)))
        if self.ownership_ratio <= 0:
            raise ValidationError("持有比例必须为正：%r" % self.ownership_ratio)

    @property
    def is_valued(self) -> bool:
        """是否已完成本位币折算。"""
        return self.base_amount is not None


@dataclass(frozen=True)
class LiabilityLine:
    """资产负债表上的一项负债。"""

    liability_id: str
    name: str
    currency: str
    amount: Decimal
    base_amount: Optional[Decimal] = None
    fx_rate: Optional[Decimal] = None
    fx_rate_date: Optional[date] = None
    fx_source_id: Optional[str] = None
    snapshot_id: Optional[str] = None
    source: Optional[str] = None
    account_id: Optional[str] = None
    ownership_ratio: Decimal = Decimal(1)

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "liability_id", _require_text(self.liability_id, "liability_id")
        )
        object.__setattr__(self, "name", _require_text(self.name, "负债名"))
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        for field in ("amount", "base_amount", "fx_rate", "ownership_ratio"):
            value = getattr(self, field)
            if value is None:
                continue
            if not isinstance(value, Decimal):
                object.__setattr__(self, field, Decimal(str(value)))

    @property
    def is_valued(self) -> bool:
        return self.base_amount is not None


@dataclass(frozen=True)
class UnvaluedItem:
    """没完成估值的项 —— 必须出现在结果里，而不是悄悄消失。"""

    subject_type: str          # "asset" | "liability"
    subject_id: str
    name: str
    currency: str
    reason: str

    def __post_init__(self) -> None:
        if self.subject_type not in ("asset", "liability"):
            raise ValidationError("未知的 subject_type：%r" % self.subject_type)
        object.__setattr__(self, "subject_id", _require_text(self.subject_id, "subject_id"))
        object.__setattr__(self, "name", _require_text(self.name, "名称"))
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        object.__setattr__(self, "reason", _require_text(self.reason, "reason"))


@dataclass(frozen=True)
class BalanceSheet:
    """某个时点的资产负债表。"""

    as_of_date: date
    base_currency: str
    asset_lines: List[AssetLine] = field(default_factory=list)
    liability_lines: List[LiabilityLine] = field(default_factory=list)
    total_assets: Decimal = Decimal(0)
    total_liabilities: Decimal = Decimal(0)
    net_worth: Decimal = Decimal(0)
    unvalued: List[UnvaluedItem] = field(default_factory=list)
    #: 抵押关联：``{asset_id: liability_id}``。读者要看得见"这笔房贷抵的是
    #: 这套房" —— 只看资产和负债两张平铺的表，看不出它们是一对。
    linked_liabilities: Dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_currency", normalize_currency(self.base_currency))
        for field in ("total_assets", "total_liabilities", "net_worth"):
            value = getattr(self, field)
            if not isinstance(value, Decimal):
                object.__setattr__(self, field, Decimal(str(value)))

    @property
    def has_unvalued(self) -> bool:
        return bool(self.unvalued)


@dataclass(frozen=True)
class WealthSnapshot:
    """一次财富计算的结果。"""

    id: str
    household_id: str
    as_of_date: date
    base_currency: str
    total_assets: Decimal
    total_liabilities: Decimal
    net_worth: Decimal
    data_revision: str
    calculation_version: str
    calculated_at: Optional[datetime] = None
    unvalued: List[UnvaluedItem] = field(default_factory=list)

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", _require_text(self.id, "快照 id"))
        object.__setattr__(
            self, "household_id", _require_text(self.household_id, "household_id")
        )
        object.__setattr__(self, "base_currency", normalize_currency(self.base_currency))
        for field in ("total_assets", "total_liabilities", "net_worth"):
            value = getattr(self, field)
            if not isinstance(value, Decimal):
                object.__setattr__(self, field, Decimal(str(value)))
        object.__setattr__(self, "data_revision", _require_text(self.data_revision, "data_revision"))
        object.__setattr__(
            self, "calculation_version", _require_text(self.calculation_version, "calculation_version")
        )
