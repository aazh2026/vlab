# -*- coding: utf-8 -*-
"""金额值对象 / Money value object.

规则（见 ``docs/decisions/ADR-003-money-precision.md``）
------------------------------------------------------
1. 金额必须是 :class:`decimal.Decimal`。**float 一律拒绝** ——
   ``Decimal(0.1)`` 会变成 ``0.1000000000000000055511151231257827``，
   与其默默接受，不如在入口就报错。
2. 币种必须显式，ISO 4217 三字大写码。
3. **禁止隐式跨币种运算**：两种币种的 Money 相加/相减直接抛
   :class:`~vlab.core.errors.CurrencyMismatchError`。
   换算必须显式调用 :class:`~vlab.core.currency.CurrencyConverter`。
4. 中间计算**不舍入**；只在输出边界显式调用 :meth:`Money.quantize`。
"""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Union

from .errors import CurrencyMismatchError, ValidationError

__all__ = ["Money", "MINOR_UNITS", "DEFAULT_MINOR_UNITS"]

#: 常见币种的小数位（ISO 4217）。不在表里的币种默认 2 位。
MINOR_UNITS = {
    "CNY": 2,
    "USD": 2,
    "EUR": 2,
    "HKD": 2,
    "GBP": 2,
    "JPY": 0,
    "KRW": 0,
    "TWD": 2,
    "SGD": 2,
    "AUD": 2,
    "CAD": 2,
    "CHF": 2,
    "KWD": 3,
    "BHD": 3,
}

DEFAULT_MINOR_UNITS = 2

Number = Union[int, Decimal, str]


def _to_decimal(value: Number) -> Decimal:
    """把入参转成 Decimal，**拒绝 float**。"""
    if isinstance(value, bool):  # bool 是 int 的子类，先挡掉
        raise ValidationError("金额不能用 bool")
    if isinstance(value, float):
        raise ValidationError(
            "金额必须用 Decimal，不要用 float：%r 会带来二进制浮点误差"
            "（请写 Decimal(str(%r))）" % (value, value)
        )
    if isinstance(value, Decimal):
        return value
    if isinstance(value, int):
        return Decimal(value)
    if isinstance(value, str):
        try:
            return Decimal(value)
        except InvalidOperation as exc:
            raise ValidationError("金额字符串无法解析为十进制数：%r" % value) from exc
    raise ValidationError("金额类型不支持：%s" % type(value).__name__)


def _check_currency(code: str) -> str:
    if not isinstance(code, str):
        raise ValidationError("币种必须是字符串，收到 %s" % type(code).__name__)
    c = code.strip().upper()
    if len(c) != 3 or not c.isalpha() or not c.isascii():
        raise ValidationError("币种必须是 ISO 4217 三字码，收到 %r" % code)
    return c


@dataclass(frozen=True)
class Money:
    """带币种的金额。

    >>> Money("100", "CNY") + Money("1.5", "CNY")
    Money(amount=Decimal('101.5'), currency='CNY')
    >>> Money("100", "CNY") + Money("1", "USD")
    Traceback (most recent call last):
    vlab.core.errors.CurrencyMismatchError: ...
    """

    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "amount", _to_decimal(self.amount))
        object.__setattr__(self, "currency", _check_currency(self.currency))

    # -- 构造 ----------------------------------------------------------
    @classmethod
    def zero(cls, currency: str) -> "Money":
        """某个币种的零。"""
        return cls(Decimal(0), currency)

    @classmethod
    def parse(cls, text: str, currency: str) -> "Money":
        """从字符串解析（导入场景；带千分位与货币符号的输入请先清洗）。"""
        return cls(_to_decimal(text), currency)

    # -- 币种相关 ------------------------------------------------------
    @property
    def minor_units(self) -> int:
        """该币种的小数位（JPY 是 0 位）。"""
        return MINOR_UNITS.get(self.currency, DEFAULT_MINOR_UNITS)

    def is_same_currency(self, other: "Money") -> bool:
        return self.currency == other.currency

    def _check_same_currency(self, other: "Money") -> None:
        if not self.is_same_currency(other):
            raise CurrencyMismatchError(
                "币种不同，不能直接运算：%s vs %s（请显式换算）"
                % (self.currency, other.currency)
            )

    # -- 运算（只允许同币种） -------------------------------------------
    def __add__(self, other: "Money") -> "Money":
        if not isinstance(other, Money):
            return NotImplemented
        self._check_same_currency(other)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: "Money") -> "Money":
        if not isinstance(other, Money):
            return NotImplemented
        self._check_same_currency(other)
        return Money(self.amount - other.amount, self.currency)

    def __neg__(self) -> "Money":
        return Money(-self.amount, self.currency)

    def __mul__(self, factor: Number) -> "Money":
        """只允许乘以标量。乘以另一个 Money 等于隐式换算，禁掉。"""
        if isinstance(factor, Money):
            raise CurrencyMismatchError(
                "金额不能相乘（那等于隐式换算）：%s × %s" % (self, factor)
            )
        return Money(self.amount * _to_decimal(factor), self.currency)

    __rmul__ = __mul__

    def __abs__(self) -> "Money":
        return Money(abs(self.amount), self.currency)

    # -- 比较（同币种才可比） -------------------------------------------
    def _comparable(self, other: object) -> "Money":
        if not isinstance(other, Money):
            raise TypeError("只能与 Money 比较，收到 %s" % type(other).__name__)
        self._check_same_currency(other)
        return other

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Money):
            return NotImplemented
        if self.currency != other.currency:
            return False
        return self.amount == other.amount

    def __lt__(self, other: "Money") -> bool:
        return self.amount < self._comparable(other).amount

    def __le__(self, other: "Money") -> bool:
        return self.amount <= self._comparable(other).amount

    def __gt__(self, other: "Money") -> bool:
        return self.amount > self._comparable(other).amount

    def __ge__(self, other: "Money") -> bool:
        return self.amount >= self._comparable(other).amount

    def __hash__(self) -> int:
        return hash((self.amount, self.currency))

    # -- 输出边界 ------------------------------------------------------
    def quantize(self, places: int = None) -> "Money":
        """按币种小数位舍入（默认用该币种的 minor_units）。

        只在**输出边界**调用；中间计算保持精确值。
        """
        if places is None:
            places = self.minor_units
        exp = Decimal(1).scaleb(-places)
        return Money(self.amount.quantize(exp), self.currency)

    def is_zero(self) -> bool:
        return self.amount == 0

    def is_negative(self) -> bool:
        return self.amount < 0

    def __str__(self) -> str:
        return "%s %s" % (self.amount, self.currency)
