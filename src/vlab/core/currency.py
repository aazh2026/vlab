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

Phase 4c 起，这一层多担一件事：**多币种对表**。
以前行情层只有 USD→CNY 一对，用的是一个扁平字典 ``{日期: 汇率}`` ——
"汇率"和"哪一组货币对"被焊死在同一个结构里，换一组货币对就得换一套函数，
缺汇率时也没地方说"缺的是哪一组、哪一天、因为什么"。

现在：

* 汇率是**表里的一行**（:class:`FxRate`），表里可以放**多组**货币对；
* 取值按日期找（forward-fill），并且带上**这条汇率自己的日期** ——
  它可能不是当天的价；
* 取不到就是 ``None``（**绝不返回 0，也绝不返回 1**）；
* 超过 :data:`STALE_AFTER_DAYS` 天没更新的汇率会被标成 ``STALE`` ——
  仍然用它算，但**必须被报告**（见 :class:`FxLookup`）。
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
    "FxLookup",
    "CurrencyConverter",
    "InMemoryFxTable",
    "QUALITY_OK",
    "QUALITY_STALE",
    "QUALITY_SUSPECT",
    "STALE_AFTER_DAYS",
    "normalize_currency",
    "minor_units",
]

QUALITY_OK = "OK"
QUALITY_STALE = "STALE"
QUALITY_SUSPECT = "SUSPECT"

#: 汇率超过这么多天没更新就算"陈旧"。陈旧的汇率**仍然用来算**
#: （总比没有强），但必须带着滞后天数被报出来 —— 悄悄用一个三周前的
#: 汇率，和用错了它，是两回事。
STALE_AFTER_DAYS = 7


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


@dataclass(frozen=True)
class FxLookup:
    """一次取汇率的结果。

    除了汇率本身，还要带上**这条汇率自己的日期**（它可能不是当天的价）、
    走了哪条路（直接对还是三角兑换）、滞后多少天、新鲜度如何。

    少了后面这几样，"用了哪条汇率"就没法查了 —— 而这正是
    ``docs/methodology/FX_CONVERSION.md`` 第 8 节要求的。
    """

    rate: Decimal
    rate_date: date
    path: Tuple[FxRate, ...] = ()
    stale_days: int = 0
    quality_status: str = QUALITY_OK

    @property
    def is_stale(self) -> bool:
        return self.quality_status == QUALITY_STALE

    @property
    def source_id(self) -> Optional[str]:
        if not self.path:
            return None
        return self.path[0].source_id


class InMemoryFxTable:
    """内存汇率表：一张表里放**多组**货币对。

    查不到返回 ``None``。找不到直接对时可以走三角兑换（经中间币）。

    内部按 (base, quote) 建索引 + 按日期排序，所以查找是 O(log n) ——
    回测热路径上每天每个标的都要查一次，线性扫描会拖垮整轮。
    """

    def __init__(
        self,
        rows: Sequence[FxRate] = (),
        intermediate: Sequence[str] = ("USD",),
        stale_after_days: int = STALE_AFTER_DAYS,
    ) -> None:
        self._rows: List[FxRate] = []
        self._intermediate = tuple(normalize_currency(c) for c in intermediate)
        self._stale_after_days = int(stale_after_days)
        self._index: Dict[Tuple[str, str], List[FxRate]] = {}
        for r in rows:
            self._rows.append(r)
        self._reindex()

    # -- 内部：索引 ----------------------------------------------------------
    def _reindex(self) -> None:
        self._rows.sort(key=lambda r: (r.base_currency, r.quote_currency, r.rate_date))
        self._index = {}
        for r in self._rows:
            self._index.setdefault((r.base_currency, r.quote_currency), []).append(r)

    def add(self, rate: FxRate) -> None:
        self._rows.append(rate)
        self._reindex()

    @property
    def stale_after_days(self) -> int:
        return self._stale_after_days

    def __bool__(self) -> bool:
        """空表是"没有汇率"，不是"汇率是 1"。

        调用方常用 ``if not fx`` 判断"有没有汇率缓存" —— 空表必须
        让这个判断为真，否则"没缓存"会被当成"有缓存且全都不缺"。
        """
        return bool(self._rows)

    # -- 内部：找某个币种对在 as_of 之前（含当天）的最近一条 --------------------
    def _direct(self, base: str, quote: str, as_of: date) -> Optional[FxRate]:
        rows = self._index.get((base, quote))
        if not rows:
            return None
        # rows 按 rate_date 升序；找最后一条 <= as_of
        lo, hi = 0, len(rows)
        while lo < hi:
            mid = (lo + hi) // 2
            if rows[mid].rate_date <= as_of:
                lo = mid + 1
            else:
                hi = mid
        if lo == 0:
            return None
        return rows[lo - 1]

    def lookup(self, base: str, quote: str, as_of: date) -> Optional[FxLookup]:
        """取 ``as_of`` 那天的汇率，**取不到就是 ``None``**。

        规则（``docs/methodology/FX_CONVERSION.md`` 第 4 节）：

        1. 同币种 → 汇率 1，日期就是那天；
        2. 直接对 → 取 ``as_of`` 之前（含当天）最近的一条；
        3. 没有直接对 → 三角兑换（经中间币），路径会被记下来；
        4. 仍然没有 → ``None``（**不返回 0，不返回 1**）。
        """
        base = normalize_currency(base)
        quote = normalize_currency(quote)
        if base == quote:
            return FxLookup(rate=Decimal(1), rate_date=as_of, path=(),
                            stale_days=0, quality_status=QUALITY_OK)
        direct = self._direct(base, quote, as_of)
        if direct is not None:
            return self._build(direct.rate, as_of, (direct,))
        for mid in self._intermediate:
            if mid in (base, quote):
                continue
            a = self._direct(base, mid, as_of)
            b = self._direct(mid, quote, as_of)
            if a is not None and b is not None:
                return self._build(a.rate * b.rate, as_of, (a, b))
        return None

    def _build(self, rate: Decimal, as_of: date,
               path: Tuple[FxRate, ...]) -> FxLookup:
        """把一条（或两条）汇率拼成一次取数的结果，并标出新鲜度。"""
        stale_days = max((as_of - r.rate_date).days for r in path)
        status = QUALITY_OK
        if any(r.quality_status == QUALITY_SUSPECT for r in path):
            status = QUALITY_SUSPECT
        elif stale_days > self._stale_after_days:
            status = QUALITY_STALE
        # 汇率自己的日期 = 路径里最早的那天（三角兑换取最旧的一环）
        rate_date = min(r.rate_date for r in path)
        return FxLookup(rate=rate, rate_date=rate_date, path=path,
                         stale_days=stale_days, quality_status=status)

    def rate(self, base: str, quote: str, as_of: date) -> Optional[Decimal]:
        hit = self.lookup(base, quote, as_of)
        return None if hit is None else hit.rate

    def rate_with_detail(self, base: str, quote: str, as_of: date) -> Tuple[Optional[Decimal], Optional[List[FxRate]]]:
        """返回 (汇率, 用到的汇率链)。取不到时两者都是 ``None``。"""
        hit = self.lookup(base, quote, as_of)
        if hit is None:
            return None, None
        return hit.rate, list(hit.path)

    def pairs(self) -> Dict[Tuple[str, str], List[FxRate]]:
        out: Dict[Tuple[str, str], List[FxRate]] = {}
        for r in self._rows:
            out.setdefault((r.base_currency, r.quote_currency), []).append(r)
        return out
