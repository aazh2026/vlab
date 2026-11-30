# -*- coding: utf-8 -*-
"""币种与汇率 / Currency and FX rates.

要点
----
* 币种是**标识**（ISO 4217 三字码），汇率是**某个时点的值** —— 两者不是一回事，
  所以汇率单独建模（:class:`FxRate`）。
* 取汇率的契约是"**取不到就是取不到**"：返回 ``None`` 表示没有，
  **绝不返回 0，也不返回 1**。返回 1 等于假设"两个币种同价"，那是凭空造数。

现状差距（见 ``docs/methodology/FX_CONVERSION.md``）：现有回测在汇率缺失时
把美元价格原样混进人民币组合（``engine.py:473``），且不报告。财富域不这么干。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Dict, List, Optional, Sequence, Tuple

try:  # Python 3.8+
    from typing import Protocol, runtime_checkable
except ImportError:  # pragma: no cover
    from typing_extensions import Protocol, runtime_checkable  # type: ignore

from .errors import ValidationError
from .money import MINOR_UNITS, DEFAULT_MINOR_UNITS

__all__ = [
    "Currency",
    "FxRate",
    "CurrencyConverter",
    "QUALITY_OK",
    "QUALITY_STALE",
    "QUALITY_SUSPECT",
    "normalize_currency",
    "minor_units",
]

QUALITY_OK = "OK"
QUALITY_STALE = "STALE"
QUALITY_SUSPECT = "SUSPECT"


def normalize_currency(code: str) -> str:
    """归一化币种码：大写、去空格、校验三字母。"""
    if not isinstance(code, str):
        raise ValidationError("币种必须是字符串，收到 %s" % type(code).__name__)
    c = code.strip().upper()
    if len(c) != 3 or not c.isalpha() or not c.isascii():
        raise ValidationError("币种必须是 ISO 4217 三字码，收到 %r" % code)
    return c


def minor_units(currency: str) -> int:
    """币种小数位；未知币种按 2 位。"""
    return MINOR_UNITS.get(normalize_currency(currency), DEFAULT_MINOR_UNITS)


@dataclass(frozen=True)
class Currency:
    """币种。"""

    code: str
    minor_units: int = -1

    def __post_init__(self) -> None:
        object.__setattr__(self, "code", normalize_currency(self.code))
        if self.minor_units < 0:
            object.__setattr__(self, "minor_units", minor_units(self.code))
        elif self.minor_units > 6:
            raise ValidationError("小数位不合理：%r" % self.minor_units)


@dataclass(frozen=True)
class FxRate:
    """某个币种对在某个日期的汇率。

    ``rate`` 的含义是：1 单位 base_currency 值多少 quote_currency。
    """

    base_currency: str
    quote_currency: str
    rate_date: date
    rate: Decimal
    source_id: Optional[str] = None
    quality_status: str = QUALITY_OK
    retrieved_at: Optional[datetime] = None

    def __post_init__(self) -> None:
        object.__setattr__(self, "base_currency", normalize_currency(self.base_currency))
        object.__setattr__(self, "quote_currency", normalize_currency(self.quote_currency))
        if self.base_currency == self.quote_currency:
            raise ValidationError("汇率的两个币种不能相同：%s" % self.base_currency)
        if not isinstance(self.rate, Decimal):
            from .money import _to_decimal  # 局部导入避免循环依赖

            object.__setattr__(self, "rate", _to_decimal(self.rate))
        if self.rate <= 0:
            raise ValidationError(
                "汇率必须是正数，收到 %r —— 0 或负汇率是坏数据，不是'缺失'" % self.rate
            )
        if self.quality_status not in (QUALITY_OK, QUALITY_STALE, QUALITY_SUSPECT):
            raise ValidationError("未知的汇率质量状态：%r" % self.quality_status)

    def inverse(self) -> "FxRate":
        """反向汇率（1/原始）。"""
        return FxRate(
            base_currency=self.quote_currency,
            quote_currency=self.base_currency,
            rate_date=self.rate_date,
            rate=Decimal(1) / self.rate,
            source_id=self.source_id,
            quality_status=self.quality_status,
            retrieved_at=self.retrieved_at,
        )


@runtime_checkable
class CurrencyConverter(Protocol):
    """汇率查询契约。

    实现方负责按 ``as_of`` 找到那天（或之前最近）的汇率。
    **取不到必须返回 ``None``**，不允许用 0 或 1 兜底。
    """

    def rate(self, base: str, quote: str, as_of: date) -> Optional[Decimal]:
        ...


class InMemoryFxTable:
    """内存汇率表（领域层与测试用；生产用 SQLite 实现同一个契约）。

    查不到返回 ``None``。找不到直接对时可以走三角兑换（经中间币）。
    """

    def __init__(
        self,
        rows: Sequence[FxRate] = (),
        intermediate: Sequence[str] = ("USD",),
    ) -> None:
        self._rows: List[FxRate] = []
        for r in rows:
            self._rows.append(r)
        self._rows.sort(key=lambda r: (r.base_currency, r.quote_currency, r.rate_date))
        self._intermediate = tuple(normalize_currency(c) for c in intermediate)

    def add(self, rate: FxRate) -> None:
        self._rows.append(rate)
        self._rows.sort(key=lambda r: (r.base_currency, r.quote_currency, r.rate_date))

    # -- 内部：找某个币种对在 as_of 之前（含当天）的最近一条 -------------
    def _direct(self, base: str, quote: str, as_of: date) -> Optional[FxRate]:
        best: Optional[FxRate] = None
        for r in self._rows:
            if r.base_currency == base and r.quote_currency == quote and r.rate_date <= as_of:
                if best is None or r.rate_date > best.rate_date:
                    best = r
        return best

    def rate(self, base: str, quote: str, as_of: date) -> Optional[Decimal]:
        base = normalize_currency(base)
        quote = normalize_currency(quote)
        if base == quote:
            return Decimal(1)
        direct = self._direct(base, quote, as_of)
        if direct is not None:
            return direct.rate
        for mid in self._intermediate:
            if mid in (base, quote):
                continue
            a = self._direct(base, mid, as_of)
            b = self._direct(mid, quote, as_of)
            if a is not None and b is not None:
                return a.rate * b.rate
        return None

    def rate_with_detail(self, base: str, quote: str, as_of: date) -> Tuple[Optional[Decimal], Optional[List[FxRate]]]:
        """返回 (汇率, 用到的汇率链)。取不到时两者都是 ``None``。"""
        base = normalize_currency(base)
        quote = normalize_currency(quote)
        if base == quote:
            return Decimal(1), []
        direct = self._direct(base, quote, as_of)
        if direct is not None:
            return direct.rate, [direct]
        for mid in self._intermediate:
            if mid in (base, quote):
                continue
            a = self._direct(base, mid, as_of)
            b = self._direct(mid, quote, as_of)
            if a is not None and b is not None:
                return a.rate * b.rate, [a, b]
        return None, None

    def pairs(self) -> Dict[Tuple[str, str], List[FxRate]]:
        out: Dict[Tuple[str, str], List[FxRate]] = {}
        for r in self._rows:
            out.setdefault((r.base_currency, r.quote_currency), []).append(r)
        return out
