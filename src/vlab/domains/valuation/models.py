# -*- coding: utf-8 -*-
"""估值与行情 / Valuations and market quotes.

三个概念
--------
* **Valuation（估值）** —— "我们认定这个资产在这个时点值多少"。
  独立的历史记录，**带日期、带来源、带证据**。
* **MarketQuote（行情）** —— "某个供应商在某个交易日报的价"。
* **DataSource（数据源）** —— 供应商本身。

为什么估值不直接复用行情
------------------------
行情是外部报价；估值是**我们采纳的那个数字**。同一天可能同时有：交易所收盘价、
用户手工估价、模型估值。引擎需要的是"采纳哪一个"，所以选择规则是显式的
（见 :func:`select_valuation`），而不是"取最新的那条行情"。

自动估值**不得覆盖**用户人工估值 —— 这条在选择规则里是第一优先级。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from ...core.currency import normalize_currency
from ...core.errors import ValidationError
from ...core.provenance import (
    PROVENANCE_ALL,
    PROVENANCE_USER_ENTERED,
    QUALITY_ALL,
    QUALITY_OK,
    QUALITY_STALE,
)

__all__ = [
    "DataSource",
    "MarketQuote",
    "Valuation",
    "select_valuation",
    "VALUATION_METHOD_MANUAL",
    "VALUATION_METHOD_MARKET",
    "VALUATION_METHOD_MODEL",
]

VALUATION_METHOD_MANUAL = "MANUAL"
VALUATION_METHOD_MARKET = "MARKET"
VALUATION_METHOD_MODEL = "MODEL"
_VALUATION_METHODS = (
    VALUATION_METHOD_MANUAL,
    VALUATION_METHOD_MARKET,
    VALUATION_METHOD_MODEL,
)

_PRICE_TYPES = ("close", "adjusted_close", "nav", "open", "high", "low")


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("%s 不能为空" % field)
    return value.strip()


@dataclass(frozen=True)
class DataSource:
    """一个数据来源（供应商）。"""

    id: str
    name: str
    provider_type: str
    description: Optional[str] = None
    is_enabled: bool = True

    def __post_init__(self) -> None:
        object.__setattr__(self, "id", _require_text(self.id, "数据源 id"))
        object.__setattr__(self, "name", _require_text(self.name, "数据源名"))
        object.__setattr__(
            self, "provider_type", _require_text(self.provider_type, "provider_type")
        )


@dataclass(frozen=True)
class MarketQuote:
    """某一天的一条行情报价。"""

    id: str
    instrument_id: str
    source_id: str
    quote_date: date
    price: Decimal
    currency: str
    price_type: str = "close"
    quality_status: str = QUALITY_OK
    provenance: str = "actual"
    retrieved_at: Optional[datetime] = None

    def __post_init__(self) -> None:
        for field in ("id", "instrument_id", "source_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValidationError("%s 不能为空" % field)
            object.__setattr__(self, field, value.strip())
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        if not isinstance(self.price, Decimal):
            object.__setattr__(self, "price", Decimal(str(self.price)))
        if self.price <= 0:
            raise ValidationError(
                "价格必须为正：%r（坏数据要打标，不要当缺失）" % self.price
            )
        if self.price_type not in _PRICE_TYPES:
            raise ValidationError("未知的 price_type：%r" % self.price_type)
        if self.quality_status not in QUALITY_ALL:
            raise ValidationError("未知的质量状态：%r" % self.quality_status)
        if self.provenance not in PROVENANCE_ALL:
            raise ValidationError("未知的 provenance：%r" % self.provenance)


@dataclass(frozen=True)
class Valuation:
    """某个时点、某个来源对某个资产的估值。"""

    id: str
    asset_id: str
    valuation_date: date
    amount: Decimal
    currency: str
    method: str = VALUATION_METHOD_MARKET
    source_id: Optional[str] = None
    quality_status: str = QUALITY_OK
    confidence: Optional[Decimal] = None
    fx_rate: Optional[Decimal] = None
    fx_rate_date: Optional[date] = None
    fx_source_id: Optional[str] = None
    recorded_at: Optional[datetime] = None
    evidence_refs: Optional[List[str]] = None
    notes: Optional[str] = None

    def __post_init__(self) -> None:
        for field in ("id", "asset_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValidationError("%s 不能为空" % field)
            object.__setattr__(self, field, value.strip())
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        if not isinstance(self.amount, Decimal):
            object.__setattr__(self, "amount", Decimal(str(self.amount)))
        if self.method not in _VALUATION_METHODS:
            raise ValidationError(
                "未知的估值方式：%r（可选 %s）" % (self.method, ", ".join(_VALUATION_METHODS))
            )
        if self.quality_status not in QUALITY_ALL:
            raise ValidationError("未知的质量状态：%r" % self.quality_status)
        if self.confidence is not None and not isinstance(self.confidence, Decimal):
            object.__setattr__(self, "confidence", Decimal(str(self.confidence)))
        if self.evidence_refs is not None:
            object.__setattr__(self, "evidence_refs", list(self.evidence_refs))

    @property
    def is_manual(self) -> bool:
        return self.method == VALUATION_METHOD_MANUAL


#: 默认估值优先级：**人工 > 用户认可的数据源 > 其他自动行情 > 模型**。
DEFAULT_PRIORITY = (
    VALUATION_METHOD_MANUAL,
    VALUATION_METHOD_MARKET,
    VALUATION_METHOD_MODEL,
)


def select_valuation(
    candidates: Sequence[Valuation],
    priority: Sequence[str] = DEFAULT_PRIORITY,
) -> Optional[Valuation]:
    """按优先级选出该采用的估值。

    * 同一 ``method`` 内，**取日期最新、recorded_at 最新**的那条。
    * ``MANUAL`` 排第一 → **自动估值不会覆盖用户人工估值**。
    * 找不到任何候选时返回 ``None`` —— 调用方要把它记成"未完成估值"，
      **不许用 0 代替**。
    """
    if not candidates:
        return None
    by_method: Dict[str, Valuation] = {}
    for v in candidates:
        current = by_method.get(v.method)
        if current is None:
            by_method[v.method] = v
            continue
        key_new = (v.valuation_date, v.recorded_at or datetime.min)
        key_old = (current.valuation_date, current.recorded_at or datetime.min)
        if key_new > key_old:
            by_method[v.method] = v
    for method in priority:
        if method in by_method:
            return by_method[method]
    return None


def usable_quality(status: str) -> bool:
    """该质量状态是否可直接参与计算。"""
    return status in (QUALITY_OK, QUALITY_STALE, "MANUAL_OK")
