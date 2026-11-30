# -*- coding: utf-8 -*-
"""持仓 / Holdings — **投影**，不是事实来源。

为什么是投影
------------
``holdings`` 表里的数量应该是**由交易流水算出来的**，而不是另一套独立记账。
否则会出现两个真相：一个说持有 100 股，另一个说 80 股，没法判断哪个对。

所以领域层只提供两样东西：

* :class:`Holding` —— 投影结果的一行（可与流水对账）。
* :func:`vlab.domains.wealth.rules.rebuild_holdings` —— 从流水重算投影。

对账命令（重建投影 + 比对差异）是 V1.0 的必备能力：
**一个不能核对的账本，最终会逐渐失去可信度。**
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Optional

from ...core.currency import normalize_currency
from ...core.errors import ValidationError

__all__ = ["Holding"]


@dataclass(frozen=True)
class Holding:
    """某个资产在某个账户里的持有数量快照。"""

    id: str
    household_id: str
    asset_id: str
    account_id: str
    quantity: Decimal
    currency: str
    average_cost: Optional[Decimal] = None
    as_of_date: Optional[date] = None

    def __post_init__(self) -> None:
        for field in ("id", "household_id", "asset_id", "account_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValidationError("%s 不能为空" % field)
            object.__setattr__(self, field, value.strip())
        qty = self.quantity
        if not isinstance(qty, Decimal):
            object.__setattr__(self, "quantity", Decimal(str(qty)))
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        if self.average_cost is not None and not isinstance(self.average_cost, Decimal):
            object.__setattr__(self, "average_cost", Decimal(str(self.average_cost)))

    @property
    def is_empty(self) -> bool:
        return self.quantity == 0
