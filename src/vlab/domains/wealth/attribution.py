# -*- coding: utf-8 -*-
"""变化归因：净资产变了多少，是市场变的，还是钱进出的。

一句话口径
----------
``Δ净资产 = 市场变动 + 外部现金流 + 残差``

* **市场变动** —— 同一批仓位，价格从期初到期末动了多少。
* **外部现金流** —— 工资、存取款、分红这类**从家庭外面进来/出去**的钱。
* **残差** —— 剩下的那部分：手续费、税费、以及**没记到的交易**。

残差不是失败
------------
把残差硬塞进某一栏，账就平了，但"平的"是假的。这里的立场是：
**残差要看得见**。它长期偏大，说明账没记全；它长期约等于手续费，
说明交易成本没单列 —— 两种情况的处理完全不同。

买卖不计成"市场变动"
----------------------
买卖只是钱和仓位换个地方，净资产不变（手续费除外）。所以计算市场变动时，
要先把**买卖的那部分摘出去**：

    市场变动(某资产) = 期末市值 − 期初市值 − 买卖金额

这样"买完就涨"不会被算成"市场给的"（它其实是买入价之后才涨的），
"卖掉还在涨"也不会漏掉 —— 卖出的成交价就是它的起点。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Dict, List, Optional, Sequence

from ...core.errors import ValidationError

__all__ = [
    "PositionMark",
    "ExternalFlow",
    "AssetAttribution",
    "Attribution",
    "attribute",
]

_ZERO = Decimal(0)


@dataclass(frozen=True)
class PositionMark:
    """某个时点上，一个仓位的数量与本位币单价。

    ``price_base`` 是**本位币**单价（不是原币）—— 归因在**一个币种**里做，
    才谈得上"加起来等于净资产的变化"。
    """

    asset_id: str
    quantity: Decimal
    price_base: Decimal
    trade_price_base: Optional[Decimal] = None

    def __post_init__(self) -> None:
        if not isinstance(self.asset_id, str) or not self.asset_id.strip():
            raise ValidationError("asset_id 不能为空")
        for name in ("quantity", "price_base"):
            value = getattr(self, name)
            if not isinstance(value, Decimal):
                object.__setattr__(self, name, Decimal(str(value)))
        if self.trade_price_base is not None and not isinstance(
            self.trade_price_base, Decimal
        ):
            object.__setattr__(
                self, "trade_price_base", Decimal(str(self.trade_price_base))
            )


@dataclass(frozen=True)
class ExternalFlow:
    """一笔**从家庭外面进来（或出去）**的现金流。"""

    flow_date: date
    amount: Decimal
    kind: str = "external"
    description: str = ""

    def __post_init__(self) -> None:
        if not isinstance(self.flow_date, date):
            raise ValidationError("flow_date 必须是日期：%r" % (self.flow_date,))
        if not isinstance(self.amount, Decimal):
            object.__setattr__(self, "amount", Decimal(str(self.amount)))
        if not isinstance(self.kind, str) or not self.kind.strip():
            raise ValidationError("kind 不能为空")


@dataclass(frozen=True)
class AssetAttribution:
    """一个资产在这段窗口里的账。"""

    asset_id: str
    value_from: Decimal
    value_to: Decimal
    traded_value: Decimal
    market_effect: Decimal


@dataclass(frozen=True)
class Attribution:
    """一段窗口的归因结果。"""

    as_of_from: Optional[date]
    as_of_to: Optional[date]
    net_worth_from: Decimal
    net_worth_to: Decimal
    net_worth_change: Decimal
    market_effect: Decimal
    flow_effect: Decimal
    trading_cash_effect: Decimal
    residual: Decimal
    per_asset: List[AssetAttribution] = field(default_factory=list)
    n_flows: int = 0

    def to_dict(self) -> Dict[str, object]:
        return {
            "as_of_from": None if self.as_of_from is None else self.as_of_from.isoformat(),
            "as_of_to": None if self.as_of_to is None else self.as_of_to.isoformat(),
            "net_worth_from": str(self.net_worth_from),
            "net_worth_to": str(self.net_worth_to),
            "net_worth_change": str(self.net_worth_change),
            "market_effect": str(self.market_effect),
            "flow_effect": str(self.flow_effect),
            "trading_cash_effect": str(self.trading_cash_effect),
            "residual": str(self.residual),
            "n_flows": self.n_flows,
            "per_asset": [
                {
                    "asset_id": a.asset_id,
                    "value_from": str(a.value_from),
                    "value_to": str(a.value_to),
                    "traded_value": str(a.traded_value),
                    "market_effect": str(a.market_effect),
                }
                for a in self.per_asset
            ],
        }


def _mark_map(marks: Sequence[PositionMark]) -> Dict[str, PositionMark]:
    out: Dict[str, PositionMark] = {}
    for mark in marks:
        if mark.asset_id in out:
            raise ValidationError("同一个资产给了两个时点标记：%s" % mark.asset_id)
        out[mark.asset_id] = mark
    return out


def attribute(
    from_marks: Sequence[PositionMark],
    to_marks: Sequence[PositionMark],
    net_worth_from: Decimal,
    net_worth_to: Decimal,
    flows: Sequence[ExternalFlow] = (),
    as_of_from: Optional[date] = None,
    as_of_to: Optional[date] = None,
) -> Attribution:
    """算一段窗口的变化归因。

    ``net_worth_from`` / ``net_worth_to`` 是**两个时点的净资产**（本位币）。
    ``flows`` 是**外部**现金流（工资、存取款、分红），正=进来。
    """
    before = _mark_map(from_marks)
    after = _mark_map(to_marks)

    market_effect = _ZERO
    trading_cash = _ZERO
    per_asset: List[AssetAttribution] = []

    for asset_id in sorted(set(before) | set(after)):
        old = before.get(asset_id)
        new = after.get(asset_id)
        q_from = old.quantity if old else _ZERO
        q_to = new.quantity if new else _ZERO
        p_from = old.price_base if old else _ZERO
        p_to = new.price_base if new else _ZERO
        value_from = q_from * p_from
        value_to = q_to * p_to

        # 成交价：优先用调用方给的；没有就用"买用期初价、卖用期末价"兜底，
        # 并在文档里说清楚这是兜底 —— 真实成交价应该由账本给。
        trade_price = None
        if old is not None and old.trade_price_base is not None:
            trade_price = old.trade_price_base
        elif new is not None and new.trade_price_base is not None:
            trade_price = new.trade_price_base
        elif q_to > q_from:
            trade_price = p_from if old is not None else p_to
        elif q_to < q_from:
            trade_price = p_to if new is not None else p_from
        else:
            trade_price = p_from
        traded_value = (q_to - q_from) * trade_price
        effect = value_to - value_from - traded_value
        market_effect += effect
        trading_cash -= traded_value
        per_asset.append(
            AssetAttribution(
                asset_id=asset_id,
                value_from=value_from,
                value_to=value_to,
                traded_value=traded_value,
                market_effect=effect,
            )
        )

    flow_effect = _ZERO
    for flow in flows:
        flow_effect += flow.amount

    change = net_worth_to - net_worth_from
    residual = change - market_effect - flow_effect

    return Attribution(
        as_of_from=as_of_from,
        as_of_to=as_of_to,
        net_worth_from=net_worth_from,
        net_worth_to=net_worth_to,
        net_worth_change=change,
        market_effect=market_effect,
        flow_effect=flow_effect,
        trading_cash_effect=trading_cash,
        residual=residual,
        per_asset=per_asset,
        n_flows=len(flows),
    )
