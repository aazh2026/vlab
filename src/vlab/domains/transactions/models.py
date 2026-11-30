# -*- coding: utf-8 -*-
"""交易与现金流 / Transactions and cash flows.

两条纪律
--------
1. **交易不能物理删除。** 历史是事实；错了用**冲正**（一条 ``ADJUSTMENT`` 指向原交易，
   原交易置 ``REVERSED``），不用 DELETE。
2. **一笔交易只产生一次现金变动。** 导入券商完整流水后，不能再手工建同一笔买入的
   现金支出 —— 那是重复计账。现金流水带 ``source_reference`` 指向交易 id，
   存储层用唯一索引兜底。

数量的方向约定
--------------
``BUY`` 数量为正（买入了多少股），``SELL`` 数量为正（卖出了多少股），
方向由**类型**决定而不是靠正负号 —— 负数量会让"卖出 100 股"和"买入 -100 股"两义。
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from ...core.currency import normalize_currency
from ...core.errors import ValidationError

__all__ = [
    "Transaction",
    "CashFlow",
    "TX_BUY",
    "TX_SELL",
    "TX_DEPOSIT",
    "TX_WITHDRAW",
    "TX_DIVIDEND",
    "TX_INTEREST",
    "TX_FEE",
    "TX_SPLIT",
    "TX_TRANSFER",
    "TX_ADJUSTMENT",
    "TRANSACTION_TYPES",
    "FLOW_TYPES",
    "quantity_direction",
    "cash_direction",
]

TX_BUY = "BUY"
TX_SELL = "SELL"
TX_DEPOSIT = "DEPOSIT"
TX_WITHDRAW = "WITHDRAW"
TX_DIVIDEND = "DIVIDEND"
TX_INTEREST = "INTEREST"
TX_FEE = "FEE"
TX_SPLIT = "SPLIT"
TX_TRANSFER = "TRANSFER"
TX_ADJUSTMENT = "ADJUSTMENT"

TRANSACTION_TYPES = (
    TX_BUY,
    TX_SELL,
    TX_DEPOSIT,
    TX_WITHDRAW,
    TX_DIVIDEND,
    TX_INTEREST,
    TX_FEE,
    TX_SPLIT,
    TX_TRANSFER,
    TX_ADJUSTMENT,
)

STATUS_POSTED = "POSTED"
STATUS_REVERSED = "REVERSED"
STATUS_VOID = "VOID"
_TRANSACTION_STATUSES = (STATUS_POSTED, STATUS_REVERSED, STATUS_VOID)

#: 数量方向：+1 增加持仓，-1 减少持仓，0 不影响持仓。
_QUANTITY_DIRECTION = {
    TX_BUY: 1,
    TX_SELL: -1,
    TX_DEPOSIT: 0,
    TX_WITHDRAW: 0,
    TX_DIVIDEND: 0,
    TX_INTEREST: 0,
    TX_FEE: 0,
    TX_SPLIT: 0,
    TX_TRANSFER: 0,
    TX_ADJUSTMENT: 0,
}

#: 现金方向：+1 现金流入，-1 现金流出，0 不直接影响现金。
_CASH_DIRECTION = {
    TX_BUY: -1,
    TX_SELL: 1,
    TX_DEPOSIT: 1,
    TX_WITHDRAW: -1,
    TX_DIVIDEND: 1,
    TX_INTEREST: 1,
    TX_FEE: -1,
    TX_SPLIT: 0,
    TX_TRANSFER: 0,
    TX_ADJUSTMENT: 0,
}

FLOW_TYPES = (
    "INCOME",
    "EXPENSE",
    "DIVIDEND",
    "INTEREST",
    "RENT",
    "TRANSFER",
    "FEE",
    "TAX",
    "ADJUSTMENT",
)

_SOURCE_TYPES = ("manual", "transaction", "import", "derived")


def quantity_direction(tx_type: str) -> int:
    """持仓数量方向：+1 / -1 / 0。"""
    try:
        return _QUANTITY_DIRECTION[tx_type]
    except KeyError:
        raise ValidationError("未知的交易类型：%r" % tx_type)


def cash_direction(tx_type: str) -> int:
    """现金方向：+1 流入 / -1 流出 / 0 无直接影响。"""
    try:
        return _CASH_DIRECTION[tx_type]
    except KeyError:
        raise ValidationError("未知的交易类型：%r" % tx_type)


def _require_text(value: str, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValidationError("%s 不能为空" % field)
    return value.strip()


@dataclass(frozen=True)
class Transaction:
    """一笔交易。"""

    id: str
    household_id: str
    asset_id: str
    transaction_type: str
    transaction_date: date
    valid_at: date
    amount: Decimal
    currency: str
    account_id: Optional[str] = None
    quantity: Optional[Decimal] = None
    unit_price: Optional[Decimal] = None
    fee: Decimal = Decimal(0)
    fx_rate: Optional[Decimal] = None
    fx_rate_date: Optional[date] = None
    external_reference: Optional[str] = None
    status: str = STATUS_POSTED
    reverses_id: Optional[str] = None
    split_ratio: Optional[Decimal] = None
    notes: Optional[str] = None
    created_at: Optional[datetime] = None

    def __post_init__(self) -> None:
        for field in ("id", "household_id", "asset_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValidationError("%s 不能为空" % field)
            object.__setattr__(self, field, value.strip())
        if self.transaction_type not in TRANSACTION_TYPES:
            raise ValidationError(
                "未知的交易类型：%r（可选 %s）"
                % (self.transaction_type, ", ".join(TRANSACTION_TYPES))
            )
        if self.status not in _TRANSACTION_STATUSES:
            raise ValidationError("未知的交易状态：%r" % self.status)
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        for field in ("amount", "fee"):
            value = getattr(self, field)
            if not isinstance(value, Decimal):
                object.__setattr__(self, field, Decimal(str(value)))
        for field in ("quantity", "unit_price", "fx_rate"):
            value = getattr(self, field)
            if value is not None and not isinstance(value, Decimal):
                object.__setattr__(self, field, Decimal(str(value)))
        if self.reverses_id == self.id:
            raise ValidationError("交易不能冲正自己")
        if self.transaction_type in (TX_BUY, TX_SELL) and self.quantity is None:
            raise ValidationError("%s 交易必须有数量" % self.transaction_type)
        if self.split_ratio is not None:
            if not isinstance(self.split_ratio, Decimal):
                object.__setattr__(self, "split_ratio", Decimal(str(self.split_ratio)))
            if self.split_ratio <= 0:
                raise ValidationError("拆股比例必须为正：%r" % self.split_ratio)
        if self.transaction_type == TX_SPLIT and self.split_ratio is None:
            raise ValidationError("SPLIT 交易必须给出 split_ratio")

    @property
    def quantity_delta(self) -> Decimal:
        """这一笔对持仓数量的影响（已考虑状态）。"""
        if self.status != STATUS_POSTED:
            return Decimal(0)
        direction = quantity_direction(self.transaction_type)
        if direction == 0 or self.quantity is None:
            return Decimal(0)
        return self.quantity * direction

    @property
    def cash_delta(self) -> Decimal:
        """这一笔对现金的影响（已考虑状态）。

        ``TRANSFER`` 不直接动现金 —— 它在账户之间搬，净额为零。
        """
        if self.status != STATUS_POSTED:
            return Decimal(0)
        direction = cash_direction(self.transaction_type)
        if direction == 0:
            return Decimal(0)
        return self.amount * direction

    def is_reversal(self) -> bool:
        return self.reverses_id is not None


@dataclass(frozen=True)
class CashFlow:
    """一笔现金流。"""

    id: str
    household_id: str
    flow_type: str
    flow_date: date
    valid_at: date
    amount: Decimal
    currency: str
    asset_id: Optional[str] = None
    account_id: Optional[str] = None
    source_type: str = "manual"
    source_reference: Optional[str] = None
    recorded_at: Optional[datetime] = None
    notes: Optional[str] = None

    def __post_init__(self) -> None:
        for field in ("id", "household_id"):
            value = getattr(self, field)
            if not isinstance(value, str) or not value.strip():
                raise ValidationError("%s 不能为空" % field)
            object.__setattr__(self, field, value.strip())
        if self.flow_type not in FLOW_TYPES:
            raise ValidationError(
                "未知的现金流类型：%r（可选 %s）" % (self.flow_type, ", ".join(FLOW_TYPES))
            )
        if self.source_type not in _SOURCE_TYPES:
            raise ValidationError("未知的来源类型：%r" % self.source_type)
        object.__setattr__(self, "currency", normalize_currency(self.currency))
        if not isinstance(self.amount, Decimal):
            object.__setattr__(self, "amount", Decimal(str(self.amount)))
