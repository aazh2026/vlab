# -*- coding: utf-8 -*-
"""资产定义 / Assets, categories and instruments.

三个概念必须分开
----------------
* **Instrument（金融产品定义）**：沪深300ETF 的行情定义，symbol/market/currency/quote_source。
  全世界就一条。
* **Asset（个人持有的资产）**：我账户里持有的"这一份沪深300ETF"，带账户、持有比例、
  取得日期、估值方式。
* **Holding（持仓数量）**：我有**多少**。

同一个 ETF 在两个账户持有 → 两条 Asset（或一条 Asset + 两条 Holding），
但 Instrument 永远只有一条。把它混在一起会导致"一份持仓被复制成两份资产"，
或者"改一次行情定义就改动了所有持仓"。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from ...core.currency import normalize_currency
from ...core.errors import ValidationError

__all__ = [
    "AssetCategory",
    "FinancialInstrument",
    "Asset",
    "VALUATION_MANUAL",
    "VALUATION_MARKET",
    "VALUATION_MODEL",
    "VALUATION_METHODS",
    "STATUS_ACTIVE",
    "STATUS_ARCHIVED",
]

VALUATION_MANUAL = "MANUAL"
VALUATION_MARKET = "MARKET"
VALUATION_MODEL = "MODEL"
VALUATION_METHODS = (VALUATION_MANUAL, VALUATION_MARKET, VALUATION_MODEL)

STATUS_ACTIVE = "ACTIVE"
STATUS_ARCHIVED = "ARCHIVED"

_MARKETS = ("cn", "hk", "us")


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("%s 不能为空" % field)
    return value.strip()


@dataclass(frozen=True)
class AssetCategory:
    """可配置的资产分类（两级：parent_id 可空）。"""

    id: str
    code: str
    name: str
    asset_class: str
    parent_id: Optional[str] = None
    is_active: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", _require_text(self.id, "分类 id"))
        object.__setattr__(self, "code", _require_text(self.code, "分类 code"))
        object.__setattr__(self, "name", _require_text(self.name, "分类名"))
        object.__setattr__(
            self, "asset_class", _require_text(self.asset_class, "asset_class")
        )


@dataclass(frozen=True)
class FinancialInstrument:
    """金融产品定义（行情标的）。"""

    id: str
    symbol: str
    market: str
    currency: str
    quote_source: Optional[str] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", _require_text(self.id, "标的 id"))
        object.__setattr__(self, "symbol", _require_text(self.symbol, "symbol"))
        if self.market not in _MARKETS:
            raise ValidationError(
                "未知的 market：%r（可选 %s）" % (self.market, ", ".join(_MARKETS))
            )
        object.__setattr__(self, "currency", normalize_currency(self.currency))


@dataclass(frozen=True)
class Asset:
    """个人持有的一份资产。"""

    id: str
    household_id: str
    name: str
    asset_type: str
    currency: str
    category_id: Optional[str] = None
    account_id: Optional[str] = None
    instrument_id: Optional[str] = None
    subtype: Optional[str] = None
    acquisition_date: Optional[date] = None
    valuation_method: str = VALUATION_MANUAL
    market_symbol: Optional[str] = None
    ownership_ratio: Decimal = Decimal(1)
    status: str = STATUS_ACTIVE
    description: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", _require_text(self.id, "资产 id"))
        object.__setattr__(
            self, "household_id", _require_text(self.household_id, "household_id")
        )
        object.__setattr__(self, "name", _require_text(self.name, "资产名"))
        object.__setattr__(
            self, "asset_type", _require_text(self.asset_type, "asset_type")
        )
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        if self.valuation_method not in VALUATION_METHODS:
            raise ValidationError(
                "未知的估值方式：%r（可选 %s）"
                % (self.valuation_method, ", ".join(VALUATION_METHODS))
            )
        if self.status not in (STATUS_ACTIVE, STATUS_ARCHIVED):
            raise ValidationError("未知的资产状态：%r" % self.status)
        ratio = self.ownership_ratio
        if not isinstance(ratio, Decimal):
            object.__setattr__(self, "ownership_ratio", Decimal(str(ratio)))
        if self.ownership_ratio <= 0:
            raise ValidationError("持有比例必须为正：%r" % self.ownership_ratio)

    @property
    def is_active(self) -> bool:
        return self.status == STATUS_ACTIVE

    def archive(self) -> "Asset":
        """归档（保留历史）。"""
        return Asset(
            id=self.id,
            household_id=self.household_id,
            name=self.name,
            asset_type=self.asset_type,
            currency=self.currency,
            category_id=self.category_id,
            account_id=self.account_id,
            instrument_id=self.instrument_id,
            subtype=self.subtype,
            acquisition_date=self.acquisition_date,
            valuation_method=self.valuation_method,
            market_symbol=self.market_symbol,
            ownership_ratio=self.ownership_ratio,
            status=STATUS_ARCHIVED,
            description=self.description,
            created_at=self.created_at,
            updated_at=self.updated_at,
        )
