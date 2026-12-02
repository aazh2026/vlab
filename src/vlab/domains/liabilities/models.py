# -*- coding: utf-8 -*-
"""负债 / Liabilities and repayment schedules.

两条规则
--------
1. **历史余额不覆盖当前本金。** 当前本金在 ``liabilities.outstanding_principal``，
   历史余额在 ``liability_snapshots``。只有一个字段的话，"我去年底欠多少"就没法回答。
2. **计划推演与实际发生要分开。** ``liability_snapshots.source`` 取
   ``scheduled``（按还款计划推演）/ ``actual``（真的还了）/ ``manual``（手工核对）。
   把三者混为一谈，就会把"应该还"当成"已经还"。

还款公式与现有 ``property.py`` 的等额本息**同源**：
``M = P · r(1+r)^n / ((1+r)^n − 1)``，``r = 年利率 / 12``。
这里用 ``Decimal`` 重写一遍（账本不允许 float 金额），并在测试里与
``property.mortgage_payment`` 交叉核对。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import List, Optional

from ...core.currency import normalize_currency
from ...core.errors import ValidationError

__all__ = [
    "Liability",
    "LiabilitySnapshot",
    "RepaymentRow",
    "LIABILITY_TYPES",
    "REPAYMENT_METHODS",
    "SOURCE_SCHEDULED",
    "SOURCE_ACTUAL",
    "SOURCE_MANUAL",
    "monthly_payment",
    "amortization_schedule",
]

LIABILITY_TYPES = ("mortgage", "personal_loan", "other")

REPAYMENT_ANNUITY = "annuity"
REPAYMENT_LINEAR = "linear"
REPAYMENT_MANUAL = "manual"
REPAYMENT_METHODS = (REPAYMENT_ANNUITY, REPAYMENT_LINEAR, REPAYMENT_MANUAL)

SOURCE_SCHEDULED = "scheduled"
SOURCE_ACTUAL = "actual"
SOURCE_MANUAL = "manual"
_SOURCES = (SOURCE_SCHEDULED, SOURCE_ACTUAL, SOURCE_MANUAL)

STATUS_ACTIVE = "ACTIVE"
STATUS_PAID_OFF = "PAID_OFF"
STATUS_ARCHIVED = "ARCHIVED"
_STATUSES = (STATUS_ACTIVE, STATUS_PAID_OFF, STATUS_ARCHIVED)


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("%s 不能为空" % field)
    return value.strip()


@dataclass(frozen=True)
class Liability:
    """一笔负债（房贷、消费贷等）。

    ``ownership_ratio`` 是**持有份额**：联名房贷只算你那一部分。
    缺省是 1（自己扛全额），跟旧行为一致 —— 所以老数据迁移过来
    净资产数字不会变。
    """

    id: str
    household_id: str
    name: str
    liability_type: str
    currency: str
    original_principal: Decimal
    outstanding_principal: Decimal
    interest_rate: Optional[Decimal] = None
    repayment_method: Optional[str] = None
    account_id: Optional[str] = None
    start_date: Optional[date] = None
    maturity_date: Optional[date] = None
    status: str = STATUS_ACTIVE
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None
    #: 持有份额（0 < ratio <= 1）。资产侧一直有这个概念，负债侧以前没有 ——
    #: 联名房贷按 100% 入账，净资产就虚高了。现在两边口径一致。
    #:
    #: **放在字段末尾是有意的**：插在中间会把后面所有字段的**位置参数**顺序
    #: 挪一位 —— 别人写 `Liability(..., 0.049)` 本意是利率，会被当成份额
    #: （0.049 > 0，校验还过得去），净资产就悄悄错了。
    #: 加在末尾，老的位置调用一个都不受影响。
    ownership_ratio: Decimal = Decimal(1)

    def __post_init__(self) -> None:
        for field in ("id", "household_id", "name"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValidationError("%s 不能为空" % field)
            object.__setattr__(self, field, value.strip())
        if self.liability_type not in LIABILITY_TYPES:
            raise ValidationError(
                "未知的负债类型：%r（可选 %s）"
                % (self.liability_type, ", ".join(LIABILITY_TYPES))
            )
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        for field in ("original_principal", "outstanding_principal"):
            value = getattr(self, field)
            if not isinstance(value, Decimal):
                object.__setattr__(self, field, Decimal(str(value)))
        if self.outstanding_principal < 0:
            raise ValidationError("剩余本金不能为负：%r" % self.outstanding_principal)
        if self.outstanding_principal > self.original_principal:
            raise ValidationError(
                "剩余本金 %r 不能大于原始本金 %r"
                % (self.outstanding_principal, self.original_principal)
            )
        ratio = self.ownership_ratio
        if not isinstance(ratio, Decimal):
            object.__setattr__(self, "ownership_ratio", Decimal(str(ratio)))
        if self.ownership_ratio <= 0:
            raise ValidationError("持有比例必须为正：%r" % self.ownership_ratio)
        if self.interest_rate is not None:
            if not isinstance(self.interest_rate, Decimal):
                object.__setattr__(self, "interest_rate", Decimal(str(self.interest_rate)))
            if self.interest_rate < 0 or self.interest_rate >= 1:
                raise ValidationError("年利率必须在 [0, 1) 内：%r" % self.interest_rate)
        if self.repayment_method is not None and self.repayment_method not in REPAYMENT_METHODS:
            raise ValidationError(
                "未知的还款方式：%r（可选 %s）"
                % (self.repayment_method, ", ".join(REPAYMENT_METHODS))
            )
        if self.status not in _STATUSES:
            raise ValidationError("未知的负债状态：%r" % self.status)

    @property
    def is_active(self) -> bool:
        return self.status == STATUS_ACTIVE


@dataclass(frozen=True)
class LiabilitySnapshot:
    """某个时点的负债余额。"""

    id: str
    liability_id: str
    as_of_date: date
    outstanding_principal: Decimal
    currency: str
    source: str = SOURCE_SCHEDULED
    recorded_at: Optional[datetime] = None

    def __post_init__(self) -> None:
        for field in ("id", "liability_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValidationError("%s 不能为空" % field)
            object.__setattr__(self, field, value.strip())
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        if not isinstance(self.outstanding_principal, Decimal):
            object.__setattr__(
                self, "outstanding_principal", Decimal(str(self.outstanding_principal))
            )
        if self.outstanding_principal < 0:
            raise ValidationError("余额不能为负：%r" % self.outstanding_principal)
        if self.source not in _SOURCES:
            raise ValidationError(
                "未知的余额来源：%r（可选 %s）" % (self.source, ", ".join(_SOURCES))
            )


@dataclass(frozen=True)
class RepaymentRow:
    """逐月摊还的一行。"""

    month: int
    payment: Decimal
    interest: Decimal
    principal: Decimal
    balance: Decimal


def monthly_payment(
    principal: Decimal,
    annual_rate: Decimal,
    months: int,
    places: int = 2,
) -> Decimal:
    """等额本息月供。

    ``M = P · r(1+r)^n / ((1+r)^n − 1)``，``r`` 为月利率（年利率 / 12）。
    利率为 0 时退化为等额本金（月供 = P/n）。

    ``places`` 是月供保留的小数位（默认 2，即"分"）—— 银行报价就是到分，
    摊还表也按分走，才能保证 **本金之和恰好等于原始本金**、末期余额恰好归零。
    """
    p = Decimal(str(principal))
    r_annual = Decimal(str(annual_rate))
    n = max(int(months), 1)
    if p <= 0:
        raise ValidationError("本金必须为正：%r" % principal)
    if r_annual < 0:
        raise ValidationError("利率不能为负：%r" % annual_rate)
    r = r_annual / Decimal(12)
    if r == 0:
        return (p / Decimal(n)).quantize(Decimal(1).scaleb(-places))
    f = (Decimal(1) + r) ** n
    pay = p * r * f / (f - Decimal(1))
    return pay.quantize(Decimal(1).scaleb(-places))


def amortization_schedule(
    principal: Decimal,
    annual_rate: Decimal,
    months: int,
    places: int = 2,
) -> List[RepaymentRow]:
    """逐月摊还表。

    全程按"分"计算（``places`` 默认 2）：每月利息、每期本金、月供都先舍入到分，
    **末期把余额一次性还清**（不留浮点/Decimal 尾差）。
    """
    n = max(int(months), 1)
    p = Decimal(str(principal))
    cent = Decimal(1).scaleb(-places)
    r = Decimal(str(annual_rate)) / Decimal(12)
    pay = monthly_payment(p, annual_rate, n, places=places)
    bal = p
    rows: List[RepaymentRow] = []
    for i in range(1, n + 1):
        interest = (bal * r).quantize(cent)
        prin = pay - interest
        if i == n or prin > bal:
            prin = bal
            pay = prin + interest
        bal = bal - prin
        if bal < 0:
            bal = Decimal(0)
        rows.append(
            RepaymentRow(
                month=i,
                payment=pay,
                interest=interest,
                principal=prin,
                balance=bal,
            )
        )
    return rows
